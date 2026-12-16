"""Ideal Z-basis sampling of the IK circuit, including Gidney AND erasure.

Each Python integer holds one wire across many shots, one bit per shot.
H on a fresh zero wire creates two equal-weight, distinguishable paths.
For a clean AND t=ab, measuring t in the X basis gives a fair bit m and
introduces phase (-1)**(m*a*b). The conditional CZ cancels that phase and
the conditional X restores t to zero. Both outcomes give the same data
state, so the sampler marginalizes m after verifying the full gadget.
"""

from collections import Counter
from dataclasses import dataclass
import random

from qiskit.circuit import IfElseOp, Measure
from qiskit.circuit.library import CCXGate, CXGate, CZGate, HGate, XGate

from .gidney import TEMPORARY_AND


def _definition_signature(gate):
    """Number wires locally so an OpenQASM import can omit their register names."""
    body = gate.definition
    if body is None or body.num_clbits or body.num_qubits != 3:
        return None
    return (body.global_phase,
            tuple((inst.operation.base_class, tuple(inst.operation.params),
                   tuple(body.find_bit(q).index for q in inst.qubits)) for inst in body.data))


def _is_correction(inst, result, gate_type, operands):
    """Check the condition, the sole branch, the gate, and its physical wires."""
    op = inst.operation
    if (op.base_class is not IfElseOp or op.condition != (result, 1)
            or inst.clbits != (result[0],) or len(op.blocks) != 1):
        return False
    body, = op.blocks
    if len(body.data) != 1 or body.global_phase != 0:
        return False
    gate = body.data[0]
    wires = tuple(inst.qubits[body.find_bit(q).index] for q in gate.qubits)
    return gate.operation.base_class is gate_type and set(wires) == set(operands)


def _logical_operations(circuit):
    """Recognize this circuit family's native gates and checked dynamic blocks."""
    index_of = {q: i for i, q in enumerate(circuit.qubits)}
    result = next((reg for reg in circuit.cregs if reg.name == "and_result" and len(reg) == 1), None)
    # Reparsed OpenQASM can instantiate an equivalent gate object. Validate a
    # definition once per object and keep the reference while caching its id.
    checked = {id(TEMPORARY_AND): TEMPORARY_AND}
    expected_and = _definition_signature(TEMPORARY_AND)
    active = {}
    gates = {"h": HGate, "x": XGate, "cx": CXGate, "ccx": CCXGate}
    items = iter(circuit.data)
    measuring = False
    for inst in items:
        op = inst.operation
        name = op.name
        if name == "barrier":
            continue
        if op.base_class is Measure:
            measuring = True
            continue
        if measuring:
            raise ValueError("only AND erasures or terminal measurements are supported")
        ids = tuple(index_of[q] for q in inst.qubits)
        if name == "temporary_and":
            if id(op) not in checked:
                if (len(ids) != 3 or inst.clbits or op.params
                        or _definition_signature(op) != expected_and):
                    raise ValueError("unrecognized temporary_and gate definition")
                checked[id(op)] = op
            target = inst.qubits[2]
            if target in active:
                raise ValueError("temporary AND target already in use")
            active[target] = inst.qubits[:2]
        elif op.base_class is HGate and inst.qubits[0] in active:
            target, = inst.qubits
            controls = active.pop(target)
            measure = next(items, None)
            phase = next(items, None)
            clear = next(items, None)
            if (result is None or measure is None or phase is None or clear is None
                    or measure.operation.base_class is not Measure
                    or measure.qubits != (target,) or measure.clbits != (result[0],)
                    or not _is_correction(phase, result, CZGate, controls)
                    or not _is_correction(clear, result, XGate, (target,))):
                raise ValueError("malformed temporary AND measurement or feedback")
            ids = tuple(index_of[q] for q in (*controls, target))
            name = "erase_and"
        elif name not in gates or op.base_class is not gates[name]:
            raise ValueError(f"unsupported operation {name!r} in the reversible-path sampler")
        yield name, ids


def resource_counts(circuit):
    """Logical counts for this circuit family using 7 T/CCX and 4 T/clean AND.

    conditional_cz counts feed-forward sites. Each fires with probability 1/2.
    and_measurements excludes final register readout.
    """
    counts = Counter(name for name, _ in _logical_operations(circuit))
    return {
        "ccx": counts["ccx"],
        "temporary_and": counts["temporary_and"],
        "and_measurements": counts["erase_and"],
        "conditional_cz": counts["erase_and"],
        "t_estimate": 7 * counts["ccx"] + 4 * counts["temporary_and"],
    }


def run_paths(circuit, shots, seed=0, initial=None, *, checkpoints=(), checkpoint_callback=None):
    """Sample final quantum wires, marginalizing internal measurement records."""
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
    rng = random.Random(seed)
    marks = dict(checkpoints)
    if checkpoint_callback is not None and 0 in marks:
        checkpoint_callback(marks[0], tuple(wires))
    completed = 0
    for op, ids in _logical_operations(circuit):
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
        elif op == "temporary_and":
            if wires[out]:
                raise ArithmeticError("temporary AND requires a clean output qubit")
            wires[out] = wires[ids[0]] & wires[ids[1]]
        elif op == "erase_and":
            if wires[out] != (wires[ids[0]] & wires[ids[1]]):
                raise ArithmeticError("temporary AND controls or target changed before erasure")
            wires[out] = 0
        touched.update(ids)
        completed += 1
        if checkpoint_callback is not None and completed in marks:
            checkpoint_callback(marks[completed], tuple(wires))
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


def simulate(layout, shots=1024, seed=0, *, step_callback=None):
    qc = layout.circuit
    registers = [tuple(qc.find_bit(q).index for q in reg) for reg in (*layout.coordinates, *layout.angles)]
    checkpoints = getattr(layout, 'checkpoints', ())
    if step_callback is not None and not checkpoints:
        raise ValueError('Build the circuit with trace=True to stream sector stages.')
    def read_samples(wires):
        words = [register_words(wires, register, shots) for register in registers]
        return Samples(Counter(zip(*words)), shots)
    stage_index = 0
    def snapshot(label, wires):
        nonlocal stage_index
        step_callback(stage_index, read_samples(wires), len(checkpoints) - 1, label)
        stage_index += 1
    wires = run_paths(qc, shots, seed, checkpoints=checkpoints,
                      checkpoint_callback=snapshot if step_callback is not None else None)
    visible = {index for register in registers for index in register}
    if any(value for index, value in enumerate(wires) if index not in visible):
        raise ArithmeticError("nonzero arithmetic scratch at readout")
    return read_samples(wires)
