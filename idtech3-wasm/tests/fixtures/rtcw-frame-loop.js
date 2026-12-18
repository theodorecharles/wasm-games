'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Exercise the actual hook order and return-false semantics in each generated
// client without evaluating its game loader, fetching PAKs or entering main.
function runIteration(suffix, module) {
  const override = process.env[`RTCW_${suffix.toUpperCase()}_GLUE`];
  const file = override || path.resolve(__dirname,
    '../../.sources/iortcw/web/sp/client', suffix, `iowolf${suffix}.js`);
  if (!override && !fs.existsSync(file)) {
    // Source-only checkouts still run the same timing assertions.
    console.log(`RTCW ${suffix} frame pacing: simulated callback order, glue not installed`);
    return callback => {
      if (module.preMainLoop?.() === false) return;
      callback();
      module.postMainLoop?.();
    };
  }
  const js = fs.readFileSync(file, 'utf8');
  const start = js.indexOf('var MainLoop = {');
  const end = js.indexOf('var _emscripten_set_main_loop_timing', start);
  assert.ok(start >= 0 && end > start && js.includes('MainLoop.init();'), file);
  const loop = vm.runInNewContext(js.slice(start, end) + '\nMainLoop.init(); MainLoop;', {
    Module: module, ABORT: false, callUserCallback: callback => callback(), checkStackCookie() {}
  }, { filename: file });
  console.log(`RTCW ${suffix} frame pacing: generated MainLoop from ${file}`);
  return callback => loop.runIter(callback);
}

module.exports = function testFramePacing({ suffix, adapter, document, quality, module, clock }) {
  const iterate = runIteration(suffix, module);
  const data = document.documentElement.dataset;
  const configure = (targetFps, dynamicQuality = false, qualityProfile = 'balanced') => {
    adapter.preferencesChanged({ targetFps, dynamicQuality, qualityProfile, playerName: 'Paloooz' });
  };
  function simulate(refresh, seconds) {
    let calls = 0;
    for (let i = 0; i < refresh * seconds; i++) {
      const timestamp = clock(1000 / refresh);
      if (document.timeline) document.timeline.currentTime = timestamp;
      iterate(() => calls++);
    }
    return calls;
  }

  assert.deepEqual(quality.at(-1), [1, 60]);
  for (const refresh of [60, 90, 120, 144]) {
    if (refresh === 120) document.timeline = {};
    for (const target of [30, 60, 120]) {
      configure(target);
      const expected = Math.min(refresh, target);
      const calls = simulate(refresh, 5);
      assert.ok(Math.abs(calls - expected * 5) <= 1, `${refresh} Hz, target ${target}: ${calls} iterations`);
      assert.equal(data.rtcwTargetFps, String(target));
      assert.ok(Math.abs(Number(data.rtcwMeasuredFps) - expected) <= 1,
        `${refresh} Hz, target ${target}: reported ${data.rtcwMeasuredFps}`);
    }
  }
  console.log(`RTCW ${suffix} passed 12 refresh/target combinations`);
  delete document.timeline;
  configure(30);
  simulate(120, 1);
  clock(60000);
  assert.equal(simulate(120, 1), 30, 'no catch-up after a long stall');
  configure(60, true);
  simulate(30, 6);
  assert.deepEqual(quality.at(-1), [0, 60], 'slow completed frames reduce detail');
  simulate(120, 13);
  assert.deepEqual(quality.at(-1), [1, 60], 'sustaining a capped target recovers detail');
  configure(60, true, 'performance');
  simulate(120, 14);
  assert.deepEqual(quality.at(-1), [0, 60], 'stay within the new quality ceiling');
  configure(60, false, 'high');
  simulate(30, 7);
  assert.deepEqual(quality.at(-1), [2, 60], 'fixed quality is preserved');
  configure(60);
};
