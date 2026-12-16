"""Robot history and frame routing, independent of OpenGL availability."""

from http.client import HTTPConnection
import json
import math
from threading import Thread
import unittest
from unittest.mock import Mock

from serve import TorusRequestHandler, create_server


class FakeRenderer:
    def __init__(self):
        self.calls = []
        self.closed = False
        self.failure = None

    def render(self, pose, frame, camera=None, image_format='png'):
        if self.failure:
            raise RuntimeError(self.failure)
        self.calls.append((pose, frame, camera, image_format) if image_format == 'jpeg' else
                          (pose, frame) if camera is None else (pose, frame, camera))
        return b'\xff\xd8\xffexample' if image_format == 'jpeg' else b'\x89PNG\r\n\x1a\nexample'

    def close(self):
        self.closed = True


class FrameDisconnectTests(unittest.TestCase):
    def test_cancelled_preview_write_handles_windows_connection_abort(self):
        handler = object.__new__(TorusRequestHandler)
        handler.robot_renderer = FakeRenderer()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = Mock()
        handler.wfile.write.side_effect = ConnectionAbortedError(10053, 'Preview cancelled')

        handler.render_robot_image({}, 15)

        handler.send_response.assert_called_once_with(200)
        handler.wfile.write.assert_called_once_with(b'\x89PNG\r\n\x1a\nexample')


class RobotApiTests(unittest.TestCase):
    def setUp(self):
        self.renderer = FakeRenderer()
        self.server = create_server(robot_renderer=self.renderer)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.session = self.request('POST', '/api/simulation/start')[2]['sessionId']
        self.request('POST', '/api/simulation', {'numBits': 2, 'theta': math.pi / 2, 'phi': 0})

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.assertTrue(self.renderer.closed)

    def request(self, method, path, body=None):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        connection.request(method, path, json.dumps(body) if body is not None else None,
                           {'Content-Type': 'application/json'})
        response = connection.getresponse()
        raw = response.read()
        result = json.loads(raw) if 'json' in response.getheader('Content-Type', '') else raw
        status, headers = response.status, dict(response.getheaders())
        connection.close()
        return status, headers, result

    def step(self, step, completed=False):
        points = [{'theta': 0, 'phi': math.pi / 2, 'probability': 0.6},
                  {'theta': math.pi / 2, 'phi': 0, 'probability': 0.4}]
        return self.request('POST', '/api/simulation/points', {
            'sessionId': self.session, 'points': points,
            'progress': {'step': step, 'totalSteps': 2, 'completed': completed, 'successProbability': 0.6},
        })[2]

    def frame_path(self, pose_id=1, frame=15, session=None):
        return f'/api/robot/frame?sessionId={session or self.session}&id={pose_id}&frame={frame}'

    def test_fast_run_retains_each_step_and_final_repost_does_not_replay(self):
        for step in (0, 1, 2):
            self.step(step)
        final = self.step(2, completed=True)
        poses = final['robot']['poses']
        self.assertEqual([p['step'] for p in poses], [0, 1, 2])
        self.assertEqual(len({p['id'] for p in poses}), 3)
        self.assertTrue(poses[-1]['completed'])
        self.assertEqual(poses[-1]['theta'], 0)  # Chosen by probability, not the target.
        self.assertEqual(poses[-1]['phi'], math.pi / 2)
        for pose in poses:
            status, headers, image = self.request('GET', self.frame_path(pose['id']))
            self.assertEqual(status, 200)
            self.assertEqual(headers['X-Robot-Engine'], 'MuJoCo')
            self.assertTrue(image.startswith(b'\x89PNG'))
        self.assertEqual(len(self.renderer.calls), 3)

    def test_frames_survive_another_window_starting(self):
        self.step(0)
        self.assertEqual(self.request('GET', self.frame_path(session='stale'))[0], 409)
        self.assertEqual(self.request('GET', self.frame_path(pose_id=100))[0], 409)
        for index in (-1, 16, 'invalid'):
            self.assertEqual(self.request('GET', self.frame_path(frame=index))[0], 400)
        self.assertEqual(self.renderer.calls, [])
        other = self.request('POST', '/api/simulation/start')[2]
        self.assertEqual(self.request('GET', self.frame_path())[0], 200)
        self.assertEqual(self.request('GET', f"/api/simulation?sessionId={other['sessionId']}")[2]['robot']['poses'], [])

    def test_render_failure_does_not_break_the_distribution_api(self):
        selected = self.step(0)
        self.renderer.failure = 'MuJoCo dependencies unavailable'
        response = self.request('GET', self.frame_path())
        self.assertEqual(response[0], 503)
        self.assertIn('dependencies', response[2]['error'])
        self.assertEqual(self.request('GET', '/api/simulation')[2], selected)

    def test_empty_distribution_has_no_renderable_arm_pose(self):
        empty = self.request('POST', '/api/simulation/points', {'points': []})[2]
        self.assertTrue(empty['robot']['poses'][0]['empty'])
        self.assertEqual(self.request('GET', self.frame_path())[0], 404)
        self.assertEqual(self.renderer.calls, [])

    def test_sector_metadata_is_validated_and_propagates_to_rendering(self):
        waiting = self.request('POST', '/api/simulation/start')[2]
        initial = {'numBits': 3, 'theta': math.pi / 2, 'phi': math.pi / 2,
                   'algorithm': 'sector', 'robotModel': 'sector_yaw_pitch',
                   'targetPosition': [0, 1, 2], 'probabilitySource': 'shot_frequency'}
        invalid = [
            {**initial, 'robotModel': 'planar_2r'}, {**initial, 'algorithm': 'other'},
            {**initial, 'targetPosition': [0, 1]}, {**initial, 'targetPosition': [0, 1, math.nan]},
            {**initial, 'showTarget': 1}, {**initial, 'reachabilityDistance': -1},
            {**initial, 'probabilitySource': 'amplitudes'},
        ]
        for payload in invalid:
            self.assertEqual(self.request('POST', '/api/simulation', payload)[0], 400)
            self.assertEqual(self.request('GET', '/api/simulation')[2], waiting)
        self.session = waiting['sessionId']
        self.assertEqual(self.request('POST', '/api/simulation', initial)[0], 200)
        points = [{'theta': math.pi / 2, 'phi': math.pi / 2, 'probability': 1}]
        progress = {'kind': 'sector', 'stageLabel': 'Pitch sectors computed', 'step': 2,
                    'totalSteps': 2, 'completed': True, 'successProbability': 1,
                    'shots': 32, 'retainedShots': 32, 'conditional': True}
        before = self.request('GET', '/api/simulation')[2]
        for changes in ({'shots': 0}, {'retainedShots': 33}, {'conditional': 1}, {'stageLabel': ''}, {'kind': 'grover'}):
            self.assertEqual(self.request('POST', '/api/simulation/points', {
                'sessionId': self.session, 'points': points, 'progress': {**progress, **changes}})[0], 400)
            self.assertEqual(self.request('GET', '/api/simulation')[2], before)
        self.assertEqual(self.request('POST', '/api/simulation/points', {'sessionId': self.session, 'points': points, 'progress': progress})[0], 200)
        self.assertEqual(self.request('GET', self.frame_path())[0], 200)
        self.assertEqual(self.renderer.calls[0][0]['model'], 'sector_yaw_pitch')
        self.assertEqual(self.renderer.calls[0][0]['targetPosition'], [0, 1, 2])

    def test_candidate_browsing_is_scoped_to_the_stored_step_and_session(self):
        state = self.step(0)
        candidates = state['robot']['poses'][0]['candidates']
        self.assertEqual([candidate['basisIndex'] for candidate in candidates], [4, 1])
        self.assertEqual(self.request('GET', self.frame_path() + '&candidate=1')[0], 200)
        selected = self.renderer.calls[-1][0]
        self.assertEqual(selected['angles'], [math.pi / 2, 0])
        self.assertEqual(selected['probability'], .4)
        self.assertEqual(self.request('GET', self.frame_path() + '&candidate=3')[0], 409)
        for invalid in ('-1', '', 'nan'):
            self.assertEqual(self.request('GET', self.frame_path() + '&candidate=' + invalid)[0], 400)
        self.request('POST', '/api/simulation/start')
        self.assertEqual(self.request('GET', self.frame_path() + '&candidate=1')[0], 200)

    def test_demo_candidates_are_resolved_only_from_trusted_bundled_recordings(self):
        before = self.request('GET', '/api/simulation')[2]
        path = '/api/robot/demo-frame?demo=grover&step=2&basisIndex=13&frame=15'
        self.assertEqual(self.request('GET', path)[0], 200)
        pose = self.renderer.calls[-1][0]
        self.assertEqual(pose['angles'], [math.pi / 2, 3 * math.pi / 2])
        self.assertAlmostEqual(pose['probability'], .47265625)
        self.assertNotIn('recordedFrames', pose)
        for changes in (path.replace('basisIndex=13', 'basisIndex=0'),
                        path.replace('demo=grover', 'demo=../serve'),
                        path.replace('step=2', 'step=3'), path.replace('frame=15', 'frame=-1')):
            self.assertEqual(self.request('GET', changes)[0], 400)
        self.assertEqual(self.request('GET', '/api/simulation')[2], before)

    def test_multi_joint_states_validate_all_angles_and_preserve_full_vectors(self):
        self.session = self.request('POST', '/api/simulation/start')[2]['sessionId']
        initial = {'numBits': 2, 'numJoints': 7, 'angles': [0] * 7,
                   'robotModel': 'franka_panda', 'solverModel': 'planar_unit',
                   'previewOnly': True, 'showTarget': True}
        self.assertEqual(self.request('POST', '/api/simulation', initial)[0], 200)
        angles = [0, math.pi / 2, math.pi, 3 * math.pi / 2, 0, math.pi / 2, math.pi]
        posted = self.request('POST', '/api/simulation/points', {
            'sessionId': self.session,
            'points': [{'angles': angles, 'probability': .7}, {'angles': [0] * 7, 'probability': .3}]})
        self.assertEqual(posted[0], 200)
        state = posted[2]
        self.assertEqual(state['points'][0]['angles'], angles)
        self.assertFalse(state['input']['showTarget'])
        self.assertEqual(state['robot']['poses'][0]['angles'], angles)
        self.assertEqual(self.request('GET', self.frame_path())[0], 200)
        self.assertEqual(self.renderer.calls[-1][0]['angles'], angles)
        for invalid_angles in (angles[:-1], [0] * 6 + [math.nan], [0] * 6 + [.1]):
            self.assertEqual(self.request('POST', '/api/simulation/points', {
                'sessionId': self.session, 'points': [{'angles': invalid_angles, 'probability': .7}]})[0], 400)
        self.assertEqual(self.request('POST', '/api/simulation/points', {
            'sessionId': self.session,
            'points': [{'angles': angles, 'probability': .7}, {'angles': [0] * 7, 'probability': .7}]})[0], 400)
        self.assertEqual(self.request('GET', '/api/simulation')[2], state)

    def test_default_spatial_preview_does_not_modify_a_simulation(self):
        before = self.request('GET', '/api/simulation')[2]
        response = self.request('GET', '/api/robot/default-frame')
        self.assertEqual(response[0], 200)
        self.assertEqual(response[1]['X-Robot-Engine'], 'MuJoCo')
        pose, frame = self.renderer.calls[-1]
        self.assertEqual(pose['model'], 'spatial_chain')
        self.assertEqual(pose['numJoints'], 3)
        self.assertEqual(len(pose['angles']), 3)
        self.assertEqual(pose['angles'], pose['fromAngles'])
        self.assertFalse(pose['showTarget'])
        self.assertEqual(frame, 15)
        self.assertEqual(self.request('GET', '/api/simulation')[2], before)
        self.assertEqual(self.request('GET', '/api/robot/default-frame?angles=0,0')[0], 400)

    def test_camera_orbit_is_routed_without_changing_joint_pose_or_session(self):
        selected = self.step(0)
        before = self.request('GET', self.frame_path())[2]
        path = self.frame_path() + '&cameraAzimuth=45&cameraElevation=12&cameraZoom=0.8'
        self.assertEqual(self.request('GET', path)[0], 200)
        pose, frame, camera = self.renderer.calls[-1]
        self.assertEqual(camera, (45.0, 12.0, .8))
        self.assertEqual(frame, 15)
        self.assertEqual(pose['angles'], selected['robot']['poses'][0]['angles'])
        self.assertEqual(before, self.request('GET', path)[2])
        self.assertEqual(self.request('GET', self.frame_path(session='wrong') + '&cameraAzimuth=45&cameraElevation=12&cameraZoom=0.8')[0], 409)
        self.assertEqual(self.request('GET', '/api/robot/default-frame?cameraAzimuth=45&cameraElevation=12&cameraZoom=0.8')[0], 200)
        self.assertEqual(self.renderer.calls[-1][2], (45.0, 12.0, .8))
        demo = '/api/robot/demo-frame?demo=grover&step=2&basisIndex=13&frame=15'
        self.assertEqual(self.request('GET', demo + '&cameraAzimuth=45&cameraElevation=12&cameraZoom=0.8')[0], 200)
        self.assertEqual(self.renderer.calls[-1][2], (45.0, 12.0, .8))
        for invalid in ('&cameraAzimuth=45', '&cameraAzimuth=nan&cameraElevation=0&cameraZoom=1',
                        '&cameraAzimuth=400&cameraElevation=0&cameraZoom=1',
                        '&cameraAzimuth=1&cameraElevation=0&cameraZoom=0',
                        '&cameraAzimuth=1&cameraAzimuth=2&cameraElevation=0&cameraZoom=1'):
            self.assertEqual(self.request('GET', self.frame_path() + invalid)[0], 400)

    def test_interactive_camera_frames_use_compact_jpeg_without_changing_png_routes(self):
        self.step(0)
        paths = (self.frame_path(), '/api/robot/default-frame',
                 '/api/robot/demo-frame?demo=grover&step=2&basisIndex=13&frame=15')
        for path in paths:
            separator = '&' if '?' in path else '?'
            orbit = path + separator + 'cameraAzimuth=20&cameraElevation=5&cameraZoom=1'
            with self.subTest(path=path):
                png = self.request('GET', orbit)
                jpeg = self.request('GET', orbit + '&format=jpeg')
                self.assertEqual(png[1]['Content-Type'], 'image/png')
                self.assertEqual(jpeg[0], 200)
                self.assertEqual(jpeg[1]['Content-Type'], 'image/jpeg')
                self.assertTrue(jpeg[2].startswith(b'\xff\xd8\xff'))
                self.assertEqual(self.renderer.calls[-1][-1], 'jpeg')
                self.assertEqual(self.renderer.calls[-1][2], (20.0, 5.0, 1.0))
            self.assertEqual(self.request('GET', orbit + '&format=png')[0], 400)

    def test_overlapping_pose_ids_render_from_the_requested_session(self):
        first = self.step(0)
        other = self.request('POST', '/api/simulation/start')[2]['sessionId']
        self.request('POST', '/api/simulation', {
            'sessionId': other, 'numBits': 2, 'theta': 0, 'phi': 0})
        second = self.request('POST', '/api/simulation/points', {
            'sessionId': other, 'points': [{'theta': math.pi, 'phi': 0, 'probability': 1}]})[2]
        self.assertEqual(first['robot']['poses'][0]['id'], 1)
        self.assertEqual(second['robot']['poses'][0]['id'], 1)
        self.assertEqual(self.request('GET', self.frame_path(session=self.session))[0], 200)
        first_pose = self.renderer.calls[-1][0]
        self.assertEqual(self.request('GET', self.frame_path(session=other))[0], 200)
        second_pose = self.renderer.calls[-1][0]
        self.assertNotEqual(first_pose['angles'], second_pose['angles'])

    def test_spatial_two_angle_input_retains_dimension_and_z_target(self):
        self.session = self.request('POST', '/api/simulation/start')[2]['sessionId']
        payload = {'numBits': 2, 'numJoints': 2, 'robotModel': 'spatial_chain',
                   'robotDimension': 3, 'angles': [0, math.pi / 2],
                   'targetPosition': [1, 0, 1], 'showTarget': True}
        response = self.request('POST', '/api/simulation', payload)
        self.assertEqual(response[0], 200)
        self.assertEqual(response[2]['input']['robotDimension'], 3)
        self.assertEqual(response[2]['input']['theta'], 0)
        self.assertEqual(response[2]['input']['phi'], math.pi / 2)
        state = self.request('POST', '/api/simulation/points', {
            'sessionId': self.session, 'points': [{'angles': [0, math.pi / 2], 'probability': 1}]})[2]
        self.assertEqual(state['robot']['poses'][0]['robotDimension'], 3)
        self.assertEqual(state['robot']['poses'][0]['targetPosition'], [1, 0, 1])
        self.assertEqual(self.request('GET', self.frame_path())[0], 200)
        self.assertEqual(self.renderer.calls[-1][0]['model'], 'spatial_chain')
        self.request('POST', '/api/simulation/start')
        for changes in ({'robotDimension': 2}, {'theta': math.pi}, {'robotDimension': True}, {'robotDimension': None}):
            self.assertEqual(self.request('POST', '/api/simulation', {**payload, **changes})[0], 400)


if __name__ == '__main__':
    unittest.main()
