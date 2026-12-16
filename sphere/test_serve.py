"""HTTP-level checks for the local torus simulation API."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import math
from pathlib import Path
from threading import Thread
import unittest

from serve import TorusRequestHandler, create_server


class SimulationApiTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server(root=Path(__file__).resolve().parent)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, payload=None, body=None, content_type='application/json'):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=3)
        if payload is not None:
            body = json.dumps(payload)
        headers = {'Content-Type': content_type} if content_type is not None else {}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        status = response.status
        headers = dict(response.getheaders())
        raw_body = response.read()
        connection.close()
        return status, json.loads(raw_body), headers

    def start(self):
        status, state, _ = self.request('POST', '/api/simulation/start')
        self.assertEqual(status, 200)
        self.assertEqual(state['status'], 'waiting')
        self.assertIsNone(state['input'])
        self.assertIsNone(state['points'])
        return state

    def test_start_accepts_one_input_and_reset_has_a_new_session(self):
        status, state, headers = self.request('GET', '/api/simulation')
        self.assertEqual(status, 200)
        self.assertEqual(state['status'], 'idle')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        payload = {'numBits': 3, 'theta': math.pi / 2, 'phi': math.pi}
        self.assertEqual(self.request('POST', '/api/simulation', payload)[0], 409)
        waiting = self.start()
        status, ready, _ = self.request('POST', '/api/simulation', payload)
        self.assertEqual(status, 200)
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['input'], payload)
        self.assertEqual(ready['sessionId'], waiting['sessionId'])
        self.assertGreater(ready['revision'], waiting['revision'])
        self.assertEqual(self.request('GET', '/api/simulation')[1], ready)
        self.assertEqual(self.request('POST', '/api/simulation', payload)[0], 409)
        restarted = self.start()
        self.assertNotEqual(restarted['sessionId'], ready['sessionId'])
        self.assertEqual(restarted['revision'], 1)
        self.assertEqual(self.request('GET', f"/api/simulation?sessionId={ready['sessionId']}")[1], ready)

    def test_invalid_parameters_leave_the_server_waiting(self):
        self.start()
        valid = {'numBits': 2, 'theta': 0, 'phi': 0}
        invalid_values = [
            {**valid, 'numBits': 0}, {**valid, 'numBits': 7},
            {**valid, 'numBits': 2.5}, {**valid, 'numBits': True},
            {**valid, 'theta': '0'}, {**valid, 'phi': False},
            {**valid, 'theta': math.inf}, {**valid, 'phi': math.nan},
            {'numBits': 2, 'theta': 0}, [],
        ]
        for payload in invalid_values:
            with self.subTest(payload=payload):
                self.assertEqual(self.request('POST', '/api/simulation', payload)[0], 400)
                self.assertEqual(self.request('GET', '/api/simulation')[1]['status'], 'waiting')
        self.assertEqual(self.request('POST', '/api/simulation', valid)[0], 200)

    def test_periodic_angles_are_normalized_in_radians(self):
        self.start()
        status, ready, _ = self.request('POST', '/api/simulation', {
            'numBits': 6, 'theta': -math.pi / 2, 'phi': math.tau + math.pi,
        })
        self.assertEqual(status, 200)
        self.assertAlmostEqual(ready['input']['theta'], 3 * math.pi / 2)
        self.assertAlmostEqual(ready['input']['phi'], math.pi)

    def test_malformed_json_wrong_content_type_and_large_body_are_rejected(self):
        self.start()
        self.assertEqual(self.request('POST', '/api/simulation', body='{')[0], 400)
        payload = {'numBits': 2, 'theta': 0, 'phi': 0}
        self.assertEqual(self.request('POST', '/api/simulation', payload, content_type='text/plain')[0], 415)
        self.assertEqual(self.request('POST', '/api/simulation', body=' ' * (TorusRequestHandler.max_body_size + 1))[0], 413)
        self.assertEqual(self.request('POST', '/api/simulation/points', body=' ' * (TorusRequestHandler.max_points_body_size + 1))[0], 413)
        self.assertEqual(self.request('GET', '/api/simulation')[1]['status'], 'waiting')

    def test_concurrent_posts_accept_exactly_one_input(self):
        self.start()
        def send(phi):
            return self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': phi})[0]
        with ThreadPoolExecutor(max_workers=6) as executor:
            statuses = list(executor.map(send, range(6)))
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(statuses.count(409), 5)

    def test_two_windows_keep_independent_results_and_controls(self):
        first = self.start()['sessionId']
        second = self.start()['sessionId']
        one = {'numBits': 2, 'theta': 0, 'phi': 0, 'sessionId': first}
        two = {'numBits': 3, 'theta': math.pi / 2, 'phi': 0, 'sessionId': second}
        self.assertEqual(self.request('POST', '/api/simulation', two)[0], 200)
        self.assertEqual(self.request('POST', '/api/simulation', one)[0], 200)
        first_frame = self.request('POST', '/api/simulation/points', {
            'sessionId': first, 'points': [{'theta': 0, 'phi': 0, 'probability': 1}]})[1]
        second_frame = self.request('POST', '/api/simulation/points', {
            'sessionId': second, 'points': [{'theta': math.pi / 2, 'phi': 0, 'probability': 1}]})[1]
        self.assertEqual(self.request('GET', f'/api/simulation?sessionId={first}')[1], first_frame)
        self.assertEqual(self.request('GET', f'/api/simulation?sessionId={second}')[1], second_frame)
        self.assertEqual(self.request('POST', '/api/simulation/points', {'points': []})[0], 409)
        self.assertEqual(self.request('POST', '/api/simulation/control', {
            'sessionId': first, 'action': 'skip'})[1]['playback']['skipToEnd'], True)
        self.assertFalse(self.request('GET', f'/api/simulation?sessionId={second}')[1]['playback']['skipToEnd'])
        self.assertEqual(self.request('POST', '/api/simulation/cancel', {'sessionId': first})[1]['status'], 'cancelled')
        self.assertEqual(self.request('GET', f'/api/simulation?sessionId={second}')[1]['status'], 'ready')
        self.assertEqual(self.request('GET', '/api/simulation?sessionId=missing')[0], 404)

    def test_two_unscoped_producers_claim_different_waiting_windows(self):
        first, second = self.start()['sessionId'], self.start()['sessionId']
        def send(phi):
            return self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': phi})
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(send, (0, math.pi / 2)))
        self.assertEqual([status for status, _, _ in results], [200, 200])
        self.assertEqual({state['sessionId'] for _, state, _ in results}, {first, second})
        self.assertEqual(self.request('GET', f'/api/simulation?sessionId={first}')[1]['status'], 'ready')
        self.assertEqual(self.request('GET', f'/api/simulation?sessionId={second}')[1]['status'], 'ready')

    def test_unknown_api_routes_do_not_fall_back_to_static_files(self):
        self.assertEqual(self.request('GET', '/api/missing')[0], 404)
        self.assertEqual(self.request('POST', '/api/missing')[0], 404)

    def test_cancel_stops_waiting_and_does_not_cancel_a_new_session(self):
        waiting = self.start()
        payload = {'sessionId': waiting['sessionId']}
        status, cancelled, _ = self.request('POST', '/api/simulation/cancel', payload)
        self.assertEqual(status, 200)
        self.assertEqual(cancelled['status'], 'cancelled')
        self.assertEqual(self.request('POST', '/api/simulation/cancel', payload)[1], cancelled)
        self.assertEqual(self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': 0})[0], 409)
        self.start()
        self.assertEqual(self.request('POST', '/api/simulation/cancel', payload)[1], cancelled)
        self.assertEqual(self.request('GET', '/api/simulation')[1]['status'], 'waiting')

    def test_optional_session_id_routes_result_and_completed_result_wins_cancel_race(self):
        waiting = self.start()
        payload = {'numBits': 3, 'theta': 0.75, 'phi': 1.5, 'sessionId': 'wrong-session'}
        self.assertEqual(self.request('POST', '/api/simulation', payload)[0], 409)
        self.assertEqual(self.request('GET', '/api/simulation')[1]['status'], 'waiting')
        payload['sessionId'] = waiting['sessionId']
        status, ready, _ = self.request('POST', '/api/simulation', payload)
        self.assertEqual(status, 200)
        self.assertEqual(ready['status'], 'ready')
        completed = self.request('POST', '/api/simulation/points', {
            'sessionId': waiting['sessionId'], 'points': [],
            'progress': {'step': 0, 'totalSteps': 0, 'completed': True, 'successProbability': 0},
        })[1]
        self.assertEqual(self.request('POST', '/api/simulation/cancel', {'sessionId': waiting['sessionId']})[1], completed)

    def test_point_sets_replace_selection_and_reset_with_a_new_session(self):
        waiting = self.start()
        initial = {'numBits': 2, 'theta': 0.75, 'phi': 1.5}
        ready = self.request('POST', '/api/simulation', initial)[1]
        self.assertIsNone(ready['points'])
        points = [{'theta': 0, 'phi': 0}, {'theta': math.pi / 2, 'phi': math.pi}]
        status, selected, _ = self.request('POST', '/api/simulation/points', {'points': points, 'sessionId': waiting['sessionId']})
        self.assertEqual(status, 200)
        self.assertEqual(selected['status'], 'ready')
        self.assertEqual(selected['input'], initial)
        self.assertEqual(selected['points'], points)
        self.assertGreater(selected['revision'], ready['revision'])
        self.assertEqual(self.request('GET', '/api/simulation')[1], selected)
        reduced = self.request('POST', '/api/simulation/points', {'points': points[:1]})[1]
        self.assertEqual(reduced['points'], points[:1])
        self.assertGreater(reduced['revision'], selected['revision'])
        empty = self.request('POST', '/api/simulation/points', {'points': []})[1]
        self.assertEqual(empty['points'], [])
        self.assertGreater(empty['revision'], reduced['revision'])
        restarted = self.start()
        self.assertIsNone(restarted['points'])

    def test_point_sets_need_initial_input_and_active_session(self):
        points = {'points': [{'theta': 0, 'phi': 0}]}
        self.assertEqual(self.request('POST', '/api/simulation/points', points)[0], 409)
        waiting = self.start()
        self.assertEqual(self.request('POST', '/api/simulation/points', points)[0], 409)
        self.request('POST', '/api/simulation', {'numBits': 3, 'theta': 0, 'phi': 0})
        self.assertEqual(self.request('POST', '/api/simulation/points', {**points, 'sessionId': 'wrong-session'})[0], 409)
        self.assertEqual(self.request('GET', '/api/simulation')[1]['points'], None)
        self.assertEqual(self.request('POST', '/api/simulation/points', {**points, 'sessionId': waiting['sessionId']})[0], 200)

    def test_invalid_point_sets_preserve_existing_selection(self):
        self.start()
        self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': 0})
        selected = self.request('POST', '/api/simulation/points', {'points': [{'theta': 0, 'phi': 0}]})[1]
        invalid = [
            None, {}, [0], [{'theta': 0}], [{'theta': True, 'phi': 0}],
            [{'theta': math.nan, 'phi': 0}], [{'theta': 0, 'phi': math.inf}],
            [{'theta': 0.1, 'phi': 0}], [{'theta': 0, 'phi': math.pi / 4}],
            [{'theta': 0, 'phi': 0}] * 17,
        ]
        for points in invalid:
            with self.subTest(points=points):
                self.assertEqual(self.request('POST', '/api/simulation/points', {'points': points})[0], 400)
                self.assertEqual(self.request('GET', '/api/simulation')[1], selected)

    def test_point_angles_wrap_snap_and_deduplicate(self):
        self.start()
        self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': 0})
        points = [
            {'theta': -math.pi / 2, 'phi': math.tau + math.pi},
            {'theta': 3 * math.pi / 2, 'phi': math.pi},
            {'theta': 1e-7, 'phi': -1e-7},
        ]
        status, selected, _ = self.request('POST', '/api/simulation/points', {'points': points})
        self.assertEqual(status, 200)
        self.assertEqual(selected['points'], [{'theta': 3 * math.pi / 2, 'phi': math.pi}, {'theta': 0, 'phi': 0}])

    def test_full_six_bit_grid_fits_request_and_is_retained(self):
        self.start()
        self.request('POST', '/api/simulation', {'numBits': 6, 'theta': 0, 'phi': 0})
        points = [{'theta': theta * math.tau / 64, 'phi': phi * math.tau / 64} for theta in range(64) for phi in range(64)]
        status, selected, _ = self.request('POST', '/api/simulation/points', {'points': points})
        self.assertEqual(status, 200)
        self.assertEqual(len(selected['points']), 4096)

    def test_weighted_grover_updates_and_completion_preserve_session(self):
        waiting = self.start()
        self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': math.pi/2})
        payload = {'sessionId': waiting['sessionId'],
                   'points': [{'theta': 0, 'phi': math.pi/2, 'probability': 0.5},
                              {'theta': math.pi/2, 'phi': 3*math.pi/2, 'probability': 0.5}],
                   'progress': {'step': 2, 'totalSteps': 2, 'completed': True,
                                'successProbability': 121/128}}
        status, state, _ = self.request('POST', '/api/simulation/points', payload)
        self.assertEqual(status, 200)
        self.assertEqual(state['points'], payload['points'])
        self.assertEqual(state['progress'], payload['progress'])
        self.assertEqual(state['status'], 'ready')
        self.assertEqual(self.request('GET', '/api/simulation')[1], state)
        self.assertIsNone(self.start()['progress'])

    def test_invalid_probabilities_and_progress_do_not_change_previous_frame(self):
        self.start()
        self.request('POST', '/api/simulation', {'numBits': 2, 'theta': 0, 'phi': 0})
        initial = {'points': [{'theta': 0, 'phi': 0, 'probability': 1}],
                   'progress': {'step': 0, 'totalSteps': 2, 'completed': False,
                                'successProbability': 0.125}}
        before = self.request('POST', '/api/simulation/points', initial)[1]
        invalid = [{**initial, 'points': [{'theta': 0, 'phi': 0, 'probability': p}]}
                   for p in (-1, 1.1, True, math.nan, math.inf)]
        invalid += [{**initial, 'progress': progress} for progress in (
            [], {}, {**initial['progress'], 'step': -1},
            {**initial['progress'], 'step': True},
            {**initial['progress'], 'completed': True},
            {**initial['progress'], 'successProbability': 2},
        )]
        for payload in invalid:
            self.assertEqual(self.request('POST', '/api/simulation/points', payload)[0], 400)
            self.assertEqual(self.request('GET', '/api/simulation')[1], before)

    def test_full_weighted_six_bit_grid_fits_request_limit(self):
        self.start()
        self.request('POST', '/api/simulation', {'numBits': 6, 'theta': 0, 'phi': 0})
        points = [{'theta': theta*math.tau/64, 'phi': phi*math.tau/64, 'probability': 1/4096}
                  for theta in range(64) for phi in range(64)]
        status, state, _ = self.request('POST', '/api/simulation/points', {'points': points})
        self.assertEqual(status, 200)
        self.assertEqual(len(state['points']), 4096)
        self.assertAlmostEqual(sum(p['probability'] for p in state['points']), 1)

    def manual_frame(self, step=0, total=2):
        waiting = self.request('POST', '/api/simulation/start', {'pauseAfterStep': True})[1]
        session_id = waiting['sessionId']
        self.request('POST', '/api/simulation', {'sessionId': session_id, 'numBits': 2, 'theta': 0, 'phi': 0})
        payload = {'sessionId': session_id, 'points': [{'theta': 0, 'phi': 0, 'probability': 1}],
                   'progress': {'step': step, 'totalSteps': total, 'completed': False, 'successProbability': 1}}
        return session_id, payload, self.request('POST', '/api/simulation/points', payload)[1]

    def test_start_validates_manual_preference_and_resets_playback(self):
        before = self.start()
        self.assertFalse(before['playback']['pauseAfterStep'])
        for value in (1, 'true', None, [], {}):
            self.assertEqual(self.request('POST', '/api/simulation/start', {'pauseAfterStep': value})[0], 400)
            self.assertEqual(self.request('GET', '/api/simulation')[1], before)
        self.assertEqual(self.request('POST', '/api/simulation/start', body='{')[0], 400)
        manual = self.request('POST', '/api/simulation/start', {'pauseAfterStep': True})[1]
        self.assertTrue(manual['playback']['pauseAfterStep'])
        self.assertFalse(manual['playback']['waitingForContinue'])
        self.request('POST', '/api/simulation/control', {'sessionId': manual['sessionId'], 'action': 'skip'})
        reset = self.start()
        self.assertFalse(reset['playback']['skipToEnd'])
        self.assertFalse(reset['playback']['pauseAfterStep'])

    def test_next_releases_only_the_displayed_frame_without_queued_credits(self):
        session_id, payload, paused = self.manual_frame()
        self.assertTrue(paused['playback']['waitingForContinue'])
        self.assertEqual(paused['playback']['pausedStep'], 0)
        next_payload = {**payload, 'progress': {**payload['progress'], 'step': 1}}
        self.assertEqual(self.request('POST', '/api/simulation/points', next_payload)[0], 409)
        self.assertEqual(self.request('GET', '/api/simulation')[1], paused)
        release = {'sessionId': session_id, 'action': 'next', 'step': 0}
        self.assertFalse(self.request('POST', '/api/simulation/control', release)[1]['playback']['waitingForContinue'])
        self.assertEqual(self.request('POST', '/api/simulation/control', release)[0], 409)
        paused_one = self.request('POST', '/api/simulation/points', next_payload)[1]
        self.assertEqual(paused_one['playback']['pausedStep'], 1)
        self.assertEqual(self.request('POST', '/api/simulation/control', release)[0], 409)
        self.request('POST', '/api/simulation/control', {**release, 'step': 1})
        final = self.request('POST', '/api/simulation/points', {
            **payload, 'progress': {**payload['progress'], 'step': 2}})[1]
        self.assertFalse(final['playback']['waitingForContinue'])
        self.assertIsNone(final['playback']['pausedStep'])

    def test_skip_releases_pause_and_disables_future_pauses_until_a_new_run(self):
        session_id, payload, _ = self.manual_frame()
        skip = self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'skip'})[1]
        self.assertTrue(skip['playback']['skipToEnd'])
        self.assertFalse(skip['playback']['waitingForContinue'])
        self.assertFalse(skip['playback']['pauseAfterStep'])
        next_frame = self.request('POST', '/api/simulation/points', {
            **payload, 'progress': {**payload['progress'], 'step': 1}})[1]
        self.assertFalse(next_frame['playback']['waitingForContinue'])
        self.assertEqual(self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'pause'})[0], 409)
        fresh = self.request('POST', '/api/simulation/start', {'pauseAfterStep': True})[1]
        self.assertFalse(fresh['playback']['skipToEnd'])
        self.assertTrue(fresh['playback']['pauseAfterStep'])

    def test_pause_resume_can_change_mode_while_a_run_is_active(self):
        session_id, _, _ = self.manual_frame()
        resumed = self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'resume'})[1]
        self.assertFalse(resumed['playback']['waitingForContinue'])
        paused = self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'pause'})[1]
        self.assertTrue(paused['playback']['waitingForContinue'])
        cancelled = self.request('POST', '/api/simulation/cancel', {'sessionId': session_id})[1]
        self.assertEqual(cancelled['status'], 'cancelled')
        self.assertFalse(cancelled['playback']['waitingForContinue'])
        self.assertEqual(self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'next', 'step': 0})[0], 409)
        fresh = self.start()
        self.assertEqual(self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'skip'})[0], 409)
        self.assertEqual(self.request('GET', '/api/simulation')[1], fresh)

    def test_invalid_step_controls_leave_the_frame_unchanged(self):
        session_id, _, paused = self.manual_frame()
        invalid = [{}, {'sessionId': session_id}, {'sessionId': session_id, 'action': 'unknown'}]
        invalid.extend({'sessionId': session_id, 'action': 'next', **extra} for extra in (
            {}, {'step': -1}, {'step': True}, {'step': '0'}))
        for payload in invalid:
            self.assertEqual(self.request('POST', '/api/simulation/control', payload)[0], 400)
            self.assertEqual(self.request('GET', '/api/simulation')[1], paused)

    def test_zero_iteration_and_completed_frames_do_not_pause(self):
        session_id, payload, final = self.manual_frame(step=0, total=0)
        self.assertFalse(final['playback']['waitingForContinue'])
        completed = self.request('POST', '/api/simulation/points', {
            **payload, 'progress': {**payload['progress'], 'completed': True}})[1]
        self.assertFalse(completed['playback']['waitingForContinue'])
        self.assertEqual(self.request('POST', '/api/simulation/control', {'sessionId': session_id, 'action': 'pause'})[0], 409)
        self.assertEqual(self.request('POST', '/api/simulation/cancel', {'sessionId': session_id})[1], completed)


if __name__ == '__main__':
    unittest.main()
