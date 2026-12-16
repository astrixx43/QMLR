// The torus axes are joint coordinates: phi goes around the major circle,
// theta goes around the tube. Each heatmap cell belongs to one discrete
// measurable pair; nearest-neighbor sampling never invents intermediate states.
import * as THREE from './vendor/three.module.js';

const TAU = 2 * Math.PI;
const GRID_TOLERANCE = 1e-6;

function countForBits(numBits) {
  if (!Number.isInteger(numBits) || numBits < 1 || numBits > 6) {
    throw new RangeError('numBits must be an integer from 1 through 6.');
  }
  return 2 ** numBits;
}

function normalizeAngle(angle) {
  if (!Number.isFinite(angle)) throw new RangeError('Heatmap angles must be finite radians.');
  return ((angle % TAU) + TAU) % TAU;
}

function nearestIndex(angle, count) {
  return Math.round(normalizeAngle(angle) * count / TAU) % count;
}

function latticeIndex(angle, count) {
  const index = nearestIndex(angle, count);
  const error = Math.abs(Math.atan2(Math.sin(angle - index * TAU / count), Math.cos(angle - index * TAU / count)));
  if (error > GRID_TOLERANCE) throw new RangeError('Heatmap points must lie on the active angle lattice.');
  return index;
}

export function buildProbabilityGrid(numBits, points) {
  const count = countForBits(numBits);
  // Logical indexing is phi-major: grid[phiIndex * count + thetaIndex].
  const probabilities = new Float64Array(count * count);
  if (points === null) {
    probabilities.fill(1 / probabilities.length);
  } else {
    if (!Array.isArray(points)) throw new TypeError('Heatmap points must be an array or null.');
    if (points.length > probabilities.length) throw new RangeError('The heatmap contains too many angle pairs.');
    const seen = new Set();
    for (const point of points) {
      if (!point || !Number.isFinite(point.probability) || point.probability < 0 || point.probability > 1) {
        throw new RangeError('Every heatmap point must include a finite probability in [0,1].');
      }
      const thetaIndex = latticeIndex(point.theta, count);
      const phiIndex = latticeIndex(point.phi, count);
      const index = phiIndex * count + thetaIndex;
      if (seen.has(index)) throw new RangeError('Heatmap angle pairs must be unique.');
      seen.add(index);
      probabilities[index] = point.probability;
    }
  }
  return {
    count,
    probabilities,
    maxProbability: probabilities.reduce((maximum, probability) => Math.max(maximum, probability), 0),
  };
}

// Palette stops are sRGB byte colors, matching an ordinary CSS legend:
// #20184c -> #2569b4 -> #1ac0b0 -> #ffe54f, at 0, 1/3, 2/3, 1.
const HEAT_COLORS = [[32, 24, 76], [37, 105, 180], [26, 192, 176], [255, 229, 79]];

export function heatColor(probability) {
  if (!Number.isFinite(probability)) throw new RangeError('Probability must be finite.');
  // A fixed absolute scale: colors never change meaning between Grover steps.
  const scaled = Math.max(0, Math.min(1, probability)) * (HEAT_COLORS.length - 1);
  const lower = Math.min(Math.floor(scaled), HEAT_COLORS.length - 2);
  const blend = scaled - lower;
  return HEAT_COLORS[lower].map((channel, index) => (
    channel + (HEAT_COLORS[lower + 1][index] - channel) * blend
  ) / 255);
}

export function probabilityAtAngles(grid, theta, phi) {
  const thetaIndex = nearestIndex(theta, grid.count);
  const phiIndex = nearestIndex(phi, grid.count);
  return grid.probabilities[phiIndex * grid.count + thetaIndex];
}

export function createProbabilitySurface({ majorRadius, tubeRadius }) {
  if (![majorRadius, tubeRadius].every(Number.isFinite) || !(majorRadius > tubeRadius && tubeRadius > 0)) {
    throw new RangeError('Use finite radii with majorRadius > tubeRadius > 0.');
  }
  const offset = Math.min(0.006, (majorRadius - tubeRadius) / 4);
  const geometry = new THREE.TorusGeometry(majorRadius, tubeRadius + offset, 64, 128);
  const material = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.88,
    side: THREE.DoubleSide,
    depthWrite: false,
    // The legend uses sRGB colors. Do not alter them with scene tone mapping.
    toneMapped: false,
    forceSinglePass: true,
  });
  const object = new THREE.Mesh(geometry, material);
  object.name = 'Joint-angle probability heatmap';
  object.renderOrder = 1.5;
  object.visible = false;
  let texture = null;
  let maximum = 0;
  let disposed = false;

  const update = ({ numBits, points, visible = true }) => {
    if (disposed) throw new Error('The probability surface has been disposed.');
    // Validate before changing the currently displayed distribution.
    const grid = buildProbabilityGrid(numBits, points);
    const { count, probabilities, maxProbability } = grid;
    if (texture === null || texture.image.width !== count) {
      texture?.dispose();
      texture = new THREE.DataTexture(new Uint8Array(count * count * 4), count, count, THREE.RGBAFormat);
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.minFilter = THREE.NearestFilter;
      texture.magFilter = THREE.NearestFilter;
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.RepeatWrapping;
      texture.flipY = false;
      texture.generateMipmaps = false;
      // THREE.TorusGeometry UVs are (phi / 2*pi, theta / 2*pi). Shift
      // by half a texel to center each discrete cell on its actual node.
      texture.offset.set(0.5 / count, 0.5 / count);
      material.map = texture;
      material.needsUpdate = true;
    }
    const bytes = texture.image.data;
    for (let thetaIndex = 0; thetaIndex < count; thetaIndex++) {
      for (let phiIndex = 0; phiIndex < count; phiIndex++) {
        const probability = probabilities[phiIndex * count + thetaIndex];
        const color = heatColor(probability);
        // Texture rows are theta, columns are phi: transpose logical storage.
        const texel = 4 * (thetaIndex * count + phiIndex);
        for (let channel = 0; channel < 3; channel++) bytes[texel + channel] = Math.round(color[channel] * 255);
        bytes[texel + 3] = 255;
      }
    }
    texture.needsUpdate = true;
    object.visible = Boolean(visible);
    maximum = maxProbability;
    return grid;
  };

  return {
    object,
    update,
    get maxProbability() { return maximum; },
    dispose() {
      if (disposed) return;
      disposed = true;
      object.visible = false;
      geometry.dispose();
      material.dispose();
      texture?.dispose();
    },
  };
}
