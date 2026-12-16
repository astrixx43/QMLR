import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeAngle, wrapSlice, sectionAt } from './cross-section.js';

const TAU = 2 * Math.PI;

test('slice scrolling closes both seams and validates counts', () => {
  assert.equal(wrapSlice(-1, 4), 3);
  assert.equal(wrapSlice(4, 4), 0);
  assert.equal(wrapSlice(9, 4), 1);
  assert.throws(() => wrapSlice(0, 0), RangeError);
  assert.throws(() => wrapSlice(0.5, 4), RangeError);
});

test('full two-bit section contains one joint-1 circle at fixed joint 2', () => {
  const section = sectionAt({ numBits: 2, phi: Math.PI / 2 });
  assert.equal(section.points.length, 4);
  assert.equal(section.index, 1);
  assert.equal(section.onGrid, true);
  assert.deepEqual(section.points.map((point) => point.theta), [0, Math.PI / 2, Math.PI, 3 * Math.PI / 2]);
  assert.ok(section.points.every((point) => point.phi === Math.PI / 2));
});

test('selected section retains unconditional weights and omits absent or zero outcomes', () => {
  const points = [
    { theta: 0, phi: 0, probability: 0.45 },
    { theta: Math.PI / 2, phi: 0, probability: 0.01 },
    { theta: Math.PI, phi: 0, probability: 0 },
    { theta: 0, phi: Math.PI, probability: 0.54 },
  ];
  const section = sectionAt({ numBits: 2, phi: 0, points });
  assert.equal(section.points.length, 2);
  assert.deepEqual(section.points.map((point) => point.probability), [0.45, 0.01]);
  assert.equal(sectionAt({ numBits: 2, phi: Math.PI / 2, points }).points.length, 0);
});

test('wrapped states and targets match a section across the periodic seam', () => {
  const section = sectionAt({
    numBits: 2, phi: -TAU,
    points: [{ theta: TAU, phi: TAU }, { theta: 0, phi: -TAU }],
    input: { theta: 3 * Math.PI / 2, phi: TAU },
  });
  assert.equal(section.points.length, 1);
  assert.equal(section.targetOnSlice, true);
  assert.equal(section.target.phi, 0);
  assert.equal(normalizeAngle(-Math.PI / 2), 3 * Math.PI / 2);
});

test('target survives an empty selected distribution without inventing outcomes', () => {
  const input = { theta: 0, phi: Math.PI / 2 };
  const onTarget = sectionAt({ numBits: 2, phi: Math.PI / 2, points: [], input });
  assert.equal(onTarget.points.length, 0);
  assert.equal(onTarget.targetOnSlice, true);
  const otherSlice = sectionAt({ numBits: 2, phi: Math.PI, points: [], input });
  assert.equal(otherSlice.targetOnSlice, false);
  assert.deepEqual(otherSlice.target, onTarget.target);
});

test('off-grid reference target has its exact section without a neighboring state', () => {
  const input = { theta: 0.2, phi: 0.3 };
  const section = sectionAt({ numBits: 2, phi: input.phi, input });
  assert.equal(section.onGrid, false);
  assert.equal(section.targetOnSlice, true);
  assert.equal(section.points.length, 0);
  assert.equal(section.target.phi, normalizeAngle(0.3));
  const nearby = sectionAt({ numBits: 2, phi: 0, input });
  assert.equal(nearby.targetOnSlice, false);
});

test('cross-section rejects invalid encodings and nonfinite angles', () => {
  assert.throws(() => sectionAt({ numBits: 0, phi: 0 }), RangeError);
  assert.throws(() => sectionAt({ numBits: 7, phi: 0 }), RangeError);
  assert.throws(() => sectionAt({ numBits: 2, phi: NaN }), RangeError);
  assert.throws(() => sectionAt({ numBits: 2, phi: 0, points: {} }), TypeError);
});
