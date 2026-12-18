#!/usr/bin/env node
// Run the generated runtime, native frame parser and framework lifecycle together.
// No game process, sockets, data files, cache directories or live services.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import {EventEmitter} from 'node:events';
import {createRequire} from 'node:module';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';

const require = createRequire(new URL('../server/package.json', import.meta.url));
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const frameworkRoot = process.env.WASM_GAME_FRAMEWORK_ROOT || path.resolve(root, '../../wasm-game-framework');
const {assets, candidate} = JSON.parse(fs.readFileSync(path.join(root, 'bots/doom3/source-lock.json')));
const digest = data => createHash('sha256').update(data).digest('hex');
const file = process.env.D3_SABOT_RUNTIME_SOURCE || 'server/runtime.cjs';
function generateRuntime() {
  const patch = path.join(root, 'bots/doom3', candidate.runtimePatch);
  const input = fs.readFileSync(path.join(root, file));
  assert.equal(digest(input), candidate.runtimeInputs[file]);
  assert.equal(digest(fs.readFileSync(patch)), candidate.runtimePatchSHA256);
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), 'd3-admission-'));
  try {
    fs.mkdirSync(path.join(cwd, 'server'));
    fs.writeFileSync(path.join(cwd, file), input);
    execFileSync('git', ['apply', '--include=' + file, patch], {cwd});
    const patched = fs.readFileSync(path.join(cwd, file), 'utf8');
    assert.equal(digest(patched), candidate.runtimeOutputs[file]);
    return patched;
  } finally {
    fs.rmSync(cwd, {recursive: true, force: true});
  }
}
const source = process.env.D3_SABOT_RUNTIME_SOURCE ? fs.readFileSync(file, 'utf8') : generateRuntime();

function frame(humans, time = 1) {
  const bots = Math.min(2, 8 - humans);
  const header = 'SABOT_FRAME ' + JSON.stringify({humans, time, bots, target: bots}) + '\n';
  const rows = Array.from({length: bots}, (_, i) => 'SABOT_SAMPLE ' + JSON.stringify({
    time, slot: 7 - i, health: 50, spectating: 0, origin: [0, 0, 0], buttons: 0,
    move: [0, 0, 0], weapon: 0, frags: 0
  }) + '\n');
  return header + rows.join('');
}

function fixture(initialHumans = 0) {
  const children = [];
  const spawn = () => {
    const child = new EventEmitter();
    Object.assign(child, {
      stdout: new EventEmitter(), stderr: new EventEmitter(), stdin: new EventEmitter(),
      exitCode: null, signalCode: null,
      kill(signal) { child.signalCode = signal; child.emit('exit', null, signal); }
    });
    children.push(child);
    return child;
  };
  const fake = {
    'node:child_process': {spawn},
    'node:fs': {readFileSync: () => '{"variants":{"doom3-mp":{}}}'},
    'node:fs/promises': {mkdtemp: async () => '/fixture', symlink() {}, rm() {},
      readFile: async () => ({length: assets.bytes})},
    'node:crypto': {createHash: () => ({update: () => ({digest: () => assets.sha256})})},
    [path.join(frameworkRoot, 'server/provisioning.js')]: {createProvisioningStore: () => ({
      status: async () => ({ready: true}), manifest: {files: []}
    })},
    './status.cjs': {async queryStatus() {
      children.at(-1).stdout.emit('data', frame(initialHumans));
      return {map: 'game/mp/d3dm1', gameType: 'Deathmatch', players: []};
    }}
  };
  const module = {};
  vm.compileFunction(source, ['module', 'require', 'setInterval', 'clearInterval'], {filename: file})(
    module, id => fake[id] || require(id), () => ({unref() {}}), () => {});
  const runtime = module.exports.createManagedRuntime({
    frameworkRoot, nativeRoot: '/fixture', siteRoot: '/fixture', log() {}, environment: {IDLE_TIMEOUT: '100ms'}
  });
  return {runtime, children};
}

test('relay counts cannot keep an unoccupied match awake or evict a native client', async t => {
  t.mock.timers.enable({apis: ['Date', 'setTimeout'], now: 1234});
  const {runtime, children} = fixture();
  runtime.observePeers(3);
  await runtime.wake();
  assert.equal(runtime.status().browserPeers, 3);
  assert.equal(runtime.status().bots, 2);
  assert.equal(runtime.status().humans, 0);
  const stdout = children[0].stdout;
  const join = frame(1, 2);
  stdout.emit('data', join.slice(0, -1));
  assert.equal(runtime.status().humans, 0, 'an incomplete frame cannot establish admission');
  stdout.emit('data', '\n');
  assert.equal(runtime.status().humans, 1);
  runtime.observePeers(0);
  stdout.emit('data', 'SABOT_FRAME invalid\n');
  t.mock.timers.tick(150);
  assert.equal(runtime.status().state, 'running');
  assert.equal(runtime.status().humans, 1, 'missing telemetry is not a disconnect');
  runtime.observePeers(4);
  stdout.emit('data', frame(0, 3));
  assert.equal(runtime.status().humans, 0);
  t.mock.timers.tick(100);
  assert.equal(children[0].signalCode, 'SIGTERM', 'idle expiry stopped the match with four proxy peers');
  await runtime.shutdown();
  assert.equal(runtime.status().state, 'sleeping');
});

test('full matches with no bots count all eight humans and ignore late frames after restart', async () => {
  const {runtime, children} = fixture(8);
  await runtime.wake();
  assert.equal(runtime.status().humans, 8);
  assert.equal(runtime.status().bots, 0);
  await runtime.sleep('fixture');
  await runtime.wake();
  children[0].stdout.emit('data', frame(0));
  assert.equal(runtime.status().humans, 8);
  children[1].stdout.emit('data', frame(7));
  assert.equal(runtime.status().humans, 7);
  assert.equal(runtime.status().bots, 1);
  await runtime.shutdown();
});
