"""Coherent FK/Grover position IK for configurable one-DOF-joint 3D arms.

Cartesian and spherical encodings share the same geometry and Euclidean
target predicate. The default robot has unit links, base yaw, then pitches.
Use --robot-file robots/franka_panda.json or another DH specification to
change geometry. This is a noiseless finite-grid demonstration, not an
end-to-end quantum speedup: FK lookup and solution counting both cost O(K).
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
import itertools
import json
import math
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.quantum_info import Statevector

from robot_models import RobotSpec


@dataclass(frozen=True)
class Problem:
    """Discrete IK problem; each robot joint owns exactly angle_bits qubits.

    Angles cover the complete [0,2*pi) circle without imposing joint limits.
    Position tolerance applies to DECODED coordinates. Returned solutions also
    report true FK error, which is necessary before using a rounded solution.
    """
    robot: RobotSpec = field(default_factory=RobotSpec.unit_arm)
    angle_bits: int = 2
    fraction_bits: int = 1
    target: tuple[float,float,float] | None = None
    tolerance: float = 0.1
    coordinates: str = "cartesian"
    azimuth_bits_override: int | None = None
    inclination_bits_override: int | None = None
    max_configurations: int = 1 << 20
    max_oracle_candidates: int = 1 << 20
    max_circuit_configurations: int = 4096

    def __post_init__(self):
        if not isinstance(self.robot,RobotSpec):
            raise ValueError("robot must be a RobotSpec")
        for name in ("angle_bits","max_configurations","max_oracle_candidates","max_circuit_configurations"):
            value=getattr(self,name)
            if not isinstance(value,int) or isinstance(value,bool) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not isinstance(self.fraction_bits,int) or not 0 <= self.fraction_bits <= 20:
            raise ValueError("fraction_bits must be an integer between 0 and 20")
        if self.coordinates not in ("cartesian","spherical"):
            raise ValueError("coordinates must be cartesian or spherical")
        for name in ("azimuth_bits_override","inclination_bits_override"):
            value=getattr(self,name)
            if value is not None and (not isinstance(value,int) or not 1 <= value <= 20):
                raise ValueError(f"{name} must be 1..20 or None")
        if not math.isfinite(self.tolerance) or self.tolerance < 0:
            raise ValueError("tolerance must be finite and nonnegative")
        if self.target is None:
            q=np.zeros(self.n_joints)
            if self.robot.kind == "yaw_pitch" and self.n_joints == 2:
                q[1]=math.pi/2   # Tutorial target (1,0,1), rather than vertical.
            object.__setattr__(self,"target",tuple(float(v) for v in self.robot.fk(q)))
        else:
            target=np.asarray(self.target,dtype=float)
            if target.shape != (3,) or not np.isfinite(target).all():
                raise ValueError("target must contain finite Cartesian x,y,z coordinates")
            object.__setattr__(self,"target",tuple(float(v) for v in target))
        if self.n_position > 62:
            raise ValueError("Position encoding exceeds the 62-bit signed integer lookup limit")

    @property
    def n_joints(self): return self.robot.n_joints
    @property
    def choices(self): return 1 << self.angle_bits
    @property
    def n_angle(self): return self.n_joints*self.angle_bits
    @property
    def n_configurations(self): return 1 << self.n_angle
    @property
    def scale(self): return 1 << self.fraction_bits
    @property
    def range_code(self): return int(math.ceil(self.robot.position_bound*self.scale))
    @property
    def coordinate_bits(self): return (2*self.range_code).bit_length()
    @property
    def azimuth_bits(self):
        # Allocate at most about a quarter of a linear grid step to each
        # angular displacement at the conservative maximum radius.
        return self.azimuth_bits_override or max(1,math.ceil(math.log2(4*math.pi*self.robot.position_bound*self.scale)))
    @property
    def inclination_bits(self):
        # This is the exponent for 2^e intervals on [0,pi], NOT register width.
        return self.inclination_bits_override or max(1,math.ceil(math.log2(2*math.pi*self.robot.position_bound*self.scale)))
    @property
    def inclination_intervals(self): return 1 << self.inclination_bits
    @property
    def position_widths(self):
        if self.coordinates == "cartesian":
            return (self.coordinate_bits,)*3
        # Inclination includes BOTH endpoints: codes 0..2^e require e+1 bits.
        return (self.range_code.bit_length(),self.azimuth_bits,self.inclination_bits+1)
    @property
    def position_names(self):
        return ("x","y","z") if self.coordinates == "cartesian" else ("radius","azimuth","inclination")
    @property
    def n_position(self): return sum(self.position_widths)
    @property
    def n_qubits(self): return self.n_angle+self.n_position
    @property
    def quantization_error_bound(self):
        if self.coordinates == "cartesian":
            return math.sqrt(3)/(2*self.scale)
        bound=self.robot.position_bound
        return (1/(2*self.scale)+2*bound*math.sin(math.pi/(2*(1<<self.azimuth_bits)))
                +2*bound*math.sin(math.pi/(4*self.inclination_intervals)))

    def check_size(self):
        if self.n_configurations > self.max_configurations:
            raise ValueError(f"Search has 2^{self.n_angle} configurations; limit is {self.max_configurations:,}")

    def joint_indices(self,index):
        return [(index>>(j*self.angle_bits))&(self.choices-1) for j in range(self.n_joints)]

    def angles(self,index):
        return tuple(2*math.pi*k/self.choices for k in self.joint_indices(index))

    def fk(self,index):
        return tuple(float(v) for v in self.robot.fk(self.angles(index)))

    @cached_property
    def fk_coordinates(self):
        self.check_size()
        output=np.empty((self.n_configurations,3),dtype=float)
        # Batching limits temporary (K,N) joint-angle and (K,4,4) transform RAM.
        for start in range(0,self.n_configurations,32768):
            end=min(start+32768,self.n_configurations)
            indices=np.arange(start,end,dtype=np.int64)
            q=np.column_stack([((indices>>(j*self.angle_bits))&(self.choices-1))*(2*math.pi/self.choices)
                               for j in range(self.n_joints)])
            output[start:end]=self.robot.fk(q)
        return output

    def _pack(self,components):
        code=np.zeros(np.shape(components[0]),dtype=np.int64)
        offset=0
        for component,width in zip(components,self.position_widths):
            code |= np.asarray(component,dtype=np.int64)<<offset
            offset+=width
        return code

    def _unpack(self,codes):
        code=np.asarray(codes,dtype=np.int64)
        parts=[]; offset=0
        for width in self.position_widths:
            parts.append((code>>offset)&((1<<width)-1))
            offset+=width
        return parts

    def encode_positions(self,positions):
        """Cartesian (x,y,z) or spherical (r,phi,chi), in little-endian fields.

        phi is azimuth on [0,2*pi); chi is inclination from +z on [0,pi].
        Origin and BOTH poles get canonical azimuth zero. This removes the
        many equivalent binary labels at spherical coordinate singularities.
        """
        p=np.asarray(positions,dtype=float)
        if p.shape[-1:] != (3,) or not np.isfinite(p).all():
            raise ValueError("Positions must have three finite components")
        r=np.linalg.norm(p,axis=-1)
        if np.any(r > self.robot.position_bound+1e-9):
            raise ValueError("Position is outside the conservative geometry bound")
        if self.coordinates == "cartesian":
            fields=np.rint(p*self.scale).astype(np.int64)+self.range_code
            return self._pack([fields[...,j] for j in range(3)])
        radial=np.rint(r*self.scale).astype(np.int64)
        phi=np.mod(np.arctan2(p[...,1],p[...,0]),2*math.pi)
        azimuth=np.rint(phi*(1<<self.azimuth_bits)/(2*math.pi)).astype(np.int64)%(1<<self.azimuth_bits)
        chi=np.arctan2(np.hypot(p[...,0],p[...,1]),p[...,2])
        inc=np.rint(chi*self.inclination_intervals/math.pi).astype(np.int64)
        inc=np.where(radial==0,0,inc)
        azimuth=np.where((radial==0)|(inc==0)|(inc==self.inclination_intervals),0,azimuth)
        return self._pack([radial,azimuth,inc])

    @cached_property
    def lookup(self): return self.encode_positions(self.fk_coordinates)
    def position_code(self,index): return int(self.encode_positions(np.asarray(self.fk(index))))

    def decode_positions(self,codes):
        first,second,third=self._unpack(codes)
        if self.coordinates == "cartesian":
            return np.stack([(v-self.range_code)/self.scale for v in (first,second,third)],axis=-1)
        r=first/self.scale
        phi=second*(2*math.pi/(1<<self.azimuth_bits))
        chi=third*(math.pi/self.inclination_intervals)
        return np.stack((r*np.sin(chi)*np.cos(phi),r*np.sin(chi)*np.sin(phi),r*np.cos(chi)),axis=-1)

    def decode_position(self,code): return tuple(float(v) for v in self.decode_positions(code))

    def accepts_codes(self,codes):
        codes=np.asarray(codes,dtype=np.int64)
        a,b,c=self._unpack(codes)
        valid=(codes>=0)&(codes<(1<<self.n_position))
        if self.coordinates == "cartesian":
            valid &= (a<=2*self.range_code)&(b<=2*self.range_code)&(c<=2*self.range_code)
        else:
            valid &= (a<=self.range_code)&(c<=self.inclination_intervals)
            valid &= (a!=0)|((b==0)&(c==0))
            valid &= ((c!=0)&(c!=self.inclination_intervals))|(b==0)
        distance=np.linalg.norm(self.decode_positions(codes)-np.asarray(self.target),axis=-1)
        return valid&(distance<=self.tolerance+1e-12)

    def accepts(self,code): return bool(self.accepts_codes(code))

    def marked_positions(self):
        """Build a geometric position predicate, never a list of IK answers.

        Restrict candidates by a Cartesian bounding box or spherical radius
        interval, then apply the SAME Euclidean ball test to either encoding.
        Enumeration is a teaching convenience, not efficient deployment.
        """
        epsilon=self.tolerance+1e-12
        if self.coordinates == "cartesian":
            ranges=[range(max(0,math.ceil((v-epsilon)*self.scale)+self.range_code),
                          min(2*self.range_code,math.floor((v+epsilon)*self.scale)+self.range_code)+1)
                    for v in self.target]
        else:
            r=math.dist(self.target,(0,0,0))
            ranges=[range(max(0,math.ceil((r-epsilon)*self.scale)),min(self.range_code,math.floor((r+epsilon)*self.scale))+1),
                    range(1<<self.azimuth_bits),range(self.inclination_intervals+1)]
        count=math.prod(len(r) for r in ranges)
        if count>self.max_oracle_candidates:
            raise ValueError("Position oracle candidate limit exceeded; use compressed simulation without circuit export, or reduce precision/tolerance")
        if count==0: return []
        fields=np.asarray(list(itertools.product(*ranges)),dtype=np.int64)
        candidates=self._pack([fields[:,j] for j in range(3)])
        return candidates[self.accepts_codes(candidates)].tolist()

    def solutions(self):
        # Counting M classically is deliberately exposed as O(K) demo setup.
        return np.flatnonzero(self.accepts_codes(self.lookup)).tolist()


def lower_to_basis(circuit):
    """Compile without assuming borrowed qubits start at zero.

    This preserves FK as a full XOR permutation on arbitrary register inputs,
    including nonzero position inputs. No hardware connectivity is assumed.
    """
    return transpile(circuit,basis_gates=["rz","sx","x","cx"],
                     optimization_level=1,seed_transpiler=7,qubits_initially_zero=False)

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
    if problem.n_configurations > problem.max_circuit_configurations:
        raise ValueError("FK circuit lookup exceeds max_circuit_configurations; use compressed simulation or explicitly increase that limit")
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
    names = problem.position_names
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
    started=perf_counter()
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
    # Independent physical verification is reporting/readout validation, not
    # part of O_target. Rounded labels can create false positives near a
    # tolerance boundary. A real device would verify just the sampled pose.
    true_errors=np.linalg.norm(problem.fk_coordinates-np.asarray(problem.target),axis=1)
    true_good=true_errors<=problem.tolerance+1e-12
    solutions = np.flatnonzero(marked)
    m, n = len(solutions), problem.n_configurations
    alpha = np.arcsin(np.sqrt(m / n))
    if backend == "qiskit":
        preparation, step = build_blocks(problem)
        preparation, step = lower_to_basis(preparation), lower_to_basis(step)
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
    verified_shots = 0
    for bits, count in raw_counts.items():
        basis = int(bits, 2)
        a = basis & (n - 1)
        position_code = basis >> problem.n_angle
        if problem.accepts(position_code):
            accepted_counts[a] = accepted_counts.get(a, 0) + count
            successful_shots += count
            if true_good[a]: verified_shots += count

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
                     "true_position_error": math.dist(problem.fk(a),problem.target),
                     "true_within_tolerance": math.dist(problem.fk(a),problem.target) <= problem.tolerance+1e-12,
                     "encoded_position": list(problem.decode_position(problem.position_code(a))),
                     "unconditional_probability": float(probabilities[a]),
                     "probability_given_accepted_position": float(conditional[a]),
                     "accepted_shots": accepted_counts.get(a, 0)})
    report = {"target": list(problem.target), "n_joints": problem.n_joints,
              "robot": problem.robot.to_dict(), "joint_limits_enabled": False,
              "coordinates": problem.coordinates,
              "simulator": backend, "position_register_widths": list(problem.position_widths),
              "maximum_coordinate_quantization_error": problem.quantization_error_bound,
              "angle_bits_per_joint": problem.angle_bits,
              "angle_step_degrees": 360 / problem.choices,
              "coordinate_step": 1 / problem.scale,
              "tolerance_on_encoded_position": problem.tolerance,
              "total_qubits": problem.n_qubits, "N_configurations": n, "M": m,
              "iterations": iterations, "success_probability": success,
              "shots": shots, "seed": seed, "successful_shots": successful_shots,
              "verified_true_ik_shots": verified_shots,
              "verified_accepted_probability": float(probabilities[marked&true_good].sum()),
              "marked_false_positive_count": int(np.count_nonzero(marked&~true_good)),
              "solutions": rows, "solutions_truncated": m > max_reported_solutions,
              "history": history, "raw_joint_counts": raw_counts}
    report["resources"]={"angle_qubits":problem.n_angle,"position_qubits":problem.n_position,
        "full_statevector_payload_bytes":16*(1<<problem.n_qubits),
        "compressed_core_payload_bytes":24*n,"fk_coordinate_table_payload_bytes":problem.fk_coordinates.nbytes}
    report["actual_max_fk_encoding_error"]=float(np.linalg.norm(problem.fk_coordinates-problem.decode_positions(lookup),axis=1).max())
    report["maximum_true_error_for_accepted_position"]=problem.tolerance+problem.quantization_error_bound
    report["limitations"]=["FK lookup and M counting enumerate all K configurations.",
        "Position-only IK; orientation/collision/dynamics constraints are absent.",
        "Noiseless simulation and logical qubits; no hardware runtime or speedup claim."]
    if backend == "qiskit":
        counts=Counter(preparation.count_ops())
        for gate,count in step.count_ops().items(): counts[gate]+=iterations*count
        report["resources"]["compiled_operations"]=dict(counts)
    report["cpu_wall_seconds_including_setup_and_sampling"]=perf_counter()-started
    return state, report


def save_outputs(problem,report,output,export_circuit=True,export_qasm=False):
    """Save auditable data, actual circuit text, and the 3D arm configurations.

    Compressed runs can be useful when a huge lookup circuit is impractical.
    In that case the diagram is a register-level specification, and JSON
    explicitly says whether actual gates were exported.
    """
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    report["circuit_exported"]=bool(export_circuit)
    report["qasm_exported"]=bool(export_qasm)
    if export_circuit or export_qasm:
        circuit=build_circuit(problem,report["iterations"],measure=True)
        (output/"circuit.txt").write_text(str(circuit.draw("text",fold=120)),encoding="utf-8")
        report["resources"]["high_level_operations"]=dict(circuit.count_ops())
        if export_qasm:
            from qiskit import qasm3
            if problem.n_qubits>20:
                raise ValueError("Compiled QASM export is limited to 20 logical qubits in this tutorial")
            compiled=lower_to_basis(circuit)
            (output/"circuit.qasm").write_text(qasm3.dumps(compiled),encoding="utf-8")
            report["resources"]["qasm_compiled_operations"]=dict(compiled.count_ops())
    (output/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Rectangle

    figure,ax=plt.subplots(figsize=(12,3.3),layout="constrained")
    ax.set(xlim=(-2.6,10.4),ylim=(-.2,2.6)); ax.axis("off")
    for y in (.6,1.65): ax.plot([0,10.1],[y,y],color="#334155",zorder=0)
    ax.text(-.2,1.65,f"Angles: {problem.n_angle} qubits\n{problem.n_joints} one-DOF joints",ha="right",va="center",fontsize=10)
    ax.text(-.2,.6,f"{', '.join(problem.position_names)}\n{problem.position_widths}: {problem.n_position} qubits",ha="right",va="center",fontsize=9)
    ax.add_patch(Rectangle((2.4,.05),4.55,2.18,facecolor="#eef4f8",edgecolor="#adc1d0",zorder=-1))
    def gate(x,text,level="both"):
        y=1.125 if level=="both" else (1.65 if level=="angle" else .6)
        h=1.66 if level=="both" else .60
        ax.add_patch(FancyBboxPatch((x-.38,y-h/2),.76,h,boxstyle="round,pad=.02",facecolor="white",edgecolor="#3064b0",lw=1.4))
        ax.text(x,y,text,ha="center",va="center",fontsize=10)
    gate(.5,r"$H^{\otimes A}$","angle"); gate(1.6,"FK")
    gate(2.9,r"$O_t$","pos"); gate(4.05,r"FK$^\dagger$")
    gate(5.2,r"$D_\theta$","angle"); gate(6.4,"FK")
    gate(8.0,r"$M_p$","pos"); gate(9.45,r"$M_\theta$","angle")
    ax.text(4.7,2.4,f"Repeat {report['iterations']} times",ha="center",fontsize=11)
    ax.text(8.0,-.11,"Measure position first",ha="center",fontsize=9)
    ax.text(9.45,2.4,"Then angles",ha="center",fontsize=9)
    ax.set_title(f"3D {problem.coordinates} FK / Grover IK",loc="left",fontsize=14)
    figure.savefig(output/"circuit.png",dpi=180,bbox_inches="tight"); plt.close(figure)

    figure=plt.figure(figsize=(11.5,4.8),layout="constrained")
    ax=figure.add_subplot(121,projection="3d"); bx=figure.add_subplot(122)
    all_points=[]
    for row in report["solutions"][:8]:
        points=problem.robot.frame_points(problem.angles(row["angle_index"]))
        all_points.append(points)
        ax.plot(*points.T,"o-",lw=1.8,alpha=.8,label=" / ".join(f"{v:g}" for v in row["angles_degrees"])+"°")
    ax.scatter(*problem.target,marker="*",s=100,color="black",label="Target")
    all_points.append(np.asarray([problem.target]))
    extent=np.vstack(all_points)
    center=(extent.max(axis=0)+extent.min(axis=0))/2
    half=max(.2,float(np.ptp(extent,axis=0).max())/2)*1.15
    ax.set(xlim=(center[0]-half,center[0]+half),ylim=(center[1]-half,center[1]+half),zlim=(center[2]-half,center[2]+half),
           xlabel="x",ylabel="y",zlabel="z",title=f"{problem.robot.name}\nFrame origins, up to 8 configurations")
    ax.set_box_aspect((1,1,1)); ax.legend(fontsize=7,loc="upper left")
    history=report["history"]
    bx.plot([r["iterations"] for r in history],[r["simulated_success"] for r in history],"o-",lw=2,color="#0d857d")
    bx.set(xlabel="Grover iterations",ylabel="Accepted-position probability",ylim=(0,1.04),title="Exact noiseless amplification")
    bx.set_xticks([r["iterations"] for r in history]); bx.grid(alpha=.2)
    figure.savefig(output/"solutions.png",dpi=180); plt.close(figure)


def main(default_coordinates="cartesian"):
    """CLI shared by the separate Cartesian and spherical entry points."""
    if hasattr(sys.stdout,"reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--joints",type=int,help="Number of default unit yaw/pitch joints; must match a robot file if supplied")
    parser.add_argument("--robot-file",type=Path,help="JSON robot geometry; arbitrary standard/modified DH or yaw_pitch chain")
    parser.add_argument("--angle-bits",type=int,default=2)
    parser.add_argument("--fraction-bits",type=int,help="Default 1 for built-in unit chain, 4 for a supplied robot file")
    parser.add_argument("--target",type=float,nargs=3,metavar=("X","Y","Z"),help="Cartesian target; default known reachable reference pose")
    parser.add_argument("--tolerance",type=float,default=.1,help="Euclidean tolerance on decoded position")
    parser.add_argument("--coordinates",choices=("cartesian","spherical"),default=default_coordinates)
    parser.add_argument("--azimuth-bits",type=int,help="Override automatic cyclic azimuth precision")
    parser.add_argument("--inclination-bits",type=int,help="Use 2^e intervals on [0,pi], stored in e+1 qubits")
    parser.add_argument("--simulator",choices=("compressed","qiskit"),default="compressed")
    parser.add_argument("--iterations",type=int)
    parser.add_argument("--shots",type=int,default=4096); parser.add_argument("--seed",type=int,default=7)
    parser.add_argument("--max-configurations",type=int,default=1<<20)
    parser.add_argument("--max-circuit-configurations",type=int,default=4096)
    parser.add_argument("--max-reported-solutions",type=int,default=20)
    parser.add_argument("--export-circuit",action=argparse.BooleanOptionalAction,default=None)
    parser.add_argument("--export-qasm",action="store_true",help="Also compile/export measured OpenQASM 3; can be expensive")
    parser.add_argument("--output-dir",type=Path)
    parser.add_argument("--visualize",action=argparse.BooleanOptionalAction,default=False,
                        help="Stream each exact Grover step to the local 3D MuJoCo viewer")
    parser.add_argument("--visualization-url",default="http://127.0.0.1:12783/")
    parser.add_argument("--visualization-delay",type=float,default=1.0)
    parser.add_argument("--visualization-timeout",type=float,default=30.0)
    args=parser.parse_args()
    try:
        robot=RobotSpec.from_file(args.robot_file) if args.robot_file else RobotSpec.unit_arm(args.joints or 2)
        if args.joints is not None and args.joints != robot.n_joints:
            raise ValueError("--joints must match the robot specification")
        fraction=args.fraction_bits if args.fraction_bits is not None else (4 if args.robot_file else 1)
        problem=Problem(robot=robot,angle_bits=args.angle_bits,fraction_bits=fraction,
                        target=None if args.target is None else tuple(args.target),tolerance=args.tolerance,
                        coordinates=args.coordinates,azimuth_bits_override=args.azimuth_bits,
                        inclination_bits_override=args.inclination_bits,max_configurations=args.max_configurations,
                        max_circuit_configurations=args.max_circuit_configurations)
        visualizer = None
        if args.visualize:
            from web_visualization import create_visualizer
            visualizer = create_visualizer(args, problem=problem)
        _,report=simulate(problem,args.iterations,args.shots,args.seed,args.simulator,args.max_reported_solutions,
                          step_callback=visualizer.send_step if visualizer else None)
        if visualizer:
            visualizer.finish()
            report['visualization'] = visualizer.report()
        # Export high-level gates automatically only for small register/search sizes.
        export=args.export_circuit if args.export_circuit is not None else (
            problem.n_configurations<=problem.max_circuit_configurations and problem.n_qubits<=20)
        output=args.output_dir or Path(__file__).resolve().parent/"output"/f"{robot.kind}_{robot.n_joints}j_{args.coordinates}_{args.simulator}"
        save_outputs(problem,report,output,export,args.export_qasm)
    except (ValueError,OSError,json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"Robot={robot.name}; joints={problem.n_joints}; coordinates={problem.coordinates}")
    print(f"K={report['N_configurations']}, M={report['M']}, qubits={problem.n_qubits}, iterations={report['iterations']}, simulator={args.simulator}")
    print(f"Decoded-target success={report['success_probability']:.9f}; accepted {report['successful_shots']}/{args.shots} shots")
    print(f"True-FK verified accepted probability={report['verified_accepted_probability']:.9f}; verified {report['verified_true_ik_shots']}/{args.shots} shots")
    print(f"Target={problem.target}; encoded-position tolerance={problem.tolerance}")
    for row in report["solutions"]:
        print(f"Angles={row['angles_degrees']} deg; FK={row['true_position']}; true error={row['true_position_error']:.6g}")
    print(f"Output: {output.resolve()}")


if __name__ == "__main__": main()


