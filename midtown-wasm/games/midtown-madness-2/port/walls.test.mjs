import assert from 'node:assert/strict';
import test from 'node:test';
import {buildWalls} from './walls.mjs';

function fixture(points, ...rooms) {
  return {
    vertices: new Float32Array(points.flat()), heights: new Float32Array([0, 4, 6]),
    textures: [null, null, null],
    rooms: [null, ...rooms.map((words, i) => ({id: i + 1, attributes: new Uint16Array(words)}))],
  };
}

function near(actual, expected, tolerance = 1e-9) {
  assert.ok(Math.abs(actual - expected) <= tolerance, String(actual) + ' should be near ' + expected);
}
function nearVector(actual, expected) {
  assert.equal(actual.length, expected.length);
  actual.forEach((x, i) => near(x, expected[i]));
}
const line = [[0, -100, 0], [10, 100, 0]];
const boundary = [0xbc, 65535, 2, 0, 1];

test('retains room, material, parameters and source order across shared and reversed pairs', () => {
  const walls = buildWalls(fixture(line, [0x50, 2, ...boundary], [
    0x5e, 0, 1, 8, 9, 1, 0, 0x9c, 2, 60000, 0, 1,
  ]));
  assert.deepEqual(walls.stats, {counts: {boundary: 1, sliver: 1, facade: 1}, degenerate: 0,
    uniquePairs: 1, duplicates: 2});
  const {sweep, segments} = walls;
  assert.equal(segments[0].offset, 2);
  assert.equal(segments[0].texture, 2);
  assert.equal(segments[0].parameters[0], 65535);
  assert.deepEqual([segments[1].a, segments[1].b], [1,0]);
  assert.equal(segments[1].room, 2);
  assert.deepEqual([...segments[1].parameters], [0,1,8,9]);
  assert.equal(segments[2].offset, 7);
  const path = [[3, 800, 8], [3, 900, -8]];
  assert.equal(sweep(...path).segment, segments[0]);
  assert.equal(sweep(...path, 0, s => s.room === 2).segment, segments[1]);
  assert.equal(sweep(...path, 0, s => s.kind === 'sliver').segment, segments[2]);
  assert.equal(sweep(...path, 0, () => false), null);
});

test('two-sided continuous disk sweep detects high speed crossings without assuming height', () => {
  const {sweep} = buildWalls(fixture(line, boundary));
  const a = sweep([4, 10000, 50], [4, 20000, -50], 2);
  near(a.t, 0.48);
  nearVector(a.point, [4, 14800, 2]);
  nearVector(a.normal, [0,0,1]);
  const b = sweep([4, -5000, -5000], [4, 5000, 5000]);
  near(b.t, 0.5);
  nearVector(b.normal, [0,0,-1]);
  assert.equal(sweep([4, 0, 1], [4, 0, 10], 0.99), null);
  near(sweep([4, 0, 5], [4, 0, 2], 2).t, 1);
});

test('rounded caps distinguish a tangent, near miss, collinear point crossing and oblique touch', () => {
  const {sweep} = buildWalls(fixture(line, boundary));
  near(sweep([-3, 0, 2], [3, 0, 2], 2).t, 0.5);
  assert.equal(sweep([-3, 0, 2.00001], [3, 0, 2.00001], 2), null);
  const cap = sweep([17, 0, 3], [11, 0, 3], 5);
  near(cap.t, 0.5);
  nearVector(cap.normal, [0.8,0,0.6]);
  const point = sweep([17, 0, 0], [7, 0, 0]);
  near(point.t, 0.7);
  nearVector(point.normal, [1,0,0]);
  assert.equal(sweep([-2,0,10],[-2,0,-10],1.99), null);
});

test('closed stationary queries include touches and initial penetration with a unit fallback normal', () => {
  const {sweep} = buildWalls(fixture(line, boundary));
  assert.equal(sweep([5,0,1],[5,5,1],0.99), null);
  for (const p of [[0,0,0],[0,0,1],[3,0,0],[3,0,0.1]]) {
    const hit = sweep(p,p,1);
    assert.equal(hit.t, 0);
    near(Math.hypot(...hit.normal), 1);
    nearVector(hit.point, p);
  }
  assert.equal(sweep([1, 0, 1], [1, 0, 8], 1).t, 0);
  for (let x = 1; x <= 12; ++x) for (let z = 1; z <= 12; ++z) {
    const oblique = buildWalls(fixture([[0,0,0], [x,1,z]], boundary));
    const mid = [x/2, 100, z/2];
    assert.equal(oblique.sweep(mid,mid)?.t, 0);
  }
});

test('skips zero-length XZ geometry and rejects malformed data and invalid queries', () => {
  const empty = buildWalls(fixture([[1,2,1], [1,5,1]], boundary));
  assert.equal(empty.stats.degenerate, 1);
  assert.equal(empty.segments.length, 0);
  assert.equal(empty.sweep([1,0,1],[1,0,1],1), null);
  const {sweep} = buildWalls(fixture(line, boundary));
  for (const bad of [null, [], [1,1], [1, NaN, 1], [Infinity, 1, 1]]) {
    assert.equal(sweep(bad, [1,0,1]), null);
    assert.equal(sweep([1,0,1], bad), null);
  }
  for (const r of [-1, NaN, Infinity]) assert.equal(sweep([0,0,0],[1,0,0],r), null);
  for (const words of [[0xbc,3,2,1], [0xbc,3,2,0,5], [0x9c,99,0,0,1]]) {
    assert.throws(() => buildWalls(fixture(line, words)), /PSDL room 1/);
  }
  assert.throws(() => buildWalls(fixture([[NaN,0,1],[1,2,3]], boundary)), /wall coordinates/);
});

test('multi-level index returns earliest allowed room with deterministic ties', () => {
  const points = [], rooms = [];
  for (let i = 0; i < 100; ++i) {
    const z = (i * 37) % 100;
    points.push([-3,0,z], [3,0,z]);
    rooms.push([0xbc, 0, 1, i*2, i*2+1]);
  }
  const {sweep} = buildWalls(fixture(points, ...rooms));
  const hit = sweep([0,0,120],[0,0,-10],1);
  near(hit.point[2], 100);
  const filtered = sweep([0,0,120],[0,0,-10],1,s => s.room === 1);
  near(filtered.point[2], 1);
  const crossing = buildWalls(fixture([...line,[5,0,-5],[5,0,5]], boundary, [0xbc,0,1,2,3]));
  assert.equal(crossing.sweep([6,0,1],[4,0,-1]).segment.room, 1);
});

test('filtering a separating initial overlap still finds a second segment ahead', () => {
  const {sweep} = buildWalls(fixture([...line,[0,0,4],[10,0,4]], boundary, [0xbc,0,1,2,3]));
  const p = [2,0,0.5], q = [2,0,6];
  assert.equal(sweep(p,q,1).t, 0);
  const hit = sweep(p,q,1,(segment, {t, normal}) => segment.kind === 'boundary' &&
    (t > 0 || normal[2] * (q[2]-p[2]) < 0));
  assert.equal(hit.segment.room, 2);
  near(hit.point[2], 3);
});

// A numerical reference minimizes squared point-to-segment distance, then
// bisects the entry root. It does not use the index, strip or cap formulas.
function reference(a, b, from, to, radius) {
  const u = b[0]-a[0], v = b[2]-a[2];
  function distance(t) {
    const x = from[0] + t * (to[0]-from[0]) - a[0];
    const z = from[2] + t * (to[2]-from[2]) - a[2];
    const s = Math.max(0, Math.min(1, (x*u+z*v)/(u*u+v*v)));
    return (x-s*u)**2 + (z-s*v)**2;
  }
  if (distance(0) <= radius**2) return 0;
  let lo = 0, hi = 1;
  for (let i = 0; i < 80; ++i) {
    const p = (2*lo+hi)/3, q = (lo+2*hi)/3;
    if (distance(p) < distance(q)) hi = q;
    else lo = p;
  }
  if (distance(hi) > radius**2) return Infinity;
  lo = 0;
  for (let i = 0; i < 60; ++i) {
    const mid = (lo+hi)/2;
    if (distance(mid) > radius**2) lo = mid;
    else hi = mid;
  }
  return hi;
}

test('indexed sweeps agree with a numerical minimum-distance oracle over 12,800 comparisons', () => {
  let seed = 1211;
  const rand = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  const coord = () => Math.fround(100 * (rand() - 0.5));
  const points = [], rooms = [];
  for (let i = 0; i < 64; ++i) {
    const x = coord(), z = coord();
    points.push([x,0,z], [Math.fround(x+coord()/8),0,Math.fround(z+coord()/8)]);
    rooms.push([0xbc,0,1,i*2,i*2+1]);
  }
  const {sweep} = buildWalls(fixture(points, ...rooms));
  for (let i = 0; i < 200; ++i) {
    const p = [coord(),coord(),coord()], q = [coord(),coord(),coord()], r = rand()*3;
    let first = Infinity;
    for (let j = 0; j < points.length; j+=2) {
      first = Math.min(first, reference(points[j], points[j+1], p, q, r));
    }
    const hit = sweep(p,q,r);
    if (!Number.isFinite(first)) assert.equal(hit, null);
    else {
      near(hit.t, first);
      near(Math.hypot(...hit.normal), 1);
    }
  }
});
