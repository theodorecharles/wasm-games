import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import regression from './adapter-regressions.js';
import { withFrameCounter } from '../scripts/stage-side-controller.mjs';

const read = name => fs.readFileSync(new URL('../' + name, import.meta.url), 'utf8');
const framework = createRequire(import.meta.url)((process.env.WASM_FRAMEWORK_DIR ||
  process.env.WASM_GAME_FRAMEWORK_ROOT || fileURLToPath(new URL('../../../wasm-game-framework', import.meta.url))) + '/dist/wasm-game-framework.js');

test('native GameUI publisher distinguishes dialog actions, visibility, modal overlays and invalidations', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'source-menu-'));
  t.after(() => fs.rmSync(temp, { recursive: true }));
  const executable = path.join(temp, 'menu');
  execFileSync('c++', ['-std=c++11', fileURLToPath(new URL('./menu-target.cpp', import.meta.url)), '-o', executable]);
  execFileSync(executable);
});

async function setup(size, variant = 'hl2') {
  const heap = new Int32Array(new SharedArrayBuffer(16384)), events = new EventTarget(), states = [], dataset = {};
  const canvas = { width: 1280, height: 720 };
  const document = { querySelector: () => canvas, documentElement: { dataset }, activeElement: canvas };
  const recipe = variant === 'hl2' ? 'goty-2014-plus-legacy-shaders-v1'
    : variant === 'lostcoast' ? 'steam-lostcoast-legacy-base-v1' : 'steam-episodes-legacy-base-v1';
  const app = regression.fixture(read('web/game-adapter.js'), { variants: { [variant]: {version: recipe} } }, {
    recipe, owner: { [variant + '/gameinfo.txt']: 'gameinfo' },
    events, document, devicePixelRatio: size?.dpr,
    native: { sourceWasmRuntime: 'pthread-side-module-v1', HEAP32: heap, HEAPU8: new Uint8Array(heap.buffer) },
    onMain(module) {
      heap.set([0x53574231, 1, 16, 512, 0, 0, 0, 0], 16);
      module.sourceWasmBridgeReady(64, 8224, 1);
    }
  });
  app.context.variant = variant;
  app.context.persistence.root = '/save/' + variant;
  const settings = { qualityProfile: size?.profile ?? 'quality', targetFps: 60, dynamicQuality: true, playerName: 'Test' };
  app.context.framework.createQualityController = framework.createQualityController;
  app.context.preferences.values = () => settings;
  app.context.setEngineState = (state, options) => states.push({ state, options });
  if (size) {
    app.context.config = { displayMode: 'dynamic', nativeManaged: true, profiles: size.profiles };
    app.adapter.resize({ displayMode: 'dynamic', requestedWidth: size.width, requestedHeight: size.height });
  }
  await app.init(); await app.start();
  const module = app.modules[0];
  let sequence = 0;
  function state(code) { assert.ok(module.sourceWasmState(++sequence, code, code === 3 ? 1 : 0)); }
  function pointer(pressed, x = 710, id = 21, trusted = true) {
    app.adapter.pointerButton({ pressed, x, y: 483, button: 0, inside: true },
      { isTrusted: trusted, isPrimary: true, type: pressed ? 'pointerdown' : 'pointerup', pointerId: id });
  }
  function consume() {
    const sent = [];
    while (heap[21] !== heap[20]) {
      const offset = 24 + (heap[21] % 16) * 128;
      sent.push([heap[offset], Buffer.from(heap.buffer, (offset + 2) * 4, heap[offset + 1]).toString()]);
      module.sourceWasmCommandResult(++heap[21], 1);
    }
    return sent;
  }
  state(2);
  consume();
  return { ...app, events, states, state, pointer, module, consume, dataset, settings, document, canvas };
}

test('free cursor movement and the capture click do not act in game, while VGUI and releases still work', async () => {
  for (const game of ['hl2', 'episodic', 'ep2', 'lostcoast', 'portal']) {
    const { events, canvas, state, document } = await setup(undefined, game);
    function blocked(type, target = canvas, stamp = 1000) {
      const event = new Event(type);
      Object.defineProperty(event, 'target', { value: target });
      Object.defineProperty(event, 'timeStamp', { value: stamp });
      let stopped = false;
      event.stopPropagation = () => { stopped = true; };
      events.dispatchEvent(event);
      return stopped;
    }
    assert.equal(blocked('mousemove'), false);
    state(3);
    for (const type of ['mousemove', 'mouseenter', 'mouseleave', 'mousedown']) {
      assert.equal(blocked(type), true);
      assert.equal(blocked(type, {}), false);
    }
    for (const type of ['pointermove', 'pointerdown', 'mouseup', 'click'])
      assert.equal(blocked(type), false);
    document.pointerLockElement = canvas;
    blocked('pointerlockchange', document, 56);
    assert.equal(blocked('mousemove', canvas, 61), false);
    assert.equal(blocked('mousemove', canvas, 55), true);
    assert.equal(blocked('mousemove', canvas, 62), false);
    assert.equal(blocked('mousemove'), false);
    assert.equal(blocked('mousedown'), false);
    document.pointerLockElement = null;
    blocked('pointerlockchange', document, 66);
    state(4);
    assert.equal(blocked('mousemove'), false);
    state(2);
    assert.equal(blocked('mouseenter'), false);
    assert.equal(blocked('mousedown'), false);
  }
});

test('trusted Enter requires a current accepted load and a native loading transition', async () => {
  const { adapter, canvas, document, events, module, state, tick } = await setup();
  // Node's Event.isTrusted and target are read-only. Feed browser-like
  // records directly to the adapter's keyboard listener through this event.
  function key(overrides = {}) {
    const event = new Event('keydown');
    for (const [name, value] of Object.entries({ isTrusted: true, key: 'Enter', target: canvas, ...overrides }))
      Object.defineProperty(event, name, { value });
    events.dispatchEvent(event);
  }
  const accept = stamp => module.sourceWasmMenuTarget({ kind: 'loadAccepted', stamp });
  assert.equal(accept(0), false);
  key(); state(1); assert.equal(adapter.readCaptureIntent(), false);
  state(2);
  for (const override of [{ repeat: true }, { ctrlKey: true }, { isTrusted: false }, { target: {} },
                          { isComposing: true }, { key: 'Escape' }]) {
    key(override); assert.equal(accept(0), false);
  }
  key(); assert.equal(accept(1), false); assert.equal(accept(0), true);
  assert.equal(accept(0), false);
  assert.equal(adapter.readCaptureIntent(), false, 'must not capture the load menu');
  key({ key: 'ArrowUp' }); state(1); assert.equal(adapter.readCaptureIntent(), false);
  state(2); key(); assert.ok(accept(0));
  document.activeElement = {}; state(1); assert.equal(adapter.readCaptureIntent(), false);
  document.activeElement = canvas;
  state(2); key(); assert.ok(accept(0)); tick(501); state(1); assert.equal(adapter.readCaptureIntent(), false);
  state(2); key(); events.dispatchEvent(new Event('keyup')); tick(60); assert.ok(accept(561));
  tick(296); state(1); assert.equal(adapter.readCaptureIntent(), true);
  tick(15000); state(3); assert.equal(adapter.readCaptureIntent(), true);
  state(2); assert.equal(adapter.readCaptureIntent(), false);
  state(1); assert.equal(adapter.readCaptureIntent(), false, 'the accepted load was already consumed');
});

test('native Play, Load and Resume targets issue a trusted rising edge and retain intent through loading', async () => {
  for (const action of [1, 2, 3]) {
    const { module, adapter, pointer, state, tick } = await setup();
    assert.ok(module.sourceWasmMenuTarget(1, action, 666, 470, 840, 500, 0));
    pointer(true);
    assert.equal(adapter.readCaptureIntent(), false);
    if (action === 2) state(1); // A pressed action can start before release.
    pointer(false);
    assert.equal(adapter.readCaptureIntent(), true);
    assert.equal(adapter.readEngineState(), action === 2 ? 'loading' : 'menu');
    if (action !== 2) state(1);
    tick(20000);
    assert.equal(adapter.readCaptureIntent(), true);
    state(3); assert.equal(adapter.readEngineState(), 'gameplay');
    state(2); assert.equal(adapter.readCaptureIntent(), false);
    pointer(true); pointer(false);
    assert.equal(adapter.readCaptureIntent(), false, 'the previous menu target cannot be reused');
  }
});

test('HL2 keeps an existing gameplay lock across loading and releases it for VGUI or cancellation', async () => {
  const { adapter, state, states, canvas, document, events, tick } = await setup();
  state(3);
  document.pointerLockElement = canvas;
  adapter.inputCaptureChanged(true);
  state(1);
  tick(15000);
  assert.equal(adapter.readCaptureIntent(), true);
  assert.equal(states.at(-1).options, undefined, 'no new pointer request');
  state(3);
  assert.equal(adapter.readCaptureIntent(), true);
  state(1);
  events.dispatchEvent(Object.assign(new Event('keydown'), { key: 'Escape' }));
  assert.equal(adapter.readCaptureIntent(), false);
  state(3); state(1);
  events.dispatchEvent(new Event('blur'));
  assert.equal(adapter.readCaptureIntent(), false);
  state(3); state(1);
  adapter.inputCaptureChanged(false);
  assert.equal(adapter.readCaptureIntent(), false);
  state(3); adapter.inputCaptureChanged(true); state(1); state(2);
  assert.equal(adapter.readCaptureIntent(), false);
});

test('loading cannot acquire a missing lock or retain capture outside focused Source gameplay', async () => {
  const { adapter, canvas, context, document, state } = await setup();
  const check = () => { state(3); state(1); assert.equal(adapter.readCaptureIntent(), false); };
  check();
  document.pointerLockElement = canvas;
  check();
  adapter.inputCaptureChanged(true);
  document.pointerLockElement = {};
  check();
  document.pointerLockElement = canvas;
  document.hidden = true;
  check();
  document.hidden = false;
  document.hasFocus = () => false;
  check();
  document.hasFocus = () => true;
  state(2); state(1);
  assert.equal(adapter.readCaptureIntent(), false);
  context.variant = 'portal';
  state(3); state(1); assert.equal(adapter.readCaptureIntent(), true);
  context.variant = 'unsupported';
  check();
});

test('capture rejects stale, canceled, replaced, unrelated, mismatched and untrusted clicks', async () => {
  const { module, adapter, events, pointer, tick, state, states } = await setup();
  const target = (serial, action = 1, stamp = 0) => module.sourceWasmMenuTarget(serial, action, 666, 470, 840, 500, stamp);
  const noCapture = () => assert.equal(adapter.readCaptureIntent(), false);
  assert.equal(target(1, 4), false);
  pointer(true); pointer(false); noCapture();
  assert.ok(target(2)); pointer(true); target(3, 2); pointer(false); noCapture();
  assert.equal(target(2), false);
  pointer(true); pointer(false, 840); noCapture();
  pointer(true, 665); pointer(false); noCapture();
  pointer(true); pointer(false, 710, 12); noCapture();
  pointer(true); pointer(false, 710, 21, false); noCapture();
  pointer(true); events.dispatchEvent(Object.assign(new Event('pointercancel'), { pointerId: 21 }));
  pointer(false); noCapture();
  pointer(true); assert.ok(target(4, 0)); pointer(false); noCapture();
  target(5); tick(550); pointer(true); pointer(false); noCapture();
  target(6, 1, 550); pointer(true); pointer(false);
  assert.equal(adapter.readCaptureIntent(), true);
  tick(2000); noCapture(); assert.equal(states.at(-1).state, 'menu');
  target(7, 1, 2550); pointer(true); pointer(false); state(1);
  events.dispatchEvent(Object.assign(new Event('keydown'), { key: 'Escape' }));
  noCapture();
  state(2); pointer(true); pointer(false); state(1);
  noCapture(); assert.equal(states.at(-1).options, undefined);
  tick(800); state(3); assert.equal(states.at(-1).options, undefined);
  state(2); pointer(true); pointer(false); state(3);
  assert.equal(states.at(-1).options.capture, true);
  assert.equal(states.at(-1).options.event.type, 'pointerup');
});

test('presentation import wrapper preserves unrelated symbols and counts only returned native swaps', () => {
  const messages = [], symbol = () => 9;
  const code = read('scripts/side-module-pre.js') + `
  globalThis.get = prop => {
    if (prop in wasmImports && !wasmImports[prop].stub) {
      var res = wasmImports[prop];
      return res;
    }
  };`;
  const scope = { self: new EventTarget(), Module: {}, ENVIRONMENT_IS_PTHREAD: true, postMessage: msg => messages.push(msg),
    wasmImports: { unchanged: symbol, SDL_GL_SwapWindow(value) { if (!value) throw Error('failed'); return value; } } };
  assert.throws(() => withFrameCounter(code + code), /Unexpected/);
  const patched = withFrameCounter(code);
  assert.throws(() => withFrameCounter(patched), /Unexpected/);
  vm.runInNewContext(patched, scope);
  assert.equal(scope.get('unchanged'), symbol);
  const swap = scope.get('SDL_GL_SwapWindow');
  assert.throws(() => swap(0), /failed/); assert.equal(messages.length, 0);
  assert.equal(swap(1), 1); assert.equal(swap(2), 2);
  assert.equal(messages.length, 1);
  assert.equal(messages[0].handler, 'sourceWasmFrameClock');
  assert.equal(Atomics.load(new Int32Array(messages[0].args[0]), 0), 2);
});

test('actual framework quality controller samples native gameplay only and restores effects safely', async t => {
  const callbacks = new Map();
  let handle = 0, now = 12000;
  global.requestAnimationFrame = callback => { callbacks.set(++handle, callback); return handle; };
  global.cancelAnimationFrame = id => callbacks.delete(id);
  t.after(() => { delete global.requestAnimationFrame; delete global.cancelAnimationFrame; });
  const { state, module, adapter, settings, dataset, consume } = await setup();
  const clock = new Int32Array(new SharedArrayBuffer(4));
  function advance(seconds, fps) {
    for (let i = 0; i < seconds * 2; i++) {
      Atomics.add(clock, 0, fps / 2);
      now += 500;
      for (const [id, callback] of [...callbacks]) {
        callbacks.delete(id); callback(now);
      }
    }
  }
  assert.equal(module.sourceWasmFrameClock(new ArrayBuffer(4)), false);
  assert.ok(module.sourceWasmFrameClock(clock.buffer));
  assert.equal(module.sourceWasmFrameClock(clock.buffer), false);
  advance(4, 0); assert.deepEqual(consume(), []);
  state(3); advance(3, 24);
  assert.equal(dataset.sourceNativeFps, '24.0');
  assert.deepEqual(consume(), [[1, 'r_WaterDrawReflection 0\nr_drawmodeldecals 1']]);
  advance(4, 0); assert.deepEqual(consume(), [], 'cooldown');
  advance(6, 0);
  assert.deepEqual(consume(), [[1, 'r_WaterDrawReflection 0\nr_drawmodeldecals 0']]);
  advance(10, 60);
  assert.deepEqual(consume(), [[1, 'r_WaterDrawReflection 0\nr_drawmodeldecals 1']]);
  adapter.preferencesChanged({ ...settings, dynamicQuality: false });
  assert.deepEqual(consume(), [[1, 'r_WaterDrawReflection 1\nr_drawmodeldecals 1']]);
  advance(15, 10); assert.deepEqual(consume(), []);
  adapter.preferencesChanged(settings);
  advance(4, 10); assert.equal(consume().length, 1);
  state(2);
  assert.equal(callbacks.size, 0); assert.equal(dataset.sourceNativeFps, undefined);
  assert.deepEqual(consume(), [[1, 'r_WaterDrawReflection 1\nr_drawmodeldecals 1']]);
  state(3); module.sourceWasmGraphicsLost();
  assert.equal(callbacks.size, 0); assert.equal(dataset.sourceDynamicDetail, undefined);
});

test('a native Save dialog click may resume via paused without capturing confirmation or Cancel', async () => {
  for (const action of ['return', 'expired', 'blur', 'menu', 'loading']) {
    const { adapter, canvas, events, state, states, tick } = await setup();
    const detail = { x: 727, y: 565, button: 0, inside: true };
    const click = { isTrusted: true, isPrimary: true, target: canvas, pointerId: 7 };
    const up = { ...click, type: 'pointerup' };
    adapter.pointerButton({ ...detail, pressed: true }, { ...click, type: 'pointerdown' });
    adapter.pointerButton({ ...detail, pressed: false }, up);
    assert.equal(adapter.readCaptureIntent(), false);
    state(4);
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(states.at(-1).options, undefined);
    if (action === 'expired') tick(501);
    if (action === 'blur') events.dispatchEvent(new Event('blur'));
    if (action === 'menu') state(2);
    if (action === 'loading') state(1);
    tick(22); state(3);
    if (action === 'return') {
      assert.equal(states.at(-1).options.capture, true);
      assert.equal(states.at(-1).options.event, up);
    } else assert.equal(states.at(-1).options, undefined);
    state(2); state(4); state(3);
    assert.equal(states.at(-1).options, undefined);
  }
});

test('HL2 uses physical viewport pixels and defers a burst of resizes to the Source thread', async () => {
  const { adapter, module, state, canvas, tick, consume, dataset } = await setup({ width: 960, height: 540, dpr: 2 });
  const viewport = (w, h) => adapter.resize({displayMode: 'dynamic', requestedWidth: w, requestedHeight: h});
  assert.equal(dataset.sourceResolution, '1920x1080');
  assert.deepEqual([canvas.width, canvas.height], [1920,1080]);
  const arg = flag => module.launchArgs[module.launchArgs.indexOf(flag) + 1];
  assert.deepEqual([arg('-w'), arg('-h')], ['1920','1080']);

  // Engine reports do not leave any resize work queued while loading.
  state(1);
  viewport(1173,707);
  tick();
  assert.deepEqual(consume(), []);
  state(3);
  viewport(1500,925);
  viewport(1280,720);
  tick();
  assert.deepEqual(consume(), [[1, 'mat_setvideomode 2560 1440 1']]);
  assert.deepEqual([canvas.width,canvas.height], [1920,1080]);
  assert.equal(dataset.sourceResolution,'1920x1080');

  // Simulate a worker update to the transferred placeholder.
  viewport(2200,1237.5);
  viewport(0,0);
  tick();
  assert.deepEqual(consume(), []);
  canvas.width=2560; canvas.height=1440;
  tick();
  assert.equal(dataset.sourceResolution,'2560x1440');
  assert.deepEqual(consume(), [[1, 'mat_setvideomode 3840 2160 1']]);
  canvas.width=3840; canvas.height=2160;
  tick();
  assert.equal(dataset.sourceResolution,'3840x2160');
  viewport(2400,1350);
  tick();
  assert.deepEqual(consume(), []);
});

test('a resize deferred by a full command ring retries on acknowledgement and uses the latest size', async () => {
  const { adapter, tick, consume, canvas, dataset } = await setup({ width: 960, height: 540, dpr: 1 });
  for (let i = 0; i < 16; ++i) assert.equal(adapter.execClientCmd('version'), true);
  assert.equal(adapter.execClientCmd('version'), false);
  adapter.resize({ displayMode: 'dynamic', requestedWidth: 1280, requestedHeight: 720 });
  tick();
  adapter.resize({ displayMode: 'dynamic', requestedWidth: 1920, requestedHeight: 1080 });
  tick();
  assert.equal(dataset.sourceResolution, '960x540');
  assert.deepEqual(consume(), Array.from({ length: 16 }, () => [1, 'version']));
  tick();
  assert.deepEqual(consume(), [[1, 'mat_setvideomode 1920 1080 1']]);
  canvas.width = 1920;
  canvas.height = 1080;
  tick();
  assert.equal(dataset.sourceResolution, '1920x1080');
  assert.deepEqual(consume(), []);
});

test('dynamic video keeps native menu bounds in sync and ignores invalid sizes', async () => {
  const { adapter, module, state, tick, consume, dataset, canvas } = await setup({width: 1920,height: 1080,dpr:1});
  assert.equal(module.sourceWasmMenuTarget(19, 1, 1330, 787, 1570, 834, 0),true);
  assert.equal(module.sourceWasmMenuTarget(20, 1, 1330, 787, 1930, 834, 0),false);
  for (const value of [-1,1,0,NaN,Infinity,'400;quit']) adapter.resize({ displayMode: 'dynamic', requestedWidth:value, requestedHeight:500 });
  tick();
  assert.deepEqual(consume(), []);
  adapter.resize({displayMode:'dynamic',requestedWidth:320,requestedHeight:200});
  tick();
  assert.deepEqual(consume(), [[1,'mat_setvideomode 768 480 1']]);
  canvas.width=768;canvas.height=480;
  tick();
  assert.equal(dataset.sourceResolution, '768x480');
  state(2);
  assert.equal(module.sourceWasmMenuTarget(21,1,825,30,910,64,300),false);
});

for (const variant of ['hl2', 'episodic', 'ep2', 'lostcoast']) {
  test(variant + ' keeps fixed-pixel menus readable and restores full gameplay after loading', async () => {
    const { state, tick, consume, canvas, dataset, adapter } = await setup({
      width:1280, height:720, dpr:3, profile:'ultra', profiles:[{value:'ultra'}]
    }, variant);
    const resized = (w,h) => {
      tick();
      assert.deepEqual(consume(), [[1, `mat_setvideomode ${w} ${h} 1`]]);
      Object.assign(canvas, {width:w, height:h});
      tick();
      assert.equal(dataset.sourceResolution, w + 'x' + h);
      assert.deepEqual(consume(), []);
    };
    assert.equal(dataset.sourceResolution, '3840x2160');
    resized(1280,720);
    state(1);
    tick();
    assert.deepEqual(consume(), [], 'resolution changes wait for the loading screen to finish');
    state(3);
    resized(3840,2160);
    state(4);
    state(3);
    tick();
    assert.deepEqual(consume(), [], 'a brief pause needs no video mode change');
    state(2);
    adapter.resize({displayMode:'dynamic', requestedWidth:960, requestedHeight:720});
    resized(960,720);
    state(3);
    resized(2880,2160);
  });
}

test('menu scaling respects small windows and caps large desktop dialogs at 1080p', async () => {
  const { state, tick, consume, canvas, adapter } = await setup({width:3840, height:2160, dpr:1}, 'ep2');
  tick();
  assert.deepEqual(consume(), [[1, 'mat_setvideomode 1920 1080 1']]);
  Object.assign(canvas, {width:1920, height:1080});
  state(3);
  adapter.resize({displayMode:'dynamic', requestedWidth:800, requestedHeight:600});
  tick();
  assert.deepEqual(consume(), [[1, 'mat_setvideomode 800 600 1']]);
  Object.assign(canvas, {width:800, height:600});
  state(2);
  tick();
  assert.deepEqual(consume(), []);
});

test('a fixed-size Source build keeps its original resolution when resized', async () => {
  const { adapter, tick, consume, canvas, dataset } = await setup();
  adapter.resize({ displayMode: 'dynamic', requestedWidth: 2560, requestedHeight: 1440 });
  tick();
  assert.deepEqual(consume(), []);
  assert.equal(dataset.sourceResolution, undefined);
  assert.deepEqual([canvas.width,canvas.height], [1280,720]);
});

for (const variant of ['episodic', 'ep2', 'lostcoast']) {
  test(variant + ' launches Ultra on its own save root and resizes during play', async () => {
    const { adapter, canvas, module, dataset, state, tick, consume } = await setup({
      width: 960, height: 540, dpr: 2, profile: 'ultra', profiles: [{ value: 'ultra' }]
    }, variant);
    const arg = flag => module.launchArgs[module.launchArgs.indexOf(flag) + 1];
    assert.equal(arg('-game'), variant);
    assert.equal(arg('+fs_homepath'), '/save/' + variant);
    assert.equal(arg('+mat_hdr_level'), '2');
    assert.equal(dataset.sourceResolution, '1920x1080');
    state(3);
    adapter.resize({ displayMode: 'dynamic', requestedWidth: 1920, requestedHeight: 1080 });
    tick();
    assert.deepEqual(consume(), [[1, 'mat_setvideomode 3840 2160 1']]);
    assert.equal(dataset.sourceResolution, '1920x1080');
    Object.assign(canvas, { width: 3840, height: 2160 });
    tick();
    assert.equal(dataset.sourceResolution, '3840x2160');
  });
}

test('only a packaged HL2 Ultra profile requests HDR at launch and passes the reviewed profile', async () => {
  for (const include of [true,false]) {
    const { adapter,module,settings,consume } = await setup({
      width:1280,height:720,dpr:1,profile:'ultra',profiles:include ? [{value:'ultra'}] : []
    });
    const arg = flag => module.launchArgs[module.launchArgs.indexOf(flag)+1];
    assert.equal(arg('+mat_hdr_level'), include ? '2' : '0');
    assert.equal(arg('+mat_picmip'), include ? '-1' : '0');
    assert.equal(arg('+mat_antialias'), '0');
    adapter.preferencesChanged({ ...settings,playerName:'Test 2' });
    assert.deepEqual(consume(), [[2,'Test 2\n' + (include ? 'ultra' : 'default')]]);
    adapter.preferencesChanged({ ...settings,qualityProfile:'quality' });
    assert.deepEqual(consume(), [[2,'Test\nquality']]);
  }
});
