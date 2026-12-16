"""Optional HTTP bridge from a two-joint IK simulator to the torus webpage.

This module uses only the standard library. Constructing it does not measure
the quantum state: callbacks supply the simulator's angle marginal, not a
sample of successful shots. theta is joint 1; phi is relative joint 2. Both
are radians on the wire, regardless of Cartesian/polar position encoding.
"""
from __future__ import annotations

import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


class VisualizationError(ValueError):
    """A clear CLI error when an explicitly requested visualization fails."""


def reference_angles(target, supplied_degrees=None):
    """Choose an exact classical reference pose for the orange target marker.

    This pose only labels the desired endpoint on the two-angle torus. It is
    not used to mark states or select the quantum solution. The existing demo
    already uses a classical analytic 2R baseline and exhaustive FK lookup.
    """
    x, y = map(float, target)
    if supplied_degrees is not None:
        theta, phi = map(math.radians, supplied_degrees)
        if not all(map(math.isfinite, (theta, phi))):
            raise VisualizationError("Visualization angles must be finite degrees")
        position = (math.cos(theta) + math.cos(theta + phi),
                    math.sin(theta) + math.sin(theta + phi))
        if math.dist(position, (x, y)) > 1e-8:
            raise VisualizationError(
                f"Visualization angles produce {position}, not the requested target {(x, y)}")
    else:
        cosine = (x*x + y*y - 2) / 2
        if cosine > 1 + 1e-12 or cosine < -1 - 1e-12:
            raise VisualizationError("The visualization needs a reachable true target for two unit links")
        phi = math.acos(max(-1, min(1, cosine)))
        theta = (0.0 if math.hypot(x, y) < 1e-12 else
                 math.atan2(y, x) - math.atan2(math.sin(phi), 1 + math.cos(phi)))
    # Avoid displaying a tiny negative roundoff as an angle just below 2*pi.
    return tuple(0.0 if abs(angle) < 1e-12 else angle % math.tau for angle in (theta, phi))


class WebVisualizer:
    def __init__(self, angle_bits, target, *, server_url="http://127.0.0.1:12783/",
                 delay=1.0, timeout=30.0, initial_angles_degrees=None,
                 n_joints=2, robot_model=None, session_id=None):
        if type(angle_bits) is not int or not 1 <= angle_bits <= 6:
            raise VisualizationError("The webpage supports 1 through 6 bits per joint")
        if not math.isfinite(delay) or delay < 0:
            raise VisualizationError("Visualization delay must be finite and nonnegative")
        if not math.isfinite(timeout) or timeout <= 0:
            raise VisualizationError("Visualization timeout must be finite and positive")
        if type(n_joints) is not int or not 2 <= n_joints <= 16 or angle_bits * n_joints > 52:
            raise VisualizationError("The webpage supports 2 through 16 joints and at most 52 angle bits")
        self.angle_bits = angle_bits
        self.n_joints = n_joints
        self.target = tuple(map(float, target))
        if len(self.target) != 2 or not all(map(math.isfinite, self.target)):
            raise VisualizationError("The planar target must have two finite Cartesian coordinates")
        self.robot_model = robot_model or ('planar_2r' if n_joints == 2 else 'planar_chain')
        if self.robot_model not in ('planar_2r', 'franka_panda', 'planar_chain'):
            raise VisualizationError("Choose planar_2r, franka_panda, or planar_chain for planar IK visualization")
        if (self.robot_model == 'planar_2r' and n_joints != 2) or (self.robot_model == 'franka_panda' and n_joints > 7):
            raise VisualizationError("The selected visualization model does not support this joint count")
        if n_joints == 2:
            self.initial_angles = reference_angles(target, initial_angles_degrees)
        else:
            if initial_angles_degrees is not None:
                if len(initial_angles_degrees) != n_joints or not all(map(math.isfinite, initial_angles_degrees)):
                    raise VisualizationError("Supply one finite visualization angle per joint")
                self.initial_angles = tuple(math.radians(angle) % math.tau for angle in initial_angles_degrees)
            else:
                # The arm follows streamed quantum configurations; this is only
                # a starting preview, not an analytic N-link IK solution.
                self.initial_angles = (0.0,) * n_joints
        self.server_url = server_url.rstrip("/")
        self.delay, self.timeout = delay, timeout
        self.requested_session_id = session_id or os.environ.get('QMLR_VISUALIZATION_SESSION_ID')
        self.session_id = None
        self.frames = []
        self._last_sent = None
        self._playback = None
        self._manual_wait_seconds = 0.0

    def _request(self, path, payload=None, timeout=None):
        if payload is None and path == '/api/simulation' and self.session_id:
            path += '?sessionId=' + quote(self.session_id, safe='')
        data = None if payload is None else json.dumps(
            payload, allow_nan=False, separators=(",", ":")).encode("utf-8")
        request = Request(self.server_url + path, data=data,
                          headers={"Content-Type": "application/json"},
                          method="GET" if data is None else "POST")
        try:
            with urlopen(request, timeout=timeout or min(10.0, self.timeout)) as response:
                return json.load(response)
        except HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")
            raise VisualizationError(f"Web visualization rejected a request (HTTP {error.code}): "
                                     f"{details}. Restart sphere/serve.py if its API is outdated.") from error
        except (URLError, OSError, ValueError) as error:
            raise VisualizationError(f"Cannot communicate with {self.server_url}: {error}. "
                                     "Start sphere/serve.py and click Start Simulation.") from error

    def initial_payload(self):
        theta, phi = self.initial_angles[:2]
        payload = {"numBits": self.angle_bits, "theta": theta, "phi": phi}
        if self.n_joints != 2:
            preview = self.robot_model == 'franka_panda'
            payload.update(numJoints=self.n_joints, robotModel=self.robot_model,
                           algorithm='grover', solverModel='planar_unit',
                           angles=list(self.initial_angles), previewOnly=preview,
                           showTarget=not preview, targetPosition=[*self.target, 0.60],
                           probabilitySource='exact_probability')
        return payload

    def begin(self):
        """Join one waiting browser session without changing any other run."""
        print(f"Web visualization: waiting for Start Simulation at {self.server_url}/")
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise VisualizationError("Timed out waiting for the webpage. Click Start Simulation, "
                                         "then run again or increase --visualization-timeout.")
            waiting_path = ('/api/simulation?sessionId=' + quote(self.requested_session_id, safe='')
                            if self.requested_session_id else '/api/simulation')
            state = self._request(waiting_path, timeout=min(10.0, remaining))
            if state.get("status") == "waiting" and state.get("sessionId"):
                candidate = state['sessionId']
                try:
                    state = self._request('/api/simulation', {
                        'sessionId': candidate, **self.initial_payload(),
                    })
                except VisualizationError as error:
                    # Another producer may have claimed the same waiting
                    # page after our GET. Try the next waiting page.
                    if (not self.requested_session_id and isinstance(error.__cause__, HTTPError)
                            and error.__cause__.code == 409):
                        continue
                    raise
                self.session_id = candidate
                if state.get('sessionId') != candidate:
                    raise VisualizationError('The webpage session changed while sending initial data')
                self._accept_state(state)
                break
            time.sleep(min(0.25, remaining))
        theta, phi = self.initial_angles[:2]
        self._last_sent = time.monotonic()
        print(f"Initial data sent: NUM_BITS={self.angle_bits}, "
              f"THETA={math.degrees(theta):.2f} deg, PHI={math.degrees(phi):.2f} deg")

    def _accept_state(self, state):
        if state.get("sessionId") != self.session_id:
            raise VisualizationError("The webpage session changed during the simulation")
        if state.get("status") == "cancelled":
            raise VisualizationError("The webpage cancelled this simulation")
        if state.get("status") != "ready":
            raise VisualizationError("The webpage session is no longer ready for this simulation")
        playback = state.get("playback")
        if not isinstance(playback, dict):
            raise VisualizationError("Restart sphere/serve.py to enable webpage step controls")
        self._playback = dict(playback)
        return state

    def _wait_for_continue(self, state):
        """Block the simulator callback until this exact frame is released.

        Request timeouts still apply, but the human can study a step for as
        long as needed. No Grover evolution or measurement occurs here.
        """
        self._accept_state(state)
        if not self._playback.get("waitingForContinue"):
            return state
        start = time.monotonic()
        print(f"Web visualization paused at step {self._playback.get('pausedStep')}. "
              "Click Next step or Skip to end on the webpage.")
        try:
            while self._playback.get("waitingForContinue"):
                time.sleep(0.1)
                state = self._accept_state(self._request("/api/simulation"))
        finally:
            self._manual_wait_seconds += time.monotonic() - start
        return state

    def _send(self, payload):
        # Check controls while pacing, so Skip releases both human waits and
        # the remaining display delay. A single long sleep would miss it.
        state = self._wait_for_continue(self._accept_state(self._request("/api/simulation")))
        while (self._last_sent is not None and not self._playback.get("skipToEnd")
               and not self._playback.get("pauseAfterStep")):
            remaining = self.delay - (time.monotonic() - self._last_sent)
            if remaining <= 0:
                break
            time.sleep(min(0.1, remaining))
            state = self._wait_for_continue(self._accept_state(self._request("/api/simulation")))
        while True:
            try:
                state = self._accept_state(self._request("/api/simulation/points", payload))
                break
            except VisualizationError as error:
                # A Pause click can win the small race between the last GET
                # and this POST. Wait on that frame instead of ending the run.
                if not isinstance(error.__cause__, HTTPError) or error.__cause__.code != 409:
                    raise
                state = self._accept_state(self._request("/api/simulation"))
                if not self._playback.get("waitingForContinue"):
                    raise
                self._wait_for_continue(state)
        self._last_sent = time.monotonic()
        return state

    def send_step(self, step, probabilities, total_steps, success_probability):
        """Send every numerically nonzero angle pair, including bad outcomes."""
        if self.session_id is None:
            raise VisualizationError("Send initial visualization data before Grover steps")
        count = 1 << self.angle_bits
        probabilities = [float(value) for value in probabilities]
        if len(probabilities) != count ** self.n_joints:
            raise VisualizationError("The joint-angle probability vector has the wrong size")
        if any(not math.isfinite(value) or value < 0 for value in probabilities):
            raise VisualizationError("Angle probabilities must be finite and nonnegative")
        total = math.fsum(probabilities)
        if total <= 0:
            raise VisualizationError("Angle probabilities have zero total weight")
        normalized = [probability / total for probability in probabilities]
        indices = range(len(normalized))
        maximum_tie_count = None
        if self.n_joints != 2:
            # An N-angle distribution has no torus to draw. Send all browsable
            # configurations, plus its true maximum if every outcome is <=1%.
            # Their probabilities stay unconditional; never renormalize them.
            indices = [index for index, probability in enumerate(normalized) if probability > 0.01]
            if not indices:
                maximum_index = max(range(len(normalized)), key=normalized.__getitem__)
                maximum = normalized[maximum_index]
                indices = [maximum_index]
                maximum_tie_count = sum(math.isclose(probability, maximum, rel_tol=1e-10, abs_tol=1e-15)
                                        for probability in normalized)
        points = []
        for index in indices:
            probability = normalized[index]
            # Qiskit can leave ~1e-30 probabilities where ideal interference
            # gives zero. Only this numerical noise is omitted, not weak states.
            if probability <= 1e-15:
                continue
            angles = [((index >> (joint * self.angle_bits)) & (count - 1)) * math.tau / count
                      for joint in range(self.n_joints)]
            point = ({"theta": angles[0], "phi": angles[1]} if self.n_joints == 2
                     else {"angles": angles})
            points.append({**point, "probability": min(1.0, probability),
                           **({'tieCount': maximum_tie_count} if maximum_tie_count is not None else {})})
        frame = {"step": int(step), "totalSteps": int(total_steps), "completed": False,
                 "successProbability": min(1.0, max(0.0, float(success_probability)))}
        payload = {"sessionId": self.session_id, "points": points, "progress": frame}
        state = self._send(payload)
        self.frames.append({"progress": dict(frame), "points": points})
        print(f"Web Grover step {step}/{total_steps}: {len(points)} joint configurations; "
              f"accepted probability {100 * frame['successProbability']:.2f}%")
        self._wait_for_continue(state)

    def finish(self):
        """Retain the final distribution and explicitly tell the page it is done."""
        if self.frames:
            final = self.frames[-1]
            final["progress"]["completed"] = True
            self._send({"sessionId": self.session_id, **final})

    def report(self):
        return {"enabled": True, "server_url": self.server_url, "session_id": self.session_id,
                "angle_mapping": ({"theta": "joint 1", "phi": "relative joint 2"} if self.n_joints == 2
                                  else {f"angles[{joint}]": f"relative joint {joint + 1}" for joint in range(self.n_joints)}),
                "num_joints": self.n_joints, "robot_model": self.robot_model,
                "retained_probability_threshold": 0.01 if self.n_joints != 2 else None,
                "retained_probabilities_are_unconditional": True,
                "angle_units": "radians", "frames": self.frames,
                "probability_zero_tolerance": 1e-15,
                "playback": dict(self._playback) if self._playback is not None else None,
                "manual_wait_seconds": self._manual_wait_seconds}


def create_visualizer(args, *, angle_bits, target, n_joints=2):
    """CLI factory. A disabled option performs no HTTP requests."""
    if not args.visualize:
        return None
    visualizer = WebVisualizer(angle_bits, target, server_url=args.visualization_url,
                              delay=args.visualization_delay, timeout=args.visualization_timeout,
                              initial_angles_degrees=args.visualization_angles,
                              n_joints=n_joints,
                              robot_model=getattr(args, 'visualization_robot', None))
    visualizer.begin()
    return visualizer
