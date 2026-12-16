"""Standalone polar FK/Grover inverse kinematics for two unit-length links.

Run: py -3.13 ik_polar_2r.py
Dependencies: Qiskit >=2, NumPy. No other workspace module is imported.
Logical gate simulation is noiseless; reported wall times are CLASSICAL CPU times.
Target (1,1), 16 angle configurations, tolerance 0.1, two Grover iterations.
The lookup construction is educational and provides NO end-to-end quantum speedup.
"""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict, dataclass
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
    azimuth_bits: int = 6     # Angular bins on [0,2*pi), spacing 2*pi/64.

    def __post_init__(self):
        if not 1 <= self.angle_bits <= 4 or not 0 <= self.fraction_bits <= 4:
            raise ValueError("Use 1..4 angle bits and 0..4 fractional bits in this small demo")
        if len(self.target) != 2 or not np.isfinite(self.target).all():
            raise ValueError("Target must contain two finite Cartesian coordinates")
        if not math.isfinite(self.tolerance) or self.tolerance < 0:
            raise ValueError("Tolerance must be finite and nonnegative")
        if not 1 <= self.azimuth_bits <= 8:
            raise ValueError("Use 1..8 azimuth bits in this small demo")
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
        return (2*self.scale).bit_length(), self.azimuth_bits

    @property
    def position_qubits(self):
        return sum(self.position_widths)

    @property
    def total_qubits(self):
        return self.angle_qubits + self.position_qubits

    @property
    def error_bound(self):
        return 1/(2*self.scale)+4*math.sin(math.pi/(2*(1<<self.azimuth_bits)))


def joint_angles(index: int, config: Config) -> tuple[float, float]:
    """Decode little-endian joint indices into relative angles in radians."""
    k1 = index & (config.choices - 1)
    k2 = index >> config.angle_bits
    return 2 * math.pi * k1 / config.choices, 2 * math.pi * k2 / config.choices


def forward_kinematics(theta1: float, theta2: float) -> tuple[float, float]:
    """Unit links; theta2 is relative to link 1, not an absolute direction."""
    return (math.cos(theta1) + math.cos(theta1 + theta2),
            math.sin(theta1) + math.sin(theta1 + theta2))


def encode_position(position: tuple[float, float], config: Config) -> int:
    """Low position bits encode radius; high bits encode cyclic azimuth.
    r lies in [0,2]. Azimuth rounds modulo 2*pi, so the wrap boundary is safe.
    At encoded radius zero, choose phi=0 since azimuth is physically undefined.
    The default target has r=sqrt(2), which rounds to 1.5: this is NOT exact.
    """
    x,y = position
    radius_code = round(math.hypot(x,y)*config.scale)
    phi = math.atan2(y,x) % (2*math.pi)
    phi_code = round(phi*(1<<config.azimuth_bits)/(2*math.pi)) % (1<<config.azimuth_bits)
    if radius_code == 0:
        phi_code = 0
    return radius_code | (phi_code << config.position_widths[0])


def decode_position(code: int, config: Config) -> tuple[float, float]:
    """Return Cartesian coordinates for a fair Euclidean target comparison."""
    width = config.position_widths[0]
    radius = (code & ((1<<width)-1))/config.scale
    phi = (code >> width)*2*math.pi/(1<<config.azimuth_bits)
    return radius*math.cos(phi),radius*math.sin(phi)


def valid_position_code(code: int, config: Config) -> bool:
    width = config.position_widths[0]
    radius_code,phi_code = code & ((1<<width)-1),code >> width
    return (0 <= code < (1<<config.position_qubits) and radius_code <= 2*config.scale
            and (radius_code != 0 or phi_code == 0))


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
    names = ("radius", "azimuth")
    positions = [QuantumRegister(width, name)
                 for width, name in zip(config.position_widths, names)]
    qc = QuantumCircuit(theta1, theta2, *positions, name="polar_2R_IK")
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
    report = {"encoding":"polar", "configuration":asdict(config),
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


def save_outputs(config: Config, report: dict, output: Path):
    """Save reproducible data and the actual measured circuit in text and QASM."""
    from qiskit import qasm3
    output.mkdir(parents=True,exist_ok=True)
    circuit = build_circuit(config,report["search"]["grover_iterations"],measure=True)
    (output/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    (output/"circuit.txt").write_text(str(circuit.draw("text",fold=120)),encoding="utf-8")
    # OpenQASM represents the same circuit and can be inspected independently.
    (output/"circuit.qasm").write_text(qasm3.dumps(lower_to_basis(circuit)),encoding="utf-8")


def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--angle-bits",type=int,default=2)
    parser.add_argument("--fraction-bits",type=int,default=2)
    parser.add_argument("--azimuth-bits",type=int,default=6)
    parser.add_argument("--target",type=float,nargs=2,default=(1.0,1.0),metavar=("X","Y"))
    parser.add_argument("--tolerance",type=float,default=0.1)
    parser.add_argument("--shots",type=int,default=4096)
    parser.add_argument("--seed",type=int,default=7)
    parser.add_argument("--timing-repeats",type=int,default=3)
    parser.add_argument("--output-dir",type=Path,
                        default=Path(__file__).resolve().parent/"output"/"two_joint_comparison"/"polar")
    parser.add_argument("--visualize", action=argparse.BooleanOptionalAction, default=False,
                        help="Stream the two-joint state to the torus webpage; default off")
    parser.add_argument("--visualization-url", default="http://127.0.0.1:12783/")
    parser.add_argument("--visualization-delay", type=float, default=1.0,
                        help="Minimum seconds between webpage updates")
    parser.add_argument("--visualization-timeout", type=float, default=30.0,
                        help="Seconds to wait for Start Simulation")
    parser.add_argument("--visualization-angles", type=float, nargs=2,
                        metavar=("THETA_DEG", "PHI_DEG"),
                        help="Optional reference joint angles in degrees; must yield --target")
    args = parser.parse_args()
    try:
        config = Config(angle_bits=args.angle_bits,fraction_bits=args.fraction_bits,
                        target=tuple(args.target),tolerance=args.tolerance,azimuth_bits=args.azimuth_bits)
        visualizer = None
        if args.visualize:
            from web_visualization import create_visualizer
            visualizer = create_visualizer(args, angle_bits=config.angle_bits, target=config.target)
        report,_,_ = run_experiment(config,args.shots,args.seed,args.timing_repeats,
                                   step_callback=visualizer.send_step if visualizer else None)
        if visualizer:
            visualizer.finish()
            report["visualization"] = visualizer.report()
        save_outputs(config,report,args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Encoding=polar, qubits={config.total_qubits}, "
          f"K={report['search']['K']}, M={report['search']['M']}, "
          f"iterations={report['search']['grover_iterations']}")
    print(f"Success={report['search']['success_probability']:.9f}; "
          f"accepted {report['search']['successful_shots']}/{args.shots} shots")
    print("Compiled operations:",report["resources"]["compiled_operations"])
    print("Median CPU seconds:",report["timings"]["median_seconds"])
    print(f"Output: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
