import test from 'node:test';
import assert from 'node:assert/strict';
import { maximumProbability, probabilityOpacity } from './probability-style.js';

test('equal weights are fully opaque at preparation and any uniform stage', () => {
  for (const weight of [1 / 16, 1 / 4096, 0.1]) {
    const points = Array.from({ length: 4 }, () => ({ probability: weight }));
    const maximum = maximumProbability(points);
    assert.ok(points.every((point) => probabilityOpacity(point.probability, maximum) === 1));
  }
});

test('relative opacity is linear and strongest outcomes stay opaque', () => {
  const points = [{ probability: 0.1 }, { probability: 0.5 }, { probability: 0.4 }];
  const maximum = maximumProbability(points);
  assert.equal(maximum, 0.5);
  assert.deepEqual(points.map((point) => probabilityOpacity(point.probability, maximum)), [0.2, 1, 0.8]);
});

test('the default two-joint Grover distribution fades bad outcomes progressively', () => {
  const stages = [
    { good: 1 / 16, bad: 1 / 16, opacity: 1 },
    { good: 25 / 64, bad: 1 / 64, opacity: 1 / 25 },
    { good: 121 / 256, bad: 1 / 256, opacity: 1 / 121 },
  ];
  for (const { good, bad, opacity } of stages) {
    assert.equal(probabilityOpacity(good, good), 1);
    assert.equal(probabilityOpacity(bad, good), opacity);
  }
});

test('the maximum comes from all slices, not only the displayed slice', () => {
  const points = [
    { phi: 0, probability: 0.01 },
    { phi: Math.PI, probability: 0.5 },
  ];
  assert.equal(probabilityOpacity(points[0].probability, maximumProbability(points)), 0.02);
});

test('small nonzero weights remain transparent without an artificial visibility floor', () => {
  assert.equal(probabilityOpacity(1e-20, 1), 1e-20);
  assert.equal(probabilityOpacity(0, 1), 0);
  assert.equal(probabilityOpacity(1, 0.5), 1);
});

test('opacity is unchanged by a common probability normalization factor', () => {
  for (const scale of [0.01, 1, 100]) {
    assert.equal(probabilityOpacity(0.125 * scale, 0.5 * scale), 0.25);
  }
});

test('zero distributions and empty point sets have no weight', () => {
  assert.equal(maximumProbability([]), 0);
  assert.equal(maximumProbability([{ probability: 0 }, { probability: 0 }]), 0);
  assert.equal(probabilityOpacity(0, 0), 0);
});

test('invalid probabilities are rejected before constructing drawing attributes', () => {
  for (const value of [-1, NaN, Infinity, undefined, '0.5']) {
    assert.throws(() => probabilityOpacity(value, 1), RangeError);
    assert.throws(() => probabilityOpacity(1, value), RangeError);
    assert.throws(() => maximumProbability([{ probability: value }]), RangeError);
  }
  assert.throws(() => maximumProbability({ probability: 1 }), TypeError);
});
