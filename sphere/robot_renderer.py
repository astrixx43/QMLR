"""Render IK joint configurations with thread-owned MuJoCo contexts.

Only the rendering worker imports MuJoCo and Pillow. The HTTP server can use
this module, and keep serving its torus, when those optional packages are absent.
"""

from collections import OrderedDict
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass
from io import BytesIO
import math
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock, Thread, current_thread
import xml.etree.ElementTree as ET


FRAME_COUNT = 16
DURATION_MS = 650
_ANGLE_FIELDS = ('theta', 'phi', 'fromTheta', 'fromPhi', 'targetTheta', 'targetPhi')
_MODEL_DIRECTORY = Path(__file__).resolve().parent / 'models'
_MODEL_PATHS = {name: _MODEL_DIRECTORY / f'{name}.xml'
                for name in ('planar_2r', 'sector_yaw_pitch')}
_MODELS = (*_MODEL_PATHS, 'planar_chain', 'spatial_chain', 'franka_panda')
_MAX_JOINTS = 32
_FRANKA_DIRECTORY = Path.home() / 'Desktop' / 'Quantum Machine Learning' / 'Franka Sims' / 'mujoco_menagerie' / 'franka_emika_panda'
_STOP = object()
_INSTALL = ('sphere/.venv/Scripts/python.exe -m pip install '
            '-r sphere/requirements.txt')


def planar_fk(theta, phi):
    """The simulator's unit-link endpoint; phi is relative to the first link."""
    return (math.cos(theta) + math.cos(theta + phi),
            math.sin(theta) + math.sin(theta + phi))


def planar_chain_fk(angles):
    """Endpoint of the Grover solver's relative-angle, unit-length chain."""
    heading = x = y = 0.0
    for angle in angles:
        heading += angle
        x += math.cos(heading)
        y += math.sin(heading)
    return x, y


def spatial_chain_fk(angles):
    """The 3D solver's vertical first link, base yaw and relative pitches."""
    yaw, *pitches = angles
    radial = pitch = 0.0
    height = 1.0
    for angle in pitches:
        pitch += angle
        radial += math.sin(pitch)
        height += math.cos(pitch)
    return radial * math.cos(yaw), radial * math.sin(yaw), height


def sector_fk(yaw, pitch):
    """The sector circuit's fixed-riser, unit yaw-link, unit pitch-link arm."""
    radius = 1 + math.cos(pitch)
    return (radius * math.cos(yaw), radius * math.sin(yaw), 1 + math.sin(pitch))


@dataclass(frozen=True)
class JointPose:
    model: str
    angles: tuple
    from_angles: tuple
    target_angles: tuple

    @property
    def num_joints(self):
        return len(self.angles)


def _model_and_target(pose, joints):
    model = joints.model
    if 'targetPosition' in pose:
        target = pose['targetPosition']
        if (not isinstance(target, (list, tuple)) or len(target) != 3
                or any(type(value) not in (int, float) or not math.isfinite(value)
                       for value in target)):
            raise ValueError('targetPosition must contain three finite Cartesian coordinates.')
        target = tuple(float(value) for value in target)
    elif model == 'sector_yaw_pitch':
        target = sector_fk(*joints.target_angles)
    elif model == 'spatial_chain':
        target = spatial_chain_fk(joints.target_angles)
    elif model == 'franka_panda':
        # Planar Grover angles are a joint-angle preview on Panda, not a
        # solution to Panda's different geometry. A true Cartesian marker
        # must be explicitly supplied when this model is used as a solver.
        target = (0.0, 0.0, 0.5)
    else:
        target = (*planar_chain_fk(joints.target_angles), 0.60)
    default_target = model != 'franka_panda' or (
        'targetPosition' in pose and pose.get('solverModel') != 'planar_unit')
    show_target = pose.get('showTarget', default_target)
    if type(show_target) is not bool:
        raise ValueError('showTarget must be a boolean.')
    return model, target, show_target


def _angles(pose):
    if not isinstance(pose, dict):
        raise ValueError('The robot pose must be an object.')
    values = []
    for name in _ANGLE_FIELDS:
        value = pose.get(name)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f'Robot pose {name} must be finite radians.')
        values.append(float(value))
    return tuple(values)


def _joint_vector(value, name, count=None):
    if (not isinstance(value, (list, tuple)) or not 1 <= len(value) <= _MAX_JOINTS
            or (count is not None and len(value) != count)
            or any(type(angle) not in (int, float) or not math.isfinite(angle)
                   for angle in value)):
        suffix = f' exactly {count}' if count is not None else f' 1 through {_MAX_JOINTS}'
        raise ValueError(f'Robot pose {name} must contain{suffix} finite angles in radians.')
    return tuple(float(angle) for angle in value)


def _joint_pose(pose):
    if not isinstance(pose, dict):
        raise ValueError('The robot pose must be an object.')
    model = pose.get('model', 'planar_2r')
    if not isinstance(model, str) or model not in _MODELS:
        raise ValueError('Robot model must be planar_2r, sector_yaw_pitch, planar_chain, spatial_chain, or franka_panda.')
    if 'angles' in pose:
        angles = _joint_vector(pose['angles'], 'angles')
        count = len(angles)
        if 'numJoints' in pose and (type(pose['numJoints']) is not int or pose['numJoints'] != count):
            raise ValueError('numJoints must match the complete robot angle vector.')
        previous = _joint_vector(pose.get('fromAngles', [0.0] * count), 'fromAngles', count)
        if 'targetAngles' in pose:
            target = _joint_vector(pose['targetAngles'], 'targetAngles', count)
        elif count == 2 and all(name in pose for name in ('targetTheta', 'targetPhi')):
            target = _joint_vector([pose['targetTheta'], pose['targetPhi']], 'targetAngles', 2)
        else:
            target = (0.0,) * count
    else:
        if model not in _MODEL_PATHS:
            raise ValueError('Multi-joint robot poses require the complete angles array.')
        values = _angles(pose)
        angles, previous, target = values[:2], values[2:4], values[4:6]
    if model in _MODEL_PATHS and len(angles) != 2:
        raise ValueError(f'{model} requires exactly two joint angles.')
    if model == 'franka_panda' and len(angles) > 7:
        raise ValueError('Franka Panda has seven joints. Use planar_chain for longer planar chains.')
    return JointPose(model, angles, previous, target)


def _frame(frame_index):
    if type(frame_index) is not int or not 0 <= frame_index < FRAME_COUNT:
        raise ValueError(f'frame_index must be between 0 and {FRAME_COUNT - 1}.')
    return frame_index


def camera_view(value):
    """Validate a camera orbit without accepting robot coordinates from the URL."""
    if value is None:
        return None
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(type(number) not in (int, float) or not math.isfinite(number)
                   for number in value)):
        raise ValueError('Camera view requires finite azimuth, elevation, and zoom values.')
    azimuth, elevation, zoom = value
    if not -360 <= azimuth <= 360 or not -180 <= elevation <= 180 or not .4 <= zoom <= 4:
        raise ValueError('Camera azimuth, elevation, or zoom is outside the supported range.')
    return (round(float(azimuth), 1), round(float(elevation), 1), round(float(zoom), 3))


def interpolate_pose(pose, frame_index):
    """Smooth shortest-angle motion, with exactly the supplied final angles."""
    return _interpolate(_joint_pose(pose), _frame(frame_index))


def _interpolate(joints, frame_index):
    if frame_index == FRAME_COUNT - 1:
        return joints.angles
    t = frame_index / (FRAME_COUNT - 1)
    smooth = t * t * (3 - 2 * t)
    result = []
    for start, end in zip(joints.from_angles, joints.angles):
        delta = math.remainder(math.remainder(end, math.tau)
                               - math.remainder(start, math.tau), math.tau)
        result.append(start + smooth * delta)
    return tuple(result)


def _camera_axes(position, target):
    backward = tuple(a - b for a, b in zip(position, target))
    length = math.sqrt(sum(value * value for value in backward))
    backward = tuple(value / length for value in backward)
    right = (-backward[1], backward[0], 0.0)
    length = math.hypot(*right[:2])
    right = tuple(value / length for value in right)
    up = (backward[1] * right[2] - backward[2] * right[1],
          backward[2] * right[0] - backward[0] * right[2],
          backward[0] * right[1] - backward[1] * right[0])
    return ' '.join(str(value) for value in (*right, *up))


def build_planar_chain_xml(num_joints):
    """An N-joint MuJoCo model whose XY endpoint matches Grover's FK."""
    if type(num_joints) is not int or not 1 <= num_joints <= _MAX_JOINTS:
        raise ValueError(f'Planar chains require 1 through {_MAX_JOINTS} joints.')
    root = ET.parse(_MODEL_PATHS['planar_2r']).getroot()
    root.set('model', f'Grover planar {num_joints}-joint unit-link arm')
    root.find('visual/global').set('offwidth', '960')
    root.find('visual/global').set('offheight', '640')
    world = root.find('worldbody')
    world.remove(world.find("body[@name='link_1']"))
    distance = max(4.0, num_joints * 2.7)
    camera = world.find("camera[@name='overview']")
    position, target = (0.0, -0.55 * distance, 0.6 + distance), (0.0, 0.0, 0.6)
    camera.set('pos', ' '.join(map(str, position)))
    camera.set('xyaxes', _camera_axes(position, target))
    world.find("geom[@name='ground']").set('size', f'{num_joints * 1.8} {num_joints * 1.8} 0.1')
    for name, line in (('x_axis', f'{-num_joints-.2} 0 .007 {num_joints+.2} 0 .007'),
                       ('y_axis', f'0 {-num_joints-.2} .008 0 {num_joints+.2} .008')):
        world.find(f"geom[@name='{name}']").set('fromto', line)
    parent = world
    for index in range(num_joints):
        body = ET.SubElement(parent, 'body', name=f'link_{index + 1}',
                             pos='0 0 .55' if index == 0 else '1 0 0')
        ET.SubElement(body, 'joint', name=f'joint_{index + 1}')
        ET.SubElement(body, 'geom', type='cylinder', size='.13 .065', material='arm')
        ET.SubElement(body, 'geom', type='cylinder', size='.085 .015', pos='0 0 .075', material='trim')
        ET.SubElement(body, 'geom', type='capsule', fromto='.1 0 0 .9 0 0', size='.075', material='arm')
        ET.SubElement(body, 'geom', type='box', pos='.5 0 .07', size='.31 .045 .012', material='trim')
        parent = body
    ET.SubElement(parent, 'geom', type='cylinder', size='.08 .065', pos='.94 0 0', material='dark')
    ET.SubElement(parent, 'site', name='tip', pos='1 0 .05', size='.008', rgba='0 .7 .4 0')
    return ET.tostring(root, encoding='unicode')


def build_spatial_chain_xml(num_joints):
    """An N-link spatial model matching RobotSpec.unit_arm(N), in world units.

    Its yaw joint is at the base and rotates the whole chain about +Z. The
    first unit link stays vertical. Each later +Y hinge pitches a local +Z
    unit link, so this is not the planar model or the sector circuit's arm.
    """
    if type(num_joints) is not int or not 1 <= num_joints <= _MAX_JOINTS:
        raise ValueError(f'Spatial chains require 1 through {_MAX_JOINTS} joints.')
    root = ET.parse(_MODEL_PATHS['planar_2r']).getroot()
    root.set('model', f'Grover spatial {num_joints}-joint unit-link arm')
    root.find('visual/global').set('offwidth', '960')
    root.find('visual/global').set('offheight', '640')
    world = root.find('worldbody')
    world.remove(world.find("body[@name='link_1']"))
    for name in ('pedestal_column', 'pedestal_top'):
        world.remove(world.find(f"geom[@name='{name}']"))
    foot = world.find("geom[@name='pedestal_foot']")
    foot.set('pos', '0 0 .025')
    foot.set('size', '.23 .025')
    # Register angles are unrestricted. A faint floor reference must not
    # conceal valid configurations below z=0.
    floor = root.find("asset/material[@name='floor']")
    floor.set('rgba', '1 1 1 .12')
    floor.set('reflectance', '0')
    extent = max(3.0, float(num_joints))
    world.find("geom[@name='ground']").set('size', f'{extent * 1.8} {extent * 1.8} .1')
    for name, line in (('x_axis', f'{-extent} 0 .007 {extent} 0 .007'),
                       ('y_axis', f'0 {-extent} .008 0 {extent} .008')):
        world.find(f"geom[@name='{name}']").set('fromto', line)
    ET.SubElement(world, 'geom', name='z_axis', type='capsule',
                  fromto=f'0 0 {-extent} 0 0 {extent}', size='.006',
                  rgba='.62 .58 .72 .32')
    target = world.find("geom[@name='target']")
    target.set('type', 'sphere')
    target.set('size', '.075')
    target.set('pos', f'0 0 {num_joints}')
    camera = world.find("camera[@name='overview']")
    position, focus = (3.6, -5.2, 3.8), (0.0, 0.0, 1.0)
    camera.set('pos', ' '.join(map(str, position)))
    camera.set('xyaxes', _camera_axes(position, focus))
    parent = world
    for index in range(num_joints):
        body = ET.SubElement(parent, 'body', name=f'link_{index + 1}',
                             pos='0 0 0' if index == 0 else '0 0 1')
        ET.SubElement(body, 'joint', name=f'joint_{index + 1}',
                      axis='0 0 1' if index == 0 else '0 1 0')
        housing = dict(type='cylinder', size='.13 .065', material='arm')
        cap = dict(type='cylinder', size='.085 .015', material='trim')
        if index == 0:
            housing['pos'] = '0 0 .07'
            cap['pos'] = '0 0 .145'
        else:
            housing['euler'] = '1.5707963267948966 0 0'
            cap.update(euler='1.5707963267948966 0 0', pos='0 -.08 0')
        ET.SubElement(body, 'geom', **housing)
        ET.SubElement(body, 'geom', **cap)
        ET.SubElement(body, 'geom', type='capsule', fromto='0 0 .12 0 0 .9',
                      size='.075', material='arm')
        ET.SubElement(body, 'geom', type='box', pos='.071 0 .51',
                      size='.012 .045 .31', material='trim')
        ET.SubElement(body, 'geom', type='box', pos='.086 0 .51',
                      size='.007 .018 .21', material='dark')
        parent = body
    ET.SubElement(parent, 'geom', type='cylinder', size='.08 .065',
                  pos='0 0 .93', material='dark')
    for sign in (-1, 1):
        ET.SubElement(parent, 'geom', type='box', pos=f'0 {sign * .06} 1',
                      size='.035 .018 .075', material='metal')
    ET.SubElement(parent, 'site', name='tip', pos='0 0 1', size='.008', rgba='0 .7 .4 0')
    return ET.tostring(root, encoding='unicode')


def franka_model_path():
    """Locate the user's existing Menagerie model; no model assets are copied.

    QMLR_FRANKA_MODEL can name panda.xml, the franka_emika_panda directory, or
    the Menagerie root. MUJOCO_MENAGERIE is accepted as a root alternative.
    """
    configured = os.environ.get('QMLR_FRANKA_MODEL') or os.environ.get('MUJOCO_MENAGERIE')
    path = Path(configured).expanduser() if configured else _FRANKA_DIRECTORY
    if path.is_dir():
        if (path / 'panda.xml').is_file():
            path = path / 'panda.xml'
        else:
            path = path / 'franka_emika_panda' / 'panda.xml'
    if not path.is_file():
        raise FileNotFoundError('Franka Panda model was not found. Set QMLR_FRANKA_MODEL to '
                                'panda.xml or your mujoco_menagerie directory.')
    return path.resolve()


def build_franka_xml():
    """Reuse the actual Menagerie Panda meshes and add viewer-only markers."""
    path = franka_model_path()
    root = ET.parse(path).getroot()
    compiler = root.find('compiler')
    if compiler is None:
        compiler = ET.SubElement(root, 'compiler')
    compiler.set('meshdir', str((path.parent / compiler.get('meshdir', 'assets')).resolve()))
    if compiler.get('texturedir'):
        compiler.set('texturedir', str((path.parent / compiler.get('texturedir')).resolve()))
    visual = root.find('visual')
    if visual is None:
        visual = ET.SubElement(root, 'visual')
    global_view = visual.find('global')
    if global_view is None:
        global_view = ET.SubElement(visual, 'global')
    global_view.set('offwidth', '960')
    global_view.set('offheight', '640')
    ET.SubElement(visual, 'headlight', ambient='.3 .3 .35', diffuse='.5 .5 .5', specular='.2 .2 .2')
    ET.SubElement(visual, 'rgba', haze='.94 .93 .97 1')
    asset = root.find('asset')
    if asset is None:
        asset = ET.SubElement(root, 'asset')
    ET.SubElement(asset, 'texture', name='qmlr_sky', type='skybox', builtin='gradient',
                  rgb1='.96 .95 .98', rgb2='.88 .87 .92', width='256', height='1536')
    world = root.find('worldbody')
    position, target = (2.0, -2.4, 1.8), (0.0, 0.0, 0.35)
    ET.SubElement(world, 'camera', name='overview', pos=' '.join(map(str, position)),
                  xyaxes=_camera_axes(position, target), fovy='42')
    ET.SubElement(world, 'light', name='qmlr_key', pos='-2 -3 5', dir='.3 .4 -1',
                  diffuse='.6 .58 .65', castshadow='true')
    ET.SubElement(world, 'light', name='qmlr_fill', pos='3 1 3', dir='-.5 -.2 -1',
                  diffuse='.3 .32 .4', castshadow='false')
    # A transparent reference plane allows unrestricted angle-register poses
    # below z=0 to remain visible; this is a kinematic viewer, not a controller.
    ET.SubElement(world, 'geom', name='qmlr_ground', type='plane', size='3 3 .1',
                  rgba='.72 .70 .80 .12', contype='0', conaffinity='0')
    ET.SubElement(world, 'geom', name='target', type='sphere', pos='0 0 .5', size='.035',
                  rgba='1 .4 .08 .8', contype='0', conaffinity='0')
    ET.SubElement(world, 'geom', name='tip_marker', type='sphere', pos='0 0 .5', size='.018',
                  rgba='.06 .72 .43 1', contype='0', conaffinity='0')
    hand = next((body for body in world.iter('body') if body.get('name') == 'hand'), None)
    if hand is None:
        hand = next((body for body in world.iter('body') if body.get('name') == 'link7'), None)
        site_position = '0 0 .210'
    else:
        site_position = '0 0 .103'
    if hand is None:
        raise ValueError('The configured Franka model must contain link7 or hand.')
    ET.SubElement(hand, 'site', name='tip', pos=site_position, size='.006', rgba='0 .7 .4 0')
    return ET.tostring(root, encoding='unicode')


class RobotRenderer:
    """One lazy rendering worker shared by concurrent HTTP requests.

    Images are cached by their actual pose/target/frame/camera values. Session pose IDs
    are intentionally absent from the cache key because they can be reused.
    """

    def __init__(self):
        self._lock = Lock()
        self._queue = Queue(maxsize=64)
        self._thread = None
        self._closed = False
        self._failure = None
        self._cache = OrderedDict()
        self._pending = {}

    def render(self, pose, frame_index, camera=None, image_format='png'):
        if image_format not in ('png', 'jpeg'):
            raise ValueError('Robot frame format must be png or jpeg.')
        joints = _joint_pose(pose)
        model, target, show_target = _model_and_target(pose, joints)
        frame_index = _frame(frame_index)
        camera = camera_view(camera)
        key = (joints, target, show_target, frame_index, camera, image_format)
        with self._lock:
            if self._closed:
                raise RuntimeError('The MuJoCo arm renderer has closed.')
            if self._failure is not None:
                raise RuntimeError(self._failure)
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            future = self._pending.get(key)
            if future is None:
                future = Future()
                self._pending[key] = future
                if self._thread is None:
                    self._thread = Thread(target=self._run, name='MuJoCo arm renderer', daemon=True)
                    self._thread.start()
                try:
                    self._queue.put_nowait((key, joints, target, show_target,
                                           frame_index, camera, image_format, future))
                except Full:
                    self._pending.pop(key, None)
                    raise RuntimeError('The MuJoCo arm renderer is busy; try this frame again.')
        try:
            return future.result(timeout=30)
        except FutureTimeout as error:
            raise RuntimeError('MuJoCo took too long to render the arm frame. Try again.') from error

    def close(self):
        """Release waiting callers immediately; close OpenGL on its owner thread."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            waiting = list(self._pending.values())
            self._pending.clear()
            self._cache.clear()
            self._drain_queue()
            thread = self._thread
            if thread is not None and thread.is_alive():
                self._queue.put_nowait(_STOP)
            for future in waiting:
                if not future.done():
                    future.set_exception(RuntimeError('The MuJoCo arm renderer has closed.'))
        if thread is not None and thread is not current_thread():
            thread.join(timeout=5)

    def _drain_queue(self):
        while True:
            try:
                self._queue.get_nowait()
            except Empty:
                return
            self._queue.task_done()

    def _fail(self, message):
        with self._lock:
            self._failure = message
            waiting = list(self._pending.values())
            self._pending.clear()
            self._drain_queue()
            for future in waiting:
                if not future.done():
                    future.set_exception(RuntimeError(message))

    def _complete(self, key, future, image):
        with self._lock:
            self._pending.pop(key, None)
            if not self._closed:
                self._cache[key] = image
                self._cache.move_to_end(key)
                while len(self._cache) > 128:
                    self._cache.popitem(last=False)
            if not future.done():
                future.set_result(image)

    def _reject(self, key, future, error):
        # A missing optional Panda model must not disable the self-contained
        # planar/sector views for every later request on this HTTP server.
        with self._lock:
            self._pending.pop(key, None)
            if not future.done():
                future.set_exception(RuntimeError(f'MuJoCo could not render the arm view: {error}'))

    @staticmethod
    def _scene(mujoco, joints):
        model_name = joints.model
        if model_name in _MODEL_PATHS:
            model = mujoco.MjModel.from_xml_path(str(_MODEL_PATHS[model_name]))
            joint_names = ('shoulder', 'elbow')
            width, height = 480, 320
        elif model_name in ('planar_chain', 'spatial_chain'):
            build_model = build_spatial_chain_xml if model_name == 'spatial_chain' else build_planar_chain_xml
            model = mujoco.MjModel.from_xml_string(build_model(joints.num_joints))
            joint_names = tuple(f'joint_{index + 1}' for index in range(joints.num_joints))
            width, height = 960, 640
        else:
            model = mujoco.MjModel.from_xml_string(build_franka_xml())
            joint_names = tuple(f'joint{index + 1}' for index in range(7))
            width, height = 960, 640
        data = mujoco.MjData(model)
        # Menagerie's named home pose holds the unused Panda joints/fingers.
        # Driven joint coordinates are copied exactly, without clamping them
        # to hardware limits or adding quantum register dimensions.
        neutral = model.key_qpos[0].copy() if model_name == 'franka_panda' and model.nkey else model.qpos0.copy()
        return {
            'model': model, 'data': data,
            'renderer': mujoco.Renderer(model, width=width, height=height),
            'joints': tuple(int(model.joint(name).qposadr[0]) for name in joint_names),
            'neutral': neutral,
            'tip': model.site('tip').id,
            'target': model.geom('target').id,
            'tip_marker': model.geom('tip_marker').id,
            'target_alpha': float(model.geom('target').rgba[3]),
            'camera': mujoco.MjvCamera(),
        }

    @staticmethod
    def _fit_camera(scene, joints, target_position, show_target, orbit=None):
        """Keep every link readable even when a long chain folds tightly."""
        camera = scene['camera']
        if orbit is None and joints.model in _MODEL_PATHS:
            return 'overview'
        data = scene['data']
        points = [tuple(position) for position in data.xpos[1:]]
        points.append(tuple(data.site_xpos[scene['tip']]))
        if show_target:
            points.append(target_position)
        lower = [min(point[axis] for point in points) for axis in range(3)]
        upper = [max(point[axis] for point in points) for axis in range(3)]
        center = [(low + high) / 2 for low, high in zip(lower, upper)]
        span = max(high - low for low, high in zip(lower, upper))
        camera.lookat[:] = center
        if joints.model == 'franka_panda':
            camera.distance = max(1.25, (span + .24) * 1.8)
            camera.azimuth = 135
            camera.elevation = -25
        elif joints.model == 'spatial_chain':
            camera.distance = max(2.0, (span + .32) * 1.8)
            camera.azimuth = 135
            camera.elevation = -22
        elif joints.model == 'sector_yaw_pitch':
            camera.distance = max(3.7, (span + .32) * 1.8)
            camera.azimuth = 135
            camera.elevation = -22
        else:
            camera.distance = max(2.0, (span + .32) * 1.65)
            camera.azimuth = 90
            camera.elevation = -65
        if orbit is not None:
            azimuth, elevation, zoom = orbit
            camera.azimuth = (camera.azimuth + azimuth) % 360
            camera.elevation = min(89, max(-89, camera.elevation + elevation))
            camera.distance = max(.75, camera.distance * zoom)
        return camera

    def _run(self):
        scenes = OrderedDict()
        try:
            try:
                import mujoco
                from PIL import Image
            except Exception as error:
                self._fail(f'MuJoCo arm rendering needs its optional dependencies. '
                           f'Install them with: {_INSTALL}. Details: {error}')
                return
            while True:
                item = self._queue.get()
                try:
                    if item is _STOP:
                        break
                    key, joints, target_position, show_target, frame_index, orbit, image_format, future = item
                    with self._lock:
                        closed = self._closed
                    if closed or future.done():
                        continue
                    try:
                        scene_key = (joints.model, joints.num_joints if joints.model in ('planar_chain', 'spatial_chain') else 0)
                        if scene_key not in scenes:
                            scenes[scene_key] = self._scene(mujoco, joints)
                            while len(scenes) > 4:
                                _, unused = scenes.popitem(last=False)
                                unused['renderer'].close()
                        scenes.move_to_end(scene_key)
                        scene = scenes[scene_key]
                        model, data, renderer = scene['model'], scene['data'], scene['renderer']
                        values = _interpolate(joints, frame_index)
                        data.qpos[:] = scene['neutral']
                        for index, value in zip(scene['joints'], values):
                            data.qpos[index] = value
                        model.geom_pos[scene['target']] = target_position
                        model.geom_rgba[scene['target'], 3] = scene['target_alpha'] if show_target else 0
                        mujoco.mj_forward(model, data)
                        model.geom_pos[scene['tip_marker']] = data.site_xpos[scene['tip']]
                        # The markers are world geoms, so refresh their transforms.
                        mujoco.mj_forward(model, data)
                        renderer.update_scene(data, camera=self._fit_camera(
                            scene, joints, target_position, show_target, orbit))
                        pixels = renderer.render()
                        output = BytesIO()
                        if image_format == 'jpeg':
                            Image.fromarray(pixels).save(output, format='JPEG', quality=88)
                        else:
                            Image.fromarray(pixels).save(output, format='PNG', compress_level=3)
                        self._complete(key, future, output.getvalue())
                    except Exception as error:
                        self._reject(key, future, error)
                finally:
                    self._queue.task_done()
        finally:
            for scene in reversed(list(scenes.values())):
                try:
                    scene['renderer'].close()
                except Exception:
                    # Cleanup still runs on the OpenGL context's owning thread.
                    pass
