"""Register layout, fixed-point I/O, and the two preparations of the IK circuit."""

from dataclasses import dataclass
import math

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister

from .arm import append_ik
from .legacy_cuccaro.arm import append_ik as append_cuccaro_ik


@dataclass(frozen=True)
class Format:
    width: int = 4
    fraction: int = 1
    prefix: int = 4
    tail: int = 0
    precision: int = 7

    def __post_init__(self):
        if self.fraction < 0 or self.width < self.fraction + 2:
            raise ValueError("coordinate width must be at least fraction + 2")
        if self.prefix < 1 or self.tail < 0 or self.precision < 1:
            raise ValueError("prefix and precision must be positive and tail nonnegative")

    def encode(self, value):
        """Nearest representable fixed-point integer, ties to even."""
        scale = 1 << self.fraction
        limit = 1 << (self.width - 1)
        if not math.isfinite(value) or not (-limit / scale <= value <= (limit - 1) / scale):
            raise ValueError(f"coordinate {value} outside [{-limit / scale:g}, {(limit-1)/scale:g}]")
        return round(value * scale)

    def decode(self, unsigned):
        sign = 1 << (self.width - 1)
        signed = (unsigned ^ sign) - sign
        return signed / (1 << self.fraction)

    @property
    def angle_width(self):
        return self.prefix + self.tail

    def radians(self, word):
        return math.tau * word / (1 << self.angle_width)


@dataclass
class IKCircuit:
    circuit: QuantumCircuit
    coordinates: tuple
    angles: tuple
    fmt: Format
    checkpoints: tuple = ()


def build_circuit(fmt, target=None, *, arithmetic="gidney", trace=False):
    """Prepare the same IK map with dynamic Gidney or unitary Cuccaro arithmetic."""
    if arithmetic not in ("gidney", "cuccaro"):
        raise ValueError("arithmetic must be 'gidney' or 'cuccaro'")
    if target is not None and len(target) != 3:
        raise ValueError("target requires x, y and z")
    codes = None if target is None else [fmt.encode(value) for value in target]
    # QASM uses x, y and z as gate names in the same namespace as registers.
    coords = tuple(QuantumRegister(fmt.width, "coord_" + axis) for axis in "xyz")
    angles = tuple(QuantumRegister(fmt.angle_width, name) for name in ("yaw", "pitch"))
    qc = QuantumCircuit(*coords, *angles, name="sector_ik")
    for axis, reg in enumerate(coords):
        if codes is None:
            qc.h(reg)
        else:
            for i, wire in enumerate(reg):
                if (codes[axis] >> i) & 1:
                    qc.x(wire)
    for reg in angles:
        for wire in reg[:fmt.tail]:
            qc.h(wire)
    checkpoints = []
    def record(label):
        if trace:
            from .simulator import _logical_operations
            checkpoints.append((sum(1 for _ in _logical_operations(qc)), label))
    record('Inputs prepared')
    prefixes = [list(reg[fmt.tail:])[::-1] for reg in angles]
    evaluator = append_ik if arithmetic == "gidney" else append_cuccaro_ik
    evaluator(qc, *coords, *prefixes, fractional_bits=fmt.fraction, precision=fmt.precision,
              stage_callback=record if trace else None)
    record('Pitch sectors computed; scratch cleared')
    for reg in (*coords, *angles):
        measured = ClassicalRegister(len(reg), "m_" + reg.name)
        qc.add_register(measured)
        qc.measure(reg, measured)
    return IKCircuit(qc, coords, angles, fmt, tuple(checkpoints))
