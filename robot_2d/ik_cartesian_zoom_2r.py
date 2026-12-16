"""Cartesian 2R Grover IK with repeated, fixed-angle-bit region refinement.

Run: py -3.13 ik_cartesian_zoom_2r.py --target 0.2 1.8 --zoom-depth 4
Each run has 2**angle_bits values per joint. Two accepted angle-pair outcomes
above --probability-threshold bound the next grid. zoom_depth counts refinements
AFTER the initial full-turn run. Restricted grids include both endpoints.
Thresholds use unconditional sampled angle-pair frequencies by default; exact
simulator probabilities are optional. Runs stop if the threshold is not met
or the selected bounds cannot shrink further. Position precision stays fixed.
When necessary, --auto-tolerance minimally widens the position predicate to
include at least two grid configurations; --no-auto-tolerance disables this.
Dependencies: Qiskit >=2, NumPy. No other workspace module is imported.
This noiseless lookup demonstration provides NO end-to-end quantum speedup.
"""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import platform
import statistics
import sys
from time import perf_counter

import numpy as np
import qiskit
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.quantum_info import Statevector

# All-to-all logical basis, with no device coupling map or noise model.
# Lowering MCX before simulation avoids forming a huge dense MCX matrix.
BASIS = ["rz", "sx", "x", "cx"]


@dataclass(frozen=True)
class Config:
    angle_bits: int = 2        # Per joint: 0, 90, 180, 270 degrees by default.
    fraction_bits: int = 2     # Linear coordinate/radius spacing = 1/4.
    target: tuple[float, float] = (1.0, 1.0)  # Always Cartesian input.
    tolerance: float = 0.1     # Euclidean tolerance on DECODED position.
    zoom_depth: int = 3        # Initial run, followed by up to this many zooms.
    probability_threshold: float = 0.1
    selection_source: str = "shots"  # Shot counts can also come from hardware.
    auto_tolerance: bool = True
    # Unwrapped radians allow a small interval to cross the 360-degree seam.
    angle_ranges: tuple[tuple[float, float], tuple[float, float]] = (
        (0.0, math.tau), (0.0, math.tau))

    def __post_init__(self):
        if (type(self.angle_bits) is not int or type(self.fraction_bits) is not int
                or not 1 <= self.angle_bits <= 4 or not 0 <= self.fraction_bits <= 4):
            raise ValueError("Use 1..4 angle bits and 0..4 fractional bits in this small demo")
        if len(self.target) != 2 or not np.isfinite(self.target).all():
            raise ValueError("Target must contain two finite Cartesian coordinates")
        if not math.isfinite(self.tolerance) or self.tolerance < 0:
            raise ValueError("Tolerance must be finite and nonnegative")
        if type(self.zoom_depth) is not int or self.zoom_depth < 0:
            raise ValueError("Zoom depth must be a nonnegative integer")
        if (not math.isfinite(self.probability_threshold)
                or not 0 <= self.probability_threshold < 1):
            raise ValueError("Probability threshold must be finite and in [0, 1)")
        if self.selection_source not in ("shots", "probabilities"):
            raise ValueError("Selection source must be shots or probabilities")
        if len(self.angle_ranges) != 2 or any(
                len(bounds) != 2 or not all(map(math.isfinite, bounds))
                or not 0 <= bounds[1] - bounds[0] <= math.tau
                for bounds in self.angle_ranges):
            raise ValueError("Each joint needs finite, ordered radian bounds spanning at most 2*pi")

        if self.total_qubits > 20:
            raise ValueError("This full-statevector demonstration is limited to 20 qubits")

    @property
    def choices(self):
        return 1 << self.angle_bits

    @property
    def angle_qubits(self):
        return 2 * self.angle_bits

    @property
    def configurations(self):
        return 1 << self.angle_qubits

    @property
    def scale(self):
        return 1 << self.fraction_bits

    @property
    def position_widths(self):
        width = (4*self.scale).bit_length()
        return width,width

    @property
    def position_qubits(self):
        return sum(self.position_widths)

    @property
    def total_qubits(self):
        return self.angle_qubits + self.position_qubits

    @property
    def error_bound(self):
        return math.sqrt(2)/(2*self.scale)


def joint_angles(index: int, config: Config) -> tuple[float, float]:
    """Decode a fixed-width index within this run's unwrapped radian ranges.

    A full turn excludes its duplicated endpoint. A restricted interval includes
    both selected endpoints, so narrowing cannot discard those configurations.
    """
    if type(index) is not int or not 0 <= index < config.configurations:
        raise ValueError("Angle index is outside this run's grid")
    k1 = index & (config.choices - 1)
    k2 = index >> config.angle_bits
    result = []
    for k, (low, high) in zip((k1, k2), config.angle_ranges):
        denominator = config.choices if high - low == math.tau else config.choices - 1
        result.append(low + (high - low) * k / denominator)
    return tuple(result)


def forward_kinematics(theta1: float, theta2: float) -> tuple[float, float]:
    """Unit links; theta2 is relative to link 1, not an absolute direction."""
    return (math.cos(theta1) + math.cos(theta1 + theta2),
            math.sin(theta1) + math.sin(theta1 + theta2))


def encode_position(position: tuple[float, float], config: Config) -> int:
    """Bias signed [-2,+2] coordinates; low position bits are x, high are y.
    Nearest-even rounding is used. Retaining both endpoints requires f+3 bits.
    """
    x,y = position
    cx,cy = round(x*config.scale)+2*config.scale, round(y*config.scale)+2*config.scale
    return cx | (cy << config.position_widths[0])


def decode_position(code: int, config: Config) -> tuple[float, float]:
    width = config.position_widths[0]
    x_code,y_code = code & ((1<<width)-1), code >> width
    return ((x_code-2*config.scale)/config.scale,
            (y_code-2*config.scale)/config.scale)


def valid_position_code(code: int, config: Config) -> bool:
    width = config.position_widths[0]
    return (0 <= code < (1<<config.position_qubits)
            and (code & ((1<<width)-1)) <= 4*config.scale
            and (code >> width) <= 4*config.scale)


def target_accepts(code: int, config: Config) -> bool:
    """Same geometric predicate in both files; no inverse solution is stored here."""
    if not valid_position_code(code, config):
        return False
    x, y = decode_position(code, config)
    return math.hypot(x - config.target[0], y - config.target[1]) <= config.tolerance + 1e-12


def fk_table(config: Config) -> np.ndarray:
    """Demonstration lookup: O(K) rows, NOT a scalable arithmetic FK oracle.

    uint64 payload is 8*K bytes. Python/Qiskit circuit objects use extra RAM.
    Compiling this table eliminates an end-to-end search speedup in this demo.
    A deployment should evaluate FK coherently with reversible arithmetic.
    """
    return np.array([encode_position(forward_kinematics(*joint_angles(a, config)), config)
                     for a in range(config.configurations)], dtype=np.uint64)


def phase_flip_basis(circuit: QuantumCircuit, qubits: list, code: int):
    """Flip one basis state's phase, using zero-controls and H-MCX-H.

    X gates turn each required zero control into a one control; the final X
    gates restore every bit. This changes phase only, without measuring.
    """
    zeros = [q for bit, q in enumerate(qubits) if not ((code >> bit) & 1)]
    for q in zeros:
        circuit.x(q)
    if len(qubits) == 1:
        circuit.z(qubits[0])
    else:
        circuit.h(qubits[-1])
        circuit.mcx(qubits[:-1], qubits[-1])
        circuit.h(qubits[-1])
    for q in zeros:
        circuit.x(q)


def build_fk(config: Config) -> QuantumCircuit:
    """U_FK |a>|p> = |a>|p XOR table[a]> on ALL input basis states.

    Angle bits are preserved. Consequently many-to-one FK remains reversible
    and the circuit is its own inverse, including for nonzero position inputs.
    No nonunitary initialize operations or measurements occur inside FK.
    """
    qc = QuantumCircuit(config.total_qubits, name="FK")
    angles = list(qc.qubits[:config.angle_qubits])
    output = list(qc.qubits[config.angle_qubits:])
    for index, raw_code in enumerate(fk_table(config)):
        code = int(raw_code)
        if code == 0:
            continue
        zeros = [q for bit, q in enumerate(angles) if not ((index >> bit) & 1)]
        for q in zeros:
            qc.x(q)
        for bit, q in enumerate(output):
            if (code >> bit) & 1:
                qc.mcx(angles, q)
        for q in zeros:
            qc.x(q)
    return qc


def marked_position_codes(config: Config) -> list[int]:
    # Enumeration is small here (1024 position codes with the defaults).
    # Replace it with a reversible distance/comparison circuit for deployment.
    return [p for p in range(1 << config.position_qubits) if target_accepts(p, config)]


def build_phase_oracle(config: Config) -> QuantumCircuit:
    """O_target |p> = (-1)^predicate(p)|p>; operates on position alone."""
    qc = QuantumCircuit(config.position_qubits, name="O_target")
    for code in marked_position_codes(config):
        phase_flip_basis(qc, list(qc.qubits), code)
    return qc


def build_diffuser(n_angle: int) -> QuantumCircuit:
    """D = 2|s><s| - I on angles, where |s> is the uniform angle state."""
    qc = QuantumCircuit(n_angle, name="D_theta")
    qc.h(range(n_angle))
    phase_flip_basis(qc, list(qc.qubits), 0)
    qc.h(range(n_angle))
    # phase_flip_basis(0) gives I-2|0><0|; this global phase gives the stated D.
    qc.global_phase = math.pi
    return qc


def solution_indices(config: Config) -> list[int]:
    return [a for a, code in enumerate(fk_table(config)) if target_accepts(int(code), config)]


def choose_iterations(config: Config) -> int:
    # Counting M classically is ONLY for this 16-configuration demonstration.
    # Unknown-M amplitude amplification (BBHT) must replace this in deployment.
    m = len(solution_indices(config))
    if m == 0:
        raise ValueError("No marked configuration. Adjust the grid, precision, target, or tolerance")
    alpha = math.asin(math.sqrt(m / config.configurations))
    return int(math.floor(math.pi / (4 * alpha)))


def build_circuit(config: Config, iterations: int | None = None,
                  measure: bool = True) -> QuantumCircuit:
    """Prepare FK correlations, amplify solutions, then measure p before theta."""
    if iterations is None:
        iterations = choose_iterations(config)
    if iterations < 0:
        raise ValueError("Iterations must be nonnegative")
    theta1 = QuantumRegister(config.angle_bits, "theta1")
    theta2 = QuantumRegister(config.angle_bits, "theta2")
    names = ("x", "y")
    positions = [QuantumRegister(width, name)
                 for width, name in zip(config.position_widths, names)]
    qc = QuantumCircuit(theta1, theta2, *positions, name="cartesian_zoom_2R_IK")
    angle = list(theta1) + list(theta2)
    pos = [q for register in positions for q in register]
    fk = build_fk(config).to_gate(label="FK")
    oracle = build_phase_oracle(config).to_gate(label="O_target")
    diffuse = build_diffuser(config.angle_qubits).to_gate(label="D_theta")
    qc.h(angle)                 # Uniform superposition of all discrete angles.
    qc.append(fk, angle + pos)   # Creates sum_a |a>|FK(a)>; already entangled.
    for _ in range(iterations):
        qc.append(oracle, pos)             # Mark good positions without measuring.
        qc.append(fk.inverse(), angle+pos) # Restore position to |0> before diffusion.
        qc.append(diffuse, angle)          # Interference amplifies GOOD ANGLES.
        qc.append(fk, angle+pos)           # Restore deterministic FK correlations.
    if measure:
        ca = ClassicalRegister(config.angle_qubits, "c_theta")
        cp = ClassicalRegister(config.position_qubits, "c_position")
        qc.add_register(ca, cp)
        qc.measure(pos, cp)    # First measurement: decoded robot position.
        qc.measure(angle, ca)  # Second measurement: an associated angle pair.
    return qc


def build_grover_step(config: Config) -> QuantumCircuit:
    """One complete step, without initial H/FK or measurements."""
    qc = QuantumCircuit(config.total_qubits, name="Grover_step")
    angles = list(qc.qubits[:config.angle_qubits])
    position = list(qc.qubits[config.angle_qubits:])
    fk = build_fk(config).to_gate(label="FK")
    qc.append(build_phase_oracle(config).to_gate(label="O_target"), position)
    qc.append(fk.inverse(), angles + position)
    qc.append(build_diffuser(config.angle_qubits).to_gate(label="D_theta"), angles)
    qc.append(fk, angles + position)
    return qc


def lower_to_basis(circuit: QuantumCircuit) -> QuantumCircuit:
    """A reproducible logical compilation; this is NOT a hardware resource estimate."""
    # Qiskit's default qubits_initially_zero=True can specialize a reusable
    # FK block to zero-valued borrowed ancillas. Disabling that assumption is
    # essential for preserving its FULL unitary on arbitrary register inputs.
    return transpile(circuit, basis_gates=BASIS, optimization_level=1,
                     seed_transpiler=7, qubits_initially_zero=False)


def compressed_reference(config: Config, iterations: int):
    """Exact independent model of amplitudes on |a>|FK(a)> after complete steps.

    It needs K complex amplitudes and K position labels, not 2^q amplitudes.
    It is used to verify the full circuit, not as a quantum hardware timing.
    """
    table = fk_table(config)
    good = np.array([target_accepts(int(p), config) for p in table])
    amplitudes = np.full(config.configurations, 1/math.sqrt(config.configurations), dtype=complex)
    alpha = math.asin(math.sqrt(int(good.sum()) / config.configurations))
    history = []
    for k in range(iterations + 1):
        history.append({"iterations": k,
                        "compressed_probability": float(np.abs(amplitudes[good]) @ np.abs(amplitudes[good])),
                        "theory_probability": math.sin((2*k+1)*alpha)**2})
        if k < iterations:
            amplitudes[good] *= -1
            amplitudes = 2*amplitudes.mean()-amplitudes
    return amplitudes, table, good, history


def classical_inverse_kinematics(target: tuple[float, float]):
    """Exact geometric 2R baseline; a constant number of scalar math operations.

    Both elbow branches are returned modulo 2*pi. At the origin theta1 is
    arbitrary, so choose theta1=0 and theta2=pi. This is a much stronger
    baseline than enumerating the angle grid.
    """
    x, y = target
    radius2 = x*x+y*y
    if radius2 > 4+1e-12:
        return []
    if radius2 < 1e-24:
        return [(0.0, math.pi)]
    cosine2 = max(-1.0, min(1.0, (radius2-2)/2))
    elbow = math.acos(cosine2)
    return [((math.atan2(y,x)-math.atan2(math.sin(t2),1+math.cos(t2))) % (2*math.pi),
             t2 % (2*math.pi)) for t2 in (elbow, -elbow)]


def process_peak_working_set_bytes():
    """Windows process-lifetime peak resident memory, including imported libraries.

    This is separate from statevector PAYLOAD and not an incremental simulation
    peak. It is captured before plotting; returns None on other platforms.
    """
    if sys.platform != "win32":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("cb",ctypes.c_ulong),("PageFaultCount",ctypes.c_ulong)] + [
            (name,ctypes.c_size_t) for name in ["PeakWorkingSetSize","WorkingSetSize",
             "QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage",
             "QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage"]]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    success = psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),
                                        ctypes.byref(counters), counters.cb)
    return int(counters.PeakWorkingSetSize) if success else None


def run_experiment(config: Config, shots=4096, seed=7, timing_repeats=3,
                   step_callback=None):
    """Run actual Qiskit statevector simulation and independently verify it.

    Timings are local CPU wall times, NOT execution times on a quantum computer.
    Compilation uses all-to-all connectivity; physical routing, fault tolerance,
    shots on hardware, and T-gate synthesis are outside these measurements.
    """
    if shots < 1 or timing_repeats < 1:
        raise ValueError("Shots and timing repeats must be positive")
    
    start = perf_counter()
    indices = solution_indices(config)
    accepted_mask = np.zeros(config.configurations, dtype=bool)
    accepted_mask[indices] = True
    iterations = choose_iterations(config)
    preprocess_seconds = perf_counter()-start

    samples = {name:[] for name in ("build","compile","statevector","sampling")}
    callback_seconds = 0.0

    for repeat in range(timing_repeats):
        start = perf_counter()
        circuit = build_circuit(config, iterations, measure=False)
        samples["build"].append(perf_counter()-start)
        start = perf_counter()
        compiled = lower_to_basis(circuit)
        if step_callback is not None and repeat == 0:
            # Only the first timing repetition is streamed. Evolve actual
            # compiled gates one Grover step at a time, without measuring.
            prepared = lower_to_basis(build_circuit(config, 0, measure=False))
            step = lower_to_basis(build_grover_step(config))
        samples["compile"].append(perf_counter()-start)
        start = perf_counter()
        
        if step_callback is None or repeat != 0:
            state = Statevector.from_instruction(compiled)
        else:
            state = Statevector.from_instruction(prepared)
            for k in range(iterations + 1):
                probabilities = state.probabilities().reshape(-1, config.configurations).sum(axis=0)
                callback_start = perf_counter()
                step_callback(k, probabilities.copy(), iterations,
                              float(probabilities[accepted_mask].sum()))
                callback_seconds += perf_counter() - callback_start
                if k < iterations:
                    state = state.evolve(step)
        # Web pacing and HTTP are excluded from the quantum simulation time.
        elapsed = perf_counter()-start
        samples["statevector"].append(elapsed - (callback_seconds if repeat == 0 else 0.0))
        state.seed(seed)
        start = perf_counter()
        counts = {str(k):int(v) for k,v in state.sample_counts(shots).items()}
        samples["sampling"].append(perf_counter()-start)

    reference, table, good, history = compressed_reference(config, iterations)
    expected = np.zeros_like(state.data)
    destination = np.arange(config.configurations, dtype=np.uint64) | (table << config.angle_qubits)
    expected[destination.astype(np.int64)] = reference
    # Comparison checks phases too, not just success probabilities.
    np.testing.assert_allclose(state.data, expected, atol=1e-9, rtol=1e-9)
    joint = state.probabilities().reshape(-1, config.configurations)
    accepted = joint[marked_position_codes(config)].sum(axis=0)
    probability = float(accepted.sum())
    np.testing.assert_allclose(probability, history[-1]["theory_probability"], atol=1e-9)
    conditional = accepted/probability
    accepted_counts = {a:0 for a in indices}
    for bits,count in counts.items():
        basis = int(bits,2)
        angle_index = basis & (config.configurations-1)
        position_code = basis >> config.angle_qubits
        if target_accepts(position_code,config):
            accepted_counts[angle_index] = accepted_counts.get(angle_index,0)+count

    # Use bulk timings so timer overhead does not dominate a microsecond-scale
    # analytic baseline. These estimates are descriptive, not a hardware claim.
    classical_batches = []
    for _ in range(5):
        start = perf_counter()
        for _ in range(10000):
            classical_inverse_kinematics(config.target)
        classical_batches.append((perf_counter()-start)/10000)
    error = [math.dist(forward_kinematics(*joint_angles(a,config)),
                       decode_position(int(table[a]),config)) for a in range(config.configurations)]
    rows = [{"angle_index":a, "angles_degrees":list(map(math.degrees,joint_angles(a,config))),
             "true_cartesian_position":list(forward_kinematics(*joint_angles(a,config))),
             "decoded_cartesian_position":list(decode_position(int(table[a]),config)),
             "position_code":int(table[a]), "unconditional_probability":float(joint[:,a].sum()),
             "conditional_probability":float(conditional[a]), "accepted_shots":accepted_counts[a]}
            for a in indices]
    report = {"encoding":"cartesian", "configuration":asdict(config),
        "environment":{"python":platform.python_version(),"qiskit":qiskit.__version__,
                       "numpy":np.__version__,"platform":platform.platform()},
        "search":{"K":config.configurations,"M":len(indices),"grover_iterations":iterations,
                  "success_probability":probability,"successful_shots":sum(accepted_counts.values()),
                  "shots":shots,"seed":seed,"history":history,"solutions":rows,"counts":counts},
        "resources":{"angle_qubits":config.angle_qubits,"position_widths":list(config.position_widths),
            "position_qubits":config.position_qubits,"total_logical_qubits":config.total_qubits,
            "full_statevector_payload_bytes":int(state.data.nbytes),
            "lookup_uint64_payload_bytes":int(table.nbytes),
            "compressed_core_payload_bytes":int(reference.nbytes+table.nbytes),
            "phase_marked_position_codes":len(marked_position_codes(config)),
            "fk_logical_operations":dict(build_fk(config).count_ops()),
            "expanded_circuit_operations":dict(circuit.decompose(reps=1).count_ops()),
            "compiled_operations":dict(compiled.count_ops()),"compiled_depth":compiled.depth(),
            "compiled_qubits":compiled.num_qubits,
            "process_lifetime_peak_working_set_bytes":process_peak_working_set_bytes()},
        "precision":{"actual_max_fk_table_position_error":max(error),
                     "conservative_position_error_bound":config.error_bound,
                     "true_error_bound_for_accepted_position":config.tolerance+config.error_bound},
        "timings":{"repeats":timing_repeats,"preprocess_seconds":preprocess_seconds,
            "median_seconds":{key:statistics.median(value) for key,value in samples.items()},
            "all_seconds":samples,"analytic_2r_median_seconds_per_target":statistics.median(classical_batches)},
        "verification":{"amplitudes_match_compressed_reference":True,
                        "success_matches_grover_theory":True},
        "limitations":["FK and position predicate use demonstration lookup tables.",
            "M is enumerated classically before choosing iterations.",
            "No noise, hardware routing, or fault-tolerant overhead is simulated.",
            "Statevector payload is not total process RAM; timings are CPU simulator times."]}
    if step_callback is not None:
        report["timings"]["visualization_callback_seconds"] = callback_seconds
    return report, circuit, state


def select_zoom_candidates(config: Config, probabilities, accepted_indices=None) -> list[int]:
    """Select at most two accepted *angle pairs* above the absolute threshold.

    Grover gives all marked states the same ideal probability. Round numerical
    probability noise before ranking ties by index. No classical FK error is
    used to rank outcomes. Hardware callers can supply accepted_indices from
    their measured position codes, avoiding a classical scan of the FK table.
    """
    probabilities = np.asarray(probabilities, dtype=float)
    if (probabilities.shape != (config.configurations,)
            or not np.isfinite(probabilities).all() or (probabilities < 0).any()
            or not np.isclose(probabilities.sum(), 1.0, atol=1e-8, rtol=0)):
        raise ValueError("Supply one normalized probability per angle-pair outcome")
    accepted = solution_indices(config) if accepted_indices is None else sorted(set(accepted_indices))
    if any(type(index) is not int or not 0 <= index < config.configurations for index in accepted):
        raise ValueError("Accepted angle indices must belong to this run's grid")
    candidates = [index for index in accepted
                  if probabilities[index] > config.probability_threshold + 1e-12]
    candidates.sort(key=lambda index: (
        -round(float(probabilities[index]), 12),
        index))
    return candidates[:2]


def narrowed_ranges(config: Config, indices: list[int]):
    """Smallest joint-wise intervals between two selected grid outcomes.

    On an initial full circle take the shorter arc, including across zero.
    On a restricted interval use ordinary unwrapped bounds to stay inside it.
    If both outcomes share one joint angle, that joint is fixed on later runs.
    """
    if len(indices) != 2 or indices[0] == indices[1]:
        raise ValueError("Narrowing needs two distinct angle-pair indices")
    angles = [joint_angles(index, config) for index in indices]
    bounds = []
    for joint, (old_low, old_high) in enumerate(config.angle_ranges):
        low, high = sorted(angle[joint] for angle in angles)
        if old_high - old_low == math.tau and high - low > math.pi:
            low, high = high, low + math.tau
        bounds.append((low, high))
    return tuple(bounds)


def effective_config(config: Config) -> Config:
    """Minimally widen a coarse position predicate when fewer than two match.

    This permits a run to start for a reachable target between coarse bins.
    Coordinate rounding can mark more than two angles at the chosen radius.
    The caller retains its requested tolerance and reports this effective one.
    """
    if not config.auto_tolerance or len(solution_indices(config)) >= 2:
        return config
    distances = sorted(math.dist(decode_position(int(code), config), config.target)
                       for code in fk_table(config))
    return replace(config, tolerance=max(config.tolerance, distances[1]))


def run_zoom_experiment(config: Config, shots=4096, seed=7, timing_repeats=1,
                        step_callback=None, stage_callback=None):
    """Run an initial circuit and up to zoom_depth independently prepared zooms.

    Each zoom rebuilds the actual FK/Grover circuit with unchanged register
    widths. Selection uses angle-pair frequencies from final measurements,
    normalized by ALL shots, and accepts pairs with a matching measured position.
    selection_source='probabilities' enables deterministic simulator diagnostics.
    step_callback receives (level, config, step, probabilities, total, success).
    stage_callback receives each completed stage report, for progress displays.
    """
    if math.hypot(*config.target) > 2 + 1e-12:
        raise ValueError("Target is outside the reachable radius 2 for two unit links")
    stages = []
    current = config
    best = None
    start = perf_counter()
    for level in range(config.zoom_depth + 1):
        run_config = effective_config(current)
        callback = None
        if step_callback is not None:
            def callback(step, probabilities, total, success):
                step_callback(level, run_config, step, probabilities, total, success)
        stage, _, state = run_experiment(run_config, shots, seed + level,
                                         timing_repeats, step_callback=callback)
        probabilities = state.probabilities().reshape(-1, config.configurations).sum(axis=0)
        if config.selection_source == "shots":
            angle_counts = np.zeros(config.configurations, dtype=np.int64)
            measured_accepted = set()
            for bits, count in stage["search"]["counts"].items():
                basis = int(bits, 2)
                index = basis & (config.configurations - 1)
                angle_counts[index] += count
                if target_accepts(basis >> config.angle_qubits, run_config):
                    measured_accepted.add(index)
            selection_probabilities = angle_counts / shots
            selected = select_zoom_candidates(run_config, selection_probabilities,
                                                accepted_indices=measured_accepted)
        else:
            selection_probabilities = probabilities
            selected = select_zoom_candidates(run_config, selection_probabilities)
        for row in stage["search"]["solutions"]:
            row["unwrapped_angles_degrees"] = row["angles_degrees"]
            row["angles_degrees"] = [angle % 360 for angle in row["angles_degrees"]]
            row["true_target_error"] = math.dist(row["true_cartesian_position"], config.target)
            row["within_requested_tolerance"] = row["true_target_error"] <= config.tolerance + 1e-12
            if best is None or row["true_target_error"] < best["true_target_error"]:
                best = {**row, "zoom_level": level}
        by_index = {row["angle_index"]: row for row in stage["search"]["solutions"]}
        stage.update({
            "zoom_level": level,
            "angle_ranges_degrees": [list(map(math.degrees, bounds))
                                     for bounds in current.angle_ranges],
            "angle_spacing_degrees": [math.degrees(high - low) /
                                      (config.choices if high - low == math.tau
                                       else config.choices - 1)
                                      for low, high in current.angle_ranges],
            "requested_tolerance": config.tolerance,
            "effective_tolerance": run_config.tolerance,
            "tolerance_expanded": run_config.tolerance > config.tolerance,
            "angle_probabilities": probabilities.tolist(),
            "selection_source": config.selection_source,
            "selection_probabilities": selection_probabilities.tolist(),
            "selected_candidates": [{**by_index[index],
                                     "selection_probability": float(selection_probabilities[index])}
                                    for index in selected],
            "next_angle_ranges_degrees": None,
        })
        stages.append(stage)
        if level == config.zoom_depth:
            stop_reason = "zoom_depth_reached"
        elif len(selected) < 2:
            stop_reason = "threshold_not_met"
        else:
            next_ranges = narrowed_ranges(run_config, selected)
            old_widths = [high - low for low, high in current.angle_ranges]
            new_widths = [high - low for low, high in next_ranges]
            if not any(new < old - 1e-12 for new, old in zip(new_widths, old_widths)):
                stop_reason = "region_not_smaller"
            else:
                stage["next_angle_ranges_degrees"] = [list(map(math.degrees, bounds))
                                                       for bounds in next_ranges]
                # Reset to the REQUESTED tolerance; widen independently next run.
                current = replace(config, angle_ranges=next_ranges)
                stop_reason = None
        if stage_callback is not None:
            stage_callback(stage)
        if stop_reason is not None:
            break
        # Release the full statevector before preparing another one.
        del state
    return {
        "encoding": "cartesian_zoom",
        "configuration": asdict(config),
        "completed_zoom_depth": len(stages) - 1,
        "runs_completed": len(stages),
        "stop_reason": stop_reason,
        "best_solution": best,
        "stages": stages,
        "total_wall_seconds": perf_counter() - start,
        "selection": {
            "source": config.selection_source,
            "probability_kind": "unconditional frequency/probability of a complete angle-pair outcome",
            "threshold_comparison": "strictly greater, with 1e-12 numerical tolerance",
            "tie_break": "angle index for equal probabilities or shot frequencies",
            "region_rule": "joint-wise bounds between the two selected outcomes",
            "zoom_depth_counts": "refinements after the initial run",
        },
        "limitations": [
            "Classical selection between runs makes this a hybrid refinement procedure.",
            "The FK lookup, solution count, and optional tolerance adjustment are classical.",
            "Finite-shot frequencies can change which region is selected; seed controls reproducibility.",
            "A shared rectangle may stop shrinking between distinct IK branches.",
            "Fixed Cartesian fraction_bits limits oracle precision as angles zoom.",
            "Zooming can discard other IK branches; it does not guarantee a global optimum.",
            "No end-to-end quantum speedup or hardware timing is claimed.",
        ],
    }


def save_outputs(config: Config, report: dict, output: Path):
    """Save reproducible data and the actual measured circuit in text and QASM."""
    from qiskit import qasm3
    output.mkdir(parents=True,exist_ok=True)
    circuit = build_circuit(config,report["search"]["grover_iterations"],measure=True)
    (output/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    (output/"circuit.txt").write_text(str(circuit.draw("text",fold=120)),encoding="utf-8")
    # OpenQASM represents the same circuit and can be inspected independently.
    (output/"circuit.qasm").write_text(qasm3.dumps(lower_to_basis(circuit)),encoding="utf-8")


def save_zoom_outputs(config: Config, report: dict, output: Path):
    """Save the zoom history and one inspectable measured circuit per run."""
    output.mkdir(parents=True, exist_ok=True)
    for stage in report["stages"]:
        stage_config = replace(config, tolerance=stage["effective_tolerance"],
                               angle_ranges=tuple(tuple(bounds) for bounds in
                                                  stage["configuration"]["angle_ranges"]))
        save_outputs(stage_config, stage, output / f"zoom_{stage['zoom_level']:02d}")
    (output / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--angle-bits",type=int,default=2)
    parser.add_argument("--fraction-bits",type=int,default=2)

    parser.add_argument("--target",type=float,nargs=2,default=(1.0,1.0),metavar=("X","Y"))
    parser.add_argument("--tolerance",type=float,default=0.1)
    parser.add_argument("--zoom-depth", type=int, default=3,
                        help="Number of refinements after the initial run (default: 3)")
    parser.add_argument("--probability-threshold", "--threshold", type=float, default=0.1,
                        help="Minimum unconditional probability per selected angle pair (default: 0.1)")
    parser.add_argument("--selection-source", choices=("shots", "probabilities"), default="shots",
                        help="Use measurement frequencies (default), or exact simulator probabilities")
    parser.add_argument("--auto-tolerance", action=argparse.BooleanOptionalAction, default=True,
                        help="Widen a coarse position tolerance only when fewer than two angles match")
    parser.add_argument("--shots",type=int,default=4096)
    parser.add_argument("--seed",type=int,default=7)
    parser.add_argument("--timing-repeats",type=int,default=1)
    parser.add_argument("--output-dir",type=Path,
                        default=Path(__file__).resolve().parent/"output"/"cartesian_zoom_2r")
    args = parser.parse_args()
    try:
        config = Config(angle_bits=args.angle_bits,fraction_bits=args.fraction_bits,
                        target=tuple(args.target),tolerance=args.tolerance,
                        zoom_depth=args.zoom_depth,probability_threshold=args.probability_threshold,
                        auto_tolerance=args.auto_tolerance,selection_source=args.selection_source)
        def print_stage(stage):
            bounds = "; ".join(f"joint {joint}: [{low:.6g}, {high:.6g}] deg"
                               for joint, (low, high) in enumerate(stage["angle_ranges_degrees"], 1))
            print(f"Zoom {stage['zoom_level']}: {bounds}")
            print(f"  K={stage['search']['K']}, M={stage['search']['M']}, "
                  f"iterations={stage['search']['grover_iterations']}, "
                  f"effective tolerance={stage['effective_tolerance']:.6g}")
            for row in stage["selected_candidates"]:
                print(f"  Selected {row['angles_degrees']} deg; "
                      f"selection probability={stage['selection_probabilities'][row['angle_index']]:.6f}; "
                      f"true target error={row['true_target_error']:.6g}")
        report = run_zoom_experiment(config,args.shots,args.seed,args.timing_repeats,
                                     stage_callback=print_stage)
        save_zoom_outputs(config,report,args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Completed {report['completed_zoom_depth']}/{config.zoom_depth} zooms; "
          f"{report['runs_completed']} runs, {config.total_qubits} qubits per run")
    print(f"Stop reason: {report['stop_reason']}")
    best = report["best_solution"]
    print(f"Best angles: {best['angles_degrees']} deg; "
          f"position={best['true_cartesian_position']}; error={best['true_target_error']:.9g}")
    print(f"Within requested true-position tolerance: {best['within_requested_tolerance']}")
    print(f"Output: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
