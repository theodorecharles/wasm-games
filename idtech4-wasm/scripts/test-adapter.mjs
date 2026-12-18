#!/usr/bin/env node
import assert from 'node:assert/strict';
import {createHash, webcrypto} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {publicPathRuntime} from './public-path-runtime.mjs';

const site = path.resolve(process.argv[2] || new URL('../build/site', import.meta.url).pathname);
// Without an explicit package, exercise the current source using the staged
// icon and data fixtures. Never silently test a historical adapter instead.
const launcher = process.argv[2] ? site : new URL('../site', import.meta.url).pathname;
const input = fs.readFileSync(process.env.IDTECH4_ADAPTER_SOURCE || path.join(launcher, 'game-adapter.js'), 'utf8');
const adapterSource = !process.argv[2] && process.env.IDTECH4_PREFIX_TEST === '1' && !process.env.IDTECH4_ADAPTER_SOURCE
  ? publicPathRuntime('game-adapter.js', input) : input;
const config = JSON.parse(fs.readFileSync(path.join(launcher, 'wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(fs.readFileSync(path.join(site, 'wasm-game-data.json'), 'utf8'));
const frameworkSource = [
  process.env.WASM_GAME_FRAMEWORK_DIR && path.join(process.env.WASM_GAME_FRAMEWORK_DIR, 'dist/wasm-game-framework.js'),
  new URL('../../../wasm-game-framework/dist/wasm-game-framework.js', import.meta.url),
  new URL('../.work/wasm-game-framework/dist/wasm-game-framework.js', import.meta.url)
].find(file => file && fs.existsSync(file));
assert.ok(frameworkSource, 'Provide WASM_GAME_FRAMEWORK_DIR for the quality controller tests');
const framework = new vm.Script(fs.readFileSync(frameworkSource, 'utf8'), {filename: 'wasm-game-framework.js'});
const plain = value => JSON.parse(JSON.stringify(value));

assert.equal(config.displayMode, 'dynamic');
assert.equal(config.nativeManaged, true);
assert.equal(config.resizeTransition, 'immediate');
assert.equal(config.pointerWidth, 640);
assert.equal(config.pointerHeight, 480);
assert.equal(config.pointerFit, 'contain');
assert.equal(config.controller.mode, 'wasdMouse',
  'all six launchers must offer the native gamepad bridge');
assert.equal(config.persistence.root, '/save/{variant}');
assert.equal(config.dynamicQuality, true);
assert.equal(config.defaultDynamicQuality, false);
assert.equal(config.fps, true);
assert.deepEqual(config.fpsTargets, [30, 60, 120]);
for (const variant of ['doom3', 'roe', 'quake4', 'prey']) assert.equal(config.variants[variant].identity, false);
for (const variant of ['doom3-mp', 'quake4-mp']) assert.equal(config.variants[variant].identity, true);
for (const [variant, value] of Object.entries(config.variants)) {
  assert.match(value.description, /^Still in development/);
  assert.ok(value.icon && fs.existsSync(path.join(site, value.icon.slice(1))), `${variant} icon must be staged`);
  assert.ok(value.pwa?.icons?.length, `${variant} needs variant-aware PWA icons`);
  for (const icon of value.pwa.icons) assert.ok(fs.existsSync(path.join(site, icon.src.slice(1))), `${variant} PWA icon must be staged`);
}
assert.equal(new Set(Object.keys(config.variants).map(variant => config.persistence.root.replace('{variant}', variant))).size, 6,
  'every suite variant needs an isolated persistence mount');

// Use tiny file stand-ins and the real framework data cache. A corrupt
// archive with intact ZIP magic and size must be replaced in isolation.
async function checkCacheRepair(policy) {
  const warnings = [];
  const context = {Blob, crypto: webcrypto, console: {warn: (...args) => warnings.push(args)}};
  framework.runInNewContext(context);
  const bytes = Uint8Array.of(80, 75, 3, 4, 42);
  const archive = (name, data = bytes) => Object.assign(new Blob([data]), {name});
  const digest = createHash('sha256').update(bytes).digest('hex');
  const files = Array.from(policy.files).slice(0, 2).map(spec => ({
    ...spec, sha256: digest, size: bytes.length, magic: [80, 75, 3, 4]
  }));
  const owner = context.WasmGameFramework.createOwnerDataSet({namespace: 'idtech4-fixture', files});
  const damaged = archive(files[0].name, Uint8Array.of(80, 75, 3, 4, 43));
  await owner.cache.put(files[0].key, damaged);
  await owner.cache.put(files[1].key, archive(files[1].name));
  const reads = [];
  const load = () => owner.load(spec => {
    reads.push(spec.key);
    return archive(spec.name);
  }, {persist: false});
  const result = await load();
  assert.deepEqual(reads, [files[0].key]);
  assert.deepEqual(Array.from(result.entries, entry => entry.cached), [false, true]);
  assert.equal(warnings.length, 1);
  assert.match(warnings[0][1].message, /SHA-256/);
  assert.ok((await load()).entries.every(entry => entry.cached));
  assert.equal(reads.length, 1);
  await owner.cache.remove(files[1].key);
  await assert.rejects(owner.load(spec => archive(spec.name, damaged), {persist: false}), /SHA-256/,
    'repair selection cannot weaken validation of a new download');
  assert.equal(await owner.cache.get(files[1].key), null);
}

// Exercise actual controller normalization and device selection before
// the native worker bridge. Use a separate scheduler from quality sampling.
function checkControllerManager(framework, adapter, messages) {
  const gamepad = index => ({
    id: 'Fixture Controller', index, connected: true, mapping: 'standard',
    axes: [0, 0, 0, 0], buttons: Array(16).fill(0)
  });
  const first = gamepad(0), second = gamepad(1);
  let pads = [first, second], next;
  const manager = framework.createControllerManager({
    mode: config.controller.mode, selection: 'auto',
    navigatorTarget: {getGamepads: () => pads},
    documentTarget: {hidden: false, hasFocus: () => true},
    requestAnimationFrame(callback) { next = callback; return 1; },
    cancelAnimationFrame() { next = null; },
    onFrame: adapter.controllerFrame, onChange: adapter.controllerChanged
  });
  const before = messages.length;
  manager.start();
  const controllers = manager.state().controllers;
  assert.notEqual(controllers[0].key, controllers[1].key);
  first.axes = [0, -1, 1, -1];
  first.buttons[7] = 1;
  next(16);
  assert.ok(messages.slice(before).some(m => m.type === 'key' && m.scan === 26 && m.down));
  assert.ok(messages.slice(before).some(m => m.type === 'pointer-relative' && m.dx > 0 && m.dy < 0));
  assert.ok(messages.slice(before).some(m => m.type === 'pointer-button' && m.button === 0 && m.down));
  const handoff = messages.length;
  second.buttons[0] = 1;
  next(32);
  assert.equal(manager.state().activeIndex, 1);
  assert.ok(messages.slice(handoff).some(m => m.type === 'key' && m.scan === 26 && !m.down));
  assert.ok(messages.slice(handoff).some(m => m.type === 'pointer-button' && !m.down));
  assert.ok(messages.slice(handoff).some(m => m.type === 'key' && m.scan === 44 && m.down));
  manager.select(controllers[1].key);
  next(48);
  const unplug = messages.length;
  pads = [first];
  next(64);
  assert.equal(manager.state().activeIndex, null);
  assert.ok(messages.slice(unplug).some(m => m.type === 'key' && m.scan === 44 && !m.down));
  manager.select('disabled');
  const disabled = messages.length;
  pads = [first, second];
  next(80);
  assert.equal(messages.length, disabled);
  manager.stop();
  assert.equal(next, null);
}

async function exercise(variant, wakeFailure, prefix = '/', profile = 'ultra', retry = false, stall) {
  const publicUrl = value => prefix + value.replace(/^\/+/, '');
  const listeners = new Map();
  const globalListeners = new Map();
  const canvasListeners = new Map();
  const form = {
    addEventListener(type, callback, capture) {
      assert.equal(type, 'submit');
      assert.equal(capture, true, 'managed Play must run before the bootstrap submit handler');
      this.submit = callback;
    }
  };
  const messages = [];
  const requests = [];
  const transitions = [];
  const captureRequests = [];
  const userActivation = { isActive: true };
  const loading = [];
  const statuses = [];
  let crashMessage;
  const play = {textContent: 'Play'};
  let launcherVisible = false;
  let clock = 0, reloads = 0;
  const audioContexts = [];
  const audioSources = [];
  const audioParam = () => ({ value: 1, setValueAtTime(value) { this.value = value; } });
  class FakeAudioContext {
    constructor() {
      this.state = 'running'; this.currentTime = 0; this.destination = {};
      this.listener = { setPosition() {}, setOrientation() {} };
      audioContexts.push(this);
    }
    createGain() { return { gain: audioParam(), connect() {}, disconnect() {} }; }
    createPanner() { return { connect() {}, disconnect() {}, setPosition() {} }; }
    createBuffer(channels, frames, rate) {
      const values = Array.from({ length: channels }, () => new Float32Array(frames));
      return { duration: frames / rate, getChannelData: index => values[index] };
    }
    createBufferSource() {
      const node = {
        playbackRate: audioParam(), connect() {}, disconnect() {}, addEventListener() {},
        start() { this.started = true; }, stop() { this.stopped = true; }
      };
      audioSources.push(node);
      return node;
    }
    resume() { this.state = 'running'; return Promise.resolve(); }
    close() { this.state = 'closed'; return Promise.resolve(); }
  }
  let createdPolicy;
  let loadedPolicy;
  let canvasTransfers = 0;
  const verifyKey = profile === 'performance' ? dataManifest.variants[variant].files[0].key : null;
  const canvas = {
    id: '', width: 1280, height: 720,
    addEventListener(type, listener) { canvasListeners.set(type, listener); },
    transferControlToOffscreen() { canvasTransfers++; return { kind: 'offscreen' }; }
  };
  const document = {
    visibilityState: 'visible',
    focused: true,
    hasFocus() { return this.focused; },
    location: { search: `?proof=adapter-${variant}` + (verifyKey ? '&idtech4VerifyCache=' + verifyKey.toUpperCase() : ''), reload() { reloads++; } },
    pointerLockElement: null,
    documentElement: { dataset: {} },
    addEventListener(type, listener) { listeners.set(type, listener); }
  };
  class FakeWorker {
    constructor(source) { this.source = source; FakeWorker.instance = this; }
    postMessage(message) { messages.push(message); }
    terminate() { this.terminated = true; }
  }
  const pendingQuality = new Map();
  let qualityId = 0, qualityOptions;
  const sandbox = {
    crossOriginIsolated: profile === 'high' || profile === 'performance',
    requestAnimationFrame(callback) { pendingQuality.set(++qualityId, callback); return qualityId; },
    cancelAnimationFrame(id) { pendingQuality.delete(id); },
    console, document, navigator: { userActivation }, Worker: FakeWorker, AudioContext: FakeAudioContext,
    performance: { now: () => clock },
    location: { search: `?proof=adapter-${variant}` },
    URLSearchParams, AbortSignal,
    addEventListener(type, listener) { globalListeners.set(type, listener); },
    fetch: async (source, options) => {
      requests.push({source, options});
      if (source === publicUrl('/api/doom3/wake')) {
        assert.equal(variant, 'doom3-mp');
        assert.equal(options.method, 'POST');
        assert.equal(messages.length, 0, 'wake must complete before the worker starts');
        if (wakeFailure === 'unauthorized') return {ok: false, status: 401};
        if (wakeFailure === 'failed') return {ok: false, status: 503};
        if (wakeFailure === 'sleeping') return {ok: true, json: async () => ({state: 'sleeping', connect: '127.0.0.1:27666'})};
        if (wakeFailure === 'foreign') return {ok: true, json: async () => ({state: 'running', connect: '8.8.8.8:27666'})};
        return {ok: true, json: async () => ({state: 'running', connect: '127.0.0.1:27666', map: 'game/mp/d3dm1'})};
      }
      assert.equal(source, publicUrl('/wasm-game-data.json'));
      return { ok: true, json: async () => dataManifest };
    }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  framework.runInContext(sandbox);
  vm.runInContext(adapterSource, sandbox, { filename: 'game-adapter.js' });
  const adapter = sandbox.WasmGameAdapter;
  assert.equal(sandbox.__idtech4Proof.schemaVersion, 1);
  assert.equal(sandbox.__idtech4Proof.proofId, `adapter-${variant}`);
  assert.equal(JSON.parse(document.documentElement.dataset.idtech4Proof).proofId, `adapter-${variant}`,
    'proof telemetry must be readable through shared DOM state');
  const context = {
    variant,
    config: { ...config, ...config.variants[variant] },
    framework: {
      publicUrl,
      createQualityController(options) {
        qualityOptions = options;
        return sandbox.WasmGameFramework.createQualityController(options);
      },
      createOwnerDataSet(policy) {
        createdPolicy = { ...policy, policies: policy.files };
        return createdPolicy;
      }
    },
    persistence: { namespace: `idtech4-${variant}`, root: `/save/${variant}` },
    shell: { resumeAudio() {}, engineState() { return transitions.at(-1) || 'launcher'; } },
    dataClient: {
      async load(policy, options) {
        loadedPolicy = policy;
        const total = policy.files.length;
        const bytes = policy.files.reduce((sum, item) => sum + item.size, 0);
        let completed = 0, previous = loading.at(-1)[2];
        for (const [index, { key, size, required }] of policy.files.entries()) {
          options.onProgress({ phase: 'checking-cache', key, index, total });
          assert.match(loading.at(-1)[1], new RegExp(`^${index + 1} of ${total} · \\d+%$`));
          if (required === false && profile === 'performance') {
            completed += size;
            continue;
          }
          const cached = profile === 'high' || index > 1;
          if (!cached) {
            for (const received of [Math.floor(size * .04), Math.floor(size * .14), size]) {
              options.onProgress({ phase: 'downloading', key: key.toUpperCase(), received, total: index ? 0 : size });
              const percent = loading.at(-1)[2];
              assert.equal(percent, 5 + Math.floor(75 * (completed + received) / bytes));
              assert.ok(percent >= previous && percent <= 80, 'no per-archive percentage reset');
              previous = percent;
            }
            const beforeDuplicate = loading.length;
            options.onProgress({ phase: 'downloading', key, received: size, total: size });
            assert.equal(loading.length, beforeDuplicate, 'do not redraw identical progress for every chunk');
          }
          completed += size;
          options.onProgress({ phase: cached ? 'restored' : 'cached', key, index, total, bytes: size });
          previous = loading.at(-1)[2];
          assert.equal(previous, 5 + Math.floor(75 * completed / bytes));
          assert.ok(loading.at(-1)[1].endsWith(`${previous}%`));
        }
        return { entries: policy.files.map(file => ({ cached: true, file: {}, policy: { path: file.path, mountName: file.mountName } })) };
      }
    },
    elements: { canvas, play, form },
    preferences: { values: () => ({ playerName: 'Browser Marine', qualityProfile: profile, targetFps: 30, dynamicQuality: true }) },
    setLoading(...detail) { loading.push(detail); }, log() {},
    setStatus(...detail) { statuses.push(detail); },
    showLauncher() { launcherVisible = true; },
    showLoading() {
      assert.equal(variant, 'doom3-mp');
      assert.equal(adapter.readCaptureIntent(), true);
    },
    setEngineState(state, options) {
      transitions.push(state);
      if (state === 'crashed') crashMessage = options?.message;
      if (options?.capture) captureRequests.push(options.event);
    },
    showRuntime(state) { transitions.push(state); }
  };

  await adapter.init(context);
  assert.equal(sandbox.__idtech4Proof.variant, variant);
  assert.equal(sandbox.__idtech4Proof.lifecycle.at(-1).name, 'initialized');
  assert.equal(adapter.readEngineState(), 'menu');
  assert.equal(adapter.readCaptureIntent(), false);
  assert.equal(createdPolicy.namespace, dataManifest.variants[variant].namespace || dataManifest.namespace);
  assert.deepEqual(Array.from(createdPolicy.files).filter(file => file.validateCached).map(file => file.key),
    verifyKey ? [verifyKey] : [], 'only rehash the requested cached archive');
  if (prefix === '/' && verifyKey) await checkCacheRepair(createdPolicy);
  async function playNow() {
    const event = {type: 'submit', isTrusted: true};
    form.submit?.(event);
    await Promise.resolve(); // Native submit listeners may run in separate microtasks.
    const promise = adapter.start(context);
    if (variant === 'doom3-mp') {
      assert.equal(adapter.readEngineState(), 'loading');
      assert.equal(adapter.readCaptureIntent(), true);
      assert.equal(captureRequests.at(-1), event, 'acquire on the trusted managed Play gesture before first await');
    } else assert.equal(captureRequests.length, 0, 'ordinary launcher clicks must not preempt a native menu');
    return promise;
  }
  if (wakeFailure) {
    await assert.rejects(playNow(), /match startup failed|match is not ready/);
    assert.equal(adapter.readCaptureIntent(), false, 'failed wake must cancel loading capture');
    assert.equal(messages.length, 0, 'failed managed wake must not start a native worker');
    assert.equal(canvasTransfers, 0, 'failed wake must preserve canvas for retry');
    return;
  }
  if (retry) {
    sandbox.Worker = class { constructor() { throw new Error('worker unavailable'); } };
    await assert.rejects(adapter.start(context), /worker unavailable/);
    assert.equal(canvasTransfers, 0, 'worker construction failure must allow retry');
    sandbox.Worker = FakeWorker;
    const transfer = canvas.transferControlToOffscreen;
    canvas.transferControlToOffscreen = () => { throw new Error('transfer unavailable'); };
    await assert.rejects(adapter.start(context), /transfer unavailable/);
    assert.equal(FakeWorker.instance.terminated, true, 'release an unused worker');
    assert.equal(canvasTransfers, 0);
    canvas.transferControlToOffscreen = transfer;
  }
  const timers = new Map();
  let timerID = 0;
  sandbox.setTimeout = (callback, delay) => {
    if (delay === 180000) timers.set(++timerID, callback);
    return delay === 180000 ? timerID : 0;
  };
  sandbox.clearTimeout = id => timers.delete(id);
  await playNow();
  assert.equal(qualityOptions.getFrameCount(), null, 'worker initialization is not a rendered world');
  delete sandbox.setTimeout;
  assert.equal(timers.size, 1, 'arm first-state deadline after the data handoff');
  if (['graphics', 'save-failed', 'save-stalled'].includes(stall) || stall?.startsWith('fatal-')) {
    let saveTimeout;
    sandbox.setTimeout = (callback, delay) => { if (delay === 15000) saveTimeout = callback; };
    const receive = (type, fields) => FakeWorker.instance.onmessage({data: {type, ...fields}});
    receive('engine-state', {state: 'gameplay', inputMode: 'gameplay'});
    adapter.inputCaptureChanged(true);
    let prevented = false;
    adapter.contextLost({preventDefault() { prevented = true; }});
    assert.equal(prevented, true);
    assert.equal(messages.at(-1).type, 'renderer-lost');
    receive('renderer-lost');
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(adapter.readEngineState(), 'paused');
    assert.equal(launcherVisible, true);
    assert.match(play.textContent, /restart/i);
    assert.equal(play.disabled, true);
    await adapter.start(context);
    assert.equal(reloads, 0, 'manual restart cannot interrupt persistence');
    assert.equal(timers.size, 0);
    assert.equal(pendingQuality.size, 0);
    receive('ready', {state: 'gameplay'});
    assert.equal(adapter.readEngineState(), 'paused', 'ignore stale engine state');
    adapter.contextRestored();
    assert.equal(messages.at(-1).type, 'renderer-restored');
    assert.equal(reloads, 0);
    if (stall.startsWith('fatal-')) {
      const [, failure, result] = stall.split('-');
      if (failure === 'uncaught') FakeWorker.instance.onerror({message: 'fixture failure'});
      else if (failure === 'parse') FakeWorker.instance.onmessageerror();
      else receive('error', {text: 'fixture failure'});
      assert.equal(play.disabled, true, 'keep the restart gate closed during the flush');
      assert.notEqual(FakeWorker.instance.terminated, true, 'preserve pending writes');
      if (result === 'timeout') saveTimeout();
      else if (result === 'quota') receive('renderer-save-failed', {text: 'fixture quota'});
      else receive('renderer-saved');
      assert.equal(adapter.readEngineState(), 'crashed');
      assert.equal(FakeWorker.instance.terminated, true);
      assert.equal(play.disabled, false);
      assert.match(crashMessage, failure === 'parse' ? /could not read/ : /fixture failure/);
      if (result === 'timeout') assert.match(crashMessage, /may lose recent changes/);
      if (result === 'quota') assert.match(crashMessage, /could not be saved/);
      receive('renderer-restored');
      assert.equal(reloads, 0, 'a fatal failure requires an explicit restart');
      await adapter.start(context);
    } else if (stall === 'save-stalled') {
      saveTimeout();
      assert.match(statuses.at(-1)[0], /may lose recent changes/);
      await adapter.start(context);
    } else if (stall === 'save-failed') {
      receive('renderer-save-failed', {text: 'fixture quota'});
      assert.match(statuses.at(-1)[0], /could not be saved/);
      assert.equal(reloads, 0);
      await adapter.start(context);
    } else {
      receive('renderer-saved');
      assert.equal(reloads, 0);
      receive('renderer-restored');
      receive('renderer-restored');
    }
    assert.equal(play.disabled, false);
    assert.equal(reloads, 1);
    assert.equal(canvasTransfers, 1);
    return;
  }
  if (stall) {
    if (stall === 'message') FakeWorker.instance.onmessageerror();
    else {
      const expire = () => {
        const [id, callback] = timers.entries().next().value;
        timers.delete(id);
        callback();
      };
      sandbox.setTimeout = callback => { timers.set(++timerID, callback); return timerID; };
      document.visibilityState = 'hidden';
      expire();
      assert.notEqual(adapter.readEngineState(), 'crashed', 'background-tab suspension is recoverable');
      document.visibilityState = 'visible';
      expire();
    }
    assert.equal(timers.size, 0);
    assert.equal(adapter.readEngineState(), 'crashed');
    assert.equal(FakeWorker.instance.terminated, true);
    assert.equal(adapter.readCaptureIntent(), false);
    assert.match(crashMessage, stall === 'message' ? /could not read/ : /timed out/);
    assert.equal(launcherVisible, true);
    await adapter.start(context);
    assert.equal(reloads, 1);
    return;
  }
  assert.equal(sandbox.__idtech4Proof.lifecycle.at(-1).name, 'worker-started');
  assert.equal(sandbox.__idtech4Proof.workerMessages['out:start'], 1);
  assert.equal(loadedPolicy, createdPolicy);
  adapter.resize({ requestedWidth: 1600, requestedHeight: 900 });
  assert.equal(messages.filter(message => message.type === 'resize').length, 0, 'hold resize while worker loads');
  FakeWorker.instance.onmessage({ data: { type: 'status', text: 'Mounting owner data from cache' } });
  assert.equal(loading.at(-1)[2], 90);
  FakeWorker.instance.onmessage({ data: { type: 'persistence-ready', root: context.persistence.root } });
  FakeWorker.instance.onmessage({ data: { type: 'status', text: 'Initializing the renderer and menus' } });
  assert.equal(loading.at(-1)[2], 95);
  const beforeReady = messages.length;
  adapter.controllerFrame({ actions: { lookX: 1, attack: 1 }, deltaMs: 16 });
  assert.equal(messages.length, beforeReady, 'ignore controller motion during worker initialization');
  if (variant === 'doom3-mp') {
    adapter.inputCaptureChanged(true);
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'loading', inputMode: 'connecting' } });
    assert.equal(adapter.readCaptureIntent(), true, 'native client handshake retains launch capture');
    assert.equal(document.documentElement.dataset.idtech4InputMode, 'connecting');
    adapter.inputCaptureChanged(false);
    assert.equal(adapter.readCaptureIntent(), false, 'manual release during connection stays released');
  }
  assert.doesNotMatch(loading.flat().join('\n'), /files?|data|cache|container|browser|mount|verif|directory|folder|path|module|engine/i,
    'normal loading copy must remain title-focused');
  const expectedWorker = variant.startsWith('quake4') ? '/q4-worker.js' : variant === 'prey' ? '/prey-worker.js' : '/d3-worker.js';
  assert.equal(FakeWorker.instance.source, publicUrl(expectedWorker));
  const hasWorkerAudio = true;
  assert.equal(audioContexts.length, hasWorkerAudio ? 1 : 0, `${variant}: create the expected page audio bridge`);
  if (hasWorkerAudio) {
    const sendAudio = data => FakeWorker.instance.onmessage({ data });
    sendAudio({ type: 'audio-init' });
    sendAudio({ type: 'audio-create-source', id: 1 });
    sendAudio({ type: 'audio-buffer', id: 1, format: 0x1101, frequency: 8000,
      data: new Int16Array([0, 8192, -8192, 0]).buffer });
    sendAudio({ type: 'audio-source-int', id: 1, param: 0x1009, value: 1 });
    sendAudio({ type: 'audio-source-action', id: 1, action: 1 });
    assert.equal(audioSources.length, 1);
    assert.ok(audioSources[0].started, `${variant}: native audio must reach a real page-side source operation`);
    assert.deepEqual(Array.from(audioSources[0].buffer.getChannelData(0)), [0, 0.25, -0.25, 0]);
    sendAudio({ type: 'audio-source-action', id: 1, action: 0 });
    assert.ok(audioSources[0].stopped);
    assert.equal(sandbox.__idtech4Proof.audio.starts, 1);
  }
  const start = messages.find(message => message.type === 'start');
  assert.ok(start);
  assert.equal(start.variant, variant);
  assert.equal(start.managedMultiplayer, variant === 'doom3-mp' ? true : undefined);
  const attempts = retry ? 3 : 1;
  assert.equal(requests.filter(request => request.source === publicUrl('/api/doom3/wake')).length,
    variant === 'doom3-mp' ? attempts : 0, 'one match request per launch attempt');
  assert.equal(start.playerName, 'Browser Marine');
  assert.equal(start.targetFps, 30);
  assert.deepEqual(plain(start.persistence), {
    namespace: `idtech4-${variant}`,
    root: `/save/${variant}`,
    debounceMs: 750,
    intervalMs: 5000,
    requestDurability: true,
    frameworkScript: publicUrl('/shared-shell/wasm-game-framework.js'),
    frameworkVersion: '0.9.6'
  });
  assert.equal(start.entries[0].path, createdPolicy.files[0].mountName);
  if (variant === 'prey') {
    assert.match(createdPolicy.files[0].path, /^prey\/base\//, 'Prey container data must use its isolated namespace');
    assert.match(start.entries[0].path, /^base\//, 'Prey files must mount at the engine-visible base path');
  }
  const expectedProfiles = {
    performance: ['+set', 'com_machineSpec', '1', '+set', 'r_skipBump', '1', '+set', 'image_anisotropy', '1'],
    high: ['+set', 'com_machineSpec', '2', '+set', 'r_skipBump', '0', '+set', 'image_anisotropy', '4'],
    ultra: ['+set', 'com_machineSpec', '3', '+set', 'r_skipBump', '0', '+set', 'image_anisotropy', '8']
  };
  assert.deepEqual(Array.from(start.engineArguments), expectedProfiles[profile] || expectedProfiles.high);

  document.visibilityState = 'hidden';
  listeners.get('visibilitychange')();
  globalListeners.get('blur')();
  document.focused = false;
  document.visibilityState = 'visible';
  listeners.get('visibilitychange')();
  document.focused = true;
  globalListeners.get('focus')();
  if (variant === 'quake4' || variant === 'quake4-mp') {
    assert.equal(start.focused, true, 'Quake 4 startup must include actual page focus');
    assert.deepEqual(messages.filter(message => message.type === 'focus').map(message => message.focused),
      [false, false, false, true], 'hidden or blurred pages must mute, and genuine focus must restore sound');
  } else {
    assert.equal(start.focused, undefined);
    assert.equal(messages.filter(message => message.type === 'focus').length, 0,
      'Quake 4 focus forwarding must not change other engine workers');
  }
  globalListeners.get('pagehide')();
  assert.ok(messages.filter(message => message.type === 'persist').length >= 2,
    'visibility and page-exit lifecycle edges must request a worker-local flush');

  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay', inputMode: 'gameplay' } });
  assert.equal(loading.at(-1)[2], 100, 'only native readiness completes the progress bar');
  assert.deepEqual(plain(messages.filter(message => message.type === 'resize').at(-1)), { type: 'resize', width: 1600, height: 900 },
    'fullscreen changes during worker startup must survive first map initialization');
  assert.equal(sandbox.__idtech4Proof.states.at(-1).state, 'gameplay');
  assert.equal(adapter.readEngineState(), 'gameplay');
  assert.equal(adapter.readCaptureIntent(), true);
  assert.equal(transitions.at(-1), 'gameplay');

  const controllerActions = {
    forward: 1, backward: 0, left: 0, right: 0,
    lookX: 0.75, lookY: -0.25, jump: 1, crouch: 0, reload: 1,
    weapon: 0, previousWeapon: 0, nextWeapon: 1, altAttack: 0,
    attack: 1, scoreboard: 0, menu: 0, sprint: 1, melee: 0
  };
  adapter.controllerFrame({ actions: controllerActions, deltaMs: 16.667 });
  assert.ok(messages.some(message => message.type === 'key' && message.scan === 26 && message.down),
    'controller forward must enter the native key queue');
  assert.ok(messages.some(message => message.type === 'key' && message.scan === 44 && message.down),
    'controller jump must enter the native key queue');
  assert.ok(messages.some(message => message.type === 'pointer-button' && message.button === 0 && message.down),
    'controller attack must enter the native pointer queue');
  assert.ok(messages.some(message => message.type === 'pointer-relative' && message.dx > 0 && message.dy < 0),
    'controller look must enter the native relative pointer queue');
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });
  assert.ok(messages.some(message => message.type === 'key' && message.scan === 26 && !message.down),
    'controller disable/hot-unplug must release held native actions');
  assert.ok(messages.some(message => message.type === 'pointer-button' && message.button === 0 && !message.down));

  if (profile === 'performance') checkControllerManager(sandbox.WasmGameFramework, adapter, messages);

  const forwardKey = { code: 'KeyW', key: 'w', repeat: false, preventDefault() {} };
  const buttonDown = { type: 'pointerdown', button: 0, preventDefault() {} };
  const held = { actions: { forward: 1, attack: 1 }, deltaMs: 16 };
  document.pointerLockElement = canvas;
  adapter.inputCaptureChanged(true);
  listeners.get('keydown')(forwardKey);
  listeners.get('pointerdown')(buttonDown);
  const firstPhysical = messages.length;
  adapter.controllerFrame(held);
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });
  assert.equal(messages.length, firstPhysical, 'hot unplug must preserve physical W and mouse holds');
  globalListeners.get('blur')();
  const released = messages.slice(firstPhysical);
  assert.ok(released.some(message => message.type === 'key' && message.scan === 26 && !message.down));
  assert.ok(released.some(message => message.type === 'pointer-button' && !message.down));
  document.focused = false;
  const unfocused = messages.length;
  adapter.controllerFrame(held);
  assert.equal(messages.length, unfocused, 'a background game cannot reacquire held actions');
  document.focused = true;
  globalListeners.get('focus')();
  adapter.controllerFrame(held);
  const firstController = messages.length;
  listeners.get('keydown')(forwardKey);
  listeners.get('pointerdown')(buttonDown);
  listeners.get('keyup')(forwardKey);
  listeners.get('pointerup')({ ...buttonDown, type: 'pointerup' });
  assert.equal(messages.length, firstController, 'physical key release must preserve gamepad holds');
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });
  adapter.inputCaptureChanged(false);
  document.pointerLockElement = null;

  const menuHeld = { actions: { menu: 1 }, deltaMs: 16 };
  adapter.controllerFrame(menuHeld);
  assert.equal(messages.at(-1).scan, 41);
  assert.equal(messages.at(-1).down, true);
  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'paused', inputMode: 'menu' } });
  assert.equal(messages.at(-1).down, false);
  const paused = messages.length;
  adapter.controllerFrame(menuHeld);
  assert.equal(messages.length, paused, 'holding pause cannot repeatedly open and close the menu');
  adapter.controllerFrame({ actions: { menu: 0 }, deltaMs: 16 });
  adapter.controllerFrame(menuHeld);
  assert.equal(messages.at(-1).down, true, 'a fresh press can resume');
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });

  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'paused', inputMode: 'menu', resumeAvailable: variant !== 'prey' } });
  const upEvent = { type: 'pointerup', isTrusted: true };
  adapter.pointerButton({ button: 0, pressed: true }, { type: 'pointerdown' });
  adapter.pointerButton({ button: 0, pressed: false }, upEvent);
  const beforeResume = captureRequests.length;
  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay' } });
  assert.equal(captureRequests.length, beforeResume + 1, 'Resume is acknowledged by the native worker');
  assert.equal(captureRequests.at(-1), upEvent);
  if (variant === 'doom3-mp') {
    for (let attempt = 0; attempt < 2; attempt++) {
      FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'paused', inputMode: 'menu', resumeAvailable: true } });
      const event = {code: 'Escape', key: 'Escape', repeat: false, isTrusted: true, preventDefault() {}};
      listeners.get('keydown')(event);
      listeners.get('keyup')(event);
      assert.equal(captureRequests.at(-1), event, 'native gameDraw Escape must request capture again');
      assert.equal(adapter.readEngineState(), 'gameplay');
    }
  }
  const afterResume = captureRequests.length;
  for (const inactive of ['expired', 'unfocused']) {
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'paused', inputMode: 'menu', resumeAvailable: variant !== 'prey' } });
    adapter.pointerButton({ button: 0, pressed: true }, { type: 'pointerdown' });
    adapter.pointerButton({ button: 0, pressed: false }, upEvent);
    if (inactive === 'expired') clock += 1001;
    else document.focused = false;
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay' } });
    document.focused = true;
    assert.equal(captureRequests.length, afterResume, `${inactive} Resume cannot reclaim input`);
  }
  if (variant === 'prey') {
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'paused' } });
    const escape = { code: 'Escape', key: 'Escape', repeat: false, preventDefault() {} };
    listeners.get('keydown')(escape);
    listeners.get('keyup')(escape);
    assert.equal(adapter.readEngineState(), 'paused', 'a submenu Escape is ambiguous');
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay' } });
    assert.equal(captureRequests.at(-1), escape, 'Prey resumes without a resumeAvailable field');
  }
  if (variant === 'prey' || variant.startsWith('quake4')) {
    const resume = data => FakeWorker.instance.onmessage({data});
    for (const action of ['play', 'cinematic', 'expired', 'blur', 'map', 'untrusted']) {
      resume({type: 'engine-state', state: 'paused', inputMode: 'menu',
        resumeAvailable: variant !== 'prey' && action !== 'cinematic'});
      const before = captureRequests.length;
      const key = {type: 'keydown', code: 'Escape', key: 'Escape',
        repeat: false, isTrusted: action !== 'untrusted', preventDefault() {}};
      listeners.get('keydown')(key);
      listeners.get('keyup')({...key, type: 'keyup'});
      assert.equal(captureRequests.length, before, 'wait for confirmation of Escape');
      if (action === 'expired') clock += 1001;
      if (action === 'blur') globalListeners.get('blur')();
      resume({type: 'capture-intent', action: action === 'map' ? 'map' : 'resume'});
      const expected = action === 'play' || action === 'cinematic';
      assert.equal(adapter.readEngineState(), 'loading');
      assert.equal(captureRequests.length, before + Number(expected),
        variant + ': consume Escape only on native Resume (' + action + ')');
      if (expected) {
        assert.equal(captureRequests.at(-1), key);
        assert.equal(adapter.readCaptureIntent(), true);
      }
      if (action === 'cinematic') {
        resume({type: 'engine-state', state: 'loading', inputMode: 'loading'});
        resume({type: 'engine-state', state: 'loading', inputMode: 'cinematic', cinematicKind: 'scene'});
        assert.equal(adapter.readCaptureIntent(), true);
      }
      resume({type: 'engine-state', state: 'gameplay', inputMode: 'gameplay'});
      assert.equal(captureRequests.length, before + Number(expected), 'duplicate state must not recapture');
    }
  }

  for (const code of ['F5', 'F6', 'F7', 'F9']) {
    let prevented = false;
    const event = { code, key: code, repeat: false, preventDefault() { prevented = true; } };
    listeners.get('keydown')(event);
    assert.equal(prevented, true, `${code} belongs to the active native game`);
    listeners.get('keyup')(event);
    prevented = false;
    listeners.get('keydown')({ ...event, ctrlKey: true });
    assert.equal(prevented, false, 'modified browser shortcuts remain available');
  }

  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'menu' } });
  adapter.controllerFrame({ actions: controllerActions, deltaMs: 16.667 });
  assert.ok(messages.some(message => message.type === 'key' && message.scan === 82 && message.down),
    'menu controller movement must use the native arrow-key seam');
  assert.ok(messages.some(message => message.type === 'key' && message.scan === 40 && message.down),
    'menu controller accept must use the native Enter seam');
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });
  const beforeTap = messages.length;
  adapter.pointerButton({ button: 0, pressed: true, x: 633, y: 3 });
  adapter.pointerButton({ button: 0, pressed: false, x: 633, y: 3 });
  assert.deepEqual(plain(messages[beforeTap]), {type: 'pointer-absolute', x: 633, y: 3},
    'touch without prior movement positions the native cursor before clicking');
  const beforeStick = messages.length;
  adapter.controllerFrame({ actions: { lookX: 1, lookY: -1, attack: 1 }, deltaMs: 25 });
  assert.deepEqual(plain(messages.slice(beforeStick)), [
    {type: 'pointer-absolute', x: 639, y: 0}, {type: 'pointer-button', button: 0, down: true}
  ], 'right stick and right trigger target mouse-only menu items without an extra Enter');
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' });
  assert.deepEqual(plain(messages.at(-1)), {type: 'pointer-button', button: 0, down: false});

  // Run actual menu gesture orderings. A harmless click must never claim
  // capture. A worker response before pointerup arms the framework's trusted
  // edge. A late response may request once using the completed click.
  const report = data => FakeWorker.instance.onmessage({data});
  const click = pressed => adapter.pointerButton({button: 0, pressed, x: 129, y: 206},
    {type: pressed ? 'pointerdown' : 'pointerup', isTrusted: true, pointerId: 4});
  const menu = () => report({type: 'engine-state', state: 'menu', inputMode: 'menu'});
  click(true);
  click(false);
  report({type: 'log', text: '----- Map Initialization -----'});
  assert.equal(adapter.readCaptureIntent(), false, 'ordinary menu clicks and console output cannot arm capture');
  const beforeLaunch = captureRequests.length;
  click(true);
  report({type: 'capture-intent', action: 'map'});
  assert.equal(adapter.readEngineState(), 'loading');
  assert.equal(adapter.readCaptureIntent(), true, 'the native map action arms trusted pointerup');
  click(false);
  assert.equal(captureRequests.length, beforeLaunch, 'the framework owns the trusted pointerup request');
  clock += 2400;
  report({type: 'capture-intent', action: 'map'});
  assert.equal(adapter.readCaptureIntent(), true, 'the delayed native map command cannot cancel its difficulty selection');
  adapter.inputCaptureChanged(true);
  report({type: 'engine-state', state: 'loading', inputMode: 'cinematic', cinematicKind: 'intro'});
  assert.equal(document.documentElement.dataset.idtech4Cinematic, 'intro');
  assert.equal(document.documentElement.dataset.idtech4InputMode, 'cinematic');
  assert.equal(adapter.readCaptureIntent(), true, 'retain capture during intro movies');
  clock += 200;
  const beforeEscape = messages.length;
  adapter.inputCaptureChanged(false);
  assert.equal(adapter.readCaptureIntent(), false);
  assert.deepEqual(plain(messages.slice(beforeEscape).filter(item => item.type === 'key')), [
    {type: 'key', scan: 41, key: 0, down: true, repeat: false},
    {type: 'key', scan: 41, key: 0, down: false, repeat: false}
  ], 'Chrome may consume the cinematic Escape to drop lock');
  clock += 200;
  menu();
  click(true);
  click(false);
  report({type: 'capture-intent', action: 'join'});
  assert.equal(captureRequests.length, beforeLaunch + 1);
  assert.equal(captureRequests.at(-1).type, 'pointerup');
  menu();
  assert.equal(adapter.readCaptureIntent(), false, 'failed startup returns to the menu');
  for (const canceled of ['blur', 'cancel', 'timeout']) {
    click(true);
    click(false);
    if (canceled === 'blur') globalListeners.get('blur')();
    if (canceled === 'cancel') listeners.get('pointercancel')();
    if (canceled === 'timeout') clock += 1001;
    report({type: 'capture-intent', action: 'map'});
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(captureRequests.length, beforeLaunch + 1, `${canceled} cancels a stale menu gesture`);
    menu();
  }

  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay' } });

  adapter.inputCaptureChanged(true);
  const beforeAbsolute = messages.length;
  adapter.pointerMove({ x: 100, y: 200 });
  assert.equal(messages.length, beforeAbsolute, 'captured relative input must not also emit absolute motion');
  document.pointerLockElement = canvas;
  const beforeProofRelative = sandbox.__idtech4Proof.input.pointerRelative;
  const beforeProofDx = sandbox.__idtech4Proof.input.pointerDx;
  const beforeProofDy = sandbox.__idtech4Proof.input.pointerDy;
  canvasListeners.get('pointermove')({ movementX: 7, movementY: -3 });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-relative', dx: 7, dy: -3 });
  assert.equal(sandbox.__idtech4Proof.input.pointerRelative, beforeProofRelative + 1);
  assert.equal(sandbox.__idtech4Proof.input.pointerDx, beforeProofDx + 7);
  assert.equal(sandbox.__idtech4Proof.input.pointerDy, beforeProofDy - 3);
  listeners.get('pointerdown')({ type: 'pointerdown', button: 0, preventDefault() {} });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-button', button: 0, down: true });
  listeners.get('pointerup')({ type: 'pointerup', button: 0, preventDefault() {} });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-button', button: 0, down: false });

  listeners.get('pointerdown')({ type: 'pointerdown', button: 0, preventDefault() {} });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-button', button: 0, down: true });

  adapter.inputCaptureChanged(false);
  assert.deepEqual(plain(messages.at(-2)), { type: 'pointer-button', button: 0, down: false },
    'capture loss must release any physical mouse button still held by the native queue');
  assert.deepEqual(plain(messages.at(-1)), { type: 'capture', captured: false });
  document.pointerLockElement = null;
  const beforeUncapturedGameplay = messages.length;
  adapter.pointerMove({ x: 321, y: 123 });
  adapter.pointerButton({ button: 0, pressed: true, x: 321, y: 123 });
  assert.equal(messages.length, beforeUncapturedGameplay,
    'uncaptured gameplay must drop absolute mouse motion and button presses');

  FakeWorker.instance.onmessage({ data: {
    type: 'engine-state', state: 'paused', inputMode: 'console', resumeAvailable: true
  } });
  adapter.pointerMove({ x: 321, y: 123 });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-absolute', x: 321, y: 123 });
  adapter.pointerButton({ button: 0, pressed: true, x: 321, y: 123 });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-button', button: 0, down: true, x: 321, y: 123 });
  adapter.pointerButton({ button: 0, pressed: false, x: 321, y: 123 });
  assert.deepEqual(plain(messages.at(-1)), { type: 'pointer-button', button: 0, down: false, x: 321, y: 123 });

  listeners.get('keydown')({ code: 'Backquote', key: '`', ctrlKey: false, metaKey: false, altKey: false, repeat: false,
    preventDefault() {} });
  if (variant.startsWith('quake4')) {
    assert.equal(adapter.readEngineState(), 'paused', 'Quake 4 must wait for actual native resume');
    const before = captureRequests.length;
    FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay', inputMode: 'gameplay' } });
    assert.equal(captureRequests.length, before + 1);
  }
  assert.equal(adapter.readEngineState(), 'gameplay', 'closing the in-game console must restore gameplay state immediately');
  assert.equal(adapter.readCaptureIntent(), true, 'closing the in-game console must request capture on the trusted key gesture');
  assert.equal(transitions.at(-1), 'gameplay');

  if (variant.startsWith('quake4')) {
    const native = (state, inputMode, resumeAvailable) => FakeWorker.instance.onmessage({data:{type:'engine-state',state,inputMode,resumeAvailable}});
    const key = (code, value = code) => {
      const event = {code,key:value,isTrusted:true,repeat:false,ctrlKey:false,metaKey:false,altKey:false,preventDefault(){}};
      listeners.get('keydown')(event);
      return event;
    };
    let before = captureRequests.length;
    native('paused','menu',true);
    const escape = key('Escape');
    assert.equal(adapter.readEngineState(),'paused');
    native('paused','menu',false); // Exit animation still owns the native GUI.
    assert.equal(captureRequests.length,before);
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before+1);
    assert.equal(captureRequests.at(-1),escape);
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before+1,'duplicate reports must not capture twice');

    before = captureRequests.length;
    native('paused','menu',false);
    key('Escape');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'submenu back is not a resume gesture');
    native('paused','console',true);
    key('Escape');
    native('paused','menu',true);
    assert.equal(captureRequests.length,before,'console Escape that opens a menu must not capture');
    native('paused','console',true);
    const consoleEscape = key('Escape');
    assert.equal(captureRequests.length,before,'console Escape must wait for native acknowledgement');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,++before,'a cinematic may consume Escape after closing the console');
    assert.equal(captureRequests.at(-1),consoleEscape);
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'console Escape handoff is consumed exactly once');
    native('paused','console',false);
    key('Backquote','`');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'console over a GUI does not resume the world');

    native('paused','continue',false);
    key('Enter');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'stale-input Continue guard cannot request capture');
    for (const ignored of ['CapsLock','ScrollLock','PrintScreen','AltRight']) {
      native('paused','continue',true);
      key(ignored);
      native('gameplay','gameplay',false);
      assert.equal(captureRequests.length,before,`${ignored} does not continue the native gate`);
    }
    native('paused','continue',true);
    const enter = key('Enter');
    assert.equal(captureRequests.length,before);
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.at(-1),enter);
    assert.equal(captureRequests.length,++before);

    native('paused','continue',true);
    const pointer = {isTrusted:true,type:'pointerup'};
    adapter.pointerButton({button:0,pressed:true,x:100,y:200},{isTrusted:true,type:'pointerdown'});
    adapter.pointerButton({button:0,pressed:false,x:100,y:200},pointer);
    assert.equal(messages.at(-1).type,'pointer-button','Continue still receives its physical button pair');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.at(-1),pointer);
    assert.equal(captureRequests.length,++before);

    native('paused','menu',true);
    const inactiveGesture = key('Escape');
    userActivation.isActive = false;
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,++before,'the browser owns permission, including inactive re-locks after API release');
    assert.equal(captureRequests.at(-1),inactiveGesture);
    userActivation.isActive = true;
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'a consumed gesture must not retry after activation changes');

    native('paused','menu',true);
    key('Escape');
    globalListeners.get('blur')();
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'blur cancels pending capture');

    native('paused','menu',true);
    adapter.pointerButton({button:0,pressed:true,x:100,y:200},{isTrusted:true});
    adapter.pointerButton({button:0,pressed:false,x:100,y:200},pointer);
    native('paused','menu',false); // The click entered Settings instead of resuming.
    key('Tab');
    native('gameplay','gameplay',false);
    assert.equal(captureRequests.length,before,'a later unrelated action cancels an old menu click');
    listeners.get('pointerlockerror')({isTrusted:true,message:'fixture failure'});
    assert.equal(sandbox.__idtech4Proof.capture.at(-1).kind,'error');
    assert.equal(sandbox.__idtech4Proof.capture.at(-1).locked,false);
  }
  FakeWorker.instance.onmessage({ data: { type: 'engine-state', state: 'gameplay', inputMode: 'gameplay' } });
  adapter.resize({ requestedWidth: 1536, requestedHeight: 864 });
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 1536, height: 864 });
  let qualityTime = 0, totalFrames = 0;
  const shared = start.frameCounter && structuredClone(start.frameCounter);
  assert.equal(Boolean(shared), sandbox.crossOriginIsolated);
  const tick = () => {
    assert.equal(pendingQuality.size, 1, 'only one framework quality clock may run');
    const [id, callback] = pendingQuality.entries().next().value;
    pendingQuality.delete(id);
    callback(qualityTime);
  };
  const advance = (frames, busyMs, elapsedMs = 1000, targetFps = 30) => {
    totalFrames += frames;
    if (shared) Atomics.store(shared, 0, totalFrames);
    else report({type: 'frame-count', completed: totalFrames});
    if (frames && busyMs !== null) report({type: 'frame-stats', frames, busyMs, elapsedMs, targetFps});
    assert.equal(qualityOptions.getFrameCount(), totalFrames);
    qualityTime += elapsedMs;
    tick();
  };
  tick();
  // Browser paints alone cannot look like 120 native frames with a stuck
  // renderer. Repeated zero values remain a valid engine measurement.
  for (let index = 1; index <= 120; index++) { qualityTime = index * 1000 / 120; tick(); }
  assert.equal(document.documentElement.dataset.idtech4Fps, '0.0');
  for (const [state, inputMode] of [['paused', 'menu'], ['loading', 'cinematic']]) {
    report({type: 'engine-state', state, inputMode});
    assert.equal(qualityOptions.getFrameCount(), null);
    assert.equal(pendingQuality.size, 0, 'stop sampling during menus and cinematics');
  }
  report({type: 'engine-state', state: 'gameplay', inputMode: 'gameplay'});
  document.visibilityState = 'hidden';
  listeners.get('visibilitychange')();
  assert.equal(qualityOptions.getFrameCount(), null);
  assert.equal(pendingQuality.size, 0);
  document.visibilityState = 'visible';
  listeners.get('visibilitychange')();
  tick();
  const frameStats = advance;
  const beforeSampling = messages.length;
  frameStats(15, 120);
  frameStats(15, 120);
  assert.equal(messages.length, beforeSampling, 'display-limited frames should not shrink the scene');
  frameStats(18, 850);
  assert.equal(messages.length, beforeSampling, 'a single slow sample is insufficient');
  frameStats(18, 850);
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 1344, height: 756 });
  assert.equal(document.documentElement.dataset.idtech4Fps, '18.0');
  assert.equal(document.documentElement.dataset.idtech4Frames, String(totalFrames));
  for (let i = 0; i < 2; i++) frameStats(30, 420);
  assert.equal(document.documentElement.dataset.idtech4RenderScale, '0.875');
  frameStats(30, 420);
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 1536, height: 864 });
  for (let i = 0; i < 20; i++) frameStats(12, 940);
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 960, height: 540 });
  // At 60 FPS the framework samples twice per worker utilization report.
  // Repeated reads of one old report cannot indicate sustained renderer load.
  adapter.preferencesChanged({ playerName: 'Fixture', qualityProfile: 'high', targetFps: 60, dynamicQuality: true });
  tick();
  const beforeStall = messages.length;
  advance(24, 920, 1000, 60);
  for (let i = 0; i < 8; i++) advance(0, null, 500, 60);
  assert.equal(document.documentElement.dataset.idtech4Fps, '0.0');
  assert.equal(messages.length, beforeStall, 'a frozen counter must not cause repeated resizes');
  advance(24, 890, 1000, 60);
  advance(12, null, 500, 60);
  assert.equal(messages.length, beforeStall, 'one busy report must not count as two samples');
  advance(24, 870, 1000, 60);
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 1344, height: 756 });
  adapter.preferencesChanged({ playerName: 'Fixture', qualityProfile: 'high', targetFps: 120, dynamicQuality: false });
  assert.equal(document.documentElement.dataset.idtech4Fps, '', 'changing target clears prior FPS');
  assert.ok(messages.some(message => message.type === 'preferences' && message.targetFps === 120));
  assert.deepEqual(plain(messages.at(-1)), { type: 'resize', width: 1536, height: 864 });
  for (const [playerName, expected] of [['+Test;"\\\n Player', 'Test Player'], ['.;+\\', '.'], ['＋＋', 'Player'],
      ['A'.repeat(32), 'A'.repeat(31)], ['名'.repeat(11), '名'.repeat(10)]]) {
    adapter.preferencesChanged({playerName, qualityProfile: 'ultra', targetFps: 120, dynamicQuality: false});
    const applied = messages.filter(message => message.type === 'preferences').at(-1);
    assert.equal(applied.playerName, expected);
    assert.deepEqual(Array.from(applied.engineArguments), expectedProfiles.ultra);
  }
  const readback = {level: 3, skipBump: 0, anisotropy: 8, nameApplied: true};
  FakeWorker.instance.onmessage({data: {type: 'native-preferences', ...readback}});
  assert.deepEqual(JSON.parse(document.documentElement.dataset.idtech4NativePreferences), readback);
  const fullResolution = messages.length;
  for (let i = 0; i < 10; i++) frameStats(15, 990);
  assert.equal(messages.length, fullResolution);
  adapter.captureLost();
  assert.deepEqual(plain(messages.at(-1)), { type: 'open-menu' });

  let prevented = false;
  listeners.get('keydown')({ code: 'Slash', key: '/', ctrlKey: false, metaKey: false, altKey: false, repeat: false,
    preventDefault() { prevented = true; } });
  assert.equal(messages.at(-2).scan, 56);
  assert.deepEqual(plain(messages.at(-1)), { type: 'text', codepoint: 47 });
  assert.equal(prevented, false, 'the framework owns browser-key suppression only while captured');
  listeners.get('keydown')({ code: 'F12', key: 'F12', ctrlKey: false, metaKey: false, altKey: false, repeat: false,
    preventDefault() {} });
  assert.equal(messages.at(-1).scan, 69);

  // A physical modifier is itself a bindable game key (Doom 3's CTRL is
  // _attack). Its DOM keydown already has ctrlKey/altKey set. Keep browser
  // shortcut letters suppressed without dropping that modifier's down edge.
  for (const [code, key, scan] of [
    ['ControlLeft', 'Control', 224], ['ControlRight', 'Control', 228],
    ['AltLeft', 'Alt', 226], ['AltRight', 'Alt', 230]
  ]) {
    for (let flags = 0; flags < 8; flags++) {
      let suppressed = false;
      const event = {code, key, ctrlKey: Boolean(flags & 1), altKey: Boolean(flags & 2),
        metaKey: Boolean(flags & 4), repeat: false, preventDefault() { suppressed = true; }};
      const before = messages.length;
      listeners.get('keydown')(event);
      assert.deepEqual(plain(messages.slice(before)), event.metaKey ? [] : [
        {type: 'key', scan, key: 0, down: true, repeat: false}
      ], `${variant}: ${code} modifier flags ${flags} must retain the physical down edge unless Meta is held`);
      listeners.get('keyup')(event);
      assert.deepEqual(plain(messages.at(-1)), {type: 'key', scan, key: 0, down: false},
        'modifier release must always reach the native queue, including after shortcut/focus changes');
      assert.equal(suppressed, false, 'modifier forwarding must not capture browser shortcuts');
    }
  }
  for (const [code, key] of [['KeyL', 'l'], ['KeyW', 'w'], ['KeyR', 'r'], ['Tab', 'Tab'], ['F4', 'F4']]) {
    for (let flags = 1; flags < 8; flags++) {
      const before = messages.length;
      let suppressed = false;
      listeners.get('keydown')({code, key, ctrlKey: Boolean(flags & 1), altKey: Boolean(flags & 2),
        metaKey: Boolean(flags & 4), repeat: false, preventDefault() { suppressed = true; }});
      assert.equal(messages.length, before, `${variant}: browser shortcut ${code}/${flags} must not reach the game`);
      assert.equal(suppressed, false, 'browser shortcuts must retain their native browser behavior');
    }
  }

  // Modifier-first and arrow-first movement must produce a matched pair.
  // Use the real adapter listeners with and without a captured gameplay view.
  document.pointerLockElement = canvas;
  adapter.inputCaptureChanged(true);
  const physical = (code, flags = {}) => {
    const event = {code, key: code, repeat: false, ...flags, preventDefault() { this.prevented = true; }};
    listeners.get('keydown')(event);
    return event;
  };
  const up = event => listeners.get('keyup')(event);
  const edges = from => plain(messages.slice(from).filter(m => m.type === 'key').map(m => [m.scan, m.down]));
  for (const [modifier, flag, scan] of [['ControlLeft', 'ctrlKey', 224], ['ControlRight', 'ctrlKey', 228],
      ['AltLeft', 'altKey', 226], ['AltRight', 'altKey', 230]]) {
    const flags = {[flag]: true};
    const arrows = [['ArrowUp', 82], ['ArrowDown', 81]];
    if (flag === 'ctrlKey') arrows.push(['ArrowLeft', 80], ['ArrowRight', 79]);
    for (const [name, arrow] of arrows) {
      let from = messages.length;
      const mod = physical(modifier, flags);
      const key = physical(name, flags);
      up(mod); up(key);
      assert.deepEqual(edges(from), [[scan,true],[arrow,true],[scan,false],[arrow,false]], variant + ' ' + modifier + '+' + name);
      assert.equal(key.prevented, true);
      from = messages.length;
      const first = physical(name);
      const second = physical(modifier, flags);
      up({...first,...flags}); up(second);
      assert.deepEqual(edges(from), [[arrow,true],[scan,true],[arrow,false],[scan,false]]);
    }
    const mod = physical(modifier, flags);
    for (const name of ['KeyW','KeyL','KeyR','F4','Tab',...(flag === 'altKey' ? ['ArrowLeft','ArrowRight'] : [])]) {
      const from = messages.length;
      const shortcut = physical(name, flags);
      up(shortcut);
      assert.equal(shortcut.prevented, undefined);
      assert.equal(messages.length, from, 'browser shortcut cannot leak a release to the game');
      up(physical(name, {repeat:true}));
      assert.equal(messages.length, from, 'auto-repeat cannot begin a suppressed hold');
    }
    for (const extra of [{metaKey:true}, {ctrlKey:true,altKey:true}, {getModifierState: x => x === 'AltGraph'}]) {
      const from = messages.length;
      up(physical('ArrowUp', {...flags,...extra}));
      assert.equal(messages.length, from, 'browser and alternate layout shortcuts remain outside gameplay');
    }
    up(mod);
  }
  const ctrlArrow = () => {
    const ctrl = physical('ControlLeft', {ctrlKey:true});
    const first = messages.length;
    const arrow = physical('ArrowUp', {ctrlKey:true});
    up(arrow);
    assert.equal(messages.length, first, 'modified arrows require a focused locked gameplay canvas');
    assert.equal(arrow.prevented, undefined);
    up(ctrl);
  };
  document.pointerLockElement = null;
  ctrlArrow();
  document.pointerLockElement = canvas;
  document.focused = false;
  ctrlArrow();
  document.focused = true;
  report({type:'engine-state',state:'paused',inputMode:'menu'});
  ctrlArrow();
  report({type:'engine-state',state:'gameplay',inputMode:'gameplay'});
  const ctrl = physical('ControlLeft', {ctrlKey:true});
  const arrow = physical('ArrowUp', {ctrlKey:true});
  const releaseStart = messages.length;
  globalListeners.get('blur')();
  up(arrow);
  assert.deepEqual(edges(releaseStart).filter(([scan])=>scan === 82), [[82,false]], 'blur releases once');
  up(ctrl);
  globalListeners.get('focus')();
  adapter.inputCaptureChanged(false);
  ctrlArrow();
  document.pointerLockElement = null;
  assert.equal(timers.size, 0, 'first native state cancels startup deadline');
  if (retry) FakeWorker.instance.onerror({message: 'renderer checkpoint'});
  else FakeWorker.instance.onmessage({ data: { type: 'error', text: 'renderer checkpoint' } });
  assert.equal(qualityOptions.getFrameCount(), null);
  assert.equal(pendingQuality.size, 0, 'a crashed game cannot leave a quality loop running');
  assert.equal(adapter.readEngineState(), 'crashed');
  assert.equal(transitions.at(-1), 'crashed');
  assert.equal(FakeWorker.instance.terminated, true);
  assert.equal(launcherVisible, true, 'expose the failure instead of leaving a frozen loading screen');
  assert.match(statuses.at(-1)[0], /renderer checkpoint/);
  assert.equal(crashMessage, statuses.at(-1)[0]);
  assert.equal(statuses.at(-1)[1], true);
  assert.equal(audioContexts[0].state, 'closed', 'a crashed game must stop its audio');
  assert.match(play.textContent, /reload/i, 'an OffscreenCanvas must be recreated before retry');
  const afterCrash = messages.length;
  listeners.get('keydown')(forwardKey);
  adapter.controllerFrame(held);
  FakeWorker.instance.onmessage({ data: { type: 'ready', state: 'gameplay' } });
  assert.equal(messages.length, afterCrash);
  assert.equal(adapter.readEngineState(), 'crashed', 'queued messages must not resurrect a failed worker');
  await adapter.start(context);
  assert.equal(reloads, 1);
  assert.equal(canvasTransfers, 1, 'reload creates a new canvas instead of transferring twice');
}

const prefixes = process.env.IDTECH4_PREFIX_TEST === '1' ? ['/', '/doom3/', '/nested/game/'] : ['/'];
const variants = process.env.IDTECH4_TEST_VARIANTS?.split(',') || Object.keys(config.variants);
assert.ok(variants.length && variants.every(variant => Object.hasOwn(config.variants, variant)));
for (const prefix of prefixes) {
  for (const variant of variants) {
    for (const profile of ['performance', 'high', 'ultra', 'invalid']) await exercise(variant, undefined, prefix, profile);
    await exercise(variant, undefined, prefix, 'high', true);
    for (const failure of ['uncaught', 'parse', 'posted']) {
      for (const result of ['saved', 'quota', 'timeout']) {
        await exercise(variant, undefined, prefix, 'high', false, 'fatal-' + failure + '-' + result);
      }
    }
    for (const stall of ['message', 'timeout', 'graphics', 'save-failed', 'save-stalled']) await exercise(variant, undefined, prefix, 'high', false, stall);
  }
  if (variants.includes('doom3-mp')) {
    for (const failure of ['unauthorized', 'failed', 'sleeping', 'foreign']) await exercise('doom3-mp', failure, prefix);
  }
}
console.log('id Tech 4 adapter state, identity, input, controller ownership, persistence, pointer, resize, profile, crash and PWA contracts passed');
