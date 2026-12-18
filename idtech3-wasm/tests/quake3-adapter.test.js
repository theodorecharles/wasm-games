'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(process.argv[2] || path.join(__dirname, '../games/quake3/site/game-adapter.js'), 'utf8');
const cleanup = "      if (next === 'gameplay') setCvar('ui_joinGameStatus', '');";
assert.equal(source.split(cleanup).length, 2);

async function createAdapter(adapterSource, basePath = '/', protocol = 'http:', retry = false, initialSize) {
  const requests = [];
  const publicUrl = value => basePath + value.replace(/^\/+/, '');
  const cvars = new Map();
  const bytes = new Uint8Array(1024 * 1024);
  let offset = 8;
  const allocate = length => { const address = offset; offset += length; return address; };
  const string = address => new TextDecoder().decode(bytes.subarray(address, bytes.indexOf(0, address)));
  const store = value => {
    const encoded = new TextEncoder().encode(`${value}\0`);
    const address = allocate(encoded.length);
    bytes.set(encoded, address);
    return address;
  };
  const timers = [];
  const listeners = {};
  const captureRequests = [];
  const canvas = { width: 1280, height: 720, addEventListener() {} };
  let wakeResolve;
  let wakeReject;
  let wakeCalls = 0;
  const env = {
    TextEncoder, TextDecoder, File, performance,
    location: { hostname: 'localhost', host: 'localhost:8083', port: '8083', protocol },
    HEAPU8: bytes, HEAP32: new Int32Array(bytes.buffer), SDL: { events: [], buttonState: 0 },
    Pointer_stringify: string, FS: {}, SYSC: {}, SYS: {},
    setInterval(callback) { timers.push(callback); return timers.length; },
    clearInterval() {},
    window: {
      setTimeout(callback, delay) { context.timer = { callback, delay }; return 1; },
      clearTimeout() { context.timer = undefined; },
      addEventListener(type, listener) { listeners[type] = listener; }
    },
    document: {
      documentElement: { dataset: {} }, pointerLockElement: null,
      addEventListener(type, listener) { listeners[type] = listener; }, createElement() { return {}; },
      head: { appendChild(script) {
        requests.push(script.src);
        Object.assign(env.ioq3, {
          _malloc: allocate, _free() {}, callMain(args) { env.args = args; },
          pauseMainLoop() { context.paused = true; },
          _Cvar_Set: (name, value) => cvars.set(string(name), string(value)),
          _Cvar_VariableString: name => store(cvars.get(string(name)) || '')
        });
        script.onload();
      } }
    },
    fetch: async url => { requests.push(url); return { ok: true, json: async () => ({}), blob: async () => new Blob([]) }; }
  };
  const context = {
    elements: { canvas, runtime: {} },
    log() {}, setLoading() {}, showRuntime() {},
    setEngineState(state, options) {
      context.state = state;
      context.message = options?.message;
      if (options?.capture) captureRequests.push(options.event);
    },
    persistence: {
      root: '/save/quake3', attach: async () => {}, markDirty() {},
      async save() { context.saved = true; }, async destroy() { context.destroyed = true; }
    },
    preferences: { values: () => ({ playerName: 'JoinProof', qualityProfile: 'balanced', targetFps: 60 }) },
    dataClient: { load: async () => ({ entries: [] }) },
    framework: {
      publicUrl,
      createOwnerDataSet: () => ({}),
      createWakeClient: () => ({ ensureRunning() {
        wakeCalls++;
        return new Promise((resolve, reject) => { wakeResolve = resolve; wakeReject = reject; });
      } }),
      createQualityController(config) {
        const controller = {
          config, running: false,
          start() { assert.ok(!context.quality?.running, 'previous quality controller still running'); this.running = true; context.quality = this; },
          stop() { this.running = false; }
        };
        return controller;
      }
    }
  };
  vm.runInNewContext(adapterSource, env, { filename: 'game-adapter.js' });
  await env.WasmGameAdapter.init(context);
  if (initialSize) env.WasmGameAdapter.resize(initialSize);
  if (retry) {
    const load = context.dataClient.load;
    context.dataClient.load = async () => { throw new Error('interrupted download'); };
    await assert.rejects(env.WasmGameAdapter.start(), /interrupted download/);
    assert.equal(context.destroyed, true);
    assert.equal(env.WasmGameAdapter.readEngineState(), 'launcher');
    context.dataClient.load = load;
  }
  await env.WasmGameAdapter.start();
  assert.deepEqual(requests.sort(), ['wasm-game-data.json', 'qvm/ui.qvm', 'qvm/cgame.qvm', 'ioquake3.js'].map(value => basePath + value).sort());
  assert.equal(env.ioq3.wasmGameWebSocketUrl, `${protocol === 'https:' ? 'wss:' : 'ws:'}//localhost:8083${basePath}ws`);
  assert.equal(env.args[env.args.indexOf('fs_homepath') + 1], '/save/quake3');
  assert.equal(env.args[env.args.indexOf('fs_basepath') + 1], '/base');
  return {
    cvars, context, listeners, captureRequests, adapter: env.WasmGameAdapter, engine: env.ioq3, document: env.document,
    env, bytes, string, store,
    events() {
      return env.SDL.events.splice(0).map(p => {
        const u32 = p >> 2;
        const type = env.HEAP32[u32];
        if (type === 0x400) return ['motion', env.HEAP32[u32 + 5], env.HEAP32[u32 + 6]];
        if (type > 0x400) return [type === 0x401 ? 'press' : 'release', bytes[p + 8]];
        return [type === 0x300 ? 'down' : 'up', env.HEAP32[u32 + 3], env.HEAP32[u32 + 4]];
      });
    },
    async tick(values = {}) {
      for (const [name, value] of Object.entries(values)) cvars.set(name, String(value));
      for (const callback of timers) callback();
      await Promise.resolve();
    },
    async wake(error = null) {
      if (error) wakeReject(error);
      else wakeResolve({ state: 'running', map: 'q3dm11' });
      await Promise.resolve();
    },
    wakeCalls: () => wakeCalls
  };
}

async function recovery() {
  const game = await createAdapter(source, '/', 'http:', true);
  await game.tick({ ui_nativeMenu: 1, name: 'OldName', com_maxfps: 30 });
  assert.equal(game.cvars.get('name'), 'JoinProof');
  assert.equal(game.cvars.get('com_maxfps'), '60');
  await game.tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  let stoppedAlert = false;
  let finishSave;
  game.context.persistence.save = () => {
    game.context.saved = true;
    return new Promise(resolve => { finishSave = resolve; });
  };
  game.adapter.contextLost({ stopImmediatePropagation() { stoppedAlert = true; } });
  assert.ok(stoppedAlert && game.context.paused && game.context.saved);
  assert.equal(game.adapter.readEngineState(), 'paused');
  assert.equal(game.engine.preMainLoop(), false);
  assert.equal(game.context.quality.running, false);
  const restored = game.adapter.contextRestored();
  await game.tick();
  assert.equal(game.context.state, 'paused', 'leave the last config sync attached until it finishes');
  finishSave([true]);
  await restored;
  assert.equal(game.document.documentElement.dataset.q3PersistenceSaves, '1');
  assert.equal(game.context.state, 'crashed');
  assert.match(game.context.message, /restart/);
  assert.equal(game.adapter.readCaptureIntent(), false);
  assert.equal(game.context.timer, undefined);
  const lost = await createAdapter(source);
  lost.context.persistence.save = () => new Promise(() => {});
  lost.adapter.contextLost();
  assert.equal(lost.context.timer.delay, 5000);
  lost.context.timer.callback();
  assert.equal(lost.context.state, 'crashed', 'a stalled save cannot hide recovery forever');
  assert.match(lost.context.message, /restart/);
  const exited = await createAdapter(source);
  exited.engine.exitHandler('aborted');
  await exited.tick({ cg_wasmActive: 1 });
  assert.equal(exited.context.state, 'crashed', 'stale monitor cannot overwrite a fatal exit');
}

async function controller() {
  const game = await createAdapter(source);
  const frame = (actions = {}) => game.adapter.controllerFrame({ actions, deltaMs: 16 });
  await game.tick({ ui_nativeMenu: 1, cg_wasmActive: 0 });
  frame();
  assert.deepEqual(game.events(), [], 'an idle pad cannot cancel physical keys');
  frame({ forward: 1, jump: 1 });
  frame({ forward: 1, jump: 1 });
  assert.deepEqual(game.events(), [['down', 82, 1106], ['down', 40, 13]]);
  await game.tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  frame({ jump: 1 });
  assert.deepEqual(game.events(), [['up', 82, 1106], ['up', 40, 13]], 'accept cannot become jump on spawn');
  frame();
  frame({ forward: 1, crouch: 1, attack: 1, sprint: 1, lookX: 0.5, lookY: -0.25 });
  assert.deepEqual(game.events(), [['down', 26, 119], ['down', 6, 99], ['down', 225, 1249],
    ['press', 1], ['motion', 8, -4]]);
  await game.tick({ ui_nativeMenu: 1, cl_paused: 1 });
  frame({ attack: 1 });
  assert.deepEqual(game.events(), [['up', 26, 119], ['up', 6, 99], ['up', 225, 1249], ['release', 1]]);
  frame();
  frame({ right: 1 });
  game.adapter.controllerChanged({ activeIndex: null });
  assert.deepEqual(game.events(), [['down', 79, 1103], ['up', 79, 1103]]);
  await game.tick({ ui_nativeMenu: 0, cl_paused: 0 });
  frame({ altAttack: 1, nextWeapon: 1 });
  game.adapter.controllerChanged({ activeIndex: 0, selection: 'disabled' });
  assert.deepEqual(game.events(), [['down', 48, 93], ['press', 2], ['up', 48, 93], ['release', 2]]);
  frame({ left: 1 });
  game.listeners.blur();
  assert.deepEqual(game.events(), [['down', 4, 97], ['up', 4, 97]]);
  await game.tick({ cg_wasmActive: 0 });
  frame({ forward: 1, attack: 1 });
  assert.deepEqual(game.events(), [], 'loading must not send gameplay inputs');
}

async function successfulJoin(adapterSource, basePath, protocol) {
  const game = await createAdapter(adapterSource, basePath, protocol);
  await game.tick({ ui_nativeMenu: 1, ui_captureIntent: 0, cg_wasmActive: 0 });
  assert.equal(game.context.state, 'menu');
  await game.tick({ ui_joinGameRequested: 1, ui_captureIntent: 1 });
  assert.equal(game.context.state, 'loading');
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'WAKING ARENA...');
  await game.tick({ ui_joinGameRequested: 1 });
  assert.equal(game.wakeCalls(), 1, 'duplicate pending requests must not wake twice');
  await game.wake();
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'JOINING Q3DM11...');
  assert.equal(game.cvars.get('ui_joinGameReady'), '1');
  assert.equal(game.cvars.get('ui_joinGameAddress'), 'localhost:8083');
  assert.equal(game.cvars.get('name'), 'JoinProof');
  await game.tick({ ui_nativeMenu: 0, ui_joinGameIssued: 1 });
  assert.equal(game.context.state, 'loading');
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'JOINING Q3DM11...');
  await game.tick({ cg_wasmActive: 1 });
  assert.equal(game.context.state, 'gameplay');
  assert.equal(game.cvars.get('ui_joinGameStatus'), '', 'successful join must retire the pending label');
  assert.equal(game.cvars.get('ui_captureIntent'), '1', 'status cleanup must not pretend capture succeeded');
  await game.tick({ ui_nativeMenu: 1, cl_paused: 1, ui_captureIntent: 0 });
  assert.equal(game.context.state, 'paused');
  await game.tick({ ui_nativeMenu: 0, cl_paused: 0, ui_captureIntent: 1 });
  assert.equal(game.context.state, 'gameplay');
  await game.tick({ cg_wasmActive: 0, ui_nativeMenu: 1, ui_captureIntent: 0 });
  assert.equal(game.context.state, 'menu');
  assert.equal(game.cvars.get('ui_joinGameStatus'), '', 'disconnected menu must not still say JOINING');
  await game.tick({ ui_joinGameRequested: 1, ui_captureIntent: 1 });
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'WAKING ARENA...');
  assert.equal(game.wakeCalls(), 2);
  await game.wake();
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'JOINING Q3DM11...');
  await game.tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  assert.equal(game.cvars.get('ui_joinGameStatus'), '');
}

async function failedJoin() {
  const game = await createAdapter(source);
  await game.tick({ ui_nativeMenu: 1, ui_joinGameRequested: 1, ui_captureIntent: 1, cg_wasmActive: 0 });
  await game.wake(new Error('test arena unavailable'));
  await game.tick();
  assert.equal(game.context.state, 'menu');
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'ARENA UNAVAILABLE');
  assert.equal(game.cvars.get('ui_captureIntent'), '0');
  await game.tick({ ui_nativeMenu: 0 });
  await game.tick({ ui_nativeMenu: 1 });
  assert.equal(game.cvars.get('ui_joinGameStatus'), 'ARENA UNAVAILABLE', 'menu transitions must retain wake errors');
  await game.tick({ ui_joinGameRequested: 1, ui_captureIntent: 1 });
  await game.wake();
  await game.tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  assert.equal(game.cvars.get('ui_joinGameStatus'), '', 'successful retry retires only the completed status');
}

async function escapeResume() {
  const game = await createAdapter(source);
  const esc = { key: 'Escape' };
  await game.tick({ cg_wasmActive: 1, ui_nativeMenu: 0 });
  game.listeners.keydown(esc);
  await game.tick({ ui_nativeMenu: 1, cl_paused: 1 });
  game.listeners.keyup(esc);
  assert.equal(game.captureRequests.length, 0, 'opening the menu must release the pointer');
  game.listeners.keydown(esc);
  game.listeners.keyup(esc);
  await game.tick({ ui_nativeMenu: 0, cl_paused: 0 });
  await game.tick();
  assert.deepEqual(game.captureRequests, [esc], 'capture once after SDL consumes the key');
  await game.tick({ ui_nativeMenu: 1, cl_paused: 1 });
  game.listeners.keydown(esc);
  game.cvars.set('ui_nativeMenu', '0');
  game.cvars.set('cl_paused', '0');
  game.listeners.keyup(esc);
  assert.equal(game.captureRequests.length, 2, 'capture during keyup if already resumed');
  await game.tick({ ui_nativeMenu: 1, cl_paused: 1 });
  game.listeners.keydown(esc);
  await game.tick({ cg_wasmActive: 0, cl_paused: 0 });
  await game.tick({ ui_nativeMenu: 0, cg_wasmActive: 1 });
  assert.equal(game.captureRequests.length, 2, 'discard intent on disconnect');
}

(async () => {
  await require('./fixtures/quake3-display')(await createAdapter(source, '/', 'http:', false,
    { requestedWidth: 1920, requestedHeight: 1080 }));
  await successfulJoin(source);
  await successfulJoin(source, '/quake3/', 'https:');
  await failedJoin();
  await escapeResume();
  await controller();
  await recovery();
  await require('./fixtures/quake3-frame-loop')(await createAdapter(source));
  await assert.rejects(successfulJoin(source.replace(cleanup, '')), /successful join must retire the pending label/);
  console.log('Quake III wake, snapshot, resume, disconnect and retry status contract passed; old cleanup rejected');
})().catch(error => { console.error(error); process.exitCode = 1; });
