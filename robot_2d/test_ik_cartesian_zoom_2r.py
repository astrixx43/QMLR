"""Checks for fixed-width angle zooms and their actual Grover circuits."""
from dataclasses import replace
import math
import unittest
from unittest.mock import patch

import numpy as np

import ik_cartesian_zoom_2r as zoom


class ZoomGridTests(unittest.TestCase):
    def test_full_turn_and_restricted_grid_keep_the_same_register_size(self):
        config = zoom.Config(angle_bits=2)
        full = [zoom.joint_angles(index, config) for index in range(config.configurations)]
        self.assertEqual(len(full), 16)
        self.assertEqual(len(set(full)), 16)
        self.assertEqual(full[0], (0.0, 0.0))
        np.testing.assert_allclose(full[-1], (3 * math.pi / 2, 3 * math.pi / 2))
        narrowed = replace(config, angle_ranges=((0.2, 0.8), (5.8, 6.6)))
        self.assertEqual(narrowed.configurations, config.configurations)
        self.assertEqual(narrowed.angle_qubits, config.angle_qubits)
        self.assertEqual(narrowed.total_qubits, config.total_qubits)
        np.testing.assert_allclose(zoom.joint_angles(0, narrowed), (0.2, 5.8))
        np.testing.assert_allclose(zoom.joint_angles(15, narrowed), (0.8, 6.6))

    def test_initial_circle_uses_short_arc_across_zero(self):
        config = zoom.Config(angle_bits=3)
        # theta1=0 and theta1=315 degrees, both at theta2=0.
        ranges = zoom.narrowed_ranges(config, [0, 7])
        np.testing.assert_allclose(ranges, ((7 * math.pi / 4, math.tau), (0, 0)))
        narrowed = replace(config, angle_ranges=ranges)
        first = zoom.forward_kinematics(*zoom.joint_angles(0, narrowed))
        last = zoom.forward_kinematics(*zoom.joint_angles(7, narrowed))
        np.testing.assert_allclose(first, zoom.forward_kinematics(*zoom.joint_angles(7, config)))
        np.testing.assert_allclose(last, zoom.forward_kinematics(*zoom.joint_angles(0, config)), atol=1e-12)

    def test_restricted_intervals_stay_inside_parent_and_shared_joint_freezes(self):
        config = zoom.Config(angle_ranges=((5.8, 6.6), (0.2, 0.8)))
        ranges = zoom.narrowed_ranges(config, [1, 3])
        self.assertGreaterEqual(ranges[0][0], 5.8)
        self.assertLessEqual(ranges[0][1], 6.6)
        self.assertEqual(ranges[1], (0.2, 0.2))
        narrowed = replace(config, angle_ranges=ranges)
        for index in range(narrowed.configurations):
            self.assertEqual(zoom.joint_angles(index, narrowed)[1], 0.2)
        self.assertEqual(narrowed.configurations, 16)

    def test_threshold_applies_to_accepted_pair_probabilities_strictly(self):
        config = zoom.Config(probability_threshold=0.1)
        probabilities = np.full(16, 0.8 / 14)
        probabilities[[4, 13]] = 0.1
        self.assertEqual(zoom.select_zoom_candidates(config, probabilities), [])
        probabilities = np.full(16, 0.1 / 14)
        probabilities[[4, 13]] = 0.45
        self.assertEqual(set(zoom.select_zoom_candidates(config, probabilities)), {4, 13})
        self.assertEqual(zoom.select_zoom_candidates(replace(config, probability_threshold=0.9),
                                                    probabilities), [])
        # An unsuccessful pair cannot become a zoom candidate despite a large probability.
        probabilities = np.zeros(16)
        probabilities[0] = 0.8
        probabilities[4] = 0.2
        self.assertEqual(zoom.select_zoom_candidates(config, probabilities), [4])

    def test_numerical_probability_ties_use_index_without_classical_fk_scoring(self):
        config = zoom.Config(tolerance=2.0, probability_threshold=0.05)
        probabilities = np.full(16, 1 / 16)
        probabilities[0] += 1e-14
        probabilities[1] -= 1e-14
        selected = zoom.select_zoom_candidates(config, probabilities)
        self.assertEqual(selected, [0, 1])
        with patch.object(zoom, "solution_indices", side_effect=AssertionError("Classical FK scan")):
            self.assertEqual(zoom.select_zoom_candidates(config, probabilities,
                                                        accepted_indices=[4, 13]), [4, 13])

    def test_adaptive_tolerance_is_minimal_and_explicit(self):
        requested = zoom.Config(target=(1.2, 0.8), tolerance=0.01)
        self.assertEqual(zoom.solution_indices(requested), [])
        effective = zoom.effective_config(requested)
        distances = sorted(math.dist(zoom.decode_position(int(code), requested), requested.target)
                           for code in zoom.fk_table(requested))
        self.assertAlmostEqual(effective.tolerance, distances[1])
        self.assertGreaterEqual(len(zoom.solution_indices(effective)), 2)
        self.assertEqual(requested.tolerance, 0.01)
        self.assertEqual(effective.angle_ranges, requested.angle_ranges)
        self.assertEqual(effective.total_qubits, requested.total_qubits)
        strict = replace(requested, auto_tolerance=False)
        self.assertIs(zoom.effective_config(strict), strict)
        with self.assertRaisesRegex(ValueError, "No marked"):
            zoom.run_zoom_experiment(strict, shots=32, timing_repeats=1)

    def test_invalid_config_and_selection_inputs(self):
        invalid = (
            {"zoom_depth": -1}, {"zoom_depth": 1.5},
            {"probability_threshold": -0.1}, {"probability_threshold": 1.0},
            {"probability_threshold": math.nan}, {"angle_bits": True},
            {"selection_source": "unknown"},
            {"target": (math.inf, 0)}, {"tolerance": -1},
            {"angle_ranges": ((1, 0), (0, math.tau))},
            {"angle_ranges": ((0, math.tau + 1), (0, math.tau))},
            {"angle_ranges": ((0, math.inf), (0, math.tau))},
        )
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                zoom.Config(**kwargs)
        config = zoom.Config()
        for probabilities in ([0.5, 0.5], np.zeros(16), np.full(16, math.nan)):
            with self.subTest(probabilities=probabilities), self.assertRaises(ValueError):
                zoom.select_zoom_candidates(config, probabilities)
        with self.assertRaises(ValueError):
            zoom.narrowed_ranges(config, [4, 4])
        with self.assertRaisesRegex(ValueError, "reachable"):
            zoom.run_zoom_experiment(zoom.Config(target=(3, 0)))


class ZoomCircuitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Integer position precision is enough for these grid/branch checks.
        # Small registers still evolve every real Qiskit gate and verify phases.
        cls.config = zoom.Config(fraction_bits=0, zoom_depth=4)
        cls.report = zoom.run_zoom_experiment(cls.config, shots=64, timing_repeats=1)

    def test_actual_circuits_match_reference_and_theory_at_each_zoom(self):
        for stage in self.report["stages"]:
            with self.subTest(level=stage["zoom_level"]):
                self.assertTrue(stage["verification"]["amplitudes_match_compressed_reference"])
                self.assertTrue(stage["verification"]["success_matches_grover_theory"])
                self.assertEqual(stage["search"]["K"], 16)
                self.assertEqual(stage["resources"]["angle_qubits"], 4)
                self.assertEqual(stage["resources"]["total_logical_qubits"], self.config.total_qubits)
                self.assertAlmostEqual(sum(stage["angle_probabilities"]), 1.0, places=9)
                selected = stage["selected_candidates"]
                self.assertEqual(len(selected), 2)
                for candidate in selected:
                    self.assertGreater(candidate["unconditional_probability"], 0.1)
                    self.assertLess(candidate["true_target_error"], 1e-12)
        first, second = self.report["stages"]
        np.testing.assert_allclose(first["next_angle_ranges_degrees"],
                                   second["angle_ranges_degrees"])
        np.testing.assert_allclose(second["angle_ranges_degrees"], ((0, 90), (90, 270)))
        self.assertEqual(second["next_angle_ranges_degrees"], None)

    def test_two_exact_branches_report_stall_without_false_precision_claim(self):
        self.assertEqual(self.report["stop_reason"], "region_not_smaller")
        self.assertEqual(self.report["completed_zoom_depth"], 1)
        self.assertEqual(self.report["runs_completed"], 2)
        self.assertTrue(self.report["best_solution"]["within_requested_tolerance"])
        self.assertLess(self.report["best_solution"]["true_target_error"], 1e-12)

    def test_selection_uses_observed_unconditional_frequencies(self):
        self.assertEqual(self.report["selection"]["source"], "shots")
        for stage in self.report["stages"]:
            frequencies = np.zeros(16)
            for bits, count in stage["search"]["counts"].items():
                frequencies[int(bits, 2) & 15] += count / stage["search"]["shots"]
            np.testing.assert_allclose(stage["selection_probabilities"], frequencies)
            expected = sorted(zoom.solution_indices(replace(self.config,
                                tolerance=stage["effective_tolerance"],
                                angle_ranges=tuple(tuple(bounds) for bounds in
                                                   stage["configuration"]["angle_ranges"]))),
                              key=lambda index: (-frequencies[index], index))[:2]
            self.assertEqual([row["angle_index"] for row in stage["selected_candidates"]], expected)

    def test_exact_probability_selection_is_explicit_simulator_option(self):
        config = replace(self.config, zoom_depth=0, selection_source="probabilities")
        report = zoom.run_zoom_experiment(config, shots=32, timing_repeats=1)
        stage = report["stages"][0]
        self.assertEqual(report["selection"]["source"], "probabilities")
        np.testing.assert_allclose(stage["selection_probabilities"], stage["angle_probabilities"])

    def test_depth_zero_runs_only_initial_grid(self):
        config = replace(self.config, zoom_depth=0)
        report = zoom.run_zoom_experiment(config, shots=32, timing_repeats=1)
        self.assertEqual(report["runs_completed"], 1)
        self.assertEqual(report["completed_zoom_depth"], 0)
        self.assertEqual(report["stop_reason"], "zoom_depth_reached")

    def test_high_threshold_stops_without_repeating_grid(self):
        config = replace(self.config, probability_threshold=0.9)
        report = zoom.run_zoom_experiment(config, shots=32, timing_repeats=1)
        self.assertEqual(report["runs_completed"], 1)
        self.assertEqual(report["stop_reason"], "threshold_not_met")
        self.assertEqual(report["stages"][0]["selected_candidates"], [])

    def test_off_grid_run_records_requested_and_effective_tolerances(self):
        config = replace(self.config, target=(1.2, 0.8), tolerance=0.01, zoom_depth=1)
        report = zoom.run_zoom_experiment(config, shots=32, timing_repeats=1)
        self.assertEqual(report["configuration"]["tolerance"], 0.01)
        self.assertEqual(report["runs_completed"], 2)
        for stage in report["stages"]:
            self.assertEqual(stage["requested_tolerance"], 0.01)
            self.assertTrue(stage["tolerance_expanded"])
            self.assertGreater(stage["effective_tolerance"], 0.01)
            self.assertTrue(stage["verification"]["amplitudes_match_compressed_reference"])
        self.assertTrue(math.isfinite(report["best_solution"]["true_target_error"]))
        self.assertFalse(report["best_solution"]["within_requested_tolerance"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
