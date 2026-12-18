'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const client = fs.readFileSync(path.join(__dirname, '../web/js/client.js'), 'utf8');
const inputs = require('../web/js/etjs-input.js');

// Install the production input bridge in isolation. No fetch, game, or SDL.
function inputHarness(frameworkSource) {
  const keys = [], moves = [], looks = [], cursors = [];
  const callbacks = {}, commands = [];
  const cvars = { etjs_ingame: 1 };
  const listeners = {};
  const canvas = { focus() {}, style: {}, addEventListener() {} };
  const document = {
    getElementById: id => id === 'game-canvas' ? canvas : null,
    addEventListener() {}, activeElement: canvas, visibilityState: 'visible'
  };
  const window = {
    addEventListener(name, fn) { listeners[name] = fn; },
    MainLoop: { preMainLoop: [], postMainLoop: [] },
    ETJSInput: inputs,
    Module: {
      ccall(name, type, types, args) {
        if (name === 'Cbuf_AddText') commands.push(args[0]);
        return name === 'ETJS_CvarInt' ? cvars[args[0]] || 0 : 0;
      },
      _ETJS_KeyEvent(...args) { keys.push(args); },
      _ETJS_SetMove(...args) { moves.push(args); },
      _ETJS_AddLook(...args) { looks.push(args); },
      _ETJS_SetCursor(...args) { cursors.push(args); }
    }
  };
  const source = client.replace(/\}\)\(\);\s*$/,
    'playReady = true; bindQuakejsInput(); installFramePacing(); })();');
  const context = vm.createContext({
    window, document, performance: { now: () => window.now },
    console: { info() {}, error() {}, log() {} },
    requestAnimationFrame(fn) { callbacks[fn.name] = fn; return fn.name; },
    cancelAnimationFrame(name) { delete callbacks[name]; },
    setTimeout() {}
  });
  if (frameworkSource) {
    vm.runInContext(frameworkSource, context);
    window.WasmGameFramework = context.WasmGameFramework;
  }
  vm.runInContext(source, context);
  const adapter = window.ETJSGameAdapter;
  const frame = (actions = {}, deltaMs = 16) => adapter.controllerFrame({ actions, deltaMs });
  const key = (code, down) => listeners[down ? 'keydown' : 'keyup']({
    code, target: canvas, preventDefault() {}, stopImmediatePropagation() {}
  });
  return { adapter, frame, key, keys, moves, looks, cursors, cvars, listeners, document, window, callbacks, commands };
}

test('standard framework gamepads drive native movement, menus and disconnect cleanup', () => {
  const shell = require('../.generated/shared-shell/wasm-game-framework.js');
  const manifest = require('../web/wasm-game.json');
  const h = inputHarness();
  let poll;
  const pad = {
    id: 'test controller', index: 0, mapping: 'standard', connected: true,
    axes: [0.06, -1, 1, 0],
    buttons: Array.from({ length: 16 }, (_, i) => ({ pressed: i === 0, value: i === 0 ? 1 : 0 }))
  };
  const manager = shell.createControllerManager({
    ...manifest.controller, navigatorTarget: { getGamepads: () => [pad] },
    requestAnimationFrame(fn) { poll = fn; return 1; }, now: () => 100,
    onFrame: h.adapter.controllerFrame, onChange: h.adapter.controllerChanged
  });
  assert.equal(manager.start(), true);
  assert.deepEqual(h.moves.at(-1), [1, 0, 1]);
  poll(120);
  assert.deepEqual(h.looks.at(-1), [-5, 0]);
  h.cvars.etjs_limbo = 1;
  poll(140);
  assert.deepEqual(h.moves.at(-1), [0, 0, 0]);
  assert.deepEqual(h.keys, []);
  pad.buttons[0] = { value: 0 };
  pad.axes = [0, 0, 1, -1];
  for (let ms = 160; ms <= 1560; ms += 20) poll(ms);
  assert.deepEqual(h.cursors.at(-1), [639, 0]);
  pad.buttons[7] = { value: 0.95, pressed: true };
  poll(1580);
  assert.deepEqual(h.keys.at(-1), [178, 1]);
  pad.connected = false;
  poll(1600);
  assert.deepEqual(h.keys.at(-1), [178, 0]);
  assert.equal(manager.state().activeIndex, null);
  manager.stop();
});

test('adaptive quality uses completed frames, resets on hide and respects the chosen ceiling', () => {
  const h = inputHarness();
  h.adapter.preferencesChanged({ qualityProfile: '2', targetFps: 30, dynamicQuality: true });
  h.cvars.etjs_autoQuality = 1;
  let now = 10;
  h.window.__etjsFramesRendered = 0;
  const sample = frames => {
    h.callbacks.pumpMove(now);
    h.window.__etjsFramesRendered += frames;
    h.callbacks.monitorQuality(now);
    for (let i = 1; i < 6; i++) h.callbacks.monitorQuality(now + i * 500);
    now += 3000;
  };
  sample(0);
  sample(60);
  assert.equal(h.window.__etjsQuality.level, 2);
  h.document.visibilityState = 'hidden';
  sample(0);
  h.document.visibilityState = 'visible';
  sample(0);
  sample(60);
  assert.equal(h.window.__etjsQuality.level, 2);
  sample(60);
  assert.equal(h.window.__etjsQuality.level, 1);
  assert.equal(h.window.__etjsQuality.fps, 20);
  assert.ok(h.commands.includes('set etjs_quality 1\n'));
  for (let i = 0; i < 12; i++) sample(90);
  assert.equal(h.window.__etjsQuality.level, 2);
  assert.equal(h.window.__etjsQuality.targetFps, 30);
  assert.equal(h.window.__etjsQuality.fps, 30);
  h.cvars.etjs_autoQuality = 0;
  for (let i = 0; i < 6; i++) sample(1);
  assert.equal(h.window.__etjsQuality.level, 2);
});

function qualityHarness() {
  const source = fs.readFileSync(path.join(__dirname, '../.generated/shared-shell/wasm-game-framework.js'), 'utf8');
  const h = inputHarness(source);
  if (process.env.WOLFET_EXPECT_SAMPLER) {
    assert.equal(h.callbacks.tick ? 'framework' : 'legacy', process.env.WOLFET_EXPECT_SAMPLER);
  }
  h.cvars.etjs_autoQuality = 1;
  const tick = (time, frames) => {
    h.window.__etjsFramesRendered = frames;
    h.callbacks.pumpMove(time);
    const callbacks = [h.callbacks.tick, h.callbacks.monitorQuality].filter(Boolean);
    assert.equal(callbacks.length, 1, 'exactly one native sampler');
    callbacks[0](time);
  };
  return { ...h, tick };
}

test('120 Hz browser callbacks report 30 FPS when three of four ET loops are skipped', () => {
  const h = qualityHarness();
  const loop = h.window.MainLoop;
  h.adapter.preferencesChanged({ qualityProfile: '2', targetFps: 30, dynamicQuality: true });
  for (let i = 0; i <= 360; i++) {
    h.window.now = i * 1000 / 120;
    if (!loop.preMainLoop.some(fn => fn() === false)) loop.postMainLoop.forEach(fn => fn());
    h.tick(h.window.now, h.window.__etjsFramesRendered);
  }
  assert.equal(h.window.__etjsFramesRendered, 91, 'includes the baseline frame at t = 0');
  assert.equal(h.window.__etjsQuality.fps, 30);
  assert.equal(h.window.__etjsQuality.name, 'balanced');
});

test('framework quality follows ET completions, applies native profiles and never exceeds the user ceiling', () => {
  const h = qualityHarness();
  h.adapter.preferencesChanged({ qualityProfile: '2', targetFps: 60, dynamicQuality: true });
  assert.equal(h.window.__etjsQuality.targetFps, 60);
  // Two browser ticks a second, but 30 native completions each second.
  for (let i = 0; i <= 12; i++) h.tick(i * 500, i * 15);
  assert.equal(h.window.__etjsQuality.source, 'native');
  assert.equal(h.window.__etjsQuality.fps, 30);
  assert.equal(h.window.__etjsQuality.name, 'performance');
  assert.ok(h.commands.some(line => line.includes('set r_lodbias 1')));
  for (let i = 1; i <= 60; i++) h.tick(6000 + i * 500, 180 + i * 30);
  assert.equal(h.window.__etjsQuality.fps, 60);
  assert.equal(h.window.__etjsQuality.name, 'balanced');
  assert.ok(!h.commands.includes('set etjs_quality 3\n'));
  h.adapter.preferencesChanged({ dynamicQuality: false, targetFps: 120 });
  assert.equal(h.window.__etjsQuality.targetFps, 120);
  assert.ok(!h.callbacks.tick && !h.callbacks.monitorQuality);
  h.adapter.preferencesChanged({ dynamicQuality: true });
  h.tick(37000, 50);
  assert.equal(h.window.__etjsQuality.fps, null);
});

test('paused, hidden, loading and missing-counter intervals do not vote for a lower profile', () => {
  const h = qualityHarness();
  h.adapter.preferencesChanged({ qualityProfile: '2' });
  let ms = 0;
  function step(count) { h.tick(ms, count); ms += 500; }
  for (const cvar of ['etjs_uiopen', 'etjs_limbo', 'etjs_console', 'etjs_intermission', 'etjs_ingame']) {
    step(40);
    h.cvars[cvar] = cvar === 'etjs_ingame' ? 0 : 1;
    for (let i = 0; i < 14; i++) step(40);
    h.cvars[cvar] = cvar === 'etjs_ingame' ? 1 : 0;
  }
  h.document.visibilityState = 'hidden';
  for (let i = 0; i < 14; i++) step(40);
  h.document.visibilityState = 'visible';
  for (const count of [undefined, -1, NaN, 1.5]) {
    for (let i = 0; i < 14; i++) step(count);
  }
  step(500);
  step(0);
  ms += 5000;
  step(0);
  assert.equal(h.window.__etjsQuality.fps, null);
  assert.equal(h.window.__etjsQuality.name, 'balanced');
  // A stationary counter during valid play really is zero FPS.
  for (let i = 0; i < 12; i++) step(0);
  assert.equal(h.window.__etjsQuality.fps, 0);
  assert.ok(h.window.__etjsQuality.level < 2);
});

test('neutral pad emits no stray keyups, combines directions with WASD and releases on unplug', () => {
  const h = inputHarness();
  h.frame();
  assert.deepEqual(h.keys, []);
  h.key('KeyA', true);
  const actions = { forward: 1, jump: 1, attack: 1, lookX: 0.5, lookY: -0.25 };
  h.frame(actions, 20);
  h.frame(actions, 20);
  assert.deepEqual(h.looks.at(-1), [-2.5, -1.25]);
  assert.deepEqual(h.moves.at(-1), [1, -1, 1]);
  assert.deepEqual(h.keys, [[97, 1], [178, 1]]);
  h.adapter.controllerChanged({ activeIndex: null });
  assert.deepEqual(h.moves.at(-1), [0, -1, 0]);
  assert.deepEqual(h.keys.at(-1), [178, 0]);
  h.key('KeyA', false);
  assert.deepEqual(h.moves.at(-1), [0, 0, 0]);
});

test('a native key remains held until both physical input and pad release it', () => {
  const h = inputHarness();
  h.key('KeyR', true);
  h.frame({ reload: 1 });
  h.key('KeyR', false);
  assert.deepEqual(h.keys, [[114, 1]]);
  h.frame();
  assert.deepEqual(h.keys, [[114, 1], [114, 0]]);
  h.frame({ attack: 1 });
  h.adapter.pointerButton({ pressed: true, button: 0, x: 20, y: 30 });
  h.adapter.controllerChanged({ selection: 'disabled' });
  assert.deepEqual(h.keys.slice(2), [[178, 1]]);
  h.adapter.pointerButton({ pressed: false, button: 0, x: 20, y: 30 });
  assert.deepEqual(h.keys.slice(2), [[178, 1], [178, 0]]);
});

test('held menu action cannot also resume, nor does an accepted click leak into gameplay', () => {
  const h = inputHarness();
  h.frame({ menu: 1 });
  h.cvars.etjs_uiopen = 1;
  h.frame({ menu: 1 });
  h.frame({ menu: 1 });
  assert.deepEqual(h.keys, [[27, 1], [27, 0]]);
  h.frame();
  h.frame({ menu: 1 });
  assert.deepEqual(h.keys.at(-1), [27, 1]);
  h.frame();
  h.cvars.etjs_limbo = 1;
  h.frame();
  h.adapter.pointerMove({ x: 500, y: 200 });
  h.frame({ lookX: 1, lookY: 1 }, 20);
  assert.ok(h.cursors.at(-1)[0] > 500 && h.cursors.at(-1)[1] > 200);
  h.frame({ attack: 1 });
  assert.deepEqual(h.keys.at(-1), [178, 1], 'limbo needs native mouse1');
  h.cvars.etjs_limbo = h.cvars.etjs_uiopen = 0;
  h.frame({ attack: 1 });
  assert.deepEqual(h.keys.slice(-2), [[178, 1], [178, 0]]);
  h.frame();
  h.frame({ attack: 1 });
  assert.deepEqual(h.keys.at(-1), [178, 1]);
  assert.deepEqual(h.looks, []);
});

test('blur, console, chat, context loss and hidden tabs cannot retain or continue pad actions', () => {
  for (const suspend of [h => h.listeners.blur(), h => { h.cvars.etjs_console = 1; },
    h => h.key('KeyT', true), h => h.adapter.contextLost(), h => { h.document.visibilityState = 'hidden'; }]) {
    const h = inputHarness();
    const actions = { forward: 1, attack: 1, lookY: 0.4 };
    h.frame(actions);
    suspend(h);
    h.frame(actions);
    assert.deepEqual(h.moves.at(-1), [0, 0, 0]);
    assert.deepEqual(h.keys.filter(([key]) => key === 178), [[178, 1], [178, 0]]);
    assert.equal(h.looks.length, 1);
  }
});

test('controller buttons route through the native binding table and release on device replacement', () => {
  const h = inputHarness();
  h.adapter.controllerChanged({ activeIndex: 1 });
  const keys = { altAttack: 179, weapon: 180, previousWeapon: 183, nextWeapon: 184,
    reload: 114, sprint: 138, scoreboard: 9, melee: 102 };
  for (const [action, key] of Object.entries(keys)) {
    h.frame({ [action]: 1 });
    h.frame();
    assert.deepEqual(h.keys.slice(-2), [[key, 1], [key, 0]]);
  }
  h.frame({ sprint: 1, crouch: 1, backward: 1, right: 1 });
  assert.deepEqual(h.moves.at(-1), [-1, 1, -1]);
  h.adapter.controllerChanged({ activeIndex: 2 });
  assert.deepEqual(h.moves.at(-1), [0, 0, 0]);
  assert.deepEqual(h.keys.at(-1), [138, 0]);
});
