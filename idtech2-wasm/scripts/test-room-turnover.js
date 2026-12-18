#!/usr/bin/env node
'use strict';

// Exercise the actual shared lifecycle and both relay handlers. All clocks,
// sockets, HTTP handlers, session directories and child processes are virtual.
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const turn = () => new Promise(resolve => setImmediate(resolve));

function room(variant, timeout = '5m') {
  const [engine, expansion = ''] = variant.split('-');
  const mode = expansion ? 'campaign' : 'deathmatch';
  let now = 1000, serial = 0, server, handler, exiting, deferred, deferProbe = false;
  const timers = new Map(), children = [], removed = [], datagrams = [];
  const proxy = {};
  const clock = {
    Date: { now: () => now },
    setTimeout(fn, delay) {
      const timer = { fn, due: now + delay };
      timers.set(timer, timer.due);
      return timer;
    },
    clearTimeout(timer) { timers.delete(timer); }
  };
  async function tick(ms) {
    const target = now + ms;
    for (;;) {
      const next = [...timers.keys()].sort((a,b) => a.due - b.due)[0];
      if (!next || next.due > target) break;
      now = next.due;
      timers.delete(next);
      next.fn();
      await turn();
    }
    now = target;
    await turn();
  }
  function spawn(cmd, args, options) {
    if (cmd === 'node') return { kill() {} }; // static server
    const child = Object.assign(new EventEmitter(), {
      pid: 100 + serial, exitCode: null, signalCode: null, workdir: options.cwd,
      stdout: new EventEmitter(), stderr: new EventEmitter(), stdio: [null, null, null, new EventEmitter()],
      args: [...args], map: args[args.indexOf('+map') + 1],
      kill(signal) { child.killed = signal; if (!child.hold) child.exit(); },
      exit() { child.signalCode = child.killed || 'SIGKILL'; child.emit('exit', null, child.signalCode); },
      roster(...slots) {
        const frame = Buffer.alloc(512);
        slots.forEach((label,index) => frame.write(label,index * 32));
        child.stdio[3].emit('data', frame);
      }
    });
    children.push(child);
    queueMicrotask(() => child.roster());
    return child;
  }
  function createSocket() {
    const socket = Object.assign(new EventEmitter(), {
      sent: [], closed: false,
      address: () => ({ port: 1234 }),
      bind(_,host) { socket.host = host; datagrams.push(socket); },
      close() { socket.closed = true; },
      send(data) {
        assert.equal(socket.closed, false, 'no send on a closed datagram socket');
        if (socket.host) { socket.sent.push(data); return; }
        const map = children.at(-1).map;
        let reply;
        if (engine === 'quake') {
          reply = Buffer.from('\x80\0\0\0\x83loopback\0room\0' + map + '\0\0\x10\x03', 'latin1');
          reply.writeUInt16BE(reply.length, 2);
        } else reply = Buffer.from('\xff\xff\xff\xffprint\n\\mapname\\' + map + '\\maxclients\\16\n','latin1');
        const respond = () => socket.emit('message', reply);
        if (deferProbe) { deferred = respond; deferProbe = false; }
        else respond();
      }
    });
    return socket;
  }
  const root = path.resolve(__dirname, '../server');
  const framework = process.env.WASM_FRAMEWORK_DIR || path.resolve(__dirname, '../../../wasm-game-framework');
  function evaluate(file, globals) {
    const module = { exports: {} };
    vm.runInNewContext(fs.readFileSync(file, 'utf8'),
      { ...clock, Buffer, URL, AbortController, module, ...globals }, { filename: file });
    return module.exports;
  }
  const life = evaluate(path.join(framework, 'server/lifecycle.js'), { require(id) {
    if (id === 'node:child_process') return { ChildProcess: class {} };
    if (id === 'node:events') return require(id);
    throw new Error('Unexpected lifecycle dependency ' + id);
  } });
  const relay = evaluate(path.join(root, 'datagram-ws-proxy.js'), { require(id) {
    if (id === 'node:dgram') return { createSocket };
    if (id === 'ws') return { WebSocketServer: EventEmitter };
    throw new Error('Unexpected relay dependency ' + id);
  } });
  const output = { write() {} };
  const processMock = { env: { WASM_GAME_VARIANT: variant, IDLE_TIMEOUT: timeout }, execPath: 'node',
    stdout: output, stderr: output, exit() {}, on(name, fn) { if (name === 'SIGTERM') exiting = fn; } };
  const fakeFs = {
    mkdtempSync() { return '/memory/session-' + (++serial); },
    rmSync(dir) { removed.push(dir); },
    mkdirSync() {}, symlinkSync() {}, copyFileSync() {},
    existsSync(p) { return !p.endsWith('/assets'); }
  };
  evaluate(path.join(root, 'supervisor.js'), { process: processMock, require(id) {
    if (id === 'node:fs') return fakeFs;
    if (id === 'node:path') return path;
    if (id === 'node:crypto') return require(id);
    if (id === 'node:os') return { tmpdir: () => '/memory' };
    if (id === 'node:child_process') return { spawn };
    if (id === 'node:dgram') return { createSocket };
    if (id === 'node:http') return { createServer(fn) {
      handler = fn;
      server = Object.assign(new EventEmitter(), { listen() {}, close() {} });
      return server;
    } };
    if (id.endsWith('/server/lifecycle.js')) return life;
    if (id === './datagram-ws-proxy') return { attachDatagramWebSocketProxy(server, opts) {
      return proxy[opts.path] = relay.attachDatagramWebSocketProxy(server, opts);
    } };
    throw new Error('Unexpected supervisor dependency ' + id);
  } });
  let latestPath = '/ws/' + engine;
  async function request(body) {
    const response = {};
    await handler({ method: body ? 'POST' : 'GET', url: body ? '/wake' : '/status',
      async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(JSON.stringify(body)); }
    }, {
      writeHead(code) { response.code = code; },
      end(data) { response.data = JSON.parse(data); }
    });
    if (response.code === 200) latestPath = response.data.wsPath;
    return response;
  }
  const active = proxy['/ws/'+engine];
  function connect(url = latestPath) {
    const socket = Object.assign(new EventEmitter(), {
      OPEN: 1, readyState: 1, received: [], send(packet) { socket.received.push(packet); },
      // An in-flight message can precede the closing handshake's final event.
      close(code) { socket.code = code; socket.readyState = 2; },
      write() { socket.emit('message', Buffer.from('fixture')); }
    });
    active.webSockets.handleUpgrade = (_request, _socket, _head, accept) => accept(socket);
    server.emit('upgrade', { url }, {}, Buffer.alloc(0));
    return socket;
  }
  return { children, removed, tick, active, connect, datagrams,
    wake: (requested=mode, overrides={}) => request({ engine, variant, expansion, mode: requested, ...overrides }),
    status: async () => (await request()).data,
    defer() { deferProbe = true; }, reply() { assert.ok(deferred); deferred(); }, shutdown() { return exiting(); }
  };
}

for (const game of ['quake','quake2','quake2-xatrix','quake2-rogue']) {
  test(game + ' uses one deadline, cancels on readmission and supports rejoin during stop', async () => {
    const r = room(game);
    assert.equal((await r.status()).state, 'sleeping');
    assert.equal((await r.wake()).code, 200);
    const child = r.children[0];
    child.roster('HVisitor', 'HSpectator', 'B');
    await r.tick(12);
    child.roster('HSpectator', 'B');
    assert.equal((await r.status()).idleSince, null);
    child.roster('B');
    assert.equal((await r.status()).idleSince, 1012);
    await r.tick(299999);
    child.roster('B', 'B');
    assert.equal((await r.status()).idleSince, 1012);
    child.roster('HRejoined', 'B');
    await r.tick(10);
    assert.equal((await r.status()).humans, 1);
    const ws = r.connect();
    ws.write();
    await turn();
    assert.equal(r.datagrams[0].sent.length, 1);
    child.hold = true;
    child.roster('B');
    await r.tick(300000);
    assert.equal((await r.status()).state, 'stopping');
    assert.equal(ws.code, 1012);
    assert.equal(r.active.peerCount(), 0);
    const pending = [r.wake(), r.wake()];
    await turn();
    assert.equal(r.children.length, 1, 'the previous child still owns its room');
    child.exit();
    const joined = await Promise.all(pending);
    assert.ok(joined.every(x => x.code === 200 && x.data.state === 'running'));
    assert.deepEqual(r.removed, [child.workdir]);
    assert.equal(r.children.length, 2);
    const next = r.children[1];
    next.roster('HNext');
    child.roster();
    ws.emit('close');
    assert.deepEqual((await r.status()).players, ['Next']);
  });
}

for (const game of ['quake2-xatrix','quake2-rogue']) {
  test(game + ' concurrent cold campaigns share only the same mode', async () => {
    const r = room(game);
    const results = await Promise.all([r.wake(), r.wake(), r.wake('deathmatch')]);
    assert.deepEqual(results.map(x => x.code), [200,200,409]);
    assert.equal(results[0].data.mode, 'campaign');
    assert.equal(r.children.length, 1);
    r.children[0].roster('HVisitor');
    assert.equal((await r.wake('deathmatch')).code,409);
    r.children[0].roster();
    const change = await r.wake('deathmatch');
    assert.equal(change.code, 200);
    assert.equal(change.data.mode, 'deathmatch');
    assert.equal(r.children.length, 2);
  });
  test(game + ' retains the first mode requested while a previous room is stopping', async () => {
    const r = room(game, '0');
    await r.wake('deathmatch');
    const child = r.children[0];
    child.hold = true;
    child.roster('HVisitor');
    child.roster();
    await r.tick(0);
    const pending = [r.wake(),r.wake(),r.wake('deathmatch')];
    await turn();
    child.exit();
    const result = await Promise.all(pending);
    assert.deepEqual(result.map(x => x.code), [200,200,409]);
    assert.equal(result[0].data.mode, 'campaign');
    assert.equal(r.children.length, 2);
  });
}

test('Quake selects distinct native profiles with explicit skill and keeps the eight-bot cap', async () => {
  const profiles = ['Vincent', 'Bishop', 'Nomad', 'Hudson', 'Lore', 'Servo', 'Gort', 'Kryten'];
  for (const [bots, count] of [[0, 0], [undefined, 2], [3, 3], ['8', 8], [9, 8]]) {
    const r = room('quake');
    const result = await r.wake('deathmatch', { bots });
    assert.equal(result.code, 200);
    const args = r.children[0].args;
    const tail = args.slice(args.indexOf('+map') + 2);
    assert.deepEqual(tail, profiles.slice(0, count).flatMap(name => ['+addbot', name, '2']));
    assert.equal(result.data.bots, 0, 'a requested profile is not an admitted native bot');
    r.children[0].roster(...profiles.slice(0, count).map(() => 'B'));
    assert.equal((await r.status()).bots, count);
  }
});

test('a delayed wake reply cannot describe a replacement room as its own', async () => {
  const r = room('quake2-xatrix');
  await r.wake();
  await r.tick(1001);
  r.defer();
  const request = r.wake();
  await turn();
  r.children[0].exit();
  await turn();
  assert.equal((await r.wake('deathmatch')).code, 200);
  r.reply();
  assert.equal((await request).code, 409);
});

test('an idle relay never attaches to a later explicit wake', async () => {
  const r = room('quake2');
  const ws = r.connect();
  assert.equal(r.children.length, 0);
  await r.wake();
  ws.write();
  await turn();
  assert.equal(r.active.peerCount(), 0);
  assert.equal(r.datagrams.flatMap(socket => socket.sent).length, 0);
});

test('late relay data cannot cross a shutdown or a reused peer identity', async () => {
  const r = room('quake','0');
  await r.wake();
  const child = r.children[0];
  const ws = r.connect();
  ws.write();
  await turn();
  const udp = r.datagrams[0];
  assert.equal(udp.sent.length, 1);
  child.roster('HVisitor');
  child.roster();
  await r.tick(0);
  assert.equal((await r.status()).state, 'sleeping');
  await r.wake();
  const next = r.connect();
  next.write();
  await turn();
  assert.equal(udp.host, r.datagrams[1].host);
  const before = r.active.stats();
  ws.write();
  udp.emit('message', Buffer.from('late'));
  ws.emit('close');
  assert.deepEqual(r.active.stats(), before);
  assert.equal(r.datagrams[1].sent.length,1);
});

test('relay errors immediately release a pending queue before socket close completes', async () => {
  const r = room('quake2');
  await r.wake();
  const ws = r.connect();
  ws.write();
  const udp = r.datagrams[0];
  udp.emit('error', new Error('fixture'));
  await turn();
  assert.equal(ws.code, 1011);
  assert.equal(udp.sent.length, 0);
  assert.ok(udp.closed);
  assert.equal(r.active.peerCount(), 0);
});

test('queue overflow cannot send retained packets into a closing session', async () => {
  const r = room('quake2');
  await r.wake();
  const ws = r.connect();
  for (let i=0;i<257;i++) ws.write();
  await turn();
  assert.equal(ws.code,1009);
  assert.equal(r.datagrams[0].sent.length, 0);
  assert.equal(r.active.peerCount(),0);
});

test('an explicit wake cannot start another room after shutdown begins', async () => {
  const r = room('quake');
  await r.wake();
  const first = r.children[0];
  first.hold = true;
  const stopped = r.shutdown();
  const pending = r.wake();
  await turn();
  first.exit();
  await stopped;
  assert.equal((await pending).code, 503);
  assert.equal(r.children.length,1);
});

test('a failed launch releases its reservation for a later Play', async () => {
  const r = room('quake2-rogue');
  r.defer();
  const initial = r.wake();
  await turn();
  r.children[0].exit();
  r.reply();
  const failure = await initial;
  assert.equal(failure.code, 500);
  assert.deepEqual(r.removed, [r.children[0].workdir]);
  const retry = await r.wake('deathmatch');
  assert.equal(retry.code, 200);
  assert.equal(retry.data.mode, 'deathmatch');
  assert.equal(r.children.length, 2);
});

test('shutdown during a mode switch prevents the queued launch', async () => {
  const r = room('quake2-rogue');
  await r.wake();
  const first = r.children[0];
  first.hold = true;
  const pending = r.wake('deathmatch');
  await turn();
  const stopped = r.shutdown();
  first.exit();
  await stopped;
  assert.equal((await pending).code, 503);
  assert.equal(r.children.length, 1);
});

test('simultaneous rejoin checks the locked variant before sharing readiness', async () => {
  const r = room('quake2-xatrix');
  r.defer();
  const first = r.wake();
  await turn();
  const other = await r.wake('campaign', { variant: 'quake2-rogue' });
  assert.equal(other.code, 409);
  r.reply();
  assert.equal((await first).code, 200);
  assert.equal(r.children.length, 1);
});

test('stale socket close does not release an identity reused by another client', async () => {
  const r = room('quake2');
  await r.wake();
  const old = r.connect();
  old.emit('error', new Error('fixture'));
  const next = r.connect();
  old.emit('close');
  const extra = r.connect();
  next.write();
  extra.write();
  await turn();
  const [first, second, third] = r.datagrams;
  assert.ok(first.closed);
  assert.equal(first.host, second.host);
  assert.notEqual(second.host, third.host);
  assert.equal(r.active.peerCount(), 2);
  assert.equal(second.sent.length, 1);
  assert.equal(third.sent.length, 1);
});

for (const game of ['quake', 'quake2', 'quake2-xatrix', 'quake2-rogue']) {
  test(game + ' delayed loader cannot join a restarted room with the same map and clock', async () => {
    const prior = room(game);
    const original = (await prior.wake()).data;
    await prior.shutdown();
    const r = room(game);
    const replacement = (await r.wake()).data;
    assert.equal(original.startedAt, replacement.startedAt);
    assert.equal(original.map, replacement.map);
    const stale = r.connect(original.wsPath);
    stale.write();
    await turn();
    assert.equal(stale.code, 1013);
    assert.equal(r.active.peerCount(), 0);
    assert.equal(r.datagrams.length, 0);
    const fresh = r.connect(replacement.wsPath);
    fresh.write();
    await turn();
    assert.equal(r.datagrams[0].sent.length, 1);
    assert.equal(r.children.length, 1);
  });

  test(game + ' clients can share one room across map changes and reconnect', async () => {
    const r = room(game);
    const first = (await r.wake()).data;
    const second = (await r.wake()).data;
    r.children[0].roster('HOne', 'HTwo');
    r.children[0].map += 'next';
    await r.tick(1001);
    const status = await r.status();
    assert.equal(status.map, r.children[0].map);
    assert.equal(first.wsPath, second.wsPath);
    assert.equal(first.wsPath, status.wsPath);
    const one = r.connect(first.wsPath), two = r.connect(status.wsPath);
    one.write();
    two.write();
    await turn();
    assert.equal(r.active.peerCount(), 2);
    assert.equal(r.children.length, 1);
    one.emit('close');
    const again = r.connect(second.wsPath);
    again.write();
    await turn();
    assert.equal(r.active.peerCount(), 2);
    assert.deepEqual(r.datagrams.map(d => d.sent.length), [1, 1, 1]);
  });

  test(game + ' a delayed launch across idle sleep needs a fresh room address', async () => {
    const r = room(game);
    const before = (await r.wake()).data;
    await r.tick(300000);
    const asleep = await r.status();
    assert.equal(asleep.state, 'sleeping');
    const after = (await r.wake()).data;
    for (const path of [before.wsPath, asleep.wsPath, after.wsPath + '&room=duplicate']) {
      const rejected = r.connect(path);
      rejected.write();
      assert.equal(rejected.code, 1013);
    }
    assert.equal(r.active.peerCount(), 0);
    assert.equal(r.datagrams.length, 0);
    const fresh = r.connect(after.wsPath);
    fresh.write();
    await turn();
    assert.equal(r.datagrams[0].sent.length, 1);
  });
}

for (const game of ['quake2-xatrix', 'quake2-rogue']) {
  for (const mode of ['campaign', 'deathmatch']) {
    test(game + ' a delayed ' + mode + ' loader cannot attach after a mode switch', async () => {
      const r = room(game);
      const chosen = (await r.wake(mode)).data;
      const other = (await r.wake(mode === 'campaign' ? 'deathmatch' : 'campaign')).data;
      const late = r.connect(chosen.wsPath);
      late.write();
      await turn();
      assert.equal(late.code, 1013);
      assert.equal(r.datagrams.length, 0);
      assert.equal((await r.status()).mode, other.mode);
      const fresh = r.connect(other.wsPath);
      fresh.write();
      await turn();
      assert.equal(r.datagrams[0].sent.length, 1);
      assert.equal(r.children.length, 2);
    });
  }
}

for (const [game, prefix, count, first] of [
  ['quake', 'dm', 6, 2], ['quake2', 'q2dm', 8, 1],
  ['quake2-xatrix', 'xdm', 7, 1], ['quake2-rogue', 'rdm', 14, 1]
]) {
  test(game + ' rotates only cold starts and shares the launch map across rejoin', async () => {
    const r = room(game);
    for (let index = 0; index <= count; index++) {
      const name = prefix + ((index + first - 1) % count + 1);
      const pending = await Promise.all([r.wake('deathmatch', { rotateMaps: true, selectedMap: 'other' }),
        r.wake('deathmatch', { rotateMaps: true })]);
      assert.deepEqual(pending.map(response => response.code), [200, 200]);
      assert.equal(r.children.length, index + 1);
      const child = r.children.at(-1);
      assert.equal(child.map, name);
      assert.equal(pending[0].data.launchMap, name);
      assert.equal(pending[1].data.map, name);
      child.roster('HPlayer');
      child.map = 'native-change';
      await r.tick(1001);
      const join = await r.wake('deathmatch');
      assert.equal(join.data.map, 'native-change');
      assert.equal(join.data.launchMap, name);
      assert.equal(join.data.wsPath, pending[0].data.wsPath);
      assert.equal(r.children.length, index + 1);
      child.roster();
      await r.tick(300000);
      assert.equal((await r.status()).state, 'sleeping');
    }
  });

  test(game + ' failed alternate map falls back to the original on the next Play', async () => {
    const r = room(game);
    const original = (await r.wake('deathmatch', { rotateMaps: true })).data;
    await r.tick(300000);
    r.defer();
    const retry = r.wake('deathmatch', { rotateMaps: true });
    await turn();
    const alternate = r.children.at(-1);
    assert.notEqual(alternate.map, original.launchMap);
    alternate.exit();
    r.reply();
    assert.equal((await retry).code, 500);
    assert.equal(r.children.length, 2);
    const next = await r.wake('deathmatch', { rotateMaps: true });
    assert.equal(next.code, 200);
    assert.equal(next.data.launchMap, original.launchMap);
    assert.equal(r.children.length, 3);
  });
}

for (const [game, first, prefix] of [['quake2-xatrix', 'xswamp', 'xdm'], ['quake2-rogue', 'rmine1', 'rdm']]) {
  test(game + ' co-op always starts at its authored map and never consumes a deathmatch turn', async () => {
    const r = room(game);
    for (let round = 1; round <= 3; round++) {
      for (const mode of ['campaign', 'deathmatch']) {
        const response = await r.wake(mode, { bots: 8, rotateMaps: true });
        assert.equal(response.code, 200);
        assert.equal(response.data.map, mode === 'campaign' ? first : prefix + round);
        assert.ok(!r.children.at(-1).args.includes('spb'));
      }
    }
  });
}

for (const [game, prefix, count, first] of [
  ['quake', 'dm', 6, 2], ['quake2', 'q2dm', 8, 1],
  ['quake2-xatrix', 'xdm', 7, 1], ['quake2-rogue', 'rdm', 14, 1]
]) {
  test(game + ' default and named levels never consume the opt-in rotation', async () => {
    const r = room(game);
    const cold = async (options, expected) => {
      const response = await r.wake('deathmatch', options);
      assert.equal(response.code, 200);
      assert.equal(response.data.launchMap, expected);
      assert.equal(r.children.at(-1).map, expected);
      await r.tick(300000);
    };
    const stock = prefix + first;
    await cold({}, stock);
    await cold({ rotateMaps: true }, stock);
    await cold({}, stock);
    for (const map of ['other', 'dm7x', {}, null, [], 6, '', prefix + (count + 1)]) {
      await cold({ map, rotateMaps: true }, stock);
    }
    for (let index = 1; index <= count; index++) {
      const map = prefix + index;
      await cold({ map, rotateMaps: true }, map);
    }
    await cold({ rotateMaps: 'true' }, stock);
    await cold({ rotateMaps: true }, prefix + (first + 1));
    await cold({}, stock);
  });

  test(game + ' a named start never replaces a current game', async () => {
    const r = room(game);
    const name = prefix + count;
    const [firstWake, other] = await Promise.all([
      r.wake('deathmatch', { map: name }), r.wake('deathmatch', { map: prefix + first })
    ]);
    assert.equal(firstWake.code, 200);
    assert.equal(other.code, 409);
    const child = r.children[0];
    child.roster('HFirst');
    const rejoin = await r.wake('deathmatch', { map: prefix + first });
    assert.equal(rejoin.data.wsPath, firstWake.data.wsPath);
    assert.equal(rejoin.data.launchMap, name);
    assert.equal(r.children.length, 1);
    child.roster();
    assert.equal((await r.wake('deathmatch', { rotateMaps: true })).data.launchMap, name);
    await r.tick(300000);
    assert.equal((await r.wake('deathmatch', { rotateMaps: true })).data.launchMap, prefix + first);
  });
}
