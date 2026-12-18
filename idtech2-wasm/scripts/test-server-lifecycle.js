#!/usr/bin/env node
'use strict';

// Exercise the real supervisor callbacks without listening on a port, starting
// a game or touching owner data. test-managed-server.mjs covers native replies.
const assert = require('node:assert/strict');
const { execFileSync, spawnSync } = require('node:child_process');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

function fixture(variant) {
  const removed = [];
  const proxies = [];
  const observations = [];
  const state = { state: 'sleeping', humans: 0 };
  const lifecycle = {
    status() { return state; },
    wake(request) { return request; },
    observeHumans(count) { observations.push(count); state.humans = count; },
    sleep() { state.state = 'sleeping'; state.humans = 0; return Promise.resolve(); }
  };
  const output = { write() {} };
  const sandbox = {
    process: { env: { WASM_GAME_VARIANT: variant }, stdout: output, stderr: output, on() {} },
    Buffer, URL, setTimeout, clearTimeout, clock: 1000, calls: 0,
    Date: { now: () => sandbox.clock },
    require(id) {
      if (id === 'node:fs') return { rmSync(dir) { removed.push(dir); } };
      if (id === 'node:http') return { createServer: handler => {
        sandbox.handler = handler;
        return { listen() {} };
      } };
      if (id === 'node:child_process') return { spawn: () => ({}) };
      if (id === './datagram-ws-proxy') return { attachDatagramWebSocketProxy(server, options) {
        proxies.push(options);
        return { closeAll() {}, peerCount: () => 7, stats: () => ({}) };
      } };
      if (id.endsWith('/server/lifecycle.js')) return {
        environmentOptions: () => ({}), IdleServiceSupervisor: class {
          constructor() { return lifecycle; }
        }
      };
      if (id === 'node:dgram') return { createSocket: () => {
        const socket = new EventEmitter();
        socket.close = () => {};
        socket.send = (data, port, host) => {
          assert.equal(host, '127.0.0.1');
          assert.equal(port, variant === 'quake' ? 26000 : 27910);
          assert.ok(data.length > 5);
          sandbox.calls++;
          if (sandbox.holdReply) sandbox.release = () => socket.emit('message', sandbox.reply);
          else socket.emit('message', sandbox.reply);
        };
        return socket;
      } };
      if (['node:os', 'node:path', 'node:crypto'].includes(id)) return require(id);
      throw new Error('Unexpected dependency ' + id);
    }
  };
  const script = path.resolve(__dirname, '../server/supervisor.js');
  vm.runInNewContext(fs.readFileSync(script, 'utf8'), sandbox, { filename: script });
  return { sandbox, removed, state, observations, proxies };
}

function capture(sandbox, engine, workdir = 'session') {
  const child = Object.assign(new EventEmitter(), {
    stdout: new EventEmitter(), stderr: new EventEmitter(), stdio: [null, null, null, new EventEmitter()]
  });
  return sandbox.captureProcess(child, 'fixture', { engine, workdir });
}

function nativeFrames(engine) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'idtech2-test-'));
  try {
    const bin = path.join(dir, 'slots');
    execFileSync('cc', ['-std=c11', '-Wall', '-Wextra', '-Werror',
      ...(engine === 'quake' ? ['-DIDTECH2_NETQUAKE'] : []),
      path.join(__dirname, 'test-native-roster.c'), '-o', bin]);
    const result = spawnSync(bin, [], {
      env: { IDTECH2_ROSTER_FD: '3' }, stdio: ['ignore', 'pipe', 'pipe', 'pipe']
    });
    assert.equal(result.status, 0, result.stderr?.toString());
    assert.equal(result.output[3].length, 7 * 512);
    return result.output[3];
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test('native rosters count admitted slots and live bots independently of relays', () => {
  for (const engine of ['quake', 'quake2']) {
    const { sandbox, state, observations, proxies } = fixture(engine);
    const status = () => sandbox.publicStatus();
    assert.equal(status().bots, 0);
    assert.equal(status().peers, 7);
    assert.ok(proxies.every(options => !options.onPeers));
    const handle = capture(sandbox, engine);
    const send = bytes => handle.child.stdio[3].emit('data', bytes);
    const frames = nativeFrames(engine);
    state.state = 'starting';
    handle.child.stdout.emit('data', 'Visitor entered the game\n');
    send(frames.subarray(0, 511));
    assert.equal(handle.roster, null);
    send(frames.subarray(511, 1024));
    assert.equal(handle.roster.bots, 1);
    assert.equal(status().bots, 0);
    state.state = 'running';
    assert.equal(status().humans, 0);
    assert.equal(status().bots, 1);
    send(frames.subarray(1024, 1536));
    assert.deepEqual(Array.from(status().players), ['BrowserBot1', 'FrikBot', 'FrikBot']);
    assert.equal(status().humans, 3);
    send(frames.subarray(1536, 2048));
    assert.deepEqual(Array.from(status().players), ['BrowserBot1', 'FrikBot', 'Renamed']);
    send(frames.subarray(2048, 2560));
    assert.equal(status().humans, 1);
    send(frames.subarray(2560, 3072));
    assert.equal(status().humans, 0);
    assert.equal(status().bots, 1);
    send(frames.subarray(3072));
    assert.equal(status().bots, 0);
    assert.deepEqual(observations, [3, 1, 0]);
  }
});

test('stale native data, stream closure and process exit cannot evict a successor', async () => {
  const { sandbox, observations, state } = fixture('quake2-xatrix');
  state.state = 'running';
  const old = capture(sandbox, 'quake2', 'old');
  const current = capture(sandbox, 'quake2', 'current');
  const frame = Buffer.alloc(512);
  frame.write('HVisitor');
  current.child.stdio[3].emit('data', frame);
  old.child.stdio[3].emit('data', Buffer.alloc(512));
  old.child.stdio[3].emit('end');
  old.child.emit('exit', 0);
  assert.equal(state.state, 'running');
  assert.deepEqual(observations, [1]);
  assert.deepEqual(Array.from(sandbox.publicStatus().players), ['Visitor']);
  current.child.stdio[3].emit('error', new Error('broken pipe'));
  assert.equal(state.state, 'sleeping');
  assert.equal(sandbox.publicStatus().players.length, 0);
  current.child.stdio[3].emit('data', frame);
  assert.deepEqual(observations, [1]);
});

test('readiness requires a valid native roster and a matching map from the current launch', async () => {
  const { sandbox, state } = fixture('quake2-rogue');
  state.state = 'starting';
  sandbox.reply = Buffer.from('\xff\xff\xff\xffprint\n\\mapname\\rdm1\\maxclients\\16\n', 'latin1');
  const malformed = capture(sandbox, 'quake2');
  malformed.child.stdio[3].emit('data', Buffer.alloc(512, 255));
  await assert.rejects(sandbox.waitUntilReady(malformed), /native slots/);
  const current = capture(sandbox, 'quake2');
  current.child.stdio[3].emit('data', Buffer.alloc(512));
  const pending = sandbox.waitUntilReady(current);
  const next = capture(sandbox, 'quake2');
  await assert.rejects(pending, /superseded/);
  next.child.stdio[3].emit('data', Buffer.alloc(512));
  await sandbox.waitUntilReady(next);
});

test('native launch options preserve zero bot requests and reserve a private pipe', () => {
  const { sandbox } = fixture('quake');
  for (const [value, expected] of [[0, 0], ['0', 0], [undefined, 2], [null, 2],
    ['invalid', 2], [1.5, 2], [3, 3], [-1, 0], [12, 8]]) {
    assert.equal(sandbox.botCount(value), expected);
  }
  for (const options of [sandbox.nativeProcessOptions('dir'), sandbox.quake2ProcessOptions('dir')]) {
    assert.equal(options.env.IDTECH2_ROSTER_FD, '3');
    assert.equal(options.stdio[3], 'pipe');
  }
});

test('a first relay packet cannot wake or switch a room', async () => {
  for (const engine of ['quake', 'quake2']) {
    const { sandbox, state, proxies } = fixture(engine);
    for (const proxy of proxies) await assert.rejects(proxy.ensureDedicated(), /Use Play/);
    state.state = 'starting';
    const handle = capture(sandbox, engine);
    handle.child.stdio[3].emit('data', Buffer.alloc(512));
    for (const proxy of proxies) await assert.rejects(proxy.ensureDedicated(), /Use Play/);
    state.state = 'running';
    for (const proxy of proxies) {
      if (proxy.path === '/ws/' + engine) await proxy.ensureDedicated();
      else await assert.rejects(proxy.ensureDedicated(), /Use Play/);
    }
    assert.equal(state.state, 'running');
    assert.equal(state.humans, 0);
  }
});

test('stop handles a child already terminated by a signal', async () => {
  const { sandbox, removed } = fixture('quake');
  const child = Object.assign(new EventEmitter(), {
    stdout: new EventEmitter(), stderr: new EventEmitter(), exitCode: null, signalCode: 'SIGKILL',
    kill() { assert.fail('already exited'); }
  });
  const handle = sandbox.captureProcess(child, 'test', { engine: 'quake', workdir: 'session' });
  await assert.rejects(sandbox.waitUntilReady(handle), /exited before loading/);
  await sandbox.stopGame(handle);
  assert.deepEqual(removed, ['session']);
});

test('startup failure cleans up even if stop is skipped', async () => {
  const { sandbox, removed } = fixture('quake2');
  const child = Object.assign(new EventEmitter(), {
    stdout: new EventEmitter(), stderr: new EventEmitter(), exitCode: null, signalCode: null
  });
  const handle = sandbox.captureProcess(child, 'test', { engine: 'quake2', workdir: 'session' });
  child.emit('error', new Error('spawn failed'));
  await assert.rejects(sandbox.waitUntilReady(handle), /spawn failed/);
  await sandbox.stopGame(handle);
  child.emit('exit', null, 'SIGKILL');
  assert.deepEqual(removed, ['session']);
  const second = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter() });
  sandbox.captureProcess(second, 'test', { engine: 'quake2', workdir: 'second' });
  second.emit('exit', null, 'SIGKILL');
  assert.deepEqual(removed, ['session', 'second']);
});

test('variant locks and mode-specific maps override untrusted map metadata', async () => {
  for (const [variant, single, multi] of [
    ['quake', 'dm2', 'dm2'], ['quake2', 'q2dm1', 'q2dm1'],
    ['quake2-xatrix', 'xswamp', 'xdm1'], ['quake2-rogue', 'rmine1', 'rdm1']
  ]) {
    const { sandbox, state } = fixture(variant);
    const [engine, expansion = ''] = variant.split('-');
    if (expansion) {
      const file = path.resolve(__dirname, '../games', variant, 'game.json');
      assert.equal(JSON.parse(fs.readFileSync(file, 'utf8')).startMap, single);
    }
    for (const [mode, expected] of [['campaign', single], ['deathmatch', multi]]) {
      const request = await sandbox.ensureEngine(engine, { expansion, mode, map: 'other', selectedMap: 'other' });
      assert.equal(request.selectedMap, expected);
    }
    await assert.rejects(sandbox.ensureEngine(engine === 'quake' ? 'quake2' : 'quake', {}), /locked/);
    if (expansion) {
      Object.assign(state, { state: 'running', humans: 1 });
      await assert.rejects(sandbox.ensureEngine(engine, { expansion, mode: 'campaign' }), /Players/);
      assert.equal(state.state, 'running');
    }
  }
});

test('map readiness requires a matching live reply for each engine', async () => {
  for (const [game, map] of [['quake', 'dm2'], ['quake2', 'q2dm1']]) {
    const { sandbox } = fixture(game);
    if (game === 'quake') {
      sandbox.reply = Buffer.from('\x80\0\0\0\x83127.0.0.1:26000\0server\0dm2\0\0\x10\x03', 'latin1');
      sandbox.reply.writeUInt16BE(sandbox.reply.length, 2);
    } else {
      sandbox.reply = Buffer.from('\xff\xff\xff\xffprint\n\\mapname\\q2dm1\\maxclients\\16\n', 'latin1');
    }
    assert.equal(await sandbox.probeNativeMap(game, map), true);
    assert.equal(await sandbox.probeNativeMap(game, 'other'), false);
    sandbox.reply = Buffer.from('server initialization');
    assert.equal(await sandbox.probeNativeMap(game, map), false);
  }
});

function nativeMapReply(engine, name) {
  if (engine === 'quake') {
    const reply = Buffer.from('\x80\0\0\0\x83loopback\0room\0' + name + '\0\0\x10\x03', 'latin1');
    reply.writeUInt16BE(reply.length, 2);
    return reply;
  }
  return Buffer.from('\xff\xff\xff\xffprint\n\\mapname\\' + name + '\\maxclients\\16\n', 'latin1');
}

async function readRoute(sandbox, url = '/status', body) {
  let code, result;
  const request = { method: body ? 'POST' : 'GET', url,
    async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(JSON.stringify(body)); } };
  await sandbox.handler(request, {
    writeHead(status) { code = status; },
    end(data) { result = JSON.parse(data); }
  });
  assert.equal(code, 200);
  return result;
}

for (const [variant, launch] of [
  ['quake', 'dm2'], ['quake2', 'q2dm1'], ['quake2-xatrix', 'xswamp'], ['quake2-rogue', 'rmine1']
]) {
  test('level transition preserves room identity in ' + variant, async () => {
    const { sandbox, state } = fixture(variant);
    const [engine, expansion = ''] = variant.split('-');
    const mode = expansion ? 'campaign' : 'deathmatch';
    const request = await sandbox.ensureEngine(engine, { variant, expansion, mode });
    assert.equal(request.selectedMap, launch);
    sandbox.request = request;
    vm.runInNewContext('activeMap = request.selectedMap; activeMode = request.mode;', sandbox);
    const handle = capture(sandbox, engine);
    state.state = 'running';
    const roster = Buffer.alloc(512);
    roster.write('HVisitor');
    handle.child.stdio[3].emit('data', roster);
    sandbox.reply = nativeMapReply(engine, launch);
    assert.equal((await readRoute(sandbox)).map, launch);
    sandbox.reply = nativeMapReply(engine, 'fixture2');
    sandbox.clock += 1001;
    const [status, config] = await Promise.all([readRoute(sandbox), readRoute(sandbox, '/config.json')]);
    assert.equal(status.map, 'fixture2', 'status should follow the native level change');
    assert.equal(status.launchMap, launch);
    assert.deepEqual(config, status);
    assert.equal(status.humans, 1);
    const joined = await readRoute(sandbox, '/wake', { variant, engine, expansion, mode });
    assert.equal(joined.map, 'fixture2');
    assert.equal(joined.mode, mode);
    assert.equal(sandbox.calls, 2, 'one sample per polling window');
    assert.equal(state.state, 'running');
  });
}

test('map polling stays cold, ignores superseded replies and recovers after invalid samples', async () => {
  const { sandbox, state } = fixture('quake2');
  assert.equal((await readRoute(sandbox)).map, null);
  assert.equal(sandbox.calls, 0);
  capture(sandbox, 'quake2').child.stdio[3].emit('data', Buffer.alloc(512));
  state.state = 'running';
  sandbox.holdReply = true;
  sandbox.reply = nativeMapReply('quake2', 'old');
  const old = readRoute(sandbox);
  capture(sandbox, 'quake2').child.stdio[3].emit('data', Buffer.alloc(512));
  sandbox.release();
  assert.equal((await old).map, null);
  sandbox.holdReply = false;
  sandbox.reply = nativeMapReply('quake2', 'bad path');
  assert.equal((await readRoute(sandbox)).map, null);
  sandbox.reply = nativeMapReply('quake2', 'new');
  sandbox.clock += 1001;
  assert.equal((await readRoute(sandbox)).map, 'new');
  state.state = 'sleeping';
  assert.equal((await readRoute(sandbox)).map, null);
  assert.equal(sandbox.calls, 3);
});
