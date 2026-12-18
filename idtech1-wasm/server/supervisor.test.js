'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const framework = process.env.WASM_FRAMEWORK_DIR || path.resolve(__dirname, '../../../wasm-game-framework');
const { watchAdmission } = require('./admission');

function mockChild() {
  const stdin = Object.assign(new EventEmitter(), {
    lines: [], write(line) { this.lines.push(line); return true; }
  });
  return Object.assign(new EventEmitter(), {
    pid: 123, exitCode: null, signalCode: null,
    stdin, stdout: new EventEmitter(), stderr: new EventEmitter(),
    stdio: [null, null, null, new EventEmitter()],
    signals: [],
    kill(signal) {
      this.signals.push(signal);
      this.signalCode = signal;
      this.emit('exit', null, signal);
    }
  });
}

// Run production callbacks and framework lifecycle with mock children,
// sockets and session files. No server, native binary or WAD is needed.
function fixture({ autoReady = false } = {}) {
  const children = [];
  const timers = new Set();
  let relay, botSlots;
  const peers = { classic: 0, zandronum: 0 };
  const proxyOptions = {};
  const proxy = name => (server, options) => {
    proxyOptions[name] = options;
    return { closeAll() { peers[name] = 0; }, peerCount: () => peers[name] };
  };
  function spawn(file, args, options) {
    if (file === 'node') return new EventEmitter();
    const child = mockChild();
    child.argv = Array.from(args);
    child.options = options;
    children.push(child);
    const bot = file.includes('classic-bot-');
    if (bot) {
      assert.equal(options.stdio.length, 3);
      const slot = botSlots++;
      queueMicrotask(() => {
        relay.stdio[3].emit('data', '0 ' + (slot + 1) + '\n');
        child.stderr.emit('data', '[classic-bot] ' + JSON.stringify({
          event: 'lobby-state', players: 2, slot, capacity: 4, controller: slot === 0, remainingMs: -1
        }) + '\n');
      });
    } else {
      relay = child; botSlots = 0;
      assert.equal(options.stdio[3], 'pipe');
      assert.equal(options.env.IDTECH1_ADMISSION_FD, '3');
      if (autoReady) queueMicrotask(() => {
        const modern = file.endsWith('zandronum-server');
        if (modern) child.stdout.emit('data', '*** ' + args[args.indexOf('+map') + 1] + ': Test');
        child.stdio[3].emit('data', modern ? '0 3\n' : '0 0\n');
      });
    }
    return child;
  }

  const modules = {
    'node:http': { createServer: () => ({ listen() {} }) },
    'node:path': path,
    'node:os': { tmpdir: () => '/tmp' },
    'node:fs/promises': { mkdtemp: async prefix => prefix + 'fixture', writeFile: async () => {}, rm: async () => {} },
    'node:child_process': { execFileSync: () => 'Classic', spawn },
    'node:crypto': require('node:crypto'),
    './admission': require('./admission'),
    './classic-ws-proxy': { attachClassicWebSocketProxy: proxy('classic') },
    './zandronum-ws-proxy': { attachZandronumWebSocketProxy: proxy('zandronum') },
    '/framework/server/lifecycle.js': require(path.join(framework, 'server/lifecycle.js'))
  };
  const probe = {};
  const context = {
    require(name) { assert.ok(modules[name], name); return modules[name]; },
    process: {
      env: { WASM_GAME_FRAMEWORK_ROOT: '/framework' }, execPath: 'node',
      stdout: { write() {} }, stderr: { write() {} }, on() {}
    },
    URL,
    clearTimeout(timer) { timers.delete(timer); },
    setTimeout(fn, ms) {
      if (ms === 2000) {
        const timer = { fire() { timers.delete(timer); fn(); } };
        timers.add(timer);
        return timer;
      }
      if (!autoReady) throw new Error('Readiness requested another poll');
      queueMicrotask(fn);
    },
    probe
  };
  const read = file => fs.readFileSync(path.join(__dirname, file), 'utf8');
  const classic = { exports: {} };
  vm.runInNewContext(read('classic-match.js'), { ...context, module: classic, clearTimeout, setTimeout },
    { filename: 'classic-match.js' });
  modules['./classic-match'] = classic.exports;
  vm.runInNewContext(read('supervisor.js') +
    '\nObject.assign(probe, { ensureEngine, publicStatus, lifecycle });', context, { filename: 'supervisor.js' });
  const callbacks = probe.lifecycle.config;
  return {
    children, callbacks, peers, proxyOptions, timers, ...probe,
    wake: (engine = 'zandronum', variant = 'doom2') =>
      probe.ensureEngine(engine, { variant, reason: 'browser launch' }),
    start: () => callbacks.start({ engine: 'zandronum', variant: 'doom2', map: 'MAP01' })
  };
}

test('signalled exit overrides previously printed map readiness and stops once', async () => {
  const { callbacks, start } = fixture();
  const handle = await start();
  const { child } = handle;
  child.stdout.emit('data', '*** MAP01: Entryway');
  child.kill('SIGKILL');
  await assert.rejects(callbacks.waitUntilReady(handle), /SIGKILL/);
  await callbacks.stop(handle);
  assert.deepEqual(child.signals, ['SIGKILL']);
});

test('failed spawn propagates the native error without awaiting an absent exit event', async () => {
  const { callbacks, start } = fixture();
  const handle = await start();
  const { child } = handle;
  child.pid = undefined;
  child.emit('error', new Error('spawn failed'));
  await assert.rejects(callbacks.waitUntilReady(handle), /spawn failed/);
  await callbacks.stop(handle);
  assert.deepEqual(child.signals, []);
});

test('map text alone cannot admit an old binary, a healthy process stops once', async () => {
  const { callbacks, start } = fixture();
  const handle = await start();
  const { child } = handle;
  child.stdout.emit('data', '*** MAP01: Entryway');
  await assert.rejects(callbacks.waitUntilReady(handle), /another poll/);
  child.stdio[3].emit('data', '0 3\n');
  await callbacks.waitUntilReady(handle);
  await callbacks.stop(handle);
  await callbacks.stop(handle);
  assert.deepEqual(child.signals, ['SIGTERM']);
});

for (const engine of ['classic', 'zandronum']) {
  test(engine + ' uses committed native slots and preserves idle deadlines across bot changes', async () => {
    const { children, lifecycle, publicStatus, wake, peers, proxyOptions } = fixture({ autoReady: true });
    const ready = await wake(engine);
    assert.equal(ready.humans, 0);
    assert.equal(ready.bots, engine === 'classic' ? 2 : 3);
    assert.equal(ready.state, 'running');
    assert.equal(proxyOptions[engine].onPeers, undefined);
    assert.equal(proxyOptions[engine].ensureDedicated, undefined);
    peers[engine] = 1;
    assert.equal(publicStatus().peers, 1);
    assert.equal(publicStatus().humans, 0);
    await assert.rejects(wake(engine, 'tnt'), { statusCode: 409 });
    const pipe = children[0].stdio[3];
    children[0].stdout.emit('data', '1 2\n');
    pipe.emit('data', Buffer.from('1 '));
    assert.equal(publicStatus().humans, 0);
    pipe.emit('data', Buffer.from('2\n2 2\n'));
    assert.equal(publicStatus().humans, 2);
    assert.equal(publicStatus().idleSince, null);
    peers[engine] = 0;
    assert.equal(publicStatus().humans, 2);
    await assert.rejects(wake(engine, 'tnt'), { statusCode: 409 });
    peers[engine] = 1;
    pipe.emit('data', '0 2\n');
    const deadline = publicStatus().idleSince;
    assert.ok(deadline);
    assert.equal(publicStatus().humans, 0);
    assert.equal(publicStatus().peers, 1);
    const timer = lifecycle.timer;
    pipe.emit('data', '0 2\n0 1\n');
    assert.equal(publicStatus().bots, 1);
    assert.equal(publicStatus().idleSince, deadline);
    assert.equal(lifecycle.timer, timer);
    await lifecycle.sleep();
    assert.equal(publicStatus().state, 'sleeping');
    assert.equal(publicStatus().bots, 0);
    assert.equal(publicStatus().peers, 0);
    for (const child of children) assert.deepEqual(child.signals, ['SIGTERM']);
  });
}

test('a stopped child cannot clear the new process population or trigger its cleanup', async () => {
  const { children, lifecycle, publicStatus, wake } = fixture({ autoReady: true });
  await wake();
  const old = children[0];
  old.stdio[3].emit('data', '1 2\n0 2\n');
  await wake('zandronum', 'tnt');
  children[1].stdio[3].emit('data', '1 2\n');
  old.stdio[3].emit('data', '0 0\n');
  old.stdio[3].emit('close');
  assert.equal(publicStatus().variant, 'tnt');
  assert.equal(publicStatus().humans, 1);
  assert.equal(publicStatus().state, 'running');
  children[1].stdio[3].emit('close');
  await lifecycle.sleep();
  assert.equal(publicStatus().state, 'sleeping');
  assert.deepEqual(children[1].signals, ['SIGTERM']);
});

test('invalid or truncated frames fail without fabricating a disconnect', () => {
  for (const frame of ['5\n', '0 0 unexpected\n', '999 1\n', '10000000', '-1 1\n']) {
    const child = mockChild();
    const handle = {};
    const samples = [];
    watchAdmission(handle, child, source => samples.push(source.population.humans));
    child.stdio[3].emit('data', '1 2\n1 2\n' + frame);
    child.stdio[3].emit('data', '0 0\n');
    assert.ok(handle.failure);
    assert.deepEqual(samples, [1]);
  }
});

const { GAMES, matchGame } = require('./classic-match');

test('only data-reviewed map and variant combinations produce native args', () => {
  assert.equal(Object.keys(GAMES).length, 7);
  for (const [variant, game] of Object.entries(GAMES)) {
    const episode = ['doom', 'heretic', 'chex'].includes(variant);
    const maps = episode ? ['E1M1', 'E1M2', 'E1M3'] : ['MAP01', 'MAP02', 'MAP03'];
    if (variant === 'chex') maps.pop();
    assert.deepEqual(game.maps, maps);
    for (const map of maps) {
      assert.deepEqual(matchGame(variant, map).warp,
        episode ? ['1', map.at(-1)] : [map.at(-1)]);
    }
    for (const invalid of [null, undefined, {}, '', 'MAP07', 'E2M1', 'MAP01\n', 'E1M1; foo'])
      assert.throws(() => matchGame(variant, invalid), /Unsupported deathmatch map/);
  }
  for (const variant of ['constructor', '__proto__', 'unknown'])
    assert.throws(() => matchGame(variant, 'MAP01'), /Unsupported deathmatch game/);
  assert.throws(() => matchGame('chex', 'E1M3'));
  assert.throws(() => matchGame('doom', 'MAP01'));
  assert.throws(() => matchGame('doom2', 'E1M1'));
});

for (const engine of ['classic', 'zandronum']) {
  test(engine + ' shares every reviewed cold start across concurrent requests and denies stale relays', async () => {
    const lab = fixture({autoReady: true});
    const { lifecycle, children, proxyOptions, publicStatus } = lab;
    let previous, draws = 0, matches = 0;
    for (const [variant, game] of Object.entries(GAMES)) {
      for (const [index, map] of game.maps.entries()) {
        lifecycle.config.random = () => { ++draws; return (index + .5) / game.maps.length; };
        const before = children.length;
        const [first, second] = await Promise.all([
          lab.ensureEngine(engine, {variant, map: 'unreviewed', reason: 'browser launch'}),
          lab.wake(engine, variant)
        ]);
        assert.equal(draws, ++matches);
        assert.equal(first.map, map);
        assert.equal(second.map, map);
        assert.equal(publicStatus().map, map);
        assert.equal(first.wsPath, second.wsPath);
        assert.equal(children.length - before, engine === 'classic' ? 3 : 1);
        const authorize = url => proxyOptions[engine].authorize({url});
        if (previous) assert.equal(authorize(previous), false);
        assert.equal(authorize(first.wsPath), true);
        previous = first.wsPath;
        if (engine === 'classic') {
          assert.equal(first.lobbyCapacity, 4);
          for (const {argv} of children.slice(before+1)) {
            assert.deepEqual(argv.slice(argv.indexOf('-warp') + 1), matchGame(variant, map).warp);
            assert.equal(path.basename(argv[argv.indexOf('-iwad') + 1]), game.iwad);
          }
        } else {
          const {argv, options} = children[before];
          assert.equal(options.stdio[0], 'pipe');
          assert.equal(argv[argv.indexOf('+map') + 1], map);
          assert.equal(path.basename(argv[argv.indexOf('-iwad') + 1]), game.iwad);
          assert.equal(argv.filter(a => a === '+addbot').length, first.playerTarget);
          for (const key of ['+sv_maxclients', '+sv_maxplayers', '+sv_maxclientsperip']) {
            assert.equal(Number(argv[argv.indexOf(key) + 1]), first.playerCapacity);
          }
          assert.ok(first.playerCapacity > first.playerTarget);
        }
        await lifecycle.sleep();
        assert.equal(publicStatus().map, null);
        assert.equal(authorize(previous), false);
      }
    }
    assert.equal(matches, 20);
  });
}

test('modern readiness requires selected map and full native starting population', async () => {
  const {callbacks, start} = fixture();
  const handle = await start();
  handle.child.stdout.emit('data', '*** MAP01: stale\n*** MAP02: wrong\n');
  handle.child.stdio[3].emit('data', '0 3\n');
  await assert.rejects(callbacks.waitUntilReady(handle), /another poll/);
  handle.child.stdout.emit('data', '*** MAP0');
  handle.child.stdio[3].emit('data', '0 1\n');
  handle.child.stdout.emit('data', '1: selected\n');
  handle.child.stdout.emit('data', 'a'.repeat(35000));
  await assert.rejects(callbacks.waitUntilReady(handle), /another poll/);
  handle.child.stdio[3].emit('data', '0 3\n');
  await callbacks.waitUntilReady(handle);
  await callbacks.stop(handle);
});

test('Classic freezes the roster at the controller launch and allows fresh rejoin after departure', async () => {
  const {wake, children, lifecycle, proxyOptions, publicStatus} = fixture({autoReady: true});
  const first = await wake('classic');
  const eligible = () => proxyOptions.classic.authorize({url: first.wsPath});
  const event = body => children[1].stderr.emit('data', '[classic-bot] ' + JSON.stringify(body) + '\n');
  const countdown = (players, remainingMs) => event({
    event: 'lobby-state', controller: true, capacity: 4, slot: 0, players, remainingMs
  });
  children[0].stdio[3].emit('data', '1 2\n');
  countdown(3, 6000);
  const closes = publicStatus().joinClosesAt;
  assert.equal(eligible(), true);
  countdown(4, 7000);
  assert.equal(publicStatus().joinClosesAt, closes);
  assert.equal(eligible(), false);
  await assert.rejects(wake('classic'), {statusCode: 409});
  countdown(3, 2000);
  assert.equal(eligible(), true);
  countdown(2, -1);
  assert.equal(publicStatus().joinClosesAt, null);
  countdown(3, 0);
  assert.equal(publicStatus().matchPhase, 'launching');
  assert.equal(eligible(), false);
  countdown(2, -1);
  assert.equal(publicStatus().matchPhase, 'launching');
  await assert.rejects(wake('classic'), {statusCode: 409});
  event({event: 'match-started', players: 3});
  assert.equal(publicStatus().matchPhase, 'playing');
  assert.equal(eligible(), false);
  await assert.rejects(wake('classic'), {statusCode: 409});
  children[0].stdio[3].emit('data', '0 2\n');
  const second = await wake('classic');
  assert.notEqual(first.wsPath, second.wsPath);
  assert.equal(second.matchPhase, 'waiting');
  assert.equal(eligible(), false);
  await lifecycle.sleep();
});

test('modern bot feedback follows native humans with one command in flight', async () => {
  const {wake, children, lifecycle, timers, publicStatus, peers} = fixture({autoReady: true});
  await wake();
  const child = children[0];
  const write = (humans, bots) => child.stdio[3].emit('data', humans + ' ' + bots + '\n');
  const lines = child.stdin.lines;
  peers.zandronum = 4;
  child.stdout.emit('data', '4 3\n');
  assert.deepEqual(lines, []);
  write(1,3);
  write(2,3);
  write(5,3);
  assert.deepEqual(lines, ['removebot\n']);
  assert.equal(publicStatus().bots, 3);
  write(5,2);
  write(5,1);
  write(5,0);
  assert.deepEqual(lines, Array(3).fill('removebot\n'));
  assert.equal(timers.size, 0);
  write(8,0);
  await assert.rejects(wake(), {statusCode: 409});
  write(7,0);
  assert.equal((await wake()).humans, 7);
  write(0,0);
  const idle = publicStatus().idleSince;
  write(0,1);
  write(0,2);
  write(0,3);
  assert.equal(publicStatus().idleSince, idle);
  assert.deepEqual(lines.slice(3), Array(3).fill('addbot\n'));
  write(2,3);
  write(0,3); // New arrivals changed their minds before the command was applied.
  write(0,2);
  write(0,3);
  assert.deepEqual(lines.slice(6), ['removebot\n', 'addbot\n']);
  write(1,3);
  const stale = [...timers][0];
  await lifecycle.sleep();
  assert.equal(timers.size, 0);
  await wake();
  stale.fire();
  write(1,2);
  assert.equal(lines.length, 9);
  assert.deepEqual(children[1].stdin.lines, []);
  await lifecycle.sleep();
});

test('failed native bot control is bounded and never displaces admitted players', async () => {
  for (const failure of ['timeout', 'closed', 'write']) {
    const {wake, children, lifecycle, timers, publicStatus} = fixture({autoReady: true});
    await wake();
    const child = children[0];
    if (failure === 'write') child.stdin.write = () => { throw Error('broken'); };
    child.stdio[3].emit('data', '1 3\n');
    if (failure === 'closed') child.stdin.emit('error', Error('closed'));
    if (failure === 'timeout') {
      for (let n = 0; n < 3; n++) [...timers][0].fire();
      assert.equal(child.stdin.lines.length, 3);
    }
    assert.equal(timers.size, 0);
    const result = publicStatus();
    assert.equal(result.botControlFailed, true);
    assert.equal(result.humans, 1);
    assert.equal(result.bots, 3);
    assert.equal(result.state, 'running');
    child.stdio[3].emit('data', '2 3\n');
    assert.equal(publicStatus().botControlFailed, failure !== 'timeout');
    assert.equal(timers.size, failure === 'timeout' ? 1 : 0);
    await lifecycle.sleep();
    assert.equal(timers.size, 0);
  }
});

