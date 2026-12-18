'use strict';

const assert = require('node:assert/strict');
const vm = require('node:vm');
const { clientGlue } = require('./quake3-frame-loop');

// Run only the pinned Cvar_Set and Cvar_Set2 functions. Put a single fake
// cvar in the lookup table. Stub string/heap access, not the latch logic.
function displaySetter(glue, { cvars, bytes, string, store, engine }) {
  const pending = new Map();
  const direct = engine._Cvar_Set;
  if (!glue) {
    // Fallback for a source checkout without the optional client installed.
    engine._Cvar_Set = (name, value) => {
      const key = string(name);
      if (pending.has(key) && cvars.get(key) !== string(value) && pending.get(key) === string(value)) return;
      pending.delete(key);
      direct(name, value);
    };
    return pending;
  }
  assert.ok(glue.includes('_Cvar_Set:kt,'));
  const get = name => {
    const start = glue.indexOf('function ' + name + '(');
    const end = glue.indexOf('function ', start + 10);
    assert.ok(start >= 0 && end > start, 'pinned QuakeJS cvar seam changed');
    return glue.slice(start, end);
  };
  const c = {};
  const compare = (a, b) => Number(string(a) !== string(b));
  const env = {
    a: bytes, c, g: {}, i: 0, sg: () => 0, da: Math.imul, t$: () => 0,
    k$: compare, VB: compare, ht: (_, v) => v, es() {}, is: v => store(string(v)),
    h$: v => Number(string(v)), oj: v => parseInt(string(v), 10)
  };
  const set = vm.runInNewContext(get('it') + '\n' + get('kt') + '\nkt', env);
  engine._Cvar_Set = (name, value) => {
    const key = string(name);
    if (!key.startsWith('r_') || !cvars.has(key)) return direct(name, value);
    const slot = 64;
    c[20479376 >> 2] = slot * 4; // hash bucket zero
    c[slot] = name;
    c[slot + 1] = store(cvars.get(key));
    c[slot + 3] = pending.has(key) ? store(pending.get(key)) : 0;
    c[slot + 4] = 32; // CVAR_LATCH
    set(name, value);
    cvars.set(key, string(c[slot + 1]));
    if (c[slot + 3]) pending.set(key, string(c[slot + 3]));
    else pending.delete(key);
  };
  return pending;
}

module.exports = async function testDisplay(game) {
  const { cvars, engine, env, context, adapter, document, listeners, tick, wake, store } = game;
  const glue = clientGlue();
  const pending = displaySetter(glue, game);
  const data = document.documentElement.dataset;
  const canvas = context.elements.canvas;
  const resizes = [];
  env.GLctx = { VIEWPORT: 2978, getParameter: () => [0, 0, canvas.width, canvas.height] };
  engine.setCanvasSize = (width, height, suppressSDL) => {
    assert.equal(suppressSDL, true);
    assert.equal(cvars.get('r_customwidth'), String(width));
    assert.equal(cvars.get('r_customheight'), String(height));
    resizes.push([width, height]);
    Object.assign(canvas, { width, height });
  };

  // Saved dimensions can be queued even though the menu and canvas agree.
  cvars.set('r_customwidth', '1920');
  cvars.set('r_customheight', '1080');
  pending.set('r_customwidth', '1100');
  pending.set('r_customheight', '780');
  cvars.set('r_customPixelAspect', '1.2');
  pending.set('r_customPixelAspect', '1');
  engine._Cvar_Set(store('r_customPixelAspect'), store('1'));
  assert.equal(cvars.get('r_customPixelAspect'), '1.2', 'repeated pending writes do not take effect');
  pending.set('r_picmip', '2');
  await tick({ ui_nativeMenu: 1, r_mode: 3, r_picmip: 1 });
  assert.equal(pending.size, 0, 'menu must clear stale saved display latches');
  assert.equal(data.q3NativeMode, '-1');
  assert.equal(data.q3NativePixelAspect, '1');
  assert.equal(data.q3NativeProfileCvars, '1/1/8');
  assert.equal(data.q3NativeResolution, '1920x1080');
  for (const [key, expected] of Object.entries({ r_customwidth: '1920', r_customheight: '1080', r_customPixelAspect: '1' })) {
    assert.equal(env.args[env.args.indexOf(key) + 1], expected);
  }

  await tick({ ui_joinGameRequested: 1, ui_captureIntent: 1 });
  pending.set('r_customwidth', '1100');
  await wake();
  assert.equal(pending.size, 0, 'join must not inherit an old mode');
  assert.equal(cvars.get('ui_joinGameReady'), '1');
  context.quality.config.apply('performance');
  await tick({ ui_nativeMenu: 0, cg_wasmActive: 1, ui_joinGameIssued: 1, r_mode: 3,
    r_customwidth: 1100, r_customheight: 780, r_customPixelAspect: 1.2, r_picmip: 0, com_maxfps: 30 });
  assert.equal(data.q3NativeResolution, '1920x1080');
  assert.equal(data.q3NativeViewport, '0x0x1920x1080');
  assert.equal(data.q3Backbuffer, '1920x1080');
  assert.equal(data.q3NativePixelAspect, '1');
  assert.equal(data.q3NativeFpsLimit, '60');
  assert.equal(data.q3NativeProfileCvars, '2/2/16', 'retain the current adaptive profile');
  assert.equal(data.q3ResizeSerial, '0');
  assert.deepEqual(resizes, [], 'no extra SDL resize or restart just to correct stale cvars');

  pending.set('r_customwidth', '1100');
  pending.set('r_customheight', '780');
  for (const [requestedWidth, requestedHeight] of [[1100, 780], [1920, 1080]]) {
    adapter.resize({ requestedWidth, requestedHeight });
    await tick();
    assert.equal(data.q3NativeResolution, requestedWidth + 'x' + requestedHeight);
    assert.equal(data.q3Backbuffer, data.q3NativeResolution);
  }
  assert.deepEqual(resizes, [[1100, 780], [1920, 1080]]);
  assert.equal(data.q3ResizeSerial, '2');

  // Drive mocked delivery at a slower and a faster cadence than the cap.
  let wall = 0;
  env.performance = { now: () => wall };
  document.timeline = { currentTime: 0 };
  for (const hz of [30, 120]) {
    adapter.preferencesChanged({ targetFps: 60, qualityProfile: 'balanced', playerName: 'Example' });
    for (let i = 0; i <= hz; ++i) {
      wall = document.timeline.currentTime = i * 1000 / hz;
      if (engine.preMainLoop() === false) continue;
      wall += 4;
      engine.postMainLoop();
    }
    assert.equal(data.q3CallbacksFps, String(hz));
    assert.equal(data.q3MeasuredFps, String(Math.min(60, hz)));
    assert.equal(data.q3NativeStepMaxMs, '4.0');
    assert.equal(data.q3CallbackGapMaxMs, (1000 / hz).toFixed(1));
    assert.equal(data.q3PacingSkipped, String(Math.max(0, hz - 60)));
  }
  if (glue) assert.doesNotMatch(glue, /addEventListener\(['"]unload['"]/);
  assert.equal(typeof listeners.pagehide, 'function');
  await listeners.pagehide({ persisted: true });
  assert.equal(context.saved, true);
  assert.equal(context.paused, undefined);
  adapter.contextLost();
  for (const key of ['q3MeasuredFps', 'q3NativeResolution', 'q3CallbackGapMaxMs', 'q3NativeStepMaxMs']) {
    assert.equal(data[key], undefined);
  }
  console.log('Quake III passed stale mode, join, resize, pacing and pagehide checks (' +
    (glue ? 'generated Cvar_Set2' : 'mock Cvar_Set2') + ')');
};
