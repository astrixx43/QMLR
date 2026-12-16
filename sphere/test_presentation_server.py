"""Concurrent presentation launches keep their viewer sessions independent."""

from pathlib import Path
from threading import Event
from types import SimpleNamespace
import subprocess
import sys
import unittest
from unittest.mock import patch

from presentation_server import DemoCoordinator, DemoParameters
from serve import SimulationHub


class FakeProcess:
    def __init__(self):
        self.done = Event()
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15
        self.done.set()

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired('fake solver', timeout)
        return self.code


class PresentationConcurrencyTests(unittest.TestCase):
    def test_two_launches_receive_distinct_bound_sessions(self):
        calls = []
        def launch(*args, **kwargs):
            calls.append((args, kwargs))
            return FakeProcess()
        parameters = DemoParameters('lookup', (1, 1, 0), 2, False)
        log_root = Path(__file__).resolve().parents[1] / 'tmp'
        log_root.mkdir(exist_ok=True)
        fake_logs = SimpleNamespace(name=str(log_root), cleanup=lambda: None)
        with patch('presentation_server.TemporaryDirectory', return_value=fake_logs):
            coordinator = DemoCoordinator(SimulationHub(), Path(sys.executable), 'http://127.0.0.1:12345/')
        try:
            with patch('presentation_server.subprocess.Popen', side_effect=launch):
                first = coordinator.start(parameters)
                second = coordinator.start(parameters)
            self.assertNotEqual(first['sessionId'], second['sessionId'])
            self.assertEqual([call[1]['env']['QMLR_VISUALIZATION_SESSION_ID'] for call in calls],
                             [first['sessionId'], second['sessionId']])
            self.assertEqual(coordinator.status(first['id'])['state'], 'running')
            self.assertEqual(coordinator.status(second['id'])['state'], 'running')
            self.assertEqual(coordinator.cancel(first['id'])['state'], 'cancelled')
            self.assertEqual(coordinator.status(second['id'])['state'], 'running')
        finally:
            coordinator.close()
            for run in coordinator.runs.values():
                run.log.unlink(missing_ok=True)


if __name__ == '__main__':
    unittest.main()
