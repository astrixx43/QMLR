"""Pure pose checks plus real MuJoCo FK/render checks when installed."""

from concurrent.futures import ThreadPoolExecutor
import builtins
import importlib.util
from io import BytesIO
import math
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from robot_renderer import (FRAME_COUNT, RobotRenderer, camera_view, interpolate_pose, planar_fk, sector_fk,
                            planar_chain_fk, build_planar_chain_xml, build_franka_xml,
                            franka_model_path, spatial_chain_fk, build_spatial_chain_xml)


def pose(**changes):
    value = dict(id=1, sessionId='test', theta=math.pi / 2, phi=-math.pi / 2,
                 fromTheta=0.0, fromPhi=0.0, targetTheta=0.4, targetPhi=0.9,
                 step=1, probability=0.5, tieCount=1)
    value.update(changes)
    return value


class PoseTests(unittest.TestCase):
    def test_camera_values_are_bounded_and_canonical(self):
        self.assertIsNone(camera_view(None))
        self.assertEqual(camera_view((10.04, -12.06, 1.23456)), (10.0, -12.1, 1.235))
        for value in ((math.nan, 0, 1), (0, math.inf, 1), (0, 0, 0), (0, 0, 5),
                      (361, 0, 1), (0, 181, 1), (True, 0, 1), (0, 1)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                camera_view(value)

    def test_spatial_geometry_is_not_the_planar_or_sector_two_joint_arm(self):
        self.assertEqual(spatial_chain_fk([0, 0]), (0, 0, 2))
        for actual, expected in zip(spatial_chain_fk([math.pi / 2, math.pi / 2]), (0, 1, 1)):
            self.assertAlmostEqual(actual, expected)
        self.assertNotEqual(spatial_chain_fk([0, 0]), sector_fk(0, 0))
        for count in (0, -1, 1.5, True, 33):
            with self.assertRaises(ValueError):
                build_spatial_chain_xml(count)

    def test_all_joint_coordinates_interpolate_without_truncation(self):
        start = [math.tau - .1, .2, .3, .4, .5, .6, .7]
        angles = [.1, .4, .6, .8, 1, 1.2, 1.4]
        value = dict(model='franka_panda', numJoints=7, angles=angles, fromAngles=start,
                     showTarget=False)
        self.assertEqual(interpolate_pose(value, 0), tuple(start))
        self.assertEqual(interpolate_pose(value, FRAME_COUNT - 1), tuple(angles))
        middle = interpolate_pose(value, 7)
        self.assertEqual(len(middle), 7)
        self.assertGreater(middle[-1], start[-1])
        self.assertLess(middle[-1], angles[-1])
        self.assertGreater(middle[0], start[0])
        self.assertLess(middle[0], math.tau)

    def test_generic_pose_validation_rejects_incomplete_or_mislabelled_coordinates(self):
        renderer = RobotRenderer()
        valid = dict(model='planar_chain', numJoints=3, angles=[0, 0, 0], fromAngles=[0, 0, 0])
        try:
            for changes in ({'angles': []}, {'angles': [0, 0, True]}, {'angles': [0, 0, math.nan]},
                            {'numJoints': 2}, {'numJoints': True}, {'fromAngles': [0, 0]},
                            {'model': 'planar_2r'}, {'model': 'sector_yaw_pitch'},
                            {'model': 'franka_panda', 'numJoints': 8, 'angles': [0] * 8,
                             'fromAngles': [0] * 8}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    renderer.render({**valid, **changes}, 0)
            with self.assertRaises(ValueError):
                renderer.render({'model': 'planar_chain', **pose()}, 0)
            self.assertIsNone(renderer._thread)
        finally:
            renderer.close()

    def test_interpolation_uses_shortest_motion_across_the_angular_seam(self):
        value = pose()
        value.update(fromTheta=math.tau - 0.1, theta=0.1, fromPhi=0.1, phi=math.tau - 0.1)
        self.assertEqual(interpolate_pose(value, 0), (math.tau - 0.1, 0.1))
        before_middle = interpolate_pose(value, 7)
        after_middle = interpolate_pose(value, 8)
        self.assertLess(before_middle[0], math.tau)
        self.assertGreater(after_middle[0], math.tau)
        self.assertGreater(before_middle[1], 0)
        self.assertLess(after_middle[1], 0)
        self.assertEqual(interpolate_pose(value, FRAME_COUNT - 1), (0.1, math.tau - 0.1))

    def test_unit_forward_kinematics_and_invalid_inputs(self):
        self.assertEqual(planar_fk(0, 0), (2, 0))
        x, y = planar_fk(math.pi / 2, -math.pi / 2)
        self.assertAlmostEqual(x, 1)
        self.assertAlmostEqual(y, 1)
        for index in (-1, FRAME_COUNT, True, 1.5):
            with self.assertRaises(ValueError):
                interpolate_pose(pose(), index)
        for value in (None, {}, {**pose(), 'theta': math.nan}, {**pose(), 'phi': True}):
            with self.assertRaises(ValueError):
                interpolate_pose(value, 0)

    def test_closing_an_unused_renderer_does_not_start_optional_dependencies(self):
        renderer = RobotRenderer()
        renderer.close()
        renderer.close()
        with self.assertRaisesRegex(RuntimeError, 'closed'):
            renderer.render(pose(), 0)
        self.assertIsNone(renderer._thread)

    def test_sector_forward_kinematics_and_public_model_target_validation(self):
        self.assertEqual(sector_fk(0, 0), (2, 0, 1))
        x, y, z = sector_fk(math.pi / 2, math.pi / 2)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 1)
        self.assertAlmostEqual(z, 2)
        renderer = RobotRenderer()
        try:
            for changes in ({'model': 'unknown'}, {'model': []},
                            {'targetPosition': [0, 1]}, {'targetPosition': [0, 1, math.inf]},
                            {'targetPosition': [0, True, 2]}, {'targetPosition': None},
                            {'showTarget': 1}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    renderer.render(pose(**changes), 0)
            self.assertIsNone(renderer._thread)
        finally:
            renderer.close()

    def test_missing_dependencies_fail_clearly_and_remain_sticky(self):
        original_import = builtins.__import__
        def unavailable(name, *args, **kwargs):
            if name == 'mujoco':
                raise ModuleNotFoundError("No module named 'mujoco'")
            return original_import(name, *args, **kwargs)
        renderer = RobotRenderer()
        try:
            with patch('builtins.__import__', side_effect=unavailable):
                with self.assertRaisesRegex(RuntimeError, 'requirements.txt'):
                    renderer.render(pose(), 0)
            with self.assertRaisesRegex(RuntimeError, 'requirements.txt'):
                renderer.render(pose(), 1)
            self.assertEqual(renderer._pending, {})
        finally:
            renderer.close()

    def test_close_releases_callers_already_waiting_for_the_worker(self):
        renderer = RobotRenderer()
        started, release = Event(), Event()
        def delayed_worker():
            started.set()
            release.wait(timeout=2)
        renderer._run = delayed_worker
        with ThreadPoolExecutor(max_workers=2) as executor:
            pending = executor.submit(renderer.render, pose(), 0)
            self.assertTrue(started.wait(timeout=1))
            closing = executor.submit(renderer.close)
            try:
                with self.assertRaisesRegex(RuntimeError, 'closed'):
                    pending.result(timeout=1)
            finally:
                release.set()
                closing.result(timeout=2)
        self.assertFalse(renderer._thread.is_alive())


@unittest.skipUnless(importlib.util.find_spec('mujoco') and importlib.util.find_spec('PIL'),
                     'MuJoCo and Pillow are optional renderer dependencies')
class MuJoCoTests(unittest.TestCase):
    def test_spatial_models_match_every_joint_origin_and_endpoint_of_the_3d_solver(self):
        import mujoco
        import numpy as np
        from robot_3d.robot_models import RobotSpec
        for count in (2, 3, 7):
            with self.subTest(joints=count):
                reference = RobotSpec.unit_arm(count)
                model = mujoco.MjModel.from_xml_string(build_spatial_chain_xml(count))
                data = mujoco.MjData(model)
                self.assertEqual(model.nq, count)
                self.assertFalse(model.jnt_limited.any())
                np.testing.assert_allclose(model.jnt_axis[0], [0, 0, 1])
                np.testing.assert_allclose(model.jnt_axis[1:], [[0, 1, 0]] * (count - 1))
                self.assertLess(model.mat('floor').rgba[3], .2)
                for angles in ([0] * count, [.2 + .27 * index for index in range(count)],
                               [.7, math.pi, *([0] * (count - 2))],
                               [-.4, 1.3, *([-.8] * (count - 2))]):
                    data.qpos[:] = angles
                    mujoco.mj_forward(model, data)
                    np.testing.assert_allclose(data.site('tip').xpos, reference.fk(angles), atol=1e-11)
                    np.testing.assert_allclose(data.site('tip').xpos, spatial_chain_fk(angles), atol=1e-11)
                    actual_origins = np.vstack([data.xpos[1:], data.site('tip').xpos])
                    np.testing.assert_allclose(actual_origins, reference.frame_points(angles)[:-1], atol=1e-11)
                    if count > 2 and angles[1] == math.pi:
                        self.assertLess(data.site('tip').xpos[2], 0)

    def test_spatial_rendering_keeps_all_coordinates_targets_and_model_in_cache_identity(self):
        import mujoco
        from PIL import Image
        from robot_renderer import _joint_pose, _model_and_target
        value = dict(model='spatial_chain', numJoints=3, angles=[.55, .65, -.9],
                     fromAngles=[0, 0, 0], targetPosition=[.5, .4, 2.1])
        scene = RobotRenderer._scene(mujoco, _joint_pose(value))
        try:
            self.assertEqual(len(scene['joints']), 3)
            scene['data'].qpos[:] = value['angles']
            mujoco.mj_forward(scene['model'], scene['data'])
            camera = RobotRenderer._fit_camera(scene, _joint_pose(value), value['targetPosition'], True)
            self.assertEqual(camera.elevation, -22)
            self.assertNotEqual(camera.elevation, -65)  # Existing overhead planar camera.
        finally:
            scene['renderer'].close()
        renderer = RobotRenderer()
        try:
            first = renderer.render(value, 0)
            last = renderer.render(value, FRAME_COUNT - 1)
            self.assertEqual(Image.open(BytesIO(last)).size, (960, 640))
            self.assertNotEqual(first, last)
            self.assertEqual(last, renderer.render(value, FRAME_COUNT - 1))
            self.assertNotEqual(last, renderer.render({**value, 'angles': [.55, .65, .8]}, FRAME_COUNT - 1))
            self.assertNotEqual(last, renderer.render({**value, 'targetPosition': [.5, .4, -.5]}, FRAME_COUNT - 1))
            self.assertNotEqual(last, renderer.render({**value, 'model': 'planar_chain'}, FRAME_COUNT - 1))
            orbit = renderer.render(value, FRAME_COUNT - 1, (55, 12, .8))
            self.assertNotEqual(last, orbit)
            self.assertEqual(orbit, renderer.render(value, FRAME_COUNT - 1, (55, 12, .8)))
            jpeg = renderer.render(value, FRAME_COUNT - 1, (55, 12, .8), 'jpeg')
            self.assertTrue(jpeg.startswith(b'\xff\xd8\xff'))
            self.assertEqual(Image.open(BytesIO(jpeg)).size, (960, 640))
            self.assertEqual(jpeg, renderer.render(value, FRAME_COUNT - 1, (55, 12, .8), 'jpeg'))
            with self.assertRaises(ValueError):
                renderer.render(value, FRAME_COUNT - 1, (55, 12, .8), 'bmp')
            self.assertNotEqual(orbit, renderer.render(value, FRAME_COUNT - 1, (-55, 12, .8)))
            for count in (2, 7):
                angles = [.3, .6, *([-.25] * (count - 2))]
                png = renderer.render({**value, 'numJoints': count, 'angles': angles,
                                       'fromAngles': [0] * count}, FRAME_COUNT - 1)
                self.assertEqual(Image.open(BytesIO(png)).size, (960, 640))
            reference_pose = _joint_pose({**value, 'targetAngles': [.2, .6, .1]})
            _, target, visible = _model_and_target({'model': 'spatial_chain'}, reference_pose)
            self.assertEqual(target, spatial_chain_fk([.2, .6, .1]))
            self.assertTrue(visible)
        finally:
            renderer.close()

    def test_three_and_seven_joint_planar_models_match_the_complete_solver_fk(self):
        import mujoco
        for count in (3, 7):
            with self.subTest(joints=count):
                model = mujoco.MjModel.from_xml_string(build_planar_chain_xml(count))
                data = mujoco.MjData(model)
                self.assertEqual(model.nq, count)
                self.assertFalse(model.jnt_limited.any())
                for angles in ([0] * count, [.2 + .27 * index for index in range(count)],
                               [math.pi / 2] * count):
                    data.qpos[:] = angles
                    mujoco.mj_forward(model, data)
                    actual = data.site('tip').xpos
                    expected = (*planar_chain_fk(angles), .6)
                    for a, b in zip(actual, expected):
                        self.assertAlmostEqual(a, b, places=11)

    def test_multi_joint_frames_and_cache_include_joints_beyond_theta_phi(self):
        from PIL import Image
        renderer = RobotRenderer()
        try:
            value = dict(model='planar_chain', numJoints=3, angles=[.2, .3, .4],
                         fromAngles=[0, 0, 0], targetPosition=[1, 1, .6])
            first = renderer.render(value, 0)
            last = renderer.render(value, FRAME_COUNT - 1)
            changed = renderer.render({**value, 'angles': [.2, .3, 1.2]}, FRAME_COUNT - 1)
            self.assertEqual(Image.open(BytesIO(last)).size, (960, 640))
            self.assertNotEqual(first, last)
            self.assertNotEqual(last, changed)
            self.assertEqual(last, renderer.render(value, FRAME_COUNT - 1))
            seven = {**value, 'numJoints': 7, 'angles': [.2, .3, .4, .1, .2, .3, .4],
                     'fromAngles': [0] * 7}
            self.assertNotEqual(last, renderer.render(seven, FRAME_COUNT - 1))
        finally:
            renderer.close()

    def test_unavailable_franka_does_not_disable_other_robot_models(self):
        renderer = RobotRenderer()
        value = dict(model='franka_panda', angles=[0, .3, .4], fromAngles=[0] * 3,
                     numJoints=3, showTarget=False)
        try:
            with patch.dict('os.environ', {'QMLR_FRANKA_MODEL': str(Path(__file__).parent / 'missing-panda.xml')}):
                with self.assertRaisesRegex(RuntimeError, 'QMLR_FRANKA_MODEL'):
                    renderer.render(value, 0)
            self.assertTrue(renderer.render(pose(), 0).startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertIsNone(renderer._failure)
        finally:
            renderer.close()

    def test_actual_franka_model_retains_all_seven_joints_and_matches_nominal_fk(self):
        import mujoco
        try:
            franka_model_path()
        except FileNotFoundError as error:
            self.skipTest(str(error))
        from robot_3d.robot_models import RobotSpec
        reference = RobotSpec.from_file(Path(__file__).parents[1] / 'robot_3d/robots/franka_panda.json')
        model = mujoco.MjModel.from_xml_string(build_franka_xml())
        data = mujoco.MjData(model)
        self.assertEqual(model.nq, 9)  # Seven arm joints plus two fingers.
        addresses = [int(model.joint(f'joint{i + 1}').qposadr[0]) for i in range(7)]
        for angles in ([0] * 7, [.2, .3, -.4, -.9, .6, 1.1, -.7],
                       [math.pi / 2] * 7):
            data.qpos[addresses] = angles
            mujoco.mj_forward(model, data)
            for actual, expected in zip(data.site('tip').xpos, reference.fk(angles)):
                self.assertAlmostEqual(actual, expected, places=7)

    def test_actual_franka_preview_animates_and_holds_unused_joints_at_home(self):
        import mujoco
        from PIL import Image
        try:
            franka_model_path()
        except FileNotFoundError as error:
            self.skipTest(str(error))
        from robot_renderer import _joint_pose
        value = dict(model='franka_panda', angles=[.3, -.4, .8], fromAngles=[0, 0, 0],
                     numJoints=3, showTarget=False, solverModel='planar_unit')
        scene = RobotRenderer._scene(mujoco, _joint_pose(value))
        try:
            self.assertEqual(len(scene['joints']), 7)
            # The fourth and sixth joints keep Menagerie's bent home pose;
            # they are not extra variables in this three-angle distribution.
            self.assertAlmostEqual(scene['neutral'][scene['joints'][3]], -1.57079)
            self.assertAlmostEqual(scene['neutral'][scene['joints'][5]], 1.57079)
        finally:
            scene['renderer'].close()
        renderer = RobotRenderer()
        try:
            first = renderer.render(value, 0)
            last = renderer.render(value, FRAME_COUNT - 1)
            self.assertEqual(Image.open(BytesIO(last)).size, (960, 640))
            self.assertNotEqual(first, last)
            full = {**value, 'numJoints': 7, 'angles': [.3, -.4, .8, -1.1, .3, .5, .2],
                    'fromAngles': [0] * 7}
            full_last = renderer.render(full, FRAME_COUNT - 1)
            self.assertNotEqual(full_last, renderer.render({**full, 'angles': [*full['angles'][:6], 1.2]}, FRAME_COUNT - 1))
        finally:
            renderer.close()

    def test_actual_model_tip_matches_the_simulator_for_nontrivial_angles(self):
        import mujoco
        model = mujoco.MjModel.from_xml_path(str(Path(__file__).parent / 'models' / 'planar_2r.xml'))
        data = mujoco.MjData(model)
        self.assertEqual(model.nq, 2)
        self.assertFalse(model.jnt_limited.any())
        for theta, phi in ((0, 0), (0.4, 1.7), (5.8, 4.2), (-2.3, 1.2)):
            data.qpos[:] = (theta, phi)
            mujoco.mj_forward(model, data)
            tip = data.site('tip').xpos
            expected = planar_fk(theta, phi)
            self.assertAlmostEqual(tip[0], expected[0], places=12)
            self.assertAlmostEqual(tip[1], expected[1], places=12)

    def test_sector_model_tip_matches_yaw_pitch_fk_with_positive_pitch_up(self):
        import mujoco
        model = mujoco.MjModel.from_xml_path(str(Path(__file__).parent / 'models' / 'sector_yaw_pitch.xml'))
        data = mujoco.MjData(model)
        self.assertEqual(model.nq, 2)
        self.assertFalse(model.jnt_limited.any())
        for yaw, pitch in ((0, 0), (0, math.pi / 2), (math.pi / 2, math.pi / 2),
                           (0.4, 1.7), (5.8, 4.2), (-2.3, 1.2)):
            data.qpos[:] = (yaw, pitch)
            mujoco.mj_forward(model, data)
            tip = data.site('tip').xpos
            radius = 1 + math.cos(pitch)
            expected = (radius * math.cos(yaw), radius * math.sin(yaw), 1 + math.sin(pitch))
            for value, reference in zip(tip, expected):
                self.assertAlmostEqual(value, reference, places=12)

    def test_model_and_exact_target_are_part_of_the_frame_cache_key(self):
        renderer = RobotRenderer()
        try:
            planar = renderer.render(pose(), FRAME_COUNT - 1)
            sector_pose = pose(model='sector_yaw_pitch', targetPosition=[1.2, 0.2, 1.7])
            sector = renderer.render(sector_pose, FRAME_COUNT - 1)
            self.assertNotEqual(planar, sector)
            # Reuse both existing OpenGL contexts on their owner thread.
            self.assertNotEqual(planar, renderer.render(pose(theta=0.2), FRAME_COUNT - 1))
            self.assertEqual(planar, renderer.render(pose(), FRAME_COUNT - 1))
            moved_target = {**sector_pose, 'targetPosition': [0.2, 1.2, 0.7]}
            self.assertNotEqual(sector, renderer.render(moved_target, FRAME_COUNT - 1))
            hidden_target = {**sector_pose, 'showTarget': False}
            self.assertNotEqual(sector, renderer.render(hidden_target, FRAME_COUNT - 1))
            self.assertEqual(sector, renderer.render(sector_pose, FRAME_COUNT - 1))
        finally:
            renderer.close()
        self.assertFalse(renderer._thread.is_alive())

    def test_offscreen_frames_are_distinct_pngs_and_safe_for_concurrent_callers(self):
        from PIL import Image, ImageChops, ImageStat
        renderer = RobotRenderer()
        try:
            value = pose()
            with ThreadPoolExecutor(max_workers=3) as executor:
                first, last, repeated = list(executor.map(
                    lambda index: renderer.render(value, index), (0, FRAME_COUNT - 1, FRAME_COUNT - 1)))
            self.assertEqual(last, repeated)
            self.assertNotEqual(first, last)
            self.assertTrue(first.startswith(b'\x89PNG\r\n\x1a\n'))
            first_image = Image.open(BytesIO(first)).convert('RGB')
            last_image = Image.open(BytesIO(last)).convert('RGB')
            self.assertEqual(first_image.size, (480, 320))
            self.assertGreater(sum(ImageStat.Stat(ImageChops.difference(first_image, last_image)).mean), 1)
            # Same per-session ID, different target: the value-based key must differ.
            new_value = {**value, 'targetTheta': 1.5, 'targetPhi': -0.4}
            self.assertNotEqual(last, renderer.render(new_value, FRAME_COUNT - 1))
        finally:
            renderer.close()
        self.assertFalse(renderer._thread.is_alive())


if __name__ == '__main__':
    unittest.main()
