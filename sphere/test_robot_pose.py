"""Semantic checks for maximum selection and model-aware pose history."""

import math
import unittest

from robot_pose import PoseHistory, most_likely_pose, pose_candidates, candidate_pose


def point(theta_index, phi_index, probability=None, bits=2):
    spacing = math.tau / (1 << bits)
    result = {'theta': theta_index * spacing, 'phi': phi_index * spacing}
    if probability is not None:
        result['probability'] = probability
    return result


def progress(step, completed=False, total=2):
    return {'step': step, 'totalSteps': total, 'completed': completed,
            'successProbability': 0.5}


class MostLikelyPoseTests(unittest.TestCase):
    def test_actual_probability_wins_without_changing_relative_joint_angles(self):
        selected = most_likely_pose([
            point(0, 0, 0.01), point(1, 2, 0.79), point(3, 1, 0.2)], 2)
        self.assertEqual(selected['theta'], math.pi / 2)
        self.assertEqual(selected['phi'], math.pi)
        self.assertEqual(selected['probability'], 0.79)
        self.assertEqual(selected['basisIndex'], 9)
        self.assertEqual(selected['tieCount'], 1)
        self.assertTrue(selected['weighted'])

    def test_ties_choose_lowest_basis_index_independent_of_wire_order(self):
        points = [point(0, 2, 0.4), point(3, 0, 0.4), point(0, 0, 0.2)]
        first = most_likely_pose(points, 2)
        self.assertEqual(first['basisIndex'], 3)
        self.assertEqual(first['tieCount'], 2)
        self.assertEqual(first, most_likely_pose(list(reversed(points)), 2))

    def test_roundoff_ties_are_stable_without_merging_true_lower_probabilities(self):
        selected = most_likely_pose([
            point(3, 0, 0.5), point(1, 0, 0.5 - 1e-12),
            point(0, 0, 0.5 - 1e-7)], 2)
        self.assertEqual(selected['basisIndex'], 1)
        self.assertEqual(selected['tieCount'], 2)
        self.assertEqual(selected['probability'], 0.5 - 1e-12)

    def test_no_claimed_probability_for_unweighted_legacy_points(self):
        selected = most_likely_pose([point(2, 1), point(3, 0)], 2)
        self.assertEqual(selected['basisIndex'], 3)
        self.assertEqual(selected['tieCount'], 2)
        self.assertIsNone(selected['probability'])
        self.assertFalse(selected['weighted'])

    def test_empty_all_zero_and_mixed_distributions_have_no_representative(self):
        for points in ([], [point(0, 0, 0), point(1, 0, 0)],
                       [point(0, 0, 0.5), point(1, 0)]):
            with self.subTest(points=points):
                self.assertIsNone(most_likely_pose(points, 2))


class PoseHistoryTests(unittest.TestCase):
    def setUp(self):
        self.history = PoseHistory()
        # This different classical reference must never select the arm pose.
        self.target = {'theta': math.pi, 'phi': math.pi / 2}

    def append(self, points=None, step=0, completed=False, session='first'):
        return self.history.append(
            [point(1, 0, 1)] if points is None else points,
            2, progress(step, completed), self.target, session)

    def test_each_grover_step_survives_even_when_the_maximum_does_not_move(self):
        self.append(step=0)
        self.append(step=1)
        self.append(step=2)
        poses = self.history.snapshot()
        self.assertEqual([entry['step'] for entry in poses], [0, 1, 2])
        self.assertEqual([entry['id'] for entry in poses], [1, 2, 3])
        self.assertEqual(poses[0]['fromTheta'], 0)
        self.assertEqual(poses[1]['fromTheta'], math.pi / 2)
        self.assertEqual(poses[0]['theta'], math.pi / 2)
        self.assertEqual(poses[0]['targetTheta'], math.pi)

    def test_final_completion_updates_existing_pose_without_replaying_it(self):
        self.append(step=2)
        final = self.append(step=2, completed=True)
        self.assertEqual(len(self.history.snapshot()), 1)
        self.assertTrue(final['completed'])
        # Retrying an earlier completion flag cannot undo the known finish.
        self.assertTrue(self.append(step=2)['completed'])

    def test_changed_summary_within_a_step_still_produces_a_new_pose(self):
        self.append(points=[point(1, 0, 0.5)], step=1)
        self.append(points=[point(1, 0, 0.6)], step=1)
        self.append(points=[point(1, 0, 0.6), point(2, 0, 0.6)], step=1)
        self.assertEqual(len(self.history.snapshot()), 3)

    def test_empty_frame_clears_view_but_preserves_start_for_next_transition(self):
        self.append(step=0)
        empty = self.append(points=[], step=1)
        self.assertTrue(empty['empty'])
        self.assertNotIn('theta', empty)
        self.assertEqual(empty['step'], 1)
        next_pose = self.append(points=[point(2, 0, 1)], step=2)
        self.assertEqual(next_pose['fromTheta'], math.pi / 2)
        self.assertEqual(next_pose['fromPhi'], 0)

    def test_legacy_unchanged_lists_are_deduplicated(self):
        points = [point(1, 0), point(0, 1)]
        self.history.append(points, 2, None, self.target, 'first')
        self.history.append(list(reversed(points)), 2, None, self.target, 'first')
        self.assertEqual(len(self.history.snapshot()), 1)
        self.assertIsNone(self.history.snapshot()[0]['step'])

    def test_results_and_snapshots_are_detached_from_stored_history(self):
        result = self.append()
        result['theta'] = -99
        snapshot = self.history.snapshot()
        snapshot[0]['theta'] = -88
        snapshot.clear()
        self.assertEqual(self.history.snapshot()[0]['theta'], math.pi / 2)

    def test_reset_and_new_sessions_cannot_mix_transition_sources(self):
        self.append(step=0)
        self.history.reset()
        self.assertEqual(self.history.snapshot(), [])
        reset = self.append(session='second')
        self.assertEqual(reset['id'], 1)
        self.assertEqual(reset['fromTheta'], 0)
        switched = self.append(session='third')
        self.assertEqual(switched['id'], 1)
        self.assertEqual(switched['fromTheta'], 0)
        self.assertEqual(switched['sessionId'], 'third')

    def test_bounded_history_retains_unique_ids_and_reports_older_drops(self):
        self.history = PoseHistory(limit=2)
        for step in range(3):
            self.append(step=step)
        self.assertEqual([entry['id'] for entry in self.history.snapshot()], [2, 3])
        self.assertEqual(self.history.dropped, 1)
        self.history.reset()
        self.assertEqual(self.history.dropped, 0)

    def test_invalid_history_limits_are_rejected(self):
        for limit in (0, -1, True, 2.5):
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
                    PoseHistory(limit)

    def test_planar_defaults_and_sector_model_metadata_remain_distinct(self):
        planar = self.append()
        self.assertEqual(planar['model'], 'planar_2r')
        self.assertEqual(planar['algorithm'], 'grover')
        self.assertNotIn('targetPosition', planar)
        sector_input = {
            **self.target, 'robotModel': 'sector_yaw_pitch', 'algorithm': 'sector',
            'targetPosition': [0, 1, 2], 'probabilitySource': 'shot_frequency',
        }
        sector = self.history.append([point(1, 0, 1)], 2, progress(0),
                                     sector_input, 'first')
        self.assertEqual(sector['model'], 'sector_yaw_pitch')
        self.assertEqual(sector['algorithm'], 'sector')
        self.assertEqual(sector['targetPosition'], [0, 1, 2])
        self.assertEqual(sector['probabilitySource'], 'shot_frequency')
        # Identical angle values must not merge records for different robots.
        self.assertEqual([p['id'] for p in self.history.snapshot()], [1, 2])

    def test_cartesian_target_is_detached_from_input_result_and_snapshot(self):
        target = {**self.target, 'targetPosition': [0, 1, 2]}
        result = self.history.append([point(1, 0, 1)], 2, progress(0), target, 'first')
        target['targetPosition'][0] = 88
        result['targetPosition'][1] = 99
        snapshot = self.history.snapshot()
        snapshot[0]['targetPosition'][2] = 77
        self.assertEqual(self.history.snapshot()[0]['targetPosition'], [0, 1, 2])
        changed = self.history.append([point(1, 0, 1)], 2, progress(0), target, 'first')
        self.assertEqual(changed['id'], 2)
        self.assertEqual(changed['targetPosition'], [88, 1, 2])

    def test_sector_stage_and_sampling_metadata_survive_completion_repost(self):
        self.target.update(robotModel='sector_yaw_pitch', algorithm='sector',
                           probabilitySource='shot_frequency')
        stage = {
            **progress(2), 'kind': 'sector', 'stageLabel': 'Pitch extraction complete',
            'retainedShots': 12, 'shots': 512, 'conditional': True,
        }
        initial = self.history.append([point(1, 0, 1)], 2, stage, self.target, 'first')
        for name in ('kind', 'stageLabel', 'retainedShots', 'shots', 'conditional'):
            self.assertEqual(initial[name], stage[name])
        final = self.history.append([point(1, 0, 1)], 2, {**stage, 'completed': True},
                                    self.target, 'first')
        self.assertEqual(final['id'], initial['id'])
        self.assertTrue(final['completed'])
        self.assertEqual(len(self.history.snapshot()), 1)

    def test_sector_stage_changes_do_not_merge_same_angle_registers(self):
        self.target.update(robotModel='sector_yaw_pitch', algorithm='sector')
        stage = {**progress(1), 'kind': 'sector', 'stageLabel': 'Yaw extraction complete',
                 'retainedShots': 4, 'shots': 1024, 'conditional': True}
        first = self.history.append([point(1, 0, 1)], 2, stage, self.target, 'first')
        second = self.history.append([point(1, 0, 1)], 2,
                                     {**stage, 'stageLabel': 'Pitch extraction complete'},
                                     self.target, 'first')
        third = self.history.append([point(1, 0, 1)], 2,
                                    {**stage, 'retainedShots': 8}, self.target, 'first')
        self.assertEqual([first['id'], second['id'], third['id']], [1, 2, 3])

    def test_empty_sector_stages_keep_target_model_and_sampling_context(self):
        target = {**self.target, 'robotModel': 'sector_yaw_pitch', 'algorithm': 'sector',
                  'targetPosition': [1.2, 0, 1.3], 'probabilitySource': 'shot_frequency'}
        stage = {**progress(0), 'kind': 'sector', 'stageLabel': 'Prepared inputs',
                 'retainedShots': 0, 'shots': 512, 'conditional': True}
        empty = self.history.append([], 2, stage, target, 'first')
        self.assertTrue(empty['empty'])
        self.assertEqual(empty['model'], 'sector_yaw_pitch')
        self.assertEqual(empty['algorithm'], 'sector')
        self.assertEqual(empty['targetPosition'], [1.2, 0, 1.3])
        self.assertEqual(empty['probabilitySource'], 'shot_frequency')
        self.assertEqual(empty['stageLabel'], 'Prepared inputs')
        self.assertEqual(empty['retainedShots'], 0)
        self.assertEqual(empty['shots'], 512)
        self.assertTrue(empty['conditional'])
        self.assertNotIn('theta', empty)

    def test_candidate_threshold_is_strict_and_order_preserves_unconditional_weights(self):
        points = [point(0, 0, .01), point(1, 0, .010000001),
                  point(2, 0, .2), point(3, 0, .2), point(0, 1, .58)]
        candidates = pose_candidates(list(reversed(points)), 2)
        self.assertEqual([p['basisIndex'] for p in candidates], [4, 2, 3, 1])
        self.assertEqual([p['probability'] for p in candidates], [.58, .2, .2, .010000001])
        self.assertEqual(candidates[1]['tieCount'], 2)
        self.assertEqual(pose_candidates([point(0, 0, .01)], 2), [])
        self.assertEqual(pose_candidates([point(0, 0)], 2), [])

    def test_complete_multi_joint_vectors_and_candidate_routes_are_detached(self):
        angles = [math.pi / 2, math.pi, 3 * math.pi / 2]
        initial = {'numJoints': 3, 'robotModel': 'franka_panda', 'solverModel': 'planar_unit',
                   'previewOnly': True, 'showTarget': False, 'angles': [0, 0, 0]}
        selected = self.history.append([{'angles': angles, 'probability': .7},
                                        {'angles': [0, 0, 0], 'probability': .3}],
                                       2, progress(0), initial, 'multi')
        self.assertEqual(selected['basisIndex'], 57)
        self.assertEqual(selected['angles'], angles)
        self.assertEqual(selected['fromAngles'], [0, 0, 0])
        self.assertEqual(selected['numJoints'], 3)
        self.assertTrue(selected['previewOnly'])
        alternative = candidate_pose(selected, 0)
        self.assertEqual(alternative['angles'], [0, 0, 0])
        alternative['angles'][0] = -5
        selected['candidates'][0]['angles'][0] = -6
        self.assertEqual(self.history.snapshot()[0]['angles'], angles)
        self.assertEqual(self.history.snapshot()[0]['candidates'][0]['angles'], angles)
        self.assertIsNone(candidate_pose(selected, 999))

    def test_changes_to_nonmaximum_candidates_are_retained_within_a_step(self):
        first = self.append(points=[point(0, 0, .6), point(1, 0, .2)], step=0)
        second = self.append(points=[point(0, 0, .6), point(1, 0, .3)], step=0)
        self.assertNotEqual(first['id'], second['id'])
        completed = self.append(points=[point(0, 0, .6), point(1, 0, .3)], step=0)
        self.assertEqual(second['id'], completed['id'])


if __name__ == '__main__':
    unittest.main()
