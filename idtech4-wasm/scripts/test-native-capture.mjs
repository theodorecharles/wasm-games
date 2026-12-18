#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import vm from 'node:vm';

assert.ok(process.argv[2], 'Supply the isolated capture-enabled site.');
const site = path.resolve(process.argv[2]);

// Initialize the real linked WebAssembly module and run its generated EM_ASM
// reporting functions. No media, native main, DOM, GL or pointer lock here.
async function inspect(engine) {
  const source = fs.readFileSync(path.join(site, engine + '.js'), 'utf8');
  const bytes = fs.readFileSync(path.join(site, engine + '.wasm'));
  const messages = [];
  let ready, failed;
  const initialization = new Promise((resolve, reject) => { ready = resolve; failed = reject; });
  const Module = {
    noInitialRun: true,
    onRuntimeInitialized: ready,
    onAbort: failed,
    instantiateWasm(imports, receive) {
      WebAssembly.instantiate(bytes, imports)
        .then(({instance, module}) => receive(instance, module)).catch(failed);
      return {};
    }
  };
  const scope = {
    Module, WebAssembly, TypeError,
    WorkerGlobalScope: function () {},
    location: {href: 'https://idtech4.test/' + engine + '.js'},
    URL, TextDecoder, TextEncoder, console, performance, crypto: globalThis.crypto,
    setTimeout, clearTimeout, setInterval, clearInterval,
    postMessage(message) { messages.push(message); },
    navigator: {hardwareConcurrency: 1},
    addEventListener() {}, removeEventListener() {}
  };
  scope.self = scope;
  vm.createContext(scope);
  vm.runInContext(source, scope, {filename: engine + '.js'});
  await initialization;
  const asm = Object.values(vm.runInContext('ASM_CONSTS', scope));
  const find = signature => {
    const functions = asm.filter(callback => callback.toString().includes(signature));
    assert.equal(functions.length, 1, `${engine}: expected one ${signature} reporter`);
    return functions[0];
  };
  const signal = find('capture-intent');
  const state = find('cinematic');
  assert.equal(typeof Module.callMain, 'function');
  if (typeof Module._ID4WASM_BrowserPreferences === 'function') {
    const transfer = find('idtech4PlayerName');
    const readback = find('native-preferences');
    // Use the engine's own UTF-8 conversion on a scratch buffer. Native
    // cvars require a running game and are covered by separate fixture tests.
    Module.idtech4PlayerName = 'Browser Marine';
    const memory = vm.runInContext('HEAPU8', scope);
    const pointer = memory.length - 64;
    const saved = memory.slice(pointer);
    try {
      transfer(pointer, 32);
      assert.equal(new TextDecoder().decode(memory.subarray(pointer, pointer + 14)), Module.idtech4PlayerName);
      assert.equal(memory[pointer + 14], 0);
    } finally {
      memory.set(saved, pointer);
    }
    readback(2, 0, 4, 1);
    assert.deepEqual({...messages.at(-1)}, {type: 'native-preferences', level: 2, skipBump: 0, anisotropy: 4, nameApplied: true});
  } else if (process.env.IDTECH4_REQUIRE_PREFERENCES === '1') {
    assert.fail(engine + ': native preferences missing');
  }
  for (const [index, action] of ['map', 'join', 'resume'].entries()) {
    signal(index + 1);
    assert.deepEqual({...messages.at(-1)}, {type: 'capture-intent', action});
  }
  const cases = [[0, 'menu', 'menu'], [5, 'loading', 'cinematic'], [1, 'gameplay', 'gameplay'], [2, 'paused', 'menu']];
  if (engine.startsWith('dhewm3-')) {
    state(5, 0, 1);
    assert.equal(messages.at(-1).cinematicKind, 'intro');
    state(5, 0, 0);
    assert.equal(messages.at(-1).cinematicKind, 'scene');
  }
  if (engine.startsWith('openQ4')) cases.push([4, 'paused', 'continue']);
  if (engine === 'prey06' && state.toString().includes('cinematicKind')) {
    state(5, 0);
    assert.equal(messages.at(-1).cinematicKind, 'scene');
    state(3, 1);
    assert.equal(messages.at(-1).resumeAvailable, true);
    cases.push([6, 'loading', 'loading'], [3, 'paused', 'console']);
  }
  if (engine === 'dhewm3-base') cases.push([6, 'loading', 'connecting']);
  for (const [id, expected, mode] of cases) {
    state(id, 0);
    const published = messages.at(-1);
    assert.equal(published.type, 'engine-state');
    assert.equal(published.state, expected);
    assert.equal(published.inputMode, mode);
  }
  return {engine, sha256: crypto.createHash('sha256').update(bytes).digest('hex'), initialized: true,
    menuSignals: 3, nativeStateCases: cases.length};
}

const checks = [];
const all = ['dhewm3-base', 'dhewm3-roe', 'prey06', 'openQ4-client_wasm32'];
const selected = process.argv.slice(3);
for (const engine of selected.length ? selected : all) {
  assert.ok(all.includes(engine), 'Unknown capture target');
  checks.push(await inspect(engine));
}
console.log(JSON.stringify({scope: 'Native module initialization and generated EM_ASM callbacks only', checks}, null, 2));
