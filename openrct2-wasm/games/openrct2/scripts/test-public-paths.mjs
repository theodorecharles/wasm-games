import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { webcrypto } from 'node:crypto';

assert.equal(typeof vm.SyntheticModule, 'function', 'Run with node --experimental-vm-modules');
const game = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const site = path.resolve(process.argv[2] || path.join(game, 'web'));
const framework = process.env.OPENRCT2_FRAMEWORK_DIST || '/home/ted/Development/wasm-game-framework/dist';
const frameworkSource = fs.readFileSync(path.join(framework, 'wasm-game-framework.js'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.join(site, 'wasm-game.json')));
const adapterSource = fs.readFileSync(path.join(site, 'game-adapter.js'), 'utf8');
const workerSource = fs.readFileSync(path.join(site, 'openrct2-worker.js'), 'utf8');
assert.equal(manifest.controller.mode, 'custom');
assert.deepEqual(manifest.profiles.map(profile => profile.value), ['native', 'balanced', 'classic']);
assert.deepEqual(manifest.fpsTargets, [20, 30, 40]);
const hotCache = await import(pathToFileURL(path.join(site, 'openrct2-hot-cache.mjs')));
const validator = await import(pathToFileURL(path.join(site, 'data-validator.mjs')));
const encodedPark = Buffer.from('Park.sc6').toString('hex');
const nested = ['Scenarios/one/Park.sc6', 'Scenarios/two/__case__/' + encodedPark];
const files = names => names.map(name => ({ name }));
assert.deepEqual([...validator.installationFiles(files(nested)).keys()], ['Scenarios/one/Park.sc6', 'Scenarios/two/Park.sc6']);
for (const bad of [['Scenarios/one'], ['Scenarios/one/Park.sc6/nested'], ['Scenarios/two/Park.sc6'],
  ['Scenarios/../escape.sc6'], ['Scenarios/two/__case__/2f'], ['Scenarios/two/__case__/zz']]) {
  const rejected = await validator.validateRct2Installation({ files: files([...nested, ...bad]) });
  assert.equal(rejected.accepted, false);
  assert.match(rejected.error, /installation path|case-preservation/);
}
function target() {
  const listeners = new Map();
  return { listeners, addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    emit(type, data) { for (const fn of listeners.get(type) || []) fn(data); } };
}
async function namespace(exports, context) {
  const module = new vm.SyntheticModule(Object.keys(exports), function () {
    for (const [key, value] of Object.entries(exports)) this.setExport(key, value);
  }, { context });
  await module.link(() => { throw Error('Unexpected fixture dependency'); });
  await module.evaluate(); return module;
}
async function until(check) {
  for (let i = 0; i < 100; i++) { if (check()) return; await new Promise(setImmediate); }
  assert.ok(check(), 'async runtime seam did not complete');
}

function exerciseControls(adapter, worker, document, globalEvents, cursors, animation) {
  const input = (buttons = [], axes = [], deltaMs = 25) => adapter.controllerFrame({
    gamepad: { axes, buttons: Array.from({ length: 16 }, (_, i) => ({ pressed: buttons.includes(i) })) }, deltaMs
  });
  const events = worker.messages;
  const before = events.length;
  input([], [0.1, -0.1]);
  assert.equal(events.length, before, 'stick drift');
  input([], [1, -1]);
  const move = events.at(-1);
  assert.equal(move.type, 'pointer-move');
  assert.equal(move.normalizedY, 0.475);
  assert.deepEqual({ ...cursors.at(-1) }, { normalizedX: move.normalizedX, normalizedY: move.normalizedY });
  input([], [0, 0, 1, 0]);
  assert.ok(events.at(-1).normalizedX - move.normalizedX < move.normalizedX - 0.5, 'right stick is precise');
  input([12, 14]);
  assert.ok(events.at(-1).normalizedY < move.normalizedY);
  input([0, 1, 2, 3, 4, 5, 8, 9]);
  const held = events.length;
  input([0, 1, 2, 3, 4, 5, 8, 9]);
  assert.equal(events.length, held, 'holding buttons never repeats shortcuts');
  const buttonEvents = () => events.filter(event => event.type === 'pointer-button').map(e => [e.button, e.pressed]);
  const keyEvents = () => events.filter(event => event.type === 'key').map(e => [e.scancode, e.pressed]);
  const scans = [41, 40, 75, 78, 42, 72];
  assert.deepEqual(keyEvents(), scans.map(scan => [scan, 1]));
  assert.deepEqual(buttonEvents(), [[0, 1], [2, 1]]);
  adapter.controllerChanged({ activeIndex: null, connected: false });
  assert.deepEqual(buttonEvents().slice(-2), [[0, 0], [2, 0]]);
  assert.deepEqual(keyEvents().slice(-6), scans.map(scan => [scan, 0]));
  assert.equal(cursors.at(-1), null);

  // Unplugging a controller must not release a shared mouse or keyboard hold.
  const mouse = { button: 0, normalizedX: 0.4, normalizedY: 0.6 };
  const pause = { key: 'Pause', code: 'Pause' };
  adapter.pointerButton({ ...mouse, pressed: true });
  document.emit('keydown', pause);
  input([6, 7, 9]);
  adapter.controllerChanged({ selection: 'disabled', activeIndex: 1 });
  assert.deepEqual(buttonEvents().slice(-3), [[0, 1], [2, 1], [2, 0]]);
  assert.deepEqual(keyEvents().at(-1), [72, 1]);
  adapter.pointerButton({ ...mouse, pressed: false });
  document.emit('keyup', pause);
  assert.deepEqual(buttonEvents().at(-1), [0, 0]);
  assert.deepEqual(keyEvents().at(-1), [72, 0]);

  input([0, 3]);
  document.hidden = true;
  document.emit('visibilitychange');
  assert.deepEqual(buttonEvents().at(-1), [0, 0]);
  assert.deepEqual(keyEvents().at(-1), [40, 0]);
  assert.equal(events.at(-1).type, 'persist');
  document.hidden = false;
  document.emit('visibilitychange');
  input([0, 3]);
  globalEvents.emit('blur');
  assert.deepEqual(keyEvents().at(-1), [40, 0]);
  assert.deepEqual(buttonEvents().at(-1), [0, 0]);
  globalEvents.emit('pagehide', { persisted: true });
  assert.equal(events.at(-1).type, 'persist');
  globalEvents.emit('pageshow', { persisted: true });

  adapter.preferencesChanged({ qualityProfile: 'classic', targetFps: 20, dynamicQuality: false });
  const size = () => { const event = events.findLast(e => e.type === 'resize'); return [event.width, event.height]; };
  assert.deepEqual(size(), [960, 540]);
  assert.equal(events.at(-1).targetFps, 20);
  for (const [width, height, expected] of [[640, 360, [853, 480]], [480, 640, [720, 960]], [960, 640, [720, 480]]]) {
    adapter.resize({ requestedWidth: width, requestedHeight: height });
    assert.deepEqual(size(), expected);
  }
  adapter.resize({ requestedWidth: 2, requestedHeight: 2000 });
  assert.ok(Math.max(...size()) <= 8192, 'extreme intermediate geometry is bounded');
  adapter.resize({ requestedWidth: 1920, requestedHeight: 1080 });
  adapter.preferencesChanged({ qualityProfile: 'native', targetFps: 40, dynamicQuality: true });
  assert.deepEqual(size(), [1920, 1080]);
  // The real framework samples the most recent completed draw count on the
  // main thread. Worker state reports arrive at 4 Hz, even on fast displays.
  let now = 0, draws = 1;
  const report = (state = 'gameplay') => worker.emit('message', {
    data: { type: 'state', state, drawCount: draws, sampleTime: now }
  });
  const tick = () => {
    if (!animation.size) return;
    assert.equal(animation.size, 1, 'exactly one framework quality controller during gameplay');
    const [id, fn] = animation.entries().next().value;
    animation.delete(id);
    fn(now);
  };
  function windowAt(fps) {
    const start = now;
    for (let i = 1; i <= 480; i++) {
      now = start + i * 1000 / 120;
      if (i % 30 === 0 && fps !== null) {
        draws += Math.round(i * fps / 120) - Math.round((i - 30) * fps / 120);
        report();
      }
      tick();
    }
  }
  const stats = document.documentElement.dataset;
  assert.equal(animation.size, 0, 'title screen does not collect gameplay samples');
  report();
  tick();
  windowAt(20);
  assert.equal(stats.openrct2MeasuredFps, '20.0');
  assert.deepEqual(size(), [1440, 810]);
  windowAt(null);
  assert.equal(stats.openrct2MeasuredFps, '0.0', 'worker stall cannot retain a stale FPS estimate');
  assert.equal(animation.size, 1);
  assert.deepEqual(size(), [960, 540]);
  windowAt(40);
  windowAt(40);
  assert.deepEqual(size(), [960, 540], 'sustained headroom required');
  windowAt(40);
  assert.deepEqual(size(), [1440, 810]);
  report('paused');
  assert.equal(animation.size, 0);
  assert.equal(stats.openrct2MeasuredFps, undefined);
  now += 12000;
  draws = 1;
  report();
  tick();
  windowAt(40);
  assert.equal(stats.openrct2MeasuredFps, '40.0');
  windowAt(40);
  windowAt(40);
  assert.deepEqual(size(), [1920, 1080]);
  draws = 1;
  report();
  tick();
  assert.equal(stats.openrct2MeasuredFps, undefined, 'rebase a reset native draw counter');
  windowAt(40);
  assert.equal(stats.openrct2MeasuredFps, '40.0');
  globalEvents.emit('pagehide', { persisted: true });
  report();
  assert.equal(animation.size, 0, 'late worker updates cannot restart a hidden page');
  globalEvents.emit('pageshow', { persisted: true });
  assert.equal(animation.size, 1);
  adapter.preferencesChanged({ qualityProfile: 'balanced', targetFps: 30, dynamicQuality: true });
  assert.equal(stats.openrct2MeasuredFps, undefined);
  tick();
  windowAt(30);
  windowAt(30);
  windowAt(30);
  assert.deepEqual(size(), [1440, 810], 'never exceed the user-selected profile');
  windowAt(10);
  assert.deepEqual(size(), [960, 540]);
  adapter.preferencesChanged({ qualityProfile: 'balanced', targetFps: 30, dynamicQuality: true, controller: 'disabled' });
  assert.deepEqual(size(), [960, 540], 'an unrelated preference change preserves adaptive quality');
  adapter.preferencesChanged({ qualityProfile: 'native', targetFps: 20, dynamicQuality: false });
  tick();
  windowAt(5);
  assert.equal(stats.openrct2MeasuredFps, '5.0', 'manual profiles still measure native FPS');
  assert.deepEqual(size(), [1920, 1080]);
  document.hidden = true;
  document.emit('visibilitychange');
  assert.equal(animation.size, 0);
  document.hidden = false;
  document.emit('visibilitychange');
  assert.equal(animation.size, 1);
  tick();
  worker.emit('message', { data: { type: 'surface-lost' } });
  assert.equal(events.at(-1).type, 'persist');
  report();
  assert.equal(adapter.readEngineState(), 'paused');
  assert.equal(animation.size, 0);
  worker.emit('message', { data: { type: 'surface-restored' } });
  assert.equal(adapter.readEngineState(), 'gameplay');
  assert.equal(animation.size, 1);
  tick();
}

async function adapterCase(prefix, failure, silent = false) {
  const timers = new Map(), workers = [], imports = [], calls = [], audio = { closes: 0, enqueued: 0 };
  const canvas = { ...target(), width: 1280, height: 720,
    transferControlToOffscreen() { return { width: this.width, height: this.height }; } };
  const document = { ...target(), documentElement: { dataset: {} }, hidden: false };
  const globalEvents = target();
  class Worker {
    constructor(url) {
      assert.equal(url, prefix + 'openrct2-worker.js');
      if (failure === 'constructor') throw Error('fixture constructor failure');
      Object.assign(this, target()); this.messages = []; this.terminated = 0; workers.push(this);
    }
    postMessage(message, transfer) {
      if (failure === 'transfer') throw Error('fixture transfer failure');
      this.messages.push(message); if (message.type === 'start') assert.equal(transfer[0], message.canvas);
    }
    terminate() { this.terminated++; }
  }
  const animation = new Map();
  let animationId = 0;
  const sandbox = { console, URL, Blob, File, TextDecoder, Uint8Array, document, Worker,
    requestAnimationFrame(fn) { animation.set(animationId, fn); return animationId++; },
    cancelAnimationFrame(id) { animation.delete(id); },
    location: { href: 'https://games.test' + prefix }, WASM_GAME_BASE_PATH: prefix,
    addEventListener: globalEvents.addEventListener, AudioContext: class {},
    setTimeout(fn, ms) { assert.equal(ms, 600000); const id = timers.size + 1; timers.set(id, fn); return id; },
    clearTimeout(id) { timers.delete(id); }
  };
  const context = vm.createContext(sandbox);
  vm.runInContext(frameworkSource, context);
  await new vm.Script(adapterSource, { filename: 'game-adapter.js', importModuleDynamically: async specifier => {
    imports.push(specifier);
    if (specifier === prefix + 'data-validator.mjs') return namespace(validator, context);
    assert.equal(specifier, prefix + 'openrct2-audio-bridge.mjs');
    return namespace({ createMainAudioSink() { if (silent) return null; return {
      context: { sampleRate: 44100 }, async resume() {}, async suspend() {},
      async close() { audio.closes++; }, enqueue() { audio.enqueued++; }
    }; } }, context);
  } }).runInContext(context);
  const contract = sandbox.WasmGameFramework.validateAdapterContract(manifest, sandbox.WasmGameAdapter);
  assert.equal(contract.controllerMode, 'custom');
  assert.equal(contract.absolutePointer, true);
  const entries = ['Data/g1.dat', 'ObjData/custom.parkobj', 'Scenarios/Park.sc6', 'Tracks/ride.td6', 'RCT1/Data/CSG1.DAT', ...nested]
    .map(name => ({ mountName: name, file: new File(['fixture'], path.basename(name), { lastModified: 1700000000000 }) }));
  const cursors = [], progress = [];
  const ctx = { framework: sandbox.WasmGameFramework, config: manifest, variant: 'openrct2',
    elements: { canvas }, persistence: { namespace: 'openrct2:openrct2', root: '/save/openrct2' },
    preferences: { values: () => ({ qualityProfile: 'balanced', targetFps: 30, dynamicQuality: false }) },
    shell: { async resumeAudio() {}, resize() {}, setControllerCursor(point) { cursors.push(point && { ...point }); } },
    dataClient: { media: { async load(_id, { onProgress }) {
      if (failure === 'media') throw Error('fixture media failure');
      for (let index = 0; index < 200; index++) {
        onProgress({ phase: 'downloading-media', received: 17, total: 88 });
        onProgress({ phase: 'cached-media', index, total: 200 });
      }
      return { entries };
    } } }, setEngineState: state => calls.push(state), setLoading(_title, _detail, percent) {
      if (percent != null) progress.push(percent);
    }, log() {}, showLoading() { calls.push('show-loading'); }, showRuntime(state) { calls.push('show-' + state); }
  };
  await sandbox.WasmGameAdapter.init(ctx);
  sandbox.WasmGameAdapter.resize({ requestedWidth: 1920, requestedHeight: 1080 });
  const started = sandbox.WasmGameAdapter.start(ctx);
  const outcome = started.then(() => null, error => error);
  if (['constructor', 'media', 'transfer'].includes(failure)) {
    assert.match(String(await outcome), /fixture .* failure/);
  } else {
    await until(() => workers[0]?.messages.length);
    const worker = workers[0], start = worker.messages[0];
    assert.deepEqual([start.width, start.height, start.targetFps], [1440, 810, 30]);
    assert.equal(start.basePath, prefix);
    assert.equal(start.persistence.root, '/save/openrct2');
    assert.equal(start.persistence.namespace, 'openrct2:openrct2');
    for (const [key, extension] of [['script', 'js'], ['wasm', 'wasm'], ['data', 'data']])
      assert.equal(start.native[key], 'https://games.test' + prefix + 'runtime/openrct2.' + extension);
    assert.deepEqual(Array.from(start.groups, group => group.directory), ['Data', 'ObjData', 'Scenarios', 'Tracks', 'RCT1/Data']);
    assert.deepEqual(Array.from(start.groups[2].files, file => file.name),
      ['Park.sc6', 'one/Park.sc6', 'two/Park.sc6']);
    assert.deepEqual(progress, [5, ...Array.from({ length: 43 }, (_, i) => i + 8), 55]);
    assert.equal(start.audioSampleRate, silent ? 48000 : 44100);
    assert.equal(start.groups[1].files[0].lastModified, 1700000000000);
    if (failure === 'timeout') [...timers.values()][0]();
    else if (failure === 'message') worker.emit('message', { data: { type: 'error', text: 'fixture worker failure' } });
    else if (failure === 'error') worker.emit('error', { message: 'fixture worker failure' });
    else {
      worker.emit('message', { data: { type: 'state', state: 'menu', drawCount: 1 } });
      assert.equal(await outcome, null);
      assert.equal(sandbox.WasmGameAdapter.readEngineState(), 'menu');
      exerciseControls(sandbox.WasmGameAdapter, worker, document, globalEvents, cursors, animation);
      assert.ok(calls.includes('show-loading'));
      assert.equal(calls.at(-1), 'show-gameplay');
      sandbox.WasmGameAdapter.pointerMove({ captured: false, x: 123, y: 456 });
      assert.equal(worker.messages.at(-1).type, 'pointer-move');
      worker.emit('message', { data: { type: 'audio' } }); assert.equal(audio.enqueued, silent ? 0 : 1);
      worker.emit('message', { data: { type: 'persistence', status: { saved: true } } });
      assert.equal(JSON.parse(document.documentElement.dataset.openrct2Persistence).saved, true);
      await sandbox.WasmGameAdapter.start(ctx); assert.equal(workers.length, 1);
      // Fatal errors after a successful first frame must also release resources.
      worker.emit('error', { message: 'fixture later crash' });
    }
    if (failure) assert.match(String(await outcome), /fixture worker failure|first frame/);
    worker.emit('message', { data: { type: 'state', state: 'gameplay', drawCount: 99 } });
    worker.emit('message', { data: { type: 'audio' } });
    assert.equal(audio.enqueued, failure || silent ? 0 : 1, 'late messages from a dead worker are ignored');
  }
  assert.equal(sandbox.WasmGameAdapter.readEngineState(), 'crashed');
  assert.equal(audio.closes, silent ? 0 : 1);
  assert.equal(timers.size, 0);
  assert.equal(animation.size, 0, 'failure releases the framework quality controller');
  assert.ok(workers.every(worker => worker.terminated === 1));
  assert.equal(imports.length, 2);
  if (failure === 'media' || failure === 'constructor') {
    await assert.rejects(sandbox.WasmGameAdapter.start(ctx), /fixture .* failure/, 'pre-transfer launch retries');
    assert.equal(audio.closes, 2);
  } else {
    await assert.rejects(sandbox.WasmGameAdapter.start(ctx), /Reload/, 'a transferred canvas cannot be reused');
  }
}

async function workerCase(prefix, invalid = false, withRCT1 = true) {
  const imports = [], messages = [], order = [], mounts = [], dirs = [], timers = new Map();
  const workerFs = { stream_ops: { read() {} } };
  const FS = { filesystems: { WORKERFS: workerFs }, mkdirTree: dir => dirs.push(dir),
    readdir: () => ['.', '..'], mount(type, options, root) {
      assert.equal(type, workerFs); mounts.push(root); return { contents: {} };
    }, stat() { throw Error('not created in fixture'); }
  };
  let nativeOptions, nativeArguments, now = 0;
  const input = [], blits = [], deadlines = new Map();
  class OffscreenCanvas {
    constructor(width, height) {
      Object.assign(this, target(), { width, height });
      this.ctx = {
        createImageData: (w, h) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }),
        putImageData: (image, x, y) => blits.push({ target: this, image, x, y }),
        drawImage: (source, x, y, w, h) => blits.push({ target: this, source, x, y, w, h })
      };
    }
    getContext(kind) { assert.equal(kind, '2d'); return this.ctx; }
  }
  const native = { FS, callMain(args) { order.push('main'); nativeArguments = args; },
    _OpenRCT2Wasm_ContextWidth: () => 640, _OpenRCT2Wasm_ContextHeight: () => 360,
    _OpenRCT2Wasm_PointerMove: (...args) => input.push(args),
    _OpenRCT2Wasm_PointerButton: (...args) => input.push(args),
    _OpenRCT2Wasm_DrawCount: () => 1, _OpenRCT2Wasm_RuntimeState: () => 1 };
  const events = target();
  const sandbox = { ...events, console, URL, crypto: webcrypto, WebAssembly, performance: { now: () => now },
    location: { href: 'https://games.test' + prefix + 'openrct2-worker.js' },
    OffscreenCanvas, postMessage: message => messages.push(message),
    setTimeout(fn, delay) { assert.equal(delay, 15000); deadlines.set(1, fn); return 1; },
    clearTimeout(id) { deadlines.delete(id); },
    setInterval(fn, ms) { const id = timers.size + 1; timers.set(id, { fn, ms }); return id; }, clearInterval: id => timers.delete(id)
  };
  sandbox.self = sandbox;
  const context = vm.createContext(sandbox);
  sandbox.importScripts = specifier => {
    imports.push(specifier);
    if (specifier === prefix + 'shared-shell/wasm-game-framework.js') {
      vm.runInContext(frameworkSource, context);
      const actual = sandbox.WasmGameFramework;
      sandbox.WasmGameFramework = { ...actual, createPersistenceManager(config) {
        assert.equal(config.root, '/save/openrct2');
        assert.equal(config.namespace, 'openrct2:openrct2');
        return { async attach(_FS, opts) { order.push('restore'); assert.equal(_FS, FS); return { root: opts.root }; },
          markDirty() { order.push('dirty'); }, async save() { order.push('save'); } };
      } };
    } else {
      assert.equal(specifier, 'https://games.test' + prefix + 'runtime/openrct2.js');
      sandbox.OPENRCT2_WEB = async options => { nativeOptions = options; order.push('factory'); return native; };
    }
  };
  new vm.Script(workerSource, { filename: 'openrct2-worker.js', importModuleDynamically: async specifier => {
    imports.push(specifier);
    if (specifier === prefix + 'openrct2-audio-bridge.mjs') return namespace({ installWorkerAudioBridge(opts) {
      assert.ok(opts.target === vm.runInContext('self', context)); assert.equal(opts.sampleRate, 44100); order.push('audio');
    } }, context);
    assert.equal(specifier, prefix + 'openrct2-hot-cache.mjs'); return namespace(hotCache, context);
  } }).runInContext(context);
  const directories = ['Data', 'ObjData', 'Scenarios', 'Tracks'];
  if (withRCT1) directories.push('RCT1/Data');
  events.emit('message', { data: { type: 'start', basePath: invalid ? '//outside.test/' : prefix,
    canvas: new sandbox.OffscreenCanvas(), width: 1280, height: 720, framework: manifest.framework,
    native: { factory: 'OPENRCT2_WEB', ...Object.fromEntries(['script', 'wasm', 'data'].map(key =>
      [key, 'https://games.test' + prefix + 'runtime/openrct2.' + (key === 'script' ? 'js' : key)])) },
    persistence: { root: '/save/openrct2', namespace: 'openrct2:openrct2' }, audioSampleRate: 44100,
    groups: directories.map(directory => ({ directory,
      files: [{ name: directory === 'ObjData' ? 'private.parkobj' : 'fixture.dat' }] }))
  } });
  await until(() => messages.some(message => ['error', 'state'].includes(message.type)));
  const error = messages.find(message => message.type === 'error');
  if (invalid) { assert.match(error?.text, /canonical public base path/); assert.equal(imports.length, 0); return; }
  assert.equal(error, undefined, error?.text);
  assert.equal(sandbox.WASM_GAME_BASE_PATH, prefix);
  assert.equal(nativeOptions.noInitialRun, true);
  for (const ext of ['wasm', 'data']) assert.equal(nativeOptions.locateFile('openrct2.' + ext), 'https://games.test' + prefix + 'runtime/openrct2.' + ext);
  assert.equal(nativeOptions.locateFile('pthread.js'), 'https://games.test' + prefix + 'runtime/pthread.js');
  assert.equal(nativeOptions.mainScriptUrlOrBlob, 'https://games.test' + prefix + 'runtime/openrct2.js');
  assert.deepEqual(mounts, [...directories.map(dir => '/RCT/' + dir), '/OpenRCT2/object/installed']);
  assert.ok(order.indexOf('restore') < order.indexOf('main'));
  const args = ['--user-data-path=/save/openrct2', '--openrct2-data-path=/OpenRCT2', '--rct2-data-path=/RCT'];
  if (withRCT1) args.push('--rct1-data-path=/RCT/RCT1');
  assert.deepEqual(Array.from(nativeArguments), args);
  assert.equal(native.wasmGamePersistenceRoot, '/save/openrct2');
  assert.equal(timers.size, 1); assert.equal([...timers.values()][0].ms, 250);
  assert.ok(order.includes('save'));
  nativeOptions.wasmGamePersistenceChanged(true);
  assert.deepEqual(order.slice(-2), ['dirty', 'save']);
  events.emit('message', { data: { type: 'persist' } });
  assert.deepEqual(order.slice(-4), ['dirty', 'save', 'dirty', 'save']);
  for (const targetFps of manifest.fpsTargets) {
    events.emit('message', { data: { type: 'frame-rate', targetFps } });
    let frames = 0;
    for (let i = 0; i < 60; i++) {
      now = i * 1000 / 60;
      if (nativeOptions.preMainLoop()) frames++;
    }
    assert.equal(frames, targetFps, 'requested pacing at 60 Hz');
  }
  events.emit('message', { data: { type: 'pointer-move', normalizedX: 0.5, normalizedY: 0.25 } });
  events.emit('message', { data: { type: 'pointer-button', button: 0, pressed: 1, normalizedX: 1, normalizedY: 1 } });
  assert.deepEqual(input, [[320, 90], [0, 1, 639, 359]], 'scaled native UI uses its own bounds');
  const canvas = nativeOptions.canvas;
  for (const [w, h] of [[1280, 720], [1024, 576], [640, 360], [2560, 1440]]) {
    const pixels = new Uint8Array(w * h * 4);
    pixels[0] = 28;
    pixels[pixels.length - 1] = 255;
    blits.length = 0;
    nativeOptions.openrct2Present(pixels, w, h);
    assert.equal(blits[0].image.data[0], 28);
    assert.equal(blits[0].image.data.at(-1), 255);
    assert.equal(blits.at(-1).target, canvas);
    if (w === canvas.width) assert.equal(blits.length, 1);
    else {
      const [copy, draw] = blits;
      assert.equal(copy.target, draw.source);
      assert.deepEqual([draw.x, draw.y, draw.w, draw.h], [0, 0, 1280, 720]);
      assert.equal(canvas.ctx.imageSmoothingEnabled, w !== 640);
    }
  }
  const oldImage = blits[0].image;
  canvas.emit('contextlost');
  canvas.emit('contextlost');
  assert.equal(messages.at(-1).type, 'surface-lost');
  assert.equal(deadlines.size, 1);
  now += 1000;
  assert.equal(nativeOptions.preMainLoop(), false, 'worker pauses on 2D loss');
  blits.length = 0;
  nativeOptions.openrct2Present(new Uint8Array(4), 1, 1);
  assert.equal(blits.length, 0);
  canvas.emit('contextrestored');
  assert.equal(deadlines.size, 0);
  assert.equal(messages.at(-1).type, 'surface-restored');
  assert.equal(nativeOptions.preMainLoop(), true);
  nativeOptions.openrct2Present(new Uint8Array(oldImage.data.length), oldImage.width, oldImage.height);
  assert.notEqual(blits[0].image, oldImage, 'a fresh image is allocated after restore');
  canvas.emit('contextlost');
  deadlines.get(1)();
  assert.equal(messages.at(-1).type, 'error');
  canvas.emit('contextrestored');
  assert.equal(messages.at(-1).type, 'error', 'a late restore cannot revive a failed worker');
  assert.equal(imports.length, 4);
}

let cases = 0;
for (const prefix of ['/', '/openrct2/', '/games/openrct2/']) {
  for (const failure of [undefined, 'media', 'constructor', 'transfer', 'timeout', 'message', 'error']) {
    await adapterCase(prefix, failure); cases++;
  }
  await adapterCase(prefix, undefined, true); cases++;
  await workerCase(prefix); cases++;
  await workerCase(prefix, false, false); cases++;
  await workerCase(prefix, true); cases++;
}
console.log(`OpenRCT2: ${cases} actual adapter/worker fixtures pass for root/single/nested URLs, native FS/save roots, import/audio/mount order, first-frame failure cleanup and stale callbacks. Not browser gameplay or IndexedDB durability proof.`);
