"""Run from the repository root with python -m sector_ik."""

import argparse
import math
from pathlib import Path

from qiskit import qasm2

from .arm import forward_kinematics, reachability_distance
from .circuit import Format, build_circuit
from .simulator import resource_counts, simulate


def parser():
    cli = argparse.ArgumentParser(description="Simulate the reversible unit yaw-pitch sector circuit.")
    cli.add_argument("mode", choices=("target", "delayed"))
    cli.add_argument("--target", type=float, nargs=3, metavar=("X", "Y", "Z"),
                     help="position to prepare in target mode (default 0 1 2)")
    cli.add_argument("--postselect", type=float, nargs=3, metavar=("X", "Y", "Z"),
                     help="keep only delayed shots measuring this encoded triple")
    cli.add_argument("--fraction-bits", type=int, default=1, help="coordinate fractional bits, default 1")
    cli.add_argument("--coord-bits", type=int, help="bits per signed coordinate, default fraction-bits + 3")
    cli.add_argument("--prefix-bits", type=int, default=4, help="computed bits per angle, default 4")
    cli.add_argument("--tail-bits", type=int, default=0, help="uniform low bits per angle, default 0")
    cli.add_argument("--precision", type=int, default=7, help="fractional bits of ray slopes, default 7")
    cli.add_argument("--shots", type=int, default=1024)
    cli.add_argument("--seed", type=int, default=7)
    cli.add_argument("--arithmetic", choices=("gidney", "cuccaro"), default="gidney",
                     help="use measurement-based temporary ANDs (default) or the saved unitary circuit")
    cli.add_argument("--qasm", type=Path, help="write this measured gate circuit as OpenQASM 2")
    cli.add_argument('--visualize', action=argparse.BooleanOptionalAction, default=False,
                     help='stream actual sector stages and the yaw-pitch arm to the webpage')
    cli.add_argument('--visualization-url', default='http://127.0.0.1:12783/')
    cli.add_argument('--visualization-delay', type=float, default=1.0)
    cli.add_argument('--visualization-timeout', type=float, default=30.0)
    return cli


def run(args):
    width = args.fraction_bits + 3 if args.coord_bits is None else args.coord_bits
    fmt = Format(width, args.fraction_bits, args.prefix_bits, args.tail_bits, args.precision)
    if args.visualize and not 1 <= fmt.angle_width <= 6:
        raise ValueError('The webpage supports 1–6 total angle bits: prefix-bits + tail-bits must be at most 6. Offline simulation is unchanged.')
    if args.shots < 1:
        raise ValueError("shots must be positive")
    if args.mode == "delayed" and args.target is not None:
        raise ValueError("use --postselect to filter measured positions in delayed mode")
    if args.mode == "target" and args.postselect is not None:
        raise ValueError("use --target to prepare coordinates in target mode")
    given = args.target if args.target is not None else (0, 1, 2)
    chosen = given if args.mode == "target" else args.postselect
    words = None
    if chosen is not None:
        codes = [fmt.encode(v) for v in chosen]
        words = tuple(code % (1 << fmt.width) for code in codes)
    layout = build_circuit(fmt, given if args.mode == "target" else None, arithmetic=args.arithmetic,
                           trace=args.visualize)
    visualizer = None
    if args.visualize:
        from .web_visualization import create_visualizer
        visualizer = create_visualizer(args, fmt, chosen, words)
    samples = simulate(layout, args.shots, args.seed,
                       step_callback=visualizer.send_stage if visualizer else None)
    if visualizer is not None:
        visualizer.finish()
    qc = layout.circuit
    gates = ", ".join(f"{k}={v}" for k, v in sorted(qc.count_ops().items()))
    cost = resource_counts(qc)
    print(f"{args.mode} | {args.arithmetic} | {qc.num_qubits} logical qubits | "
          f"instruction depth {qc.depth()} | {gates}")
    print(f"Logical T/Tdg estimate = {cost['t_estimate']} "
          f"(7 per exact CCX, 4 per temporary AND). "
          f"Mid-circuit carry measurements = {cost['and_measurements']}.")
    print(f"{fmt.width}-bit signed coordinates, step {2.0**-fmt.fraction:g}. "
          f"Each angle has {fmt.prefix} computed bits and {fmt.tail} random low bits.")
    compare_requested = False
    if words is not None:
        decoded = tuple(fmt.decode(w) for w in words)
        print(f"Requested {tuple(chosen)} -> signed words {tuple(codes)} -> decoded {decoded}")
        compare_requested = decoded != tuple(chosen)
        if compare_requested:
            print(f"Requested position distance to reachable surface = {reachability_distance(*chosen):.6g} link units")
        dist = reachability_distance(*decoded)
        rounding_radius = math.sqrt(3) / (2 << fmt.fraction)
        print(f"Decoded position distance to reachable surface = {dist:.6g} link units")
        if dist > rounding_radius:
            print("Outside the reachable surface even allowing for coordinate rounding.")
    if args.postselect is not None:
        counts = samples.conditioned(words)
        retained = sum(counts.values())
        print(f"Postselection retained {retained}/{samples.shots} shots. "
              f"Ideal probability per shot = 1/{1 << (3 * fmt.width)}.")
    else:
        counts = samples.counts
    if counts:
        print(f"Most frequent joint readouts (up to 8 of {len(counts)}, angles in degrees)")
        for row, n in counts.most_common(8):
            pos = tuple(fmt.decode(word) for word in row[:3])
            yaw, pitch = [fmt.radians(word) for word in row[3:]]
            endpoint = forward_kinematics(yaw, pitch)
            residual = math.dist(pos, endpoint)
            requested_error = (f", to requested xyz={math.dist(chosen, endpoint):.6g}"
                               if compare_requested else "")
            print(f"  {n:5d}  xyz={pos}  A={row[3]:0{fmt.angle_width}b} ({math.degrees(yaw):g})"
                  f"  B={row[4]:0{fmt.angle_width}b} ({math.degrees(pitch):g})  "
                  f"FK distance to decoded xyz={residual:.6g}{requested_error}")
    else:
        print("No shot measured the selected coordinate triple.")
    if args.qasm is not None:
        qasm2.dump(qc, str(args.qasm))
        print(f"Wrote {args.qasm.resolve()}")


if __name__ == "__main__":
    cli = parser()
    try:
        run(cli.parse_args())
    except (ValueError, OSError) as err:
        cli.error(str(err))
