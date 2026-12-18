import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import crypto from 'node:crypto';
import { publicPathRuntime } from './public-path-runtime.mjs';

assert.ok(process.argv[2], 'Provide the actual staged/extracted site directory.');
const site = path.resolve(process.argv[2]);
const allVariants = ['doom3', 'doom3-mp', 'roe', 'quake4', 'quake4-mp', 'prey'];
const variants = process.env.IDTECH4_TEST_VARIANTS?.split(',') || allVariants;
assert.ok(variants.length && variants.every(value => allVariants.includes(value)));
const checks = [];
const botFile = path.join(site, 'bots/d3_sabot_a7.pk4');
const botBytes = fs.existsSync(botFile) ? fs.readFileSync(botFile) : null;
function runtimeSource(file) {
  if (process.env.IDTECH4_TEST_SOURCE !== '1') return fs.readFileSync(path.join(site, file), 'utf8');
  const work = process.env.IDTECH4_WORK_ROOT || new URL('../.work', import.meta.url).pathname;
  const source = file === 'q4-worker.js' ? path.join(work, 'openq4/build/web', file) :
    (file === 'd3-worker.js' && process.env.IDTECH4_D3_WORKER_SOURCE) || new URL('../site/' + file, import.meta.url);
  return publicPathRuntime(file, fs.readFileSync(source, 'utf8'));
}
async function run(variant, origin, prefix, invalidFramework) {
  const worker = variant.startsWith('quake4') ? 'q4-worker.js' : variant === 'prey' ? 'prey-worker.js' : 'd3-worker.js';
  const engine = variant.startsWith('quake4') ? 'openQ4-client_wasm32.js' : variant === 'prey' ? 'prey06.js' : `dhewm3-${variant === 'roe' ? 'roe' : 'base'}.js`;
  const source = runtimeSource(worker);
  const usesBots = variant === 'doom3-mp' && source.includes('d3_sabot_a7.pk4');
  const absolute = name => origin + prefix + name;
  const messages = [], requests = [], imports = [], mounts = [], order = [];
  // Exercise the staged scheduler (including Prey's timer) through the same
  // native entry points used by the shipped glue. One draw takes 2ms here.
  const frames = [];
  const preferences = [];
  const listeners = new Map();
  let now = 0, displayTime = 0, draws = 0;
  const draw = () => { draws++; now += 2; };
  let nativeArguments, managerOptions, attachDone, finishSave, failSave;
  const restore = new Promise(resolve => { attachDone = resolve; });
  const fakeFs = { mkdir() {}, mount(type, options, root) { mounts.push({options, root}); } };
  const sandbox = { URL, Blob, Uint8Array, crypto: crypto.webcrypto, console,
    performance: { now: () => now },
    MainLoop: { requestAnimationFrame(callback) {
      displayTime += 1000 / 120;
      frames.push({callback, time: displayTime});
    } },
    location: { href: absolute(worker) + '?ignored=/outside/' },
    postMessage: message => messages.push(message),
    setTimeout(callback, delay) { frames.push({callback, time: now + delay}); },
    clearTimeout() {}, setInterval() {}, clearInterval() {},
    async fetch(url) {
      assert.equal(typeof url, 'string');
      requests.push(url);
      assert.ok(url.startsWith(absolute('')), 'worker fetch cannot escape game prefix');
      if (url === absolute('bots/d3_sabot_a7.pk4')) {
        assert.ok(botBytes, 'SABot worker requires the real packaged bot archive');
        return {ok: true, status: 200, blob: async () => new Blob([botBytes])};
      }
      assert.ok(variant.startsWith('quake4'));
      assert.ok(['pak0.pk4', 'pak1.pk4', 'mod.json', `game-${variant === 'quake4-mp' ? 'mp' : 'sp'}_wasm32.wasm`]
        .some(file => url === absolute('baseoq4/' + file)), url);
      return {ok: true, status: 200, blob: async () => new Blob(['fixture source asset'])};
    }
  };
  sandbox.self = sandbox;
  sandbox.importScripts = value => {
    const url = new URL(value, sandbox.location.href).href;
    imports.push(url);
    assert.ok(url.startsWith(absolute('')), 'worker script cannot escape game prefix');
    if (url === absolute('d3-managed-network.js')) {
      sandbox.createD3ManagedNetwork = options => {
        assert.equal(options.pageUrl, sandbox.location.href);
        return {closeAll() {}};
      };
    } else if (url === absolute('shared-shell/wasm-game-framework.js')) {
      sandbox.WasmGameFramework = {version: '0.9.6', createPersistenceManager(options) {
        managerOptions = options;
        return {...options, async attach(FS) { assert.equal(FS, fakeFs); order.push('restore-start'); await restore; order.push('restored'); },
          markDirty() {},
          save() { return new Promise((resolve, reject) => { finishSave = resolve; failSave = reject; }); }};
      }};
    } else {
      assert.equal(url, absolute(engine));
      const mod = sandbox.Module;
      sandbox.FS = mod.FS = fakeFs;
      sandbox.WORKERFS = {stream_ops: {read() { return 0; }}};
      mod._PREYWASM_BrowserFrame = draw;
      mod._ID4WASM_BrowserPreferences = level => {
        assert.ok(nativeArguments, 'native setters must wait for initialization');
        preferences.push({level, player: mod.idtech4PlayerName});
        return 1;
      };
      mod.callMain = args => {
        order.push('native-main');
        nativeArguments = Array.from(args);
        if (variant !== 'prey') {
          const runner = () => { draw(); sandbox.MainLoop.requestAnimationFrame(runner); };
          sandbox.MainLoop.requestAnimationFrame(runner);
        }
      };
      for (const callback of mod.preRun) callback();
      mod.onRuntimeInitialized();
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(source, sandbox, {filename: worker});
  const canvas = {width: 1280, height: 720, addEventListener(type, listener) { listeners.set(type, listener); }};
  const earlyUpdate = prefix === '/nested/game/';
  const frameCounter = prefix === '/' ? new Uint32Array(new SharedArrayBuffer(4)) : null;
  const width = prefix === '/' ? 1920 : 1280;
  const height = prefix === '/' ? 1080 : 800;
  sandbox.onmessage({data: {type: 'start', variant, canvas, width, height, frameCounter,
    managedMultiplayer: variant === 'doom3-mp', focused: true, playerName: 'Fixture', targetFps: earlyUpdate ? 120 : 30,
    engineArguments: ['+set', 'com_machineSpec', '2'],
    entries: [{path: variant === 'prey' ? 'base/pak000.pk4' : 'base/pak000.pk4', file: new Blob(['owner'])}],
    persistence: {root: '/save/' + variant, namespace: 'idtech4-' + variant,
      frameworkScript: invalidFramework || prefix + 'shared-shell/wasm-game-framework.js', frameworkVersion: '0.9.6'}}});
  const until = async predicate => {
    const deadline = Date.now() + 5000;
    while (!predicate() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 2));
    assert.ok(predicate(), JSON.stringify(messages.filter(m => m.type === 'error')));
  };
  await until(() => order.includes('restore-start') || messages.some(m => m.type === 'error'));
  assert.equal(nativeArguments, undefined, 'restoration must finish before native main');
  if (invalidFramework) {
    assert.ok(messages.some(m => m.type === 'error' && /exact wasm-game-framework/.test(m.text)));
    assert.ok(!imports.includes(absolute(engine)));
    checks.push(`${variant} ${prefix}: rejects foreign/escaping framework URL`);
    return;
  }
  if (earlyUpdate) {
    sandbox.onmessage({data: {type: 'preferences', playerName: 'Queued', targetFps: 30, engineArguments: ['+set', 'com_machineSpec', '3']}});
    assert.equal(preferences.length, 0, 'no native setter while restoring the filesystem');
  }
  attachDone();
  await until(() => Boolean(nativeArguments));
  assert.ok(order.indexOf('restored') < order.indexOf('native-main'));
  assert.equal(messages.filter(m => m.type === 'error').length, 0);
  assert.equal(managerOptions.root, '/save/' + variant);
  assert.deepEqual(preferences, [earlyUpdate ? {level: 3, player: 'Queued'} : {level: 2, player: 'Fixture'}]);
  function checkFrameRate(targetFps) {
    const start = now, before = draws, firstMessage = messages.length;
    for (let ticks = 0; now - start < 2100; ticks++) {
      assert.ok(ticks < 300, 'worker callbacks must make forward progress');
      assert.equal(frames.length, 1, 'one active scheduler per worker');
      const {callback, time} = frames.shift();
      now = time;
      callback(time);
    }
    const measured = (draws - before) * 1000 / (now - start);
    assert.ok(Math.abs(measured - targetFps) < 1, `${variant} target ${targetFps} measured ${measured}`);
    const stats = messages.slice(firstMessage).filter(message => message.type === 'frame-stats');
    const counts = messages.slice(firstMessage).filter(message => message.type === 'frame-count');
    if (frameCounter) {
      assert.equal(Atomics.load(frameCounter, 0), draws, 'one completion per native call');
      assert.equal(counts.length, 0, 'isolated workers do not need per-frame messages');
    } else {
      assert.ok(counts.length > 0);
      assert.ok(draws - counts.at(-1).completed < targetFps / 30, 'message fallback follows the completed total');
      assert.ok(counts[0].completed > before, 'a live FPS change preserves the cumulative total');
    }
    assert.ok(stats.length);
    for (const sample of stats) {
      assert.equal(sample.targetFps, targetFps);
      assert.ok(Math.abs(sample.busyMs - 2 * sample.frames) < 1e-6);
    }
  }
  checkFrameRate(30);
  sandbox.onmessage({data: {type: 'preferences', targetFps: 60}});
  checkFrameRate(60);
  assert.equal(preferences.length, 1, 'FPS-only changes should leave native settings alone');
  for (const level of [1, 3, 2]) {
    sandbox.onmessage({data: {type: 'preferences', playerName: 'Updated', engineArguments: ['+set', 'com_machineSpec', String(level)]}});
    assert.deepEqual(preferences.at(-1), {level, player: 'Updated'});
  }
  assert.equal(managerOptions.namespace, 'idtech4-' + variant);
  assert.ok(nativeArguments.includes('/save/' + variant));
  assert.equal(nativeArguments[nativeArguments.indexOf('ui_name') + 1], 'Fixture');
  assert.equal(nativeArguments[nativeArguments.indexOf('com_machineSpec') + 1], '2');
  assert.equal(nativeArguments.includes('+connect'), variant === 'doom3-mp');
  const wasm = engine.replace(/\.js$/, '.wasm');
  assert.equal(sandbox.Module.locateFile(wasm), absolute(wasm));
  if (variant.startsWith('quake4')) {
    for (const [name, value] of [['r_fullscreen', 0], ['r_windowWidth', width], ['r_windowHeight', height],
      ['r_customWidth', width], ['r_customHeight', height]]) {
      const i = nativeArguments.indexOf(name);
      assert.ok(i > 0, variant + ' needs ' + name + ' at native startup');
      assert.equal(nativeArguments.lastIndexOf(name), i);
      assert.equal(nativeArguments[i - 1], '+set');
      assert.equal(nativeArguments[i + 1], String(value));
    }
    assert.equal(requests.length, 4);
    assert.equal(sandbox.Module.locateFile('/baseoq4/game-sp_wasm32.wasm'), absolute('baseoq4/game-sp_wasm32.wasm'));
    assert.equal(mounts.find(m => m.root === '/baseoq4').options.blobs.length, 4);
  } else assert.equal(requests.length, usesBots ? 1 : 0);
  assert.deepEqual(Array.from(mounts[0].options.blobs, b => b.name), usesBots ? ['base/pak000.pk4', 'base/zz_sabot.pk4'] : ['base/pak000.pk4']);
  if (prefix === '/') {
    sandbox.onmessageerror();
    assert.match(messages.at(-1).text, /could not read/);
    assert.equal(messages.at(-1).type, 'error');
  } else {
    let prevented = false;
    listeners.get('webglcontextlost')({preventDefault() { prevented = true; }});
    assert.equal(prevented, true);
    assert.equal(messages.at(-1).type, 'renderer-lost');
    sandbox.onmessage({data: {type: 'renderer-lost'}});
    assert.equal(messages.filter(m => m.type === 'renderer-lost').length, 1);
    const before = draws;
    const queued = frames.shift();
    queued.callback(queued.time);
    assert.equal(draws, before);
    assert.equal(frames.length, 0);
    listeners.get('webglcontextrestored')();
    await until(() => Boolean(finishSave));
    assert.equal(messages.at(-1).type, 'renderer-lost', 'wait for save before restarting');
    if (prefix === '/nested/game/') {
      failSave(new Error('fixture quota'));
      await until(() => messages.at(-1).type === 'renderer-save-failed');
      assert.match(messages.at(-1).text, /fixture quota/);
      assert.ok(!messages.some(m => m.type === 'renderer-restored'));
    } else {
      finishSave();
      await until(() => messages.at(-1).type === 'renderer-restored');
      assert.equal(messages.at(-2).type, 'renderer-saved');
    }
  }
  checks.push(`${variant} ${origin}${prefix}: imports, data, engine, module, profile, native handoff, restore ordering, live 30/60 cadence and worker failure`);
}
for (const origin of ['http://127.0.0.1:8088', 'https://games.test']) {
  for (const prefix of ['/', '/doom3/', '/nested/game/']) {
    for (const variant of variants) await run(variant, origin, prefix);
    if (variants.some(value => ['doom3', 'doom3-mp', 'roe'].includes(value))) {
    const context = vm.createContext({URL, ArrayBuffer, Uint8Array});
    vm.runInContext(runtimeSource('d3-managed-network.js'), context);
    let endpoint;
    const network = context.createD3ManagedNetwork({pageUrl: origin + prefix + 'd3-worker.js?destination=foreign',
      WebSocket: class {constructor(url) {endpoint = url;} close() {}}});
    network.open();
    assert.equal(endpoint, origin.replace(/^http/, 'ws') + prefix + 'api/doom3/socket');
    network.closeAll();
    checks.push(`${origin}${prefix}: fixed same-origin WS/WSS endpoint`);
    }
  }
}
for (const variant of variants) for (const bad of ['https://foreign.test/shared-shell/wasm-game-framework.js', '/shared-shell/wasm-game-framework.js']) {
  await run(variant, 'https://games.test', '/nested/game/', bad);
}
// Unknown or already-transformed inputs cannot silently pass the build.
const checked = new Set(['game-adapter.js', ...variants.flatMap(value => value.startsWith('quake4') ? ['q4-worker.js']
  : value === 'prey' ? ['prey-worker.js'] : ['d3-worker.js', 'd3-managed-network.js'])]);
for (const name of checked) {
  assert.throws(() => publicPathRuntime(name, runtimeSource(name)), /unexpected integration input/);
}
console.log(JSON.stringify({scope: 'Executed actual staged worker/transport JavaScript with instrumented native/FS fixtures, not browser gameplay or IndexedDB durability.', checks, repeatOverlayRefused: true, passed: true}, null, 2));
