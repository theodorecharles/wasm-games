'use strict';

// Exercise the actual patched C functions. Stub only engine globals and
// callbacks, so no Emscripten SDK, renderer, game process or server is needed.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');

test('native movement, menu cursor and graphics resize work across ET input states', t => {
  const input = fs.readFileSync(path.join(__dirname, '../etlegacy/src/client/cl_input.c'), 'utf8');
  const functions = ['ETJS_SetMove', 'ETJS_SetCursor', 'ETJS_SetResolution'].map(name => {
    const definition = input.match(new RegExp('^void ' + name + '\\([^;]*?\\)\\s*\\{[\\s\\S]*?^\\}', 'm'));
    assert.ok(definition, 'missing native ' + name);
    return definition[0];
  }).join('\n');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'etjs-native-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const exe = path.join(dir, 'check');
  const fixture = fs.readFileSync(path.join(__dirname, 'fixtures/native-input.c'), 'utf8');
  execFileSync(process.env.CC || 'cc', ['-x', 'c', '-std=c11', '-o', exe, '-'], {
    input: fixture.replace('/* ENGINE_FUNCTIONS */', () => functions)
  });
  execFileSync(exe, { timeout: 5000 });
});
