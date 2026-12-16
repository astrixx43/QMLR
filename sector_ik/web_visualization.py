"""Stream actual sector-circuit checkpoints to the shared torus/MuJoCo page."""

from collections import Counter
import math

from robot_2d.web_visualization import WebVisualizer, VisualizationError
from .arm import reachability_distance


class SectorWebVisualizer(WebVisualizer):
    def __init__(self, fmt, target=None, selected_words=None, *,
                 server_url='http://127.0.0.1:12783/', delay=1.0, timeout=30.0):
        # Reuse session routing and manual playback, not the planar IK reference.
        super().__init__(fmt.angle_width, (1, 1), server_url=server_url, delay=delay, timeout=timeout)
        self.fmt = fmt
        self.target = tuple(target) if target is not None else None
        self.selected_words = selected_words
        if self.target is not None and selected_words is None:
            self.selected_words = tuple(fmt.encode(value) % (1 << fmt.width) for value in self.target)
        if self.target is None:
            self.initial_angles = (0.0, 0.0)
        else:
            x, y, z = self.target
            self.initial_angles = (math.atan2(y, x) % math.tau,
                                   math.atan2(z - 1, math.hypot(x, y) - 1) % math.tau)

    def initial_payload(self):
        payload = {
            **super().initial_payload(), 'algorithm': 'sector',
            'robotModel': 'sector_yaw_pitch', 'probabilitySource': 'shot_frequency',
            'showTarget': self.target is not None,
        }
        if self.target is not None:
            payload.update(targetPosition=list(self.target),
                           reachabilityDistance=reachability_distance(*self.target),
                           encodedTargetPosition=[self.fmt.decode(word) for word in self.selected_words])
        return payload

    def _accept_state(self, state):
        result = super()._accept_state(state)
        initial = state.get('input') or {}
        progress = state.get('progress')
        if (initial.get('algorithm') != 'sector' or initial.get('robotModel') != 'sector_yaw_pitch'
                or (progress is not None and progress.get('kind') != 'sector')):
            raise VisualizationError('Restart sphere/serve.py to enable sector-stage visualization and the yaw-pitch model.')
        return result

    def send_stage(self, step, samples, total_steps, label):
        rows = samples.conditioned(self.selected_words) if self.selected_words is not None else samples.counts
        retained = sum(rows.values())
        outcomes = Counter()
        for row, count in rows.items():
            outcomes[row[3:]] += count
        points = [
            {'theta': self.fmt.radians(yaw), 'phi': self.fmt.radians(pitch), 'probability': count / retained}
            for (yaw, pitch), count in sorted(outcomes.items())
        ] if retained else []
        progress = {
            'kind': 'sector', 'stageLabel': label, 'step': step, 'totalSteps': total_steps,
            'completed': False, 'successProbability': retained / samples.shots,
            'shots': samples.shots, 'retainedShots': retained,
            'conditional': self.selected_words is not None,
        }
        state = self._send({'sessionId': self.session_id, 'points': points, 'progress': progress})
        self.frames.append({'progress': progress, 'points': points})
        print(f'Web sector stage {step}/{total_steps}: {label}; {retained}/{samples.shots} shots')
        self._wait_for_continue(state)

    def report(self):
        return {**super().report(), 'algorithm': 'sector',
                'angle_mapping': {'theta': 'yaw', 'phi': 'pitch'},
                'probability_source': 'shot_frequency',
                'target_position': self.target}


def create_visualizer(args, fmt, chosen, words):
    if not args.visualize:
        return None
    visualizer = SectorWebVisualizer(fmt, chosen, words, server_url=args.visualization_url,
                                    delay=args.visualization_delay, timeout=args.visualization_timeout)
    visualizer.begin()
    return visualizer
