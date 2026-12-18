#!/usr/bin/env node
// Exercise packaging only. No command here starts a server or a game.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

assert.equal(process.argv.length, 4, 'Expected ENGINES NATIVE');
const [engines, native] = process.argv.slice(2).map(file => path.resolve(file));
const pack = fileURLToPath(new URL('package-q4-managed.mjs', import.meta.url));
const hash = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'q4-package-test-'));
const out = path.join(dir, 'package');
const run = (e, n, target) => {
  const result = spawnSync(process.execPath, [pack, e, n, target], {encoding: 'utf8'});
  assert.ifError(result.error);
  assert.equal(result.signal, null);
  return result;
};
function reject(e, n, marker) {
  const dest = path.join(dir, 'refused');
  const result = run(e, n, dest);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, marker);
  assert(!fs.existsSync(dest));
}

try {
  const first = run(engines, native, out);
  assert.equal(first.status, 0, first.stderr);
  const manifest = path.join(out, 'manifest.json');
  const pin = hash(manifest);
  const result = JSON.parse(fs.readFileSync(manifest));
  assert.equal(result.variant, 'quake4-mp');
  assert.equal(Object.keys(result.files).length, 15);
  assert.equal(result.ws.version, '8.21.3');
  for (const [name, item] of Object.entries(result.files)) {
    const file = path.join(out, name);
    const stat = fs.lstatSync(file);
    assert(stat.isFile());
    assert.equal(stat.size, item.bytes);
    assert.equal(stat.mode & 0o777, parseInt(item.mode, 8));
    assert.equal(hash(file), item.sha256);
    assert.doesNotMatch(name, /(?:node_modules|\.pk4$|\.cfg$)/);
  }
  assert.equal(result.files['wasm-game-framework/server/q4-static.cjs'].sha256,
    '32c091864aa7708088229f761ced3dfaf4f0214455c1da096f0b55fdd83083b5');
  const existing = run(engines, native, out);
  assert.notEqual(existing.status, 0);
  assert.match(existing.stderr, /unused output directory/);
  assert.equal(hash(manifest), pin);
  const bad = path.join(dir, 'modified');
  fs.mkdirSync(path.join(bad, 'baseoq4'), {recursive: true});
  const modified = path.join(bad, 'baseoq4/game-mp_wasm32.wasm');
  fs.writeFileSync(modified, 'unexpected');
  reject(bad, native, /Unexpected managed client/);
  fs.unlinkSync(modified);
  fs.symlinkSync(path.join(engines, 'baseoq4/game-mp_wasm32.wasm'), modified);
  reject(bad, native, /Expected a regular file/);
  const stale = JSON.parse(fs.readFileSync(path.join(native, 'build.json')));
  const program = 'openQ4-ded_x64';
  stale.programs[program].sha256 = '0'.repeat(64);
  fs.copyFileSync(path.join(native, program), path.join(bad, program));
  fs.writeFileSync(path.join(bad, 'build.json'), JSON.stringify(stale));
  reject(engines, bad, /Bad native receipt/);
  assert.deepEqual(fs.readdirSync(dir).sort(), ['modified', 'package']);
  console.log('Verified 15 programs, output isolation, stale native receipt, mixed and symlinked client rejection.');
} finally {
  fs.rmSync(dir, {recursive: true, force: true});
}
