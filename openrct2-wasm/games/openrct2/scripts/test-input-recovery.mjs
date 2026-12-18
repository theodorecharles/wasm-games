// Run with node --experimental-vm-modules --test scripts/test-input-recovery.mjs.
// No native code, media, network, IDBFS or actual browser is used.
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const site = process.env.RCT_SITE || fileURLToPath(new URL('../web/', import.meta.url));
const source = name => readFileSync(resolve(site, name), 'utf8');
const workerJS = source('openrct2-worker.js');
const adapterJS = source('game-adapter.js');
const manifest = JSON.parse(source('wasm-game.json'));
const framework = process.env.OPENRCT2_FRAMEWORK_DIST || '/home/ted/Development/wasm-game-framework/dist';
const frameworkJS = readFileSync(resolve(framework, 'wasm-game-framework.js'), 'utf8');

function target() {
  const handlers = new Map();
  return {
    addEventListener(type, fn) {
      if (!handlers.has(type)) handlers.set(type, []);
      handlers.get(type).push(fn);
    },
    emit(type, event = {}) {
      for (const fn of handlers.get(type) || []) fn(event);
    }
  };
}

async function inputFixture() {
  const window = target();
  const document = { ...target(), hidden: false, documentElement: { dataset: {} } };
  const canvas = {
    ...target(), width: 1280, height: 720, transferControlToOffscreen() { return {}; },
    setPointerCapture(id) { this.captured = id; }
  };
  const messages = [], states = [], audio = [];
  const worker = { ...target(), postMessage(message) { messages.push(message); }, terminate() {} };
  const sandbox = {
    ...window, document, URL, Blob, File, location: { href: 'https://example.test/' },
    Worker: class { constructor() { return worker; } },
    requestAnimationFrame() { return 1; }, cancelAnimationFrame() {},
    setTimeout() { return 1; }, clearTimeout() {}
  };
  const ctx = vm.createContext(sandbox);
  vm.runInContext(frameworkJS, ctx);
  const exports = {
    installationFiles(entries) { return entries.map(entry => [entry.name, entry]); },
    createMainAudioSink() {
      return {
        async resume() { audio.push('resume'); },
        async suspend() { audio.push('suspend'); },
        async close() { audio.push('close'); }
      };
    }
  };
  new vm.Script(adapterJS, {
    async importModuleDynamically(name) {
      assert.ok(['/data-validator.mjs', '/openrct2-audio-bridge.mjs'].includes(name));
      const m = new vm.SyntheticModule(Object.keys(exports), function () {
        for (const [key, value] of Object.entries(exports)) this.setExport(key, value);
      }, { context: ctx });
      await m.link(() => {}); await m.evaluate();
      return m;
    }
  }).runInContext(ctx);
  const adapter = sandbox.WasmGameAdapter;
  const entries = ['Data', 'ObjData', 'Scenarios', 'Tracks'].map(name => ({ name: name + '/empty', file: new Blob() }));
  const host = {
    framework: sandbox.WasmGameFramework, elements: { canvas }, config: manifest, persistence: {},
    shell: { async resumeAudio() {}, resize() {}, setControllerCursor() {} },
    dataClient: { media: { async load() { return { entries }; } } },
    setEngineState(state, options) { states.push([state, options?.message]); },
    showLoading() {}, showRuntime() {}, log() {}, setLoading() {}
  };
  await adapter.init(host);
  const ready = adapter.start(host);
  await new Promise(setImmediate);
  assert.equal(messages[0]?.type, 'start');
  const emit = (type, more) => worker.emit('message', { data: { type, ...more } });
  emit('state', { state: 'gameplay', drawCount: 1 });
  await ready;
  messages.length = audio.length = 0;
  const key = (pressed, extras = {}) => document.emit(pressed ? 'keydown' : 'keyup', {
    code: 'ArrowLeft', key: 'ArrowLeft', preventDefault() {}, ...extras
  });
  const point = { normalizedX: 0.25, normalizedY: 0.75, captured: false };
  const click = (pressed, id = 7, button = 0) => adapter.pointerButton(
    { ...point, canvas, pressed, button }, { pointerId: id, buttons: pressed ? 1 : 0 }
  );
  const pad = (held = true) => adapter.controllerFrame({
    gamepad: { axes: [], buttons: [{ pressed: held }] }, deltaMs: 16
  });
  const edges = () => messages.filter(m => m.type === 'pointer-button' || m.type === 'key')
    .map(m => [m.scancode ?? m.button, m.pressed]);
  return { adapter, window, document, canvas, emit, key, click, pad, point, states, messages, audio, edges };
}

test('captured drag ends once and ignores a second pointer', async () => {
  const { canvas, click, edges } = await inputFixture();
  click(true);
  assert.equal(canvas.captured, 7);
  click(false, 9);
  canvas.emit('lostpointercapture', { pointerId: 9 });
  assert.deepEqual(edges(), [[0, 1]]);
  canvas.emit('lostpointercapture', { pointerId: 7 });
  click(false);
  assert.deepEqual(edges(), [[0, 1], [0, 0]]);
});

test('uncapturable mouse released off canvas ends the drag', async () => {
  const { canvas, click, window, edges } = await inputFixture();
  canvas.setPointerCapture = () => { throw Error('pointer no longer active'); };
  click(true);
  window.emit('pointerup', { pointerId: 7 });
  assert.deepEqual(edges(), [[0, 1], [0, 0]]);
});

test('pointer cancellation preserves keyboard and shared gamepad holds', async () => {
  const { canvas, click, key, pad, edges } = await inputFixture();
  key(true); click(true); pad();
  canvas.emit('pointercancel', { pointerId: 7 });
  assert.deepEqual(edges(), [[80, 1], [0, 1]]);
  pad(false); key(false);
  assert.deepEqual(edges(), [[80, 1], [0, 1], [0, 0], [80, 0]]);
});

test('chorded button transitions arrive on pointermove, ending on the final up', async () => {
  const { adapter, point, click, edges } = await inputFixture();
  click(true);
  for (const buttons of [3, 3, 2])
    adapter.pointerMove(point, { pointerId: 7, buttons });
  click(false, 7, 2);
  assert.deepEqual(edges(), [[0, 1], [2, 1], [0, 0], [2, 0]]);
});

test('a key pressed before composition still releases during composition', async () => {
  const { key, edges } = await inputFixture();
  key(true); key(false, { isComposing: true });
  assert.deepEqual(edges(), [[80, 1], [80, 0]]);
});

test('a shell text field keeps its own keys and releases a prior game hold', async () => {
  const { key, edges } = await inputFixture();
  const field = { target: { isContentEditable: true }, preventDefault() { assert.fail('shell consumed key'); } };
  key(true); key(false, field); key(true, field);
  assert.deepEqual(edges(), [[80, 1], [80, 0]]);
});

test('a late repeat after blur cannot re-latch a released key', async () => {
  const { key, window, edges } = await inputFixture();
  key(true); window.emit('blur'); key(true, { repeat: true });
  assert.deepEqual(edges(), [[80, 1], [80, 0]]);
  key(true); key(true, { repeat: true }); key(false);
  assert.deepEqual(edges().slice(-3), [[80, 1], [80, 1], [80, 0]]);
});

test('late input cannot resume a hidden page before pageshow', async () => {
  const t = await inputFixture();
  t.window.emit('pagehide', { persisted: true });
  t.key(true); t.click(true); t.pad();
  t.adapter.pointerMove(t.point);
  t.canvas.emit('wheel', { deltaX: 1, deltaY: 0, preventDefault() {} });
  assert.deepEqual(t.messages.map(m => m.type), ['persist']);
  t.window.emit('pageshow', { persisted: true });
  t.key(true); t.key(false);
  assert.deepEqual(t.edges(), [[80, 1], [80, 0]]);
});

test('surface recovery cannot resume audio while the page is in the back-forward cache', async () => {
  const { window, emit, audio } = await inputFixture();
  emit('surface-lost'); window.emit('pagehide', { persisted: true }); emit('surface-restored');
  assert.ok(!audio.includes('resume'));
  window.emit('pageshow', { persisted: true });
  assert.equal(audio.filter(x => x === 'resume').length, 1);
});

test('a fatal loss reaches the shell with a reason and cannot revive on a late restore', async () => {
  const { adapter, emit, states } = await inputFixture();
  const text = 'OpenRCT2 could not restore the display. Reload to try again.';
  emit('surface-lost'); emit('error', { text });
  assert.deepEqual(states.at(-1), ['crashed', text]);
  emit('surface-restored');
  adapter.contextRestored();
  assert.equal(adapter.readEngineState(), 'crashed');
});

function workerFixture() {
  const input = [], events = [], timers = new Map(), resized = [], persistence = [];
  class OffscreenCanvas {
    constructor(width, height) { Object.assign(this, target(), { width, height }); }
    getContext() {
      return {
        createImageData: (w,h) => ({ data: new Uint8Array(w*h*4) }),
        putImageData() {}, drawImage() {}
      };
    }
  }
  const display = new OffscreenCanvas(8, 8);
  const sandbox = {
    ...target(), display, OffscreenCanvas, performance: { now: () => 100 },
    postMessage: message => events.push(message.type),
    fakePersistence: {
      markDirty() { persistence.push('dirty'); },
      async save() { persistence.push('save'); }
    },
    setTimeout(fn, delay) { assert.equal(delay, 15000); timers.set(fn, delay); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    fakeNative: {
      _OpenRCT2Wasm_Key: (scan, down) => input.push([scan, down]),
      _OpenRCT2Wasm_PointerButton: (button, down) => input.push([button, down]),
      _OpenRCT2Wasm_PointerMove: () => input.push('move'),
      _OpenRCT2Wasm_PointerWheel: () => input.push('wheel'),
      ccall: () => input.push('text'),
      _OpenRCT2Wasm_Resize: (w,h) => resized.push([w,h])
    }
  };
  sandbox.self = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(workerJS, sandbox);
  vm.runInContext('runtime = fakeNative; surface = display; self.screen = {}; installEventShims(display); watchSurface(display);', sandbox);
  vm.runInContext('persistenceManager = fakePersistence', sandbox);
  const draw = (n = 4) => {
    sandbox.presentPixels(new Uint8Array(n*n*4), n, n);
    return vm.runInContext('presentation?.buffer', sandbox);
  };
  return { display, scaler: draw(), input, draw, events, timers, resized, persistence,
    due: sandbox.frameDue, send: data => sandbox.emit('message', { data }) };
}

test('scaling context loss pauses and rebuilds the buffer', () => {
  const t = workerFixture();
  t.scaler.emit('contextlost'); t.scaler.emit('contextlost');
  assert.deepEqual(t.events, ['surface-lost']);
  assert.equal(t.due(), false);
  t.scaler.emit('contextrestored');
  assert.deepEqual(t.events, ['surface-lost', 'surface-restored']);
  assert.equal(t.due(), true);
  assert.notEqual(t.draw(), t.scaler);
  assert.equal(t.timers.size, 0);
});

for (const order of [['display', 'scaler'], ['scaler', 'display']]) {
  test('overlapping losses fully recover in order ' + order.join(', '), () => {
    const t = workerFixture();
    for (const name of order) t[name].emit('contextlost');
    assert.equal(t.timers.size, 1);
    t[order[0]].emit('contextrestored');
    assert.equal(t.due(), false);
    assert.deepEqual(t.events, ['surface-lost']);
    t[order[1]].emit('contextrestored');
    assert.deepEqual(t.events, ['surface-lost', 'surface-restored']);
    assert.equal(t.timers.size, 0);
  });
}

test('discarded scaling buffers cannot interrupt later frames', () => {
  const t = workerFixture();
  t.draw(2); t.scaler.emit('contextlost'); t.scaler.emit('contextrestored');
  assert.deepEqual(t.events, []);
  assert.equal(t.timers.size, 0);
});

test('scaling restoration timeout cannot be reversed by a late restore', () => {
  const t = workerFixture();
  t.scaler.emit('contextlost');
  assert.equal(t.timers.size, 1);
  t.timers.keys().next().value();
  t.scaler.emit('contextrestored');
  assert.deepEqual(t.events, ['surface-lost', 'error']);
  assert.equal(t.due(), false);
});

test('only release edges pass to the native queue during loss', () => {
  const t = workerFixture();
  t.display.emit('contextlost');
  for (const pressed of [1, 0]) {
    t.send({ type: 'key', pressed, scancode: 80 });
    t.send({ type: 'pointer-button', button: 0, pressed, normalizedX: 0.2, normalizedY: 1 });
  }
  t.send({ type: 'pointer-move', normalizedX: 0, normalizedY: 1 });
  t.send({ type: 'pointer-wheel', deltaY: 1 });
  t.send({ type: 'text-input', text: 'x' });
  assert.deepEqual(t.input, [[80, 0], [0, 0]]);
});

test('persistence can still flush while the display is suspended', () => {
  const t = workerFixture();
  t.display.emit('contextlost');
  t.send({ type: 'persist' });
  assert.deepEqual(t.persistence, ['dirty', 'save']);
  assert.equal(t.due(), false);
});

test('the latest resize is applied once after the display recovers', () => {
  const t = workerFixture();
  t.display.emit('contextlost');
  t.send({ type: 'resize', width: 900, height: 640 });
  t.send({ type: 'resize', width: 1024, height: 720 });
  assert.deepEqual(t.resized, []);
  t.display.emit('contextrestored');
  assert.deepEqual(t.resized, [[1024, 720]]);
});
