export const POSE_PROBABILITY_THRESHOLD = 0.01;

const configurationAngles = point => Array.isArray(point?.angles)
  ? point.angles.slice() : [point?.theta, point?.phi];

function basisIndex(angles, numBits) {
  const count = 2 ** numBits;
  let basis = 0n;
  let place = 1n;
  for (const angle of angles) {
    const index = ((Math.round(angle * count / (2 * Math.PI)) % count) + count) % count;
    basis += BigInt(index) * place;
    place *= BigInt(count);
  }
  return basis <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(basis) : basis.toString();
}

// Older recorded runs contain points but predate server-side candidate lists.
// Reconstruct their list without conditioning or renormalizing probabilities.
export function poseCandidates(state, pose) {
  const count = pose.numJoints ?? state.input?.numJoints ?? 2;
  const currentStage = (state.progress && pose.step === state.progress.step) || state.robot?.poses?.length === 1;
  const supplied = Array.isArray(pose.candidates) ? pose.candidates
    : currentStage ? state.points : [];
  if (!Array.isArray(supplied)) return [];
  const unique = new Map();
  for (const point of supplied) {
    if (!Number.isFinite(point?.probability) || point.probability <= POSE_PROBABILITY_THRESHOLD || point.probability > 1) continue;
    const angles = configurationAngles(point);
    if (angles.length !== count || !angles.every(Number.isFinite)) continue;
    const index = point.basisIndex ?? basisIndex(angles, state.input.numBits);
    if (!/^[0-9]+$/.test(String(index))) continue;
    const candidate = { ...point, angles, basisIndex: index, weighted: true };
    if (count === 2) [candidate.theta, candidate.phi] = angles;
    unique.set(String(index), candidate);
  }
  return [...unique.values()].sort((a, b) => b.probability - a.probability
    || (BigInt(a.basisIndex) < BigInt(b.basisIndex) ? -1 : BigInt(a.basisIndex) > BigInt(b.basisIndex) ? 1 : 0));
}

export function candidatePose(pose, candidate, index, count) {
  return {
    ...pose,
    angles: candidate.angles.slice(),
    theta: candidate.angles[0], phi: candidate.angles[1],
    probability: candidate.probability, basisIndex: candidate.basisIndex,
    weighted: true, browsed: true, browseIndex: index, browseCount: count,
    candidateBasisIndex: candidate.basisIndex,
    // Static movies exist only for the original representative. Other recorded
    // candidates are rendered by the trusted demo-frame server endpoint.
    recordedFrames: String(candidate.basisIndex) === String(pose.basisIndex)
      ? pose.recordedFrames : undefined,
    demo: pose.demo,
  };
}
