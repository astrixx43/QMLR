"""Grover inverse kinematics for N planar revolute joints, all links length 1.

Run: python inverse_kinematics.py
N joints: python inverse_kinematics.py --joints 3 --target 1 0
Gate verification: python inverse_kinematics.py --joints 3 --simulator qiskit
Polar: python inverse_kinematics.py --joints 3 --coordinates polar

Angles are computational-basis integers, not Bloch-sphere coordinates.
FK is a reversible XOR lookup circuit made from X and multi-controlled X.
The lookup costs O(K), K=2**(N*angle_bits); this is not a speedup claim.
The compressed backend exactly represents the FK-correlated subspace, not
the full Hilbert space. The Qiskit backend evolves the actual gate circuit.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import cached_property
import json
from pathlib import Path
import sys

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.quantum_info import Statevector


@dataclass(frozen=True)
class Problem:
    angle_bits: int = 2
    fraction_bits: int = 0
    target: tuple[float, float] = (1.0, 1.0)
    tolerance: float = 1e-9
    n_joints: int = 2
    coordinates: str = "cartesian"
    polar_angle_bits: int | None = None
    max_configurations: int = 1 << 20

    def __post_init__(self):
        if not isinstance(self.n_joints, int) or self.n_joints < 1:
            raise ValueError("n_joints must be a positive integer")
        if not isinstance(self.angle_bits, int) or self.angle_bits < 1:
            raise ValueError("angle_bits must be a positive integer")
        if not isinstance(self.fraction_bits, int) or not 0 <= self.fraction_bits <= 20:
            raise ValueError("fraction_bits must be between 0 and 20 for the integer lookup")
        if self.coordinates not in ("cartesian", "polar"):
            raise ValueError("coordinates must be cartesian or polar")
        if self.polar_angle_bits is not None and (
                not isinstance(self.polar_angle_bits, int) or self.polar_angle_bits < 1):
            raise ValueError("polar_angle_bits must be a positive integer")
        if not isinstance(self.max_configurations, int) or self.max_configurations < 1:
            raise ValueError("max_configurations must be a positive integer")
        if len(self.target) != 2:
            raise ValueError("target must contain Cartesian x and y coordinates")
        if not np.isfinite(self.target).all():
            raise ValueError("target coordinates must be finite")
        if not np.isfinite(self.tolerance) or self.tolerance < 0:
            raise ValueError("tolerance must be finite and nonnegative")
        if self.n_position > 62:
            raise ValueError("position codes exceed this simulator's 62-bit integer capacity")

    @property
    def choices(self):
        return 1 << self.angle_bits

    @property
    def n_angle(self):
        return self.n_joints * self.angle_bits

    @property
    def n_configurations(self):
        return 1 << self.n_angle

    @property
    def scale(self):
        return 1 << self.fraction_bits

    @property
    def coordinate_bits(self):
        # Cartesian: round(scale * coordinate) + N*scale, range [0,2*N*scale].
        return (2 * self.n_joints * self.scale).bit_length()

    @property
    def azimuth_bits(self):
        if self.polar_angle_bits is not None:
            return self.polar_angle_bits
        # Makes worst-case tangential error at r=N no larger than ~Delta/2.
        return max(1, int(np.ceil(np.log2(2 * np.pi * self.n_joints * self.scale))))

    @property
    def position_widths(self):
        if self.coordinates == "cartesian":
            return (self.coordinate_bits, self.coordinate_bits)
        return ((self.n_joints * self.scale).bit_length(), self.azimuth_bits)

    @property
    def n_position(self):
        return sum(self.position_widths)

    @property
    def n_qubits(self):
        return self.n_angle + self.n_position

    @property
    def quantization_error_bound(self):
        if self.coordinates == "cartesian":
            return float(np.sqrt(2) / (2 * self.scale))
        return float(1 / (2 * self.scale) +
                     2 * self.n_joints * np.sin(np.pi / (2 * (1 << self.azimuth_bits))))

    def joint_indices(self, index: int) -> list[int]:
        return [(index >> (j * self.angle_bits)) & (self.choices - 1)
                for j in range(self.n_joints)]

    def angles(self, index: int) -> tuple[float, ...]:
        return tuple(2 * np.pi * k / self.choices for k in self.joint_indices(index))

    def fk(self, index: int) -> tuple[float, float]:
        cumulative = np.cumsum(self.angles(index))
        return float(np.cos(cumulative).sum()), float(np.sin(cumulative).sum())

    def check_size(self, max_configurations=None):
        if max_configurations is None:
            max_configurations = self.max_configurations
        if self.n_configurations > max_configurations:
            raise ValueError(f"Search has {self.n_configurations:,} configurations, exceeding "
                             f"the limit {max_configurations:,}. Reduce joints/angle bits or "
                             "increase --max-configurations if memory permits.")

    @cached_property
    def fk_coordinates(self) -> np.ndarray:
        """Enumerate FK in batches, with O(K) storage rather than O(N*K)."""
        self.check_size()
        output = np.empty((self.n_configurations, 2), dtype=float)
        for start in range(0, self.n_configurations, 65536):
            end = min(start + 65536, self.n_configurations)
            indices = np.arange(start, end, dtype=np.int64)
            cumulative = np.zeros(end - start, dtype=np.int64)
            x = np.zeros(end - start)
            y = np.zeros(end - start)
            for j in range(self.n_joints):
                cumulative += (indices >> (j * self.angle_bits)) & (self.choices - 1)
                phi = (cumulative % self.choices) * (2 * np.pi / self.choices)
                x += np.cos(phi)
                y += np.sin(phi)
            output[start:end, 0] = x
            output[start:end, 1] = y
        return output

    def encode_positions(self, positions: np.ndarray) -> np.ndarray:
        positions = np.asarray(positions, dtype=float)
        low_width, _ = self.position_widths
        if self.coordinates == "cartesian":
            codes = np.rint(positions * self.scale).astype(np.int64) + self.n_joints * self.scale
            first, second = codes[..., 0], codes[..., 1]
        else:
            radius = np.hypot(positions[..., 0], positions[..., 1])
            phi = np.mod(np.arctan2(positions[..., 1], positions[..., 0]), 2 * np.pi)
            first = np.rint(radius * self.scale).astype(np.int64)
            second = (np.rint(phi * (1 << self.azimuth_bits) / (2 * np.pi)).astype(np.int64)
                      % (1 << self.azimuth_bits))
            second = np.where(first == 0, 0, second)  # Canonical origin, no undefined azimuth.
        return first | (second << low_width)

    @cached_property
    def lookup(self) -> np.ndarray:
        return self.encode_positions(self.fk_coordinates)

    def position_code(self, index: int) -> int:
        return int(self.encode_positions(np.asarray(self.fk(index))))

    def decode_positions(self, codes) -> np.ndarray:
        codes = np.asarray(codes, dtype=np.int64)
        low_width, _ = self.position_widths
        first = codes & ((1 << low_width) - 1)
        second = codes >> low_width
        if self.coordinates == "cartesian":
            x = (first - self.n_joints * self.scale) / self.scale
            y = (second - self.n_joints * self.scale) / self.scale
        else:
            radius = first / self.scale
            phi = second * (2 * np.pi / (1 << self.azimuth_bits))
            x, y = radius * np.cos(phi), radius * np.sin(phi)
        return np.stack((x, y), axis=-1)

    def decode_position(self, code: int) -> tuple[float, float]:
        return tuple(float(v) for v in self.decode_positions(code))

    def accepts_codes(self, codes) -> np.ndarray:
        codes = np.asarray(codes, dtype=np.int64)
        low_width, high_width = self.position_widths
        first, second = codes & ((1 << low_width) - 1), codes >> low_width
        if self.coordinates == "cartesian":
            valid = ((first <= 2 * self.n_joints * self.scale) &
                     (second <= 2 * self.n_joints * self.scale))
        else:
            valid = ((first <= self.n_joints * self.scale) & (second < (1 << high_width)) &
                     ((first != 0) | (second == 0)))
        valid &= codes >= 0
        distance = np.linalg.norm(self.decode_positions(codes) - np.asarray(self.target), axis=-1)
        return valid & (distance <= self.tolerance + 1e-12)

    def accepts(self, code: int) -> bool:
        return bool(self.accepts_codes(code))

    def marked_positions(self) -> list[int]:
        # Enumerate only a target bounding region, not the entire position space.
        # This predicate depends on position, never on a list of IK solutions.
        epsilon = self.tolerance + 1e-12
        low_width, _ = self.position_widths
        if self.coordinates == "cartesian":
            ranges = []
            for coordinate in self.target:
                lower = max(0, int(np.ceil((coordinate - epsilon) * self.scale)) + self.n_joints * self.scale)
                upper = min(2 * self.n_joints * self.scale,
                            int(np.floor((coordinate + epsilon) * self.scale)) + self.n_joints * self.scale)
                ranges.append(np.arange(lower, upper + 1, dtype=np.int64))
            if len(ranges[0]) * len(ranges[1]) > 1 << 20:
                raise ValueError("Position oracle lookup is too large; use compressed simulation without circuit export")
            first, second = np.meshgrid(*ranges, indexing="ij")
            candidates = (first | (second << low_width)).ravel()
        else:
            radius = np.hypot(*self.target)
            lower = max(0, int(np.ceil((radius - epsilon) * self.scale)))
            upper = min(self.n_joints * self.scale, int(np.floor((radius + epsilon) * self.scale)))
            if max(0, upper - lower + 1) * (1 << self.azimuth_bits) > 1 << 20:
                raise ValueError("Position oracle lookup is too large; use compressed simulation without circuit export")
            first, second = np.meshgrid(np.arange(lower, upper + 1, dtype=np.int64),
                                        np.arange(1 << self.azimuth_bits, dtype=np.int64), indexing="ij")
            candidates = (first | (second << low_width)).ravel()
        return candidates[self.accepts_codes(candidates)].tolist()

    def solutions(self) -> list[int]:
        # Enumeration is only for choosing the toy demo's iteration count/reporting.
        return np.flatnonzero(self.accepts_codes(self.lookup)).tolist()


@dataclass
class FKGraphState:
    """Exact state sum_a amplitudes[a]|a>|lookup[a]>; stores K amplitudes."""
    amplitudes: np.ndarray
    lookup: np.ndarray
    n_angle: int
    n_position: int

    def to_statevector(self, max_qubits=22) -> Statevector:
        qubits = self.n_angle + self.n_position
        if qubits > max_qubits:
            raise ValueError("Full statevector exceeds the requested qubit limit")
        data = np.zeros(1 << qubits, dtype=complex)
        basis = np.arange(len(self.amplitudes)) | (self.lookup << self.n_angle)
        data[basis] = self.amplitudes
        return Statevector(data)

    def conditional_angles(self, position_code: int) -> np.ndarray:
        probabilities = np.abs(self.amplitudes) ** 2 * (self.lookup == position_code)
        total = probabilities.sum()
        if total < 1e-15:
            raise ValueError("Position outcome has zero probability")
        return probabilities / total


def phase_flip_basis(circuit: QuantumCircuit, qubits: list, value: int):
    """Multiply precisely one computational-basis state by -1."""
    zero_bits = [q for bit, q in enumerate(qubits) if not (value >> bit) & 1]
    for q in zero_bits:
        circuit.x(q)
    if len(qubits) == 1:
        circuit.z(qubits[0])
    else:
        circuit.h(qubits[-1])
        circuit.mcx(qubits[:-1], qubits[-1])
        circuit.h(qubits[-1])
    for q in zero_bits:
        circuit.x(q)


def build_fk(problem: Problem) -> QuantumCircuit:
    """U_FK |a>|p> = |a>|p XOR f(a)> on the ENTIRE Hilbert space.

    Each lookup row selects one angle basis state and flips the appropriate
    output bits. No measurements or nonunitary initialize operations are used.
    As an XOR permutation, this implementation is its own inverse.
    """
    problem.check_size()
    circuit = QuantumCircuit(problem.n_qubits, name="FK")
    angles = list(circuit.qubits[:problem.n_angle])
    position = list(circuit.qubits[problem.n_angle:])
    for a, code in enumerate(problem.lookup):
        code = int(code)
        if code == 0:
            continue
        zero_bits = [q for bit, q in enumerate(angles) if not (a >> bit) & 1]
        for q in zero_bits:
            circuit.x(q)
        for bit, q in enumerate(position):
            if (code >> bit) & 1:
                circuit.mcx(angles, q)
        for q in zero_bits:
            circuit.x(q)
    return circuit


def build_position_oracle(problem: Problem) -> QuantumCircuit:
    circuit = QuantumCircuit(problem.n_position, name="O_target")
    for code in problem.marked_positions():
        phase_flip_basis(circuit, list(circuit.qubits), code)
    return circuit


def build_diffusion(n_angle: int) -> QuantumCircuit:
    """D_theta = 2|s><s| - I, where |s> = H^n |0>."""
    circuit = QuantumCircuit(n_angle, name="D_theta")
    circuit.h(range(n_angle))
    phase_flip_basis(circuit, list(circuit.qubits), 0)
    circuit.h(range(n_angle))
    # phase_flip_basis(0) is I - 2|0><0|. This phase gives the stated D_theta.
    circuit.global_phase = np.pi
    return circuit


def choose_iterations(problem: Problem) -> int:
    m = len(problem.solutions())
    if m == 0:
        raise ValueError("No marked angle configurations on this grid. Adjust the target, "
                         "tolerance, or angle/coordinate resolution.")
    alpha = np.arcsin(np.sqrt(m / problem.n_configurations))
    return int(np.floor(np.pi / (4 * alpha)))


def build_blocks(problem: Problem):
    joints = [QuantumRegister(problem.angle_bits, f"theta{j+1}")
              for j in range(problem.n_joints)]
    names = ("x", "y") if problem.coordinates == "cartesian" else ("radius", "azimuth")
    position_registers = [QuantumRegister(width, name)
                          for width, name in zip(problem.position_widths, names)]
    preparation = QuantumCircuit(*joints, *position_registers, name="prepare")
    angles = [q for register in joints for q in register]
    position = [q for register in position_registers for q in register]
    fk = build_fk(problem).to_gate(label="FK")
    preparation.h(angles)
    preparation.append(fk, angles + position)
    iteration = QuantumCircuit(*joints, *position_registers, name="Grover_step")
    iteration.append(build_position_oracle(problem).to_gate(label="O_target"), position)
    iteration.append(fk.inverse(), angles + position)
    iteration.append(build_diffusion(problem.n_angle).to_gate(label="D_theta"), angles)
    iteration.append(fk, angles + position)
    return preparation, iteration


def build_circuit(problem: Problem, iterations: int | None = None,
                  measure: bool = True) -> QuantumCircuit:
    if iterations is None:
        iterations = choose_iterations(problem)
    if iterations < 0:
        raise ValueError("iterations must be nonnegative")
    preparation, iteration = build_blocks(problem)
    circuit = preparation.copy(name="Grover_IK")
    for _ in range(iterations):
        circuit.compose(iteration, inplace=True)
    if measure:
        ca = ClassicalRegister(problem.n_angle, "c_theta")
        cp = ClassicalRegister(problem.n_position, "c_position")
        circuit.add_register(ca, cp)
        # Position is measured first; angle measurement follows on the same shot.
        circuit.measure(circuit.qubits[problem.n_angle:], cp)
        circuit.measure(circuit.qubits[:problem.n_angle], ca)
    return circuit


def angle_probabilities(problem: Problem, state: Statevector | FKGraphState) -> np.ndarray:
    if isinstance(state, FKGraphState):
        return np.abs(state.amplitudes) ** 2
    # Qiskit is little-endian: low bits are angles, high bits are position.
    return state.probabilities().reshape(-1, problem.n_configurations).sum(axis=0)


def simulate(problem: Problem, iterations: int | None = None,
             shots: int = 4096, seed: int = 7, backend: str = "compressed",
             max_reported_solutions: int = 20, step_callback=None):
    """Run the exact noiseless circuit, either on its FK subspace or all qubits.

    Compressed storage is valid because each COMPLETE Grover step restores FK.
    The elementary position-only operations inside a step are not individually
    simulated in that representation; Qiskit verifies them gate by gate.
    """
    if shots < 1:
        raise ValueError("shots must be positive")
    if max_reported_solutions < 1:
        raise ValueError("max_reported_solutions must be positive")
    if backend not in ("compressed", "qiskit"):
        raise ValueError("backend must be compressed or qiskit")
    problem.check_size()
    if backend == "qiskit" and problem.n_qubits > 20:
        raise ValueError("Gate-level simulation is limited to 20 qubits; use --simulator compressed")
    if iterations is None:
        iterations = choose_iterations(problem)
    if iterations < 0:
        raise ValueError("iterations must be nonnegative")
    lookup = problem.lookup
    marked = problem.accepts_codes(lookup)
    solutions = np.flatnonzero(marked)
    m, n = len(solutions), problem.n_configurations
    alpha = np.arcsin(np.sqrt(m / n))
    if backend == "qiskit":
        preparation, step = build_blocks(problem)
        state = Statevector.from_instruction(preparation)
    else:
        state = FKGraphState(np.full(n, 1 / np.sqrt(n), dtype=complex),
                             lookup, problem.n_angle, problem.n_position)
    history = []
    for k in range(iterations + 1):
        actual = float(angle_probabilities(problem, state)[solutions].sum())
        expected = float(np.sin((2 * k + 1) * alpha) ** 2)
        history.append({"iterations": k, "simulated_success": actual,
                        "theoretical_success": expected})
        if step_callback is not None:
            step_callback(k, angle_probabilities(problem, state).copy(), iterations, actual)
        if k < iterations:
            if backend == "qiskit":
                state = state.evolve(step)
            else:
                # O_target, FK^dagger, D_theta, FK restricted to the FK subspace.
                state.amplitudes[marked] *= -1
                state.amplitudes = 2 * state.amplitudes.mean() - state.amplitudes

    probabilities = angle_probabilities(problem, state)
    if backend == "qiskit":
        state.seed(seed)
        raw_counts = {str(key): int(value) for key, value in state.sample_counts(shots).items()}
    else:
        rng = np.random.default_rng(seed)
        sampled = rng.choice(n, size=shots, p=probabilities / probabilities.sum())
        unique, counts = np.unique(sampled, return_counts=True)
        raw_counts = {format(int(a) | (int(lookup[a]) << problem.n_angle),
                             f"0{problem.n_qubits}b"): int(count)
                      for a, count in zip(unique, counts)}
    accepted_counts = {}
    successful_shots = 0
    for bits, count in raw_counts.items():
        basis = int(bits, 2)
        a = basis & (n - 1)
        position_code = basis >> problem.n_angle
        if problem.accepts(position_code):
            accepted_counts[a] = accepted_counts.get(a, 0) + count
            successful_shots += count

    good_probabilities = probabilities * marked
    success = float(good_probabilities.sum())
    conditional = good_probabilities / success if success > 1e-15 else np.zeros(n)
    rows = []
    for a in solutions[:max_reported_solutions]:
        a = int(a)
        rows.append({"angle_index": a,
                     "joint_indices": problem.joint_indices(a),
                     "angles_degrees": [float(angle) for angle in np.degrees(problem.angles(a))],
                     "true_position": list(problem.fk(a)),
                     "encoded_position": list(problem.decode_position(problem.position_code(a))),
                     "unconditional_probability": float(probabilities[a]),
                     "probability_given_accepted_position": float(conditional[a]),
                     "accepted_shots": accepted_counts.get(a, 0)})
    report = {"target": list(problem.target), "n_joints": problem.n_joints,
              "link_lengths": [1] * problem.n_joints, "coordinates": problem.coordinates,
              "simulator": backend, "position_register_widths": list(problem.position_widths),
              "maximum_coordinate_quantization_error": problem.quantization_error_bound,
              "angle_bits_per_joint": problem.angle_bits,
              "angle_step_degrees": 360 / problem.choices,
              "coordinate_step": 1 / problem.scale,
              "tolerance_on_encoded_position": problem.tolerance,
              "total_qubits": problem.n_qubits, "N_configurations": n, "M": m,
              "iterations": iterations, "success_probability": success,
              "shots": shots, "seed": seed, "successful_shots": successful_shots,
              "solutions": rows, "solutions_truncated": m > max_reported_solutions,
              "history": history, "raw_joint_counts": raw_counts}
    return state, report


def save_outputs(problem: Problem, report: dict, output: Path, export_circuit=True):
    output.mkdir(parents=True, exist_ok=True)
    (output / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if export_circuit:
        circuit = build_circuit(problem, report["iterations"])
        (output / "circuit.txt").write_text(
            str(circuit.draw(output="text", fold=120)), encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Draw the algorithm on register buses; the Qiskit diagram in circuit.txt
    # records every individual qubit. No optional Qiskit drawing library needed.
    from matplotlib.patches import FancyBboxPatch, Rectangle
    figure, ax = plt.subplots(figsize=(13.2, 3.3), layout="constrained")
    ax.set(xlim=(-1.3, 10.8), ylim=(-0.25, 2.5))
    ax.axis("off")
    for height in [1.5, 0.5]:
        ax.plot([-0.2, 10.65], [height, height], color="#475569", linewidth=1.5, zorder=0)
    ax.text(-1.2, 1.5, rf"$\theta$: {problem.n_angle} qubits" + "\n" + r"$|0\rangle$", va="center")
    position_label = "(x,y)" if problem.coordinates == "cartesian" else r"(r,\phi)"
    ax.text(-1.2, 0.5, rf"$p={position_label}$: {problem.n_position} qubits" + "\n" + r"$|0\rangle$", va="center")

    def box(center, label, height=None, color="#dbeafe"):
        lower = 0.28 if height is None else height - 0.23
        extent = 1.44 if height is None else 0.46
        ax.add_patch(FancyBboxPatch((center - 0.37, lower), 0.74, extent,
                                   boxstyle="round,pad=0.02", facecolor=color,
                                   edgecolor="#334155", zorder=2))
        ax.text(center, lower + extent / 2, label, ha="center", va="center", fontsize=11)

    box(0.6, r"$H^{\otimes n}$", 1.5)
    box(1.85, r"$U_{FK}$")
    box(3.3, r"$O_{p_*}$", 0.5, "#fef3c7")
    box(4.55, r"$U_{FK}^{\dagger}$")
    box(5.8, r"$D_{\theta}$", 1.5, "#dcfce7")
    box(7.05, r"$U_{FK}$")
    ax.add_patch(Rectangle((2.75, 0.0), 4.85, 2.0, facecolor="none",
                           edgecolor="#64748b", linestyle="--"))
    ax.text(5.17, 2.12, f"Repeat {report['iterations']} times", ha="center", fontsize=12)
    box(8.45, "M", 0.5, "#e2e8f0")
    box(9.7, "M", 1.5, "#e2e8f0")
    ax.text(8.45, -0.13, "1. position", ha="center", fontsize=10)
    ax.text(9.7, 2.12, "2. angles", ha="center", fontsize=10)
    ax.set_title("Grover inverse kinematics: reversible FK and angle diffusion", fontsize=14, pad=12)
    figure.savefig(output / "circuit.png", dpi=180, bbox_inches="tight")
    plt.close(figure)

    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.3), layout="constrained")
    for row in report["solutions"][:8]:
        a = row["angle_index"]
        cumulative = np.cumsum(problem.angles(a))
        x = np.r_[0, np.cumsum(np.cos(cumulative))]
        y = np.r_[0, np.cumsum(np.sin(cumulative))]
        label = ", ".join(f"{angle:g}" for angle in row["angles_degrees"]) + " deg"
        axes[0].plot(x, y, "o-", linewidth=2, alpha=0.8, label=label)
    axes[0].scatter(*problem.target, s=150, marker="*", color="black", zorder=4, label="Target")
    axes[0].set(xlabel="x", ylabel="y", title=f"{problem.n_joints}-joint unit-length arm (up to 8 solutions)", aspect="equal")
    axes[0].grid(alpha=0.25)
    axes[0].legend(fontsize=8)
    history = report["history"]
    axes[1].plot([r["iterations"] for r in history], [r["simulated_success"] for r in history],
                 "o-", linewidth=2.5, label=f"{report['simulator']} simulation")
    axes[1].set(xlabel="Grover iterations", ylabel="Probability of an accepted position",
                title="Amplitude amplification", ylim=(0, 1.03))
    axes[1].set_xticks([r["iterations"] for r in history])
    axes[1].grid(alpha=0.25)
    axes[1].legend(fontsize=8)
    figure.savefig(output / "solutions.png", dpi=180)
    plt.close(figure)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--joints", type=int, default=2)
    parser.add_argument("--angle-bits", type=int, default=2)
    parser.add_argument("--fraction-bits", type=int, default=0)
    parser.add_argument("--target", type=float, nargs=2, metavar=("X", "Y"),
                        help="Cartesian target; default (1,0) for odd joint counts, (1,1) for even")
    parser.add_argument("--coordinates", choices=["cartesian", "polar"], default="cartesian")
    parser.add_argument("--polar-angle-bits", type=int, help="Override automatic polar azimuth precision")
    parser.add_argument("--simulator", choices=["compressed", "qiskit"], default="compressed")
    parser.add_argument("--max-configurations", type=int, default=1 << 20)
    parser.add_argument("--max-reported-solutions", type=int, default=20)
    parser.add_argument("--export-circuit", action=argparse.BooleanOptionalAction, default=None,
                        help="Export Qiskit circuit; automatic for <=4096 configurations and <=20 qubits")
    parser.add_argument("--tolerance", type=float, default=1e-9,
                        help="Euclidean tolerance on encoded coordinates")
    parser.add_argument("--iterations", type=int, help="Override count; too many iterations can reduce success")
    parser.add_argument("--shots", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--output-dir", type=Path,
                        help="Default output/n_joints_<N>_<coordinates>_<simulator>")
    parser.add_argument("--visualize", action=argparse.BooleanOptionalAction, default=False,
                        help="Stream a two-joint run to the torus webpage; default off")
    parser.add_argument("--visualization-url", default="http://127.0.0.1:12783/")
    parser.add_argument("--visualization-delay", type=float, default=1.0)
    parser.add_argument("--visualization-timeout", type=float, default=30.0)
    parser.add_argument("--visualization-angles", type=float, nargs=2,
                        metavar=("THETA_DEG", "PHI_DEG"),
                        help="Optional reference angles in degrees; must produce --target")
    args = parser.parse_args()
    try:
        target = tuple(args.target) if args.target is not None else (1.0, float((args.joints + 1) % 2))
        problem = Problem(angle_bits=args.angle_bits, fraction_bits=args.fraction_bits,
                          target=target, tolerance=args.tolerance, n_joints=args.joints,
                          coordinates=args.coordinates, polar_angle_bits=args.polar_angle_bits,
                          max_configurations=args.max_configurations)
        problem.check_size()
        visualizer = None
        if args.visualize:
            from web_visualization import create_visualizer
            visualizer = create_visualizer(args, angle_bits=problem.angle_bits,
                                           target=problem.target, n_joints=problem.n_joints)
        iterations = choose_iterations(problem) if args.iterations is None else args.iterations
        _, report = simulate(problem, iterations, args.shots, args.seed,
                             backend=args.simulator, max_reported_solutions=args.max_reported_solutions,
                             step_callback=visualizer.send_step if visualizer else None)
        if visualizer:
            visualizer.finish()
            report["visualization"] = visualizer.report()
        output = args.output_dir or Path("output") / f"n_joints_{args.joints}_{args.coordinates}_{args.simulator}"
        export = args.export_circuit if args.export_circuit is not None else (
            problem.n_configurations <= 4096 and problem.n_qubits <= 20)
        report["circuit_exported"] = export
        save_outputs(problem, report, output, export)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Joints={problem.n_joints}, K={report['N_configurations']}, M={report['M']}, "
          f"qubits={report['total_qubits']}, iterations={iterations}, simulator={args.simulator}")
    for row in report["history"]:
        print(f"k={row['iterations']}: success={row['simulated_success']:.9f}; "
              f"theory={row['theoretical_success']:.9f}")
    for row in report["solutions"]:
        print(f"angles={row['angles_degrees']} deg, FK={row['true_position']}, "
              f"P(angles | accepted position)={row['probability_given_accepted_position']:.6f}, "
              f"accepted shots={row['accepted_shots']}")
    if report["solutions_truncated"]:
        print(f"Showing {len(report['solutions'])} of {report['M']} inverse solutions.")
    print(f"Accepted {report['successful_shots']}/{report['shots']} shots. Outputs: {output.resolve()}")


if __name__ == "__main__":
    main()
