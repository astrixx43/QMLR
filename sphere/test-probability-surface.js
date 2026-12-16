import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from './vendor/three.module.js';
import { buildProbabilityGrid, heatColor, probabilityAtAngles, createProbabilitySurface } from './probability-surface.js';

const TAU = 2 * Math.PI;
const radii = { majorRadius: 1.35, tubeRadius: 0.4 };

test('preparation is uniform and omitted outcomes in a supplied frame have zero probability', () => {
  const uniform = buildProbabilityGrid(2, null);
  assert.equal(uniform.count, 4);
  assert.ok(uniform.probabilities.every((probability) => probability === 1 / 16));
  assert.equal(uniform.maxProbability, 1 / 16);
  const sparse = buildProbabilityGrid(2, [{ theta: 0, phi: Math.PI / 2, probability: 0.6 }]);
  assert.equal(sparse.probabilities.filter((probability) => probability !== 0).length, 1);
  assert.equal(sparse.maxProbability, 0.6);
  assert.equal(buildProbabilityGrid(2, []).maxProbability, 0);
});

test('theta and phi do not transpose and unconditional probabilities are preserved', () => {
  const grid = buildProbabilityGrid(2, [
    { theta: Math.PI / 2, phi: 0, probability: 0.2 },
    { theta: 0, phi: Math.PI / 2, probability: 0.7 },
  ]);
  assert.equal(grid.probabilities[1], 0.2);
  assert.equal(grid.probabilities[4], 0.7);
  assert.equal(probabilityAtAngles(grid, Math.PI / 2, 0), 0.2);
  assert.equal(probabilityAtAngles(grid, 0, Math.PI / 2), 0.7);
  assert.equal(probabilityAtAngles(grid, Math.PI, Math.PI), 0);
});

test('periodic cells are centered on nodes and both angle seams wrap', () => {
  const grid = buildProbabilityGrid(2, [
    { theta: TAU, phi: -TAU, probability: 0.7 },
    { theta: -Math.PI / 2, phi: 3 * Math.PI / 2, probability: 0.3 },
  ]);
  assert.equal(probabilityAtAngles(grid, 0, 0), 0.7);
  assert.equal(probabilityAtAngles(grid, -0.1, TAU + 0.1), 0.7);
  assert.equal(probabilityAtAngles(grid, 7 * Math.PI / 4 + 0.01, 7 * Math.PI / 4 + 0.01), 0.7);
  assert.equal(probabilityAtAngles(grid, 7 * Math.PI / 4 - 0.01, 7 * Math.PI / 4 - 0.01), 0.3);
});

test('invalid grid points do not produce arbitrary or duplicate heatmap cells', () => {
  for (const bits of [0, 7, 1.5]) assert.throws(() => buildProbabilityGrid(bits, null), RangeError);
  for (const probability of [-0.1, NaN, Infinity, 1.1, undefined]) {
    assert.throws(() => buildProbabilityGrid(2, [{ theta: 0, phi: 0, probability }]), RangeError);
  }
  for (const theta of [NaN, Infinity, undefined, 0.3]) {
    assert.throws(() => buildProbabilityGrid(2, [{ theta, phi: 0, probability: 1 }]), RangeError);
  }
  assert.throws(() => buildProbabilityGrid(2, {}), TypeError);
  assert.throws(() => buildProbabilityGrid(2, [
    { theta: 0, phi: 0, probability: 0.5 },
    { theta: TAU, phi: TAU, probability: 0.5 },
  ]), RangeError);
});

test('the heat palette has explicit finite endpoints and a readable middle', () => {
  assert.deepEqual(heatColor(0), [32, 24, 76].map((channel) => channel / 255));
  assert.deepEqual(heatColor(1), [255, 229, 79].map((channel) => channel / 255));
  assert.deepEqual(heatColor(-1), heatColor(0));
  assert.deepEqual(heatColor(2), heatColor(1));
  assert.deepEqual(heatColor(1 / 3), [37, 105, 180].map((channel) => channel / 255));
  for (let index = 0; index <= 100; index++) {
    assert.ok(heatColor(index / 100).every((channel) => Number.isFinite(channel) && channel >= 0 && channel <= 1));
  }
  assert.throws(() => heatColor(NaN), RangeError);
});

test('surface texture maps phi to U and theta to V, without smoothing or mipmap artifacts', () => {
  const surface = createProbabilitySurface(radii);
  try {
    surface.update({ numBits: 2, points: [
      { theta: Math.PI / 2, phi: 0, probability: 0.2 },
      { theta: 0, phi: Math.PI / 2, probability: 0.8 },
    ], visible: true });
    const texture = surface.object.material.map;
    assert.equal(surface.object.visible, true);
    assert.equal(surface.maxProbability, 0.8);
    assert.equal(texture.image.width, 4);
    assert.equal(texture.image.height, 4);
    assert.equal(texture.magFilter, THREE.NearestFilter);
    assert.equal(texture.minFilter, THREE.NearestFilter);
    assert.equal(texture.generateMipmaps, false);
    assert.equal(texture.flipY, false);
    assert.equal(texture.wrapS, THREE.RepeatWrapping);
    assert.equal(texture.wrapT, THREE.RepeatWrapping);
    assert.equal(texture.offset.x, 1 / 8);
    assert.equal(texture.offset.y, 1 / 8);
    const pixel = (theta, phi) => Array.from(texture.image.data.slice(4 * (theta * 4 + phi), 4 * (theta * 4 + phi) + 3));
    assert.deepEqual(pixel(0, 1), heatColor(0.8).map((channel) => Math.round(channel * 255)));
    assert.deepEqual(pixel(1, 0), heatColor(0.2).map((channel) => Math.round(channel * 255)));
    assert.deepEqual(pixel(0, 0), heatColor(0).map((channel) => Math.round(channel * 255)));
    assert.equal(surface.object.material.toneMapped, false);
  } finally {
    surface.dispose();
  }
});

test('the same probability keeps its color when the step maximum changes', () => {
  const surface = createProbabilitySurface(radii);
  const pixel = () => Array.from(surface.object.material.map.image.data.slice(0, 3));
  try {
    surface.update({ numBits: 2, points: [
      { theta: 0, phi: 0, probability: 0.2 },
      { theta: Math.PI / 2, phi: 0, probability: 0.8 },
    ] });
    const original = pixel();
    surface.update({ numBits: 2, points: [
      { theta: 0, phi: 0, probability: 0.2 },
      { theta: Math.PI / 2, phi: 0, probability: 0.3 },
    ] });
    assert.deepEqual(pixel(), original);
    assert.deepEqual(pixel(), heatColor(0.2).map(channel => Math.round(channel * 255)));
    surface.update({ numBits: 2, points: [{ theta: 0, phi: 0, probability: 0.5 }] });
    assert.notDeepEqual(pixel(), heatColor(1).map(channel => Math.round(channel * 255)));
  } finally { surface.dispose(); }
});

test('frame updates reuse compatible textures and can change encoding without a WebGL context', () => {
  const surface = createProbabilitySurface(radii);
  try {
    surface.update({ numBits: 2, points: null });
    const original = surface.object.material.map;
    surface.update({ numBits: 2, points: [], visible: false });
    assert.equal(surface.object.material.map, original);
    assert.equal(surface.object.visible, false);
    assert.equal(surface.maxProbability, 0);
    surface.update({ numBits: 3, points: null });
    assert.notEqual(surface.object.material.map, original);
    assert.equal(surface.object.material.map.image.width, 8);
    assert.equal(surface.maxProbability, 1 / 64);
    assert.ok(surface.object.geometry.parameters.tube > radii.tubeRadius);
  } finally {
    surface.dispose();
  }
});

test('bad updates leave the current surface intact and disposal is safe to repeat', () => {
  const surface = createProbabilitySurface(radii);
  surface.update({ numBits: 2, points: null });
  const texture = surface.object.material.map;
  assert.throws(() => surface.update({ numBits: 2, points: [{ theta: 0, phi: 0 }] }), RangeError);
  assert.equal(surface.object.material.map, texture);
  assert.equal(surface.maxProbability, 1 / 16);
  surface.dispose();
  surface.dispose();
  assert.equal(surface.object.visible, false);
  assert.throws(() => surface.update({ numBits: 2, points: [] }), Error);
  assert.throws(() => createProbabilitySurface({ majorRadius: 0.4, tubeRadius: 0.4 }), RangeError);
});
