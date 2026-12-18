#!/usr/bin/env node
'use strict';

// Exercise the generated modules without calling main, loading owner files or
// opening a browser. The real Emscripten FS feeds a stub persistence manager.
const assert = require('node:assert/strict');
const { webcrypto } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const directory = process.argv[2] || path.join(__dirname, '../.work/build/dist');
const read = (name, encoding) => fs.readFileSync(path.join(directory, name), encoding);
const manifest = JSON.parse(read('wasm-game.json', 'utf8'));

async function exercise(target) {
  const variant = target.split('-')[0];
  const root = manifest.variants[variant].persistence.root;
  const canvas = { style: {}, addEventListener() {} };
  const document = {
    currentScript: { src: 'https://test.invalid/' + target + '.js' },
    documentElement: { dataset: {} }, body: {}, addEventListener() {}, getElementById: () => canvas,
    createElement() { return {}; },
    head: {
      appendChild(script) {
        assert.equal(script.src, '/adapters/' + variant + '.js');
        sandbox.WasmGameAdapter = { start() {}, init(_ctx, session) { session.attach(Module); } };
        queueMicrotask(script.onload);
      }
    }
  };
  const binary = read(target + '.wasm');
  assert.ok(WebAssembly.validate(binary), target);
  const Module = {
    noInitialRun: true, canvas,
    getPreloadedPackage: () => Uint8Array.from(read(target + '.data')).buffer
  };
  const sandbox = {
    Module, document, console, location: { href: document.currentScript.src, pathname: '/' }, navigator: {},
    async fetch(url) {
      assert.ok(url.endsWith('.wasm'), url);
      return new Response(binary, { headers: { 'Content-Type': 'application/wasm' } });
    },
    WasmGameFramework: { publicUrl: url => url },
    URL, performance, crypto: webcrypto, TextEncoder, TextDecoder, WebAssembly,
    ArrayBuffer, Uint8Array, setTimeout, clearTimeout, setInterval, clearInterval,
    addEventListener() {}, removeEventListener() {}
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  const load = filename => vm.runInContext(read(filename, 'utf8'), sandbox, { filename });
  const deadline = setTimeout(() => { throw new Error(target + ' timed out during initialization'); }, 30000);
  try {
    await new Promise((resolve, reject) => {
      Module.onRuntimeInitialized = resolve;
      Module.onAbort = reject;
      load(target + '.js');
    });
  } finally {
    clearTimeout(deadline);
  }
  const { FS } = Module;
  assert.ok(FS.filesystems.IDBFS);
  assert.equal(typeof Module.pauseMainLoop, 'function');
  const count = Module._Build_WasmInputFrameCount();
  Module._Build_WasmKeyEvent(0x11, 1);
  Module._Build_WasmKeyEvent(0x11, 0);
  Module._Build_WasmInputFrame();
  Module._Build_WasmControllerFrame(1, 3, -1, 0);
  Module._Build_WasmInputFrame();
  Module._Build_WasmControllerFrame(0, 0, 0, 0);
  assert.equal(Module._Build_WasmInputFrameCount(), count + 2);
  assert.equal(Module._Build_WasmPresentedFrames(), 0);
  if (variant === 'duke3d') assert.equal(typeof Module._Duke_WasmAdvanceReady, 'function');
  for (const targetFps of manifest.variants[variant].fpsTargets) {
    for (const hz of [60, 120, 144, 240]) {
      Module._Build_WasmSetFpsTarget(targetFps);
      assert.equal(Module._Build_WasmFpsTarget(), targetFps);
      let accepted = 0;
      for (let frame = 0; frame < 10 * hz; frame++) {
        accepted += Module._Build_WasmBeginFrame(frame * 1000 / hz);
      }
      assert.equal(accepted, 10 * Math.min(targetFps, hz), targetFps + ' FPS at ' + hz + ' Hz');
      assert.equal(Module._Build_WasmBeginFrame(60000), 1, 'resume promptly after suspension');
      assert.equal(Module._Build_WasmBeginFrame(60001), 0, 'no catch-up burst');
    }
  }
  Module._Build_WasmSetFpsTarget(0);
  assert.equal(Module._Build_WasmBeginFrame(60002), 1);
  for (const value of [1, 0]) {
    Module._Build_WasmSetReducedDetail(value);
    assert.equal(Module._Build_WasmReducedDetail(), value);
  }
  for (const axis of [0, 1, 8192, 16384, 24576, 32767, 99999, 0]) {
    Module._Build_WasmMove(axis, -axis);
    for (const speed of [40, 80, 1024, 2048]) {
      const amount = Math.round(Math.min(32767, axis) * speed / 32767);
      assert.equal(Module._Build_WasmMovement(0, speed), amount);
      assert.equal(Module._Build_WasmMovement(1, speed), -amount || 0);
    }
  }

  const writes = [];
  FS.mkdirTree(root);
  FS.chdir(root);
  load('game-adapter.js');
  await sandbox.WasmGameAdapter.init({
    variant, log: console.error,
    persistence: {
      root, markDirty() { writes.push('dirty'); },
      async save() { writes.push('save'); return [true]; }
    }
  });
  const name = variant === 'blood' ? 'game0001.sav' : 'save0001.esv';
  FS.writeFile(name, new Uint8Array([1, 2, 3]));
  FS.readFile(name);
  await new Promise(setImmediate);
  assert.deepEqual(writes, ['dirty', 'save']);
  assert.equal(document.documentElement.dataset.buildSaveCommitted, '1');
  FS.writeFile(name + '_tmp', new Uint8Array([4, 5, 6]));
  assert.equal(writes.length, 2);
  FS.rename(name + '_tmp', name);
  FS.unlink(name);
  await new Promise(setImmediate);
  assert.deepEqual(writes, ['dirty', 'save', 'dirty', 'save', 'dirty', 'save']);
  assert.equal(document.documentElement.dataset.buildSaveCommitted, '3');
  assert.equal(document.documentElement.dataset.buildSaveState, 'saved');
  console.log(target + ' passed initialization, analog movement, pacing, detail levels and Emscripten FS save hooks.');
}

(async () => {
  for (const target of ['blood', 'duke3d', 'blood-modernized', 'duke3d-modernized']) await exercise(target);
})().catch(error => { console.error(error); process.exitCode = 1; });
