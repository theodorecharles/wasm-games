'use strict';

const assert = require('node:assert/strict');
const { EventEmitter, once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

// Exercise the real dedicated-process callbacks without launching game servers
// or depending on an installed /opt container, map files, ports, or timers.
function fixture(game, spawnError) {
  const source = fs.readFileSync(path.resolve(__dirname, '../games', game, 'server/supervisor.js'), 'utf8');
  const start = source.indexOf(game === 'quake3' ? 'function parseOutput(' : 'function makeOmniBotHooks(');
  const end = source.indexOf('const lifecycle', start);
  assert.ok(start > 0 && end > start);
  const signals = [];
  const child = Object.assign(new EventEmitter(), {
    exitCode: null, signalCode: null,
    stdout: new EventEmitter(), stderr: new EventEmitter(),
    kill(signal) {
      signals.push(signal);
      child.signalCode = signal;
      child.emit('exit', null, signal);
    }
  });
  const sleeps = [];
  const env = {
    once, path, signals, sleeps, child, gameProxy: null,
    clients: new Set(), botClients: new Set(),
    process: { env: {}, stdout: { write() {} }, stderr: { write() {} } },
    lifecycle: {
      observeHumans() {}, status: () => ({state: 'running'}),
      async sleep(reason) { sleeps.push(reason); }
    },
    emptyRoster: { humans: 0, bots: 0 }, arenaRoster: { humans: 2, bots: 6 },
    RUNTIME_ROOT: '/', RUNTIME_HOME: '/', NATIVE_ROOT: '/', OMNIBOT_PATH: '/',
    MAX_CLIENTS: 9, PLAYER_TARGET: 8, GAME_PORT: 27960, RCON_PASSWORD: '',
    arena: { chooseStartMap: value => value, applyFill: async () => {} },
    gameMode: {}, requireOwnerData() {}, prepareRuntime() {}, requireOmniBotFramework() {}, pipeOutput() {},
    spawn() {
      queueMicrotask(() => spawnError ? child.emit('error', spawnError) : child.emit('spawn'));
      return child;
    },
    clearTimeout, setTimeout, clearInterval,
    setInterval() { throw new Error('late poll started after exit'); }
  };
  vm.runInNewContext(source.slice(start, end), env);
  return env;
}

for (const game of ['quake3', 'rtcw']) {
  test(game + ' treats an already signalled process as stopped', async () => {
    const f = fixture(game);
    const handle = await f.startDedicated({map: 'test'});
    f.child.signalCode = 'SIGKILL';
    f.child.emit('exit', null, 'SIGKILL');
    assert.deepEqual(f.sleeps, ['dedicated process exited']);
    await assert.rejects(f.waitUntilReady(handle), /SIGKILL/);
    await f.stopDedicated(handle);
    assert.deepEqual(f.signals, [], 'no second kill or wait for an already delivered exit');
    assert.equal(f.child.listenerCount('exit'), 0);
    if (game === 'rtcw') assert.equal(f.arenaRoster.bots, 0);
    else {
      f.child.stdout.emit('data', 'WASM_HUMAN_JOINED: 1\n');
      assert.equal(f.clients.size, 0);
    }
  });

  test(game + ' cancels startup and stops a healthy process once', async () => {
    const f = fixture(game);
    const cancelled = AbortSignal.abort(new Error('cancelled'));
    await assert.rejects(f.startDedicated({map: 'test'}, cancelled), /cancelled/);
    const handle = await f.startDedicated({map: 'test'});
    await assert.rejects(f.waitUntilReady(handle, cancelled), /cancelled/);
    await f.stopDedicated(handle);
    await f.stopDedicated(handle);
    assert.deepEqual(f.signals, ['SIGTERM']);
    assert.deepEqual(f.sleeps, [], 'shutdown must not queue another lifecycle stop');
  });

  test(game + ' reports a failed spawn without waiting for a nonexistent exit event', async () => {
    const f = fixture(game, new Error('spawn failed'));
    await assert.rejects(f.startDedicated({ map: 'test' }), /spawn failed/);
    assert.deepEqual(f.signals, []);
  });
}

test('RTCW drops the previous map roster when an in-flight poll settles after exit', async () => {
  const f = fixture('rtcw');
  const handle = await f.startDedicated({map: 'test'});
  let respond;
  f.queryStatus = () => new Promise(resolve => { respond = resolve; });
  const poll = f.reconcileOmniBot(handle);
  await f.stopDedicated(handle);
  respond({ humans: 1, bots: 7 });
  await poll;
  assert.equal(f.arenaRoster, f.emptyRoster);
  assert.equal(handle.statusTimer, null);
});

test('RTCW requires explicit Join and isolates sleeping matches from old relay traffic', async () => {
  const dir = path.resolve(__dirname, '../games/rtcw/server');
  const udp = [];
  const http = new EventEmitter();
  let state = 'sleeping';
  let wakes = 0;
  let duringUpgrade;
  const dgram = {
    createSocket() {
      const socket = Object.assign(new EventEmitter(), {
        sent: [], closed: 0,
        bind() {},
        send(packet) { this.sent.push(packet.toString()); },
        close() { this.closed++; }
      });
      udp.push(socket);
      return socket;
    }
  };
  class WebSocketServer extends EventEmitter {
    handleUpgrade(request, socket, head, done) {
      duringUpgrade?.();
      done(socket);
    }
  }
  // Exercise the real proxy, HTTP callback and supervisor wiring using only
  // in-memory streams. Nothing listens on a port or starts a game process.
  const env = {
    URL, Buffer, module: {}, GAME_PORT: 27960,
    process: { stdout: { write() {} } },
    require(name) {
      if (name === 'node:dgram') return dgram;
      assert.equal(name, 'ws');
      return { WebSocketServer };
    },
    lifecycle: {
      status: () => ({ state }),
      wake: async () => { wakes++; state = 'running'; }
    },
    publicStatus: () => ({ state }),
    http: { createServer(fn) { http.request = fn; return http; } },
    passwordGate: { handle: () => false, authenticated: () => true, require: () => true },
    passwordProtectedPath: () => true, rejectWebSocket() {},
    json(response, code, body) { return { code, body }; }
  };
  vm.runInNewContext(fs.readFileSync(path.join(dir, 'ws-proxy.js'), 'utf8'), env);
  env.attachWebSocketUdpProxy = env.module.exports.attachWebSocketUdpProxy;
  const supervisor = fs.readFileSync(path.join(dir, 'supervisor.js'), 'utf8');
  const start = supervisor.indexOf('const server = http.createServer(');
  const end = supervisor.indexOf('let shuttingDown', start);
  assert.ok(start > 0 && end > start);
  vm.runInNewContext(supervisor.slice(start, end), env);
  const request = (method, url) => http.request(Object.assign([], { method, url }), {});
  const connect = () => {
    const socket = Object.assign(new EventEmitter(), {
      readyState: 1, OPEN: 1, sent: [],
      destroy() { this.destroyed = true; },
      close(code) { this.closed = code; },
      send(packet) { this.sent.push(packet.toString()); }
    });
    http.emit('upgrade', { url: '/ws' }, socket, Buffer.alloc(0));
    return socket;
  };

  assert.equal((await request('GET', '/status')).body.state, 'sleeping');
  assert.equal((await request('GET', '/wake')).code, 405);
  for (state of ['sleeping', 'starting', 'stopping', 'failed']) {
    const peer = connect();
    peer.emit('message', Buffer.from('late datagram'));
    assert.equal(wakes, 0, 'a game datagram initiated a wake');
    assert.equal(peer.destroyed, true);
  }
  assert.equal(udp.length, 0);
  assert.equal(wakes, 0);
  assert.equal((await request('POST', '/wake')).body.state, 'running');
  duringUpgrade = () => { state = 'stopping'; };
  assert.equal(connect().closed, 1013, 'match stopped during upgrade');
  assert.equal(udp.length, 0);
  duringUpgrade = null;
  state = 'running';
  const a = connect(), b = connect();
  a.emit('message', Buffer.from('ffffffff706f72746d38', 'hex'));
  assert.deepEqual(udp[0].sent, [], 'ignore the Emscripten port announcement');
  a.emit('message', Buffer.from('first'));
  udp[0].emit('message', Buffer.from('reply'));
  assert.deepEqual(udp[0].sent, ['first']);
  assert.deepEqual(a.sent, ['reply']);
  state = 'stopping';
  a.emit('message', Buffer.from('stale client packet'));
  udp[1].emit('message', Buffer.from('stale server packet'));
  assert.equal(a.closed, 1012);
  assert.equal(b.closed, 1012);
  assert.deepEqual(b.sent, []);
  assert.equal(env.gameProxy.peerCount(), 0);
  state = 'sleeping';
  assert.equal(wakes, 1);
  await request('POST', '/wake');
  const fresh = connect();
  a.emit('message', Buffer.from('previous match'));
  fresh.emit('message', Buffer.from('new match'));
  assert.deepEqual(udp[0].sent, ['first']);
  assert.deepEqual(udp[2].sent, ['new match']);
  assert.equal(wakes, 2);
  env.gameProxy.closeAll();
  fresh.emit('close');
  assert.equal(env.gameProxy.peerCount(), 0);
  assert.deepEqual(udp.map(socket => socket.closed), [1, 1, 1]);
});
