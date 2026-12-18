'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {EventEmitter} = require('node:events');
const {Readable} = require('node:stream');
const path = require('node:path');
const {createRuntime, readRoster, dedicatedArgs, MAP, VARIANT} = require('./runtime.cjs');
const {createRelay} = require('./relay.cjs');
const {routes} = require('./supervisor.cjs');

const frameworkRoot = process.env.WASM_GAME_FRAMEWORK_ROOT || path.resolve(__dirname, '../../../wasm-game-framework');
const host = '127.0.0.1:28266';
const headers = {host, origin: 'http://' + host, 'content-type': 'application/json'};
const target = {variant: VARIANT, map: MAP};
const store = {
  status: async () => ({ready: true}),
  manifest: {files: [{path: 'main/iw_00.iwd'}]},
  filePath: file => '/owner/' + file.path
};

function fixture(options = {}) {
  const children = [];
  const runtime = createRuntime({
    frameworkRoot, packageRoot: '/package', store, env: {IDLE_TIMEOUT: '50ms'}, disconnect() {},
    launch(command, args) {
      assert.equal(command, '/usr/bin/bwrap');
      assert.deepEqual(args.slice(-2), ['+map', MAP]);
      const child = Object.assign(new EventEmitter(), {
        pid: children.length + 1, stdout: new EventEmitter(),
        kill(signal) { child.signalCode = signal; child.emit('exit', null, signal); }
      });
      children.push(child);
      return child;
    }, ...options
  });
  return {runtime, children};
}

const nextTurn = () => new Promise(resolve => setImmediate(resolve));
const emit = (child, text) => child.stdout.emit('data', Buffer.from(text));

async function runningMatch(t, options) {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 1000});
  const {runtime, children} = fixture(options);
  const wake = runtime.wake();
  await nextTurn();
  emit(children[0], 'mp_toujane 1 1\n');
  await wake;
  return {runtime, children};
}

test('private process mounts only approved files read-only and fixes the destination and map', () => {
  const args = dedicatedArgs('/package', store);
  const i = args.indexOf('/owner/main/iw_00.iwd');
  assert.equal(args[i - 1], '--ro-bind');
  assert.equal(args[i + 1], '/game/main/iw_00.iwd');
  assert.ok(!args.includes('--bind'));
  assert.match(args.join(' '), /dedicated 1 \+set net_ip 127\.0\.0\.1 \+set net_port 28960/);
  assert.throws(() => dedicatedArgs('/package', {...store, manifest: {files: [{path: 'other'}]}}));
});

test('private native frames survive fragmentation and reject invalid counts', () => {
  const seen = [];
  const read = readRoster((...pair) => seen.push(pair));
  read('mp_tou');
  read('jane 2 1\nmp_toujane 8 1\nmp_toujane -1 1\nunknown 1 2\n');
  read('x'.repeat(100));
  read('mp_toujane 3 3\nmp_toujane 0 0\n');
  assert.deepEqual(seen, [[2, 1], [0, 0]]);
});

test('coalesced Play waits for native frames, active players cancel idle and bots alone sleep', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 1000});
  const {runtime, children} = fixture();
  const a = runtime.wake(), b = runtime.wake();
  await nextTurn();
  assert.equal(children.length, 1);
  assert.equal(runtime.status().state, 'starting');
  assert.equal(runtime.status().rosterFresh, false);
  emit(children[0], 'mp_toujane 0 0\n');
  await Promise.all([a, b]);
  emit(children[0], 'mp_toujane 1 1\n');
  t.mock.timers.tick(70);
  assert.equal(runtime.status().state, 'running');
  assert.equal(runtime.status().humans, 1);
  emit(children[0], 'mp_toujane 0 1\n');
  assert.equal(runtime.status().humans, 0);
  assert.equal(runtime.status().idleSince, Date.now());
  t.mock.timers.tick(20);
  emit(children[0], 'mp_toujane 0 1\n');
  assert.equal(runtime.status().bots, 1);
  t.mock.timers.tick(30);
  await nextTurn();
  assert.equal(runtime.status().state, 'sleeping');
  assert.equal(runtime.status().bots, 0);
  assert.equal(children[0].signalCode, 'SIGTERM');
});

test('a stalled roster keeps its last human until the watchdog stops the match, then wakes cleanly', async t => {
  let disconnects = 0;
  const {runtime, children} = await runningMatch(t, {disconnect() { ++disconnects; }});
  t.mock.timers.tick(10000);
  emit(children[0], 'mp_toujane 1 1\n');
  t.mock.timers.tick(29999);
  assert.equal(runtime.status().state, 'running');
  assert.equal(runtime.status().rosterFresh, false);
  assert.equal(runtime.status().humans, 1);
  assert.equal(runtime.status().idleSince, null);
  assert.equal(disconnects, 0);

  t.mock.timers.tick(1);
  await nextTurn();
  assert.equal(children[0].signalCode, 'SIGTERM');
  assert.equal(disconnects, 1);
  assert.equal(runtime.status().state, 'sleeping');
  assert.equal(runtime.status().rosterFresh, false);
  assert.equal(runtime.status().humans, 0);
  assert.equal(runtime.status().bots, 0);

  const resume = runtime.wake();
  await nextTurn();
  emit(children[1], 'mp_toujane 0 0\n');
  await resume;
  emit(children[0], 'mp_toujane 1 1\n');
  assert.equal(runtime.status().state, 'running');
  assert.equal(runtime.status().humans, 0);
  assert.equal(runtime.status().bots, 0);
  await runtime.shutdown();
});

test('Play waits through a stale roster and rejoins the same match on a valid update', async t => {
  let disconnects = 0;
  const {runtime, children} = await runningMatch(t, {disconnect() { ++disconnects; }});
  t.mock.timers.tick(4999);
  assert.equal(runtime.status().rosterFresh, true);
  await runtime.wake();
  t.mock.timers.tick(1);
  assert.equal(runtime.status().rosterFresh, false);
  let joined = 0;
  const play = () => runtime.wake().then(() => ++joined);
  const requests = [play(), play()];
  emit(children[0], 'mp_toujane 8 1\nmp_toujane 1 ');
  await nextTurn();
  assert.equal(joined, 0);
  assert.equal(runtime.status().state, 'running');
  assert.equal(runtime.status().rosterFresh, false);
  assert.equal(runtime.status().humans, 1);
  assert.equal(runtime.status().bots, 1);
  assert.equal(runtime.status().idleSince, null);

  emit(children[0], '1\n');
  await Promise.all(requests);
  assert.equal(runtime.status().rosterFresh, true);
  assert.equal(disconnects, 0);
  assert.equal(children.length, 1);
  await runtime.shutdown();
});

test('pending Play requests wait for watchdog shutdown and one ready replacement', async t => {
  const {runtime, children} = await runningMatch(t);
  const old = children[0];
  const signals = [];
  old.kill = signal => signals.push(signal);
  t.mock.timers.tick(5000);
  let joined = 0;
  const play = () => runtime.wake().then(() => ++joined);
  const requests = [play(), play()];
  t.mock.timers.tick(24999);
  await nextTurn();
  assert.equal(joined, 0);
  assert.deepEqual(signals, []);

  t.mock.timers.tick(1);
  await nextTurn();
  assert.deepEqual(signals, ['SIGTERM']);
  assert.equal(runtime.status().state, 'stopping');
  assert.equal(children.length, 1);
  old.signalCode = 'SIGTERM';
  old.emit('exit', null, old.signalCode);
  await nextTurn();
  assert.equal(children.length, 2);
  emit(old, 'mp_toujane 1 1\n');
  await nextTurn();
  assert.equal(joined, 0);
  assert.equal(runtime.status().rosterFresh, false);

  emit(children[1], 'mp_toujane 0 0\n');
  await Promise.all(requests);
  assert.equal(runtime.status().rosterFresh, true);
  assert.equal(runtime.status().humans, 0);
  await runtime.shutdown();
});

test('shutdown cancels Play waiting on a stale match without restarting it', async t => {
  const {runtime, children} = await runningMatch(t);
  t.mock.timers.tick(5000);
  const cancelled = assert.rejects(runtime.wake(), /shutting down/);
  await runtime.shutdown();
  await cancelled;
  assert.equal(children.length, 1);
  assert.equal(runtime.status().state, 'sleeping');
});

test('native exit, readiness timeout and stale child data do not poison a retry', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 1000});
  const {runtime, children} = fixture();
  let wake = runtime.wake();
  await nextTurn();
  children[0].kill('SIGTERM');
  await assert.rejects(wake, /exited/);
  wake = runtime.wake();
  await nextTurn();
  t.mock.timers.tick(45000);
  await assert.rejects(wake, /No native match/);
  assert.equal(children[1].signalCode, 'SIGTERM');
  wake = runtime.wake();
  await nextTurn();
  emit(children[2], 'mp_toujane 1 0\n');
  await wake;
  emit(children[1], 'mp_toujane 0 0\n');
  assert.equal(runtime.status().humans, 1);
  t.mock.timers.tick(5000);
  const rejoin = runtime.wake();
  children[2].kill('SIGTERM');
  assert.equal(runtime.status().state, 'failed');
  assert.equal(runtime.status().humans, 0);
  await nextTurn();
  assert.equal(children.length, 4);
  emit(children[3], 'mp_toujane 0 0\n');
  await rejoin;
  assert.equal(runtime.status().rosterFresh, true);
  await runtime.shutdown();
  await assert.rejects(runtime.wake(), /shutting down/);
});

test('invalid owner data prevents spawning and status excludes native errors', async () => {
  const {runtime, children} = fixture({store: {status: async () => ({ready: false})}});
  await assert.rejects(runtime.wake(), /owner archives/);
  assert.equal(children.length, 0);
  assert.equal(runtime.status().error, 'Dedicated server failed to start.');
});

test('only explicit same-origin Play wakes the match, never static reads or passive upgrades', async () => {
  let wakes = 0;
  const runtime = {wake: async () => { ++wakes; }, status: () => ({state: wakes ? 'running' : 'sleeping', ...target})};
  const relay = createRelay({WebSocketServer: class {}, running: () => false});
  const service = routes(runtime, relay, (_, res) => res.writeHead(206));
  async function call(method, url, body = '', extra = {}) {
    const req = Object.assign(Readable.from([Buffer.from(body)]), {
      method, url, headers: {...headers, ...extra}, socket: {remoteAddress: '127.0.0.1'}
    });
    const response = {writeHead(code) { this.code = code; }, end(value) { this.body = JSON.parse(value); }};
    await service.request(req, response);
    return response;
  }
  for (const path of ['/status', '/health']) assert.equal((await call('GET', path)).body.state, 'sleeping');
  assert.equal((await call('GET', '/game-data/archive')).code, 206);
  assert.equal((await call('GET', '/wake')).code, 405);
  const payload = JSON.stringify(target);
  assert.equal((await call('POST', '/wake', payload, {origin: 'http://elsewhere'})).code, 403);
  assert.equal((await call('POST', '/wake', payload, {host: 'not-loopback'})).code, 403);
  assert.equal((await call('POST', '/wake', '{}')).code, 400);
  assert.equal((await call('POST', '/wake', 'x'.repeat(4100))).code, 413);
  let rejection;
  service.upgrade({headers, socket: {remoteAddress: '127.0.0.1'}, url: '/ws'}, {end(v) { rejection = v; }});
  assert.match(rejection, /409/);
  assert.equal(wakes, 0);
  const joined = await call('POST', '/wake', payload);
  assert.equal(joined.code, 200);
  assert.deepEqual(joined.body, {state: 'running', peers: 0, ...target});
  assert.equal(wakes, 1);
});

test('SOCKFS hello is local metadata and game datagrams preserve message boundaries', () => {
  const output = [], input = [];
  let connected;
  const ws = Object.assign(new EventEmitter(), {
    readyState: 1, bufferedAmount: 0, send: bytes => input.push(bytes), terminate() { this.readyState = 3; }
  });
  const udp = Object.assign(new EventEmitter(), {
    bind(port, addr, callback) { assert.deepEqual([port, addr], [0, '127.0.0.1']); callback(); },
    connect(port, addr, callback) { assert.deepEqual([port, addr], [28960, '127.0.0.1']); connected = callback; },
    send: bytes => output.push(bytes), close() {}
  });
  const relay = createRelay({
    WebSocketServer: class { handleUpgrade(req, socket, head, callback) { callback(ws); } },
    running: () => true, createSocket: () => udp
  });
  relay.upgrade();
  assert.equal(relay.count(), 1);
  ws.emit('message', Buffer.from('ffffffff706f72740102', 'hex'), true);
  const first = Buffer.from([1, 2, 3]), second = Buffer.from([4, 5]);
  ws.emit('message', first, true);
  assert.equal(output.length, 0);
  connected();
  ws.emit('message', second, true);
  udp.emit('message', second);
  assert.deepEqual(output, [first, second]);
  assert.deepEqual(input, [second]);
  relay.disconnect();
  assert.equal(relay.count(), 0);
  assert.equal(ws.readyState, 3);
});
