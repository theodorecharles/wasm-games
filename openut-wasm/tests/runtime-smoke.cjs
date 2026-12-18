'use strict';

// Instantiate the real worker build without creating a display or starting
// the native loop. This exercises the release JS, data and Wasm as a unit.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const fs = require('node:fs');
const { performance } = require('node:perf_hooks');
const { webcrypto: crypto } = require('node:crypto');

async function smoke(dir) {
  const wasm = fs.readFileSync(path.join(dir, 'openut.wasm'));
  const data = fs.readFileSync(path.join(dir, 'openut.data'));
  const script = fs.readFileSync(path.join(dir, 'openut.js'), 'utf8');
  const world = {
    WorkerGlobalScope: {}, importScripts() {},
    location: { href: 'https://example.invalid/openut.js', pathname: '/openut.js' },
    navigator: { userAgent: 'vm' }, URL, console, TextEncoder, TextDecoder, crypto, performance,
    setTimeout, clearTimeout, queueMicrotask
  };
  world.self = world;
  vm.runInNewContext(script, world, { filename: 'openut.js' });
  const mod = await world.OPENUT({
    noInitialRun: true,
    getPreloadedPackage: () => data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength),
    instantiateWasm(imports, receive) {
      const module = new WebAssembly.Module(wasm);
      const instance = new WebAssembly.Instance(module, imports);
      receive(instance, module);
      return instance.exports;
    }
  });

  const { FS } = mod;
  const root = '/save/openut-wasm';
  FS.mkdirTree('/game/System');
  FS.mkdirTree(root + '/config');
  FS.mkdirTree(root + '/Save');
  FS.symlink(root + '/Save', '/game/Save');
  FS.writeFile(root + '/config/SE-User.ini', '[Engine.Input]\nW=MoveForward\n');
  FS.symlink(root + '/config/SE-User.ini', '/game/System/SE-User.ini');
  FS.writeFile('/game/System/SE-User.ini', '[Engine.Input]\nW=Jump\n');
  const stream = FS.open('/game/Save/Save1.usa', 'w');
  assert.equal(FS.getPath(stream.node), root + '/Save/Save1.usa');
  FS.write(stream, new Uint8Array([1, 2]), 0, 2);
  FS.close(stream);
  assert.deepEqual([...FS.readFile(root + '/Save/Save1.usa')], [1, 2]);
  assert.equal(FS.readFile(root + '/config/SE-User.ini', { encoding: 'utf8' }), '[Engine.Input]\nW=Jump\n');

  const read = () => JSON.parse(mod.ccall('Openut_DebugState', 'string', [], []));
  assert.equal(mod.ccall('Openut_RuntimeState', 'number', [], []), 0);
  assert.equal(read().running, false);
  for (const fps of [30, 60, 120]) {
    mod.ccall('Openut_SetFrameRate', null, ['number'], [fps]);
    assert.equal(read().targetFps, fps);
  }
  mod.ccall('Openut_FlushSettings', null, [], []);
  console.log('Release worker bootstrap, configuration and slot symlinks, native FPS and settings exports passed.');
}

smoke(process.argv[2]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
