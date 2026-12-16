import test from 'node:test';
import assert from 'node:assert/strict';
import { createRobotArm } from './robot-arm.js';

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(check) {
  const deadline = Date.now() + 4000;
  while (!check()) {
    if (Date.now() > deadline) throw new Error('Robot playback did not reach the expected state.');
    await sleep(5);
  }
}

function harness({ fetchDelay = 8 } = {}) {
  const previous = { document: globalThis.document, window: globalThis.window, fetch: globalThis.fetch };
  const labels = [];
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) {
      let text = '';
      const listeners = new Map();
      const attributes = new Map();
      elements.set(id, {
        hidden: false, checked: true, src: '', alt: '',
        style: {},
        parentElement: { getBoundingClientRect: () => ({left:0,top:0,width:1000,height:800}) },
        getBoundingClientRect: () => ({left:100,top:100,width:360,height:300}),
        getAttribute: (name) => attributes.get(name) ?? null,
        setAttribute: (name, value) => attributes.set(name, value),
        removeAttribute: (name) => attributes.delete(name),
        get textContent() { return text; },
        set textContent(value) { text = value; if (id === 'robot-arm-status') labels.push(value); },
        addEventListener(type, callback) { listeners.set(type, [...(listeners.get(type) ?? []), callback]); },
        removeEventListener(type, callback) { listeners.set(type, (listeners.get(type) ?? []).filter(item => item !== callback)); },
        dispatch(type, event) { for (const callback of listeners.get(type) ?? []) callback(event); },
        decode: async () => {},
      });
    }
    return elements.get(id);
  };
  element('robot-arm-retry').hidden = true;
  const requests = [];
  globalThis.document = { getElementById: element, querySelector: () => ({ classList: { toggle() {} } }) };
  globalThis.window = { matchMedia: () => ({ matches: false }) };
  globalThis.fetch = async (url, { signal }) => {
    const parameters = new URL(url, 'http://localhost').searchParams;
    const request = { url, signal, ...Object.fromEntries(parameters) };
    requests.push(request);
    await sleep(fetchDelay);
    if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
    return { ok: true, blob: async () => new Blob(['png']) };
  };
  const arm = createRobotArm();
  return {
    arm, element, requests, labels,
    close() { arm.dispose(); Object.assign(globalThis, previous); },
  };
}

function snapshot(sessionId, count = 3) {
  return {
    status: 'ready', sessionId, input: { numBits: 2, theta: 0, phi: Math.PI / 2 },
    robot: {
      frameCount: 2, durationMs: 0,
      poses: Array.from({ length: count }, (_, step) => ({
        sessionId, id: step + 1, step, totalSteps: count - 1, theta: 0,
        phi: step ? Math.PI / 2 : 0, weighted: true, probability: step ? 0.47 : 0.0625,
        tieCount: step ? 2 : 16, completed: step === count - 1,
      })),
    },
  };
}

test('one fast final snapshot plays every Grover step and completion does not replay it', async () => {
  const h = harness();
  try {
    const state = snapshot('fast');
    h.arm.update(state);
    await until(() => h.labels.includes('Grover step 2/2'));
    assert.deepEqual(h.requests.filter(r => r.frame === '1').map(r => r.id), ['1', '2', '3']);
    assert.ok(h.labels.some(text => text.startsWith('Preparation')));
    assert.match(h.element('robot-arm-ties').textContent, /2 poses tie/);
    const completedRequests = h.requests.length;
    h.arm.update(state);
    await sleep(170);
    assert.equal(h.requests.length, completedRequests);
  } finally { h.close(); }
});

test('hiding and reopening retains the active pose as well as queued steps', async () => {
  const h = harness();
  try {
    h.arm.update(snapshot('hidden'));
    await until(() => h.requests.length === 1);
    h.element('robot-arm-toggle').checked = false;
    h.element('robot-arm-toggle').dispatch('change');
    const hiddenCount = h.requests.length;
    await sleep(35);
    assert.equal(h.requests.length, hiddenCount);
    h.element('robot-arm-toggle').checked = true;
    h.element('robot-arm-toggle').dispatch('change');
    await until(() => h.labels.includes('Grover step 2/2'));
    for (const id of ['1', '2', '3']) {
      assert.ok(h.requests.some(r => r.id === id && r.frame === '1'));
    }
  } finally { h.close(); }
});

test('a new session aborts old queued frames and an empty distribution clears the view', async () => {
  const h = harness();
  try {
    h.arm.update(snapshot('old'));
    await until(() => h.requests.length === 1);
    h.arm.update(snapshot('new', 1));
    const boundary = h.requests.length;
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.ok(h.requests.slice(boundary).every(r => r.sessionId === 'new'));
    const empty = snapshot('new', 1);
    empty.robot.poses.push({ id: 2, sessionId: 'new', empty: true, step: 1, totalSteps: 1 });
    h.arm.update(empty);
    await until(() => h.element('robot-arm-placeholder').textContent.includes('No measurable pose'));
    assert.equal(h.element('robot-arm-image').hidden, true);
    assert.ok(!h.requests.some(r => r.sessionId === 'new' && r.id === '2'));
  } finally { h.close(); }
});

test('stopping playback aborts the active pose and leaves no queued frame requests', async () => {
  const h = harness();
  try {
    h.arm.update(snapshot('stopped'));
    await until(() => h.requests.length === 1);
    h.arm.hold('Simulation stopped.');
    const stoppedCount = h.requests.length;
    await sleep(200);
    assert.equal(h.requests.length, stoppedCount);
    assert.equal(h.element('robot-arm-status').textContent, 'Simulation stopped.');
  } finally { h.close(); }
});

test('sector playback identifies the yaw-pitch model and sampled frequency without Grover labels', async () => {
  const h = harness();
  try {
    const state = snapshot('sector', 1);
    state.input.robotModel = 'sector_yaw_pitch';
    Object.assign(state.robot.poses[0], {
      kind: 'sector', model: 'sector_yaw_pitch', probabilitySource: 'shot_frequency',
      step: 2, totalSteps: 2, stageLabel: 'Pitch sectors computed',
      theta: Math.PI / 2, phi: Math.PI / 2, probability: 1, tieCount: 1,
      targetPosition: [0, 1, 2],
    });
    h.arm.update(state);
    await until(() => h.labels.includes('Sector stage 2/2 · Pitch sectors computed'));
    assert.equal(h.element('robot-arm-heading').textContent, 'Most frequent pose');
    assert.match(h.element('robot-arm-probability').textContent, /100.00% sampled frequency/);
    assert.match(h.element('robot-arm-angles').textContent, /Yaw 90.0° · Pitch 90.0°/);
    assert.match(h.element('robot-arm-ties').textContent, /FK error/);
    assert.ok(!h.labels.some(label => label.includes('Grover')));
  } finally { h.close(); }
});

test('recorded demonstrations use their local MuJoCo frames instead of the live session', async () => {
  const h = harness();
  try {
    const state = snapshot('recorded', 1);
    state.robot.poses[0].recordedFrames = ['./demos/quikr/pose-1-0.png', './demos/quikr/pose-1-1.png'];
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.deepEqual(h.requests.map(request => request.url), state.robot.poses[0].recordedFrames);
    assert.ok(h.requests.every(request => !request.url.includes('/api/robot')));
  } finally { h.close(); }
});

test('video seeking displays a recorded MuJoCo frame and pose readout synchronously', () => {
  const h = harness();
  try {
    const state = snapshot('capture', 1);
    state.robot.poses[0].recordedFrames = ['./demos/grover/pose-1-0.png', './demos/grover/pose-1-1.png'];
    h.arm.setRecordedFrame(state, 1);
    assert.equal(h.element('robot-arm-image').src, './demos/grover/pose-1-1.png');
    assert.equal(h.element('robot-arm-image').hidden, false);
    assert.equal(h.element('robot-arm-status').textContent, 'Preparation · step 0/0');
    assert.match(h.element('robot-arm-probability').textContent, /6.25% probability/);
    assert.equal(h.requests.length, 0);
    assert.throws(() => h.arm.setRecordedFrame(state, -1), /Invalid recorded arm frame/);
  } finally { h.close(); }
});

function browsable(sessionId = 'browse') {
  const state = snapshot(sessionId, 1);
  Object.assign(state.robot.poses[0], { basisIndex: 0, probability: .5 });
  state.points = [
    { theta: 0, phi: 0, probability: .5 },
    { theta: Math.PI / 2, phi: 0, probability: .25 },
    { theta: Math.PI, phi: 0, probability: .02 },
    { theta: 3 * Math.PI / 2, phi: 0, probability: .01 },
  ];
  return state;
}

test('pose browsing includes strictly above one percent and supports wheel, keyboard, and endpoints', async () => {
  const h = harness();
  try {
    h.arm.update(browsable());
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.equal(h.element('robot-pose-position').textContent, '1 / 3 above 1%');
    assert.equal(h.element('robot-pose-previous').disabled, true);
    let prevented = 0;
    h.element('robot-arm-viewport').dispatch('wheel', { deltaY: 40, preventDefault() { prevented += 1; } });
    await until(() => h.requests.some(request => request.candidate === '1'));
    assert.equal(prevented, 1);
    assert.equal(h.element('robot-arm-probability').textContent, '25.00% probability');
    h.element('robot-pose-next').dispatch('click');
    assert.equal(h.element('robot-pose-position').textContent, '3 / 3 above 1%');
    assert.equal(h.element('robot-pose-next').disabled, true);
    h.element('robot-arm-viewport').dispatch('wheel', { deltaY: 40, preventDefault() { prevented += 1; } });
    assert.equal(prevented, 1, 'wheel at the last configuration can scroll normally');
    h.element('robot-arm-viewport').dispatch('keydown', { key: 'Home', preventDefault() {} });
    assert.equal(h.element('robot-pose-position').textContent, '1 / 3 above 1%');
    assert.equal(h.requests.at(-1).candidate, '0');
  } finally { h.close(); }
});

test('a new step aborts candidate loading and returns to that step’s automatic maximum', async () => {
  const h = harness();
  try {
    const state = browsable();
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    h.element('robot-pose-next').dispatch('click');
    const candidateRequest = h.requests.at(-1);
    const nextState = structuredClone(state);
    nextState.robot.poses.push({ ...nextState.robot.poses[0], id: 2, step: 1, totalSteps: 1,
      basisIndex: 2, theta: Math.PI, probability: .8,
      candidates: [{ angles: [Math.PI, 0], basisIndex: 2, probability: .8 }] });
    h.arm.update(nextState);
    assert.equal(candidateRequest.signal.aborted, true);
    await until(() => h.labels.includes('Grover step 1/1'));
    assert.equal(h.element('robot-arm-heading').textContent, 'Most likely pose');
    assert.equal(h.element('robot-arm-probability').textContent, '80.00% probability');
    assert.equal(h.element('robot-pose-position').textContent, '1 / 1 above 1%');
    assert.equal(h.requests.at(-1).candidate, undefined);
  } finally { h.close(); }
});

test('recorded runs browse alternate configurations through the trusted demo renderer', async () => {
  const h = harness();
  try {
    const state = browsable('recording-grover-1');
    state.robot.poses[0].recordedFrames = ['./demos/grover/pose-1-0.png', './demos/grover/pose-1-1.png'];
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    h.element('robot-pose-next').dispatch('click');
    assert.match(h.requests.at(-1).url, /^\/api\/robot\/demo-frame\?/);
    assert.equal(h.requests.at(-1).demo, 'grover');
    assert.equal(h.requests.at(-1).basisIndex, '1');
    assert.equal(h.requests.at(-1).step, '0');
    assert.equal(h.requests.at(-1).frame, '1');
  } finally { h.close(); }
});

test('hiding and reopening the pane resumes an interrupted candidate request', async () => {
  const h = harness();
  try {
    h.arm.update(browsable());
    await until(() => h.labels.includes('Preparation · step 0/0'));
    h.element('robot-pose-next').dispatch('click');
    const first = h.requests.at(-1);
    h.element('robot-arm-toggle').checked = false;
    h.element('robot-arm-toggle').dispatch('change');
    assert.equal(first.signal.aborted, true);
    h.element('robot-arm-toggle').checked = true;
    h.element('robot-arm-toggle').dispatch('change');
    await until(() => h.requests.filter(request => request.candidate === '1').length === 2
      && !h.element('robot-arm-image').hidden);
    assert.equal(h.element('robot-pose-position').textContent, '2 / 3 above 1%');
  } finally { h.close(); }
});

test('multi-joint Grover expands and restores the movable pose window with all angles intact', async () => {
  const h = harness();
  try {
    const state = snapshot('three', 1);
    Object.assign(state.input, { numJoints: 3, robotModel: 'planar_chain', solverModel: 'planar_unit' });
    Object.assign(state.robot.poses[0], { model: 'planar_chain', angles: [0, Math.PI / 2, Math.PI], numJoints: 3,
      candidates: [{ angles: [0, Math.PI / 2, Math.PI], probability: .2, basisIndex: 36 }] });
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), 'true');
    assert.match(h.element('robot-arm-angles').textContent, /q3 180.0°/);
    assert.match(h.element('robot-arm-model').textContent, /3 unit-length links/);
    h.arm.update({ status: 'waiting', input: null });
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), 'true');
    h.arm.update(snapshot('back-to-two', 1));
    await until(() => h.requests.some(request => request.sessionId === 'back-to-two' && request.frame === '1'));
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), null);
  } finally { h.close(); }
});

test('the default 3D preview uses a trusted frame without creating a probability claim or simulation', async () => {
  const h = harness();
  try {
    assert.equal(await h.arm.showDefault3D(), true);
    assert.deepEqual(h.requests.map(request => request.url), ['/api/robot/default-frame']);
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), 'true');
    assert.equal(h.element('robot-arm-heading').textContent, '3D robot arm');
    assert.equal(h.element('robot-arm-probability').textContent, 'Preview only');
    assert.equal(h.element('robot-arm-image').hidden, false);
    assert.equal(h.element('robot-pose-next').disabled, true);
  } finally { h.close(); }
});

test('a real simulation cancels the default preview so it cannot overwrite the solver pose', async () => {
  const h = harness();
  try {
    const preview = h.arm.showDefault3D();
    const first = h.requests[0];
    h.arm.update(snapshot('real-after-preview', 1));
    assert.equal(first.signal.aborted, true);
    assert.equal(await preview, false);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.equal(h.element('robot-arm-heading').textContent, 'Most likely pose');
    assert.equal(h.element('robot-arm-probability').textContent, '6.25% probability');
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), null);
  } finally { h.close(); }
});

test('choosing the planar torus cancels a pending spatial preview and restores the compact window', async () => {
  const h = harness();
  try {
    const preview = h.arm.showDefault3D();
    h.arm.showTorusView();
    assert.equal(h.requests[0].signal.aborted, true);
    assert.equal(await preview, false);
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), null);
    assert.equal(h.element('robot-arm-image').hidden, true);
    assert.match(h.element('robot-arm-placeholder').textContent, /planar simulation/);
  } finally { h.close(); }
});

test('a spatial two-joint simulation expands the arm view and labels yaw and pitch', async () => {
  const h = harness();
  try {
    const state = snapshot('spatial-two', 1);
    Object.assign(state.input, { numJoints: 2, robotDimension: 3, robotModel: 'spatial_chain' });
    Object.assign(state.robot.poses[0], { model: 'spatial_chain', angles: [0, Math.PI / 2] });
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    assert.equal(h.element('robot-arm-panel').getAttribute('data-expanded'), 'true');
    assert.equal(h.element('robot-arm-angles').textContent, 'Yaw 0.0° · Pitch 90.0°');
    assert.match(h.element('robot-arm-model').textContent, /2 unit-length links in 3D/);
  } finally { h.close(); }
});

test('dragging and zooming the 3D preview request new MuJoCo camera views', async () => {
  const h = harness();
  try {
    assert.equal(await h.arm.showDefault3D(), true);
    const viewport = h.element('robot-arm-viewport');
    viewport.dispatch('pointerdown', { pointerId: 7, button: 0, clientX: 100, clientY: 100, preventDefault() {} });
    viewport.dispatch('pointermove', { pointerId: 7, clientX: 180, clientY: 140, preventDefault() {} });
    viewport.dispatch('pointerup', { pointerId: 7 });
    await until(() => h.requests.some(request => request.cameraAzimuth === '40'));
    assert.equal(h.requests.at(-1).cameraElevation, '14');
    assert.equal(h.requests.at(-1).format, 'jpeg');
    assert.match(h.requests.at(-1).url, /^\/api\/robot\/default-frame\?/);
    viewport.dispatch('wheel', { deltaY: -100, preventDefault() {} });
    await until(() => h.requests.some(request => Number(request.cameraZoom) < 1));
    assert.equal(h.element('robot-arm-image').hidden, false);
  } finally { h.close(); }
});

test('the arm camera displays intermediate views while a drag is still moving', async () => {
  const h = harness({ fetchDelay: 35 });
  try {
    assert.equal(await h.arm.showDefault3D(), true);
    const viewport = h.element('robot-arm-viewport');
    const originalImage = h.element('robot-arm-image').src;
    viewport.dispatch('pointerdown', { pointerId: 5, button: 0, clientX: 100, clientY: 100, preventDefault() {} });
    for (let offset = 1; offset <= 20; offset += 1) {
      viewport.dispatch('pointermove', { pointerId: 5, clientX: 100 + offset * 5,
        clientY: 100, preventDefault() {} });
      await sleep(10);
    }
    assert.notEqual(h.element('robot-arm-image').src, originalImage);
    viewport.dispatch('pointerup', { pointerId: 5 });
    await until(() => h.requests.some(request => request.cameraAzimuth === '50'));
  } finally { h.close(); }
});

test('live multi-joint poses orbit independently of joint values and recorded frames use the demo route', async () => {
  const h = harness();
  try {
    const state = snapshot('orbit-three', 1);
    Object.assign(state.input, { numJoints: 3, robotModel: 'spatial_chain', robotDimension: 3 });
    Object.assign(state.robot.poses[0], { model: 'spatial_chain', angles: [.2, .3, .4] });
    h.arm.update(state);
    await until(() => h.labels.includes('Preparation · step 0/0'));
    const viewport = h.element('robot-arm-viewport');
    viewport.dispatch('pointerdown', { pointerId: 1, button: 0, clientX: 10, clientY: 20, preventDefault() {} });
    viewport.dispatch('pointermove', { pointerId: 1, clientX: 70, clientY: 20, preventDefault() {} });
    viewport.dispatch('pointerup', { pointerId: 1 });
    await until(() => h.requests.some(request => request.cameraAzimuth === '30'));
    assert.equal(h.requests.at(-1).sessionId, 'orbit-three');
    assert.equal(h.requests.at(-1).id, '1');
    const recording = snapshot('recording', 1);
    Object.assign(recording.robot.poses[0], { basisIndex: 4,
      recordedFrames: ['./demos/grover/pose-1-0.png', './demos/grover/pose-1-1.png'] });
    h.arm.update(recording);
    await until(() => h.labels.includes('Preparation · step 0/0') && h.requests.some(r => r.sessionId === 'recording' || r.demo === 'grover'));
    await until(() => h.requests.some(request => request.url.startsWith('/api/robot/demo-frame?')));
    const demoRequest = h.requests.find(request => request.url.startsWith('/api/robot/demo-frame?'));
    assert.equal(demoRequest.demo, 'grover');
    assert.equal(demoRequest.basisIndex, '4');
  } finally { h.close(); }
});
