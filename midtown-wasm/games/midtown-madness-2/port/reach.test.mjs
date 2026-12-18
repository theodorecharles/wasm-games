import assert from 'node:assert/strict';
import test from 'node:test';
import {buildReachability} from './reach.mjs';
import {buildSurfaces} from './surfaces.mjs';

const gate = (x, y = 0, z = 0) => ({x, y, z});
const road = (l, r, y = 0, top = -20, bottom = 20, endY = y) => [
  [l, y, top], [r, endY, top], [l, y, bottom], [r, endY, bottom],
];

function build(roads, width = 1, tolerance = 0, guide = false) {
  const city = {
    vertices: Float32Array.from(roads.flat(2)),
    rooms: [null, ...roads.map((_, i) => ({id: i + 1,
      attributes: Uint16Array.from([0x92, i * 4, i * 4 + 1, i * 4 + 2, i * 4 + 3])}))],
  };
  return buildReachability(city, buildSurfaces(city), width, tolerance, {guide});
}

const pose = (x, y = 0, z = 0) => [1, 0, 0, 0, 1, 0, 0, 0, 1, x, y, z];

test('map guide follows the connected turn and does not cut across the gap', () => {
  const g = build([road(0, 50, 0, 0, 10), road(40, 50, 0, 10, 70)], 1, 0, true);
  const end = gate(46, 0, 60);
  const path = g.guide(pose(5, 0, 4), end, 2.6);
  assert.deepEqual(path[0], gate(5, 0, 4));
  assert(path.length >= 3);
  assert(Math.hypot(path.at(-1).x - end.x, path.at(-1).z - end.z) < 10);
  for (let i = 1; i < path.length; ++i) {
    const a = path[i - 1], b = path[i];
    for (let j = 0; j <= 100; ++j) {
      const x = a.x + (b.x - a.x) * j / 100, z = a.z + (b.z - a.z) * j / 100;
      assert(x >= 40 || z <= 10);
    }
  }
  const copy = structuredClone(path);
  path[1].x = -100;
  assert.deepEqual(g.guide(pose(5, 0, 4), {...end}, 2.6), copy);
  assert.deepEqual(g.guide(pose(46, 0, 40), end, 2.6)[0], gate(46, 0, 40));
  assert.deepEqual(g.guide(pose(46, 0, 40), gate(5, 0, 4), 2.6)[0], gate(46, 0, 40));
});

test('map guide cannot jump decks or start from unsupported or malformed positions', () => {
  const roads = [road(0, 50), road(0, 90, 8)];
  assert.equal(build(roads).guide, undefined);
  const g = build(roads, 1, 0, true);
  const end = gate(70, 8);
  assert.equal(g.guide(pose(10, 0), end), null);
  assert.equal(g.guide(pose(10, 7), end), null);
  assert.equal(g.guide(pose(10, 8), null), null);
  assert.equal(g.guide(pose(10, 8), end, NaN), null);
  assert.equal(g.guide(null, end), null);
  assert(g.guide(pose(10, 8), end).every(p => p.y === 8));
});

test('map guide allows a supported point inside an offset gate and rejects a narrow crossing', () => {
  const g = build([road(0, 20, 0, -1, 1), road(20, 60, 0, -10, 10)], 1, 0, true);
  const end = gate(67);
  const path = g.guide(pose(5), end, 1.8);
  assert(path.at(-1).x > 57 && path.at(-1).x <= 60);
  assert.equal(g.guide(pose(5), end, 2.1), null);
  assert.deepEqual(g.guide(pose(5), end, 1.8), path);
  assert.equal(g.guide(pose(5), gate(70.1), 1.8), null);
});

test('guide observes the same seam tolerance and vertical step as reachability', () => {
  const roads = [road(0, 25), road(25.000005, 50, 1), road(50, 100, 2.2)];
  assert.equal(build(roads, 1, 0, true).guide(pose(5), gate(45, 1)), null);
  const g = build(roads, 1, 1e-5, true);
  assert(g.guide(pose(5), gate(45, 1)));
  assert.equal(g.guide(pose(5), gate(95, 2.2)), null);
});

function challenge(graph, start, checkpoints, mode = 'blitz') {
  return graph.event({start, checkpoints, mode});
}

test('map guide withholds an underpass shortcut if the center would climb the ramp above it', () => {
  const g = build([road(0, 110), road(20, 40, 0, -6, 6, 8), road(40, 80, 8, -6, 6)], 1, 1e-5, true);
  const start = pose(5), goal = gate(100);
  assert.equal(g.connectedPath(start, goal, 2.6).length, 2);
  assert.equal(g.guide(start, goal, 2.6), null);
  assert(g.guide(pose(5, 0, 12), gate(100, 0, 12), 2.6));
});

test('guide limits checks to the marked 200 m ahead of a distant gate', () => {
  const g = build([road(0, 2000)], 1, 1e-5, true);
  const path = g.guide(pose(5), gate(1900));
  const distance = path.slice(1).reduce((total, b, i) =>
    total + Math.hypot(b.x - path[i].x, b.z - path[i].z), 0);
  assert(Math.abs(distance - 200) < 1e-6);
});

test('nonidentical vertex IDs, step limits and circuit returns', () => {
  const g = build([road(-20, 30), road(30, 70, 1), road(70, 100, 2.1)]);
  const loop = challenge(g, gate(0), [gate(60, 1), gate(45, 1)], 'circuit');
  assert.equal(loop.complete, true);
  assert.deepEqual(loop.legs.map(l => l.gate), [1, 2, 'return']);
  assert.equal(loop.legs.at(-1).linked, true);
  const broken = challenge(g, gate(0), [gate(95, 2)], 'circuit');
  assert.equal(broken.legs[0].supported, true);
  assert.equal(broken.legs[0].fromStart, false);
  assert.equal(broken.legs[1].linked, false);
  assert.equal(broken.legs[1].ordered, false);
  assert.equal(broken.complete, false);
});

test('closed gate disk, vertical extent, and exact starts', () => {
  const g = build([road(0, 100)]);
  const result = challenge(g, gate(10, 3), [gate(110, 3), gate(110.0001, 3), gate(10, -3), gate(10, -3.001)]);
  assert.equal(result.start, true);
  assert.deepEqual(result.legs.map(l => l.supported), [true, false, true, false]);
  assert.deepEqual(result.legs.map(l => l.ordered), [true, false, false, false]);
  assert.equal(result.legs[0].center, false);
  for (const start of [gate(-.1), gate(1, 3.01), gate(2, -1.01)]) {
    assert.equal(challenge(g, start, [gate(50)]).start, false);
  }
});

test('a gate touching both decks cannot teleport an ordered route between them', () => {
  const g = build([road(0, 100), road(0, 100, 5)]);
  const result = challenge(g, gate(10), [gate(40, 2.5), gate(70, 5)], 'race');
  assert.deepEqual(result.legs.map(l => l.linked), [true, true]);
  assert.deepEqual(result.legs.map(l => l.ordered), [true, false]);
  assert.equal(result.complete, false);
});

test('simultaneous horizontal and height clipping on a ramp', () => {
  const g = build([road(0, 100, 0, -20, 20, 100)]);
  const r = challenge(g, gate(0), [gate(50, 63), gate(50, 63.1)]);
  assert.deepEqual(r.legs.map(l => l.supported), [true, false]);
  const steep = build([road(0, 100, 0, -20, 20, 200)]);
  assert.equal(steep.stats.supportFaces, 0);
  assert.equal(challenge(steep, gate(0), [gate(10, 20)]).complete, false);
});

test('corner contacts and narrow overlaps do not create a full-width transition', () => {
  const pair = [road(0, 40), road(40, 80, 0, 20, 60)];
  const testPair = (roads, width) => challenge(build(roads, width), gate(0), [gate(70, 0, 40)]).complete;
  assert.equal(testPair(pair, 1), false);
  pair[1] = road(40, 80, 0, 19.5, 60);
  assert.equal(testPair(pair, 1), false);
  assert.equal(testPair(pair, .4), true);
});

test('strict and tolerant seams stay visibly separate', () => {
  const connected = (gap, tolerance) => challenge(build([road(-20, 0), road(gap, 50)], 1, tolerance),
    gate(-10), [gate(40)]).complete;
  assert.equal(connected(0.000005, 0), false);
  assert.equal(connected(0.000005, 0.00001), true);
  assert.equal(connected(0.001, 0.00001), false);
});

test('invalid coordinates, missing legs and transition thresholds fail closed', () => {
  const g = build([road(0, 100)]);
  assert.throws(() => challenge(g, gate(0), [gate(NaN)]), /waypoint/);
  assert.throws(() => challenge(g, gate(0), []), /checkpoint/);
  assert.throws(() => build([], 0), /width/);
  assert.throws(() => build([], 1, -1), /tolerance/);
  assert.throws(() => build([road(0, Infinity)]), /vertex/);
});

test('band boundaries preserve seams, tangencies and repeated inspections', () => {
  const g = build([road(-20, 20, 0, -96, -32), road(-20, 20, 0, -32, 32)]);
  const start = gate(0, 0, -90);
  // The last gate touches exactly one corner of the road.
  const checkpoints = [gate(0, 0, -32), gate(0, 0, 32), gate(26, 3, 40)];
  const a = challenge(g, start, checkpoints, 'circuit');
  assert.equal(a.complete, true);
  assert.equal(a.legs[2].center, false);
  assert.deepEqual(challenge(g, start, checkpoints, 'circuit'), a);
  assert.equal(challenge(g, start, [gate(26.1, 3, 40)]).complete, false);
});

test('synthetic rectangle agrees with a closed disk and slab oracle', () => {
  const g = build([road(-20, 20, 0, -96, 64)]);
  const trials = [];
  for (const x of [-30, -28, -21, 0, 20, 22, 26, 28, 30, 32]) {
    for (const z of [-106, -104, -96, -64, 32, 64, 70, 72, 75]) {
      for (const y of [-3, 0, 3, 3.1]) trials.push(gate(x, y, z));
    }
  }
  const {legs} = challenge(g, gate(0), trials);
  for (const [i, {x, y, z}] of trials.entries()) {
    const dx = Math.max(0, Math.abs(x) - 20), dz = Math.max(0, -96 - z, z - 64);
    assert.equal(legs[i].fromStart, dx * dx + dz * dz <= 100 && Math.abs(y) <= 3);
  }
});

test('oversized input fails before unbounded indexing', () => {
  assert.throws(() => build([road(-1, 1, 0, -1e9, 1e9)]), /spatial budget/);
  assert.throws(() => buildReachability({vertices: []}, {triangles: Array(140000)}), /geometry budget/);
});
