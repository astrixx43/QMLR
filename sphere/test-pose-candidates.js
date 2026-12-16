import test from 'node:test';
import assert from 'node:assert/strict';
import { poseCandidates, candidatePose } from './pose-candidates.js';

test('candidate threshold is strict, probabilities stay unconditional, and ties have deterministic order', () => {
  const state = { input: { numBits: 2 }, points: [
    { theta: Math.PI, phi: 0, probability: .3 },
    { theta: Math.PI / 2, phi: 0, probability: .3 },
    { theta: 0, phi: 0, probability: .01 },
    { theta: 0, phi: Math.PI, probability: .01001 },
  ], robot: { poses: [{}] } };
  const candidates = poseCandidates(state, {});
  assert.deepEqual(candidates.map(point => point.basisIndex), [1, 2, 8]);
  assert.deepEqual(candidates.map(point => point.probability), [.3, .3, .01001]);
});

test('generic candidates retain every angle and reject malformed vectors', () => {
  const values = [0, Math.PI / 2, Math.PI];
  const candidates = poseCandidates({ input: { numBits: 2, numJoints: 3 } }, { candidates: [
    { angles: values, probability: .2 }, { angles: [0, 0], probability: .3 },
    { angles: [0, 0, NaN], probability: .4 },
  ] });
  assert.equal(candidates.length, 1);
  assert.deepEqual(candidates[0].angles, values);
  assert.equal(candidates[0].basisIndex, 36);
  assert.notEqual(candidates[0].angles, values);
});

test('alternate recorded candidates cannot reuse the maximum’s static image', () => {
  const pose = { id: 3, model: 'planar_2r', basisIndex: 1, recordedFrames: ['maximum.png'], demo: 'grover' };
  const candidate = { angles: [Math.PI, Math.PI], probability: .12, basisIndex: 10 };
  const selected = candidatePose(pose, candidate, 1, 2);
  assert.equal(selected.recordedFrames, undefined);
  assert.equal(selected.id, 3);
  assert.equal(selected.demo, 'grover');
  assert.deepEqual(selected.angles, candidate.angles);
  assert.equal(selected.probability, .12);
});
