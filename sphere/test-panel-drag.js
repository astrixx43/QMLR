import test from 'node:test';
import assert from 'node:assert/strict';
import { makePanelMovable } from './panel-drag.js';

class Target {
  constructor() { this.listeners = new Map(); this.style = {}; this.attributes = new Map(); }
  addEventListener(type, callback) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type).add(callback);
  }
  removeEventListener(type, callback) { this.listeners.get(type)?.delete(callback); }
  dispatch(type, values = {}) {
    const event = { target: this, button: 0, pointerId: 1, preventDefault() { this.prevented = true; }, stopPropagation() {}, ...values };
    for (const callback of this.listeners.get(type) ?? []) callback(event);
    return event;
  }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  setAttribute(name, value) { this.attributes.set(name, value); }
  removeAttribute(name) { this.attributes.delete(name); }
  closest() { return null; }
}

function harness(saved = null, storageThrows = false) {
  const view = new Target();
  const entries = new Map(saved ? [['robot-arm-position', JSON.stringify(saved)]] : []);
  view.localStorage = {
    getItem(key) { if (storageThrows) throw new Error('blocked'); return entries.get(key) ?? null; },
    setItem(key, value) { if (storageThrows) throw new Error('blocked'); entries.set(key, value); },
    removeItem(key) { if (storageThrows) throw new Error('blocked'); entries.delete(key); },
  };
  const observers = [];
  view.ResizeObserver = class {
    constructor(callback) { this.callback = callback; this.disconnected = false; observers.push(this); }
    observe() {}
    disconnect() { this.disconnected = true; }
  };
  const container = { left: 30, top: 20, width: 1000, height: 700 };
  const dimensions = { width: 360, height: 250, hidden: false };
  const panel = new Target();
  panel.ownerDocument = { defaultView: view };
  panel.closest = () => ({ getBoundingClientRect: () => ({ ...container }) });
  panel.getBoundingClientRect = () => ({
    left: container.left + (Number.parseFloat(panel.style.left) || (panel.style.left === '0px' ? 0 : 620)),
    top: container.top + (Number.parseFloat(panel.style.top) || (panel.style.top === '0px' ? 0 : 390)),
    width: dimensions.hidden ? 0 : dimensions.width,
    height: dimensions.hidden ? 0 : dimensions.height,
  });
  const handle = new Target();
  handle.captured = new Set();
  handle.setPointerCapture = (id) => handle.captured.add(id);
  handle.hasPointerCapture = (id) => handle.captured.has(id);
  handle.releasePointerCapture = (id) => handle.captured.delete(id);
  const movable = makePanelMovable({ panel, handle });
  return { movable, panel, handle, view, entries, container, dimensions, observers };
}

test('drag preserves the pointer offset and clamps every panel edge inside the container', () => {
  const h = harness();
  try {
    h.handle.dispatch('pointerdown', { clientX: 670, clientY: 422 });
    assert.equal(h.panel.style.left, undefined, 'pointerdown alone must not jump the panel');
    h.view.dispatch('pointermove', { clientX: 700, clientY: 452 });
    assert.equal(h.panel.style.left, '640px');
    assert.equal(h.panel.style.top, '420px');
    h.view.dispatch('pointermove', { clientX: -100, clientY: 10000 });
    assert.equal(h.panel.style.left, '0px');
    assert.equal(h.panel.style.top, '450px');
    h.view.dispatch('pointerup');
    assert.equal(h.handle.captured.size, 0);
    assert.deepEqual(JSON.parse(h.entries.get('robot-arm-position')), { x: 0, y: 1 });
    const before = { ...h.panel.style };
    h.view.dispatch('pointermove', { clientX: 800, clientY: 600 });
    assert.deepEqual(h.panel.style, before, 'released pointer must stop moving the panel');
  } finally { h.movable.dispose(); }
});

test('saved relative position restores in a different viewport and later resizing keeps it reachable', () => {
  const h = harness({ x: 0.5, y: 0.25 });
  try {
    assert.equal(h.panel.style.left, '320px');
    assert.equal(h.panel.style.top, '112.5px');
    h.container.width = 500;
    h.container.height = 340;
    h.view.dispatch('resize');
    assert.equal(h.panel.style.left, '140px');
    assert.equal(h.panel.style.top, '90px');
    assert.deepEqual(JSON.parse(h.entries.get('robot-arm-position')), { x: 1, y: 1 });
  } finally { h.movable.dispose(); }
});

test('keyboard movement has normal and accelerated steps, and Home restores CSS placement', () => {
  const h = harness();
  try {
    assert.equal(h.handle.getAttribute('tabindex'), '0');
    assert.match(h.handle.getAttribute('aria-label'), /Move pose/);
    h.handle.dispatch('keydown', { key: 'ArrowLeft' });
    assert.equal(h.panel.style.left, '610px');
    h.handle.dispatch('keydown', { key: 'ArrowUp', shiftKey: true });
    assert.equal(h.panel.style.top, '360px');
    h.handle.dispatch('keydown', { key: 'Home' });
    assert.equal(h.panel.style.left, '');
    assert.equal(h.panel.style.top, '');
    assert.equal(h.entries.has('robot-arm-position'), false);
  } finally { h.movable.dispose(); }
});

test('close controls do not start a drag or consume their keyboard events', () => {
  const h = harness();
  try {
    const button = new Target();
    button.closest = () => button;
    const down = h.handle.dispatch('pointerdown', { clientX: 670, clientY: 422, target: button });
    const key = h.handle.dispatch('keydown', { key: 'ArrowLeft', target: button });
    h.view.dispatch('pointermove', { clientX: 900, clientY: 600 });
    assert.equal(h.panel.style.left, undefined);
    assert.equal(h.handle.captured.size, 0);
    assert.equal(down.prevented, undefined);
    assert.equal(key.prevented, undefined);
  } finally { h.movable.dispose(); }
});

test('blocked storage, pointer cancellation, and repeated cleanup leave no active inputs', () => {
  const h = harness(null, true);
  h.handle.dispatch('pointerdown', { clientX: 670, clientY: 422 });
  h.view.dispatch('pointermove', { clientX: 600, clientY: 350 });
  h.view.dispatch('pointercancel');
  assert.equal(h.handle.captured.size, 0);
  h.movable.reset();
  h.movable.dispose();
  h.movable.dispose();
  assert.equal(h.handle.getAttribute('tabindex'), null);
  assert.ok(h.observers.every(observer => observer.disconnected));
  for (const target of [h.view, h.handle]) {
    assert.ok([...target.listeners.values()].every(listeners => listeners.size === 0));
  }
  h.handle.dispatch('pointerdown', { clientX: 670, clientY: 422 });
  h.view.dispatch('pointermove', { clientX: 800, clientY: 600 });
  assert.equal(h.panel.style.left, '');
});

test('secondary pointers cannot hijack an active drag', () => {
  const h = harness();
  try {
    h.handle.dispatch('pointerdown', { clientX: 670, clientY: 422 });
    h.view.dispatch('pointermove', { pointerId: 2, clientX: 0, clientY: 0 });
    h.view.dispatch('pointerup', { pointerId: 2 });
    assert.equal(h.panel.style.left, undefined);
    assert.equal(h.handle.captured.size, 1);
    h.view.dispatch('pointermove', { clientX: 650, clientY: 412 });
    assert.equal(h.panel.style.left, '600px');
    assert.equal(h.panel.style.top, '380px');
  } finally { h.movable.dispose(); }
});
