"""Check real HTTP streaming and actual Grover-step measurement probabilities."""
import importlib
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sphere'))
from serve import create_server
from web_visualization import WebVisualizer, VisualizationError, create_visualizer, reference_angles
from inverse_kinematics import Problem, simulate


class VisualizationTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server()
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.runs = []

    def tearDown(self):
        # A failed assertion must not strand a paused simulator thread.
        state = self.server.RequestHandlerClass.keywords['simulation'].snapshot()
        if state['sessionId']:
            self.server.RequestHandlerClass.keywords['simulation'].cancel(state['sessionId'])
        for thread, _, _ in self.runs:
            thread.join(timeout=2)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def visualizer(self, pause_after_step=False, **kwargs):
        kwargs.setdefault('delay', 0)
        kwargs.setdefault('timeout', 1)
        v = WebVisualizer(2, (1, 1), server_url=self.url, **kwargs)
        v._request('/api/simulation/start', {'pauseAfterStep': pause_after_step})
        v.begin()
        return v

    def background_run(self, callback):
        done, result = Event(), {}
        def run():
            try:
                result['value'] = callback()
            except Exception as error:
                result['error'] = error
            finally:
                done.set()
        thread = Thread(target=run, daemon=True)
        thread.start()
        self.runs.append((thread, done, result))
        return done, result

    def wait_for_pause(self, visualizer, step):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = visualizer._request('/api/simulation')
            if (state['playback']['waitingForContinue'] and state['playback']['pausedStep'] == step
                    and visualizer.frames and visualizer.frames[-1]['progress']['step'] == step):
                return state
            time.sleep(0.01)
        self.fail(f'Simulator did not pause at step {step}: {state}')

    def test_live_http_streams_all_outcomes_and_correct_weights(self):
        v = self.visualizer()
        initial = v._request('/api/simulation')['input']
        self.assertEqual(initial['numBits'], 2)
        self.assertAlmostEqual(initial['theta'], 0)
        self.assertAlmostEqual(initial['phi'], math.pi / 2)
        _, report = simulate(Problem(), shots=32, step_callback=v.send_step)
        v.finish()
        self.assertEqual([f['progress']['step'] for f in v.frames], [0, 1, 2])
        for frame, expected_good, expected_bad in zip(v.frames,
                                                    (1/16, 25/64, 121/256),
                                                    (1/16, 1/64, 1/256)):
            self.assertEqual(len(frame['points']), 16)
            self.assertAlmostEqual(sum(p['probability'] for p in frame['points']), 1)
            for a, point in enumerate(frame['points']):
                self.assertAlmostEqual(point['theta'], (a & 3) * math.pi / 2)
                self.assertAlmostEqual(point['phi'], (a >> 2) * math.pi / 2)
                self.assertAlmostEqual(point['probability'], expected_good if a in (4, 13) else expected_bad)
        final = v._request('/api/simulation')
        self.assertTrue(final['progress']['completed'])
        self.assertAlmostEqual(final['progress']['successProbability'], report['success_probability'])
        self.assertEqual(final['points'], v.frames[-1]['points'])

    def test_two_producers_bind_different_pages_and_poll_their_own_results(self):
        viewers = [WebVisualizer(2, (1, 1), server_url=self.url, delay=0, timeout=2)
                   for _ in range(2)]
        for viewer in viewers:
            viewer._request('/api/simulation/start', {})
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(lambda viewer: viewer.begin(), viewers))
        self.assertNotEqual(viewers[0].session_id, viewers[1].session_id)
        first, second = viewers
        first.send_step(0, [1 / 16] * 16, 0, 0.125)
        self.assertIsNone(second._request('/api/simulation')['points'])
        second.send_step(0, [1 / 16] * 16, 0, 0.125)
        self.assertEqual(first._request('/api/simulation')['sessionId'], first.session_id)
        self.assertEqual(second._request('/api/simulation')['sessionId'], second.session_id)

    def test_both_gate_simulators_stream_once_and_preserve_results(self):
        for name in ('ik_cartesian_2r', 'ik_polar_2r'):
            with self.subTest(encoding=name):
                module = importlib.import_module(name)
                config = (module.Config(fraction_bits=0) if 'cartesian' in name else
                          module.Config(fraction_bits=1, azimuth_bits=3))
                steps = []
                def callback(k, probabilities, total, success):
                    steps.append((k, probabilities.copy(), total, success))
                report, _, _ = module.run_experiment(config, shots=32, timing_repeats=2,
                                                      step_callback=callback)
                self.assertEqual([s[0] for s in steps], [0, 1, 2])
                self.assertAlmostEqual(report['search']['success_probability'], 121/128, places=9)
                for (_, probabilities, total, success), expected in zip(steps, (1/8, 25/32, 121/128)):
                    self.assertEqual(total, 2)
                    self.assertAlmostEqual(probabilities.sum(), 1, places=9)
                    self.assertAlmostEqual(success, expected, places=9)
                self.assertIn('visualization_callback_seconds', report['timings'])

    def test_qiskit_generalized_callback_matches_compressed_steps(self):
        streams = []
        for backend in ('qiskit', 'compressed'):
            frames = []
            simulate(Problem(), shots=16, backend=backend,
                     step_callback=lambda k, p, total, success: frames.append(p.copy()))
            streams.append(frames)
        np.testing.assert_allclose(streams[0], streams[1], atol=1e-9)

    def test_zero_probability_states_are_omitted_without_postselection(self):
        v = WebVisualizer(2, (0, 0), server_url=self.url, delay=0, timeout=1)
        v._request('/api/simulation/start', {})
        v.begin()
        simulate(Problem(target=(0, 0)), shots=16, step_callback=v.send_step)
        self.assertEqual(len(v.frames[0]['points']), 16)
        self.assertEqual(len(v.frames[1]['points']), 4)
        self.assertAlmostEqual(sum(p['probability'] for p in v.frames[1]['points']), 1)

    def test_starting_another_page_preserves_the_current_stream(self):
        v = self.visualizer()
        other = v._request('/api/simulation/start', {})
        self.assertNotEqual(other['sessionId'], v.session_id)
        v.send_step(0, [1/16]*16, 2, 1/8)
        self.assertEqual(v._request('/api/simulation')['sessionId'], v.session_id)
        self.assertIsNone(v._request('/api/simulation?sessionId=' + other['sessionId'])['points'])

    def test_disabled_visualization_performs_no_network_calls(self):
        with patch('web_visualization.urlopen', side_effect=AssertionError('Unexpected HTTP')):
            self.assertIsNone(create_visualizer(SimpleNamespace(visualize=False),
                                                angle_bits=2, target=(1, 1)))

    def test_reference_pose_and_input_validation(self):
        for target in ((1, 1), (0, 0), (-1, 1), (2, 0)):
            theta, phi = reference_angles(target)
            np.testing.assert_allclose((math.cos(theta)+math.cos(theta+phi),
                                        math.sin(theta)+math.sin(theta+phi)), target, atol=1e-12)
        self.assertEqual(reference_angles((1, 1), (0, 90)), (0, math.pi/2))
        with self.assertRaisesRegex(VisualizationError, 'not the requested target'):
            reference_angles((1, 1), (0, 0))
        with self.assertRaises(VisualizationError):
            WebVisualizer(7, (1, 1))
        with self.assertRaises(VisualizationError):
            WebVisualizer(2, (1, 1), delay=math.nan)
        with self.assertRaisesRegex(VisualizationError, '2 through 16'):
            WebVisualizer(2, (1, 0), n_joints=1)

    def test_multi_joint_stream_retains_complete_angles_and_unconditional_probability(self):
        v = WebVisualizer(2, (1, 0), n_joints=3, server_url=self.url, delay=0, timeout=1)
        v._request('/api/simulation/start', {})
        v.begin()
        values = np.zeros(64)
        values[57], values[1], values[0] = .7, .295, .005
        v.send_step(0, values, 0, .7)
        v.finish()
        state = v._request('/api/simulation')
        self.assertEqual(state['input']['numJoints'], 3)
        self.assertEqual(state['input']['robotModel'], 'planar_chain')
        self.assertFalse(state['input']['previewOnly'])
        self.assertTrue(state['input']['showTarget'])
        self.assertEqual(state['input']['targetPosition'], [1, 0, .60])
        self.assertEqual([point['angles'] for point in state['points']], [
            [math.pi / 2, 0, 0], [math.pi / 2, math.pi, 3 * math.pi / 2]])
        np.testing.assert_allclose([point['probability'] for point in state['points']], [.295, .7])
        self.assertAlmostEqual(sum(point['probability'] for point in state['points']), .995)
        self.assertEqual(state['robot']['poses'][0]['basisIndex'], 57)
        self.assertEqual(len(state['robot']['poses'][0]['candidates']), 2)
        self.assertTrue(v.report()['retained_probabilities_are_unconditional'])
        self.assertEqual(v.report()['retained_probability_threshold'], .01)

    def test_large_uniform_distribution_keeps_maximum_but_no_above_one_percent_candidates(self):
        v = WebVisualizer(2, (1, 0), n_joints=7, server_url=self.url, delay=0, timeout=1)
        v._request('/api/simulation/start', {})
        v.begin()
        v.send_step(0, np.ones(4 ** 7) / 4 ** 7, 0, .125)
        state = v._request('/api/simulation')
        self.assertEqual(len(state['points']), 1)
        self.assertEqual(state['points'][0]['angles'], [0] * 7)
        self.assertEqual(state['points'][0]['probability'], 1 / 4 ** 7)
        self.assertEqual(state['robot']['poses'][0]['candidates'], [])
        self.assertEqual(state['robot']['poses'][0]['probability'], 1 / 4 ** 7)
        self.assertEqual(state['robot']['poses'][0]['tieCount'], 4 ** 7)

    def test_factory_supports_real_three_joint_grover_without_changing_solver_results(self):
        args = SimpleNamespace(visualize=True, visualization_url=self.url,
                               visualization_delay=0, visualization_timeout=1, visualization_angles=None)
        WebVisualizer(2, (1, 0), server_url=self.url)._request('/api/simulation/start', {})
        v = create_visualizer(args, angle_bits=2, target=(1, 0), n_joints=3)
        problem = Problem(n_joints=3, target=(1, 0))
        _, report = simulate(problem, iterations=1, shots=16, step_callback=v.send_step)
        v.finish()
        state = v._request('/api/simulation')
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1])
        self.assertEqual(state['input']['numJoints'], 3)
        self.assertTrue(state['progress']['completed'])
        self.assertAlmostEqual(state['progress']['successProbability'], report['success_probability'])
        self.assertEqual(len(state['robot']['poses']), 2)

    def test_manual_next_gates_real_grover_evolution_one_step_at_a_time(self):
        v = self.visualizer(pause_after_step=True, timeout=0.2)
        def run():
            _, report = simulate(Problem(), shots=16, step_callback=v.send_step)
            v.finish()
            return report
        done, result = self.background_run(run)
        self.wait_for_pause(v, 0)
        # A human pause is intentionally longer than the request/initial timeout.
        time.sleep(0.3)
        self.assertFalse(done.is_set())
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0])
        control = {'sessionId': v.session_id, 'action': 'next', 'step': 0}
        v._request('/api/simulation/control', control)
        self.wait_for_pause(v, 1)
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1])
        self.assertAlmostEqual(v.frames[1]['progress']['successProbability'], 25/32)
        with self.assertRaisesRegex(VisualizationError, '409'):
            v._request('/api/simulation/control', control)
        v._request('/api/simulation/control', {**control, 'step': 1})
        self.assertTrue(done.wait(3), result)
        self.assertNotIn('error', result)
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1, 2])
        self.assertTrue(v.frames[-1]['progress']['completed'])
        self.assertAlmostEqual(result['value']['success_probability'], 121/128)

    def test_skip_releases_manual_wait_and_bypasses_all_remaining_delays(self):
        v = self.visualizer(pause_after_step=True)
        def run():
            simulate(Problem(), shots=16, step_callback=v.send_step)
            v.finish()
        done, result = self.background_run(run)
        self.wait_for_pause(v, 0)
        v.delay = 5
        start = time.monotonic()
        v._request('/api/simulation/control', {'sessionId': v.session_id, 'action': 'skip'})
        self.assertTrue(done.wait(2), result)
        self.assertNotIn('error', result)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1, 2])
        self.assertTrue(v.frames[-1]['progress']['completed'])
        self.assertTrue(v.report()['playback']['skipToEnd'])

    def test_skip_interrupts_automatic_pacing_before_the_next_frame(self):
        v = self.visualizer(delay=5)
        def run():
            v.send_step(0, [1/16]*16, 0, 1/8)
            v.finish()
        done, result = self.background_run(run)
        time.sleep(0.2)
        self.assertFalse(done.is_set())
        self.assertEqual(v.frames, [])
        v._request('/api/simulation/control', {'sessionId': v.session_id, 'action': 'skip'})
        self.assertTrue(done.wait(2), result)
        self.assertNotIn('error', result)
        self.assertTrue(v.frames[-1]['progress']['completed'])

    def test_cancel_releases_a_paused_simulator_with_an_error(self):
        v = self.visualizer(pause_after_step=True)
        done, result = self.background_run(
            lambda: simulate(Problem(), shots=16, step_callback=v.send_step))
        self.wait_for_pause(v, 0)
        v._request('/api/simulation/cancel', {'sessionId': v.session_id})
        self.assertTrue(done.wait(2), result)
        self.assertIsInstance(result.get('error'), VisualizationError)
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0])

    def test_new_waiting_page_does_not_interrupt_a_paused_simulator(self):
        v = self.visualizer(pause_after_step=True)
        done, result = self.background_run(
            lambda: simulate(Problem(), shots=16, step_callback=v.send_step))
        self.wait_for_pause(v, 0)
        other = v._request('/api/simulation/start', {})
        self.assertNotEqual(other['sessionId'], v.session_id)
        self.assertEqual(v._request('/api/simulation')['sessionId'], v.session_id)
        self.assertFalse(done.is_set())
        v._request('/api/simulation/control', {'sessionId': v.session_id, 'action': 'skip'})
        self.assertTrue(done.wait(3), result)
        self.assertNotIn('error', result)
        self.assertEqual([frame['progress']['step'] for frame in v.frames], [0, 1, 2])
        self.assertEqual(v._request('/api/simulation?sessionId=' + other['sessionId'])['status'], 'waiting')

    def test_zero_iteration_run_finishes_without_a_manual_next_click(self):
        v = self.visualizer(pause_after_step=True)
        def run():
            simulate(Problem(), iterations=0, shots=16, step_callback=v.send_step)
            v.finish()
        done, result = self.background_run(run)
        self.assertTrue(done.wait(2), result)
        self.assertNotIn('error', result)
        self.assertEqual(len(v.frames), 1)
        self.assertTrue(v.frames[0]['progress']['completed'])
        self.assertFalse(v.report()['playback']['waitingForContinue'])

    def test_outdated_server_has_clear_restart_error(self):
        v = WebVisualizer(2, (1, 1), delay=0)
        v.session_id = 'legacy-session'
        with self.assertRaisesRegex(VisualizationError, 'Restart sphere/serve.py'):
            v._accept_state({'sessionId': v.session_id, 'status': 'ready'})


if __name__ == '__main__':
    unittest.main()
