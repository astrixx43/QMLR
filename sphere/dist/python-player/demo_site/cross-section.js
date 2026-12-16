// A tube cross-section fixes phi (joint 2) and exposes theta (joint 1).
// It is a second view of the supplied distribution, never a measurement.
import { maximumProbability, probabilityOpacity } from './probability-style.js';
const TAU = 2 * Math.PI;
const EPSILON = 1e-6;

export function normalizeAngle(angle) {
  if (!Number.isFinite(angle)) throw new RangeError('Angles must be finite.');
  return ((angle % TAU) + TAU) % TAU;
}

export function wrapSlice(index, count) {
  if (!Number.isInteger(index) || !Number.isInteger(count) || count < 1) {
    throw new RangeError('Slice index and count must be integers with count > 0.');
  }
  return ((index % count) + count) % count;
}

const angularDistance = (a, b) => Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b)));

export function sectionAt({ numBits, phi, points = null, input = null }) {
  if (!Number.isInteger(numBits) || numBits < 1 || numBits > 6) {
    throw new RangeError('numBits must be an integer from 1 through 6.');
  }
  const count = 2 ** numBits;
  const spacing = TAU / count;
  const angle = normalizeAngle(phi);
  const index = wrapSlice(Math.round(angle / spacing), count);
  const onGrid = angularDistance(angle, index * spacing) <= EPSILON;
  let nodes;
  if (points === null) {
    nodes = onGrid ? Array.from({ length: count }, (_, thetaIndex) => ({
      theta: thetaIndex * spacing, phi: index * spacing,
    })) : [];
  } else {
    if (!Array.isArray(points)) throw new TypeError('points must be an array or null.');
    // The selected phi must genuinely match, including at the periodic seam.
    // Do not show neighboring states on an off-grid target reference slice.
    const seen = new Set();
    nodes = points.filter((point) => {
      if (!Number.isFinite(point.theta) || !Number.isFinite(point.phi)) return false;
      if (point.probability !== undefined && !(point.probability > 0)) return false;
      if (angularDistance(point.phi, angle) > EPSILON) return false;
      const key = normalizeAngle(point.theta).toFixed(6);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }).map((point) => ({ ...point, theta: normalizeAngle(point.theta), phi: normalizeAngle(point.phi) }));
  }
  const target = input && Number.isFinite(input.theta) && Number.isFinite(input.phi)
    ? { theta: normalizeAngle(input.theta), phi: normalizeAngle(input.phi) } : null;
  return {
    phi: angle, index, onGrid, points: nodes, target,
    targetOnSlice: target !== null && angularDistance(target.phi, angle) <= EPSILON,
  };
}

export function createCrossSection({
  canvas, slider, output, previousButton, nextButton, targetButton, note,
  onSliceChange = () => {}, tubeRadius = 0.4,
}) {
  const context = canvas.getContext('2d');
  if (!context) throw new Error('A 2D canvas is needed for the cross-section view.');
  let data = { numBits: 2, points: null, input: null, bitMode: true, volumeSites: [] };
  let phi = 0;
  let visible = false;
  let width = 300;
  let height = 280;
  const listeners = [];
  const listen = (element, type, listener, options) => {
    element.addEventListener(type, listener, options);
    listeners.push(() => element.removeEventListener(type, listener, options));
  };
  const angleText = (angle) => `${(angle * 180 / Math.PI).toFixed(1)}°`;

  const draw = () => {
    const section = sectionAt({ ...data, phi });
    const count = 2 ** data.numBits;
    slider.min = '0';
    slider.max = String(count - 1);
    slider.step = '1';
    slider.value = String(section.index);
    slider.setAttribute('aria-valuetext', `phi ${angleText(phi)}, ${phi.toFixed(4)} radians`);
    output.textContent = `φ = ${angleText(phi)} · ${phi.toFixed(4)} rad`;
    targetButton.disabled = section.target === null;
    const reference = section.target
      ? section.targetOnSlice
        ? 'Orange target is in this section.'
        : `Target is at φ = ${angleText(section.target.phi)}. Choose Target slice to view it.`
      : 'Choose a slice with the slider, arrows, or mouse wheel.';
    const detail = data.bitMode
      ? `${section.points.length} angle ${section.points.length === 1 ? 'pair' : 'pairs'} in this section.${section.onGrid ? '' : ' Target reference is between lattice slices.'}`
      : 'Tube disk through the volume lattice.';
    note.textContent = `${detail} ${reference}`;
    canvas.setAttribute('aria-label', `Torus tube cross-section at phi ${angleText(phi)}. ${detail} ${reference} Arrow keys or mouse wheel change the section.`);
    if (!visible) return;

    context.clearRect(0, 0, width, height);
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.max(35, Math.min(width - 112, height - 90) / 2);
    const pointAt = (theta) => [cx + radius * Math.cos(theta), cy - radius * Math.sin(theta)];
    context.strokeStyle = '#ddd5e9';
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(cx - radius, cy);
    context.lineTo(cx + radius, cy);
    context.moveTo(cx, cy - radius);
    context.lineTo(cx, cy + radius);
    context.stroke();
    context.beginPath();
    context.arc(cx, cy, radius, 0, TAU);
    context.fillStyle = '#eee8f666';
    context.fill();
    context.strokeStyle = '#a68cc8';
    context.lineWidth = 2;
    context.stroke();

    context.fillStyle = '#655773';
    context.font = '12px "Segoe UI", sans-serif';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    for (const [theta, label, offset] of [
      [0, 'θ = 0', [29, 0]], [Math.PI / 2, 'θ = π/2', [0, -19]],
      [Math.PI, 'θ = π', [-29, 0]], [3 * Math.PI / 2, 'θ = 3π/2', [0, 22]],
    ]) {
      const [x, y] = pointAt(theta);
      context.fillText(label, x + offset[0], y + offset[1]);
    }

    // Normalize over the whole distribution, so weak-only slices stay weak.
    const maximum = maximumProbability((data.points || []).filter((point) => Number.isFinite(point.probability)));
    const uniform = 1 / (count * count);
    if (data.bitMode) {
      for (const point of section.points) {
        const [x, y] = pointAt(point.theta);
        const weighted = Number.isFinite(point.probability);
        const boost = weighted && maximum > uniform + 1e-12
          ? Math.max(0, (point.probability - uniform) / (maximum - uniform)) : 0;
        // Match the main torus: unconditional weight, scaled against all slices.
        const green = [22, 135, 91];
        const gold = [255, 177, 43];
        context.fillStyle = `rgb(${green.map((channel, i) => Math.round(channel + (gold[i] - channel) * boost)).join(',')})`;
        context.globalAlpha = weighted ? probabilityOpacity(point.probability, maximum) : 1;
        context.beginPath();
        context.arc(x, y, weighted ? 5.5 : 4.5, 0, TAU);
        context.fill();
      }
    } else {
      context.fillStyle = '#16875b';
      for (const site of data.volumeSites || []) {
        context.beginPath();
        context.arc(cx + radius * site.u / tubeRadius, cy - radius * site.v / tubeRadius, 3, 0, TAU);
        context.fill();
      }
    }
    context.globalAlpha = 1;
    if (section.targetOnSlice) {
      const [x, y] = pointAt(section.target.theta);
      context.beginPath();
      context.arc(x, y, 8, 0, TAU);
      context.fillStyle = '#ff7518';
      context.fill();
      context.strokeStyle = '#fff';
      context.lineWidth = 2;
      context.stroke();
      context.fillStyle = '#a34b12';
      context.font = 'bold 12px "Segoe UI", sans-serif';
      // Keep the label inside the disk so it does not cover theta axis labels.
      context.fillText('Target', cx + (x - cx) * 0.66, cy + (y - cy) * 0.66);
    }
  };
  const chooseAngle = (angle) => {
    phi = normalizeAngle(angle);
    draw();
    onSliceChange(phi);
  };
  const move = (direction) => {
    const count = 2 ** data.numBits;
    const index = Math.round(phi * count / TAU);
    chooseAngle(wrapSlice(index + direction, count) * TAU / count);
  };
  listen(slider, 'input', () => chooseAngle(Number(slider.value) * TAU / (2 ** data.numBits)));
  listen(previousButton, 'click', () => move(-1));
  listen(nextButton, 'click', () => move(1));
  listen(targetButton, 'click', () => {
    if (data.input) chooseAngle(data.input.phi);
  });
  listen(canvas, 'wheel', (event) => {
    if (!visible || event.deltaY === 0) return;
    event.preventDefault();
    move(Math.sign(event.deltaY));
  }, { passive: false });
  listen(canvas, 'keydown', (event) => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'Home') chooseAngle(0);
    else if (event.key === 'End') chooseAngle(((2 ** data.numBits) - 1) * TAU / (2 ** data.numBits));
    else move(['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1);
  });
  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    width = rect.width || 300;
    height = rect.height || 280;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    draw();
  };
  return {
    update(next) {
      const oldBits = data.numBits;
      data = { ...data, ...next };
      if (data.numBits !== oldBits) {
        const count = 2 ** data.numBits;
        phi = wrapSlice(Math.round(phi * count / TAU), count) * TAU / count;
      }
      draw();
      onSliceChange(phi);
    },
    setVisible(next) {
      visible = Boolean(next);
      if (visible) resize();
    },
    resize,
    get angle() { return phi; },
    dispose() { listeners.forEach((remove) => remove()); },
  };
}
