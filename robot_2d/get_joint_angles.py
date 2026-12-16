"""Print readable joint angles from an existing IK results.json; no simulation.

Examples (run from robot_2d):
    python get_joint_angles.py
    python get_joint_angles.py --encoding polar
    python get_joint_angles.py output/n_joints_3_cartesian_compressed/results.json
    python get_joint_angles.py --save

Only Python's standard library is needed. Both the standalone two-joint and
the N-joint report layouts are supported, including saved spatial reports.
The reader can only return configurations actually listed in the JSON.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_results(path: str | Path) -> dict:
    """Read a results file, or results.json inside a supplied run directory."""
    path = Path(path)
    if path.is_dir():
        path = path / "results.json"
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(report, dict):
        raise ValueError("Expected an IK report object in results.json")
    search = report.get("search", report)
    if not isinstance(search, dict) or not isinstance(search.get("solutions"), list):
        raise ValueError("This JSON has no saved IK solutions list")
    return report


def get_joint_angles(path: str | Path, *, observed_only: bool = False) -> list[list[float]]:
    """Return saved angle vectors in degrees, in joint order.

    These are relative joint angles in the planar model. By default, return
    every accepted configuration listed in the report, including any with
    zero observed shots. Set observed_only=True to keep measured rows only.
    A truncated report cannot supply configurations omitted from its JSON.
    """
    report = load_results(path)
    rows = report.get("search", report)["solutions"]
    return [list(map(float, row["angles_degrees"])) for row in rows
            if not observed_only or row.get("accepted_shots", 0) > 0]


def format_joint_angles(report: dict, *, max_rows: int = 20) -> str:
    """Format either report layout as an ASCII table. max_rows=0 shows all.

    Conditional probabilities come from the simulator; shots are observed
    measurement counts. Keeping both prevents unmeasured configurations from
    being presented as measured outputs. This function does not rerun FK/IK.
    """
    if max_rows < 0:
        raise ValueError("max_rows must be nonnegative (0 means all saved rows)")
    search = report.get("search", report)
    rows = search["solutions"]
    target = report.get("configuration", report).get("target")
    encoding = report.get("encoding", report.get("coordinates", "unknown"))
    lines = ["JOINT ANGLE RESULTS (degrees)", f"Encoding: {encoding}"]
    if target is not None:
        lines.append("Target: (" + ", ".join(f"{v:.4f}" for v in target) + ")")
    steps = search.get("grover_iterations", search.get("iterations"))
    probability = search.get("success_probability")
    if steps is not None:
        lines.append(f"Grover steps: {steps}")
    if probability is not None:
        lines.append(f"Accepted-position probability: {100 * probability:.2f}%")
    if "shots" in search and "successful_shots" in search:
        lines.append(f"Accepted shots: {search['successful_shots']:,} / {search['shots']:,}")
    lines.append("")

    # Put the most frequently observed configurations first, but retain their
    # original configuration indices so the rows can be traced to results.json.
    ordered = sorted(rows, key=lambda row: (-row.get("accepted_shots", 0),
                                           row.get("angle_index", 0)))
    shown = ordered[:max_rows] if max_rows else ordered
    if shown:
        n_joints = len(shown[0]["angles_degrees"])
        headers = (["Config"] + [f"Joint {j + 1}" for j in range(n_joints)]
                   + ["Shots", "Chance if accepted"])
        cells = []
        for row in shown:
            chance = row.get("conditional_probability",
                             row.get("probability_given_accepted_position"))
            cells.append([str(row.get("angle_index", "-"))]
                         + [f"{angle:.2f}" for angle in row["angles_degrees"]]
                         + [f"{row['accepted_shots']:,}" if "accepted_shots" in row else "-",
                            f"{100 * chance:.2f}%" if chance is not None else "-"])
        widths = [max(len(header), *(len(cell[i]) for cell in cells))
                  for i, header in enumerate(headers)]
        def line(values):
            return " | ".join(value.rjust(width) for value, width in zip(values, widths))
        lines.append(line(headers))
        lines.append("-+-".join("-" * width for width in widths))
        lines.extend(line(cell) for cell in cells)
    else:
        lines.append("No accepted joint-angle configurations are listed in this report.")

    total = search.get("M", len(rows))
    lines.append("")
    lines.append(f"Showing {len(shown):,} of {len(rows):,} saved configurations; "
                 f"{total:,} configurations satisfy the encoded-position predicate.")
    if len(shown) < len(rows):
        lines.append("Use --limit 0 to show every configuration saved in this JSON.")
    if report.get("solutions_truncated") or len(rows) < total:
        lines.append("The JSON omits some configurations; this reader cannot recover them.")
    lines.append("Shots are measured counts; a row with 0 shots was not observed.")
    lines.append("Chance if accepted is the simulator probability conditional on acceptance.")
    lines.append("Angles use [0, 360) degrees; for example, 270 degrees equals -90 degrees.")
    if "verified_accepted_probability" in report:
        lines.append("True-FK verified accepted probability: "
                     f"{100 * report['verified_accepted_probability']:.2f}%")
    lines.append("Acceptance refers to the encoded-position tolerance in the saved run.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path,
                        help="A results.json file or run directory")
    parser.add_argument("--encoding", choices=("cartesian", "polar"), default="cartesian",
                        help="Choose the standalone default results when no path is supplied")
    parser.add_argument("--limit", type=int, default=20,
                        help="Maximum rows to print; 0 shows all saved configurations")
    parser.add_argument("--save", action="store_true",
                        help="Also write joint_angles.txt beside the source JSON")
    args = parser.parse_args()
    path = args.path or (Path(__file__).resolve().parent / "output" /
                         "two_joint_comparison" / args.encoding / "results.json")
    if path.is_dir():
        path = path / "results.json"
    try:
        summary = format_joint_angles(load_results(path), max_rows=args.limit)
        if args.save:
            (path.parent / "joint_angles.txt").write_text(summary + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(summary)
    print(f"\nSource: {path.resolve()}")
    if args.save:
        print(f"Saved: {(path.parent / 'joint_angles.txt').resolve()}")


if __name__ == "__main__":
    main()
