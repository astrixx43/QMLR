"""Check the physical carry circuit, including every measurement branch."""

from collections import Counter
import unittest

import numpy as np
from qiskit import AncillaRegister, QuantumCircuit
from qiskit.circuit import Clbit
from qiskit.quantum_info import Statevector

from .arithmetic import add_constant, add_register, compare_ge
from .circuit import Format, build_circuit
from .gidney import TEMPORARY_AND, compute_and, erase_and
from .legacy_cuccaro.circuit import build_circuit as build_legacy
from .legacy_cuccaro.simulator import simulate as simulate_legacy
from .simulator import run_paths, simulate


def physical_branches(circuit, initial):
    """Evolve the emitted unitaries and project every measured wire onto 0 and 1.

    Retain unnormalized amplitudes and the classical record to execute the
    actual conditions. This independent test oracle is only for small circuits.
    """
    branches = [(Statevector(initial), 0)]
    indices = np.arange(len(initial))
    for inst in circuit.data:
        gate = inst.operation
        wires = [circuit.find_bit(q).index for q in inst.qubits]
        if gate.name == "measure":
            classical_mask = 1 << circuit.find_bit(inst.clbits[0]).index
            wire_is_one = (indices & (1 << wires[0])) != 0
            projected = []
            for state, memory in branches:
                for outcome in (0, 1):
                    new_state = Statevector(state.data * (wire_is_one == outcome))
                    new_memory = memory & ~classical_mask
                    if outcome:
                        new_memory |= classical_mask
                    projected.append((new_state, new_memory))
            branches = projected
        elif gate.name == "if_else":
            condition, expected = gate.condition
            cbits = [condition] if isinstance(condition, Clbit) else list(condition)
            updated = []
            for state, memory in branches:
                value = sum(((memory >> circuit.find_bit(c).index) & 1) << i
                            for i, c in enumerate(cbits))
                which_block = 0 if value == expected else 1
                if which_block < len(gate.blocks):
                    block = gate.blocks[which_block]
                    for child in block.data:
                        child_wires = [wires[block.find_bit(q).index] for q in child.qubits]
                        state = state.evolve(child.operation, qargs=child_wires)
                updated.append((state, memory))
            branches = updated
        else:
            unitary = gate.definition if gate.name == "temporary_and" else gate
            branches = [(state.evolve(unitary, qargs=wires), mem) for state, mem in branches]
    return [branch.data for branch, _ in branches]


def clifford_t_counts(circuit):
    """Inspect the definition recursively, exposing T/Tdg inside composite gates."""
    counts = Counter()
    primitive_names = {"x", "y", "z", "h", "s", "sdg", "t", "tdg", "cx", "cz", "measure"}
    for inst in circuit.data:
        gate = inst.operation
        if gate.name in primitive_names:
            counts[gate.name] += 1
        elif gate.name == "if_else":
            for block in gate.blocks:
                counts.update(clifford_t_counts(block))
        elif gate.definition is not None:
            counts.update(clifford_t_counts(gate.definition))
        else:
            raise AssertionError(f"unexpected opaque gate {gate.name}")
    return counts


class GidneyTests(unittest.TestCase):
    def assert_coherent_map(self, circuit, data_width, expected_index):
        # Random complex amplitudes on all logical inputs include an untouched
        # reference qubit entangled with the operands. All higher scratch is zero.
        rng = np.random.default_rng(137)
        amplitudes = rng.normal(size=2**data_width) + 1j * rng.normal(size=2**data_width)
        amplitudes /= np.linalg.norm(amplitudes)
        initial = np.zeros(2**circuit.num_qubits, dtype=complex)
        initial[:len(amplitudes)] = amplitudes
        expected = np.zeros_like(initial)
        for index, amplitude in enumerate(amplitudes):
            expected[expected_index(index)] = amplitude
        states = physical_branches(circuit, initial)
        for state in states:
            # Outcomes must be equiprobable and their logical vectors may only
            # differ by a global phase. Population on any dirty scratch fails.
            projection = np.vdot(expected, state)
            self.assertAlmostEqual(abs(projection)**2, 1 / len(states), places=12)
            np.testing.assert_allclose(state, projection * expected, atol=1e-12)

    def test_four_t_and_and_zero_t_erase_on_entangled_controls(self):
        qc = QuantumCircuit(5)
        a, b, output, _, scratch = qc.qubits
        compute_and(qc, a, b, scratch)
        both = lambda raw: int((raw & 3) == 3)
        self.assert_coherent_map(qc, 4, lambda raw: raw | (both(raw) << 4))
        cost = clifford_t_counts(TEMPORARY_AND.definition)
        self.assertEqual(cost["t"] + cost["tdg"], 4)
        qc.cx(scratch, output)
        erase_and(qc, a, b, scratch)
        self.assert_coherent_map(qc, 4, lambda raw: raw ^ (both(raw) << 2))
        cost = clifford_t_counts(qc)
        self.assertEqual(cost["t"] + cost["tdg"], 4)
        self.assertEqual(cost["measure"], 1)

    def test_modular_add_and_subtract_all_measurement_branches(self):
        for width in (1, 2, 3):
            for subtract in (False, True):
                with self.subTest(width=width, subtract=subtract):
                    mask = (1 << width) - 1
                    data_width = 2 * width + 1
                    qc = QuantumCircuit(data_width)
                    work = AncillaRegister(1, "work")
                    qc.add_register(work)
                    add_register(qc, qc.qubits[:width], qc.qubits[width:2*width],
                                 work[0], subtract=subtract)

                    def expected(raw):
                        a = raw & mask
                        b = (raw >> width) & mask
                        updated = b - a if subtract else b + a
                        return (raw & ~(mask << width)) | ((updated & mask) << width)

                    self.assert_coherent_map(qc, data_width, expected)

    def test_controlled_unsigned_compare_including_equality(self):
        # Two arbitrary prefix inputs, a dirty destination, and a reference
        # give every operand/enable/target combination nonzero amplitude.
        for width in (1, 2):
            with self.subTest(width=width):
                mask = (1 << width) - 1
                prefix_start = 2 * width
                output_index = prefix_start + 2
                data_width = output_index + 2
                qc = QuantumCircuit(data_width)
                work = AncillaRegister(2, "work")
                qc.add_register(work)
                compare_ge(qc, qc.qubits[:width], qc.qubits[width:2*width],
                           qc.qubits[prefix_start:output_index], qc.qubits[output_index],
                           list(work))

                def expected(raw):
                    enabled = ((raw >> prefix_start) & 3) == 3
                    ge = (raw & mask) >= ((raw >> width) & mask)
                    return raw ^ (int(enabled and ge) << output_index)

                self.assert_coherent_map(qc, data_width, expected)

    def test_controlled_increment_and_decrement_phase_cleanup(self):
        for value in (1, -1):
            with self.subTest(value=value):
                qc = QuantumCircuit(5)  # Three data bits, enable, and a reference.
                work = AncillaRegister(4, "work")
                qc.add_register(work)
                add_constant(qc, qc.qubits[:3], value, controls=[qc.qubits[3]],
                             scratch=list(work))

                def expected(raw):
                    delta = value if raw & 8 else 0
                    return (raw & ~7) | ((raw + delta) & 7)

                self.assert_coherent_map(qc, 5, expected)

    def test_path_sampler_requires_the_physical_erasure_and_its_preconditions(self):
        qc = QuantumCircuit(3)
        a, b, scratch = qc.qubits
        compute_and(qc, a, b, scratch)
        qc.x(scratch)
        erase_and(qc, a, b, scratch)
        with self.assertRaises(ArithmeticError):
            run_paths(qc, shots=1)
        # Delete the conditional phase fix, leaving the final conditional X.
        # For an all-zero basis input, testing only output bits misses this.
        qc = QuantumCircuit(3)
        compute_and(qc, *qc.qubits)
        erase_and(qc, *qc.qubits)
        del qc.data[-2]
        with self.assertRaises(ValueError):
            run_paths(qc, shots=1)

    def test_delayed_full_ik_reduces_cost_and_matches_saved_implementation(self):
        fmt = Format(width=4, fraction=1, prefix=4, tail=1)
        new = build_circuit(fmt)
        old = build_legacy(fmt)
        counts = new.circuit.count_ops()
        old_ccx = old.circuit.count_ops()["ccx"]
        self.assertGreater(counts["temporary_and"], 0)
        self.assertLess(counts.get("ccx", 0) + counts["temporary_and"], old_ccx)
        self.assertLess(7*counts.get("ccx", 0) + 4*counts["temporary_and"], 7*old_ccx)
        self.assertEqual(simulate(new, 2048, seed=13).counts,
                         simulate_legacy(old, 2048, seed=13).counts)


if __name__ == "__main__":
    unittest.main()
