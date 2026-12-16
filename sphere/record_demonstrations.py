"""Record real simulator states and MuJoCo frames for the interactive demos."""

from copy import deepcopy
import json
from pathlib import Path
import sys
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from serve import create_server
from robot_2d.inverse_kinematics import Problem, simulate as simulate_grover
from robot_2d.web_visualization import WebVisualizer
from sector_ik.circuit import Format, build_circuit
from sector_ik.simulator import simulate as simulate_sector
from sector_ik.web_visualization import SectorWebVisualizer


def record_case(server, case, title, description):
    url = f'http://127.0.0.1:{server.server_port}'
    states = []
    if case == 'quikr':
        fmt = Format(width=3, fraction=0, prefix=2)
        visualizer = SectorWebVisualizer(fmt, (0, 1, 2), server_url=url, delay=0)
        layout = build_circuit(fmt, (0, 1, 2), trace=True)
        execute = lambda callback: simulate_sector(layout, 32, seed=7, step_callback=callback)
        send = visualizer.send_stage
    else:
        problem = Problem(n_joints=2, angle_bits=2, target=(1, 1))
        visualizer = WebVisualizer(2, problem.target, server_url=url, delay=0)
        execute = lambda callback: simulate_grover(problem, iterations=2, shots=1024, seed=7,
                                                   backend='compressed', step_callback=callback)
        send = visualizer.send_step
    visualizer._request('/api/simulation/start', {})
    visualizer.begin()
    def capture(*args):
        send(*args)
        states.append(deepcopy(visualizer._request('/api/simulation')))
    execute(capture)
    visualizer.finish()
    states[-1] = visualizer._request('/api/simulation')

    output = Path(__file__).parent / 'demos'
    images = output / case
    images.mkdir(parents=True, exist_ok=True)
    recorded = {}
    for pose in states[-1]['robot']['poses']:
        urls = []
        for frame in range(states[-1]['robot']['frameCount']):
            filename = f"pose-{pose['id']}-{frame}.png"
            (images / filename).write_bytes(server.robot_renderer.render(pose, frame))
            urls.append(f'./demos/{case}/{filename}')
        recorded[pose['id']] = urls
    for state in states:
        for pose in state['robot']['poses']:
            pose['recordedFrames'] = recorded[pose['id']]
    data = {'id': case, 'title': title, 'description': description, 'frames': states}
    (output / f'{case}.json').write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')
    print(f'Recorded {case}: {len(states)} actual stages and {len(recorded) * 16} MuJoCo frames.')


def main():
    with create_server() as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            record_case(server, 'quikr', 'QuIKR · reversible sector IK',
                        'Watch the bright cell move from prepared registers to computed yaw, then pitch. '
                        'The 3D yaw–pitch arm reaches (0, 1, 2). Frequencies come from 32 actual shots.')
            record_case(server, 'grover', 'Grover-based planar IK',
                        'Watch two valid joint configurations gain probability: 12.5% → 78.125% → 94.53125% '
                        'accepted probability. The planar arm reaches (1, 1).')
        finally:
            server.shutdown()
            thread.join(timeout=3)


if __name__ == '__main__':
    main()
