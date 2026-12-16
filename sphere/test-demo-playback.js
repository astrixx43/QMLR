import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createDemoPlayback } from './demo-playback.js';

const recordings = Object.fromEntries(await Promise.all(['quikr', 'grover'].map(async name =>
  [name, JSON.parse(await readFile(new URL(`./demos/${name}.json`, import.meta.url), 'utf8'))])));
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(condition) {
  for (let i = 0; i < 100; i++) { if (condition()) return; await sleep(5); }
  throw new Error('Demonstration did not load.');
}

function harness(choice = 'quikr') {
  const old = { document: globalThis.document, window: globalThis.window, fetch: globalThis.fetch };
  const elements = new Map();
  const find = id => {
    if (!elements.has(id)) elements.set(id, { value: '', textContent: '', disabled: false,
      listeners: {}, addEventListener(type, callback) { this.listeners[type] = callback; },
      click() { this.listeners.click?.(); }, change() { this.listeners.change?.(); } });
    return elements.get(id);
  };
  const section = { setAttribute() {}, querySelector: selector => find(selector.slice(1)), remove() {} };
  globalThis.window = { location: { search: `?demo=${choice}` } };
  globalThis.document = { createElement: () => section, querySelector: () => ({ appendChild() {}, classList: { add() {} } }) };
  globalThis.fetch = async path => ({ ok: true, json: async () => structuredClone(recordings[path.includes('grover') ? 'grover' : 'quikr']) });
  const frames = [];
  const playback = createDemoPlayback({ onFrame: state => frames.push(state) });
  return { frames, find, playback, close() { playback.dispose(); Object.assign(globalThis, old); } };
}

test('recorded runs contain the actual distinct sector and Grover behavior', () => {
  assert.deepEqual(recordings.quikr.frames.map(s => s.points.map(p => [p.theta, p.phi])),
    [[[0, 0]], [[Math.PI / 2, 0]], [[Math.PI / 2, Math.PI / 2]]]);
  assert.deepEqual(recordings.grover.frames.map(s => s.progress.successProbability),
    [0.125, 0.78125, 0.9453125]);
  for (const recording of Object.values(recordings)) {
    assert.equal(recording.frames[0].input.numBits, 2);
    for (const state of recording.frames) assert.ok(Math.abs(state.points.reduce((sum, p) => sum + p.probability, 0) - 1) < 1e-12);
  }
});

test('Next and Replay feed real states in order and reset the arm playback session', async () => {
  const h = harness();
  try {
    await until(() => h.frames.length === 1);
    h.find('demo-next').click(); h.find('demo-next').click();
    assert.deepEqual(h.frames.map(s => s.progress.step), [0, 1, 2]);
    assert.ok(h.frames.every(s => s.robot.poses.length === 1));
    const firstSession = h.frames[0].sessionId;
    h.find('demo-restart').click();
    assert.equal(h.frames.at(-1).progress.step, 0);
    assert.notEqual(h.frames.at(-1).sessionId, firstSession);
    assert.equal(recordings.quikr.frames[0].sessionId.startsWith('recording-'), false);
  } finally { h.close(); }
});

test('switching methods changes the model, frequencies, and selected animation', async () => {
  const h = harness();
  try {
    await until(() => h.frames.length === 1);
    h.find('demo-method').value = 'grover'; h.find('demo-method').change();
    await until(() => h.frames.length === 2);
    assert.equal(h.frames.at(-1).robot.poses[0].model, 'planar_2r');
    assert.equal(h.frames.at(-1).points.length, 16);
    assert.ok(h.frames.at(-1).robot.poses[0].recordedFrames.every(url => url.startsWith('./demos/grover/')));
  } finally { h.close(); }
});

test('the combined tour shows all six stages in the recorded order and replays from the start', async () => {
  const h = harness('both');
  try {
    await until(() => h.frames.length === 1);
    for (let index = 1; index < 6; index += 1) h.find('demo-next').click();
    assert.deepEqual(h.frames.map(s => s.robot.poses[0].model),
      ['sector_yaw_pitch', 'sector_yaw_pitch', 'sector_yaw_pitch', 'planar_2r', 'planar_2r', 'planar_2r']);
    assert.deepEqual(h.frames.map(s => s.progress.step), [0, 1, 2, 0, 1, 2]);
    assert.notEqual(h.frames[2].sessionId, h.frames[3].sessionId);
    assert.equal(h.find('demo-next').disabled, true);
    assert.equal(h.find('demo-step').textContent, 'Tour 6 of 6 · Stage 3 of 3');
    h.find('demo-restart').click();
    assert.equal(h.frames.at(-1).robot.poses[0].model, 'sector_yaw_pitch');
    assert.equal(h.find('demo-next').disabled, false);
  } finally { h.close(); }
});

test('video capture can seek to each actual stage and rejects invalid stages', async () => {
  const h = harness('both&capture=1');
  try {
    await h.playback.ready;
    assert.equal(h.find('demo-play').textContent, 'Play');
    assert.equal(h.playback.states.length, 6);
    const selected = h.playback.seek(5);
    assert.equal(selected.progress.successProbability, 0.9453125);
    assert.equal(h.frames.at(-1), selected);
    assert.equal(selected.robot.poses.length, 1);
    assert.throws(() => h.playback.seek(-1), RangeError);
    assert.throws(() => h.playback.seek(6), RangeError);
  } finally { h.close(); }
});
