import assert from 'node:assert/strict';
import test from 'node:test';
import {createGhost} from './ghost.mjs';

function pose(yaw = 0, x = 0, y = 0, z = 0) {
  const c = Math.cos(yaw), s = Math.sin(yaw);
  return [c, 0, s, 0, 1, 0, -s, 0, c, x, y, z];
}
function near(actual, expected, epsilon = 2e-6) {
  assert.ok(Math.abs(actual - expected) <= epsilon, actual + ' != ' + expected);
}
function rigid(m) {
  assert(m instanceof Float32Array);
  assert.equal(m.length, 12);
  for (let i = 0; i < 9; i += 3) {
    for (let j = i; j < 9; j += 3)
      near(m[i]*m[j] + m[i+1]*m[j+1] + m[i+2]*m[j+2], Number(i === j));
  }
  const [a,b,c,d,e,f,g,h,i] = m;
  near(a*(e*i-f*h) + b*(f*g-d*i) + c*(d*h-e*g), 1);
}

test('empty and single frame ghosts are independent of live poses and returned samples', () => {
  const g = createGhost();
  assert.equal(g.save(), null);
  assert.equal(g.sample(0), null);
  const live = Float32Array.from(pose(0, 4, 5, 6));
  assert(g.record(2.3, live, 0.5, -2));
  live.fill(0);
  const first = g.sample(2.3);
  pose(0, 4, 5, 6).forEach((v, i) => near(first.pose[i], v));
  assert.equal(first.wheelAngle, 0.5);
  assert.equal(first.signedDistance, -2);
  first.pose.fill(-1);
  assert.equal(g.sample(2.3).pose[9], 4);
  for (const t of [2.299, 2.301, '2.3', null, NaN, Infinity]) assert.equal(g.sample(t), null);
  assert.equal(g.save().count, 1);
  const copy = createGhost();
  assert(copy.restore(g.save()));
  assert(g.record(2.3, pose(0, 20), 0, 0));
  assert.equal(g.sample(2.3).pose[9], 20);
  assert.equal(copy.sample(2.3).pose[9], 4);
});

test('yaw wraps by the shortest arc and steering and reverse travel interpolate independently', () => {
  const g = createGhost();
  const degrees = Math.PI / 180;
  assert(g.record(0, pose(179 * degrees, 2, 10, -5), 0.4, 10));
  assert(g.record(0.1, pose(-179 * degrees, 6, -2, 3), -0.6, 8));
  const mid = g.sample(0.05);
  rigid(mid.pose);
  pose(Math.PI, 4, 4, -1).forEach((v, i) => near(mid.pose[i], v));
  near(mid.wheelAngle, -0.1);
  near(mid.signedDistance, 9);
  // These orientations straddle the quaternion conversion branch at 120°.
  assert(g.record(0.2, pose(119 * degrees), 0, 0));
  assert(g.record(0.3, pose(121 * degrees), 0, 0));
  pose(120 * degrees).forEach((v, i) => near(g.sample(0.25).pose[i], v));
});

test('arbitrary bank and pitch, near-antipodal quaternions and exact half-turns remain rigid', () => {
  const g = createGhost();
  const poses = [pose(), [1,0,0, 0,-1,0, 0,0,-1, 1,2,3],
    [-1,0,0, 0,1,0, 0,0,-1, 4,5,6], [-1,0,0, 0,-1,0, 0,0,1, 4,5,6],
    [0,1,0, 0,0,1, 1,0,0, 0,0,0],
    [0.8,0.6,0, -0.48,0.64,0.6, 0.36,-0.48,0.8, 12,13,14]];
  for (const [i, p] of poses.entries()) assert(g.record(i, p, i / 10, i));
  const copy = createGhost();
  assert(copy.restore(JSON.parse(JSON.stringify(g.save()))));
  for (const [i, p] of poses.entries()) p.forEach((v, j) => near(copy.sample(i).pose[j], v));
  for (let i = 0; i <= 500; ++i) rigid(copy.sample(i / 100).pose);
});

test('irregular observations bracket missed ticks and retain a fractional finish, even after restore', () => {
  for (const start of [0, 3.33, 1_700_000_000.123]) {
    const g = createGhost();
    for (const t of [0, 0.015, 0.061, 0.083, 0.36, 0.53]) {
      assert(g.record(start + t, pose(0, 2 * t), 0.5 * t, -t));
    }
    assert.equal(g.save().count, 7);
    const copy = createGhost();
    const saved = g.save();
    assert(copy.restore(saved));
    assert.deepEqual(copy.save(), saved);
    assert.equal(copy.sample(start + 0.531), null);
    assert(copy.record(start + 0.8, pose(0, 1.6), 0.4, -0.8));
    for (const t of [0, 0.04, 0.1, 0.16, 0.36, 0.53, 0.6, 0.8]) {
      const sampled = copy.sample(start + t);
      near(sampled.pose[9], t * 2);
      near(sampled.wheelAngle, t / 2);
      near(sampled.signedDistance, -t);
    }
  }
});

test('the fixed grid samples the actual incoming segment, including the final sub-tick interval', () => {
  const g = createGhost();
  for (const [t, x] of [[0, 0], [0.08, 8], [0.12, 4], [0.2, 1], [0.211, 7]])
    assert(g.record(t, pose(0, x), 0, x));
  for (const [t, x] of [[0.1, 6], [0.2, 1], [0.2055, 4], [0.211, 7]])
    near(g.sample(t).pose[9], x);
  assert.equal(g.save().count, 4);
});

test('bad observations leave the existing recording intact', () => {
  const g = createGhost();
  assert(g.record(1, pose(), 0, 0));
  const prior = g.save();
  for (const p of [null, {}, [], pose().slice(0, 11), [...pose(), 1], new Array(12),
    pose().with(0, -1), pose().with(2, 0.1), pose().with(4, 0), pose().with(10, NaN),
    pose().with(11, '1'), pose().with(9, 2e8), pose().with(7, Infinity)]) {
    assert.equal(g.record(1.1, p, 0, 0), false);
  }
  for (const bad of [null, undefined, NaN, -Infinity, '1.2', 1e80]) {
    assert.equal(g.record(bad, pose(), 0, 0), false);
    assert.equal(g.record(1.1, pose(), bad, 0), false);
    assert.equal(g.record(1.1, pose(), 0, bad), false);
  }
  assert.equal(g.record(0.9, pose(), 0, 0), false);
  assert.equal(g.record(1.1, pose(), Math.PI, 0), false);
  assert.deepEqual(g.save(), prior);
});

test('format, grid, base64, finite components, quaternion and size are checked before replacing a replay', () => {
  const g = createGhost();
  assert(g.record(3, pose(), 0, 0));
  assert(g.record(3.1, pose(1, 5), 0.2, 5));
  const original = g.save();
  const {data} = original;
  for (const invalid of [null, true, 1, [], {}, 'ghost', Object.create(original)]) assert.equal(g.restore(invalid), false);
  const changes = [{version: 2}, {hz: 0}, {hz: 12}, {hz: 10.01}, {end: 2}, {start: -1},
    {end: 3}, {end: 3.101}, {end: 604}, {start: NaN}, {end: Infinity},
    {start: 2 ** 45, end: 2 ** 45 + 0.1}, {count: 2.1}, {count: 0}, {count: 1}, {count: 3},
    {count: 6002}, {count: 2 ** 32 + 2}, {count: '2'}, {data: null}, {data: {}},
    {data: data.slice(0, -1)}, {data: data + 'AAAA'}, {data: ' '.repeat(data.length)},
    {data: data.slice(0, -1) + '='}, {geometry: []}];
  for (const [i, value] of [[3, 0], [3, 1.1], [4, 2e8], [7, Math.PI], [8, -2e8],
    ...Array.from({length: 18}, (_, i) => [i, i % 2 ? Infinity : NaN])]) {
    const bytes = Buffer.from(data, 'base64');
    bytes.writeFloatLE(value, i * 4);
    changes.push({data: bytes.toString('base64')});
  }
  for (const change of changes) {
    assert.equal(g.restore({...original, ...change}), false);
    assert.deepEqual(g.save(), original);
  }
});

test('ten minutes at 120 observations per second fit below 350 KiB and the next tick is ignored', () => {
  const g = createGhost();
  for (let i = 0; i <= 72000; ++i) {
    const t = i / 120;
    assert(g.record(t, pose(t / 7, t * 15, t / 2, -t), 0.3 * Math.sin(t), 15 * t));
  }
  assert.equal(g.record(600.01, pose(), 0, 0), false);
  const saved = g.save();
  assert.equal(saved.count, 6001);
  assert.equal(saved.data.length, 48 * saved.count);
  const json = JSON.stringify(saved);
  assert(Buffer.byteLength(json) < 350 * 1024);
  const replay = createGhost();
  assert(replay.restore(JSON.parse(json)));
  assert.deepEqual(replay.save(), saved);
  assert.equal(replay.sample(600).pose[9], 9000);
  assert.equal(replay.sample(600.01), null);
});
