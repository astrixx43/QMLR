import test from 'node:test';
import assert from 'node:assert/strict';
import { initialVisualizerView, isSpatialInput, requiresArmView } from './visualizer-mode.js';

test('3D arm is the landing default and a planar torus remains an explicit option', () => {
  assert.equal(initialVisualizerView(), 'arm');
  assert.equal(initialVisualizerView('?view=torus'), 'torus');
  assert.equal(initialVisualizerView('?view=arm'), 'arm');
  assert.equal(initialVisualizerView('?demo=grover'), 'torus');
  assert.equal(initialVisualizerView('?demo=quikr'), 'arm');
  assert.equal(initialVisualizerView('?demo=both'), 'arm');
  assert.equal(initialVisualizerView('?demo=quikr&view=torus'), 'arm');
});

test('two-angle spatial, sector, and Panda runs can never be projected onto the planar torus', () => {
  for (const robotModel of ['spatial_chain', 'sector_yaw_pitch', 'franka_panda']) {
    assert.equal(isSpatialInput({ robotModel, numJoints: 2 }), true);
    assert.equal(requiresArmView({ robotModel, numJoints: 2 }), true);
  }
  assert.equal(requiresArmView({ robotDimension: 3, numJoints: 2 }), true);
  assert.equal(isSpatialInput({ model: 'spatial_chain' }), true);
});

test('legacy planar pairs retain the torus and larger planar chains retain the arm view', () => {
  assert.equal(requiresArmView({ theta: 0, phi: 0 }), false);
  assert.equal(requiresArmView({ robotModel: 'planar_2r', numJoints: 2 }), false);
  assert.equal(requiresArmView({ robotModel: 'planar_chain', numJoints: 2 }), false);
  assert.equal(isSpatialInput({ robotModel: 'planar_chain', numJoints: 3 }), false);
  assert.equal(requiresArmView({ robotModel: 'planar_chain', numJoints: 3 }), true);
});
