"""Serve the robot IK viewer and accept simulation input over local HTTP."""

import argparse
from copy import deepcopy
from collections import OrderedDict
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
import webbrowser

from robot_pose import PoseHistory, candidate_pose
from robot_renderer import DURATION_MS, FRAME_COUNT, RobotRenderer, camera_view


_CAMERA_FIELDS = ('cameraAzimuth', 'cameraElevation', 'cameraZoom')


def parse_camera_query(query):
    if not any(name in query for name in _CAMERA_FIELDS):
        return None
    if any(len(query.get(name, [])) != 1 for name in _CAMERA_FIELDS):
        raise ValueError('Send one cameraAzimuth, cameraElevation, and cameraZoom value together.')
    return camera_view(tuple(float(query[name][0]) for name in _CAMERA_FIELDS))


def parse_frame_format(query):
    if 'format' not in query:
        return 'png'
    if query['format'] != ['jpeg']:
        raise ValueError('The interactive arm frame format must be jpeg.')
    return 'jpeg'


class SimulationState:
    """One simulation accepts initial parameters, then replacement point sets."""

    def __init__(self):
        self._lock = Lock()
        self._status = 'idle'
        self._session_id = None
        self._revision = 0
        self._input = None
        self._points = None
        self._progress = None
        self._pause_after_step = False
        self._waiting_for_continue = False
        self._paused_step = None
        self._skip_to_end = False
        self._robot_poses = PoseHistory()

    def _snapshot(self):
        return {
            'status': self._status,
            'sessionId': self._session_id,
            'revision': self._revision,
            'input': deepcopy(self._input),
            'points': deepcopy(self._points),
            'progress': dict(self._progress) if self._progress is not None else None,
            'robot': {
                'engine': 'MuJoCo',
                'frameCount': FRAME_COUNT,
                'durationMs': DURATION_MS,
                'poses': self._robot_poses.snapshot(),
                'dropped': self._robot_poses.dropped,
            },
            'playback': {
                'pauseAfterStep': self._pause_after_step,
                'waitingForContinue': self._waiting_for_continue,
                'pausedStep': self._paused_step,
                'skipToEnd': self._skip_to_end,
            },
        }

    def snapshot(self):
        with self._lock:
            return self._snapshot()

    def start(self, pause_after_step=False):
        if type(pause_after_step) is not bool:
            raise ValueError('pauseAfterStep must be a boolean.')
        with self._lock:
            self._status = 'waiting'
            self._session_id = uuid4().hex
            self._revision += 1
            self._input = None
            self._points = None
            self._progress = None
            self._pause_after_step = pause_after_step
            self._waiting_for_continue = False
            self._paused_step = None
            self._skip_to_end = False
            self._robot_poses.reset()
            return self._snapshot()

    def submit_points(self, points, session_id=None, progress=None):
        with self._lock:
            if self._status != 'ready' or (session_id is not None and session_id != self._session_id):
                return None
            # Validate while locked so a restarted session cannot change the grid.
            validated_points = validate_points(points, self._input['numBits'],
                                               self._input.get('numJoints', 2))
            validated_progress = validate_progress(progress)
            if validated_progress is not None:
                sector_input = self._input.get('algorithm') == 'sector'
                if sector_input != (validated_progress.get('kind') == 'sector'):
                    raise ValueError('Progress kind must match the active Grover or sector simulation.')
            # A paused distribution must stay available until it is released.
            # Legacy senders should not silently overwrite a manual step.
            if self._waiting_for_continue:
                return None
            self._points = validated_points
            self._progress = validated_progress
            self._robot_poses.append(validated_points, self._input['numBits'],
                                     validated_progress, self._input, self._session_id)
            self._set_step_pause()
            self._revision += 1
            return self._snapshot()

    def robot_pose(self, session_id, pose_id, candidate=None):
        """Resolve only poses belonging to this session, never arbitrary angles."""
        with self._lock:
            if session_id != self._session_id:
                return None
            pose = next((pose for pose in self._robot_poses.snapshot()
                         if pose['id'] == pose_id), None)
            return candidate_pose(pose, candidate) if pose is not None and candidate is not None else pose

    def submit(self, parameters, session_id=None):
        with self._lock:
            if self._status != 'waiting' or (session_id is not None and session_id != self._session_id):
                return None
            self._input = parameters
            self._status = 'ready'
            self._revision += 1
            return self._snapshot()

    def cancel(self, session_id):
        with self._lock:
            if session_id != self._session_id:
                return None
            if self._status in ('waiting', 'ready') and not (self._progress and self._progress['completed']):
                self._status = 'cancelled'
                self._waiting_for_continue = False
                self._paused_step = None
                self._revision += 1
            return self._snapshot()

    def _set_step_pause(self):
        """Called under the lock; final frames require no extra user click."""
        self._waiting_for_continue = bool(
            self._pause_after_step and not self._skip_to_end and self._progress
            and not self._progress['completed']
            and self._progress['step'] < self._progress['totalSteps'])
        self._paused_step = self._progress['step'] if self._waiting_for_continue else None

    def control(self, session_id, action, step=None):
        """Apply one session-scoped action, without queueing future Next clicks."""
        if action not in ('next', 'skip', 'pause', 'resume'):
            raise ValueError('action must be next, skip, pause, or resume.')
        if action == 'next' and (type(step) is not int or step < 0):
            raise ValueError('Next requires the nonnegative integer step currently displayed.')
        with self._lock:
            if session_id != self._session_id or self._status not in ('waiting', 'ready'):
                return None
            if self._progress and self._progress['completed']:
                return None
            if action == 'next':
                if not self._waiting_for_continue or step != self._paused_step:
                    return None
                self._waiting_for_continue = False
                self._paused_step = None
            elif action == 'skip':
                self._skip_to_end = True
                self._pause_after_step = False
                self._waiting_for_continue = False
                self._paused_step = None
            elif action == 'pause':
                # Skip is permanent for this run; a fresh Start resets it.
                if self._skip_to_end:
                    return None
                self._pause_after_step = True
                self._set_step_pause()
            else:
                self._pause_after_step = False
                self._waiting_for_continue = False
                self._paused_step = None
            self._revision += 1
            return self._snapshot()


class SimulationHub:
    """Keep each browser's simulation, controls, and pose history separate."""

    max_sessions = 64

    def __init__(self):
        self._lock = Lock()
        self._sessions = OrderedDict()
        self._idle = SimulationState()

    def start(self, pause_after_step=False):
        with self._lock:
            if len(self._sessions) >= self.max_sessions:
                for identifier, session in list(self._sessions.items()):
                    state = session.snapshot()
                    if state['status'] == 'cancelled' or (state['progress'] and state['progress']['completed']):
                        del self._sessions[identifier]
                        if len(self._sessions) < self.max_sessions:
                            break
            if len(self._sessions) >= self.max_sessions:
                raise ValueError('Too many active simulations. Finish or cancel a run before starting another.')
            session = SimulationState()
            state = session.start(pause_after_step)
            self._sessions[state['sessionId']] = session
            return state

    def snapshot(self, session_id=None):
        with self._lock:
            if session_id is not None:
                session = self._sessions.get(session_id)
                return session.snapshot() if session is not None else None
            # Legacy producers discover the oldest waiting page. Browser
            # polling always supplies its own sessionId.
            for session in self._sessions.values():
                state = session.snapshot()
                if state['status'] == 'waiting':
                    return state
            return self._sessions[next(reversed(self._sessions))].snapshot() if self._sessions else self._idle.snapshot()

    def submit(self, parameters, session_id=None):
        with self._lock:
            if session_id is not None:
                session = self._sessions.get(session_id)
                return session.submit(parameters, session_id) if session is not None else None
            # An unscoped initial POST atomically claims one waiting page.
            for session in self._sessions.values():
                state = session.snapshot()
                if state['status'] == 'waiting':
                    return session.submit(parameters, state['sessionId'])
            return None

    def submit_points(self, points, session_id=None, progress=None):
        with self._lock:
            if session_id is None:
                ready = [session for session in self._sessions.values()
                         if session.snapshot()['status'] == 'ready']
                session = ready[0] if len(ready) == 1 else None
            else:
                session = self._sessions.get(session_id)
            return session.submit_points(points, session_id, progress) if session is not None else None

    def robot_pose(self, session_id, pose_id, candidate=None):
        with self._lock:
            session = self._sessions.get(session_id)
            return session.robot_pose(session_id, pose_id, candidate) if session is not None else None

    def cancel(self, session_id):
        with self._lock:
            session = self._sessions.get(session_id)
            return session.cancel(session_id) if session is not None else None

    def control(self, session_id, action, step=None):
        with self._lock:
            session = self._sessions.get(session_id)
            return session.control(session_id, action, step) if session is not None else None


def validate_parameters(payload):
    if not isinstance(payload, dict):
        raise ValueError('Send a JSON object containing numBits, theta, and phi.')
    num_bits = payload.get('numBits')
    if type(num_bits) is not int or not 1 <= num_bits <= 6:
        raise ValueError('numBits must be an integer between 1 and 6.')
    num_joints = payload.get('numJoints', 2)
    if type(num_joints) is not int or not 2 <= num_joints <= 16:
        raise ValueError('numJoints must be an integer between 2 and 16.')
    if num_bits * num_joints > 52:
        raise ValueError('The visualization requires at most 52 joint-angle bits for exact basis indices.')
    parameters = {'numBits': num_bits}
    if num_joints == 2:
        supplied_angles = payload.get('angles')
        if supplied_angles is not None and (
                not isinstance(supplied_angles, list) or len(supplied_angles) != 2
                or any(type(angle) not in (int, float) or not math.isfinite(angle)
                       for angle in supplied_angles)):
            raise ValueError('angles must contain numJoints finite radians.')
        for name in ('theta', 'phi'):
            angle = payload.get(name, supplied_angles[('theta', 'phi').index(name)]
                                if supplied_angles is not None else None)
            if type(angle) not in (int, float) or not math.isfinite(angle):
                raise ValueError(f'{name} must be a finite number in radians.')
            parameters[name] = angle % math.tau
        if supplied_angles is not None:
            parameters['angles'] = [angle % math.tau for angle in supplied_angles]
            if any(abs(math.remainder(parameters[name] - parameters['angles'][index], math.tau)) > 1e-6
                   for index, name in enumerate(('theta', 'phi'))):
                raise ValueError('theta and phi must agree with the supplied angles array.')
    else:
        angles = payload.get('angles', [0.0] * num_joints)
        if (not isinstance(angles, list) or len(angles) != num_joints
                or any(type(angle) not in (int, float) or not math.isfinite(angle) for angle in angles)):
            raise ValueError('angles must contain numJoints finite radians.')
        parameters['angles'] = [angle % math.tau for angle in angles]
        parameters['theta'], parameters['phi'] = parameters['angles'][:2]
    if 'numJoints' in payload or num_joints != 2:
        parameters['numJoints'] = num_joints
    default_model = 'planar_2r' if num_joints == 2 else 'planar_chain'
    model = payload.get('robotModel', default_model)
    algorithm = payload.get('algorithm', 'grover')
    if model not in ('planar_2r', 'sector_yaw_pitch', 'franka_panda', 'planar_chain', 'spatial_chain') or algorithm not in ('grover', 'sector'):
        raise ValueError('Use a supported arm model and grover or sector metadata.')
    if (algorithm == 'sector') != (model == 'sector_yaw_pitch'):
        raise ValueError('The sector algorithm requires the sector_yaw_pitch arm model.')
    if model in ('planar_2r', 'sector_yaw_pitch') and num_joints != 2:
        raise ValueError('The selected arm model requires exactly two joints.')
    if model == 'franka_panda' and num_joints > 7:
        raise ValueError('The Franka Panda has seven physical joints; use planar_chain for larger chains.')
    dimension = payload.get('robotDimension')
    expected_dimension = 3 if model in ('spatial_chain', 'sector_yaw_pitch', 'franka_panda') else 2
    if 'robotDimension' in payload and (type(dimension) is not int or dimension != expected_dimension):
        raise ValueError('robotDimension must match the selected planar (2) or spatial (3) model.')
    if 'robotDimension' in payload or model == 'spatial_chain':
        parameters['robotDimension'] = expected_dimension
    for name in ('robotModel', 'algorithm'):
        if name in payload or num_joints != 2:
            parameters[name] = model if name == 'robotModel' else algorithm
    if 'solverModel' in payload:
        if not isinstance(payload['solverModel'], str) or not 1 <= len(payload['solverModel']) <= 80:
            raise ValueError('solverModel must be a short model description.')
        parameters['solverModel'] = payload['solverModel']
    if 'previewOnly' in payload:
        if type(payload['previewOnly']) is not bool:
            raise ValueError('previewOnly must be a boolean.')
        parameters['previewOnly'] = payload['previewOnly']
    if 'probabilitySource' in payload:
        if payload['probabilitySource'] not in ('exact_probability', 'shot_frequency'):
            raise ValueError('probabilitySource must be exact_probability or shot_frequency.')
        parameters['probabilitySource'] = payload['probabilitySource']
    for name in ('targetPosition', 'encodedTargetPosition'):
        if name in payload:
            value = payload[name]
            if (not isinstance(value, list) or len(value) != 3
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)):
                raise ValueError(f'{name} must contain three finite Cartesian numbers.')
            parameters[name] = list(value)
    if 'showTarget' in payload:
        if type(payload['showTarget']) is not bool:
            raise ValueError('showTarget must be a boolean.')
        parameters['showTarget'] = payload['showTarget']
    if parameters.get('previewOnly'):
        parameters['showTarget'] = False
    if 'reachabilityDistance' in payload:
        distance = payload['reachabilityDistance']
        if type(distance) not in (int, float) or not math.isfinite(distance) or distance < 0:
            raise ValueError('reachabilityDistance must be finite and nonnegative.')
        parameters['reachabilityDistance'] = distance
    return parameters


def validate_points(points, num_bits, num_joints=2):
    """Normalize supplied angles to unique nodes of the active surface grid."""
    count = 2 ** num_bits
    maximum_points = min(count ** num_joints, 65536)
    if not isinstance(points, list) or len(points) > maximum_points:
        raise ValueError(f'points must be an array containing at most {maximum_points} joint configurations.')
    spacing = math.tau / count
    result = []
    seen = set()
    for point in points:
        if not isinstance(point, dict):
            raise ValueError('Each point must be a joint configuration object.')
        angles = point.get('angles') if 'angles' in point or num_joints != 2 else [point.get('theta'), point.get('phi')]
        if not isinstance(angles, list) or len(angles) != num_joints:
            raise ValueError('Each point must contain exactly numJoints angles.')
        indices = []
        for joint, angle in enumerate(angles):
            name = ('theta', 'phi')[joint] if num_joints == 2 else f'angles[{joint}]'
            if type(angle) not in (int, float) or not math.isfinite(angle):
                raise ValueError(f'Each point {name} must be a finite number in radians.')
            normalized = angle % math.tau
            index = round(normalized / spacing) % count
            canonical = index * spacing
            difference = abs((normalized - canonical + math.pi) % math.tau - math.pi)
            if difference > 1e-6:
                raise ValueError(f'Each point {name} must lie on the active {count}-step lattice (multiples of 2*pi/{count}).')
            indices.append(index)
        key = tuple(indices)
        probability = point.get('probability')
        if 'probability' in point and (type(probability) not in (int, float)
                                      or not math.isfinite(probability) or not 0 <= probability <= 1):
            raise ValueError('Each probability must be a finite number between 0 and 1.')
        if 'tieCount' in point and (type(point['tieCount']) is not int or not 1 <= point['tieCount'] <= count ** num_joints
                                    or 'probability' not in point):
            raise ValueError('tieCount must be a positive integer no larger than the full configuration count.')
        if key in seen and 'probability' in point:
            raise ValueError('Weighted angle pairs must be unique.')
        if key not in seen:
            seen.add(key)
            normalized_point = ({'theta': indices[0] * spacing, 'phi': indices[1] * spacing}
                                if num_joints == 2 else {'angles': [index * spacing for index in indices]})
            if 'probability' in point:
                normalized_point['probability'] = probability
            if 'tieCount' in point:
                normalized_point['tieCount'] = point['tieCount']
            result.append(normalized_point)
    if result and all('probability' in point for point in result):
        if math.fsum(point['probability'] for point in result) > 1 + 1e-8:
            raise ValueError('The sum of supplied outcome probabilities cannot exceed one.')
    return result


def validate_progress(progress):
    """Optional Grover metadata; legacy unweighted senders need no changes."""
    if progress is None:
        return None
    if not isinstance(progress, dict):
        raise ValueError('progress must be an object.')
    step, total = progress.get('step'), progress.get('totalSteps')
    completed, success = progress.get('completed'), progress.get('successProbability')
    if type(step) is not int or type(total) is not int or not 0 <= step <= total:
        raise ValueError('progress requires integer 0 <= step <= totalSteps.')
    if type(completed) is not bool or (completed and step != total):
        raise ValueError('completed must be a boolean, and completion requires the final step.')
    if type(success) not in (int, float) or not math.isfinite(success) or not 0 <= success <= 1:
        raise ValueError('successProbability must be finite and between 0 and 1.')
    validated = {'step': step, 'totalSteps': total, 'completed': completed,
                 'successProbability': success}
    if 'kind' in progress:
        if progress['kind'] not in ('grover', 'sector'):
            raise ValueError('progress.kind must be grover or sector.')
        validated['kind'] = progress['kind']
    if progress.get('kind') == 'sector':
        label = progress.get('stageLabel')
        shots, retained = progress.get('shots'), progress.get('retainedShots')
        conditional = progress.get('conditional')
        if not isinstance(label, str) or not 1 <= len(label) <= 100:
            raise ValueError('Sector progress requires a short stageLabel.')
        if type(shots) is not int or type(retained) is not int or not 0 <= retained <= shots or shots < 1:
            raise ValueError('Sector progress requires integer 0 <= retainedShots <= shots, shots > 0.')
        if type(conditional) is not bool:
            raise ValueError('Sector progress requires a boolean conditional flag.')
        validated.update(stageLabel=label, shots=shots, retainedShots=retained, conditional=conditional)
    return validated


class TorusRequestHandler(SimpleHTTPRequestHandler):
    max_body_size = 4096
    max_points_body_size = 512 * 1024

    def __init__(self, *args, simulation, robot_renderer, **kwargs):
        self.simulation = simulation
        self.robot_renderer = robot_renderer
        super().__init__(*args, **kwargs)

    def send_json(self, status, payload):
        body = json.dumps(payload, allow_nan=False, separators=(',', ':')).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/simulation':
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            if set(query) - {'sessionId'} or len(query.get('sessionId', [])) > 1 or ('sessionId' in query and not query['sessionId'][0]):
                self.send_json(400, {'error': 'Use one nonempty sessionId to read a specific simulation.'})
                return
            session_id = query.get('sessionId', [None])[0]
            state = self.simulation.snapshot(session_id)
            if state is None:
                self.send_json(404, {'error': 'This simulation session is unavailable.'})
            else:
                self.send_json(200, state)
        elif path == '/api/robot/frame':
            self.send_robot_frame()
        elif path == '/api/robot/demo-frame':
            self.send_demo_robot_frame()
        elif path == '/api/robot/default-frame':
            self.send_default_robot_frame()
        elif path.startswith('/api/'):
            self.send_json(404, {'error': 'Unknown API endpoint.'})
        else:
            super().do_GET()

    def send_robot_frame(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            camera = parse_camera_query(query)
            image_format = parse_frame_format(query)
            session_id = query.get('sessionId', [''])[0]
            pose_id = int(query.get('id', [''])[0])
            frame = int(query.get('frame', [''])[0])
            candidate = int(query['candidate'][0]) if 'candidate' in query else None
            if not session_id or pose_id < 1 or not 0 <= frame < FRAME_COUNT or (candidate is not None and candidate < 0):
                raise ValueError
        except ValueError as error:
            self.send_json(400, {'error': str(error) or f'Use sessionId, positive pose id, and frame 0 through {FRAME_COUNT - 1}.'})
            return
        pose = self.simulation.robot_pose(session_id, pose_id, candidate)
        if pose is None:
            self.send_json(409, {'error': 'This arm pose is unavailable in the requested simulation session.'})
            return
        if pose.get('empty'):
            self.send_json(404, {'error': 'This step contains no measurable arm pose.'})
            return
        self.render_robot_image(pose, frame, camera, image_format)

    def send_default_robot_frame(self):
        """A trusted spatial preview, independent of any simulation session."""
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        if set(query) - set(_CAMERA_FIELDS) - {'format'}:
            self.send_json(400, {'error': 'The default arm preview accepts camera values only.'})
            return
        try:
            camera = parse_camera_query(query)
            image_format = parse_frame_format(query)
        except ValueError as error:
            self.send_json(400, {'error': str(error)})
            return
        angles = [0.55, 0.65, -0.9]
        self.render_robot_image({
            'model': 'spatial_chain', 'numJoints': 3, 'robotDimension': 3,
            'angles': angles, 'fromAngles': list(angles), 'targetAngles': list(angles),
            'targetPosition': [0.0, 0.0, 0.0], 'showTarget': False,
        }, FRAME_COUNT - 1, camera, image_format)

    def send_demo_robot_frame(self):
        """Resolve only trusted bundled demo states, never client-supplied poses."""
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            camera = parse_camera_query(query)
            image_format = parse_frame_format(query)
            demo = query.get('demo', [''])[0]
            step = int(query.get('step', [''])[0])
            index = int(query.get('basisIndex', [''])[0])
            frame = int(query.get('frame', [''])[0])
            if demo not in ('quikr', 'grover') or not 0 <= step <= 2 or index < 0 or not 0 <= frame < FRAME_COUNT:
                raise ValueError('Use a bundled demo, stage 0 through 2, a basisIndex and a valid frame.')
            path = Path(__file__).resolve().parent / 'demos' / f'{demo}.json'
            recording = json.loads(path.read_text(encoding='utf-8'))
            state = next(state for state in recording['frames'] if state['progress']['step'] == step)
            history = PoseHistory(limit=1)
            pose = history.append(state['points'], state['input']['numBits'], state['progress'], state['input'], f'demo-{demo}')
            pose = candidate_pose(pose, index)
            if pose is None:
                raise ValueError('That configuration does not exceed the 1% browsing threshold in this demo stage.')
        except (ValueError, KeyError, StopIteration, OSError) as cause:
            self.send_json(400, {'error': str(cause) or 'Invalid demonstration frame request.'})
            return
        self.render_robot_image(pose, frame, camera, image_format)

    def render_robot_image(self, pose, frame, camera=None, image_format='png'):
        try:
            if image_format == 'jpeg':
                image = self.robot_renderer.render(pose, frame, camera, image_format)
            elif camera is not None:
                image = self.robot_renderer.render(pose, frame, camera)
            else:
                image = self.robot_renderer.render(pose, frame)
        except (RuntimeError, ValueError) as cause:
            self.send_json(503, {'error': str(cause)})
            return
        self.send_response(200)
        self.send_header('Content-Type', f'image/{image_format}')
        self.send_header('Content-Length', str(len(image)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Robot-Engine', 'MuJoCo')
        self.end_headers()
        try:
            self.wfile.write(image)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # A new run or closed panel can abort an in-flight frame.

    def read_body(self, required, limit):
        length_header = self.headers.get('Content-Length')
        if length_header is None:
            if required:
                self.send_json(411, {'error': 'Content-Length is required.'})
                return None
            return b''
        try:
            length = int(length_header)
        except ValueError:
            length = -1
        if length < 0:
            self.send_json(400, {'error': 'Content-Length must be a nonnegative integer.'})
            return None
        if length > limit:
            self.send_json(413, {'error': f'Request body must be at most {limit} bytes.'})
            return None
        body = self.rfile.read(length)
        if len(body) != length:
            self.send_json(400, {'error': 'Incomplete request body.'})
            return None
        return body

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ('/api/simulation', '/api/simulation/start', '/api/simulation/cancel', '/api/simulation/points', '/api/simulation/control'):
            self.send_json(404, {'error': 'Unknown API endpoint.'})
            return
        limit = self.max_points_body_size if path == '/api/simulation/points' else self.max_body_size
        body = self.read_body(required=path != '/api/simulation/start', limit=limit)
        if body is None:
            return
        if self.headers.get_content_type() != 'application/json' and not (path == '/api/simulation/start' and not body):
            self.send_json(415, {'error': 'Use Content-Type: application/json.'})
            return
        try:
            payload = json.loads(body) if body else {}
            if not isinstance(payload, dict):
                raise ValueError('Send a JSON object.')
            if path == '/api/simulation/start':
                self.send_json(200, self.simulation.start(payload.get('pauseAfterStep', False)))
                return
            session_id = payload.get('sessionId')
            if 'sessionId' in payload and (not isinstance(session_id, str) or not session_id):
                raise ValueError('sessionId must be a nonempty string.')
            if path == '/api/simulation/points':
                state = self.simulation.submit_points(payload.get('points'), session_id,
                                                      payload.get('progress'))
                if state is None:
                    self.send_json(409, {'error': 'Send initial simulation parameters first, using the active sessionId.'})
                else:
                    self.send_json(200, state)
                return
            if path == '/api/simulation/cancel':
                if session_id is None:
                    raise ValueError('sessionId is required to cancel a simulation.')
                state = self.simulation.cancel(session_id)
                if state is None:
                    self.send_json(409, {'error': 'This simulation session is no longer active.'})
                else:
                    self.send_json(200, state)
                return
            if path == '/api/simulation/control':
                if session_id is None:
                    raise ValueError('sessionId is required to control a simulation.')
                state = self.simulation.control(session_id, payload.get('action'), payload.get('step'))
                if state is None:
                    self.send_json(409, {'error': 'The session or paused step changed, or this run has already finished.'})
                else:
                    self.send_json(200, state)
                return
            parameters = validate_parameters(payload)
        except (ValueError, UnicodeDecodeError, OverflowError) as error:
            self.send_json(400, {'error': str(error)})
            return
        state = self.simulation.submit(parameters, session_id)
        if state is None:
            self.send_json(409, {'error': 'The simulation is not waiting or the sessionId does not match. Click Start Simulation before sending parameters.'})
            return
        self.send_json(200, state)


class TorusHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_close(self):
        super().server_close()
        self.robot_renderer.close()


def create_server(port=0, root=None, robot_renderer=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    renderer = RobotRenderer() if robot_renderer is None else robot_renderer
    handler = partial(TorusRequestHandler, directory=str(root), simulation=SimulationHub(),
                      robot_renderer=renderer)
    server = TorusHTTPServer(('127.0.0.1', port), handler)
    server.robot_renderer = renderer
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0, help='Port to use; default chooses a free port.')
    parser.add_argument('--no-browser', action='store_true', help='Do not open a browser automatically.')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')

    with create_server(args.port) as server:
        url = f'http://127.0.0.1:{server.server_port}/'
        print(f'\nRobot IK viewer is ready: {url}', flush=True)
        print(f'Simulation input: POST {url}api/simulation (JSON numBits and joint angles)', flush=True)
        print('Keep this window open. Press Ctrl+C to stop.\n', flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print('\nTorus server stopped.')


if __name__ == '__main__':
    main()
