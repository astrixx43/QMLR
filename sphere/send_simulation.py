"""Click Start Simulation, then stream example 3D joint configurations.

Use --planar for the original two-angle torus sample. These packets illustrate
the HTTP protocol; use robot_3d/ik_cartesian_3d.py --visualize for actual Grover IK.
"""

import argparse
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SERVER_URL = "http://127.0.0.1:12783/"
NUM_BITS = 3
THETA = math.pi / 2  # Radians around the tube cross-section.
PHI = math.pi / 4    # Radians around the torus middle circle.

def post_json(server_url, path, payload):
    request = Request(
        f"{server_url.rstrip('/')}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        details = error.read().decode("utf-8", errors="replace")
        raise SystemExit(f"Server rejected the input (HTTP {error.code}): {details}")
    except URLError as error:
        raise SystemExit(f"Could not reach {server_url}. Check the server URL. {error.reason}")


def run_planar(server_url=SERVER_URL, delay=2):
    state = post_json(server_url, "/api/simulation", {
        "numBits": NUM_BITS, "theta": THETA, "phi": PHI,
    })
    session_id = state["sessionId"]
    print(f"Initial {NUM_BITS}-bit lattice sent. Session: {session_id}")

    # Both angles must be multiples of the active lattice's angular spacing.
    count = 2 ** NUM_BITS
    spacing = math.tau / count
    half = count // 2
    stages = [
        # A connected block, followed by a single connected row of that block.
        [{"theta": theta * spacing, "phi": phi * spacing}
         for theta in range(half) for phi in range(half)],
        [{"theta": 0, "phi": phi * spacing} for phi in range(half)],
    ]
    for points in stages:
        time.sleep(delay)  # Let the page display each stage.
        state = post_json(server_url, "/api/simulation/points", {
            "sessionId": session_id, "points": points,
        })
        print(f"Now keeping {len(state['points'])} surface dots.")


def run(server_url=SERVER_URL, delay=2, planar=False):
    if planar:
        return run_planar(server_url, delay)
    # Three spatial DOFs: base yaw, then two relative pitches. All angles use
    # the same 8-point periodic grid; the requested Cartesian point is 3D.
    spacing = math.tau / (2 ** NUM_BITS)
    reference = [spacing, math.pi / 2, 0]
    state = post_json(server_url, '/api/simulation', {
        'numBits': NUM_BITS, 'numJoints': 3, 'robotModel': 'spatial_chain',
        'robotDimension': 3, 'algorithm': 'grover', 'angles': reference,
        'targetPosition': [math.sqrt(2), math.sqrt(2), 1], 'showTarget': True,
        'probabilitySource': 'exact_probability',
    })
    session_id = state['sessionId']
    stages = [
        [{'angles': [index * spacing, math.pi / 2, 0], 'probability': 1 / 8}
         for index in range(8)],
        [{'angles': reference, 'probability': .8},
         {'angles': [5 * spacing, 3 * math.pi / 2, 0], 'probability': .2}],
    ]
    print(f'3D protocol sample started. Session: {session_id}; this sample does not run Grover.')
    for points in stages:
        time.sleep(delay)
        state = post_json(server_url, '/api/simulation/points',
                          {'sessionId': session_id, 'points': points})
        print(f"Now displaying {len(state['points'])} spatial joint configurations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default=SERVER_URL, help="URL printed by serve.py.")
    parser.add_argument("--delay", type=float, default=2, help="Seconds between updates.")
    parser.add_argument("--planar", action="store_true", help="Run the original two-angle torus sample.")
    arguments = parser.parse_args()
    if not math.isfinite(arguments.delay) or arguments.delay < 0:
        parser.error("--delay must be a finite, nonnegative number.")
    run(arguments.server, arguments.delay, arguments.planar)
