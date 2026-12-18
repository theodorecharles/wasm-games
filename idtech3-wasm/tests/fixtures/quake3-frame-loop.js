'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

function clientGlue() {
  if (process.env.QUAKE3_CLIENT_GLUE) return fs.readFileSync(process.env.QUAKE3_CLIENT_GLUE, 'utf8');
  const root = path.resolve(__dirname, '../..');
  const input = path.join(root, '.sources/quakejs/build/ioquake3.js');
  if (!fs.existsSync(input)) return null;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'q3-hooks-'));
  try {
    const output = path.join(dir, 'ioquake3.js');
    execFileSync(process.execPath, [path.join(root, 'games/quake3/scripts/rewrite-quakejs.js'), input, output]);
    return fs.readFileSync(output, 'utf8');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

// Run just these two functions from the generated client. No loader, PAKs,
// sockets or engine startup. Count actual dispatches separately from GL calls.
function runtime(Module, js) {
  let calls = 0;
  if (js === null) {
    console.log('QuakeJS glue not installed. Testing callbacks only.');
    return { iterate() {
      if (Module.preMainLoop() !== false) { calls++; Module.postMainLoop(); }
      return calls;
    } };
  }

  const loop = js.indexOf('function _emscripten_set_main_loop(');
  const end = js.indexOf('\n  function _SDL_Quit()', loop);
  const close = js.lastIndexOf('},close:function (stream) {', js.indexOf('FS.closeStream(stream.fd);'));
  const seek = js.indexOf('},llseek:function (stream, offset, whence)', close);
  assert.ok(loop > 0 && end > loop && close > 0 && seek > close, 'QuakeJS glue hooks moved');
  let pending, rendered = 0;
  const env = {
    Module, ABORT: false, FS: { closeStream() {} },
    Browser: { mainLoop: { queue: [] }, requestAnimationFrame(callback) {
      assert.ok(!pending, 'second animation loop scheduled');
      pending = callback;
    } },
    Runtime: { dynCall() { calls++; } },
    GL: { newRenderingFrameStarted() { rendered++; } }
  };
  vm.runInNewContext(js.slice(loop, end) + '\n_emscripten_set_main_loop(1, 0, 0);', env);
  return {
    iterate() {
      const tick = pending;
      pending = null;
      tick();
      assert.equal(rendered, calls, 'skipped frame allocated a new GL buffer');
      return calls;
    },
    close: vm.runInNewContext('({' + js.slice(close + 2, seek) + '}}).close', env)
  };
}

// The release can still be built with 0.9.6's original RAF-based controller.
// Exercise the new native counter too when testing a matching framework build.
function testQuality(file, configure, iterate, document) {
  let pending;
  const env = {
    requestAnimationFrame(fn) { pending = fn; return 1; },
    cancelAnimationFrame() { pending = undefined; },
    document,
    performance: { now: () => document.timeline.currentTime }
  };
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), env, { filename: file });
  const controller = env.WasmGameFramework.createQualityController(configure(60));
  controller.start();
  // 120 browser callbacks per second, 30 completed frames while under load.
  function simulate(seconds, stride) {
    for (let i = 0; i < 120 * seconds; i++) {
      document.timeline.currentTime += 1000 / 120;
      if (i % stride === 0) iterate();
      pending(document.timeline.currentTime);
    }
    return controller.state().profile;
  }
  assert.equal(simulate(15, 4), 'performance', 'measure native frames under load');
  assert.equal(simulate(4, 1), 'performance', 'short bursts are not sustained recovery');
  assert.equal(simulate(26, 1), 'balanced', 'recover to the selected ceiling at capped FPS');
  controller.stop();
  assert.equal(pending, undefined);
  console.log('Quake III shared quality controller stepped down and recovered within the selected limit');
}

module.exports = async function testHooks({ adapter, engine, context, document, cvars, tick }) {
  const { iterate, close } = runtime(engine, clientGlue());
  const data = document.documentElement.dataset;
  document.timeline = { currentTime: 0 };
  const configure = (targetFps, qualityProfile = 'balanced', dynamicQuality = true) => {
    adapter.preferencesChanged({ targetFps, qualityProfile, dynamicQuality, playerName: 'Example' });
    return context.quality.config;
  };
  const count = context.quality.config.getFrameCount;
  assert.equal(count(), null, 'ignore loading time');
  await tick({ ui_nativeMenu: 1 });
  assert.equal(count(), null, 'ignore menu frames');
  await tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  assert.equal(count(), 0);
  const simulate = refresh => {
    const before = count();
    for (let i = 0; i < refresh * 5; i++) {
      document.timeline.currentTime += 1000 / refresh;
      assert.equal(iterate(), count(), 'framework counter includes only completed native calls');
    }
    return count() - before;
  };
  for (const refresh of [60, 90, 120, 144]) {
    for (const target of [30, 60, 120]) {
      const config = configure(target);
      assert.equal(config.targetFps, target);
      assert.equal(cvars.get('com_maxfps'), String(target));
      assert.equal(data.q3TargetFps, String(target));
      const expected = Math.min(target, refresh);
      const calls = simulate(refresh);
      assert.ok(Math.abs(calls - expected * 5) <= 1, refresh + ' Hz target ' + target + ' completed ' + calls);
      assert.ok(Math.abs(Number(data.q3MeasuredFps) - expected) <= 1, 'unexpected FPS ' + data.q3MeasuredFps);
    }
  }
  document.timeline.currentTime += 60000;
  assert.equal(simulate(144), 600, 'no catch-up after long stalls');
  const balanced = configure(60);
  assert.deepEqual([...balanced.profiles], ['balanced', 'performance']);
  balanced.apply('performance');
  assert.equal(cvars.get('r_lodbias'), '2');
  const performance = configure(60, 'performance');
  assert.deepEqual([...performance.profiles], ['performance']);
  assert.equal(performance.initialIndex, 0);
  const high = configure(30, 'high', false);
  assert.deepEqual([...high.profiles], ['high', 'balanced', 'performance']);
  assert.equal(high.enabled, false);
  assert.equal(cvars.get('r_lodbias'), '0');
  assert.equal(cvars.get('r_picmip'), '0');
  assert.equal(cvars.get('r_subdivisions'), '4');
  assert.equal(data.q3QualityProfile, 'high');
  console.log('Quake III passed 12 refresh/target combinations and profile bounds');
  if (process.env.QUAKE3_QUALITY_FRAMEWORK) {
    testQuality(process.env.QUAKE3_QUALITY_FRAMEWORK, configure, iterate, document);
  }
  await tick({ ui_nativeMenu: 1, cl_paused: 1 });
  assert.equal(count(), null, 'ignore paused frames');

  if (!close) return;
  let dirty = 0, saves = 0;
  context.persistence.markDirty = () => { dirty++; };
  context.persistence.save = async () => { saves++; return [true]; };
  const cfg = { path: '/save/quake3/baseq3/q3config.cfg', fd: 4, flags: 1, stream_ops: {} };
  close({ ...cfg, flags: 0 });
  close({ ...cfg, path: '/save/quake3-other/test.cfg' });
  close({ ...cfg, path: '/base/baseq3/test.cfg' });
  assert.throws(() => close({ ...cfg, stream_ops: { close() { throw new Error('write failed'); } } }), /write failed/);
  assert.equal(dirty, 0);
  close({ ...cfg, flags: 2, path: '/save/quake3/baseq3/other.dat' });
  assert.equal(dirty, 1);
  assert.equal(saves, 0, 'non-config writes are debounced');
  close(cfg);
  await new Promise(setImmediate);
  assert.equal(dirty, 2);
  assert.equal(saves, 1);
  assert.equal(data.q3PersistenceSaves, '1');
  context.persistence.save = async () => { throw new Error('disk full'); };
  close(cfg);
  await new Promise(setImmediate);
  assert.equal(data.q3Persistence, 'failed');
  assert.equal(data.q3PersistenceSaves, '1');
  console.log('Generated QuakeJS FS.close handles writable native configs, save errors and unrelated paths');
};

module.exports.clientGlue = clientGlue;
