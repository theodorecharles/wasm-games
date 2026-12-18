'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const { createLifecycle } = require('../server/lifecycle');
const read = filename => fs.readFileSync(path.join(__dirname, '..', filename), 'utf8');
const source = read('web/js/client.js');
const relay = read('server/ws-proxy.js');
const host = read('server/index.js');
const tick = () => new Promise(resolve => setImmediate(resolve));

function deferred() {
  const state = {};
  state.promise = new Promise((resolve, reject) => Object.assign(state, { resolve, reject }));
  return state;
}

// Evaluate only the browser bridge. No engine, native libraries, sockets or game files.
function browser(save = async () => {}) {
  const commands = [], states = [], requests = [], timers = new Map(), frames = new Map();
  const canvas = { focus() {}, style: {}, addEventListener() {} };
  const frame = { appendChild(node) { this.notice = node; } };
  const document = {
    addEventListener() {}, visibilityState: 'visible', activeElement: canvas,
    createElement() { return { style: {}, setAttribute() {} }; },
    getElementById(id) { return ({ runtime: frame, 'game-canvas': canvas })[id] || null; }
  };
  let paused = 0, dirty = 0;
  const loop = { preMainLoop: [], postMainLoop: [], pause() { ++paused; } };
  const window = {
    addEventListener() {}, MainLoop: loop,
    WasmGameFramework: { publicUrl: route => '/games/wolfet' + route },
    ETJSInput: require('../web/js/etjs-input.js'),
    Module: { ccall(name, _r, _ts, args) {
      if (name === 'Cbuf_AddText') commands.push(args[0].trim());
      return 0;
    } }
  };
  const shell = {
    engineState() { return states.at(-1)?.name || 'menu'; },
    setEngineState(name, options) { states.push({ name, options }); },
    showRuntime() {}, showLoading() { assert.fail('Unexpected return to launcher'); }
  };
  const context = {
    window, document, shell, AbortController, performance: { now: () => 0 },
    console: { warn() {}, log() {}, error() {}, info() {} },
    persistence: { markDirty() { ++dirty; }, save },
    requestAnimationFrame(cb) { frames.set(cb.name, cb); return cb.name; },
    cancelAnimationFrame(id) { frames.delete(id); },
    setTimeout(cb, delay) { timers.set(delay, cb); return delay; },
    clearTimeout(id) { timers.delete(id); }, setInterval() { return 1; }, clearInterval() {},
    fetch(url, { method, signal }) {
      const request = Object.assign(deferred(), { url, method });
      requests.push(request);
      signal?.addEventListener('abort', () => request.reject(new Error('timeout')));
      return request.promise;
    }
  };
  const join = source.slice(source.indexOf('etjsWakeAndJoin: function'), source.indexOf('etjsAdminCommand: function'));
  const bridge = `
    var cfg = { connect: '127.0.0.1:27961' };
    playReady = true; loadHidden = true; engineReady = true;
    frameworkEngineState = 'menu'; wasmShell = shell; canonicalContext = { shell, persistence };
    bindQuakejsInput(); installFramePacing();
    window.test = { wakeDedicatedServer, onEngineLine, ${join} };
  })();`;
  vm.runInNewContext(source.replace(/\}\)\(\);\s*$/, bridge), context);
  return {
    ...window.test, states, commands, requests, timers, loop, frames, frame,
    adapter: window.ETJSGameAdapter, paused: () => paused, dirty: () => dirty,
    async paint() {
      for (const [key, fn] of [...frames]) {
        if (['monitorQuality', 'pumpMove'].includes(key)) continue;
        frames.delete(key);
        fn();
      }
      await tick();
    },
    reply(data = { ok: true, state: 'running' }) {
      requests.at(-1).resolve({ ok: true, json: async () => data });
    }
  };
}

test('Play and native Join each check readiness, coalescing concurrent clicks without losing capture', async () => {
  const b = browser();
  const play = b.wakeDedicatedServer();
  await b.paint();
  b.reply();
  await play;
  const join = b.etjsWakeAndJoin();
  assert.equal(b.adapter.readCaptureIntent(), true);
  assert.equal(b.adapter.readEngineState(), 'loading');
  assert.equal(b.etjsWakeAndJoin(), join);
  await b.paint();
  assert.deepEqual(b.commands, []);
  assert.deepEqual(b.requests.map(r => [r.url, r.method]), Array(2).fill(['/games/wolfet/wake', 'POST']));
  b.reply();
  assert.equal(await join, true);
  assert.deepEqual(b.commands, ['connect 127.0.0.1:27961']);
  assert.equal(await b.etjsWakeAndJoin(), false, 'waiting for first cgame frame');
  assert.equal(b.requests.length, 2);
  b.onEngineLine('ETJS CGameRendering vm');
  assert.equal(b.adapter.readEngineState(), 'gameplay');
  assert.equal(b.frame.notice.hidden, true);
  b.onEngineLine('ETJS UIMENU_MAIN');
  const second = b.etjsWakeAndJoin();
  await b.paint();
  assert.equal(b.requests.length, 3);
  b.reply();
  assert.equal(await second, true);
  assert.equal(b.commands.filter(c => c.startsWith('connect ')).length, 2);
});

test('unready or timed out Join releases capture, restores UI and permits a fresh attempt', async () => {
  const b = browser();
  for (const failure of ['sleeping', 'timeout', 'failure']) {
    const join = b.etjsWakeAndJoin();
    await b.paint();
    if (failure === 'timeout') b.timers.get(45000)();
    else if (failure === 'failure') b.requests.at(-1).reject(new Error('offline'));
    else b.reply({ ok: true, state: failure });
    assert.equal(await join, false);
    assert.equal(b.adapter.readCaptureIntent(), false);
    assert.equal(b.adapter.readEngineState(), 'menu');
    assert.match(b.frame.notice.textContent, /JOIN GAME/);
    assert.equal(b.commands.at(-1), 'set ui_connecting 0');
    assert.equal(b.timers.has(45000), false);
  }
  assert.ok(!b.commands.some(c => c.startsWith('connect ')));
  const retry = b.etjsWakeAndJoin();
  await b.paint();
  b.reply();
  assert.equal(await retry, true);
});

test('context loss stops native dispatch, late Join and sampler, flushes once, then prompts once', async () => {
  const flush = deferred();
  const b = browser(() => flush.promise);
  const join = b.etjsWakeAndJoin();
  await b.paint();
  b.adapter.contextLost();
  b.adapter.contextLost();
  const restored = b.adapter.contextRestored();
  const again = b.adapter.contextRestored();
  b.reply();
  assert.equal(await join, false);
  b.frames.get('pumpMove')();
  b.onEngineLine('ETJS CGameRendering vm');
  assert.equal(b.adapter.readEngineState(), 'paused');
  assert.equal(b.adapter.readCaptureIntent(), false);
  assert.equal(b.frames.has('monitorQuality'), false);
  assert.equal(b.loop.preMainLoop[0](), false);
  assert.equal(b.paused(), 1);
  assert.equal(b.dirty(), 1);
  assert.equal(b.commands.some(c => c.startsWith('connect ')), false);
  flush.resolve();
  await Promise.all([restored, again]);
  assert.equal(b.timers.has(5000), false);
  assert.equal(b.adapter.readEngineState(), 'crashed');
  assert.match(b.states.at(-1).options.message, /Reload/);
  assert.equal(b.states.filter(s => s.name === 'crashed').length, 1);
  assert.equal(b.loop.preMainLoop[0](), false);
});

test('missing restore and stuck persistence cannot hide the five-second Reload fallback', async () => {
  const flush = deferred();
  const b = browser(() => flush.promise);
  b.adapter.contextLost();
  await tick();
  b.timers.get(5000)();
  assert.equal(b.adapter.readEngineState(), 'crashed');
  flush.resolve();
  await b.adapter.contextRestored();
  assert.equal(b.states.filter(s => s.name === 'crashed').length, 1);
});

test('failed synchronous and asynchronous saves both release the restart prompt', async () => {
  for (const save of [() => { throw Error('disk'); }, async () => { throw Error('quota'); }]) {
    const b = browser(save);
    b.adapter.contextLost();
    await b.adapter.contextRestored();
    assert.equal(b.adapter.readEngineState(), 'crashed');
    assert.equal(b.timers.has(5000), false);
  }
});

// Substitute event emitters for both transports. Calling a network API is impossible here.
function transport(running) {
  const sockets = [], registry = new Map();
  const dgram = { createSocket() {
    const socket = Object.assign(new EventEmitter(), {
      packets: [], bind() { this.emit('listening'); }, address() { return { port: 100 + sockets.length }; },
      send(data) { this.packets.push(data); }, close() { this.closed = true; }
    });
    sockets.push(socket);
    return socket;
  } };
  const mod = {};
  vm.runInNewContext(relay, {
    Buffer, URL, module: mod,
    require: name => ({ dgram, http: {}, ws: { WebSocketServer: EventEmitter } })[name]
  });
  const wss = mod.exports.attachWsProxy(new EventEmitter(), { registry, canRelay: running });
  return { registry, sockets, wss, connect() {
    const ws = Object.assign(new EventEmitter(), {
      OPEN: 1, readyState: 1, replies: [],
      close(code) { this.code = code; }, send(data) { this.replies.push(data); }
    });
    wss.emit('connection', ws, { socket: {} });
    return ws;
  } };
}

test('sleeping and starting peers cannot trigger a wake or queue data', () => {
  assert.doesNotMatch(relay, /ensureDedicated|beginWake|wakePromise/);
  assert.match(host, /canRelay:.*status\(\)\.state === 'running'/);
  assert.match(host, /stop: async \(\) => \{\s*if \(gameProxy\) gameProxy\.closeAll\(\)/);
  const t = transport(() => false);
  const peer = t.connect();
  peer.emit('message', Buffer.from([1]), true);
  assert.equal(t.sockets.length, 0);
  assert.equal(peer.code, 1013);
});

test('both packet directions check running state, ignore SOCKFS announcements and reject retired peers', () => {
  let running = true;
  const t = transport(() => running);
  const peer = t.connect(), udp = t.sockets[0];
  const msg = Buffer.from([5]);
  peer.emit('message', Buffer.from([255,255,255,255,112,111,114,116,1,2]), true);
  assert.equal(udp.packets.length, 0);
  peer.emit('message', msg, true);
  udp.emit('message', msg);
  assert.deepEqual(udp.packets, [msg]);
  assert.deepEqual(peer.replies, [msg]);
  const other = t.connect();
  running = false;
  peer.emit('message', msg, true);
  t.sockets[1].emit('message', msg);
  assert.equal(t.registry.size, 0);
  assert.equal(other.replies.length, 0);
  running = true;
  peer.emit('message', msg, true);
  udp.emit('message', msg);
  assert.equal(udp.packets.length, 1);
  assert.equal(peer.replies.length, 1);
});

test('lifecycle closes even silent peers before a second match can accept traffic', async () => {
  let clock = 0, starts = 0, alive = false;
  const life = createLifecycle({
    idleTimeoutMs: 10000, keepAlive: false, now: () => clock, isRunning: () => alive,
    start: async () => { alive = true; ++starts; return { map: 'one' }; },
    stop: async () => { t.wss.closeAll(); alive = false; }
  });
  const t = transport(() => life.status().state === 'running');
  await Promise.all([life.wake(), life.wake()]);
  const old = t.connect();
  assert.equal(t.registry.size, 1);
  clock = 10000;
  assert.equal(await life.checkIdle(), true);
  assert.equal(t.registry.size, 0);
  assert.equal(t.sockets[0].closed, true);
  const freshWake = await life.wake();
  assert.equal(freshWake.state, 'running');
  assert.equal(starts, 2);
  const fresh = t.connect(), msg = Buffer.from([5]);
  old.emit('message', msg, true);
  t.sockets[0].emit('message', msg);
  fresh.emit('message', msg, true);
  assert.equal(old.replies.length, 0);
  assert.equal(t.sockets[0].packets.length, 0);
  assert.equal(t.sockets[1].packets.length, 1);
});
