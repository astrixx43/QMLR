// A triangular cross-section lattice swept into circles around the torus axis.
// This fills the tube's volume, rather than sampling just its outer surface.
const TWO_PI = 2 * Math.PI;

export function torusPoint(majorRadius, u, v, theta) {
  const radius = majorRadius + u;
  return { x: radius * Math.cos(theta), y: radius * Math.sin(theta), z: v };
}

// phi circles the torus axis; theta circles the tube around its centerline.
export function torusSurfacePoint({ majorRadius, tubeRadius, theta, phi }) {
  if (![majorRadius, tubeRadius].every(Number.isFinite) || !(majorRadius > tubeRadius && tubeRadius > 0)) {
    throw new RangeError('Use finite radii with majorRadius > tubeRadius > 0.');
  }
  if (![theta, phi].every(Number.isFinite)) {
    throw new RangeError('theta and phi must be finite numbers in radians.');
  }
  return torusPoint(majorRadius, tubeRadius * Math.cos(theta), tubeRadius * Math.sin(theta), phi);
}

export function buildTorusLattice({ majorRadius, tubeRadius, spacing, curveSegments = 8 }) {
  if (!(majorRadius > tubeRadius && tubeRadius > 0 && spacing > 0)) {
    throw new RangeError('Use a positive spacing and majorRadius > tubeRadius > 0.');
  }
  if (!Number.isInteger(curveSegments) || curveSegments < 2) {
    throw new RangeError('curveSegments must be an integer of at least 2.');
  }
  const sites = [];
  const sitesByKey = new Map();
  const nodes = [];
  const edges = [];
  const lineCoordinates = [];
  const extent = Math.ceil(2 * tubeRadius / spacing);

  for (let row = -extent; row <= extent; row++) {
    for (let column = -extent; column <= extent; column++) {
      const u = spacing * (column + row / 2);
      const v = spacing * Math.sqrt(3) / 2 * row;
      if (u * u + v * v > tubeRadius * tubeRadius + 1e-12) continue;
      // Each ring gets its own count so physical spacing stays consistent.
      const count = Math.max(3, Math.round(TWO_PI * (majorRadius + u) / spacing));
      const site = { column, row, u, v, count, start: nodes.length };
      sites.push(site);
      sitesByKey.set(`${column},${row}`, site);
      for (let step = 0; step < count; step++) {
        const theta = TWO_PI * step / count;
        nodes.push({ ...torusPoint(majorRadius, u, v, theta), u, v, theta });
      }
    }
  }

  const seenEdges = new Set();
  const addEdge = (from, to, kind) => {
    const key = `${Math.min(from, to)},${Math.max(from, to)}`;
    if (seenEdges.has(key)) return;
    seenEdges.add(key);
    edges.push({ from, to, kind });
    const a = nodes[from];
    const b = nodes[to];
    const thetaDelta = Math.atan2(Math.sin(b.theta - a.theta), Math.cos(b.theta - a.theta));
    let previous = a;
    for (let step = 1; step <= curveSegments; step++) {
      const t = step / curveSegments;
      // The tube disk is convex, so interpolating u/v stays inside it.
      const point = step === curveSegments ? b : torusPoint(
        majorRadius, a.u + (b.u - a.u) * t,
        a.v + (b.v - a.v) * t, a.theta + thetaDelta * t,
      );
      lineCoordinates.push(previous.x, previous.y, previous.z, point.x, point.y, point.z);
      previous = point;
    }
  };
  const joinSites = (a, b) => {
    // Match nearest angles in both directions when neighboring counts differ.
    for (let step = 0; step < a.count; step++) {
      const neighbor = Math.round(step * b.count / a.count) % b.count;
      addEdge(a.start + step, b.start + neighbor, 'cross-section');
    }
    for (let step = 0; step < b.count; step++) {
      const neighbor = Math.round(step * a.count / b.count) % a.count;
      addEdge(b.start + step, a.start + neighbor, 'cross-section');
    }
  };
  for (const site of sites) {
    for (let step = 0; step < site.count; step++) {
      addEdge(site.start + step, site.start + (step + 1) % site.count, 'ring');
    }
    for (const [dc, dr] of [[1, 0], [0, 1], [1, -1]]) {
      const neighbor = sitesByKey.get(`${site.column + dc},${site.row + dr}`);
      if (neighbor) joinSites(site, neighbor);
    }
  }
  return {
    sites, nodes, edges,
    dotPositions: new Float32Array(nodes.flatMap(({ x, y, z }) => [x, y, z])),
    linePositions: new Float32Array(lineCoordinates),
    arcSpacing: sites.map(({ u, count }) => TWO_PI * (majorRadius + u) / count),
  };
}


export function buildTorusGraph({ majorRadius, tubeRadius, numBits = 2, curveSegments = 8 }) {
  if (!(majorRadius > tubeRadius && tubeRadius > 0)) {
    throw new RangeError('Use majorRadius > tubeRadius > 0.');
  }
  if (!Number.isInteger(numBits) || numBits < 1 || numBits > 6) {
    throw new RangeError('numBits must be an integer from 1 to 6.');
  }
  if (!Number.isInteger(curveSegments) || curveSegments < 2) {
    throw new RangeError('curveSegments must be an integer of at least 2.');
  }

  const nodes = [];
  const edges = [];
  const lineCoordinates = [];
  const centerLineCoordinates = [];
  const connectionCoordinates = [];
  const count = 2 ** numBits;
  const spacing = TWO_PI / count;
  const centerIndices = [];
  const slices = [];

  for (let phiIndex = 0; phiIndex < count; phiIndex++) {
    const phi = phiIndex * spacing;
    // First dot: the center of this tube cross-section, on the middle circle.
    centerIndices.push(nodes.length);
    nodes.push({ ...torusPoint(majorRadius, 0, 0, phi), u: 0, v: 0, phi, kind: 'center' });
    const slice = [];
    for (let thetaIndex = 0; thetaIndex < count; thetaIndex++) {
      const theta = thetaIndex * spacing;
      const u = tubeRadius * Math.cos(theta);
      const v = tubeRadius * Math.sin(theta);
      slice.push(nodes.length);
      nodes.push({ ...torusPoint(majorRadius, u, v, phi), u, v, phi, theta, kind: 'surrounding' });
    }
    slices.push(slice);
  }

  const addCurve = (from, to, kind) => {
    const a = nodes[from];
    const b = nodes[to];
    const circular = kind !== 'spoke';
    const segments = circular ? Math.max(curveSegments, Math.ceil(spacing / (Math.PI / 64))) : curveSegments;
    edges.push({ from, to, kind, segments });
    let previous = a;
    for (let step = 1; step <= segments; step++) {
      const t = step / segments;
      let point;
      if (step === segments) {
        point = b;
      } else if (kind === 'minor-ring') {
        // Walk around the tube circle centered at the first dot.
        const theta = a.theta + spacing * t;
        point = torusPoint(majorRadius, tubeRadius * Math.cos(theta), tubeRadius * Math.sin(theta), a.phi);
      } else if (kind === 'spoke') {
        point = torusPoint(majorRadius, b.u * t, b.v * t, a.phi);
      } else {
        // The middle circle and matching surrounding dots follow major arcs.
        point = torusPoint(majorRadius, a.u, a.v, a.phi + spacing * t);
      }
      lineCoordinates.push(previous.x, previous.y, previous.z, point.x, point.y, point.z);
      const target = kind === 'centerline' ? centerLineCoordinates : connectionCoordinates;
      target.push(previous.x, previous.y, previous.z, point.x, point.y, point.z);
      previous = point;
    }
  };
  for (let phiIndex = 0; phiIndex < count; phiIndex++) {
    const slice = slices[phiIndex];
    const nextSlice = slices[(phiIndex + 1) % count];
    addCurve(centerIndices[phiIndex], centerIndices[(phiIndex + 1) % count], 'centerline');
    for (let thetaIndex = 0; thetaIndex < count; thetaIndex++) {
      // Positive steps close both angular seams, including two semicircles at N=2.
      addCurve(slice[thetaIndex], nextSlice[thetaIndex], 'major-ring');
      addCurve(slice[thetaIndex], slice[(thetaIndex + 1) % count], 'minor-ring');
      addCurve(centerIndices[phiIndex], slice[thetaIndex], 'spoke');
    }
  }
  const positionsFor = (indices) => new Float32Array(indices.flatMap((index) => {
    const { x, y, z } = nodes[index];
    return [x, y, z];
  }));
  return {
    nodes, edges, centerIndices, slices, numBits, angularSpacing: spacing,
    dotPositions: new Float32Array(nodes.flatMap(({ x, y, z }) => [x, y, z])),
    centerDotPositions: positionsFor(centerIndices),
    surroundingDotPositions: positionsFor(slices.flat()),
    linePositions: new Float32Array(lineCoordinates),
    centerLinePositions: new Float32Array(centerLineCoordinates),
    connectionLinePositions: new Float32Array(connectionCoordinates),
  };
}

// Retain surface lattice nodes addressed by their angular coordinates. Angles
// may wrap around either seam, but must actually match this graph's grid.
export function selectTorusGraphPoints(graph, points) {
  if (!Array.isArray(points)) throw new TypeError('points must be an array of {theta, phi} pairs.');
  const count = 2 ** graph.numBits;
  const spacing = graph.angularSpacing;
  const indexFor = (angle, name) => {
    if (!Number.isFinite(angle)) throw new RangeError(`${name} must be a finite number in radians.`);
    const wrapped = ((angle % TWO_PI) + TWO_PI) % TWO_PI;
    const index = Math.round(wrapped / spacing) % count;
    const difference = Math.atan2(Math.sin(wrapped - index * spacing), Math.cos(wrapped - index * spacing));
    if (Math.abs(difference) > 1e-6) throw new RangeError(`${name} must lie on the ${graph.numBits}-bit lattice.`);
    return index;
  };
  const selected = new Set();
  for (const point of points) {
    if (!point || typeof point !== 'object' || Array.isArray(point)) {
      throw new TypeError('Each point must contain theta and phi.');
    }
    const thetaIndex = indexFor(point.theta, 'theta');
    const phiIndex = indexFor(point.phi, 'phi');
    selected.add(graph.slices[phiIndex][thetaIndex]);
  }

  const nodeIndices = [...selected];
  const nodes = nodeIndices.map((index) => graph.nodes[index]);
  const edges = [];
  const lineCoordinates = [];
  let offset = 0;
  for (const edge of graph.edges) {
    const end = offset + edge.segments * 6;
    // Preserve only connections whose two endpoints survived, including the
    // original sampled torus arcs rather than drawing straight new chords.
    if (selected.has(edge.from) && selected.has(edge.to)) {
      edges.push(edge);
      for (let coordinate = offset; coordinate < end; coordinate++) {
        lineCoordinates.push(graph.linePositions[coordinate]);
      }
    }
    offset = end;
  }
  return {
    nodes, nodeIndices, edges,
    dotPositions: new Float32Array(nodes.flatMap(({ x, y, z }) => [x, y, z])),
    linePositions: new Float32Array(lineCoordinates),
  };
}

// Dense lattices begin translucent; a single remaining dot is fully opaque.
export function torusDotOpacity(visibleCount, fullCount) {
  if (!Number.isInteger(fullCount) || fullCount < 1
      || !Number.isInteger(visibleCount) || visibleCount < 0 || visibleCount > fullCount) {
    throw new RangeError('Use integer counts with 0 <= visibleCount <= fullCount and fullCount > 0.');
  }
  if (visibleCount <= 1 || fullCount === 1) return 1;
  return 0.3 + 0.7 * (fullCount - visibleCount) / (fullCount - 1);
}
