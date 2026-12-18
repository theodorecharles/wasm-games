#!/usr/bin/env node
'use strict';

// Offline integration of the actual framework quality controller and Build
// session. No game module, graphics device, data files or browser required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const site = process.env.BUILD_ADAPTER_SITE_ROOT;
const shell = process.env.BUILD_QUALITY_SHELL || (site ? path.join(site, 'shared-shell') :
  path.join(process.env.WASM_FRAMEWORK_DIR || path.resolve(__dirname, '../../../wasm-game-framework'), 'dist'));
const frameworkSource = fs.readFileSync(path.join(shell, 'wasm-game-framework.js'), 'utf8');
const adapterSource = fs.readFileSync(path.join(site || path.resolve(__dirname, '../web'), 'game-adapter.js'), 'utf8');

async function test(variant, oldController) {
  const queue = new Map(), dataset = {};
  let next = 1, now = 0, count = 0, cap = 60, reads = 0, reduced = 0;
  let session, state = 'gameplay';
  const runFrame = () => {
    for (const [id, tick] of [...queue]) {
      queue.delete(id);
      tick(now);
    }
    assert.ok(queue.size <= 1, 'never start two quality loops');
  };
  const sandbox = {
    console, URL, location: { origin: 'https://test.invalid', href: 'https://test.invalid/' },
    performance: { now: () => now },
    requestAnimationFrame(tick) { queue.set(next, tick); return next++; },
    cancelAnimationFrame(id) { queue.delete(id); },
    addEventListener() {},
    document: {
      hidden: false, documentElement: { dataset },
      createElement: () => ({}),
      head: { appendChild(script) {
        sandbox.WasmGameAdapter = {
          init(_ctx, value) { session = value; }, start() {}, readEngineState() { return state; }
        };
        queueMicrotask(script.onload);
      } }
    }
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(frameworkSource, sandbox);
  vm.runInContext(adapterSource, sandbox);
  const framework = sandbox.WasmGameFramework;
  let supportsCounter = false;
  const probe = framework.createQualityController({
    profiles: ['probe'], getFrameCount() { supportsCounter = true; return 0; }
  });
  probe.start();
  runFrame();
  probe.stop();
  const native = supportsCounter && !oldController;
  await sandbox.WasmGameAdapter.init({
    variant,
    framework: oldController ? {
      createQualityController({ getFrameCount, ...options }) {
        return framework.createQualityController(options);
      }
    } : framework,
    elements: { play: {} }, showLauncher() {}, setStatus() {}, setEngineState() {},
    persistence: { markDirty() {}, save: async () => [true] }
  });
  session.attach({
    FS: { close() {} },
    _Build_WasmSetFpsTarget(value) { cap = value; },
    _Build_WasmFpsTarget() { return cap; },
    _Build_WasmPresentedFrames() { reads++; return count; },
    _Build_WasmSetReducedDetail(value) { reduced = value; }
  });
  const preferences = (targetFps, dynamicQuality) => session.preferences({ targetFps, dynamicQuality });
  // 100 browser callbacks per second. Native completion rate is controlled
  // independently and read by the real controller in the VM.
  function advance(seconds, fps) {
    const start = count;
    for (let tick = 1; tick <= seconds * 100; tick++) {
      now += 10;
      count = start + Math.floor(tick * fps / 100);
      if (now % 250 === 0) session.sample(state);
      runFrame();
    }
  }
  preferences(30, true);
  session.sample(state);
  runFrame();
  advance(6, 15);
  assert.equal(dataset.buildFpsSource, native ? 'framework-native' : 'adapter-native');
  assert.equal(dataset.buildMeasuredFps, '15.0', 'RAF rate must never replace engine FPS');
  assert.equal(reduced, 1);
  advance(6, 30);
  assert.equal(dataset.buildMeasuredFps, '30.0');
  assert.equal(reduced, 0, 'restore quality while the cap remains enabled');
  advance(6, 0);
  assert.equal(dataset.buildMeasuredFps, '0.0');
  assert.equal(reduced, 1, 'stationary counter indicates a stalled renderer');
  preferences(30, false);
  assert.equal(reduced, 0);
  for (const nextState of ['menu', 'debrief', 'paused', 'loading', 'gameplay']) {
    state = nextState;
    sandbox.document.hidden = state === 'gameplay';
    const before = reads;
    advance(1, 0);
    assert.equal(reads, before, 'skip unavailable native frames');
    assert.equal(queue.size, 0);
    assert.equal(dataset.buildMeasuredFps, undefined);
  }
  sandbox.document.hidden = false;
  preferences(60, false);
  assert.equal(cap, 60);
  advance(3, 45);
  assert.equal(dataset.buildMeasuredFps, '45.0');
  cap = 30; // Native menu edit.
  advance(3, 30);
  assert.equal(dataset.buildTargetFps, '30');
  assert.equal(dataset.buildMeasuredFps, '30.0');
  count = 0;
  advance(3, 12);
  assert.equal(dataset.buildMeasuredFps, '12.0', 'reset counters start a fresh window');
  assert.equal(reduced, 0, 'disabled quality cannot adjust detail');
  if (variant === 'blood') await session.exit(false);
  else session.recovery('paused', 'context lost');
  assert.equal(queue.size, 0, 'stop the controller on native shutdown and graphics loss');
  assert.equal(dataset.buildMeasuredFps, undefined);
  console.log(variant + ' passed ' + dataset.buildFpsSource + ' FPS, quality, visibility, reset and shutdown checks.');
}

(async () => {
  for (const variant of ['blood', 'duke3d']) {
    await test(variant, false);
    await test(variant, true);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
