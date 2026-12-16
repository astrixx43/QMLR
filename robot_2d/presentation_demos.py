"""Run three small, repeatable IK demonstrations with optional web playback.

The same problem is used for compressed and full-gate Qiskit simulation.
This launcher uses only the standard library; the child simulator uses the
project's existing dependencies. Output folders are separate for every case
and backend, so the six demonstrations do not overwrite each other's results.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys


PROJECT = Path(__file__).resolve().parent
CASES = {
    1: {
        "name": "Two solutions: reach (1, 1)",
        "arguments": ["--coordinates", "cartesian", "--target", "1", "1"],
        "expected": "16 configurations; 2 solutions; 2 Grover passes; 94.53125% success.",
        "watch": "Two cells become bright. The solutions are (0, 90) and (90, 270) degrees.",
    },
    2: {
        "name": "Folded arm: return to the origin (polar endpoint encoding)",
        "arguments": ["--coordinates", "polar", "--target", "0", "0", "--polar-angle-bits", "4"],
        "expected": "16 configurations; 4 solutions; 1 Grover pass; 100% success.",
        "watch": "Only the phi=180-degree tube slice survives. Inspect its four theta values.",
    },
    3: {
        "name": "Grover overshoot: continue beyond the best pass count",
        "arguments": ["--coordinates", "cartesian", "--target", "1", "1", "--iterations", "4"],
        "expected": "16 configurations; 2 solutions; 4 Grover passes; 1.220703125% final success.",
        "watch": "Success peaks at pass 2, then falls. The target stays orange while its outcome fades.",
    },
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, choices=CASES, required=True,
                        help="1: two solutions; 2: folded arm; 3: deliberate overshoot")
    parser.add_argument("--simulator", choices=("compressed", "qiskit"), default="compressed",
                        help="qiskit is the uncompressed, full-gate statevector backend")
    parser.add_argument("--visualize", action=argparse.BooleanOptionalAction, default=True,
                        help="Web visualization is on for these presentation demos")
    parser.add_argument("--visualization-url", default="http://127.0.0.1:12783/",
                        help="Use the URL printed by your sphere server")
    parser.add_argument("--visualization-delay", type=float, default=2.0,
                        help="Seconds between frames in automatic playback")
    parser.add_argument("--visualization-timeout", type=float, default=120.0,
                        help="Seconds to wait for Start Simulation; manual pauses have no deadline")
    parser.add_argument("--shots", type=int, default=256,
                        help="Final measurement samples, independent of visualizer probabilities")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--output-dir", type=Path,
                        help="Override the separate per-case/per-backend output folder")
    args = parser.parse_args()

    case = CASES[args.case]
    output = args.output_dir or PROJECT / "output" / f"presentation_case_{args.case}_{args.simulator}"
    print(f"\nDemo {args.case}: {case['name']}", flush=True)
    print(f"Backend: {args.simulator}; 2 angle bits per joint; 0 fractional bits.", flush=True)
    print(f"Expected: {case['expected']}", flush=True)
    print(f"Watch: {case['watch']}", flush=True)
    if args.visualize:
        print(f"Open {args.visualization_url} and click Start Simulation before each run.", flush=True)
        print("For a narrated demo, select Pause after each step. Use Next step or Skip to end.", flush=True)

    # Reuse the existing simulator CLI so the demonstrations execute its actual
    # FK, oracle, amplification, measurement, reporting, and webpage callbacks.
    command = [
        sys.executable, str(PROJECT / "inverse_kinematics.py"),
        "--joints", "2", "--angle-bits", "2", "--fraction-bits", "0",
        "--tolerance", "1e-9", "--simulator", args.simulator,
        "--no-export-circuit", "--shots", str(args.shots), "--seed", str(args.seed),
        "--output-dir", str(output), *case["arguments"],
    ]
    if args.visualize:
        command.extend([
            "--visualize", "--visualization-url", args.visualization_url,
            "--visualization-delay", str(args.visualization_delay),
            "--visualization-timeout", str(args.visualization_timeout),
        ])
    else:
        command.append("--no-visualize")
    # An argument list preserves paths with spaces and does not invoke a shell.
    try:
        result = subprocess.run(command, cwd=PROJECT, check=False)
    except KeyboardInterrupt:
        return 130
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
