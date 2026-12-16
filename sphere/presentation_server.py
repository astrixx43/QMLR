"""Serve the QuIKR presentation and launch the two workspace simulations locally."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
import webbrowser

from serve import RobotRenderer, SimulationState, TorusHTTPServer, TorusRequestHandler


SPHERE = Path(__file__).resolve().parent
REPOSITORY = SPHERE.parent
REPORT = REPOSITORY / 'sector_ik' / 'report'
DECK = REPORT / 'quikr-presentation.html'
MIN_ANGLE_BITS = 1
MAX_ANGLE_BITS = 6
MAX_LOOKUP_JOINTS = 7
MAX_LOOKUP_REGISTER_BITS = 16
COORDINATE_MIN = -4
COORDINATE_MAX = 4 - 1 / 128

# Relative links in the deck also work when it is served at /presentation.
PUBLIC_FILES = {
    '/presentation': DECK,
    '/sector_ik/report/quikr-presentation.html': DECK,
    '/output/pdf/QcIKR.pdf': REPORT / 'output' / 'pdf' / 'QcIKR.pdf',
    '/sector_ik/report/output/pdf/QcIKR.pdf': REPORT / 'output' / 'pdf' / 'QcIKR.pdf',
    '/project_comparison.md': REPOSITORY / 'sector_ik' / 'project_comparison.md',
    '/sector_ik/project_comparison.md': REPOSITORY / 'sector_ik' / 'project_comparison.md',
    '/arm.py': REPOSITORY / 'sector_ik' / 'arm.py',
    '/circuit.py': REPOSITORY / 'sector_ik' / 'circuit.py',
    '/sectors.py': REPOSITORY / 'sector_ik' / 'sectors.py',
    **{
        '/' + name: REPOSITORY / name
        for name in (
            'robot_2d/README.md',
            'robot_2d/PRESENTATION_DEMOS.md',
            'robot_2d/ik_cartesian_2r.py',
            'robot_2d/inverse_kinematics.py',
            'robot_2d/output/presentation_case_1_qiskit/results.json',
            'robot_2d/output/two_joint_comparison/quantum_ik_report.md',
            'robot_3d/robot_models.py',
            'robot_3d/quantum_ik_3d.py',
            'robot_3d/robots/franka_panda.json',
            'robot_3d/README.md',
            'sector_ik/README.md',
            'sector_ik/sectors.py',
            'sector_ik/arm.py',
            'sector_ik/circuit.py',
            'sector_ik/report/main.tex',
        )
    },
}
FILE_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.pdf': 'application/pdf',
    '.md': 'text/plain; charset=utf-8',
    '.py': 'text/plain; charset=utf-8',
    '.tex': 'text/plain; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
}


class RunConflict(ValueError):
    """A new run would replace a live simulation."""


@dataclass(frozen=True)
class DemoParameters:
    implementation: str
    target: tuple[float, float, float]
    angle_bits: int
    pause_after_step: bool
    num_joints: int = 2
    geometry: str = 'planar'

    @classmethod
    def from_json(cls, payload):
        implementation = payload.get('implementation')
        if implementation not in ('lookup', 'quikr'):
            raise ValueError('Choose NG-QuIK or QuIKR.')
        coordinates = payload.get('target')
        if (not isinstance(coordinates, list) or len(coordinates) != 3
                or any(type(value) not in (int, float) or not math.isfinite(value)
                       for value in coordinates)):
            raise ValueError('Enter three finite numeric coordinates for x, y, and z.')
        x, y, z = map(float, coordinates)
        geometry = payload.get('geometry', 'spatial' if implementation == 'quikr' else 'planar')
        if geometry not in ('planar', 'spatial') or (implementation == 'quikr' and geometry != 'spatial'):
            raise ValueError('Choose a supported arm geometry.')
        num_joints = payload.get('numJoints', 2)
        if type(num_joints) is not int or not 2 <= num_joints <= MAX_LOOKUP_JOINTS:
            raise ValueError(f'Choose 2 through {MAX_LOOKUP_JOINTS} joints.')
        if implementation == 'quikr' and num_joints != 2:
            raise ValueError('QuIKR uses the two-joint yaw–pitch arm.')
        if implementation == 'lookup':
            if geometry == 'planar' and z != 0:
                raise ValueError('The planar lookup arm requires z = 0.')
            if math.hypot(x, y, z) > num_joints + 1e-12:
                raise ValueError(f'The {num_joints} unit links can reach distances up to {num_joints} from the base.')
        if implementation == 'quikr' and any(
                not COORDINATE_MIN <= value <= COORDINATE_MAX for value in (x, y, z)):
            raise ValueError(f'QuIKR coordinates must lie between {COORDINATE_MIN} and {COORDINATE_MAX}.')
        angle_bits = payload.get('angleBits')
        if type(angle_bits) is not int or not MIN_ANGLE_BITS <= angle_bits <= MAX_ANGLE_BITS:
            raise ValueError('Choose 1 through 6 angle bits per joint.')
        if implementation == 'lookup' and num_joints * angle_bits > MAX_LOOKUP_REGISTER_BITS:
            raise ValueError(f'The live lookup supports up to {MAX_LOOKUP_REGISTER_BITS} total angle bits.')
        pause = payload.get('pauseAfterStep', False)
        if type(pause) is not bool:
            raise ValueError('pauseAfterStep must be a boolean.')
        return cls(implementation, (x, y, z), angle_bits, pause, num_joints, geometry)

    def argv(self, python, visualization_url):
        # Fixed notation lets argparse accept negative fractions as option values.
        coordinate_args = [format(Decimal(str(value)), 'f') for value in self.target]
        python_args = [str(python), '-B', '-u', '-m']
        if self.implementation == 'lookup':
            return [*python_args, 'sphere.presentation_lookup', '--target', *coordinate_args,
                    '--geometry', self.geometry,
                    '--joints', str(self.num_joints), '--angle-bits', str(self.angle_bits),
                    '--max-configurations', str(2 ** MAX_LOOKUP_REGISTER_BITS),
                    '--visualization-url', visualization_url]
        return [*python_args, 'sector_ik', 'target', '--target', *coordinate_args,
                '--fraction-bits', '7', '--prefix-bits', str(self.angle_bits), '--shots', '256',
                '--visualize', '--visualization-url', visualization_url]


@dataclass
class DemoRun:
    id: str
    session_id: str
    parameters: DemoParameters
    log: Path
    process: subprocess.Popen
    state: str = 'running'
    message: str = 'Python simulation running.'
    progress: dict | None = None

    def public(self):
        return {
            'id': self.id,
            'sessionId': self.session_id,
            'implementation': self.parameters.implementation,
            'target': list(self.parameters.target),
            'angleBits': self.parameters.angle_bits,
            'numJoints': self.parameters.num_joints,
            'geometry': self.parameters.geometry,
            'state': self.state,
            'message': self.message,
            'progress': self.progress,
        }

    def failure_message(self):
        try:
            with self.log.open('rb') as source:
                source.seek(max(0, self.log.stat().st_size - 4000))
                lines = source.read().decode('utf-8', errors='replace').splitlines()
        except OSError:
            return 'Python did not finish the simulation. Check the local solver environment.'
        for line in reversed(lines):
            if line.strip():
                return line.strip()[:400]
        return 'Python did not finish the simulation. Check the local solver environment.'


class DemoCoordinator:
    """Keep one local child process and its torus session synchronized."""

    def __init__(self, simulation, python, visualization_url):
        self.simulation = simulation
        self.python = python
        self.visualization_url = visualization_url
        self.token = secrets.token_urlsafe(32)
        self.lock = Lock()
        self.logs = TemporaryDirectory(prefix='quikr-presentation-')
        self.runs = {}
        self.active = None
        self.closed = False

    def _observe(self, run):
        """Synchronize status and retain the last progress frame under lock."""
        if run is None or run.state != 'running':
            return
        snapshot = self.simulation.snapshot()
        matches = snapshot['sessionId'] == run.session_id
        if matches:
            run.progress = snapshot['progress']
            if snapshot['status'] == 'cancelled':
                self._stop(run)
                return
        exit_code = run.process.poll()
        if exit_code is None:
            return
        if exit_code == 0 and run.progress and run.progress['completed']:
            run.state, run.message = 'completed', 'Simulation complete.'
            return
        run.state, run.message = 'failed', run.failure_message()
        if matches:
            self.simulation.cancel(run.session_id)

    def _stop(self, run):
        """Mark a run cancelled and stop its child while the lock is held."""
        run.state, run.message = 'cancelled', 'Simulation stopped.'
        self.simulation.cancel(run.session_id)
        if run.process.poll() is None:
            try:
                run.process.terminate()
            except ProcessLookupError:
                pass

    def _wait(self, run):
        run.process.wait()
        with self.lock:
            self._observe(run)

    def start(self, parameters):
        with self.lock:
            self._observe(self.active)
            if self.closed:
                raise RunConflict('The presentation server is shutting down.')
            if self.active and self.active.process.poll() is None:
                raise RunConflict('A live demonstration is already running. Stop it or finish its playback first.')
            session = self.simulation.start(parameters.pause_after_step)
            session_id = session['sessionId']
            identifier = uuid4().hex
            log = Path(self.logs.name) / f'{identifier}.log'
            try:
                with log.open('wb') as output:
                    process = subprocess.Popen(
                        parameters.argv(self.python, self.visualization_url),
                        cwd=REPOSITORY, stdin=subprocess.DEVNULL, stdout=output,
                        stderr=subprocess.STDOUT, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                    )
            except OSError:
                self.simulation.cancel(session_id)
                raise
            run = self.active = DemoRun(identifier, session_id, parameters, log, process)
            self.runs[identifier] = run
            if len(self.runs) > 8:
                oldest = self.runs.pop(next(iter(self.runs)))
                oldest.log.unlink(missing_ok=True)
            Thread(target=self._wait, args=(run,), daemon=True, name='quikr-demo-wait').start()
            return run.public()

    def manual_start(self, start_existing):
        """Do not let the standalone viewer interrupt a presentation run."""
        with self.lock:
            self._observe(self.active)
            if self.active and self.active.process.poll() is None:
                raise RunConflict('The presentation has an active simulation.')
            start_existing()

    def status(self, identifier=None):
        with self.lock:
            run = self.active if identifier is None else self.runs.get(identifier)
            self._observe(run)
            return run.public() if run is not None else None

    def cancel(self, identifier):
        with self.lock:
            run = self.runs.get(identifier)
            if run is None:
                return None
            self._observe(run)
            if run.state == 'running':
                self._stop(run)
            return run.public()

    def close(self):
        with self.lock:
            self.closed = True
            active = self.active
            self._observe(active)
            if active and active.state == 'running':
                self._stop(active)
        if active and active.process.poll() is None:
            try:
                active.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                active.process.kill()
                active.process.wait()
        self.logs.cleanup()


class PresentationHandler(TorusRequestHandler):
    def parse_request(self):
        if not super().parse_request():
            return False
        authority = self.headers.get('Host')
        if authority not in (f'127.0.0.1:{self.server.server_port}',
                             f'localhost:{self.server.server_port}'):
            self.send_json(403, {'error': 'Open the local presentation address printed by the launcher.'})
            return False
        return True

    def end_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        super().end_headers()

    def do_GET(self):
        url = urlsplit(self.path)
        demos = self.server.demos
        if url.path == '/api/presentation/config':
            limits = {'minAngleBits': MIN_ANGLE_BITS, 'maxAngleBits': MAX_ANGLE_BITS}
            self.send_json(200, {
                'token': demos.token,
                'lookup': {**limits, 'tolerance': 0.10, 'maxJoints': MAX_LOOKUP_JOINTS,
                           'maxRegisterBits': MAX_LOOKUP_REGISTER_BITS},
                'quikr': {**limits, 'coordinateMin': COORDINATE_MIN, 'coordinateMax': COORDINATE_MAX},
                'run': demos.status(),
            })
        elif url.path == '/api/presentation/run':
            identifier = parse_qs(url.query).get('id', [None])[0]
            run = demos.status(identifier)
            if identifier is not None and run is None:
                self.send_json(404, {'error': 'The requested demonstration is no longer available.'})
            else:
                self.send_json(200, {'run': run})
        elif url.path in PUBLIC_FILES:
            self._send_public_file(PUBLIC_FILES[url.path])
        else:
            super().do_GET()

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if path in PUBLIC_FILES:
            self._send_public_file(PUBLIC_FILES[path], include_body=False)
        else:
            super().do_HEAD()

    def _send_public_file(self, file, include_body=True):
        try:
            body = file.read_bytes()
        except OSError:
            self.send_error(404, 'Presentation resource unavailable.')
            return
        self.send_response(200)
        self.send_header('Content-Type', FILE_TYPES[file.suffix])
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if include_body:
            self.wfile.write(body)

    def do_POST(self):
        path = urlsplit(self.path).path
        demos = self.server.demos
        if path == '/api/simulation/start':
            try:
                demos.manual_start(super().do_POST)
            except RunConflict as error:
                self.send_json(409, {'error': str(error)})
            return
        if path not in ('/api/presentation/run', '/api/presentation/cancel'):
            super().do_POST()
            return

        origin = 'http://' + self.headers['Host']
        if (self.headers.get('Origin') != origin
                or not secrets.compare_digest(self.headers.get('X-Presentation-Token', '').encode(),
                                              demos.token.encode())):
            self.send_json(403, {'error': 'Reload the presentation from the local launcher and try again.'})
            return
        if self.headers.get_content_type() != 'application/json':
            self.send_json(415, {'error': 'Use Content-Type: application/json.'})
            return
        body = self.read_body(required=True, limit=1024)
        if body is None:
            return
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError('Send a JSON object.')
            if path == '/api/presentation/cancel':
                identifier = payload.get('id')
                if not isinstance(identifier, str) or not identifier:
                    raise ValueError('Include the demonstration id to stop a run.')
                run = demos.cancel(identifier)
                if run is None:
                    self.send_json(404, {'error': 'The requested demonstration is no longer available.'})
                else:
                    self.send_json(200, {'run': run})
                return
            run = demos.start(DemoParameters.from_json(payload))
        except RunConflict as error:
            self.send_json(409, {'error': str(error)})
            return
        except (ValueError, OverflowError) as error:
            self.send_json(400, {'error': str(error)})
            return
        except OSError as error:
            self.send_json(503, {'error': f'Could not launch the local Python solver. {error}'})
            return
        self.send_json(202, {'run': run, 'viewerUrl': '/?presentationSession=' + run['sessionId']})


class PresentationHTTPServer(TorusHTTPServer):
    def server_close(self):
        try:
            self.demos.close()
        finally:
            super().server_close()


def create_server(port=0, solver_python=None):
    simulation = SimulationState()
    renderer = RobotRenderer()
    handler = partial(PresentationHandler, directory=str(SPHERE),
                      simulation=simulation, robot_renderer=renderer)
    server = PresentationHTTPServer(('127.0.0.1', port), handler)
    server.robot_renderer = renderer
    python = solver_python or getattr(sys, '_base_executable', sys.executable)
    server.demos = DemoCoordinator(simulation, python, f'http://127.0.0.1:{server.server_port}/')
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0, help='Port to use. Default chooses an available port.')
    parser.add_argument('--no-browser', action='store_true', help='Print the presentation URL without opening a browser.')
    parser.add_argument('--solver-python', type=Path, help='Optional Python executable with Qiskit and NumPy installed.')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535.')
    if not DECK.is_file():
        parser.error(f'Presentation file is missing: {DECK}')
    solver = args.solver_python
    if solver is not None:
        solver = solver.resolve()
        if not solver.is_file():
            parser.error('--solver-python must point to an installed Python executable.')
    with create_server(args.port, solver) as server:
        url = f'http://127.0.0.1:{server.server_port}/presentation'
        print(f'Presentation ready at {url}', flush=True)
        print('Keep this window open during the demonstrations. Press Ctrl+C to stop.', flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
