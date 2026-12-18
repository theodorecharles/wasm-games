#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const repo = path.resolve(__dirname, '..');
const quakeSource = process.env.IDTECH2_Q1_SOURCE_DIR
  ? path.resolve(process.env.IDTECH2_Q1_SOURCE_DIR)
  : path.join(repo, '.work/source/quake');
const quake2Source = process.env.IDTECH2_Q2_SOURCE_DIR
  ? path.resolve(process.env.IDTECH2_Q2_SOURCE_DIR)
  : path.join(repo, '.work/source/quake2');
const manifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game-data.json'), 'utf8'));
const frameworkRoot = process.env.WASM_FRAMEWORK_DIR || path.resolve(repo, '../../wasm-game-framework');
const framework = require(process.env.IDTECH2_FPS_SHELL || path.join(frameworkRoot, 'dist/wasm-game-framework.js'));

async function exerciseCacheRepair(variant) {
  const good = new File(['PACKgood'], 'pak0.pak');
  const bad = new File(['PACKoops'], 'pak0.pak');
  const sha256 = createHash('sha256').update('PACKgood').digest('hex');
  const { sandbox, context, persistenceSaves } = baseHarness(variant);
  const game = variant === 'quake' ? 'quake' : 'quake2';
  let dataset;
  context.framework.createOwnerDataSet = policy => {
    dataset = framework.createOwnerDataSet(policy);
    return dataset;
  };
  sandbox.fetch = async () => ({ ok: true, json: async () => ({
    namespace: 'cache-test-' + variant, version: 'test', files: [
      { name: 'pak0.pak', magic: 'PACK', size: good.size, sha256 }
    ]
  }) });
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games', game, 'web/game-adapter.js'), 'utf8'), sandbox);
  await sandbox.WasmGameAdapter.init(context);
  await dataset.cache.put(good.name, bad);
  await dataset.cache.put('other', new File(['unrelated'], 'other'));
  let loads = 0;
  const supply = async () => { loads += 1; return good; };
  const warn = console.warn;
  try {
    console.warn = message => assert.match(message, /discarded invalid cached pak0.pak/);
    await dataset.load(supply, { persist: false });
    const second = await dataset.load(supply, { persist: false });
    assert.equal(second.entries[0].cached, true);
    assert.equal(await second.entries[0].file.text(), 'PACKgood');
  } finally {
    console.warn = warn;
  }
  assert.equal(loads, 1);
  assert.equal(await (await dataset.cache.get('other')).file.text(), 'unrelated');
  assert.equal(persistenceSaves(), 0);
}

function baseHarness(variant, basePath = '/') {
  const listeners = new Map();
  const canvasListeners = new Map();
  const intervals = [];
  const stateChanges = [];
  const lifecycle = [];
  let shellState = 'launcher';
  let resumeAudioCalls = 0;
  let persistenceDirty = 0;
  let persistenceSaves = 0;
  const displays = [];
  const canvas = {
    addEventListener(type, listener) {
      const current = canvasListeners.get(type) || [];
      current.push(listener);
      canvasListeners.set(type, current);
    },
    focus() {}
  };
  const sandbox = {
    URL, URLSearchParams,
    WasmGameFramework: { publicUrl: value => basePath + value.slice(1) },
    console,
    queueMicrotask,
    performance: { now: () => 1000 },
    location: { search: '', href: 'http://localhost' + basePath },
    document: {
      pointerLockElement: null,
      documentElement: { dataset: {} },
      createElement: () => ({}),
      head: { appendChild() {} },
      addEventListener(type, listener) {
        const current = listeners.get(type) || [];
        current.push(listener);
        listeners.set(type, current);
      }
    },
    window: {
      innerWidth: 1280, innerHeight: 720,
      visualViewport: { width: 1280, height: 720 },
      setInterval(callback) { intervals.push(callback); return intervals.length; },
      clearInterval() {}, setTimeout(callback) { callback(); return 1; }, clearTimeout() {}
    }
  };
  sandbox.globalThis = sandbox;
  const context = {
    variant,
    config: manifest.variants[variant],
    elements: { canvas, dynamicRow: { hidden: true } },
    preferences: { values: () => ({
      playerName: 'Test Ranger', qualityProfile: variant === 'quake' ? 'modernized' : 'ultra',
      targetFps: 120, dynamicQuality: true
    }) },
    framework: {
      createOwnerDataSet(policy) {
        for (const file of policy.files) {
          assert.match(file.sha256, /^[0-9a-f]{64}$/);
          assert.notEqual(file.validateCached, false, 'cached PAKs retain framework digest checks');
          assert.equal(file.validate, undefined, 'fresh PAKs use a single framework digest');
        }
        return policy;
      },
      mountOwnerFiles: async () => {},
      createQualityController(options) {
        context.qualityOptions = options;
        return {
          start() { options.apply?.(options.profiles[0], { reason: 'start' }); },
          stop() {},
          state: () => ({ targetFps: options.targetFps, profile: options.profiles[0] })
        };
      }
    },
    dataClient: {
      load: async policy => ({ entries: policy.files.map(file => ({ cached: true, policy: file })) })
    },
    persistence: {
      root: `/persistent/idtech2/${variant}`,
      async attach(FS, options) {
        assert.ok(FS, `${variant} exposes Emscripten FS to persistence`);
        assert.equal(options.root, `/persistent/idtech2/${variant}`);
        lifecycle.push('attach');
        return { root: options.root };
      },
      markDirty() { persistenceDirty += 1; },
      async save() { persistenceSaves += 1; return true; }
    },
    shell: {
      engineState: () => shellState,
      inputCaptured: () => false,
      async resumeAudio() { resumeAudioCalls += 1; },
      setDisplay(display) { displays.push(display); },
      resize() { return { requestedWidth: 1280, requestedHeight: 720 }; }
    },
    setLoading() {}, log() {},
    setEngineState(state, options) {
      shellState = state;
      stateChanges.push({ state, capture: options?.capture === true, event: options?.event, message: options?.message });
    },
    showRuntime(state) { shellState = state || shellState; }
  };
  return {
    sandbox, context, listeners, canvasListeners, intervals, stateChanges, lifecycle, displays,
    shellState: () => shellState, resumeAudioCalls: () => resumeAudioCalls,
    persistenceDirty: () => persistenceDirty, persistenceSaves: () => persistenceSaves
  };
}

function checkGameplayFrames(harness, module, setState) {
  const { sandbox, context } = harness;
  const quake = context.variant === 'quake';
  const counter = quake ? '_Q1_BrowserPresentedFrames' : '_Q2Web_PresentedFrames';
  const field = quake ? 'quakeMeasuredFps' : 'quake2MeasuredFps';
  const dataset = sandbox.document.documentElement.dataset;
  const options = context.qualityOptions;
  let calls = 0;
  let count = 53;
  module[counter] = () => { calls += 1; return count; };
  for (const state of [0, 2, 3, 4]) {
    setState(state);
    assert.equal(options.getFrameCount(), null, 'menu, pause, debrief and loading reset the FPS baseline');
  }
  assert.equal(calls, 0);
  setState(1);
  assert.equal(options.getFrameCount(), 53);
  options.onSample({ fps: 29.99 });
  assert.equal(dataset[field], '30.0');
  setState(2);
  assert.equal(options.getFrameCount(), null);
  assert.equal(dataset[field], undefined, 'a paused engine cannot retain a stale rate');
  const present = module[counter];
  delete module[counter];
  setState(1);
  assert.equal(options.getFrameCount(), null, 'a missing export is not a zero-FPS signal');
  module[counter] = present;

  // An explicit shell release can be exercised against the adapter without
  // changing the repository's older framework build pin.
  if (process.env.IDTECH2_FPS_SHELL) {
    let frame;
    const clock = {
      document: { hidden: false },
      requestAnimationFrame(callback) { frame = callback; return 1; },
      cancelAnimationFrame() { frame = null; }
    };
    vm.runInNewContext(fs.readFileSync(process.env.IDTECH2_FPS_SHELL, 'utf8'), clock);
    const changes = [];
    const controller = clock.WasmGameFramework.createQualityController({
      ...options, sampleCount: 30, cooldown: 1000, apply(name) { changes.push(name); }
    });
    controller.start();
    frame(0);
    setState(4);
    for (let now = 250; now <= 2000; now += 250) frame(now);
    assert.deepEqual(changes, [], 'loading cannot lower the quality ceiling');
    assert.equal(dataset[field], undefined);
    setState(1);
    frame(2250);
    count += 15;
    frame(2750);
    assert.equal(dataset[field], '30.0', '15 native presentations over 500 ms');
    assert.deepEqual(changes, quake ? ['balanced'] : ['high']);
    setState(2);
    frame(3000);
    assert.equal(dataset[field], undefined);
    setState(1);
    frame(3250);
    frame(3750);
    assert.equal(dataset[field], '0.0', 'a real gameplay stall remains observable');
    controller.stop();
    assert.equal(frame, null);
  }
  setState(0);
  options.getFrameCount();
}

function checkControllerTransitions(adapter, buttons, setState) {
  adapter.controllerChanged({ selection: 'auto', activeIndex: 1 });
  const frame = actions => adapter.controllerFrame({ deltaMs: 16, actions });
  setState(1);
  frame({ menu: 1 });
  assert.deepEqual(buttons.at(-1), [27, 1]);
  const afterStart = buttons.length;
  setState(2);
  frame({ menu: 1 });
  frame({ menu: 0.5 });
  assert.equal(buttons.length, afterStart, 'holding Start must not immediately dismiss the pause menu');
  frame({});
  frame({ crouch: 1, menu: 1 });
  frame({ menu: 1 });
  assert.deepEqual(buttons.slice(afterStart), [[27, 1]], 'the second physical Escape source still owns the key');
  frame({});
  assert.deepEqual(buttons.at(-1), [27, 0]);
}

async function exerciseQuake(basePath = '/') {
  const harness = baseHarness('quake', basePath);
  let nativeState = 0;
  let openMenuCalls = 0;
  let captureValue = -1;
  let mainArguments = null;
  const controllerButtons = [];
  const controllerLooks = [];
  let controllerReleases = 0;
  let configWrites = 0;
  let audioResumeCalls = 0;
  let menuDispatchCalls = 0;
  const resizes = [];
  const rates = [];
  const profiles = [];
  const engineParts = {
    FS: { filesystems: { IDBFS: {} } },
    callMain(args) { harness.lifecycle.push('main'); mainArguments = args; },
    _Q1_BrowserRuntimeState: () => nativeState,
    _Q1_BrowserOpenMenu() { openMenuCalls += 1; nativeState = 0; },
    _Q1_BrowserSetInputCaptured(value) { captureValue = value; },
    _Q1_BrowserCaptureIntent: () => nativeState === 4 ? 1 : 0,
    _Q1_BrowserDispatchMenuKey(key) {
      menuDispatchCalls += 1;
      if (key === 13) nativeState = 4;
      return 1;
    },
    _Q1_BrowserResize(width, height) { resizes.push([width, height]); },
    _Q1_BrowserSetProfile(value) { profiles.push(value); },
    _Q1_BrowserSetFrameRate(value) { rates.push(value); },
    _Q1_BrowserRenderWidth: () => 1280,
    _Q1_BrowserRenderHeight: () => 720,
    _Q1_BrowserModernized: () => 1,
    _Q1_BrowserPixelAspectX1000: () => 1000,
    _SNDDMA_BrowserCallbacks: () => 1,
    _SNDDMA_BrowserNonzeroCallbacks: () => 1,
    _SNDDMA_BrowserAudioState: () => 2,
    _SNDDMA_BrowserResumeAudio() { audioResumeCalls += 1; return 2; },
    _Q1_BrowserControlsValid: () => 1,
    _Q1_BrowserControlsMask: () => 255,
    _Q1_BrowserSensitivityX100: () => 800,
    _Q1_BrowserDemoPlayback: () => 0,
    _Q1_BrowserMenuActive: () => 1,
    _Q1_BrowserControllerKey(key, down) { controllerButtons.push([key, down]); },
    _Q1_BrowserControllerLook(x, y) { controllerLooks.push([x, y]); },
    _Q1_BrowserControllerReleaseAll() { controllerReleases += 1; },
    _Q1_BrowserWriteConfiguration() { configWrites += 1; harness.sandbox.Module.quakePersistenceChanged(false); }
  };
  harness.sandbox.fetch = async target => {
    assert.equal(target, basePath + 'wasm-game-data.json');
    return { ok: true, json: async () => dataManifest };
  };
  harness.sandbox.document.head.appendChild = script => {
    assert.equal(script.src, basePath + 'quake1.js');
    Object.assign(harness.sandbox.Module, engineParts);
    script.onload();
    harness.sandbox.Module.onRuntimeInitialized();
  };
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games/quake/web/game-adapter.js'), 'utf8'), harness.sandbox,
    { filename: 'games/quake/web/game-adapter.js' });
  const adapter = harness.sandbox.WasmGameAdapter;
  await adapter.init(harness.context);
  assert.equal(harness.context.elements.canvas.id, 'canvas',
    'Quake exposes the selector required by Emscripten SDL before native startup');
  await adapter.start(harness.context);
  assert.deepEqual(harness.lifecycle, ['attach', 'main'], 'Quake restores IDBFS before native main');
  assert.deepEqual(Array.from(mainArguments),
    ['-userdir', '/persistent/idtech2/quake', '+name', 'Test Ranger', '-modernized'],
    'Quake hands its writable root, sanitized identity, and selected native profile to main');
  assert.equal(harness.displays.at(-1).displayMode, 'dynamic');
  assert.equal(harness.context.elements.dynamicRow.hidden, false);
  assert.equal(harness.displays.at(-1).pixelated, false);
  assert.deepEqual(resizes.at(-1), [1280, 720], 'modernized Quake starts at the current dynamic viewport');
  assert.equal(audioResumeCalls, 1, 'Quake resumes the SDL-owned AudioContext after native startup');
  assert.equal(harness.resumeAudioCalls(), 2, 'Quake asks the framework to resume audio before and after startup');
  harness.sandbox.Module.quakePersistenceChanged(true);
  await Promise.resolve();
  assert.equal(harness.persistenceDirty(), 1);
  assert.equal(harness.persistenceSaves(), 1);
  harness.sandbox.document.visibilityState = 'hidden';
  for (const listener of harness.listeners.get('visibilitychange')) listener();
  await Promise.resolve();
  assert.equal(configWrites, 1, 'Quake writes native config before lifecycle flush');
  assert.equal(harness.persistenceDirty(), 2);
  assert.equal(harness.persistenceSaves(), 2);

  adapter.controllerChanged({ selection: 'auto', activeIndex: 0 });
  adapter.controllerFrame({ deltaMs: 16, actions: { forward: 1, jump: 1, lookX: 0.5, lookY: -0.25 } });
  assert.deepEqual(controllerButtons.slice(-2), [[1001, 1], [13, 1]], 'Quake adapter maps actions to native menu keys');
  nativeState = 1;
  adapter.controllerFrame({ deltaMs: 16, actions: { forward: 1, jump: 0, attack: 1, lookX: 0.5, lookY: -0.25 } });
  assert.ok(controllerReleases >= 1, 'Quake releases menu keys when native state changes');
  assert.ok(controllerButtons.some(call => call[0] === 1020 && call[1] === 1), 'Quake adapter maps trigger attack to native mouse one');
  assert.ok(controllerLooks.some(call => call[0] > 0 && call[1] < 0), 'Quake sends frame-scaled right-stick look to native mouse input');
  adapter.controllerChanged({ selection: 'disabled', activeIndex: 0 });
  assert.ok(controllerReleases >= 2, 'Quake releases controller-held input when disabled');

  nativeState = 1;
  harness.intervals.at(-1)();
  assert.equal(harness.shellState(), 'gameplay');
  nativeState = 3;
  harness.intervals.at(-1)();
  assert.equal(harness.shellState(), 'debrief');

  nativeState = 4;
  assert.equal(adapter.readEngineState(), 'loading');
  assert.equal(adapter.readCaptureIntent(), true);

  nativeState = 0;
  const event = {
    key: 'Enter', code: 'Enter', repeat: false, prevented: false, stopped: false,
    preventDefault() { this.prevented = true; },
    stopImmediatePropagation() { this.stopped = true; }
  };
  for (const listener of harness.listeners.get('keydown')) listener(event);
  assert.equal(menuDispatchCalls, 1, 'Quake dispatches the trusted menu key synchronously into native code');
  assert.equal(event.prevented, true);
  assert.equal(event.stopped, true, 'the delayed SDL copy of a directly dispatched menu key is suppressed');
  assert.equal(harness.stateChanges.at(-1).state, 'loading');
  assert.equal(harness.stateChanges.at(-1).capture, true);
  assert.equal(harness.stateChanges.at(-1).event, event);
  assert.equal(audioResumeCalls, 2, 'the trusted native menu transition resumes engine audio');
  const keyup = { ...event, prevented: false, stopped: false };
  for (const listener of harness.listeners.get('keyup')) listener(keyup);
  assert.equal(keyup.prevented, true);
  assert.equal(keyup.stopped, true);

  harness.intervals.at(-1)();
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeAudioState, '2');
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeRender, '1280x720');
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeProfile, 'modernized');
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeSensitivity, '8');
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeDemoPlayback, 'false');
  assert.equal(harness.sandbox.document.documentElement.dataset.quakeMenuActive, 'true');
  adapter.resize({ requestedWidth: 900, requestedHeight: 650 });
  assert.deepEqual(resizes.at(-1), [900, 650], 'modernized Quake forwards immediate dynamic viewport changes');
  assert.deepEqual(rates, [60], 'unsupported Quake frame limits default to 60');
  assert.equal(harness.context.qualityOptions.targetFps, 60);
  assert.equal(harness.context.qualityOptions.enabled, true);
  checkGameplayFrames(harness, harness.sandbox.Module, value => { nativeState = value; });
  adapter.preferencesChanged({ qualityProfile: 'modernized', targetFps: 60, dynamicQuality: true }, harness.context);
  assert.deepEqual(rates, [60], 'an unrelated preference change keeps the same sampler');
  adapter.resize({ requestedWidth: 3840, requestedHeight: 2160 });
  assert.deepEqual(resizes.at(-1), [1280, 720]);
  harness.context.qualityOptions.apply('balanced');
  assert.deepEqual(resizes.at(-1), [960, 540], 'scale the actual WinQuake ceiling even on a 4K display');
  adapter.preferencesChanged(harness.context.preferences.values(), harness.context);
  assert.deepEqual(resizes.at(-1), [960, 540], 'unrelated settings preserve the current step');
  harness.context.qualityOptions.apply('half');
  assert.deepEqual(resizes.at(-1), [640, 360]);
  adapter.resize({ requestedWidth: 1024, requestedHeight: 768 });
  assert.deepEqual(resizes.at(-1), [512, 384], 'keep the active ratio after native resize');
  adapter.resize({ requestedWidth: 180, requestedHeight: 360 });
  assert.deepEqual(resizes.at(-1), [320, 640], 'fit a small portrait viewport at the native minimum');
  adapter.resize({ requestedWidth: 1280, requestedHeight: 720 });
  adapter.resize({ requestedWidth: 0, requestedHeight: 0 });
  assert.deepEqual(resizes.at(-1), [640, 360], 'ignore hidden canvas sizes');
  adapter.preferencesChanged({ qualityProfile: 'modernized', targetFps: 60, dynamicQuality: false }, harness.context);
  assert.equal(harness.context.qualityOptions.enabled, false);
  assert.deepEqual(resizes.at(-1), [1280, 720], 'disabling adaptation restores full resolution immediately');
  adapter.preferencesChanged({ qualityProfile: 'original', targetFps: '30', dynamicQuality: true }, harness.context);
  assert.equal(harness.context.qualityOptions.targetFps, 30);
  assert.equal(harness.context.qualityOptions.enabled, false);
  assert.equal(harness.context.elements.dynamicRow.hidden, true);
  assert.deepEqual(resizes.at(-1), [640, 480]);
  assert.equal(harness.displays.at(-1).displayMode, '4:3');
  adapter.preferencesChanged({ qualityProfile: 'modernized', targetFps: 60, dynamicQuality: true }, harness.context);
  assert.deepEqual(profiles, [0, 1]);
  assert.deepEqual(rates, [60, 60, 30, 60]);
  nativeState = 1;
  adapter.captureLost({}, harness.context);
  assert.equal(openMenuCalls, 1);
  assert.equal(harness.shellState(), 'menu');
  adapter.inputCaptureChanged(true);
  assert.equal(captureValue, 1);
  checkControllerTransitions(adapter, controllerButtons, value => { nativeState = value; });
}

async function exerciseAdaptiveResolution() {
  if (!process.env.IDTECH2_FPS_SHELL) return;
  const { context, sandbox, displays } = baseHarness('quake');
  const queue = new Map();
  let nextId = 0;
  const clock = {
    document: sandbox.document,
    requestAnimationFrame(callback) { queue.set(++nextId, callback); return nextId; },
    cancelAnimationFrame(id) { queue.delete(id); }
  };
  vm.runInNewContext(fs.readFileSync(process.env.IDTECH2_FPS_SHELL, 'utf8'), clock);
  context.framework.createQualityController = clock.WasmGameFramework.createQualityController;
  const prefs = { qualityProfile: 'modernized', dynamicQuality: true, targetFps: 60 };
  context.preferences.values = () => prefs;
  const changes = [];
  let now = 0, count = 0, nativeState = 1;
  sandbox.fetch = async () => ({ ok: true, json: async () => dataManifest });
  sandbox.document.head.appendChild = script => {
    Object.assign(sandbox.Module, {
      FS: {}, callMain() {},
      _Q1_BrowserRuntimeState: () => nativeState,
      _Q1_BrowserPresentedFrames: () => count,
      _Q1_BrowserResize(w, h) { changes.push([w, h]); }
    });
    script.onload();
    sandbox.Module.onRuntimeInitialized();
  };
  function tick() {
    assert.equal(queue.size, 1, 'exactly one sampler is active');
    const [[id, callback]] = queue;
    queue.delete(id);
    callback(now);
  }
  function seconds(duration, fps) {
    for (let n = 0; n < duration; n++) {
      now += 1000;
      count += fps;
      tick();
    }
  }
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games/quake/web/game-adapter.js'), 'utf8'), sandbox);
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  await adapter.start(context);
  adapter.resize({ requestedWidth: 3840, requestedHeight: 2160 });
  changes.length = 0;
  tick();
  seconds(12, 30);
  assert.deepEqual(changes, [[960, 540], [640, 360]]);
  nativeState = 2;
  seconds(10, 60);
  assert.equal(changes.length, 2, 'pause must not restore levels');
  nativeState = 1;
  seconds(1, 0);
  seconds(12, 60);
  assert.deepEqual(changes.slice(2), [[960, 540], [1280, 720]], 'recover at the native frame cap');
  assert.equal(displays.length, 1, 'no quality change may switch display policy');
  prefs.targetFps = 30;
  adapter.preferencesChanged(prefs, context);
  tick();
  seconds(4, 12);
  assert.deepEqual(changes.at(-1), [960, 540]);
  prefs.dynamicQuality = false;
  adapter.preferencesChanged(prefs, context);
  tick();
  seconds(15, 1);
  assert.deepEqual(changes.at(-1), [1280, 720]);
  prefs.dynamicQuality = true;
  prefs.qualityProfile = 'original';
  adapter.preferencesChanged(prefs, context);
  tick();
  seconds(15, 1);
  assert.deepEqual(changes.at(-1), [640, 480]);
  sandbox.Module.onAbort('fixture');
  assert.equal(queue.size, 0, 'a fatal native exit stops adaptive sampling');
}

async function exerciseQuake2(basePath = '/', variant = 'quake2') {
  const harness = baseHarness(variant, basePath);
  const expansion = variant === 'quake2-xatrix' ? 'xatrix' : variant === 'quake2-rogue' ? 'rogue' : '';
  harness.context.framework.createWakeClient = options => ({
    async ensureRunning(metadata) {
      assert.equal(metadata.engine, 'quake2');
      assert.equal(metadata.variant, variant);
      assert.equal(metadata.expansion, expansion);
      assert.equal(metadata.mode, 'campaign');
      assert.equal(metadata.map, expansion === 'xatrix' ? 'xswamp' : 'rmine1');
      assert.equal(options.matchesStatus({ ...metadata, mode: 'deathmatch' }, metadata), false);
      return { ...metadata, wsPath: '/ws/quake2', connect: '127.0.0.1:27910', state: 'running' };
    }
  });
  let nativeState = 0;
  let ensureMenuCalls = 0;
  let captureValue = -1;
  const resizes = [];
  const qualities = [];
  let moduleOptions = null;
  let mainArguments = null;
  const controllerButtons = [];
  const controllerLooks = [];
  let controllerReleases = 0;
  let configWrites = 0;
  const engine = {
    FS: { filesystems: { IDBFS: {} } },
    callMain(args) { harness.lifecycle.push('main'); mainArguments = args; },
    _Q2Web_RuntimeState: () => nativeState,
    _Q2Web_CaptureIntent: () => nativeState === 4 ? 1 : 0,
    _Q2Web_SetInputCaptured(value) { captureValue = value; },
    _Q2Web_EnsureMenu() { ensureMenuCalls += 1; nativeState = 0; },
    _Q2Web_ResizeViewport(width, height) {
      resizes.push([width, height]);
      return Number(!this.rejectResize);
    },
    _Q2Web_SetFrameRate(fps) { this.target = fps; },
    _Q2Web_ApplyQuality(level) { qualities.push(level); },
    _Q2Web_AudioCallbacks: () => 1,
    _Q2Web_AudioNonzeroCallbacks: () => 1,
    _Q2Web_ControlsMask: () => 255,
    _Q2Web_RenderWidth: () => 1280,
    _Q2Web_RenderHeight: () => 720,
    _Q2Web_ViewWidth: () => 1280,
    _Q2Web_ViewHeight: () => 720,
    _Q2Web_FovX100: () => 10600,
    _Q2Web_FovY100: () => 7400,
    _Q2Web_ControllerKey(key, down) { controllerButtons.push([key, down]); },
    _Q2Web_ControllerLook(x, y) { controllerLooks.push([x, y]); },
    _Q2Web_ControllerReleaseAll() { controllerReleases += 1; },
    _Q2Web_WriteConfiguration() { configWrites += 1; moduleOptions.quake2PersistenceChanged(false); }
  };
  harness.sandbox.fetch = async target => {
    assert.equal(target, basePath + 'wasm-game-data.json');
    return { ok: true, json: async () => dataManifest };
  };
  harness.sandbox.document.head.appendChild = script => {
    assert.equal(script.src, basePath + 'quake2.js?v=20260821-expansions3');
    harness.sandbox.createQuake2Module = async options => { moduleOptions = options; return engine; };
    script.onload();
  };
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games/quake2/web/game-adapter.js'), 'utf8'), harness.sandbox,
    { filename: 'games/quake2/web/game-adapter.js' });
  const adapter = harness.sandbox.WasmGameAdapter;
  await adapter.init(harness.context);
  assert.equal(harness.context.elements.canvas.id, 'canvas',
    'Quake II exposes the selector required by Emscripten SDL before native startup');
  await adapter.start(harness.context);
  assert.equal(moduleOptions.noInitialRun, true, 'Quake II defers native main until persistence restore');
  assert.equal(Object.hasOwn(moduleOptions, 'arguments'), false, 'Quake II cannot auto-run with pre-restore arguments');
  assert.deepEqual(harness.lifecycle, ['attach', 'main'], 'Quake II restores IDBFS before native main');
  assert.ok(mainArguments.includes('"Test Ranger"'), 'Quake II keeps spaces when +set is parsed as command text');
  assert.ok(mainArguments.includes('120'), 'Quake II hands the FPS target to native arguments');
  assert.deepEqual(Array.from(mainArguments.slice(0, 4)), ['-datadir', '/data', '-userdir', `/persistent/idtech2/${variant}`]);
  assert.equal(moduleOptions.quake2WebSocketUrl, '', 'module creation must not initiate a managed connection');
  assert.equal(engine.quake2WebSocketUrl, expansion ? `ws://localhost${basePath}ws/quake2` : '');
  assert.equal(moduleOptions.quake2Expansion, expansion);
  moduleOptions.quake2PersistenceChanged(true);
  await Promise.resolve();
  assert.equal(harness.persistenceDirty(), 1);
  assert.equal(harness.persistenceSaves(), 1);
  harness.sandbox.document.visibilityState = 'hidden';
  for (const listener of harness.listeners.get('visibilitychange')) listener();
  await Promise.resolve();
  assert.equal(configWrites, 1, 'Quake II writes native config before lifecycle flush');
  assert.equal(harness.persistenceDirty(), 2);
  assert.equal(harness.persistenceSaves(), 2);
  assert.deepEqual(Array.from(harness.context.qualityOptions.profiles), ['ultra', 'high', 'medium']);
  assert.deepEqual(qualities, [2], 'Quake II applies the selected real quality ceiling');
  checkGameplayFrames(harness, engine, value => { nativeState = value; });
  assert.equal(engine.target, 120);
  const clicks = [];
  engine._Q2Web_MenuPointer = (...args) => clicks.push(args);
  const point = { normalizedX: 0.25, normalizedY: 0.5, inside: true, button: 0 };
  adapter.pointerMove(point);
  adapter.pointerButton({ ...point, pressed: true }, { pointerId: 1 });
  adapter.pointerButton(point, { pointerId: 2 });
  adapter.pointerButton(point, { pointerId: 1 });
  adapter.pointerButton({ ...point, pressed: true, button: 2 });
  adapter.pointerMove({ ...point, captured: true });
  assert.deepEqual(clicks, [[0.25, 0.5, 0], [0.25, 0.5, 1], [0.25, 0.5, 2]]);
  adapter.preferencesChanged({ qualityProfile: 'high', dynamicQuality: false, targetFps: '30' }, harness.context);
  assert.equal(engine.target, 30);
  assert.equal(harness.context.qualityOptions.enabled, false);
  assert.deepEqual(Array.from(harness.context.qualityOptions.profiles), ['high', 'medium']);
  assert.equal(qualities.at(-1), 1);

  adapter.controllerChanged({ selection: 'auto', activeIndex: 2 });
  adapter.controllerFrame({ deltaMs: 20, actions: { backward: 1, jump: 1, lookX: -0.4, lookY: 0.3 } });
  assert.deepEqual(controllerButtons.slice(-2), [[1002, 1], [13, 1]], 'Quake II adapter maps actions to native menu keys');
  nativeState = 1;
  adapter.controllerFrame({ deltaMs: 20, actions: { backward: 1, jump: 0, attack: 1, lookX: -0.4, lookY: 0.3 } });
  assert.ok(controllerReleases >= 1, 'Quake II releases menu keys when native state changes');
  assert.ok(controllerButtons.some(call => call[0] === 1020 && call[1] === 1), 'Quake II adapter maps trigger attack to native mouse one');
  assert.ok(controllerLooks.some(call => call[0] < 0 && call[1] > 0), 'Quake II sends frame-scaled right-stick look to native mouse input');
  adapter.controllerChanged({ selection: 'auto', activeIndex: null });
  assert.ok(controllerReleases >= 2, 'Quake II releases controller-held input on disconnect');

  nativeState = 1;
  harness.intervals.at(-1)();
  assert.equal(harness.shellState(), 'gameplay');
  nativeState = 3;
  harness.intervals.at(-1)();
  assert.equal(harness.shellState(), 'debrief');

  nativeState = 4;
  assert.equal(adapter.readEngineState(), 'loading');
  assert.equal(adapter.readCaptureIntent(), true);

  nativeState = 1;
  const event = { key: 'Enter' };
  for (const listener of harness.listeners.get('keyup')) listener(event);
  await Promise.resolve();
  assert.equal(harness.stateChanges.at(-1).state, 'gameplay');
  assert.equal(harness.stateChanges.at(-1).capture, true);
  assert.equal(harness.stateChanges.at(-1).event, event);
  adapter.resize({ requestedWidth: 1111, requestedHeight: 777 });
  assert.deepEqual(resizes.at(-1), [1111, 777], 'Quake II resizes native rendering without a delayed adapter timer');
  engine.rejectResize = true;
  adapter.resize({ requestedWidth: 150, requestedHeight: 300 });
  assert.deepEqual(resizes.at(-1), [320, 640], 'preserve portrait aspect at the native minimum width');
  const failedResizeCount = resizes.length;
  engine.rejectResize = false;
  harness.intervals.at(-1)();
  harness.intervals.at(-1)();
  assert.equal(resizes.length, failedResizeCount + 1, 'retry only until the pending size is accepted');
  adapter.resize({ requestedWidth: 9000, requestedHeight: 4500 });
  assert.deepEqual(resizes.at(-1), [8192, 4096]);
  adapter.captureLost({}, harness.context);
  assert.equal(ensureMenuCalls, 1);
  assert.equal(captureValue, 0);
  assert.equal(harness.shellState(), 'menu');
  checkControllerTransitions(adapter, controllerButtons, value => { nativeState = value; });

  nativeState = 1;
  let interrupted = 0, restored = 0, presents = -1, shown = 0;
  const cleared = new Set();
  harness.sandbox.window.clearInterval = id => { cleared.add(id); };
  harness.context.showRuntime = () => { shown++; };
  harness.context.showLoading = () => harness.context.setEngineState('loading');
  engine._Q2Web_PresentedFrames = () => presents;
  engine._Q2Web_ContextLost = () => { interrupted++; };
  engine._Q2Web_ContextRestored = () => { restored++; nativeState = 2; };
  const beforeResize = resizes.length;
  const beforeButtons = controllerButtons.length;
  adapter.contextLost({}, harness.context);
  adapter.contextLost({}, harness.context);
  assert.equal(interrupted, 1);
  assert.equal(harness.shellState(), 'paused');
  assert.equal(adapter.readEngineState(), 'paused');
  assert.equal(adapter.readCaptureIntent(), false);
  assert.equal(harness.persistenceSaves(), 3);
  adapter.resize({ requestedWidth: 777, requestedHeight: 444 });
  adapter.controllerFrame({ deltaMs: 16, actions: { jump: 1 } });
  assert.equal(resizes.length, beforeResize);
  assert.equal(controllerButtons.length, beforeButtons);
  adapter.contextRestored({}, harness.context);
  adapter.contextRestored({}, harness.context);
  const first = harness.intervals.at(-1);
  const firstId = harness.intervals.length;
  first();
  assert.equal(shown, 0, 'a WebGL event alone cannot prove a working renderer');
  assert.equal(resizes.length, beforeResize, 'defer resizing until a native swap');
  assert.equal(qualities.at(-1), 1, 'defer new preferences until a native swap');
  harness.sandbox.document.hidden = true;
  for (let i = 0; i < 160; i++) first();
  assert.equal(harness.shellState(), 'paused');
  harness.sandbox.document.hidden = false;
  presents++;
  first();
  first();
  assert.equal(shown, 1, 'a native swap including counter rollover finishes recovery once');
  assert.ok(cleared.has(firstId));
  assert.equal(restored, 1);
  assert.equal(qualities.at(-1), 2);
  assert.equal(harness.shellState(), 'paused', 'no automatic recapture');
  assert.deepEqual(resizes.at(-1), [777, 444], 'restore the viewport requested while WebGL was lost');
  adapter.resize({ requestedWidth: 777, requestedHeight: 444 });
  assert.deepEqual(resizes.at(-1), [777, 444]);
  adapter.contextLost({}, harness.context);
  const abandoned = harness.intervals.at(-1);
  adapter.contextRestored({}, harness.context);
  adapter.contextLost({}, harness.context);
  const active = harness.intervals.at(-1);
  assert.notEqual(abandoned, active);
  presents++;
  abandoned();
  assert.equal(shown, 1, 'a stale frame must not finish another recovery');
  const stall = basePath !== '/';
  if (stall) adapter.contextRestored({}, harness.context);
  for (let i = 0; i < 149; i++) active();
  assert.equal(harness.shellState(), 'paused');
  active();
  assert.equal(harness.shellState(), 'crashed');
  assert.match(harness.stateChanges.at(-1).message, stall ? /did not present a frame/ : /restore Quake II graphics/);
  assert.equal(interrupted, stall ? 4 : 3, 'pause the native loop if its renderer cannot resume');
  const previous = restored;
  adapter.contextRestored({}, harness.context);
  presents++;
  active();
  assert.equal(restored, previous, 'a late event cannot restart a failed engine');
  assert.equal(shown, 1);
}

async function exerciseSoloCampaign(variant) {
  const pack = variant.split('-')[1];
  const managed = '/persistent/idtech2/' + variant;
  const solo = managed + '-solo';
  const slot = '/' + pack + '/save/save1/';
  const saved = new Map([['server.ssv', 'level2'], ['game.ssv', pack], ['level2.sv2', 'state'], ['level2.sav', 'progress']]);
  const records = new Map([[managed, new Map([['config.cfg', 'co-op settings']])]]);
  const expected = new Map([...saved].map(([k, v]) => [slot + k, v]));
  for (const attempt of [1, 2]) {
    const base = '/' + variant + '/';
    const { sandbox, context } = baseHarness(variant, base);
    const controls = {};
    const document = sandbox.document;
    const play = context.elements.play = {
      before() {},
      disabled: true, hidden: true,
      addEventListener(type, handler) { this[type] = handler; },
      insertAdjacentElement(where, button) { controls[button.id] = button; }
    };
    let submissions = 0, mirror, mount, factoryOptions, entered = 0, writes = 0;
    context.elements.form = { requestSubmit(button) { assert.equal(button, play); submissions++; } };
    sandbox.MutationObserver = class {
      constructor(listener) { mirror = listener; }
      observe(target) { assert.equal(target, play); }
    };
    document.createElement = tag => tag === 'button'
      ? { addEventListener(type, handler) { this[type] = handler; } } : { append() {} };
    sandbox.fetch = async () => ({ ok: true, json: async () => dataManifest });
    context.framework.createWakeClient = () => ({ ensureRunning() { assert.fail('solo cannot wake a room'); } });
    context.persistence = framework.createPersistenceManager({
      namespace: variant, root: managed, requestDurability: false, intervalMs: 0, debounceMs: 0
    });
    let disk;
    let failAttach = attempt === 1;
    const FS = {
      filesystems: { IDBFS: {} },
      mkdirTree(root) { assert.equal(root, solo); },
      mount(type, _, path) { assert.equal(type, this.filesystems.IDBFS); mount = path; },
      syncfs(populate, done) {
        if (populate && failAttach) {
          failAttach = false;
          return done(new Error('fixture storage unavailable'));
        }
        if (populate) disk = new Map(records.get(mount));
        else { records.set(mount, new Map(disk)); writes++; }
        done(null);
      }
    };
    // A previously loaded base or other expansion factory must never win.
    sandbox.createQuake2Module = () => assert.fail('wrong game module');
    sandbox['createQuake2_' + (pack === 'rogue' ? 'xatrix' : 'rogue')] = sandbox.createQuake2Module;
    let failScript = attempt === 1;
    document.head.appendChild = script => {
      assert.equal(script.src, base + variant + '.js');
      if (failScript) { failScript = false; return script.onerror(); }
      sandbox['createQuake2_' + pack] = async options => {
        factoryOptions = options;
        assert.equal(options.quake2Expansion, pack);
        assert.equal(options.quake2WebSocketUrl, '');
        assert.equal(options.quake2OwnerData.entries.length, 4);
        assert.equal(options.quake2OwnerData.entries.at(-1).policy.key, pack + '-pak0.pak');
        return {
          FS,
          callMain(args) {
            entered++;
            assert.equal(mount, solo);
            assert.equal(args[args.indexOf('-userdir') + 1], solo);
            assert.equal(args[args.indexOf('game') + 1], pack);
            assert.equal(args.at(-1), '+menu_game');
            assert.ok(!args.includes('+connect') && !args.includes('+map') && !args.includes('+newgame'));
            assert.deepEqual(disk, attempt === 1 ? new Map() : expected, 'restore before native main');
          },
          _Q2Web_NetworkConnect() { assert.fail('no relay in solo'); },
          _Q2Web_ApplyQuality() {}
        };
      };
      script.onload();
    };
    vm.runInNewContext(fs.readFileSync(path.join(repo, 'games/quake2/web/game-adapter.js'), 'utf8'), sandbox);
    const adapter = sandbox.WasmGameAdapter;
    await adapter.init(context);
    assert.equal(play.textContent, 'Join Co-op');
    const button = controls['solo-campaign'];
    assert.ok(button.hidden && button.disabled && controls['join-deathmatch'].hidden);
    button.click();
    assert.equal(submissions, 0);
    play.hidden = play.disabled = false;
    mirror();
    assert.ok(!button.hidden && !button.disabled && !controls['join-deathmatch'].disabled);
    button.click();
    assert.equal(submissions, 1);
    if (attempt === 1) {
      await assert.rejects(adapter.start(context), /Could not load/);
      await assert.rejects(adapter.start(context), /storage unavailable/);
      assert.equal(entered, 0);
    }
    await adapter.start(context);
    assert.equal(entered, 1);
    if (attempt === 1) {
      disk = new Map(expected);
      factoryOptions.quake2PersistenceChanged(true);
      await new Promise(resolve => setImmediate(resolve));
      assert.ok(writes > 0, 'manual save must flush before page teardown');
      assert.deepEqual(records.get(solo), expected);
    }
    context.persistence.discard();
    assert.deepEqual(records.get(managed), new Map([['config.cfg', 'co-op settings']]));
  }
}

async function exerciseDedicated(variant, client, choice = '') {
  const q1 = variant === 'quake';
  const game = q1 ? 'quake' : 'quake2';
  const { sandbox, context } = baseHarness(variant, '/' + variant + '/');
  const expansion = variant.split('-')[1] || '';
  if (client) sandbox.location.search = '?client=' + client;
  let join, args, captured, chooser;
  const [prefix, count, stock] = ({
    quake: ['dm', 6, 'dm2'], quake2: ['q2dm', 8, 'q2dm1'],
    'quake2-xatrix': ['xdm', 7, 'xdm1'], 'quake2-rogue': ['rdm', 14, 'rdm1']
  })[variant];
  let tries = 0;
  context.framework.createWakeClient = options => ({
    async ensureRunning(metadata) {
      if (choice === 'rotate') {
        assert.equal(metadata.rotateMaps, true);
        assert.ok(!Object.hasOwn(metadata, 'map'));
      } else {
        assert.equal(metadata.map, choice === 'last' ? prefix + count : stock);
        assert.ok(!metadata.rotateMaps);
      }
      if (!q1) assert.equal(metadata.mode, 'deathmatch');
      const result = { ...metadata, state: 'running', wsPath: '/ws/' + game };
      assert.equal(options.matchesStatus(result, metadata), true);
      assert.equal(options.matchesStatus({ ...result, engine: 'other' }, metadata), false);
      return result;
    }
  });
  context.shell.inputCaptured = () => true;
  context.elements.play = {
    before(box) {
      assert.equal(box.children[0].textContent, 'Deathmatch map');
      chooser = box.children[1].children[0];
    },
    addEventListener() {},
    insertAdjacentElement(where, button) { assert.equal(where, 'afterend'); if (button.id === 'join-deathmatch') join = button; }
  };
  context.elements.form = { requestSubmit(button) { assert.equal(button, context.elements.play); } };
  sandbox.document.createElement = tag => tag === 'button'
    ? { addEventListener(type, listener) { this[type] = listener; } } : { children: [], append(...items) { this.children.push(...items); } };
  sandbox.fetch = async () => ({ ok: true, json: async () => dataManifest });
  const module = {
    FS: {},
    callMain(argv) { args = argv; },
    _Q1_BrowserSetInputCaptured(value) { captured = value; },
    _Q2Web_SetInputCaptured(value) { captured = value; },
    _Q2Web_ApplyQuality() {}
  };
  sandbox.document.head.appendChild = script => {
    if (q1) {
      if (!tries++) return script.onerror();
      Object.assign(sandbox.Module, module);
      sandbox.Module.onRuntimeInitialized();
    } else {
      sandbox.createQuake2Module = async () => ({ ...module });
    }
    script.onload();
  };
  if (!q1) context.persistence.attach = async () => {
    if (!tries++) throw new Error('IDBFS failed');
  };
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games', game, 'web/game-adapter.js'), 'utf8'), sandbox);
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  assert.equal(chooser.id, 'deathmatch-map');
  const options = chooser.children.map(option => option.value);
  assert.equal(options[0], stock);
  assert.equal(options.pop(), 'rotate');
  assert.deepEqual(options.sort(), Array.from({ length: count }, (_, i) => prefix + (i + 1)).sort());
  chooser.value = choice === 'last' ? prefix + count : choice || stock;
  join.click();
  await assert.rejects(adapter.start(context), q1 ? /Could not load/ : /IDBFS failed/);
  assert.equal(args, undefined);
  await adapter.start(context);
  assert.ok(args.includes('+connect'));
  assert.equal(args[args.indexOf(q1 ? '+name' : 'name') + 1],
    client ? 'Browser' + client : q1 ? 'Test Ranger' : '"Test Ranger"');
  assert.equal(captured, 1, 'an early successful capture must enter the initialized engine');
}

async function exerciseRoomRetry(variant, mode) {
  const { sandbox, context } = baseHarness(variant, '/games/' + variant + '/');
  const game = variant === 'quake' ? 'quake' : 'quake2';
  const managed = '/persistent/idtech2/' + variant;
  const controls = {};
  const play = context.elements.play = {
    before() {},
    addEventListener(type, handler) { this[type] = handler; },
    insertAdjacentElement(_where, button) { controls[button.id] = button; }
  };
  context.elements.form = { requestSubmit(submitter) { assert.equal(submitter, play); } };
  sandbox.document.createElement = tag => tag === 'button'
    ? { addEventListener(type, handler) { this[type] = handler; } } : { append() {} };
  sandbox.fetch = async () => ({ ok: true, json: async () => dataManifest });

  // Real manager, simulated in-memory IDBFS and page lifecycle.
  const subscribers = new Set();
  const target = {
    addEventListener(_event, listener) { subscribers.add(listener); },
    removeEventListener(_event, listener) { subscribers.delete(listener); }
  };
  context.persistence = framework.createPersistenceManager({
    namespace: variant, root: managed, visibilityTarget: target, pageTarget: target,
    requestDurability: false, intervalMs: 0
  });
  let failure = 'script', wakes = 0, writes = 0, mains = 0, opens = 0;
  const relayPath = '/ws/' + game + '?room=fixture';
  const relayUrl = 'ws://localhost/games/' + variant + relayPath;
  function makeEngine() {
    let mounted;
    return {
      FS: {
        filesystems: { IDBFS: {} },
        mkdirTree() {},
        mount(type, _, mountpoint) {
          if (mounted) throw Object.assign(new Error(), { errno: 10 });
          mounted = { type, mountpoint };
        },
        lookupPath() { return { node: { mounted } }; },
        syncfs(populate, done) {
          if (populate && failure === 'restore') return done(new Error('fixture restore failed'));
          if (!populate) writes++;
          done(null);
        }
      },
      _Q2Web_ApplyQuality() {},
      _Q2Web_NetworkConnect() {
        assert.equal(this.quake2WebSocketUrl, relayUrl);
        opens++;
      },
      callMain(args) {
        assert.ok(args.includes('+connect'));
        assert.equal(this[game + 'WebSocketUrl'], relayUrl);
        mains++;
      }
    };
  }
  sandbox.document.head.appendChild = script => {
    if (failure === 'script') return script.onerror();
    if (game === 'quake') {
      Object.assign(sandbox.Module, makeEngine());
      sandbox.Module.onRuntimeInitialized();
    } else {
      sandbox.createQuake2Module = async () => makeEngine();
    }
    script.onload();
  };
  context.framework.createWakeClient = () => ({
    async ensureRunning(metadata) {
      wakes++;
      assert.equal(metadata.mode || 'deathmatch', mode);
      assert.equal(context.persistence.status().attached, 1, 'restore must complete before wake');
      if (failure === 'conflict') throw new Error('Server wake failed with HTTP 409.');
      if (failure === 'unavailable') throw new Error('Server wake failed with HTTP 503.');
      const status = { ...metadata, state: 'running', wsPath: relayPath };
      if (failure === 'missing') delete status.wsPath;
      if (failure === 'changed') status.engine = 'other';
      return status;
    }
  });
  vm.runInNewContext(fs.readFileSync(path.join(repo, 'games', game, 'web/game-adapter.js'), 'utf8'), sandbox);
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  const join = mode === 'deathmatch' ? controls['join-deathmatch'] : play;
  for (const [stage, expected] of [
    ['script', /Could not load/], ['restore', /fixture restore failed/],
    ['conflict', mode === 'deathmatch' ? /Join Deathmatch/ : /Join Co-op/],
    ['unavailable', /HTTP 503/], ['changed', /different game/], ['missing', /room address/]
  ]) {
    failure = stage;
    join.click();
    await assert.rejects(adapter.start(context), expected);
    if (stage === 'script' || stage === 'restore') assert.equal(wakes, 0);
    assert.equal(context.persistence.status().attached, 0);
    assert.equal(subscribers.size, 0);
    assert.equal(mains + opens + writes, 0);
  }
  failure = null;
  join.click();
  await adapter.start(context);
  assert.equal(wakes, 5);
  assert.equal(mains, 1);
  assert.equal(opens, game === 'quake' ? 0 : 2);
  assert.equal(writes, 0);
  assert.equal(context.persistence.status().attached, 1);
  assert.ok(subscribers.size > 0);
  context.persistence.discard();
  assert.equal(subscribers.size, 0);
}

(async () => {
  assert.equal(manifest.fullscreen, true);
  assert.equal(manifest.identity, true);
  for (const variant of ['quake', 'quake2', 'quake2-xatrix', 'quake2-rogue']) {
    assert.equal(manifest.variants[variant].pwa.icons.length, 2);
    assert.ok(manifest.variants[variant].icon);
    assert.equal(manifest.variants[variant].controller.mode, 'wasdMouse');
    assert.equal(manifest.variants[variant].persistence.root, '/persistent/idtech2/{variant}');
    assert.ok(dataManifest.variants[variant].files.every(file => file.sha256));
  }
  assert.equal(manifest.variants.quake.displayMode, '4:3');
  assert.equal(manifest.variants.quake.menuCursor, 'none');
  assert.equal(manifest.variants.quake.nativeManaged, true);
  assert.equal(manifest.variants.quake.dynamicQuality, true);
  const bounds = fs.readFileSync(path.join(quakeSource, 'WinQuake/r_shared.h'), 'utf8');
  assert.match(bounds, /#define\s+MAXWIDTH\s+1280\b/);
  assert.match(bounds, /#define\s+MAXHEIGHT\s+1024\b/);
  assert.deepEqual(manifest.variants.quake.profiles.map(profile => profile.value), ['original', 'modernized']);
  assert.equal(manifest.variants.quake2.displayMode, 'dynamic');
  assert.equal(manifest.variants.quake2.menuCursor, 'browser');
  assert.equal(manifest.variants.quake2.resizeTransition, 'immediate');
  assert.equal(manifest.variants['quake2-xatrix'].displayMode, 'dynamic');
  assert.equal(manifest.variants['quake2-rogue'].displayMode, 'dynamic');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/sys_emscripten.c'), 'utf8'), /cl\.intermission[\s\S]*return 3;/);
  const quakeSystemSource = fs.readFileSync(path.join(quakeSource, 'WinQuake/sys_emscripten.c'), 'utf8');
  assert.match(quakeSystemSource, /scr_disabled_for_loading[\s\S]*return 4;/,
    'Quake must distinguish native loading from controllable gameplay');
  assert.match(quakeSystemSource, /cls\.demoplayback[\s\S]*browser_capture_intent = false;[\s\S]*return 0;/,
    'Quake attract demos must not claim controllable gameplay or capture input');
  assert.match(quakeSystemSource, /if \(browser_capture_intent && cls\.demoplayback\)[\s\S]*return 4;[\s\S]*if \(cls\.demoplayback\)/,
    'trusted New Game intent must win over stale attract-demo state until the next native frame');
  assert.match(quakeSystemSource, /Q1_BrowserArmCaptureIntent[\s\S]*browser_capture_intent && Q1_BrowserRuntimeState\(\) == 4/,
    'Quake New Game/Load must expose native capture intent');
  assert.match(quakeSystemSource, /Q1_BrowserDispatchMenuKey[\s\S]*M_Keydown\(K_ENTER\)/,
    'Quake must process trusted Enter synchronously before browser activation expires');
  assert.match(quakeSystemSource, /wasm_browser_defaults_version[\s\S]*sensitivity", "8"/,
    'Quake must migrate once to fast WASD/mouselook defaults without overwriting later user config');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/keys.c'), 'utf8'),
    /if \(\*keybindings\[i\]\)[\s\S]*fprintf \(f, "unbind/,
    'Quake config must retain explicitly unbound legacy look keys across reloads');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/vid_emscripten.c'), 'utf8'),
    /Q1_BrowserResize[\s\S]*MAXWIDTH[\s\S]*MAXHEIGHT[\s\S]*VID_ResizeBuffers/,
    'modernized Quake must resize its native software framebuffer within original renderer bounds');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/vid_emscripten.c'), 'utf8'),
    /vid\.aspect = Sys_BrowserModernized\(\)[\s\S]*\? 1\.0f/,
    'modernized Quake must use square pixels instead of forcing a 4:3 projection into wide buffers');
  assert.match(quakeSystemSource, /Q1_BrowserControllerKey[\s\S]*Q1_BrowserControllerReleaseAll/,
    'Quake controller mapping and targeted release must enter native input');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/common.c'), 'utf8'), /-userdir[\s\S]*COM_AddGameDirectory \(userdir\)/,
    'Quake persistent directory must be the highest-priority writable search path');
  assert.match(fs.readFileSync(path.join(quakeSource, 'WinQuake/menu.c'), 'utf8'),
    /Q1_BrowserArmCaptureIntent \(\);[\s\S]*map start/,
    'Quake must arm capture from the native New Game action');
  const demoSource = fs.readFileSync(path.join(quakeSource, 'WinQuake/cl_main.c'), 'utf8');
  assert.match(demoSource, /cls\.demonum >= MAX_DEMOS \|\| !cls\.demos\[cls\.demonum\]\[0\]/,
    'Quake must bounds-check the attract-demo index before dereferencing it');
  assert.doesNotMatch(fs.readFileSync(path.join(quakeSource, 'WinQuake/vid_emscripten.c'), 'utf8'),
    /SDL_CreateWindow\([\s\S]*?SDL_WINDOW_RESIZABLE/,
    'fixed-resolution Quake must not let hidden-canvas CSS collapse its SDL window to zero');
  const quake2SystemSource = fs.readFileSync(path.join(quake2Source, 'src/backends/web/main.c'), 'utf8');
  assert.match(quake2SystemSource, /PM_FREEZE[\s\S]*return 3;/);
  assert.match(quake2SystemSource, /Q2Web_ArmCaptureIntent[\s\S]*q2web_capture_intent && Q2Web_RuntimeState\(\) == 4/,
    'Quake II JOIN/New Game must expose native capture intent');
  assert.match(quake2SystemSource, /Q2Web_ControllerKey[\s\S]*Q2Web_ControllerReleaseAll/,
    'Quake II controller mapping and targeted release must enter native input');
  assert.match(quake2SystemSource, /q2web_started = true;\s*Qcommon_Init\(argc, argv\);/,
    'Quake II must enable browser exports before its simulated infinite main loop');
  assert.match(quake2SystemSource, /GLimp_ResizeWebViewport\(width, height\)/,
    'Quake II must resize the live browser window without unloading its statically linked renderer');
  assert.doesNotMatch(quake2SystemSource.match(/Q2Web_ResizeViewport[\s\S]*?\n}/)?.[0] || '', /vid_restart/,
    'Quake II browser viewport changes must not use the shared-library restart path');
  assert.match(fs.readFileSync(path.join(quake2Source, 'src/client/menu/menu.c'), 'utf8'),
    /Q2Web_ArmCaptureIntent\(\);[\s\S]*cls\.key_dest = key_game/,
    'Quake II must arm capture at the native menu-to-game transition');
  await exerciseQuake();
  await exerciseAdaptiveResolution();
  await exerciseQuake2();
  await exerciseQuake('/quake1/');
  for (const variant of ['quake2', 'quake2-xatrix', 'quake2-rogue']) {
    await exerciseQuake2(`/${variant}/`, variant);
  }
  for (const variant of Object.keys(manifest.variants)) {
    await exerciseCacheRepair(variant);
    await exerciseDedicated(variant);
    await exerciseDedicated(variant, null, 'last');
    await exerciseDedicated(variant, null, 'rotate');
    await exerciseRoomRetry(variant, 'deathmatch');
    if (variant.includes('-')) await exerciseRoomRetry(variant, 'campaign');
  }
  for (const variant of ['quake2-xatrix', 'quake2-rogue']) await exerciseSoloCampaign(variant);
  await exerciseDedicated('quake', '2');
  await exerciseDedicated('quake2', '3');
  console.log('Verified Quake and Quake II identity, state, capture, persistence, controller, resize, quality, PWA, and data-cache behavior.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
