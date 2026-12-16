"""Exact ideal Z-basis shot sampling for H preparations + reversible logic.

Each Python integer holds one wire across many shots, one bit per shot.
H on a fresh zero wire creates two equal-weight, distinguishable paths.
Permutations never merge paths, so sampling independent input bits and
propagating them gives exactly the measured distribution of this circuit.
"""

from collections import Counter
from dataclasses import dataclass
import random


def run_paths(circuit, shots, seed=0, initial=None):
    """Execute the Qiskit gates. Optional initial masks drive basis tests."""
    if shots < 1:
        raise ValueError("shots must be positive")
    mask = (1 << shots) - 1
    wires = [0] * circuit.num_qubits
    touched = set()
    for index, lanes in (initial or {}).items():
        if not 0 <= index < len(wires) or not 0 <= lanes <= mask:
            raise ValueError("invalid input bit mask")
        wires[index] = lanes
        touched.add(index)
    index_of = {wire: idx for idx, wire in enumerate(circuit.qubits)}
    rng = random.Random(seed)
    measuring = False
    for inst in circuit.data:
        op = inst.operation.name
        if op == "barrier":
            continue
        if op == "measure":
            measuring = True
            continue
        if measuring:
            raise ValueError("only terminal measurements are supported")
        ids = tuple(index_of[q] for q in inst.qubits)
        out = ids[-1]
        if op == "h":
            if out in touched:
                raise ValueError("H after a wire has participated in a gate requires interference simulation")
            wires[out] = rng.getrandbits(shots)
        elif op == "x":
            wires[out] ^= mask
        elif op == "cx":
            wires[out] ^= wires[ids[0]]
        elif op == "ccx":
            wires[out] ^= wires[ids[0]] & wires[ids[1]]
        else:
            raise ValueError(f"unsupported operation {op!r} in the reversible-path sampler")
        touched.update(ids)
    return wires


def register_words(wires, indices, shots):
    """Read LSB-first register values from bit planes in linear time in shots."""
    words = [0] * shots
    for bit, idx in enumerate(indices):
        plane = wires[idx].to_bytes((shots + 7) // 8, "little")
        for shot in range(shots):
            words[shot] |= ((plane[shot // 8] >> (shot % 8)) & 1) << bit
    return words


@dataclass
class Samples:
    # Keys are (x word, y word, z word, yaw word, pitch word), unsigned.
    counts: Counter
    shots: int

    def conditioned(self, coordinate_words):
        return Counter({row: n for row, n in self.counts.items() if row[:3] == coordinate_words})


def simulate(layout, shots=1024, seed=0):
    qc = layout.circuit
    wires = run_paths(qc, shots, seed)
    registers = [tuple(qc.find_bit(q).index for q in reg) for reg in (*layout.coordinates, *layout.angles)]
    visible = {index for register in registers for index in register}
    if any(value for index, value in enumerate(wires) if index not in visible):
        raise ArithmeticError("nonzero arithmetic scratch at readout")
    words = [register_words(wires, register, shots) for register in registers]
    return Samples(Counter(zip(*words)), shots)
