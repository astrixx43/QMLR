"""Independent ideal-gate checks. Run with python -m unittest sector_ik.test_sector_ik."""

from itertools import product
import math
import random
import unittest

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, qasm2
from qiskit.quantum_info import Statevector

from .arm import reachability_distance
from .circuit import Format, build_circuit
from .sectors import append_angle
from .simulator import register_words, run_paths, simulate


def ideal_bin(u, v, bits):
    """Classical floor with floating-point roundoff removed at exact grid rays."""
    turns = (math.atan2(v, u) % math.tau) / math.tau
    position = turns * (1 << bits)
    closest = round(position)
    if abs(position - closest) < 1e-12:
        position = closest
    return math.floor(position) % (1 << bits)


def geometric_bins(x, y, z, bits):
    height = z - 1
    return (ideal_bin(x, y, bits),
            ideal_bin(x * x + y * y + height * height - 2, 2 * height, bits))


def execute_basis_batch(circuit, inputs, outputs, samples):
    """Drive every test sample through the same gates and check cleanup."""
    shots = len(samples)
    initial = {}
    for column, reg in enumerate(inputs):
        for bit, wire in enumerate(reg):
            lane_mask = sum(((row[column] >> bit) & 1) << i
                            for i, row in enumerate(samples))
            initial[circuit.find_bit(wire).index] = lane_mask
    wires = run_paths(circuit, shots, initial=initial)
    visible = {circuit.find_bit(wire).index for reg in (*inputs, *outputs) for wire in reg}
    if any(value for i, value in enumerate(wires) if i not in visible):
        raise AssertionError("gate circuit left scratch qubits set")
    if any(wires[i] != value for i, value in initial.items()):
        raise AssertionError("gate circuit changed input qubits")
    columns = [register_words(wires, [circuit.find_bit(w).index for w in reg], shots)
               for reg in outputs]
    return list(zip(*columns))


class SectorIKTests(unittest.TestCase):
    def test_hand_solutions_and_signed_target_loading(self):
        fmt = Format(width=3, fraction=0, prefix=4)
        for xyz, angles in [
            ((2, 0, 1), (0, 0)),
            ((0, 2, 1), (4, 0)),
            ((-1, 0, 2), (8, 4)),
            ((0, -1, 0), (12, 12)),
            ((0, 0, 1), (0, 8)),
        ]:
            with self.subTest(xyz=xyz):
                samples = simulate(build_circuit(fmt, xyz), shots=4)
                encoded = tuple(value % 8 for value in xyz)
                self.assertEqual(samples.counts, {(*encoded, *angles): 4})
                self.assertAlmostEqual(reachability_distance(*xyz), 0)
        self.assertAlmostEqual(reachability_distance(1, 1, 1), 2 - math.sqrt(2))

    def test_entire_signed_xyz_grid_against_floating_geometry(self):
        # 8^3 targets, including the most negative word and angles on axes/diagonals.
        fmt = Format(width=3, fraction=1, prefix=3)
        layout = build_circuit(fmt, (0, 0, 0))
        codes = list(product(range(-4, 4), repeat=3))
        result = execute_basis_batch(layout.circuit, layout.coordinates, layout.angles, codes)
        expected = [geometric_bins(x / 2, y / 2, z / 2, 3) for x, y, z in codes]
        self.assertEqual(result, expected)

    def test_full_five_bit_circuit_against_global_integer_wedges(self):
        # Independent full-circle description of the 32 synthesized bins at P=7.
        # It avoids quadrant bits, local prefix decisions, and floating-point ties.
        quadrant_rays = [(1, 0), (128, 25), (128, 53), (64, 43),
                         (1, 1), (43, 64), (53, 128), (25, 128)]
        rays = []
        for _ in range(4):
            rays.extend(quadrant_rays)
            quadrant_rays = [(-v, u) for u, v in quadrant_rays]
        wedges = list(zip(rays, rays[1:] + rays[:1]))

        def bin_for(u, v):
            if u == 0 and v == 0:
                return 0
            for index, ((lx, ly), (rx, ry)) in enumerate(wedges):
                if lx * v >= ly * u and u * ry > v * rx:
                    return index
            raise AssertionError("direction fell outside all global wedges")

        fmt = Format(width=4, fraction=1, prefix=5)
        layout = build_circuit(fmt, (0, 0, 0))
        codes = list(product(range(-8, 8), repeat=3))
        result = execute_basis_batch(layout.circuit, layout.coordinates, layout.angles, codes)
        expected = [(bin_for(x, y), bin_for(x*x + y*y + (z-2)**2 - 8, 4*(z-2)))
                    for x, y, z in codes]
        self.assertEqual(result, expected)

    def test_supplied_decimal_example_straddles_a_cut_when_rounded(self):
        xyz = (-0.3827, 0.9239, 2)
        for fractional_bits, expected in [(7, (10, 8)), (8, (9, 7))]:
            with self.subTest(fractional_bits=fractional_bits):
                fmt = Format(width=fractional_bits + 3, fraction=fractional_bits,
                             prefix=5, precision=7)
                samples = simulate(build_circuit(fmt, xyz), shots=1)
                (row,) = samples.counts
                self.assertEqual(row[-2:], expected)

    def test_integer_ray_ties_all_quadrants_and_deeper_cuts(self):
        # Ties at the rounded rays enter the counterclockwise child. All four
        # quadrant rotations include an axis and diagonal and both mirrored slopes.
        qx = QuantumRegister(9, "x")
        qy = QuantumRegister(9, "y")
        qr = QuantumRegister(5, "angle")
        circuit = QuantumCircuit(qx, qy, qr)
        append_angle(circuit, qx, qy, list(qr)[::-1], precision=7)
        cases = []
        for x, y, code in [(128, 0, 0), (128, 52, 1), (128, 53, 2), (128, 54, 2),
                           (1, 1, 4), (54, 128, 5), (53, 128, 6), (52, 128, 6)]:
            for quadrant in range(4):
                cases.append(((x, y), code + 8 * quadrant))
                x, y = -y, x
        cases.extend([((0, 0), 0), ((-256, 0), 16), ((0, -256), 24)])
        rng = random.Random(129)
        vectors = [tuple(rng.randrange(-256, 256) for _ in range(2)) for _ in range(256)]
        outcomes = execute_basis_batch(circuit, (qx, qy), (qr,),
                                       [pair for pair, _ in cases] + vectors)
        self.assertEqual([word[0] for word in outcomes[:len(cases)]],
                         [code for _, code in cases])
        spacing = math.tau / 32
        for (x, y), (word,) in zip(vectors, outcomes[len(cases):]):
            angle = math.atan2(y, x)
            distance_to_center = abs(math.remainder(angle - (word + 0.5) * spacing, math.tau))
            self.assertLessEqual(distance_to_center, spacing / 2 + 0.5 / 128 + 1e-12,
                                 (x, y, word))

    def test_delayed_samples_have_conditional_angles_and_independent_tails(self):
        fmt = Format(width=2, fraction=0, prefix=3, tail=1)
        samples = simulate(build_circuit(fmt), shots=8192, seed=93)
        target_words = (1, 0, 0)
        self.assertEqual(sum(samples.counts.values()), 8192)
        self.assertEqual(len({row[:3] for row in samples.counts}), 64)
        # Every input and every combination of independent suffix bits occurs.
        self.assertEqual(len(samples.counts), 64 * 4)
        for row in samples.counts:
            target = [fmt.decode(q) for q in row[:3]]
            self.assertEqual(tuple(word >> 1 for word in row[3:]),
                             geometric_bins(*target, bits=fmt.prefix))
        selected = samples.conditioned(target_words)
        self.assertEqual({(row[3] & 1, row[4] & 1) for row in selected},
                         set(product(range(2), repeat=2)))
        self.assertLess(abs(sum(selected.values()) / samples.shots - 1 / 64), .007)

    def test_exact_coherent_statevector_for_small_sector(self):
        qx, qy = QuantumRegister(2, "x"), QuantumRegister(2, "y")
        qr = QuantumRegister(3, "angle")
        circuit = QuantumCircuit(qx, qy, qr)
        circuit.h(qx)
        circuit.h(qy)
        circuit.h(qr[0])
        append_angle(circuit, qx, qy, [qr[2], qr[1]])
        # Includes signed inputs, origin convention, suffix amplitudes, and
        # every scratch qubit. Check complex amplitudes, including phases.
        expected = np.zeros(1 << circuit.num_qubits, dtype=complex)
        for xraw, yraw, tail in product(range(4), range(4), range(2)):
            x = xraw if xraw < 2 else xraw - 4
            y = yraw if yraw < 2 else yraw - 4
            angle = ideal_bin(x, y, 2) * 2 + tail
            expected[xraw | (yraw << 2) | (angle << 4)] = 1 / math.sqrt(32)
        np.testing.assert_allclose(Statevector.from_instruction(circuit).data, expected, atol=1e-14)

    def test_single_qubit_grover_phase_cannot_write_the_digit(self):
        for marked in (0, 1):
            circuit = QuantumCircuit(1)
            circuit.h(0)
            if marked == 0:
                circuit.x(0)
            circuit.z(0)
            if marked == 0:
                circuit.x(0)
            circuit.x(0)  # 2|+><+| - I
            np.testing.assert_allclose(Statevector.from_instruction(circuit).probabilities(),
                                       [0.5, 0.5], atol=1e-14)

    def test_measured_circuit_roundtrips_through_openqasm(self):
        layout = build_circuit(Format(width=3, fraction=0, prefix=3, tail=1))
        restored = qasm2.loads(qasm2.dumps(layout.circuit))
        self.assertEqual(restored.count_ops(), layout.circuit.count_ops())
        self.assertEqual(restored.num_clbits, layout.circuit.num_clbits)
        self.assertEqual(run_paths(restored, 128, seed=4), run_paths(layout.circuit, 128, seed=4))


if __name__ == "__main__":
    unittest.main()
