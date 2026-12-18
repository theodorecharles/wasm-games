'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

const aliases = 'var _glGetIntegerv=_emscripten_glGetIntegerv;var _glTexParameterfv=_emscripten_glTexParameterfv;';
function fixture(t, input) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'et-glue-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const target = path.join(dir, 'etjs.js');
  fs.writeFileSync(target, input);
  return {
    patch: () => execFileSync(process.execPath, [path.join(__dirname, '../scripts/patch-etjs-gl.js'), target],
      { stdio: 'pipe' }),
    read: () => fs.readFileSync(target, 'utf8')
  };
}

test('ET renderer uses fragment texture units and omits only obsolete 2D border color', t => {
  const glue = fixture(t, aliases);
  glue.patch();
  const output = glue.read();
  glue.patch();
  assert.equal(glue.read(), output);
  const calls = [];
  const context = {
    _emscripten_glGetIntegerv(...args) { calls.push(['int', ...args]); },
    _emscripten_glTexParameterfv(...args) { calls.push(['param', ...args]); }
  };
  vm.runInNewContext(output, context);
  context._glGetIntegerv(0x84e2, 64);
  context._glGetIntegerv(0x0d33, 88);
  context._glTexParameterfv(0x0de1, 0x1004, 96);
  context._glTexParameterfv(0x0de1, 0x2801, 128);
  context._glTexParameterfv(0x8513, 0x1004, 136);
  assert.deepEqual(calls, [
    ['int', 0x8872, 64], ['int', 0x0d33, 88],
    ['param', 0x0de1, 0x2801, 128], ['param', 0x8513, 0x1004, 136]
  ]);
});

test('unexpected compiler glue cannot leave a partially transformed file', t => {
  const incompatible = aliases.replace('_glTexParameterfv=', '_differentName=');
  const glue = fixture(t, incompatible);
  assert.throws(glue.patch, /_glTexParameterfv/);
  assert.equal(glue.read(), incompatible);
});
