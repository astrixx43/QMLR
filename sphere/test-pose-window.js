import test from 'node:test';
import assert from 'node:assert/strict';
import { makePoseWindowExpandable } from './pose-window.js';

function harness(reduced = false) {
  const listeners = new Map();
  const animations = [];
  const parent = { left: 0, top: 0, width: 1200, height: 800 };
  const header = { bottom: 240 };
  const branding = { bottom: 160 };
  const classes = new Map();
  const attributes = new Map();
  let suspended = 0, resumed = 0;
  const container = { getBoundingClientRect: () => parent, classList: { toggle(name, value) { classes.set(name, value); } } };
  const view = { addEventListener: (type, callback) => listeners.set(type, callback), removeEventListener: type => listeners.delete(type) };
  const panel = {
    style: { left: '100px', top: '200px', width: '420px', height: '320px', right: 'auto', bottom: 'auto' },
    ownerDocument: { defaultView: view, querySelector: selector => ['.header', '.header > div'].includes(selector) ? { getBoundingClientRect: () => selector === '.header' ? header : branding } : null },
    closest: () => container,
    setAttribute: (name, value) => attributes.set(name, value), removeAttribute: name => attributes.delete(name),
    getBoundingClientRect() { return { left: parseFloat(this.style.left), top: parseFloat(this.style.top), width: parseFloat(this.style.width), height: parseFloat(this.style.height) }; },
    animate(frames, options) {
      let resolve;
      const animation = { frames, options, cancelled: false, finished: new Promise(done => { resolve = done; }), cancel() { this.cancelled = true; }, finish() { resolve(); } };
      animations.push(animation); return animation;
    },
  };
  const expanding = makePoseWindowExpandable({ panel, reducedMotion: { matches: reduced },
    onSuspend() { suspended += 1; }, onResume() { resumed += 1; } });
  return { panel, parent, header, branding, animations, listeners, expanding, counts: () => ({ suspended, resumed }), attributes, classes };
}

test('expansion animates from the movable geometry and restores it before reattaching drag controls', async () => {
  const h = harness();
  const before = { ...h.panel.style };
  h.expanding.setExpanded(true);
  assert.equal(h.attributes.get('data-expanded'), 'true');
  assert.equal(h.panel.style.top, '172px');
  assert.equal(h.panel.style.width, '1152px');
  assert.equal(h.animations[0].options.duration, 520);
  assert.match(h.animations[0].frames[0].transform, /translate\(76px, 28px\) scale\(/);
  assert.deepEqual(h.counts(), { suspended: 1, resumed: 0 });
  h.expanding.setExpanded(false);
  assert.equal(h.animations[0].cancelled, true);
  for (const name of Object.keys(before)) assert.equal(h.panel.style[name], before[name]);
  assert.deepEqual(h.counts(), { suspended: 1, resumed: 0 });
  h.animations[1].finish();
  await Promise.resolve();
  assert.deepEqual(h.counts(), { suspended: 1, resumed: 1 });
  h.expanding.dispose();
});

test('unchanged layout observations preserve the maximize animation and resized screens stay inside bounds', () => {
  const h = harness();
  h.expanding.setExpanded(true);
  h.listeners.get('resize')();
  assert.equal(h.animations[0].cancelled, false);
  h.parent.width = 900; h.parent.height = 650; h.header.bottom = 200;
  h.listeners.get('resize')();
  assert.equal(h.animations[0].cancelled, true);
  assert.equal(h.panel.style.width, '852px');
  assert.equal(h.panel.style.top, '172px');
  assert.equal(h.panel.style.height, '454px');
  h.expanding.dispose();
});

test('rapid changes cannot restore drag controls during an expanded view and reduced motion is immediate', async () => {
  const h = harness();
  h.expanding.setExpanded(true);
  h.expanding.setExpanded(false);
  const stale = h.animations[1];
  h.expanding.setExpanded(true);
  stale.finish(); await Promise.resolve();
  assert.equal(h.counts().resumed, 0);
  h.expanding.dispose();
  const reduced = harness(true);
  reduced.expanding.setExpanded(true); reduced.expanding.setExpanded(false);
  assert.equal(reduced.animations.length, 0);
  assert.deepEqual(reduced.counts(), { suspended: 1, resumed: 1 });
  reduced.expanding.dispose();
});
