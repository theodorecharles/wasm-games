#!/usr/bin/env node
'use strict';

// Inspect the built modules without instantiating either game.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const site = path.resolve(process.argv[2] || path.join(__dirname, '../web/dist'));
const programs = new Map();
for (const [pack, version] of [['xatrix', 'YQ2-5'], ['rogue', 'YQ2-6']]) {
  const prefix = 'quake2-' + pack;
  const js = fs.readFileSync(path.join(site, prefix + '.js'), 'utf8');
  new vm.Script(js, { filename: prefix + '.js' });
  assert.ok(js.includes('var createQuake2_' + pack + ' ='));
  assert.ok(js.includes(prefix + '.wasm'));
  assert.ok(js.includes('quake2PersistenceChanged'));
  const bytes = fs.readFileSync(path.join(site, prefix + '.wasm'));
  const mod = new WebAssembly.Module(bytes);
  const exports = WebAssembly.Module.exports(mod).map(item => item.name);
  for (const fn of ['Q2Web_PresentedFrames', 'Q2Web_RuntimeState', 'Q2Web_WriteConfiguration',
    'Q2Web_MenuPointer', 'Q2Web_ControllerLook', 'Q2Web_ContextLost', 'Q2Web_ContextRestored']) {
    assert.ok(exports.includes(fn) && js.includes('Module["_' + fn + '"]'), fn);
  }
  for (const marker of ['menu_game', 'menu_savegame', 'menu_loadgame', 'save/save%i/server.ssv', version]) {
    assert.ok(bytes.includes(marker + '\0'), prefix + ' missing ' + marker);
  }
  if (pack === 'xatrix') assert.ok(!bytes.includes('YQ2-6\0'));
  programs.set(pack, bytes);
}
assert.ok(!programs.get('xatrix').equals(programs.get('rogue')));
console.log('Verified separate Xatrix and Rogue engines, native save menus, save versions and browser hooks.');
