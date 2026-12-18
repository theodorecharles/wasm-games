import assert from 'node:assert/strict';
import test from 'node:test';
import { createCourse } from './course.mjs';

const point = (x, y = 0, z = 0) => ({x, y, z});
const matrix = (x, y = 0, z = 0) => [1,0,0, 0,1,0, 0,0,1, x,y,z];
const path = (...checkpoints) => ({city: 'test', id: 'one', mode: 'race', start: point(0), checkpoints});
const circuit = () => ({...path(point(10), point(20)), mode: 'circuit'});
const clone = data => JSON.parse(JSON.stringify(data));
const close = (a, b) => assert(Math.abs(a - b) < 1e-10, a + ' differs from ' + b);

test('starts at zero and ends a point-to-point challenge on its last gate', () => {
  const race = path({...point(20), radius: 2, message: 'A'}, point(50));
  const timer = createCourse(race, {laps: 3});
  assert.deepEqual(timer.snapshot(), {elapsed: 0, lap: 1, laps: 1, lapTime: 0,
    lapTimes: [], splits: [], passed: 0, total: 2, target: race.checkpoints[0], finished: false});
  const first = timer.advance(1, Float32Array.from(matrix(10)));
  assert.deepEqual(first.splits, [1]);
  assert.deepEqual(first.target, point(50));
  const finished = timer.advance(3, matrix(70));
  assert.deepEqual(finished, {elapsed: 2, lap: 1, laps: 1, lapTime: 2,
    lapTimes: [2], splits: [1, 2], passed: 2, total: 2, target: null, finished: true});
  assert.deepEqual(timer.advance(4, matrix(0)), finished);
});

test('sweeps an entire tick, interpolates tangent contact and honors marker order', () => {
  const trial = createCourse(path(point(10, 0, 1), point(15)), {radius: 1});
  const result = trial.advance(1 / 120, matrix(20));
  assert.equal(result.passed, 2);
  close(result.splits[0], 0.5 / 120);
  close(result.splits[1], 0.7 / 120);
  const reverse = createCourse(path(point(15), point(10)), {radius: 1});
  assert.equal(reverse.advance(1, matrix(20)).passed, 1);
  assert.equal(reverse.advance(2, matrix(20)).passed, 1);
  close(reverse.advance(3, matrix(0)).elapsed, 2.45);
  const miss = createCourse(path(point(10, 0, 1.01)), {radius: 1});
  assert.equal(miss.advance(1, matrix(20)).passed, 0);
});

test('height and horizontal intervals must overlap, including ascending and descending runs', () => {
  for (const y of [8, -8]) {
    const timer = createCourse(path(point(10, y)), {radius: 5});
    close(timer.advance(1, matrix(20, y)).elapsed, 0.625);
  }
  const shaft = createCourse(path(point(0, 10)), {radius: 2});
  assert.equal(shaft.advance(1, matrix(0, 10)).passed, 0);
  assert.equal(shaft.advance(2, matrix(0, 10)).passed, 0);
  const bridge = createCourse(path(point(10, 8)), {radius: 2});
  assert.equal(bridge.advance(1, matrix(20)).passed, 0);
  assert.equal(bridge.advance(2, matrix(0, 8)).passed, 0);
  close(bridge.advance(3, matrix(20, 8)).elapsed, 2.4);
});

test('spawning, repeated frames and idling inside overlapping markers never grant splits', () => {
  const timer = createCourse(path(point(0), point(0)), {radius: 2});
  assert.equal(timer.advance(0, matrix(30)).elapsed, 0);
  assert.equal(timer.advance(1, matrix(0)).passed, 0);
  assert.equal(timer.advance(2, matrix(5)).passed, 0);
  assert.equal(timer.advance(3, matrix(0)).passed, 1);
  assert.equal(timer.advance(3, matrix(-7)).passed, 1);
  assert.equal(timer.advance(4, matrix(0)).passed, 1);
  const resumed = createCourse(path(point(0), point(0)), {radius: 2});
  resumed.restore(clone(timer.save()));
  assert.equal(resumed.advance(5, matrix(1)).passed, 1);
  assert.equal(resumed.advance(6, matrix(5)).passed, 1);
  assert.equal(resumed.advance(7, matrix(0)).finished, true);
});

test('an exact diagonal boundary at spawn cannot issue a floating-point split', () => {
  const timer = createCourse(path(point(6, 0, 8)));
  assert.equal(timer.advance(1, matrix(1, 0, 6)).passed, 0);
  assert.equal(timer.advance(2, matrix(-10, 0, 8)).passed, 0);
  close(timer.advance(3, matrix(2, 0, 8)).elapsed, 2.5);
});

test('circuits return to the start for every lap with separate durations and cumulative splits', () => {
  const trial = createCourse(circuit(), {laps: 2, radius: 2});
  const outbound = trial.advance(2, matrix(20));
  assert.deepEqual(outbound.splits, [0.8, 1.8]);
  assert.deepEqual(outbound.target, point(0));
  assert.equal(outbound.total, 6);
  const next = trial.advance(4, matrix(0));
  assert.deepEqual(next.lapTimes, [3.8]);
  assert.deepEqual(next.target, point(10));
  assert.equal(next.lap, 2);
  close(next.lapTime, 0.2);
  trial.advance(6, matrix(20));
  const done = trial.advance(8, matrix(0));
  assert.deepEqual(done.splits, [0.8, 1.8, 3.8, 4.8, 5.8, 7.8]);
  assert.deepEqual(done.lapTimes, [3.8, 4]);
  assert.equal(done.lapTime, 4);
  assert.equal(done.lap, 2);
  assert.equal(done.finished, true);
  const fresh = createCourse(circuit(), {laps: 2, radius: 2});
  assert.deepEqual(fresh.restore(clone(trial.save())), done);
});

test('JSON restarts use the previous position and tick without sharing mutable arrays', () => {
  const layout = circuit(), settings = {laps: 2, radius: 2};
  const live = createCourse(layout, settings), other = createCourse(layout, settings);
  const snap = live.advance(1, matrix(12));
  snap.target.x = -1;
  snap.splits[0] = 999;
  layout.checkpoints[1].x = -2;
  const data = clone(live.save());
  assert.deepEqual(other.restore(data), live.snapshot());
  data.splits.length = 0;
  data.position[0] = -10;
  const copy = live.save();
  copy.position[0] = 123;
  copy.splits.length = 0;
  assert.deepEqual(other.advance(2, matrix(24)), live.advance(2, matrix(24)));
  close(live.snapshot().splits[1], 1.5);
  assert.equal(other.snapshot().passed, 2);
});

test('rejects wrong event, settings and inconsistent saved evidence atomically', () => {
  const trial = createCourse(circuit(), {radius: 2});
  trial.advance(2, matrix(20));
  const valid = clone(trial.save());
  for (const patch of [
    {version: 4}, {course: null}, {ticks: -1}, {ticks: 2.5}, {ticks: 120},
    {position: [0, 2]}, {position: [0, 0, NaN]}, {ticks: 0, splits: []},
    {splits: null}, {splits: [0]}, {splits: [1, 1]}, {splits: [1, 0.1]},
    {splits: [1, Infinity]}, {splits: [0.1, 0.2, 0.3, 0.4]}, {splits: [3]}
  ]) {
    assert.throws(() => trial.restore({...valid, ...patch}), /Invalid course/);
    assert.deepEqual(trial.save(), valid);
  }
  for (const other of [createCourse(circuit(), {laps: 2, radius: 2}), createCourse(circuit()),
    createCourse({...circuit(), id: 'two'}, {radius: 2}),
    createCourse({...circuit(), city: 'other'}, {radius: 2}),
    createCourse({...circuit(), start: point(1)}, {radius: 2})]) {
    assert.throws(() => other.restore(valid), /layout/);
  }
});

test('invalid layout, pose or time does not silently reset progress', () => {
  for (const race of [null, path(), path(point(NaN)), path(point(0, Infinity)), path(null)]) {
    assert.throws(() => createCourse(race), /Invalid course/);
  }
  for (const config of [{radius: 0}, {radius: Infinity}, {laps: 1.5}, {laps: -1}, {laps: 65536}]) {
    assert.throws(() => createCourse(circuit(), config), /Invalid course/);
  }
  const trial = createCourse(circuit(), {radius: 1});
  const previous = trial.advance(2, matrix(10));
  for (const t of [1, 2 + 0.5 / 120, Infinity, NaN, '3']) {
    assert.throws(() => trial.advance(t, matrix(20)), /Invalid course/);
  }
  for (const bad of [[0], matrix(NaN), matrix(1, Infinity), null]) {
    assert.throws(() => trial.advance(3, bad), /pose/);
  }
  assert.deepEqual(trial.snapshot(), previous);
});
