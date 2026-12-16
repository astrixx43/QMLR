"""Compare two readouts of the same Sector_IK words on a uniform joint grid.

From the QMLR root run: python -m sector_ik.report.decoder_experiment
Distances are in link lengths.
"""

import math
from itertools import product

from sector_ik.arm import forward_kinematics
from sector_ik.circuit import Format, build_circuit
from sector_ik.test_sector_ik import execute_basis_batch


def decoding_errors(fraction, targets):
    fmt = Format(width=fraction + 3, fraction=fraction, prefix=5, tail=0, precision=7)
    # Zero preparation adds no X gates, so the batch can directly supply each
    # target's signed input words. The harness checks input and scratch wires.
    layout = build_circuit(fmt, target=(0, 0, 0))
    codes = [tuple(fmt.encode(c) for c in target) for target in targets]
    words = execute_basis_batch(layout.circuit, layout.coordinates, layout.angles, codes)
    bin_width = math.tau / (1 << fmt.prefix)
    for label, offset in (("edge", 0.0), ("midpoint", 0.5)):
        squared_errors = []
        for target, (yaw, pitch) in zip(targets, words):
            endpoint = forward_kinematics((yaw + offset) * bin_width, (pitch + offset) * bin_width)
            squared_errors.append(math.dist(target, endpoint) ** 2)
        rms = math.sqrt(math.fsum(squared_errors) / len(squared_errors))
        print(f"F={fraction}  {label:8s}  RMS={rms:.8f}  max={math.sqrt(max(squared_errors)):.8f}")


if __name__ == "__main__":
    # Five uniformly spaced interior angles per nominal bin, including its center.
    angles = [(j + 0.5) * math.tau / 160 for j in range(160)]
    targets = [forward_kinematics(a, b) for a, b in product(angles, repeat=2)]
    print(f"{len(targets)} reachable targets from {len(angles)} angles per joint.")
    for fraction in (7, 8):
        decoding_errors(fraction, targets)
