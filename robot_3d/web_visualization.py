"""Stream exact spatial Grover marginals to the local MuJoCo arm viewer.

The transport/pacing controls are shared with the planar bridge. Geometry,
Cartesian targets and joint axes remain spatial; no planar IK reference is
used to select or display a spatial configuration.
"""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path

from robot_models import RobotSpec


_TRANSPORT_FILE = Path(__file__).resolve().parents[1] / 'robot_2d' / 'web_visualization.py'
_spec = importlib.util.spec_from_file_location('_qmlr_spatial_http_transport', _TRANSPORT_FILE)
_transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_transport)
VisualizationError = _transport.VisualizationError


def visualization_model(robot):
    """Only choose a renderer when its physical FK matches the solver model."""
    if not isinstance(robot, RobotSpec):
        raise VisualizationError('The spatial viewer requires a RobotSpec.')
    if not 2 <= robot.n_joints <= 16:
        raise VisualizationError('The spatial viewer supports 2 through 16 joints.')
    identity_fields = ('base_xyz', 'base_rpy_deg', 'tool_xyz', 'tool_rpy_deg')
    if (robot.kind == 'yaw_pitch' and all(abs(length - 1) <= 1e-12 for length in robot.lengths)
            and all(all(abs(value) <= 1e-12 for value in getattr(robot, field))
                    for field in identity_fields)):
        return 'spatial_chain'
    panda = RobotSpec.from_file(Path(__file__).resolve().parent / 'robots' / 'franka_panda.json')
    fields = ('kind', 'convention', 'rows', *identity_fields)
    if all(getattr(robot, field) == getattr(panda, field) for field in fields):
        return 'franka_panda'
    raise VisualizationError(
        'This robot geometry has no matching MuJoCo viewer. Visualization supports '
        'the unit yaw/pitch chain and the supplied nominal Franka Panda; run other '
        'DH/custom-link models without --visualize.')


class WebVisualizer(_transport.WebVisualizer):
    def __init__(self, angle_bits, target, *, robot=None,
                 server_url='http://127.0.0.1:12783/', delay=1.0, timeout=30.0):
        robot = RobotSpec.unit_arm() if robot is None else robot
        model = visualization_model(robot)
        target = tuple(map(float, target))
        if len(target) != 3 or not all(map(math.isfinite, target)):
            raise VisualizationError('The spatial target needs finite Cartesian x, y, z coordinates.')
        # The inherited initializer validates transport limits and allocates
        # state. Its dummy planar reference is discarded before any request.
        super().__init__(angle_bits, (1.0, 1.0), n_joints=robot.n_joints,
                         robot_model='planar_chain', server_url=server_url,
                         delay=delay, timeout=timeout)
        self.robot = robot
        self.robot_model = model
        self.target = target
        self.initial_angles = (0.0,) * robot.n_joints

    def initial_payload(self):
        angles = list(self.initial_angles)
        return {
            'numBits': self.angle_bits, 'numJoints': self.n_joints,
            'theta': angles[0], 'phi': angles[1], 'angles': angles,
            'robotModel': self.robot_model, 'robotDimension': 3,
            'algorithm': 'grover', 'solverModel': 'spatial_unit' if self.robot_model == 'spatial_chain' else 'franka_panda',
            'targetPosition': list(self.target), 'showTarget': True,
            'previewOnly': False, 'probabilitySource': 'exact_probability',
        }

    def report(self):
        report = super().report()
        report.update(robot_dimension=3, target_position=list(self.target),
                      angle_mapping={f'angles[{index}]': 'base yaw' if index == 0 and self.robot_model == 'spatial_chain'
                                     else f'relative joint {index + 1}' for index in range(self.n_joints)})
        return report


def create_visualizer(args, *, problem):
    """Disabled visualization performs no network or preview requests."""
    if not args.visualize:
        return None
    viewer = WebVisualizer(problem.angle_bits, problem.target, robot=problem.robot,
                           server_url=args.visualization_url, delay=args.visualization_delay,
                           timeout=args.visualization_timeout)
    viewer.begin()
    return viewer
