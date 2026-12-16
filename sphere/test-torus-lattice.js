import test from 'node:test';
import assert from 'node:assert/strict';
import { buildTorusLattice, buildTorusGraph, torusSurfacePoint, selectTorusGraphPoints, torusDotOpacity } from './torus-lattice.js';

const majorRadius = 1.35;
const tubeRadius = 0.4;
const spacing = 0.14;
const curveSegments = 8;
const lattice = buildTorusLattice({ majorRadius, tubeRadius, spacing, curveSegments });
const tubeDistance = (x, y, z) => Math.hypot(Math.hypot(x, y) - majorRadius, z);
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);

test('selection retains only requested surface nodes and their original torus arcs across both seams', () => {
  const graph = buildTorusGraph({ majorRadius, tubeRadius, numBits: 2 });
  const points = [
    { theta: 0, phi: 0 },
    { theta: 3 * Math.PI / 2, phi: 0 },
    { theta: 0, phi: 3 * Math.PI / 2 },
    { theta: 2 * Math.PI, phi: -2 * Math.PI },
  ];
  const selection = selectTorusGraphPoints(graph, points);
  assert.equal(selection.nodes.length, 3, 'wrapped duplicates must count once');
  assert.ok(selection.nodes.every(({ kind }) => kind === 'surrounding'));
  assert.equal(selection.edges.length, 2);
  assert.deepEqual(selection.edges.map(({ kind }) => kind).sort(), ['major-ring', 'minor-ring']);
  const retained = new Set(selection.nodeIndices);
  let offset = 0;
  for (const edge of selection.edges) {
    assert.ok(retained.has(edge.from) && retained.has(edge.to));
    const originalOffset = graph.edges.slice(0, graph.edges.indexOf(edge)).reduce((sum, current) => sum + current.segments * 6, 0);
    const length = edge.segments * 6;
    assert.deepEqual(selection.linePositions.slice(offset, offset + length), graph.linePositions.slice(originalOffset, originalOffset + length));
    for (let i = offset; i < offset + length; i += 3) {
      assert.ok(Math.abs(tubeDistance(...selection.linePositions.slice(i, i + 3)) - tubeRadius) < 1e-6);
    }
    offset += length;
  }
  assert.equal(offset, selection.linePositions.length);
});

test('selection handles empty, singleton, and one-bit semicircle results', () => {
  const graph = buildTorusGraph({ majorRadius, tubeRadius, numBits: 1 });
  const empty = selectTorusGraphPoints(graph, []);
  assert.equal(empty.dotPositions.length, 0);
  assert.equal(empty.linePositions.length, 0);
  const single = selectTorusGraphPoints(graph, [{ theta: 0, phi: 0 }]);
  assert.equal(single.nodes.length, 1);
  assert.equal(single.linePositions.length, 0);
  const pair = selectTorusGraphPoints(graph, [{ theta: 0, phi: 0 }, { theta: 0, phi: Math.PI }]);
  assert.equal(pair.nodes.length, 2);
  assert.equal(pair.edges.length, 2, 'both semicircles from N=2 must be preserved');
});

test('selection rejects points between lattice nodes but tolerates harmless serialization error', () => {
  const graph = buildTorusGraph({ majorRadius, tubeRadius, numBits: 3 });
  for (const points of [null, {}, [null], [[0, 0]], [{ theta: '0', phi: 0 }], [{ theta: Infinity, phi: 0 }], [{ theta: 0, phi: NaN }]]) {
    assert.throws(() => selectTorusGraphPoints(graph, points));
  }
  for (const points of [[{ theta: Math.PI / 8, phi: 0 }], [{ theta: 0, phi: Math.PI / 8 }]]) {
    assert.throws(() => selectTorusGraphPoints(graph, points), RangeError);
  }
  const rounded = selectTorusGraphPoints(graph, [{ theta: -1e-8, phi: Math.PI / 4 + 1e-8 }]);
  assert.equal(rounded.nodeIndices[0], graph.slices[1][0]);
});

test('dot opacity increases as the number of retained dots decreases', () => {
  for (const fullCount of [1, 4, 16, 4096]) {
    assert.equal(torusDotOpacity(1, fullCount), 1);
    assert.equal(torusDotOpacity(0, fullCount), 1);
    if (fullCount === 1) continue;
    assert.equal(torusDotOpacity(fullCount, fullCount), 0.3);
    let previous = 1;
    for (let count = 1; count <= fullCount; count++) {
      const opacity = torusDotOpacity(count, fullCount);
      assert.ok(opacity >= 0.3 && opacity <= 1 && opacity <= previous);
      previous = opacity;
    }
  }
  for (const [visible, full] of [[-1, 4], [5, 4], [1.5, 4], [0, 0], [1, Infinity]]) {
    assert.throws(() => torusDotOpacity(visible, full), RangeError);
  }
});

test('simulation angles place the point on the torus surface in the lattice frame', () => {
  const graph = buildTorusGraph({ majorRadius, tubeRadius, numBits: 2 });
  for (const node of graph.nodes.filter(({ kind }) => kind === 'surrounding')) {
    const point = torusSurfacePoint({ majorRadius, tubeRadius, theta: node.theta, phi: node.phi });
    assert.ok(distance(point, node) < 1e-12);
  }
  for (const [theta, phi] of [[0.37, 1.13], [-0.9, 3.2], [Math.PI / 2, 0], [Math.PI, Math.PI / 2]]) {
    const point = torusSurfacePoint({ majorRadius, tubeRadius, theta, phi });
    assert.ok(Math.abs(tubeDistance(point.x, point.y, point.z) - tubeRadius) < 1e-12);
    const repeated = torusSurfacePoint({ majorRadius, tubeRadius, theta: theta + 2 * Math.PI, phi: phi - 4 * Math.PI });
    assert.ok(distance(point, repeated) < 1e-12);
  }
  const top = torusSurfacePoint({ majorRadius, tubeRadius, theta: Math.PI / 2, phi: 0 });
  assert.ok(Math.abs(top.x - majorRadius) < 1e-12 && Math.abs(top.y) < 1e-12 && Math.abs(top.z - tubeRadius) < 1e-12);
  const inner = torusSurfacePoint({ majorRadius, tubeRadius, theta: Math.PI, phi: Math.PI / 2 });
  assert.ok(Math.abs(inner.x) < 1e-12 && Math.abs(inner.y - (majorRadius - tubeRadius)) < 1e-12 && Math.abs(inner.z) < 1e-12);
});

test('simulation surface points reject invalid radii and non-numeric angles', () => {
  const valid = { majorRadius, tubeRadius, theta: 0, phi: 0 };
  for (const field of ['majorRadius', 'tubeRadius', 'theta', 'phi']) {
    for (const value of [NaN, Infinity, -Infinity, '0', null]) {
      assert.throws(() => torusSurfacePoint({ ...valid, [field]: value }), RangeError);
    }
  }
  for (const radii of [{ majorRadius: tubeRadius, tubeRadius }, { majorRadius, tubeRadius: 0 }, { majorRadius, tubeRadius: -tubeRadius }]) {
    assert.throws(() => torusSurfacePoint({ ...valid, ...radii }), RangeError);
  }
});

test('dots fill the tube interior and have uniform nearest-neighbor spacing', () => {
  const nearest = new Float64Array(lattice.nodes.length).fill(Infinity);
  let deepInterior = 0;
  let nearBoundary = 0;
  for (let i = 0; i < lattice.nodes.length; i++) {
    const a = lattice.nodes[i];
    const depth = tubeDistance(a.x, a.y, a.z);
    assert.ok(depth <= tubeRadius + 1e-12);
    if (depth < tubeRadius / 2) deepInterior++;
    if (depth > tubeRadius * 0.8) nearBoundary++;
    for (let j = i + 1; j < lattice.nodes.length; j++) {
      const separation = distance(a, lattice.nodes[j]);
      nearest[i] = Math.min(nearest[i], separation);
      nearest[j] = Math.min(nearest[j], separation);
    }
  }
  assert.ok(deepInterior > 0 && nearBoundary > 0, 'must sample multiple depths');
  assert.ok(Math.min(...nearest) > spacing * 0.99, 'no duplicates or clustered dots');
  assert.ok(Math.max(...nearest) < spacing * 1.01, 'no sparse regions');
  assert.ok(lattice.arcSpacing.every((step) => Math.abs(step / spacing - 1) < 0.01));
});

test('all curved connections end at dots, stay inside the tube, and close the seam', () => {
  const positions = lattice.linePositions;
  const floatsPerEdge = curveSegments * 6;
  assert.equal(positions.length, lattice.edges.length * floatsPerEdge);
  for (let i = 0; i < lattice.edges.length; i++) {
    const edge = lattice.edges[i];
    const start = i * floatsPerEdge;
    const end = start + floatsPerEdge - 3;
    for (const [offset, nodeIndex] of [[start, edge.from], [end, edge.to]]) {
      const node = lattice.nodes[nodeIndex];
      assert.ok(Math.hypot(positions[offset] - node.x, positions[offset + 1] - node.y, positions[offset + 2] - node.z) < 1e-6);
    }
    for (let offset = start; offset < start + floatsPerEdge; offset += 6) {
      const a = { x: positions[offset], y: positions[offset + 1], z: positions[offset + 2] };
      const b = { x: positions[offset + 3], y: positions[offset + 4], z: positions[offset + 5] };
      assert.ok(tubeDistance(a.x, a.y, a.z) <= tubeRadius + 1e-6);
      assert.ok(tubeDistance((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2) <= tubeRadius + 1e-6);
      assert.ok(distance(a, b) < spacing / 5, 'no long chords at the angular seam');
    }
    if (edge.kind === 'cross-section') {
      const a = lattice.nodes[edge.from];
      const b = lattice.nodes[edge.to];
      assert.ok(Math.abs(Math.hypot(a.u - b.u, a.v - b.v) - spacing) < 1e-12);
    }
  }
});

test('the lattice is one connected graph without duplicate edges', () => {
  const adjacency = lattice.nodes.map(() => []);
  const edges = new Set();
  for (const { from, to } of lattice.edges) {
    const key = `${Math.min(from, to)},${Math.max(from, to)}`;
    assert.ok(!edges.has(key));
    edges.add(key);
    adjacency[from].push(to);
    adjacency[to].push(from);
  }
  const reached = new Set([0]);
  const queue = [0];
  for (let i = 0; i < queue.length; i++) {
    for (const neighbor of adjacency[queue[i]]) {
      if (!reached.has(neighbor)) {
        reached.add(neighbor);
        queue.push(neighbor);
      }
    }
  }
  assert.equal(reached.size, lattice.nodes.length);
});

test('N center-circle dots each have N evenly spaced surrounding dots', () => {
  for (const numBits of [1, 2, 3, 6]) {
    const alternative = buildTorusGraph({ majorRadius, tubeRadius, numBits });
    const count = 2 ** numBits;
    assert.equal(alternative.centerIndices.length, count);
    assert.equal(alternative.nodes.length, count + count * count);
    const unique = new Set(alternative.nodes.map(({ x, y, z }) => [x, y, z].map((value) => Math.round(value * 1e9)).join(',')));
    assert.equal(unique.size, alternative.nodes.length);
    for (let i = 0; i < count; i++) {
      const center = alternative.nodes[alternative.centerIndices[i]];
      const nextCenter = alternative.nodes[alternative.centerIndices[(i + 1) % count]];
      assert.ok(Math.abs(center.z) < 1e-12);
      assert.ok(Math.abs(Math.hypot(center.x, center.y) - majorRadius) < 1e-12);
      assert.ok(Math.abs(distance(center, nextCenter) - 2 * majorRadius * Math.sin(Math.PI / count)) < 1e-12);
      const ring = alternative.slices[i];
      assert.equal(ring.length, count);
      for (let j = 0; j < count; j++) {
        const point = alternative.nodes[ring[j]];
        const next = alternative.nodes[ring[(j + 1) % count]];
        assert.ok(Math.abs(distance(center, point) - tubeRadius) < 1e-12);
        assert.ok(Math.abs(tubeDistance(point.x, point.y, point.z) - tubeRadius) < 1e-12);
        // The surrounding circle lies in the tube cross-section plane.
        const tangentProjection = (point.x - center.x) * (-center.y / majorRadius) + (point.y - center.y) * (center.x / majorRadius);
        assert.ok(Math.abs(tangentProjection) < 1e-12);
        assert.ok(Math.abs(distance(point, next) - 2 * tubeRadius * Math.sin(Math.PI / count)) < 1e-12);
      }
    }
  }
});

test('center and surrounding circles connect with the correct curved paths', () => {
  for (const numBits of [1, 2, 3, 6]) {
    const alternative = buildTorusGraph({ majorRadius, tubeRadius, numBits });
    const count = 2 ** numBits;
    assert.equal(alternative.edges.filter(({ kind }) => kind === 'centerline').length, count);
    assert.equal(alternative.edges.filter(({ kind }) => kind === 'minor-ring').length, count * count);
    const adjacency = alternative.nodes.map(() => []);
    let offset = 0;
    for (const edge of alternative.edges) {
      adjacency[edge.from].push(edge.to);
      adjacency[edge.to].push(edge.from);
      const end = offset + edge.segments * 6;
      const from = alternative.nodes[edge.from];
      const to = alternative.nodes[edge.to];
      assert.ok(Math.hypot(alternative.linePositions[offset] - from.x, alternative.linePositions[offset + 1] - from.y, alternative.linePositions[offset + 2] - from.z) < 1e-6);
      assert.ok(Math.hypot(alternative.linePositions[end - 3] - to.x, alternative.linePositions[end - 2] - to.y, alternative.linePositions[end - 1] - to.z) < 1e-6);
      let angularTravel = 0;
      for (let i = offset; i < end; i += 6) {
        const [ax, ay, az, bx, by, bz] = alternative.linePositions.subarray(i, i + 6);
        assert.ok(tubeDistance(ax, ay, az) <= tubeRadius + 1e-6);
        assert.ok(tubeDistance(bx, by, bz) <= tubeRadius + 1e-6);
        if (edge.kind === 'centerline' || edge.kind === 'major-ring') {
          assert.ok(Math.abs(Math.hypot(ax, ay) - Math.hypot(from.x, from.y)) < 1e-6);
          assert.ok(Math.abs(az - from.z) < 1e-6);
          angularTravel += Math.atan2(ax * by - ay * bx, ax * bx + ay * by);
        } else if (edge.kind === 'minor-ring') {
          const center = alternative.nodes[alternative.centerIndices[Math.floor(edge.from / (count + 1))]];
          assert.ok(Math.abs(Math.hypot(ax - center.x, ay - center.y, az - center.z) - tubeRadius) < 1e-6);
          const au = Math.hypot(ax, ay) - majorRadius;
          const bu = Math.hypot(bx, by) - majorRadius;
          angularTravel += Math.atan2(au * bz - az * bu, au * bu + az * bz);
        }
      }
      if (edge.kind !== 'spoke') assert.ok(Math.abs(angularTravel - alternative.angularSpacing) < 1e-6);
      offset = end;
    }
    assert.equal(offset, alternative.linePositions.length);
    const reached = new Set([0]);
    const queue = [0];
    for (let i = 0; i < queue.length; i++) {
      for (const neighbor of adjacency[queue[i]]) {
        if (!reached.has(neighbor)) { reached.add(neighbor); queue.push(neighbor); }
      }
    }
    assert.equal(reached.size, alternative.nodes.length);
  }
});
