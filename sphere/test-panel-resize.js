import test from 'node:test';
import assert from 'node:assert/strict';
import { makePanelResizable } from './panel-resize.js';

class Target {
  style = {};
  attributes = new Map();
  listeners = new Map();
  addEventListener(type, callback) { this.listeners.set(type, callback); }
  removeEventListener(type) { this.listeners.delete(type); }
  setAttribute(name, value) { this.attributes.set(name, value); }
  removeAttribute(name) { this.attributes.delete(name); }
  dispatch(type, values = {}) {
    const event = { button: 0, pointerId: 1, preventDefault() {}, stopPropagation() {}, ...values };
    this.listeners.get(type)?.(event);
  }
}

function harness(saved) {
  const entries = new Map(saved ? [['robot-arm-size', JSON.stringify(saved)]] : []);
  const view = new Target();
  view.localStorage = { getItem: key => entries.get(key), setItem: (key, value) => entries.set(key, value), removeItem: key => entries.delete(key) };
  const parent = { left: 30, top: 20, width: 1000, height: 800 };
  const panel = new Target();
  panel.ownerDocument = { defaultView: view };
  panel.closest = () => ({ getBoundingClientRect: () => ({ ...parent }) });
  panel.getBoundingClientRect = () => ({
    left: parent.left + (parseFloat(panel.style.left) || 0),
    top: parent.top + (parseFloat(panel.style.top) || 0),
    width: parseFloat(panel.style.width) || 360,
    height: parseFloat(panel.style.height) || 400,
  });
  panel.style.left = '100px'; panel.style.top = '80px';
  const handle = new Target();
  const resize = makePanelResizable({ panel, handle });
  return { resize, panel, handle, view, parent, entries };
}

test('corner resizing keeps its origin and clamps to usable minimums and parent edges', () => {
  const h = harness();
  try {
    h.handle.dispatch('pointerdown', { clientX: 490, clientY: 500 });
    h.view.dispatch('pointermove', { clientX: 640, clientY: 600 });
    assert.equal(h.panel.style.left, '100px');
    assert.equal(h.panel.style.top, '80px');
    assert.equal(h.panel.style.width, '510px');
    assert.equal(h.panel.style.height, '500px');
    h.view.dispatch('pointermove', { clientX: -100, clientY: -100 });
    assert.equal(h.panel.style.width, '260px');
    assert.equal(h.panel.style.height, '260px');
    h.view.dispatch('pointermove', { clientX: 10000, clientY: 10000 });
    assert.equal(h.panel.style.width, '900px');
    assert.equal(h.panel.style.height, '720px');
    h.view.dispatch('pointerup');
    assert.deepEqual(JSON.parse(h.entries.get('robot-arm-size')), { width: 900, height: 720 });
  } finally { h.resize.dispose(); }
});

test('saved size is restored and a smaller viewport clamps both size and position', () => {
  const h = harness({ width: 600, height: 500 });
  try {
    assert.equal(h.panel.style.width, '600px');
    assert.equal(h.panel.style.height, '500px');
    h.parent.width = 450; h.parent.height = 350;
    h.view.dispatch('resize');
    assert.equal(h.panel.style.left, '0px');
    assert.equal(h.panel.style.top, '0px');
    assert.equal(h.panel.style.width, '450px');
    assert.equal(h.panel.style.height, '350px');
    h.parent.width = 1000; h.parent.height = 800;
    h.view.dispatch('resize');
    assert.equal(h.panel.style.width, '600px');
    assert.equal(h.panel.style.height, '500px');
  } finally { h.resize.dispose(); }
});

test('keyboard reset, secondary-pointer isolation, and cleanup keep controls independent', () => {
  const h = harness();
  h.handle.dispatch('keydown', { key: 'ArrowRight', shiftKey: true });
  assert.equal(h.panel.style.width, '390px');
  h.handle.dispatch('pointerdown', { clientX: 0, clientY: 0 });
  h.view.dispatch('pointermove', { pointerId: 2, clientX: 100, clientY: 100 });
  assert.equal(h.panel.style.width, '390px');
  h.view.dispatch('pointercancel');
  h.handle.dispatch('keydown', { key: 'Home' });
  assert.equal(h.panel.style.width, '');
  assert.equal(h.entries.has('robot-arm-size'), false);
  assert.equal(h.panel.attributes.has('data-resized'), false);
  h.resize.dispose(); h.resize.dispose();
  assert.equal(h.handle.listeners.size, 0);
  assert.equal(h.view.listeners.size, 0);
});
