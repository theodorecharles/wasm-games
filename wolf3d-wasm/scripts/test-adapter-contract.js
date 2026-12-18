#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

if (!process.env.WOLF4SDL_TEST_VARIANT) {
  for (const variant of ['wolf3d', 'spear']) {
    for (const [base, profile] of [['/', 'default'], [`/${variant}/`, 'classic'],
      [`/arcade/${variant}/`, 'compact'], ['/', 'high'], ['/', 'unknown']]) {
      execFileSync(process.execPath, [__filename], {
        stdio: 'inherit',
        env: { ...process.env, WOLF4SDL_TEST_VARIANT: variant, WOLF4SDL_TEST_BASE: base,
          WOLF4SDL_TEST_PROFILE: profile }
      });
    }
    for (const result of ['saved', 'failed']) {
      execFileSync(process.execPath, [__filename], {
        stdio: 'inherit',
        env: { ...process.env, WOLF4SDL_TEST_VARIANT: variant, WOLF4SDL_TEST_EXIT: result }
      });
    }
  }
  console.log('Verified both Wolf4SDL variants across audio preparation, WASD/mouse, state, capture, persistence, controller, PWA, and data-cache contracts.');
  process.exit(0);
}

const repo = path.resolve(__dirname, '..');
const source = execFileSync(path.join(repo, 'scripts/fetch-source'), { encoding: 'utf8' }).trim();
const testVariant = process.env.WOLF4SDL_TEST_VARIANT;
const testBase = process.env.WOLF4SDL_TEST_BASE || '/';
const profile = process.env.WOLF4SDL_TEST_PROFILE || 'default';
const [width, height] = ({ classic: [320, 240], compact: [640, 480], high: [1280, 960] })[profile] || [960, 720];
const adapterFile = process.env.WOLF4SDL_ADAPTER_FILE || path.join(repo, 'web/game-adapter.js');
const makefile = fs.readFileSync(path.join(source, 'Makefile'), 'utf8');
const config = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game.json'), 'utf8'));
assert.equal(config.menuCursor, 'browser');
assert.equal(config.pointerWidth, 320);
assert.equal(config.pointerHeight, 240);
assert.equal(config.pointerFit, 'fill');
const dataManifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game-data.json'), 'utf8'));
const selectedConfig = { ...config, ...config.variants[testVariant] };
const selectedDataManifest = dataManifest.variants[testVariant];
const listeners = new Map();
const intervals = [];
const stateChanges = [];
let shellState = 'launcher';
let nativeState = 1;
let frames = 0;
let targetFps = 0;
const files = new Map();
let mtime = Date.now() + 50000;
let openMenuCalls = 0;
let captureValue = -1;
let mainArguments = null;
let now = 1000;
const lifecycle = [];
const controllerKeys = [];
const controllerMouse = [];
const controllerFrames = [];
const windowListeners = new Map();
const canvasListeners = new Map();
const menuPointer = [];
let persistenceSaves = 0;
let saveAvailable = true;
let reloads = 0;
let persistenceDirty = 0;
let ownerPolicy = null;
const scriptSources = [];

assert.match(makefile, /-lidbfs\.js/,
  'the Emscripten build must expose IDBFS to framework persistence');
assert.match(makefile, /CFLAGS \+= -pthread/,
  'the browser native loop must run on its Emscripten worker');
assert.match(makefile, /LDFLAGS \+= -pthread[\s\S]*PROXY_TO_PTHREAD=1[\s\S]*PTHREAD_POOL_SIZE=1/,
  'the permanently blocking native loop must stay off the UI thread');
assert.doesNotMatch(makefile, /ASYNCIFY=1/,
  'the blocking engine loop is incompatible with callMain Asyncify unwinding');

const engineParts = {
  FS: {
    chdir() {},
    close() {},
    analyzePath: path => ({ exists: files.has(path) }),
    readFile: path => files.get(path).slice(),
    writeFile: (path, data) => files.set(path, data),
    unlink: path => files.delete(path),
    stat: () => ({ mtime }),
    utime: (_path, _atime, value) => { mtime = value; },
    rename(src, dst) { assert.ok(files.has(src)); files.set(dst, files.get(src)); files.delete(src); },
    write(_stream, _buffer, _offset, length) { return length; }
  },
  callMain(args) { mainArguments = args; lifecycle.push(['main', Array.from(args)]); },
  _WolfWasm_BrowserRuntimeState: () => nativeState,
  _WolfWasm_BrowserFrameRate(value) { targetFps = value; return value; },
  _WolfWasm_BrowserPresentedFrames: () => frames,
  _WolfWasm_BrowserContinue() {
    if (nativeState !== 8 && nativeState !== 9) return 0;
    nativeState = 5;
    return 1;
  },
  _WolfWasm_BrowserOpenMenu() { openMenuCalls += 1; nativeState = 4; },
  _WolfWasm_BrowserSetInputCaptured(value) { captureValue = value; },
  _WolfWasm_BrowserControllerKey(code, pressed) { controllerKeys.push([code, pressed]); },
  _WolfWasm_BrowserControllerMouse(dx, dy) { controllerMouse.push([dx, dy]); },
  _WolfWasm_BrowserControllerFrame(...args) { controllerFrames.push(args); },
  _WolfWasm_BrowserCaptureIntent: () => nativeState === 5 ? 1 : 0,
  _WolfWasm_BrowserControlsMask: () => 31,
  _WolfWasm_BrowserPreparedDigiSounds: () => testVariant === 'spear' ? 40 : 46,
  _WolfWasm_BrowserDigiStarts: () => 3,
  _WolfWasm_BrowserActiveDigiChannels: () => 1,
  _WolfWasm_BrowserInputDiagnostics: field => [7, 12, 5, 1][field],
  _WolfWasm_BrowserMenuPointer: (...args) => menuPointer.push(args)
};
const canvas = { addEventListener(type, listener) { canvasListeners.set(type, listener); } };
const sandbox = {
  URLSearchParams,
  console,
  queueMicrotask,
  performance: { now: () => now },
  location: { search: '', href: 'http://localhost/' },
  fetch: async url => { assert.equal(url, testBase + 'wasm-game-data.json'); return { ok: true, json: async () => dataManifest }; },
  document: {
    documentElement: { dataset: {} },
    createElement: () => ({}),
    head: {
      appendChild(script) {
        scriptSources.push(script.src);
        if (scriptSources.length === 1) return script.onerror();
        Object.assign(sandbox.Module, engineParts);
        script.onload();
        sandbox.Module.onRuntimeInitialized();
      }
    },
    addEventListener(type, listener) {
      const current = listeners.get(type) || [];
      current.push(listener);
      listeners.set(type, current);
    }
  },
  window: {
    location: { reload() { ++reloads; } },
    addEventListener(type, listener) { windowListeners.set(type, listener); },
    setInterval(callback) { intervals.push(callback); return intervals.length; },
    clearInterval() {}
  }
};
sandbox.globalThis = sandbox;
vm.runInNewContext(fs.readFileSync(adapterFile, 'utf8'), sandbox,
  { filename: 'web/game-adapter.js' });

const context = {
  variant: testVariant,
  elements: { canvas },
  preferences: { values: () => ({ qualityProfile: profile, targetFps: 35 }) },
  framework: {
    publicUrl: value => testBase + value.replace(/^\//, ''),
    requireCapabilities(requirements) {
      assert.ok(requirements.sharedArrayBuffer && requirements.workers);
      return { supported: true, missing: [] };
    },
    createOwnerDataSet: policy => { ownerPolicy = policy; return policy; },
    mountOwnerFiles: async () => {}
  },
  persistence: {
    root: `/persistent/wolf4sdl/${testVariant}`,
    async attach(targetFs, options) {
      assert.equal(targetFs, engineParts.FS);
      assert.equal(options.root, this.root);
      lifecycle.push(['restore', options.root]);
      return {
        root: options.root,
        markDirty() { persistenceDirty += 1; },
        async save() { persistenceSaves += 1; return saveAvailable; }
      };
    }
  },
  dataClient: {
    load: async policy => ({ entries: policy.files.map(file => ({ cached: true, policy: file })) })
  },
  shell: {
    engineState: () => shellState,
    async resumeAudio() {}
  },
  setLoading() {}, log() {},
  showLoading() { shellState = 'loading'; },
  showLauncher() { shellState = 'launcher'; },
  setStatus() {},
  setEngineState(state, options) {
    shellState = state;
    stateChanges.push({ state, capture: options?.capture === true, event: options?.event });
  },
  showRuntime(state) { shellState = state; }
};

(async () => {
  assert.equal(selectedConfig.fullscreen, true);
  assert.equal(selectedConfig.controller.mode, 'wasdMouse');
  assert.equal(selectedConfig.persistence.root, '/persistent/wolf4sdl/{variant}');
  assert.equal(selectedConfig.identity, false);
  assert.equal(selectedConfig.graphics, true);
  assert.equal(selectedConfig.fps, true);
  assert.equal(selectedConfig.defaultFps, 70);
  assert.deepEqual(selectedConfig.fpsTargets, [30, 35, 60, 70]);
  assert.equal(selectedConfig.dynamicQuality, true);
  assert.equal(selectedConfig.defaultDynamicQuality, false);
  assert.deepEqual(selectedConfig.profiles.map(p => p.value), ['classic', 'compact', 'default', 'high']);
  assert.equal(selectedConfig.displayMode, '4:3');
  assert.equal(selectedConfig.canvasWidth / selectedConfig.canvasHeight, 4 / 3);
  assert.equal(selectedConfig.pwa.icons.length, 2);
  assert.equal(selectedDataManifest.files.length, 8);
  assert.ok(selectedDataManifest.files.every(file => file.sha256));

  const playSource = fs.readFileSync(path.join(source, 'wl_play.cpp'), 'utf8');
  assert.match(playSource, /dirscan\[4\] = \{ sc_UpArrow, sc_RightArrow, sc_DownArrow, sc_LeftArrow \}/);
  assert.match(playSource,
    /WOLF4SDL_WEB[\s\S]*IN_GameplayKeyDown\(sc_W\)[\s\S]*IN_GameplayKeyDown\(sc_A\)[\s\S]*bt_strafeleft/,
    'browser WASD must move/strafe independently of the original turning bindings');
  assert.match(fs.readFileSync(path.join(source, 'wl_main.cpp'), 'utf8'),
    /WOLF4SDL_WEB[\s\S]*dirscan\[di_north\] = sc_UpArrow[\s\S]*dirscan\[di_west\] = sc_LeftArrow/,
    'persisted browser configs must not restore the old double-bound WASD directions');
  assert.match(fs.readFileSync(path.join(source, 'wl_menu.cpp'), 'utf8'),
    /#ifndef WOLF4SDL_WEB[\s\S]*mouseenabled && IN_IsInputGrabbed\(\)/,
    'browser menus must ignore mouse motion entirely');
  assert.match(playSource, /ex_completed[\s\S]*ex_secretlevel[\s\S]*ex_victorious \? 3 : 1/);
  assert.match(fs.readFileSync(path.join(source, 'Makefile'), 'utf8'), /_WolfWasm_BrowserControlsMask/);
  assert.match(fs.readFileSync(path.join(source, 'Makefile'), 'utf8'), /_WolfWasm_BrowserCaptureIntent/);
  assert.match(fs.readFileSync(path.join(source, 'Makefile'), 'utf8'), /_WolfWasm_BrowserControllerMouse/);
  assert.match(makefile, /_WolfWasm_BrowserPreparedDigiSounds/);
  assert.match(makefile, /_WolfWasm_BrowserControllerFrame/);
  const mainSource = fs.readFileSync(path.join(source, 'wl_main.cpp'), 'utf8');
  assert.match(mainSource,
    /DigiChannel\[map\[1\]\] = map\[2\];\s*SD_PrepareSound\(map\[1\]\);/,
    'every mapped digitized effect must be prepared for the browser mixer');
  assert.doesNotMatch(mainSource, /#ifndef WOLF4SDL_WEB\s*SD_PrepareSound/,
    'the browser build must not skip digitized sound preparation');
  assert.match(fs.readFileSync(path.join(source, 'id_in.cpp'), 'utf8'),
    /WolfWebPumpKeys[\s\S]*Keyboard\[key\] = WebPadHeld\[key\] \|\| WebPhysical\[key\][\s\S]*WolfWasm_BrowserControllerKey[\s\S]*WebMenuEvents\[keycode\]/,
    'controller keys must use Wolf4SDL native keyboard state');
  assert.match(fs.readFileSync(path.join(source, 'wl_main.cpp'), 'utf8'),
    /--datadir[\s\S]*chdir\(datadir\)[\s\S]*CheckForEpisodes/,
    'the native worker must enter the mounted owner-data directory before discovery');
  const menuSource = fs.readFileSync(path.join(source, 'wl_menu.cpp'), 'utf8');
  assert.match(menuSource, /startgame \|\| loadedgame[\s\S]*WolfWasmRuntimeState = 5/,
    'New Game and Load must synchronously publish native loading intent');
  assert.match(menuSource, /WolfWasmRuntimeState = ingame \? 4 : 1/,
    'menu entry must distinguish the paused and main-menu states');
  assert.match(fs.readFileSync(path.join(source, 'id_in.cpp'), 'utf8'),
    /WolfWasmRuntimeState.compare_exchange_strong\(state, 4\)\s*\)\s*WolfWebOpenMenu = true;/,
    'capture loss must synchronously publish the native paused transition');

  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  assert.equal(canvas.id, 'canvas', 'the framework canvas exposes SDL\'s native selector');
  assert.equal(ownerPolicy.files.every(file => file.mountName === file.name.toLowerCase()), true,
    'owner data mounts under Wolf4SDL\'s lowercase Unix filenames');
  assert.equal(adapter.readEngineState(), 'launcher');
  await assert.rejects(adapter.start(context), /Could not load/);
  assert.equal(adapter.readEngineState(), 'launcher', 'failed network load must allow retry');
  const launching = adapter.start(context);
  assert.equal(adapter.readEngineState(), 'loading');
  await Promise.all([launching, adapter.start(context)]);
  await adapter.start(context);
  assert.deepEqual(scriptSources, Array(2).fill(`${testBase}${testVariant}.js`));
  assert.equal(sandbox.Module.locateFile(`${testVariant}.wasm`), `${testBase}${testVariant}.wasm`);
  assert.deepEqual(Array.from(mainArguments), [
    '--res', String(width), String(height), '--datadir', '/game', '--configdir', `/persistent/wolf4sdl/${testVariant}`
  ]);
  assert.equal(canvas.width, width);
  assert.equal(canvas.height, height);
  assert.equal(targetFps, 35);
  adapter.preferencesChanged({ targetFps: 30 });
  assert.equal(targetFps, 30);
  adapter.preferencesChanged({ targetFps: 900 });
  assert.equal(targetFps, 70);
  assert.deepEqual(lifecycle.map(entry => entry[0]), ['restore', 'main'],
    'persistence must restore before native main reads config and save slots');
  const slot = {
    path: `/persistent/wolf4sdl/${testVariant}/savegam0.${testVariant === 'spear' ? 'sod' : 'wl6'}`
  };
  engineParts.FS.write(slot, new Uint8Array([1]), 0, 1);
  assert.equal(persistenceDirty, 1, 'native save writes must mark framework persistence dirty');
  assert.equal(persistenceSaves, 0);
  engineParts.FS.close(slot);
  engineParts.FS.close({ path: slot.path });
  assert.equal(persistenceSaves, 1, 'flush when a changed slot closes, never on read-only close');
  const temp = slot.path + '.pending';
  const stage = value => {
    files.set(temp, new Uint8Array([value]));
    const stream = { path: temp };
    engineParts.FS.write(stream, files.get(temp), 0, 1);
    engineParts.FS.close(stream);
  };
  stage(1);
  assert.equal(persistenceSaves, 1, 'pending writes never flush on close');
  assert.equal(sandbox.Module.wolfCommit(temp, slot.path), 0);
  assert.equal(sandbox.Module.wolfCommit(temp, slot.path), -1, 'reject simultaneous transaction');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(sandbox.Module.wolfCommitResult, 1);
  assert.equal(files.get(slot.path)[0], 1);
  const oldModified = mtime;
  stage(2); saveAvailable = false;
  sandbox.Module.wolfCommit(temp, slot.path);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(sandbox.Module.wolfCommitResult, -1);
  assert.ok(mtime > oldModified);
  assert.equal(files.get(slot.path)[0], 1, 'failed sync preserves previous slot');
  files.delete(slot.path);
  stage(3);
  sandbox.Module.wolfCommit(temp, slot.path);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(files.has(slot.path), false, 'failed first sync leaves slot empty');
  saveAvailable = true;
  assert.equal(shellState, 'menu');

  adapter.pointerMove({captured:false,inside:true,x:121.9,y:73.5});
  assert.deepEqual(menuPointer.at(-1),[121,73,-1,0]);
  adapter.pointerButton({captured:false,inside:true,x:121.9,y:73.5,button:0,pressed:true});
  adapter.pointerButton({captured:false,inside:true,x:121.9,y:73.5,button:0,pressed:false});
  assert.deepEqual(menuPointer.slice(-2),[[121,73,0,1],[121,73,0,0]]);
  adapter.pointerButton({inside:false,x:0,y:73,button:0,pressed:false});
  assert.deepEqual(menuPointer.at(-1),[0,0,-2,0],'outside release cancels the gesture');
  const pointerCount=menuPointer.length;
  adapter.pointerMove({captured:false,inside:true,x:NaN,y:73});
  nativeState=2;
  adapter.pointerMove({captured:false,inside:true,x:120,y:73});
  adapter.pointerButton({inside:true,x:120,y:73,button:0,pressed:true});
  assert.equal(menuPointer.length,pointerCount,'released gameplay cannot click menus or pass invalid coordinates');
  nativeState=1;

  adapter.pointerMove({ captured: true, movementX: 9.6, movementY: -4 });
  assert.deepEqual(controllerMouse.at(-1), [10, 0],
    'captured browser mouse motion must use the native relative-input seam');

  nativeState = 2;
  intervals.at(-1)();
  assert.equal(shellState, 'gameplay');
  assert.equal(sandbox.document.documentElement.dataset.wolf3dControlsValid, 'true');
  assert.equal(Number(sandbox.document.documentElement.dataset.wolfAudioPrepared) > 0, true);
  assert.equal(sandbox.document.documentElement.dataset.wolfAudioDigiStarts, '3');
  assert.equal(sandbox.document.documentElement.dataset.wolfAudioActive, '1');
  assert.equal(sandbox.document.documentElement.dataset.wolfInputFlags, '7');
  assert.equal(sandbox.document.documentElement.dataset.wolfKeyEdges, '12');
  assert.equal(sandbox.document.documentElement.dataset.wolfMouseEdges, '5');
  assert.equal(sandbox.document.documentElement.dataset.wolfMouseSample, '1');
  now += 1000;
  frames += 35;
  intervals.at(-1)();
  const stats = sandbox.document.documentElement.dataset;
  assert.equal(stats.wolfFps, '35.0');
  adapter.preferencesChanged({ targetFps: 70 });
  assert.equal(stats.wolfFps, '35.0', 'an unchanged cap preserves a valid sample');
  adapter.preferencesChanged({ targetFps: 60 });
  assert.equal(stats.wolfFps, undefined, 'never show a sample from a previous FPS cap');
  assert.equal(stats.wolfFpsTarget, '60');
  frames = 0xfffffff0;
  intervals.at(-1)();
  now += 1000;
  frames = 44;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, '60.0', 'the native unsigned frame counter wraps');
  sandbox.document.hidden = true;
  for (const listener of listeners.get('visibilitychange')) listener();
  assert.equal(stats.wolfFps, undefined);
  now += 1000;
  intervals.at(-1)();
  now += 1000;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, undefined, 'suspended tabs have no live FPS');
  sandbox.document.hidden = false;
  for (const listener of listeners.get('visibilitychange')) listener();
  intervals.at(-1)();
  now += 1000;
  frames += 60;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, '60.0');
  now += 60000;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, undefined, 'a sleep interval cannot count as a sample');
  now += 1000;
  frames += 60;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, '60.0');
  nativeState = 8;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, undefined);
  assert.equal(shellState, 'paused');
  for (const listener of listeners.get('keydown')) listener({ isTrusted: false, key: 'Enter' });
  for (const listener of listeners.get('keydown')) listener({ isTrusted: true, key: 'Enter', target: {} });
  assert.equal(nativeState, 8);
  for (const listener of listeners.get('keydown'))
    listener({ isTrusted: true, key: 'Enter', preventDefault() {}, stopImmediatePropagation() {} });
  assert.equal(nativeState, 5);
  assert.equal(stateChanges.at(-1).capture, true);
  nativeState = 9;
  intervals.at(-1)();
  assert.equal(shellState, 'debrief');
  adapter.pointerButton({ button: 0, pressed: false, x: 100, y: 60 });
  assert.equal(adapter.readCaptureIntent(), true);
  nativeState = 3;
  intervals.at(-1)();
  assert.equal(shellState, 'debrief');

  nativeState = 5;
  assert.equal(adapter.readEngineState(), 'loading');
  assert.equal(adapter.readCaptureIntent(), true);
  adapter.inputCaptureChanged(true);
  canvasListeners.get('lostpointercapture')();
  assert.equal(menuPointer.length, pointerCount, 'a lock grant must preserve the queued launch click');

  nativeState = 2;
  shellState = 'menu';
  intervals.at(-1)();
  assert.equal(stateChanges.at(-1).state, 'gameplay');
  assert.equal(stateChanges.at(-1).capture, false, 'only the shell should consume trusted menu keys');

  // A save-confirming Enter can be older than the shell's 500 ms menu
  // gesture when the worker returns from a durable slot commit.
  canvas.isConnected = true;
  sandbox.navigator = { userActivation: { isActive: true } };
  sandbox.document.activeElement = canvas;
  let focused = true;
  sandbox.document.hasFocus = () => focused;
  const sendKey = event => { for (const listener of listeners.get('keydown')) listener(event); };
  const poll = state => { nativeState = state; intervals.at(-1)(); };
  async function saveReturn(label, {
    delay = 1200, expected = false, overrides = {}, path = slot.path, during, after, success = true
  } = {}) {
    poll(4);
    assert.equal(shellState, 'paused');
    const event = { type: 'keydown', key: 'Enter', isTrusted: true, target: canvas, ...overrides };
    const first = stateChanges.length;
    sendKey(event);
    if (path) {
      const pending = path + '.pending';
      files.set(pending, new Uint8Array([4]));
      saveAvailable = success;
      assert.equal(sandbox.Module.wolfCommit(pending, path), 0);
      during?.();
      await new Promise(resolve => setImmediate(resolve));
      assert.equal(sandbox.Module.wolfCommitResult, success ? 1 : -1);
      saveAvailable = true;
    }
    now += delay;
    poll(4);
    assert.equal(stateChanges.length, first, label + ' must wait for native gameplay');
    after?.();
    poll(2);
    poll(2);
    poll(4);
    poll(2);
    const requested = stateChanges.slice(first).filter(change => change.capture);
    assert.equal(requested.length, expected ? 1 : 0, label);
    if (expected) {
      assert.equal(requested[0], stateChanges[first], 'first return only');
      assert.equal(requested[0].event, event, 'forward the trusted event unchanged');
      assert.equal(requested[0].state, 'gameplay');
    }
    sandbox.document.activeElement = canvas;
    sandbox.document.pointerLockElement = null;
    sandbox.navigator.userActivation.isActive = focused = true;
  }
  await saveReturn('normal timing is owned by the shell', { delay: 500 });
  await saveReturn('delayed save return', { expected: true });
  await saveReturn('last slot', { path: slot.path.replace('gam0.', 'gam9.'), delay: 501, expected: true });
  await saveReturn('expired', { delay: 4001 });
  await saveReturn('unsuccessful save', { success: false });
  await saveReturn('no commit', { path: null });
  await saveReturn('config write', { path: slot.path.replace('savegam0', 'config') });
  await saveReturn('other game extension', { path: slot.path.slice(0, -3) + (testVariant === 'spear' ? 'wl6' : 'sod') });
  await saveReturn('another key during write', { during: () => sendKey({ isTrusted: true, key: 'a', target: canvas }) });
  await saveReturn('blur during write', { during: () => windowListeners.get('blur')() });
  await saveReturn('focus moved', { after: () => { sandbox.document.activeElement = {}; } });
  await saveReturn('lost focus', { after: () => { focused = false; } });
  await saveReturn('activation expired', { after: () => { sandbox.navigator.userActivation.isActive = false; } });
  await saveReturn('already locked', { after: () => { sandbox.document.pointerLockElement = canvas; } });
  await saveReturn('left panel', { after: () => poll(1) });
  await saveReturn('pointer action', { after: () => {
    windowListeners.get('pointerdown')({ isTrusted: true });
  } });
  await saveReturn('hidden during write', { during: () => {
    sandbox.document.hidden = true;
    for (const listener of listeners.get('visibilitychange')) listener();
    sandbox.document.hidden = false;
  } });
  for (const overrides of [{ isTrusted: false }, { repeat: true }, { altKey: true }, { ctrlKey: true },
    { shiftKey: true }, { metaKey: true }, { key: 'Escape' }, { target: {} }, { isComposing: true },
    { defaultPrevented: true }]) await saveReturn(JSON.stringify(overrides), { overrides });

  adapter.captureLost({}, context);
  assert.equal(openMenuCalls, 1);
  assert.equal(shellState, 'paused');
  adapter.inputCaptureChanged(true);
  assert.equal(captureValue, 1);

  nativeState = 2;
  adapter.controllerFrame({ deltaMs: 16, actions: {
    forward: 1, backward: 0, left: 0, right: 0, lookX: 0.75, lookY: 0,
    attack: 1, altAttack: 0, jump: 0, crouch: 0, reload: 0, weapon: 0,
    previousWeapon: 0, nextWeapon: 0, scoreboard: 0, menu: 0, sprint: 0, melee: 0
  } }, context);
  assert.deepEqual(controllerFrames.at(-1), [0, -100, 75, 1]);
  assert.deepEqual(controllerKeys, [], 'gamepad gameplay must not release physical keyboard keys');
  adapter.controllerFrame({ actions: { left: .5, backward: .25, lookX: -1, sprint: 1,
    nextWeapon: 1, melee: 1, jump: 1, menu: 1, altAttack: 1 } });
  assert.deepEqual(controllerFrames.at(-1), [-50, 25, -100, 2 | 4 | 16 | 32 | 64 | 128]);
  nativeState = 4;
  adapter.controllerFrame({ actions: { menu: 1, jump: 1 } });
  assert.deepEqual(controllerKeys, [], 'held Start or A must not instantly leave pause');
  assert.deepEqual(controllerFrames.at(-1), [0, 0, 0, -1]);
  adapter.controllerFrame({ actions: {} });
  adapter.controllerFrame({ actions: { crouch: 1 } });
  assert.deepEqual(controllerKeys.at(-1), [27, 1], 'B should navigate back');
  adapter.controllerFrame({ actions: {} });
  assert.deepEqual(controllerKeys.at(-1), [27, 0], 'menu tap can remain queued after release');
  adapter.controllerChanged({ connected: false, selection: 'auto', activeIndex: null }, context);
  assert.deepEqual(controllerKeys.at(-1), [27, -1]);
  adapter.controllerFrame({ actions: { forward: 1, jump: 1 } });
  assert.deepEqual(controllerKeys.slice(-2), [[273, 1], [13, 1]]);
  windowListeners.get('blur')();
  assert.deepEqual(controllerKeys.slice(-2), [[273, -1], [13, -1]]);
  nativeState = 2;
  adapter.controllerFrame({ actions: { attack: 1, left: 1 } });
  adapter.controllerChanged({ connected: true, selection: 'disabled', activeIndex: null });
  assert.deepEqual(controllerFrames.at(-1), [0, 0, 0, -1]);

  nativeState = 2;
  now += 100;
  for (const listener of listeners.get('keydown')) listener({ key: 'Escape', isTrusted: true });
  adapter.captureLost({}, context);
  assert.equal(openMenuCalls, 1, 'Escape-triggered capture loss must not inject a second menu action');
  await Promise.resolve();
  assert.ok(persistenceSaves >= 3, 'capture loss must request a high-value persistence flush');
  nativeState = 2;
  intervals.at(-1)();
  now += 1000;
  frames += 60;
  intervals.at(-1)();
  assert.equal(stats.wolfFps, '60.0');
  if (process.env.WOLF4SDL_TEST_EXIT) {
    const success = process.env.WOLF4SDL_TEST_EXIT === 'saved';
    // Simulate a late storage callback on a fast native shutdown. The
    // launcher must not start a second flush before any rollback is done.
    files.set(slot.path, new Uint8Array([11]));
    stage(12);
    const calls = persistenceSaves;
    let finish;
    saveAvailable = new Promise(resolve => { finish = resolve; });
    assert.equal(sandbox.Module.wolfCommit(temp, slot.path), 0);
    saveAvailable = true;
    poll(6);
    const retries = [adapter.start(context), adapter.start(context)];
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(reloads, 0, 'do not reload a pending commit');
    assert.equal(persistenceSaves, calls + 1, 'only one sync until commit or rollback');
    finish(success);
    await Promise.all(retries);
    assert.equal(files.get(slot.path)[0], success ? 12 : 11);
    assert.equal(stats.wolfSaveStatus, success ? 'saved' : 'failed');
    assert.equal(reloads, success ? 1 : 0, 'failed commit cannot trigger reload');
    if (!success) {
      assert.equal(shellState, 'launcher');
      await adapter.start(context);
      assert.equal(reloads, 1, 'explicit retry flushes restored slot before reload');
    }
    assert.equal(persistenceSaves, calls + 2, 'one final flush per restart');
    console.log('Verified pending ' + process.env.WOLF4SDL_TEST_EXIT + ' commit at ' + testVariant + ' exit.');
  } else if (profile === 'classic') {
    nativeState = 6;
    saveAvailable = false;
    intervals.at(-1)();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(shellState, 'launcher');
    assert.equal(reloads, 0, 'never reload after a failed final save');
    saveAvailable = true;
    await adapter.start(context);
    assert.equal(reloads, 1, 'Quit reloads a fresh launcher only after the last save');
  } else {
    if (profile === 'high') nativeState = 7;
    else if (profile === 'compact') sandbox.Module.printErr('worker sent an error! test abort');
    else sandbox.Module.onAbort('test abort');
    intervals.at(-1)();
    assert.equal(adapter.readEngineState(), 'crashed');
    assert.equal(shellState, 'crashed', 'an old timer must not revive gameplay after an abort');
    const saves = persistenceSaves;
    adapter.captureLost({}, context);
    assert.equal(persistenceSaves, saves, 'a crash cannot trigger capture-loss persistence');
    await assert.rejects(adapter.start(context), profile === 'high' ? /Native engine error/ : /test abort/);
  }
  assert.equal(stats.wolfFps, undefined, 'Quit and fatal engine states clear stale FPS');
  assert.deepEqual(lifecycle.map(entry => entry[0]), ['restore', 'main']);
  console.log(`Verified ${testVariant} adapter contract at ${testBase} with profile ${profile}.`);
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
