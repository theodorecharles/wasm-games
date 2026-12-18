'use strict';

// Offline contract tests. No native client, WebGL context, or real archive is opened.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const dir = path.resolve(process.argv[2]);
const frameworkRoot = path.resolve(process.argv[3] || process.env.COD2_WASM_FRAMEWORK_DIR ||
  path.join(require('node:os').homedir(), 'Development/wasm-game-framework'));
const dist = path.join(frameworkRoot, 'dist');
const installed = require('./preview-framework')(frameworkRoot);
const frameworkSource = fs.readFileSync(path.join(dist, 'wasm-game-framework.js'), 'utf8');
const { createPwaManifest, createSiteServiceWorkerSource } = require(path.join(frameworkRoot, 'server/pwa.js'));
const { publicDocument } = require(path.join(frameworkRoot, 'server/public-path.js'));
const source = name => fs.readFileSync(path.join(dir, name), 'utf8');
const manifest = JSON.parse(source('wasm-game.json'));
assert.deepEqual(JSON.parse(source('wasm-game-framework.json')), installed);
new vm.Script(fs.readFileSync(path.join(dist, 'wasm-game-bootstrap.js'), 'utf8'));
const data = JSON.parse(source('wasm-game-data.json'));
const variant = 'cod2-mp';
const scripts = ['game-adapter.js', 'cod2-worker.js', 'cod2.js'];
const files = data.variants[variant].files;
assert.equal(manifest.runtimeReady, false);
assert.equal(manifest.runtimeStatus, 'development-preview');
assert.equal(files.length, 28);
assert.equal(files.reduce((n, entry) => n + entry.size, 0), 3685129248);
assert.deepEqual(fs.readdirSync(dir).sort(), [
  ...scripts, 'cod2.wasm', 'cod2-diagnostic.svg', 'wasm-game-data.json', 'wasm-game.json', 'wasm-game-framework.json'
].sort());
for (const name of scripts) new vm.Script(source(name), { filename: name });
const bytes = fs.readFileSync(path.join(dir, 'cod2.wasm'));
const wasm = new WebAssembly.Module(bytes);
const contracts = require('../games/cod2-mp/callbacks.json');
const callbacks = require('./check-callbacks')(bytes, contracts, wasm);
const imports = new Set(WebAssembly.Module.imports(wasm).map(item => item.name));
const exportsList = new Set(WebAssembly.Module.exports(wasm).map(item => item.name));
for (const item of ['Cod2_ReportFrame', 'Cod2_StretchRaw', 'Cod2_ConfigureCanvas', 'Cod2_ReadCanvasSize', 'sendAudio']) assert.ok(imports.has(item), item);
assert.ok(exportsList.has('cod2_push_input'));
assert.ok(exportsList.has('cod2_join_managed'));
const glue = source('cod2.js');
const vertexCapacity = /\bMAX_TEMP_BUFFER_SIZE:\s*(\d+)\b/.exec(glue);
assert.ok(vertexCapacity && Number(vertexCapacity[1]) >= 65536 * 64,
  'FULL_ES2 must handle a 64-byte vertex at any 16-bit world index');
for (const item of ['IDBFS', 'WORKERFS', 'FileReaderSync', 'createCod2Client', 'prepareClientRenderer', 'GL.createContext']) {
  assert.ok(glue.includes(item), item);
}
assert.ok(!glue.includes('NODEFS.mount'));
assert.ok(source('game-adapter.js').includes('function createCod2Audio('));

function testArchiveCache() {
  const events = [];
  const ctx = vm.createContext({ performance, URL, self: {
    addEventListener() {}, postMessage(event) { events.push(event); }
  } });
  vm.runInContext(source('cod2-worker.js'), ctx);
  for (const state of [0, 1, 2, 3, 4]) {
    const flags = ctx.frameFlags(state);
    assert.equal(flags.active, state === 1);
    assert.equal(flags.cinematic, state === 2);
    assert.equal(flags.menuReady, state === 3);
  }
  ctx.output('R_InitRenderTargets[cod2-stage] Creating render targets');
  assert.equal(events[0].text, 'R_InitRenderTargets');
  assert.equal(events[1].type, 'status');
  assert.equal(events[1].text, 'Creating render targets');
  assert.match(events[2].text, /startup .*Creating render targets/);
  assert.equal(ctx.managedSocket('http://127.0.0.1:28266/cod2-worker.js').url, 'ws://127.0.0.1:28266/ws');
  assert.equal(ctx.managedSocket('https://site.test/prefix/cod2-worker.js?q=1').url, 'wss://site.test/prefix/ws');
  assert.throws(() => ctx.managedSocket('file:///games/cod2-worker.js'), /HTTP game origin/);
  const pageSize = 128 * 1024;
  const size = 130 * pageSize + 11;
  function fixture(seed) {
    return { size, stream_ops: {
      read(stream, buffer, offset, length, position) {
        if (seed === -1) return 0;
        for (let i = 0; i < length; ++i) buffer[offset + i] = (position + i + seed) % 251;
        return length;
      }
    } };
  }
  const nodes = { 'a.iwd': fixture(0), 'b.iwd': fixture(1), 'bad.iwd': fixture(-1) };
  const archives = Object.keys(nodes).map(name => ({ name }));
  const progress = [];
  const stats = ctx.cacheArchiveReads({
    lookupPath(path) { return { node: nodes[path.slice('/game/main/'.length)] }; }
  }, archives, (count, name) => progress.push([count, name]));
  function check(name, position, length) {
    const data = new Uint8Array(length + 2).fill(255);
    const count = nodes[name].stream_ops.read({}, data, 1, length, position);
    assert.equal(count, Math.max(0, Math.min(length, size - position)));
    assert.equal(data[0], 255);
    assert.equal(data[count + 1], 255);
    for (let i = 0; i < count; ++i) {
      assert.equal(data[i + 1], (position + i + Number(name === 'b.iwd')) % 251);
    }
  }
  check('a.iwd', 0, 5);
  check('a.iwd', 0, 4);
  assert.equal(stats.fills, 1);
  check('b.iwd', 0, 7);
  check('a.iwd', pageSize - 13, 37);
  assert.equal(stats.fills, 3);
  for (let i = 2; i < 130; ++i) check('a.iwd', i * pageSize + 1, 3);
  check('a.iwd', size - 4, 18);
  check('a.iwd', size + 1, 5);
  check('a.iwd', 0, 7);
  assert.equal(stats.fills, 133);
  assert.deepEqual(progress, [[1, 'a.iwd'], [2, 'b.iwd']]);
  assert.throws(() => check('bad.iwd', 0, 1), /Short archive read/);
}

function testNativeJoinGate() {
  const events = [];
  const self = { addEventListener() {}, postMessage: value => events.push(value) };
  const ctx = vm.createContext({ self, performance, URL });
  vm.runInContext(source('cod2-worker.js'), ctx);
  const send = () => self.onmessage({ data: { type: 'join-managed' } });
  send();
  assert.equal(vm.runInContext('joinPending', ctx), false);
  vm.runInContext('managed = true; ready = true;', ctx);
  send();
  assert.equal(vm.runInContext('joinPending', ctx), true);
  assert.equal(vm.runInContext('joining', ctx), false);
  assert.equal(events.length, 0);
  // A real native socket is required even once profile selection completes.
  vm.runInContext('profileReady = true; client = { _cod2_join_managed: () => 0 }; requestManagedJoin()', ctx);
  assert.match(events.find(event => event.type === 'error').message, /native datagram socket/);
  assert.equal(events.some(event => event.text?.includes('Native managed connection requested')), false);
}

async function rejectInvalidArchives(archives, expected) {
  const received = [];
  const self = { addEventListener() {}, postMessage: value => received.push(value) };
  const ctx = vm.createContext({
    self, performance, Blob, OffscreenCanvas: class { constructor() { assert.fail('Created a canvas for invalid archives'); } },
    FileReaderSync: class {}, importScripts() { assert.fail('Loaded client for invalid archives'); }
  });
  vm.runInContext(source('cod2-worker.js'), ctx);
  self.onmessage({ data: { type: 'start', archives } });
  await new Promise(resolve => setImmediate(resolve));
  if (received[0]?.type === 'log') received.shift();
  assert.equal(received.length, 1);
  assert.equal(received[0].type, 'error');
  assert.match(received[0].message, expected);
}

async function verifyServerWake(prefix) {
  const location = new URL(prefix + '?game=' + variant, 'http://127.0.0.1:28266');
  const target = { variant, map: 'mp_toujane' };
  const requests = [];
  let state = 'stopped';
  let map = target.map;
  const ctx = vm.createContext({
    WASM_GAME_BASE_PATH: prefix, URL, location, setTimeout, clearTimeout,
    async fetch(input, init) {
      const url = new URL(input, location);
      assert.equal(url.origin, location.origin);
      assert.equal(init.credentials, 'same-origin');
      requests.push(url.pathname);
      if (url.pathname === prefix + 'status') {
        assert.equal(init.cache, 'no-store');
        return Response.json({ ...target, state, map });
      }
      assert.equal(url.pathname, prefix + 'wake');
      assert.equal(init.method, 'POST');
      assert.equal(init.headers['content-type'], 'application/json');
      assert.deepEqual(JSON.parse(init.body), target);
      state = 'running';
      return Response.json({ ...target, state, map });
    }
  });
  vm.runInContext(frameworkSource, ctx, { filename: 'wasm-game-framework.js' });
  vm.runInContext(source('game-adapter.js'), ctx);
  const wake = vm.runInContext('wakeCod2Server', ctx);
  const options = { variant, framework: ctx.WasmGameFramework, log() {} };
  assert.equal((await wake(options)).map, target.map);
  assert.equal((await wake(options)).state, 'running');
  assert.deepEqual(requests, [prefix + 'status', prefix + 'wake', prefix + 'status']);
  const createJoin = vm.runInContext('createCod2Join', ctx);
  const messages = [], errors = [];
  const worker = { postMessage: message => messages.push(message.type) };
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const session = createJoin(options, worker, () => true, error => errors.push(error));
  state = 'sleeping';
  requests.length = 0;
  session({ cinematic: true });
  session({ menuReady: false });
  await settle();
  assert.deepEqual(requests, [prefix + 'status', prefix + 'wake']);
  assert.deepEqual(messages, []);
  session({ menuReady: true });
  session({ menuReady: true });
  assert.deepEqual(messages, ['join-managed']);
  const second = createJoin(options, worker, () => true, error => errors.push(error));
  second({ menuReady: true });
  second({ menuReady: false });
  await settle();
  assert.deepEqual(messages, ['join-managed']);
  second({ menuReady: true });
  assert.deepEqual(messages, ['join-managed', 'join-managed']);
  assert.deepEqual(errors, []);
  const offOrigin = { ...options, framework: { ...options.framework,
    publicUrl: path => 'https://elsewhere.invalid' + path } };
  await assert.rejects(wake(offOrigin), /share the game origin/);
  map = 'different_map';
  await assert.rejects(wake(options), /different configuration/);
}

async function verifyFailureHandling(prefix, managed = false) {
  const origin = 'http://127.0.0.1:28265';
  const location = new URL(prefix + '?game=' + variant, origin);
  if (managed) location.searchParams.set('join', 'managed');
  const stream = [];
  const fixture = structuredClone(data);
  const payload = Buffer.from([80, 75, 3, 4, 99]);
  const crypto = require('node:crypto');
  const digest = crypto.createHash('sha256').update(payload).digest('hex');
  for (const entry of fixture.variants[variant].files) {
    entry.size = payload.length;
    entry.sha256 = digest;
  }
  let fetched = 0;
  const canvas = new EventTarget();
  Object.assign(canvas, { width: 1024, height: 768, getContext: () => ({}) });
  class FailureWorker {
    constructor(url) {
      assert.equal(url, prefix + 'cod2-worker.js');
    }
    postMessage(message) {
      assert.equal(message.type, 'start');
      assert.equal(message.managed, managed);
      assert.equal(message.archives.length, 28);
      for (const [i, archive] of message.archives.entries()) {
        assert.equal(archive.data.size, payload.length);
        assert.equal(archive.name, files[i].name);
      }
      stream.push('posted');
      queueMicrotask(() => this.onmessage({ data: { type: 'error', message: 'fixture: startup stopped' } }));
    }
    terminate() { stream.push('terminated'); }
  }
  const scope = vm.createContext({
    Worker: FailureWorker, OffscreenCanvas: class {}, AbortController, setTimeout, clearTimeout,
    window: new EventTarget(), WASM_GAME_BASE_PATH: prefix, URL, location,
    Blob, File: require('node:buffer').File, Response, Uint8Array, ArrayBuffer,
    crypto: crypto.webcrypto, TextEncoder, TextDecoder, structuredClone,
    async fetch(input) {
      const url = new URL(input, location);
      assert.equal(url.origin, origin);
      if (url.pathname === prefix + 'wasm-game-data.json') return Response.json(fixture);
      assert.equal(url.searchParams.get('variant'), variant);
      if (url.pathname === prefix + 'game-data/status') {
        return Response.json({ ready: true, variant, files: files.map(file => ({ ...file, valid: true })) });
      }
      assert.ok(files.some(file => url.pathname === prefix + 'game-data/files/' + file.key), url.pathname);
      fetched++;
      return new Response(payload, { headers: { 'content-length': String(payload.length) } });
    }
  });
  vm.runInContext(frameworkSource, scope, { filename: 'wasm-game-framework.js' });
  vm.runInContext(source('game-adapter.js'), scope);
  const framework = scope.WasmGameFramework;
  // A 4:3 menu centered inside a 1920x1080 surface still uses 640x480 UI units.
  const point = (x, y) => framework.mapPointerPoint({ width: 1920, height: 1080 },
    x, y, manifest.pointerWidth, manifest.pointerHeight, { fit: manifest.pointerFit });
  assert.equal(point(960, 540).x, 320);
  assert.equal(point(960, 540).y, 240);
  assert.equal(point(239, 540).inside, false);
  assert.equal(point(240, 0).x, 0);
  assert.equal(point(1680, 1080).y, 480);
  assert.equal(Math.round(point(836, 632).x), 265);
  assert.equal(Math.round(point(836, 632).y), 281);
  const adapter = scope.WasmGameAdapter;
  assert.ok(framework.validateAdapterContract(manifest, adapter).valid);
  assert.equal(framework.publicUrl('/cod2-worker.js'), prefix + 'cod2-worker.js');
  const shell = publicDocument(fs.readFileSync(path.join(dist, 'index.html'), 'utf8'), prefix);
  assert.ok(shell.includes(prefix + 'shared-shell/wasm-game-bootstrap.js'));
  const pwa = createPwaManifest({ selected: { ...manifest.variants[variant], id: variant }, url: location, basePath: prefix });
  assert.equal(pwa.start_url, prefix + '?game=' + variant);
  const sw = await createSiteServiceWorkerSource({
    version: installed.version, siteRoot: dir, shellRoot: dist, variant, basePath: prefix
  });
  new vm.Script(sw);
  assert.ok(sw.includes(installed.javascriptSha256) && sw.includes(installed.bootstrapSha256));
  const context = {
    framework, dataClient: framework.createContainerDataClient({ variant }),
    variant, elements: { canvas },
    setEngineState(value) { stream.push(value); },
    showRuntime() { assert.fail('Runtime shown before a frame was presented'); },
    log() {}, setLoading() {}
  };
  await adapter.init(context);
  assert.equal(adapter.readEngineState(), 'launcher');
  const first = adapter.start(context);
  assert.equal(adapter.start(context), first);
  await assert.rejects(first, /fixture: startup stopped/);
  assert.equal(fetched, 28);
  assert.equal(adapter.readEngineState(), 'crashed');
  assert.deepEqual(stream, ['loading', 'posted', 'terminated', 'crashed']);
  await assert.rejects(adapter.start(context), /fixture: startup stopped/);
  assert.equal(stream.filter(event => event === 'terminated').length, 2);
}

(async () => {
  testArchiveCache();
  testNativeJoinGate();
  const archives = files.map(item => ({ name: item.name, data: new Blob(['x']) }));
  await rejectInvalidArchives([], /Expected 28/);
  await rejectInvalidArchives([archives[1], ...archives.slice(1)], /duplicate/);
  await rejectInvalidArchives([{ ...archives[0], name: '../bad.iwd' }, ...archives.slice(1)], /Invalid/);
  for (const prefix of ['/', '/cod2/', '/games/cod2-mp/']) await verifyFailureHandling(prefix);
  await verifyFailureHandling('/games/cod2-mp/', true);
  for (const prefix of ['/', '/games/cod2-mp/']) await verifyServerWake(prefix);
  console.log('Checked ' + callbacks + ' linked renderer, worker and UI callback signatures');
  console.log('CoD2 checkout framework, PWA, managed wake, archive caching and validation, prefix, startup-failure and retry contracts passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
