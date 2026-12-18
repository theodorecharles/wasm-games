#!/usr/bin/env node
// Run the staged recovery handlers and the actual framework manager with
// deterministic in-memory Emscripten filesystem callbacks. No engine launches.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';
import {publicPathRuntime} from './public-path-runtime.mjs';

const root = fileURLToPath(new URL('..', import.meta.url));
const work = process.env.IDTECH4_WORK_ROOT || join(root, '.work');
const framework = process.env.WASM_GAME_FRAMEWORK_DIR || join(root, '../../wasm-game-framework');
const load = path => readFileSync(path, 'utf8');
const shell = new vm.Script(load(join(framework, 'dist/wasm-game-framework.js')));
const turn = () => new Promise(resolve => setImmediate(resolve));

function generated(variant) {
  const worker = variant.startsWith('quake4') ? 'q4-worker.js' : variant === 'prey' ? 'prey-worker.js' : 'd3-worker.js';
  const path = worker === 'q4-worker.js' ? join(work, 'openq4/build/web', worker) :
    worker === 'd3-worker.js' ? process.env.IDTECH4_D3_WORKER_SOURCE ||
      join(work, 'd3-sabot-browser-candidate', worker) : join(root, 'site', worker);
  return new vm.Script(publicPathRuntime(worker, load(path), {managedQuake4: variant === 'quake4-mp'}), {filename: worker});
}

async function fixture(worker, variant, booting = false) {
  const signals = [], listeners = new Map(), pending = [], writes = [];
  const canvas = {addEventListener(name, fn) { listeners.set(name, fn); }};
  const scope = vm.createContext({URL, canvas, postMessage(message) { signals.push(message); },
    setTimeout() {return 1;}, clearTimeout() {}, setInterval() {}, clearInterval() {}});
  scope.self = scope;
  shell.runInContext(scope);
  worker.runInContext(scope);
  let live = 'first', disk = 'prior', stopped = 0;
  const FS = {
    filesystems: {IDBFS: {}}, mkdirTree() {}, mount() {},
    syncfs(populate, done) {
      if (populate) return done();
      const copy = live;
      writes.push(copy);
      pending.push(err => { if (!err) disk = copy; done(err); });
    }
  };
  const manager = scope.WasmGameFramework.createPersistenceManager({namespace: 'test-' + variant,
    root: '/save/' + variant, autoSave: false, requestDurability: false});
  if (!booting) {
    await manager.attach(FS);
    manager.markDirty();
  }
  scope.manager = manager;
  scope.clock = {stop() { stopped++; }};
  vm.runInContext('persistenceManager = manager; presentationClock = clock; graphicsRecovery = bindGraphicsRecovery(canvas);', scope);
  const incoming = type => scope.onmessage({data:{type}});
  const events = () => signals.map(m => m.type).filter(t => t.startsWith('renderer-'));
  const finish = async err => {
    assert.equal(pending.length, 1, 'one serialized copy');
    pending.shift()(err);
    await turn();
  };
  return {manager, signals, writes, finish, events, incoming, disk: () => disk,
    edit(value) {live = value; manager.markDirty();},
    fatal() {scope.onmessageerror();},
    async lose() {
      let prevented = false;
      listeners.get('webglcontextlost')({preventDefault() { prevented = true; }});
      incoming('renderer-lost');
      assert.equal(prevented, true);
      assert.equal(stopped, 1);
      await turn();
      assert.equal(events().filter(type => type === 'renderer-lost').length, 1);
    },
    restore() { listeners.get('webglcontextrestored')(); }
  };
}

const saved = ['renderer-lost', 'renderer-saved'];
const ready = [...saved, 'renderer-restored'];
const failed = ['renderer-lost', 'renderer-save-failed'];
for (const variant of ['doom3', 'roe', 'prey', 'quake4', 'doom3-mp', 'quake4-mp']) {
  const worker = generated(variant);
  const make = async (booting = false) => fixture(worker, variant, booting);
  const check = (label, fn) => test(variant + ' ' + label, fn);
  check('clean copy keeps restore behind its completion', async () => {
    const f = await make();
    await f.lose();
    f.restore();
    assert.deepEqual(f.events(), ['renderer-lost']);
    await f.finish();
    assert.deepEqual(f.events(), ready);
    assert.deepEqual(f.writes, ['first']);
    assert.equal(f.disk(), 'first');
  });
  check('late revision holds restart until one follow-up', async () => {
    const f = await make();
    await f.lose();
    f.restore();
    f.edit('second');
    await f.finish();
    assert.equal(f.disk(), 'first');
    assert.deepEqual(f.events(), ['renderer-lost']);
    await f.finish();
    assert.equal(f.disk(), 'second');
    assert.deepEqual(f.events(), ready);
    assert.equal(f.manager.status().mounts[0].dirty, false);
  });
  check('continuing writes stop after two attempts', async () => {
    const f = await make();
    await f.lose();
    f.edit('second');
    await f.finish();
    f.edit('third');
    f.restore();
    await f.finish();
    assert.deepEqual(f.writes, ['first', 'second']);
    assert.deepEqual(f.events(), failed);
    assert.equal(f.manager.status().mounts[0].dirty, true);
  });
  check('quota error retains warning and manual restart', async () => {
    const f = await make();
    await f.lose();
    f.restore();
    await f.finish(new Error('quota'));
    assert.deepEqual(f.events(), failed);
    assert.match(f.signals.at(-1).text, /quota/);
    assert.deepEqual(f.writes, ['first']);
    assert.equal(f.disk(), 'prior');
  });
  check('quota error on follow-up never confirms an older revision', async () => {
    const f = await make();
    await f.lose();
    f.edit('second');
    await f.finish();
    f.restore();
    await f.finish(new Error('quota'));
    assert.deepEqual(f.events(), failed);
    assert.equal(f.disk(), 'first');
  });
  check('discard during sync is never reported as saved', async () => {
    const f = await make();
    await f.lose();
    f.manager.discard();
    f.restore();
    await f.finish();
    assert.deepEqual(f.events(), failed);
    assert.equal(f.writes.length, 1);
  });
  check('late edit after confirmation blocks automatic restart', async () => {
    const f = await make();
    await f.lose();
    await f.finish();
    assert.deepEqual(f.events(), saved);
    f.edit('second');
    f.restore();
    await turn();
    assert.deepEqual(f.events(), [...saved, 'renderer-save-failed']);
    assert.equal(f.writes.length, 1);
  });
  check('loss while already saving remains serialized', async () => {
    const f = await make();
    const prior = f.manager.save();
    await turn();
    f.edit('second');
    await f.lose();
    f.restore();
    assert.deepEqual(f.writes, ['first']);
    await f.finish();
    await prior;
    assert.deepEqual(f.events(), ['renderer-lost']);
    await f.finish();
    assert.deepEqual(f.events(), ready);
    assert.equal(f.disk(), 'second');
  });
  check('worker fatal error does not begin another copy', async () => {
    const f = await make();
    await f.lose();
    f.edit('after-error');
    f.fatal();
    f.restore();
    await f.finish();
    assert.equal(f.signals.filter(m => m.type === 'error').length, 1);
    assert.deepEqual(f.writes, ['first']);
    assert.deepEqual(f.events(), failed);
  });
  check('message and canvas restoration issue one restart', async () => {
    const f = await make();
    await f.lose();
    f.incoming('renderer-restored');
    f.restore();
    await f.finish();
    f.incoming('renderer-restored');
    await turn();
    assert.deepEqual(f.events(), ready);
  });
  check('early loss before any mount has no native files to copy', async () => {
    const f = await make(true);
    await f.lose();
    f.restore();
    await turn();
    assert.deepEqual(f.writes, []);
    assert.deepEqual(f.events(), ready);
  });
}
