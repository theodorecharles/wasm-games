'use strict';

// Validate the linked pair before packaging. No browser, SDL window, save
// mount or owner data is needed until the game actually calls main.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(process.argv[2] || path.join(__dirname,'../web'));

async function check() {
  const read = name => fs.readFileSync(path.join(root,name));
  const object = new WebAssembly.Module(read('libobject.so'));
  assert.ok(WebAssembly.Module.exports(object).some(entry =>
    entry.kind === 'function' && entry.name === 'ObjectDLLSetup'), 'Missing NOLF2 ObjectDLL entry point.');
  const createEngine = require(path.join(root,'nolf2_engine.js'));
  const engine = await createEngine({
    noInitialRun:true,
    wasmBinary:read('nolf2_engine.wasm')
  });
  for (const symbol of ['state','pause','controller','controller_reset','menu_keys','stop_code',
                        'capture_intent','quality','fps','menu_click','halt']) {
    const name = '_nolf2_browser_' + symbol;
    assert.equal(typeof engine[name], 'function', name + ' missing. Rebuild the complete NOLF2 engine.');
  }
  assert.equal(typeof engine.callMain,'function');
  assert.ok(engine.FS && engine.IDBFS && engine.HEAPU8);
  assert.equal(engine.FS.filesystems.IDBFS,engine.IDBFS);
  assert.equal(engine._nolf2_browser_capture_intent(),0);
  assert.equal(engine._nolf2_browser_quality(1),0);
  engine._nolf2_browser_fps(30);
  assert.equal(engine._nolf2_browser_state(),0);
  engine._nolf2_browser_pause();
  engine._nolf2_browser_controller(2049,6.5,-3.25);
  engine._nolf2_browser_controller(0,0,0);
  engine._nolf2_browser_controller_reset();
  engine._nolf2_browser_menu_keys(17);
  engine._nolf2_browser_menu_keys(0);
  assert.equal(engine._nolf2_browser_stop_code(),0);
  assert.equal(engine._nolf2_browser_state(),0);
  console.log('NOLF2 engine instantiated with native input, state, filesystem and ObjectDLL entry points.');
}

check().catch(error=>{console.error(error);process.exitCode=1;});
