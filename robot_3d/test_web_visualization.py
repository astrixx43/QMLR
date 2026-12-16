"""Actual spatial Grover marginals streamed through the local HTTP API."""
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
from robot_models import RobotSpec
from quantum_ik_3d import Problem, simulate
from web_visualization import WebVisualizer, VisualizationError, create_visualizer, visualization_model


class SpatialVisualizationTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server()
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.workers = []

    def tearDown(self):
        simulation = self.server.RequestHandlerClass.keywords['simulation']
        state = simulation.snapshot()
        if state['sessionId']:
            simulation.cancel(state['sessionId'])
        for worker in self.workers:
            worker.join(2)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def viewer(self, problem, pause=False):
        viewer = WebVisualizer(problem.angle_bits, problem.target, robot=problem.robot,
                               server_url=self.url, delay=0, timeout=1)
        viewer._request('/api/simulation/start', {'pauseAfterStep': pause})
        viewer.begin()
        return viewer

    def test_two_spatial_angles_keep_target_z_and_actual_3d_branch_probabilities(self):
        problem = Problem()
        viewer = self.viewer(problem)
        initial = viewer._request('/api/simulation')['input']
        self.assertEqual(initial['robotModel'], 'spatial_chain')
        self.assertEqual(initial['robotDimension'], 3)
        self.assertEqual(initial['numJoints'], 2)
        self.assertEqual(initial['targetPosition'], [1, 0, 1])
        self.assertEqual(initial['angles'], [0, 0])
        _, streamed = simulate(problem, shots=32, step_callback=viewer.send_step)
        viewer.finish()
        _, baseline = simulate(problem, shots=32)
        self.assertEqual(streamed['raw_joint_counts'], baseline['raw_joint_counts'])
        self.assertEqual(streamed['success_probability'], baseline['success_probability'])
        self.assertEqual([frame['progress']['step'] for frame in viewer.frames], [0, 1, 2])
        self.assertAlmostEqual(viewer.frames[-1]['progress']['successProbability'], 121 / 128)
        points = viewer.frames[-1]['points']
        high = [(point['theta'], point['phi']) for point in points if point['probability'] > .1]
        self.assertEqual(high, [(0, math.pi / 2), (math.pi, 3 * math.pi / 2)])
        final = viewer._request('/api/simulation')
        self.assertTrue(final['progress']['completed'])
        self.assertEqual(final['robot']['poses'][-1]['robotDimension'], 3)
        self.assertEqual(final['robot']['poses'][-1]['targetPosition'], [1, 0, 1])

    def test_three_spatial_joints_retain_all_coordinates_and_unconditional_weights(self):
        problem = Problem(robot=RobotSpec.unit_arm(3), target=(0, 2, 1))
        viewer = self.viewer(problem)
        _, streamed = simulate(problem, iterations=1, shots=16, step_callback=viewer.send_step)
        viewer.finish()
        baseline_state, baseline = simulate(problem, iterations=1, shots=16)
        self.assertEqual(streamed['raw_joint_counts'], baseline['raw_joint_counts'])
        state = viewer._request('/api/simulation')
        self.assertEqual(state['input']['targetPosition'], [0, 2, 1])
        self.assertEqual(state['input']['robotModel'], 'spatial_chain')
        self.assertTrue(state['input']['showTarget'])
        self.assertEqual([pose['step'] for pose in state['robot']['poses']], [0, 1])
        final_probabilities = np.abs(baseline_state.amplitudes) ** 2
        for point in state['points']:
            self.assertEqual(len(point['angles']), 3)
            index = sum(round(angle / (math.pi / 2)) << (2 * joint)
                        for joint, angle in enumerate(point['angles']))
            # Marginals are retained as unconditional, never conditioned on
            # the browse threshold or the target-position acceptance event.
            self.assertAlmostEqual(point['probability'], final_probabilities[index])
        self.assertAlmostEqual(state['progress']['successProbability'], baseline['success_probability'])

    def test_callback_receives_detached_marginals_and_does_not_change_state(self):
        captured = []
        def callback(step, probabilities, total, success):
            captured.append((step, probabilities.copy(), total, success))
            probabilities[:] = 0
        _, actual = simulate(Problem(), iterations=1, shots=16, step_callback=callback)
        _, baseline = simulate(Problem(), iterations=1, shots=16)
        self.assertEqual(actual['raw_joint_counts'], baseline['raw_joint_counts'])
        self.assertEqual([value[0] for value in captured], [0, 1])
        self.assertTrue(all(abs(value[1].sum() - 1) < 1e-12 for value in captured))

    def test_manual_step_controls_pause_real_spatial_evolution(self):
        problem = Problem()
        viewer = self.viewer(problem, pause=True)
        done, result = Event(), {}
        def run():
            try:
                result['value'] = simulate(problem, iterations=1, shots=8, step_callback=viewer.send_step)
                viewer.finish()
            except Exception as error:
                result['error'] = error
            finally:
                done.set()
        worker = Thread(target=run, daemon=True)
        self.workers.append(worker)
        worker.start()
        deadline = time.monotonic() + 3
        state = None
        while time.monotonic() < deadline:
            state = viewer._request('/api/simulation')
            if state['playback']['waitingForContinue'] and viewer.frames:
                break
            time.sleep(.01)
        self.assertTrue(state['playback']['waitingForContinue'])
        self.assertFalse(done.is_set())
        self.assertEqual([frame['progress']['step'] for frame in viewer.frames], [0])
        viewer._request('/api/simulation/control', {'sessionId': viewer.session_id, 'action': 'next', 'step': 0})
        self.assertTrue(done.wait(3), result)
        self.assertNotIn('error', result)
        self.assertTrue(viewer._request('/api/simulation')['progress']['completed'])

    def test_supported_geometry_is_matched_and_arbitrary_dh_is_not_relabelled(self):
        self.assertEqual(visualization_model(RobotSpec.unit_arm(7)), 'spatial_chain')
        panda = RobotSpec.from_file(Path(__file__).resolve().parent / 'robots/franka_panda.json')
        self.assertEqual(visualization_model(panda), 'franka_panda')
        viewer = WebVisualizer(1, panda.fk([0] * 7), robot=panda, delay=0)
        self.assertEqual(viewer.initial_payload()['robotModel'], 'franka_panda')
        self.assertTrue(viewer.initial_payload()['showTarget'])
        for robot in (RobotSpec(kind='dh', rows=((1, 0, 0, 0), (1, 0, 0, 0))),
                      RobotSpec(lengths=(1, 2)), RobotSpec(base_xyz=(1, 0, 0))):
            with self.assertRaisesRegex(VisualizationError, 'no matching MuJoCo viewer'):
                visualization_model(robot)

    def test_disabled_factory_does_not_contact_server(self):
        with patch.object(WebVisualizer, '_request', side_effect=AssertionError('Unexpected network request')):
            self.assertIsNone(create_visualizer(SimpleNamespace(visualize=False), problem=Problem()))


if __name__ == '__main__':
    unittest.main()
