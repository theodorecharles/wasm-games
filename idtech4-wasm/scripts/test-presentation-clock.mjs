#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createPresentationClock } from './presentation-clock.mjs';

// The page and worker run at different rates. Drive the production limiter
// from display ticks and measure the frames the engine actually receives.
for (const refresh of [60, 90, 120, 144, 165, 240]) {
  for (const target of [30, 60, 120]) {
    let now = 0;
    const pending = [];
    const samples = [];
    const loop = { requestAnimationFrame: fn => pending.push(fn) };
    const counter = new Uint32Array(new SharedArrayBuffer(4));
    const controller = createPresentationClock(target, loop, value => samples.push(value), () => now, counter);
    let count = 0;
    const draw = () => {
      assert.equal(Atomics.load(counter, 0), count, 'only previously completed calls are visible during draw');
      count++;
      now += 2;
      loop.requestAnimationFrame(draw);
    };
    loop.requestAnimationFrame(draw);
    const advance = time => {
      now = time;
      assert.equal(pending.length, 1, 'at most one worker main loop');
      pending.shift()(now);
    };
    for (let i = 0; i < refresh * 10; i++) advance(i * 1000 / refresh);
    assert.ok(Math.abs(count / 10 - Math.min(target, refresh)) <= 0.2,
      `display ${refresh} target ${target} measured ${count / 10}`);
    assert.ok(samples.length >= 8);
    assert.ok(samples.every(sample => sample.targetFps === target && Math.abs(sample.busyMs - sample.frames * 2) < 1e-7));
    const beforeHitch = count;
    advance(18000);
    advance(18001);
    assert.equal(count, beforeHitch + 1, 'no burst after a map load');
    controller.configure(30);
    const beforeChange = count;
    for (let i = 0; i < refresh * 3; i++) advance(19000 + i * 1000 / refresh);
    assert.ok(Math.abs(count - beforeChange - 90) <= 1);
    assert.equal(Atomics.load(counter, 0), count, 'hitch and target change preserve cumulative completions');
    controller.stop();
    advance(26000);
    assert.equal(pending.length, 0);
    assert.equal(Atomics.load(counter, 0), count, 'lost context stops subsequent callbacks');
  }
}

// A canceled frame, failed renderer or stale timer cannot add a completion.
{
  const pending = [];
  const counter = new Uint32Array(new SharedArrayBuffer(4));
  const loop = {requestAnimationFrame: callback => pending.push(callback)};
  let now = 0;
  createPresentationClock(60, loop, () => {}, () => now, counter);
  const run = fn => {
    now += 100;
    loop.requestAnimationFrame(fn);
    pending.shift()(now);
  };
  run(() => false);
  assert.throws(() => run(() => { throw new Error('lost context'); }), /lost context/);
  assert.equal(Atomics.load(counter, 0), 0);
  run(() => { now += 600; });
  assert.equal(Atomics.load(counter, 0), 1);
}

// Prey has a timer-based engine. A 10ms draw must leave ~23ms of wait at
// 30 FPS. At 120 FPS the same draw cannot complete more than 100 frames/s.
for (const target of [30, 60, 120]) {
  let now = 0;
  const pending = [];
  const timer = vm.runInNewContext(`(${createPresentationClock.toString()})`, {
    performance: {now: () => now},
    setTimeout(callback, delay) { pending.push({callback, delay}); }
  })(target, null, value => { if (value.type === 'frame-count') counts.push(value.completed); },
    undefined, null);
  const counts = [];
  const draw = () => { now += 10; timer.timer(draw); };
  timer.timer(draw);
  const starts = [];
  for (let i = 0; i < 600; i++) {
    const {callback, delay} = pending.shift();
    assert.ok(delay >= 0);
    now += delay;
    starts.push(now);
    callback();
  }
  assert.ok(Math.abs(599000 / (starts.at(-1) - starts[0]) - Math.min(100, target)) < 0.01);
  assert.equal(counts[0], 1);
  assert.equal(counts.at(-1), 600);
  assert.ok(counts.length <= 1 + 600 * 30 / target, 'bounded non-isolated fallback');
  timer.stop();
  pending.shift().callback();
  assert.equal(pending.length, 0);
  assert.equal(counts.at(-1), 600);
}

// Reject a future Emscripten glue change at packaging time instead of silently
// advertising an FPS selector that no longer controls the worker frame loop.
if (process.argv[2]) {
  for (const name of ['dhewm3-base.js', 'dhewm3-roe.js', 'openQ4-client_wasm32.js']) {
    const glue = fs.readFileSync(path.join(process.argv[2], name), 'utf8');
    assert.match(glue, /var MainLoop\s*=\s*\{/, name);
    assert.match(glue, /MainLoop\.requestAnimationFrame\(MainLoop\.runner\)/, name);
  }
}
console.log('id Tech 4 RAF and timer pacing, overload, interruption and live FPS changes passed');
