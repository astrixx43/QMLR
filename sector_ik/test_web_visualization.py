"""Real sector checkpoints, sampled frequencies, and local HTTP playback."""

from collections import Counter
import math
from pathlib import Path
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sphere'))
from serve import create_server

from .arm import forward_kinematics
from .circuit import Format, build_circuit
from .simulator import simulate
from .web_visualization import SectorWebVisualizer, VisualizationError, create_visualizer


def encode_target(fmt, xyz):
    return tuple(fmt.encode(value) % (1 << fmt.width) for value in xyz)


class SectorCheckpointTests(unittest.TestCase):
    def test_target_reference_words_can_be_derived_and_older_servers_are_rejected(self):
        fmt = Format(width=3, fraction=0, prefix=3)
        v = SectorWebVisualizer(fmt, (0, 1, 2))
        self.assertEqual(v.initial_payload()['encodedTargetPosition'], [0, 1, 2])
        self.assertEqual(v.report()['angle_mapping'], {'theta': 'yaw', 'phi': 'pitch'})
        self.assertEqual(v.report()['probability_source'], 'shot_frequency')
        v.session_id = 'test'
        with self.assertRaisesRegex(VisualizationError, 'Restart sphere/serve.py'):
            v._accept_state({'sessionId': 'test', 'status': 'ready', 'playback': {},
                             'input': {'numBits': 3, 'theta': 0, 'phi': 0}})

    def test_trace_preserves_both_arithmetic_circuits_and_reads_actual_stage_registers(self):
        fmt, xyz = Format(width=3, fraction=0, prefix=3), (0, 1, 2)
        for arithmetic in ('gidney', 'cuccaro'):
            with self.subTest(arithmetic=arithmetic):
                plain = build_circuit(fmt, xyz, arithmetic=arithmetic)
                traced = build_circuit(fmt, xyz, arithmetic=arithmetic, trace=True)
                self.assertEqual(traced.circuit, plain.circuit)
                stages = []
                actual = simulate(traced, 32, seed=11, step_callback=lambda k, s, total, label:
                                  stages.append((k, s, total, label)))
                expected = simulate(plain, 32, seed=11)
                self.assertEqual(actual.counts, expected.counts)
                self.assertEqual([stage[0] for stage in stages], [0, 1, 2])
                self.assertEqual([stage[2] for stage in stages], [2, 2, 2])
                self.assertEqual([set(stage[1].counts) for stage in stages], [
                    {(0, 1, 2, 0, 0)}, {(0, 1, 2, 2, 0)}, {(0, 1, 2, 2, 2)},
                ])
                self.assertIn('Yaw', stages[1][3])
                self.assertIn('scratch cleared', stages[2][3])
                with self.assertRaisesRegex(ValueError, 'trace=True'):
                    simulate(plain, 8, step_callback=lambda *args: None)

    def test_visualization_bit_limit_is_checked_before_circuit_construction(self):
        from .__main__ import parser, run
        args = parser().parse_args(['target', '--prefix-bits', '6', '--tail-bits', '1', '--visualize'])
        with patch('sector_ik.__main__.build_circuit', side_effect=AssertionError('Compiled too soon')):
            with self.assertRaisesRegex(ValueError, 'prefix-bits.*tail-bits'):
                run(args)
        with self.assertRaises(VisualizationError):
            SectorWebVisualizer(Format(prefix=6, tail=1))
        with patch('robot_2d.web_visualization.urlopen', side_effect=AssertionError('Unexpected HTTP')):
            self.assertIsNone(create_visualizer(SimpleNamespace(visualize=False), Format(), None, None))


class SectorWebVisualizationTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server()
        self.server_thread = Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.runs = []

    def tearDown(self):
        simulation = self.server.RequestHandlerClass.keywords['simulation']
        state = simulation.snapshot()
        if state['sessionId']:
            simulation.cancel(state['sessionId'])
        for thread in self.runs:
            thread.join(timeout=3)
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=3)

    def visualizer(self, fmt, xyz=None, *, pause=False):
        words = encode_target(fmt, xyz) if xyz is not None else None
        visualizer = SectorWebVisualizer(fmt, xyz, words, server_url=self.url, delay=0, timeout=2)
        visualizer._request('/api/simulation/start', {'pauseAfterStep': pause})
        visualizer.begin()
        return visualizer

    def execute(self, fmt, xyz=None, *, shots=64, seed=7, prepared=None):
        v = self.visualizer(fmt, xyz)
        layout = build_circuit(fmt, prepared, trace=True)
        samples = simulate(layout, shots, seed, step_callback=v.send_stage)
        v.finish()
        return v, samples, v._request('/api/simulation')

    def test_target_http_uses_sector_model_and_one_pose_for_each_real_stage(self):
        fmt, xyz = Format(width=3, fraction=0, prefix=3), (0, 1, 2)
        v, samples, state = self.execute(fmt, xyz, prepared=xyz)
        self.assertEqual(state['input']['robotModel'], 'sector_yaw_pitch')
        self.assertEqual(state['input']['targetPosition'], list(xyz))
        self.assertEqual(state['input']['encodedTargetPosition'], list(xyz))
        self.assertEqual(state['input']['probabilitySource'], 'shot_frequency')
        self.assertEqual(samples.counts, {(0, 1, 2, 2, 2): 64})
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1, 2])
        self.assertTrue(state['progress']['completed'])
        self.assertEqual(state['progress']['kind'], 'sector')
        self.assertEqual(len(state['robot']['poses']), 3)
        self.assertTrue(all(p['model'] == 'sector_yaw_pitch' for p in state['robot']['poses']))
        last = state['robot']['poses'][-1]
        self.assertAlmostEqual(last['theta'], math.pi / 2)
        self.assertAlmostEqual(last['phi'], math.pi / 2)
        self.assertEqual(last['probability'], 1)
        self.assertEqual(last['retainedShots'], 64)
        self.assertEqual(last['probabilitySource'], 'shot_frequency')
        self.assertTrue(last['completed'])

    def test_delayed_postselection_and_tails_match_actual_sampler_counts(self):
        fmt, xyz = Format(width=3, fraction=0, prefix=3, tail=1), (0, 1, 2)
        v, samples, state = self.execute(fmt, xyz, shots=8192)
        independent = simulate(build_circuit(fmt), 8192, seed=7)
        self.assertEqual(samples.counts, independent.counts)
        selected = independent.conditioned(encode_target(fmt, xyz))
        retained = sum(selected.values())
        self.assertGreater(retained, 0)
        self.assertLess(retained, samples.shots)
        expected = Counter()
        for row, count in selected.items():
            expected[row[3:]] += count
        grid = 1 << fmt.angle_width
        actual = {(round(p['theta'] * grid / math.tau), round(p['phi'] * grid / math.tau)):
                  p['probability'] for p in state['points']}
        self.assertEqual(set(actual), set(expected))
        for pair, count in expected.items():
            self.assertAlmostEqual(actual[pair], count / retained)
        self.assertAlmostEqual(sum(actual.values()), 1)
        self.assertTrue(state['progress']['conditional'])
        self.assertEqual(state['progress']['retainedShots'], retained)
        self.assertAlmostEqual(state['progress']['successProbability'], retained / samples.shots)
        self.assertTrue(all(frame['progress']['retainedShots'] == retained for frame in v.frames))

    def test_zero_retained_shots_produce_empty_distributions_and_no_pose(self):
        fmt, xyz = Format(width=3, fraction=0, prefix=3), (0, 1, 2)
        v, samples, state = self.execute(fmt, xyz, shots=1)
        self.assertEqual(sum(samples.conditioned(encode_target(fmt, xyz)).values()), 0)
        self.assertEqual(state['points'], [])
        self.assertEqual(state['progress']['retainedShots'], 0)
        self.assertEqual(len(state['robot']['poses']), 3)
        self.assertTrue(all(p['empty'] for p in state['robot']['poses']))
        self.assertTrue(all(frame['points'] == [] for frame in v.frames))

    def test_unconditioned_delayed_view_hides_reference_and_keeps_all_shots(self):
        fmt = Format(width=3, fraction=0, prefix=2)
        _, samples, state = self.execute(fmt, shots=128)
        self.assertFalse(state['input']['showTarget'])
        self.assertNotIn('targetPosition', state['input'])
        self.assertFalse(state['progress']['conditional'])
        self.assertEqual(state['progress']['retainedShots'], samples.shots)
        self.assertEqual(state['progress']['successProbability'], 1)
        self.assertAlmostEqual(sum(point['probability'] for point in state['points']), 1)
        self.assertTrue(all(not pose['showTarget'] for pose in state['robot']['poses']))

    def test_unreachable_requested_xyz_is_not_replaced_by_reference_fk(self):
        fmt, xyz = Format(width=5, fraction=2, prefix=3), (1.2, 0, 1.3)
        _, _, state = self.execute(fmt, xyz, prepared=xyz)
        self.assertEqual(state['input']['targetPosition'], list(xyz))
        self.assertEqual(state['input']['encodedTargetPosition'], [1.25, 0, 1.25])
        self.assertGreater(state['input']['reachabilityDistance'], 0.5)
        pose = state['robot']['poses'][-1]
        self.assertEqual(pose['targetPosition'], list(xyz))
        self.assertGreater(math.dist(forward_kinematics(pose['theta'], pose['phi']), xyz), 0.5)

    def test_manual_next_and_skip_gate_the_actual_sampler_checkpoints(self):
        fmt, xyz = Format(width=3, fraction=0, prefix=3), (0, 1, 2)
        v = self.visualizer(fmt, xyz, pause=True)
        layout = build_circuit(fmt, xyz, trace=True)
        done, result = Event(), {}
        def run():
            try:
                result['samples'] = simulate(layout, 32, seed=7, step_callback=v.send_stage)
                v.finish()
            except Exception as error:
                result['error'] = error
            finally:
                done.set()
        thread = Thread(target=run, daemon=True)
        self.runs.append(thread)
        thread.start()
        def wait_for_stage(step):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                state = v._request('/api/simulation')
                if (state['playback']['waitingForContinue'] and state['playback']['pausedStep'] == step
                        and len(v.frames) == step + 1):
                    return state
                if done.is_set():
                    self.fail(f'Producer ended before pause: {result}')
                time.sleep(0.01)
            self.fail(f'Producer did not pause at sector stage {step}')
        wait_for_stage(0)
        time.sleep(0.15)
        self.assertFalse(done.is_set())
        self.assertEqual(len(v.frames), 1)
        v._request('/api/simulation/control', {'sessionId': v.session_id, 'action': 'next', 'step': 0})
        paused = wait_for_stage(1)
        self.assertAlmostEqual(paused['points'][0]['theta'], math.pi / 2)
        self.assertAlmostEqual(paused['points'][0]['phi'], 0)
        self.assertFalse(done.is_set())
        v._request('/api/simulation/control', {'sessionId': v.session_id, 'action': 'skip'})
        self.assertTrue(done.wait(3), result)
        self.assertNotIn('error', result)
        self.assertEqual(result['samples'].counts, {(0, 1, 2, 2, 2): 32})
        self.assertTrue(v._request('/api/simulation')['progress']['completed'])


if __name__ == '__main__':
    unittest.main()
