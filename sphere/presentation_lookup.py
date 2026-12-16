"""Stream a planar or spatial lookup simulator without writing demo artifacts."""

import argparse
from pathlib import Path
import sys


def build_demo(args):
    """Match the renderer to the FK functions of the selected solver."""
    settings = dict(angle_bits=args.angle_bits, fraction_bits=5, tolerance=0.10,
                    max_configurations=args.max_configurations)
    transport = dict(server_url=args.visualization_url, delay=1.0)
    if args.geometry == 'spatial':
        # The spatial CLI and its bridge share sibling imports.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'robot_3d'))
        from quantum_ik_3d import Problem, simulate
        from robot_models import RobotSpec
        from web_visualization import WebVisualizer

        robot = RobotSpec.unit_arm(args.joints)
        problem = Problem(robot=robot, target=tuple(args.target), **settings)
        viewer = WebVisualizer(problem.angle_bits, problem.target, robot=robot, **transport)
    else:
        from robot_2d.inverse_kinematics import Problem, simulate
        from robot_2d.web_visualization import WebVisualizer

        problem = Problem(n_joints=args.joints, target=tuple(args.target[:2]), **settings)
        viewer = WebVisualizer(problem.angle_bits, problem.target, n_joints=args.joints, **transport)
    return problem, viewer, simulate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', nargs='+', type=float, required=True)
    parser.add_argument('--geometry', choices=('planar', 'spatial'), default='planar')
    parser.add_argument('--joints', type=int, default=2, choices=range(2, 8))
    parser.add_argument('--angle-bits', type=int, required=True, choices=range(1, 7))
    parser.add_argument('--max-configurations', type=int, default=65536)
    parser.add_argument('--visualization-url', required=True)
    args = parser.parse_args()
    if (args.geometry == 'spatial' and len(args.target) != 3
            or args.geometry == 'planar' and (len(args.target) not in (2, 3)
                or len(args.target) == 3 and args.target[2] != 0)):
        parser.error('Use x, y, z for spatial targets and x, y with z = 0 for planar targets.')

    try:
        problem, viewer, simulate = build_demo(args)
        if not problem.solutions():
            raise ValueError('No grid pose reaches this target within 0.10 link lengths. '
                             'Try more angle bits or choose a target on the angle grid.')
        viewer.begin()
        _, report = simulate(problem, shots=256, seed=7, backend='compressed',
                             step_callback=viewer.send_step)
        viewer.finish()
    except ValueError as cause:
        parser.error(str(cause))
    print(f"{args.geometry.capitalize()} lookup finished after {report['iterations']} Grover iterations.")


if __name__ == '__main__':
    main()
