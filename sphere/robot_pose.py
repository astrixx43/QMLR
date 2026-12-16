"""Select representative two-angle poses without altering the simulation.

Angles retain their simulator's joint coordinates. The planar model uses
theta for joint 1 and phi for relative joint 2; the sector model uses yaw and
pitch. Inputs have already passed the HTTP server's validation.
"""

from collections import deque
from copy import deepcopy
import math

BROWSE_PROBABILITY_THRESHOLD = 0.01


def point_angles(point):
    """Retain every joint coordinate; two-angle packets keep their old fields."""
    return list(point['angles']) if 'angles' in point else [point['theta'], point['phi']]


def basis_index(point, num_bits):
    count = 1 << num_bits
    return sum((round(angle * count / math.tau) % count) << (joint * num_bits)
               for joint, angle in enumerate(point_angles(point)))


def pose_candidates(points, num_bits):
    """All outcomes strictly above 1%, without postselection/renormalization."""
    if not points or any('probability' not in point for point in points):
        return []
    result = []
    for point in points:
        probability = point['probability']
        if probability <= BROWSE_PROBABILITY_THRESHOLD:
            continue
        angles = point_angles(point)
        selected = {'angles': angles, 'probability': probability, 'weighted': True,
                    'basisIndex': basis_index(point, num_bits),
                    'tieCount': sum(math.isclose(other['probability'], probability,
                                               rel_tol=1e-10, abs_tol=1e-15)
                                    for other in points)}
        if len(angles) == 2:
            selected.update(theta=angles[0], phi=angles[1])
        result.append(selected)
    return sorted(result, key=lambda pose: (-pose['probability'], pose['basisIndex']))


def candidate_pose(pose, index):
    """Resolve a stored candidate, never arbitrary angles from a URL."""
    selected = next((candidate for candidate in pose.get('candidates', [])
                     if candidate['basisIndex'] == index), None)
    if selected is None:
        return None
    result = {**deepcopy(pose), **deepcopy(selected)}
    result.pop('recordedFrames', None)
    result['candidateSelection'] = True
    if len(result['angles']) == 2:
        result['theta'], result['phi'] = result['angles']
    return result


def most_likely_pose(points, num_bits):
    """Return a deterministic maximum-probability joint configuration.

    A probability tie selects the lowest basis index, never the average of
    tied angles or the separate classical target. Legacy unweighted lists
    have no measured probabilities; their representative is labeled as such.
    """
    if not points:
        return None
    weighted_count = sum('probability' in point for point in points)
    if weighted_count not in (0, len(points)):
        return None
    weighted = weighted_count == len(points)
    if weighted:
        maximum = max(point['probability'] for point in points)
        if maximum <= 0:
            return None
        candidates = [point for point in points
                      if point['probability'] > 0 and math.isclose(
                          point['probability'], maximum,
                          rel_tol=1e-10, abs_tol=1e-15)]
    else:
        candidates = points

    selected = min(candidates, key=lambda point: basis_index(point, num_bits))
    angles = point_angles(selected)
    result = {
        'angles': angles,
        'probability': selected['probability'] if weighted else None,
        'tieCount': selected.get('tieCount', len(candidates)), 'basisIndex': basis_index(selected, num_bits),
        'weighted': weighted,
    }
    if len(angles) == 2:
        result.update(theta=angles[0], phi=angles[1])
    return result


class PoseHistory:
    """Keep small per-step pose records independently of browser poll speed.

    The owning SimulationState holds its lock while using this object. No
    rendering resources or quantum state are stored in the history.
    """

    def __init__(self, limit=4096):
        if type(limit) is not int or limit < 1:
            raise ValueError('Pose history limit must be a positive integer.')
        self._limit = limit
        self.reset()

    @property
    def dropped(self):
        return self._dropped

    def reset(self):
        self._entries = deque()
        self._next_id = 1
        self._dropped = 0
        self._last_angles = (0.0, 0.0)
        self._session_id = None

    def snapshot(self):
        """Return detached records so callers cannot change stored poses."""
        return deepcopy(list(self._entries))

    def append(self, points, num_bits, progress, initial_input, session_id):
        """Record one distribution and return a detached copy of its pose.

        A new Grover step is retained even when its most likely pose is
        unchanged. Reposting that same step merely to mark completion does
        not restart its animation. An empty record explicitly clears a view.
        """
        if self._session_id is not None and session_id != self._session_id:
            self.reset()
        self._session_id = session_id
        selected = most_likely_pose(points, num_bits)
        num_joints = initial_input.get('numJoints', 2)
        from_angles = list(self._last_angles) if len(self._last_angles) == num_joints else [0.0] * num_joints
        metadata = {
            'sessionId': session_id,
            'model': initial_input.get('robotModel', 'planar_2r'),
            'algorithm': initial_input.get('algorithm', 'grover'),
            'numJoints': num_joints,
            'candidates': pose_candidates(points, num_bits),
            'candidateThreshold': BROWSE_PROBABILITY_THRESHOLD,
            'step': progress['step'] if progress is not None else None,
            'totalSteps': progress['totalSteps'] if progress is not None else None,
            'completed': progress['completed'] if progress is not None else False,
        }
        if 'targetPosition' in initial_input:
            metadata['targetPosition'] = deepcopy(initial_input['targetPosition'])
        if 'probabilitySource' in initial_input:
            metadata['probabilitySource'] = initial_input['probabilitySource']
        for name in ('showTarget', 'encodedTargetPosition', 'reachabilityDistance', 'solverModel', 'previewOnly', 'robotDimension'):
            if name in initial_input:
                metadata[name] = deepcopy(initial_input[name])
        if progress is not None:
            for name in ('kind', 'stageLabel', 'retainedShots', 'shots', 'conditional'):
                if name in progress:
                    metadata[name] = progress[name]
        if selected is None:
            entry = {**metadata, 'empty': True}
        else:
            entry = {
                **metadata, **selected,
                'fromAngles': from_angles,
                'fromTheta': from_angles[0],
                'fromPhi': from_angles[1],
                'targetTheta': initial_input.get('theta', 0),
                'targetPhi': initial_input.get('phi', 0),
            }

        if self._entries and self._same_frame(self._entries[-1], entry):
            # Completion is monotonic if an identical final frame is retried.
            self._entries[-1]['completed'] |= entry['completed']
            return deepcopy(self._entries[-1])

        entry['id'] = self._next_id
        self._next_id += 1
        if len(self._entries) == self._limit:
            self._entries.popleft()
            self._dropped += 1
        self._entries.append(entry)
        if selected is not None:
            self._last_angles = tuple(selected['angles'])
        return deepcopy(entry)

    @staticmethod
    def _same_frame(previous, current):
        # Transition start angles are deliberately excluded: after the first
        # append, _last_angles already points at that same destination pose.
        fields = ('sessionId', 'step', 'totalSteps', 'empty', 'theta', 'phi',
                  'probability', 'tieCount', 'basisIndex', 'weighted',
                  'targetTheta', 'targetPhi', 'model', 'algorithm',
                  'probabilitySource', 'targetPosition', 'kind', 'stageLabel',
                  'retainedShots', 'shots', 'conditional')
        fields += ('showTarget', 'encodedTargetPosition', 'reachabilityDistance',
                   'angles', 'numJoints', 'candidates', 'solverModel', 'previewOnly', 'robotDimension')
        return all(previous.get(key) == current.get(key) for key in fields)
