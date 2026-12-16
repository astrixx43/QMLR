"""Physical correctness checks, including a counterexample to position-only Grover."""

import unittest

import numpy as np
from qiskit.quantum_info import Statevector

from inverse_kinematics import (
    FKGraphState, Problem, angle_probabilities, build_blocks, build_circuit, build_diffusion,
    build_fk, build_position_oracle, choose_iterations, simulate,
)


class QuantumIKTests(unittest.TestCase):
    def test_fk_is_the_xor_permutation_on_arbitrary_inputs(self):
        problem = Problem()
        rng = np.random.default_rng(19)
        data = rng.normal(size=1 << problem.n_qubits) + 1j * rng.normal(size=1 << problem.n_qubits)
        data /= np.linalg.norm(data)
        basis = np.arange(len(data))
        angles = basis & (problem.n_configurations - 1)
        position = basis >> problem.n_angle
        lookup = np.array([problem.position_code(a) for a in range(problem.n_configurations)])
        destination = angles | ((position ^ lookup[angles]) << problem.n_angle)
        expected = np.empty_like(data)
        expected[destination] = data
        fk = build_fk(problem)
        actual = Statevector(data).evolve(fk)
        np.testing.assert_allclose(actual.data, expected, atol=1e-12)
        np.testing.assert_allclose(actual.evolve(fk.inverse()).data, data, atol=1e-12)

    def test_oracle_and_diffusion_match_their_definitions(self):
        problem = Problem()
        rng = np.random.default_rng(20)
        data = rng.normal(size=1 << problem.n_position) + 1j * rng.normal(size=1 << problem.n_position)
        data /= np.linalg.norm(data)
        signs = np.array([-1 if problem.accepts(p) else 1 for p in range(len(data))])
        np.testing.assert_allclose(Statevector(data).evolve(build_position_oracle(problem)).data,
                                   signs * data, atol=1e-12)
        data = data[:problem.n_configurations].copy()
        data /= np.linalg.norm(data)
        actual = Statevector(data).evolve(build_diffusion(problem.n_angle)).data
        np.testing.assert_allclose(actual, 2 * data.mean() - data, atol=1e-12)

    def test_amplification_and_fk_correlation_for_multiple_targets(self):
        for target in [(1.0, 1.0), (0.0, 0.0), (2.0, 0.0), (-1.0, -1.0)]:
            with self.subTest(target=target):
                problem = Problem(target=target)
                k = choose_iterations(problem)
                state, report = simulate(problem, k, shots=32, backend="qiskit")
                for row in report["history"]:
                    # MCX decomposition involves thousands of floating-point gates.
                    self.assertAlmostEqual(row["simulated_success"], row["theoretical_success"], delta=1e-10)
                basis = np.arange(1 << problem.n_qubits)
                a = basis & (problem.n_configurations - 1)
                p = basis >> problem.n_angle
                lookup = np.array([problem.position_code(i) for i in range(problem.n_configurations)])
                self.assertLess(float(state.probabilities()[p != lookup[a]].sum()), 1e-20)
                whole_circuit = Statevector.from_instruction(build_circuit(problem, k, measure=False))
                np.testing.assert_allclose(whole_circuit.data, state.data, atol=1e-12)

    def test_position_measurement_selects_both_inverse_solutions(self):
        problem = Problem()
        state, report = simulate(problem, backend="qiskit")
        self.assertEqual(report["M"], 2)
        self.assertAlmostEqual(report["success_probability"], 121 / 128, delta=1e-10)
        target_code = problem.position_code(problem.solutions()[0])
        # Project the position register onto the target, then normalize theta.
        amplitudes = state.data.reshape(-1, problem.n_configurations)[target_code]
        conditional = np.abs(amplitudes) ** 2 / np.vdot(amplitudes, amplitudes).real
        expected = np.zeros(problem.n_configurations)
        expected[problem.solutions()] = 0.5
        np.testing.assert_allclose(conditional, expected, atol=1e-12)

    def test_position_only_grover_cannot_amplify_the_angle_marginal(self):
        problem = Problem()
        preparation, _ = build_blocks(problem)
        state = Statevector.from_instruction(preparation)
        position_qubits = list(range(problem.n_angle, problem.n_qubits))
        bad = state.evolve(build_position_oracle(problem), qargs=position_qubits)
        bad = bad.evolve(build_diffusion(problem.n_position), qargs=position_qubits)
        np.testing.assert_allclose(angle_probabilities(problem, bad),
                                   np.full(problem.n_configurations, 1 / problem.n_configurations), atol=1e-12)
        # The local diffusion also destroys the original deterministic FK correlation.
        basis = np.arange(1 << problem.n_qubits)
        a = basis & (problem.n_configurations - 1)
        p = basis >> problem.n_angle
        lookup = np.array([problem.position_code(i) for i in range(problem.n_configurations)])
        self.assertGreater(float(bad.probabilities()[p != lookup[a]].sum()), 0.01)

    def test_missing_solution_and_coordinate_precision(self):
        with self.assertRaisesRegex(ValueError, "No marked"):
            choose_iterations(Problem(target=(2.0, 2.0)))
        problem = Problem(angle_bits=3, fraction_bits=3)
        self.assertEqual(len(problem.solutions()), 2)
        for a in range(problem.n_configurations):
            error = np.linalg.norm(np.asarray(problem.fk(a)) - problem.decode_position(problem.position_code(a)))
            self.assertLessEqual(error, np.sqrt(2) / (2 * problem.scale) + 1e-12)

    def test_n_joint_fk_uses_cumulative_relative_angles(self):
        problem = Problem(n_joints=3)
        # Joint angles (90,90,90) give absolute directions (90,180,270).
        index = 1 + 4 + 16
        np.testing.assert_allclose(problem.fk(index), (-1, 0), atol=1e-12)
        np.testing.assert_allclose(problem.fk_coordinates[index], (-1, 0), atol=1e-12)
        self.assertEqual(problem.joint_indices(index), [1, 1, 1])
        self.assertEqual(problem.n_configurations, 64)
        self.assertEqual(problem.n_qubits, 12)
        self.assertEqual(len(Problem(n_joints=3, target=(1, 0)).solutions()), 9)

    def test_compressed_state_matches_generalized_qiskit_circuit(self):
        # Verify 1, 3, and 4 joints including a polar register and an origin.
        cases = [(1, (1, 0), "cartesian"), (3, (1, 0), "cartesian"),
                 (4, (2, 0), "cartesian"), (3, (1, 0), "polar"),
                 (2, (0, 0), "polar")]
        for joints, target, coordinates in cases:
            with self.subTest(joints=joints, coordinates=coordinates):
                problem = Problem(n_joints=joints, angle_bits=1, target=target,
                                  coordinates=coordinates)
                compressed, report = simulate(problem, shots=64)
                full, full_report = simulate(problem, shots=64, backend="qiskit")
                self.assertIsInstance(compressed, FKGraphState)
                np.testing.assert_allclose(compressed.to_statevector().data, full.data, atol=1e-10)
                self.assertAlmostEqual(report["success_probability"], full_report["success_probability"], delta=1e-10)
                code = problem.position_code(problem.solutions()[0])
                conditioned = compressed.conditional_angles(code)
                self.assertAlmostEqual(float(conditioned.sum()), 1)
                self.assertEqual(set(np.flatnonzero(conditioned)),
                                 {a for a in problem.solutions() if problem.position_code(a) == code})

    def test_polar_wrapping_origin_and_quantization(self):
        problem = Problem(n_joints=3, angle_bits=2, fraction_bits=3, coordinates="polar")
        codes = problem.lookup
        error = np.linalg.norm(problem.fk_coordinates - problem.decode_positions(codes), axis=1)
        self.assertLessEqual(float(error.max()), problem.quantization_error_bound + 1e-12)
        self.assertEqual(problem.position_widths, (5, 8))
        # Both sides of the 0/2*pi boundary round to the same azimuth bin.
        near_wrap = np.array([[1, -1e-14], [1, 1e-14]])
        self.assertEqual(*problem.encode_positions(near_wrap))
        origin = Problem(n_joints=2, coordinates="polar", target=(0, 0))
        self.assertTrue(origin.accepts(0))
        self.assertFalse(origin.accepts(1 << origin.position_widths[0]))
        self.assertEqual(origin.marked_positions(), [0])

    def test_position_oracle_bounding_region_is_exhaustively_correct(self):
        for coordinates in ("cartesian", "polar"):
            for target in ((1, 0), (0, 0), (0.7, -0.3)):
                problem = Problem(n_joints=3, coordinates=coordinates, target=target, tolerance=0.55)
                exhaustive = [code for code in range(1 << problem.n_position) if problem.accepts(code)]
                self.assertEqual(set(problem.marked_positions()), set(exhaustive))

    def test_simulation_limits_and_many_solutions(self):
        with self.assertRaisesRegex(ValueError, "exceeding"):
            simulate(Problem(n_joints=30))
        with self.assertRaisesRegex(ValueError, "20 qubits"):
            simulate(Problem(n_joints=7), backend="qiskit")
        problem = Problem(n_joints=6, target=(1, 1))
        state, report = simulate(problem, shots=16, max_reported_solutions=2)
        self.assertEqual(len(state.amplitudes), 4096)
        self.assertTrue(report["solutions_truncated"])
        self.assertEqual(len(report["solutions"]), 2)
        for row in report["history"]:
            self.assertAlmostEqual(row["simulated_success"], row["theoretical_success"], delta=1e-10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
