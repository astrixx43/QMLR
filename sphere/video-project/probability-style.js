// Probability opacity is relative to the strongest outcome in the complete
// distribution, not just the currently viewed tube slice. Equal weights are
// all opaque; there is no minimum-opacity floor for unlikely outcomes.
function requireWeight(value, name) {
  if (!Number.isFinite(value) || value < 0) {
    throw new RangeError(`${name} must be a finite nonnegative number.`);
  }
}

export function probabilityOpacity(probability, maximum) {
  requireWeight(probability, 'Probability');
  requireWeight(maximum, 'Maximum probability');
  return maximum > 0 ? Math.min(1, probability / maximum) : 0;
}

export function maximumProbability(points) {
  if (!Array.isArray(points)) throw new TypeError('Weighted points must be an array.');
  let maximum = 0;
  for (const point of points) {
    requireWeight(point?.probability, 'Point probability');
    maximum = Math.max(maximum, point.probability);
  }
  return maximum;
}
