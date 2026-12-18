#!/usr/bin/env node
// Reproduce just the overlay for an existing prefixed installation. No
// licensed game files, persistent data or shell assets belong in this tree.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {publicPathRuntime} from './public-path-runtime.mjs';
import {q4Modules} from './build-q4-optimized.mjs';

const [engines, output, action] = process.argv.slice(2);
assert.ok(engines && output && (!action || action === '--verify') && process.argv.length <= 5,
  'Usage: stage-recovered-client.mjs ENGINES OUTPUT [--verify]');
const root = fileURLToPath(new URL('../', import.meta.url));
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(root, '.work'));
const lock = JSON.parse(fs.readFileSync(path.join(root, 'bots/doom3/source-lock.json'))).candidate;
const hash = data => crypto.createHash('sha256').update(data).digest('hex');
const read = relative => fs.readFileSync(path.join(root, relative));

function managedWorker() {
  const input = 'site/d3-worker.js';
  const patch = path.join(root, 'bots/doom3', lock.runtimePatch);
  assert.equal(hash(read(input)), lock.runtimeInputs[input]);
  assert.equal(hash(fs.readFileSync(patch)), lock.runtimePatchSHA256);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'id4-managed-worker-'));
  try {
    fs.mkdirSync(path.join(dir, 'site'));
    fs.writeFileSync(path.join(dir, input), read(input));
    execFileSync('git', ['apply', '--no-index', '--include=' + input, patch], {cwd: dir});
    const source = fs.readFileSync(path.join(dir, input));
    assert.equal(hash(source), lock.runtimeOutputs[input]);
    return source;
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
}

execFileSync(process.execPath, [path.join(root, 'scripts/test-native-capture.mjs'), engines], {
  env: {...process.env, IDTECH4_REQUIRE_PREFERENCES: '1'}
});
const files = new Map();
for (const engine of ['dhewm3-base', 'dhewm3-roe', 'openQ4-client_wasm32', 'prey06']) {
  for (const extension of ['js', 'wasm']) {
    const file = engine + '.' + extension;
    files.set(file, fs.readFileSync(path.join(engines, file)));
  }
}
// Older recovered images contain only the engine pair. A new optimized build
// also carries both game modules, which must travel with the engine.
if (q4Modules.some(file => fs.existsSync(path.join(engines,file)))) {
  for (const file of q4Modules) {
    const bytes = fs.readFileSync(path.join(engines,file));
    assert(WebAssembly.validate(bytes), file);
    files.set(file,bytes);
  }
}
files.set('wasm-game.json', read('site/wasm-game.json'));
for (const file of ['game-adapter.js', 'd3-worker.js', 'prey-worker.js', 'q4-worker.js', 'doom3-mp/d3-worker.js']) {
  const source = file === 'q4-worker.js' ? fs.readFileSync(path.join(work, 'openq4/build/web', file))
    : file.startsWith('doom3-mp/') ? managedWorker() : read('site/' + file);
  files.set(file, Buffer.from(publicPathRuntime(path.basename(file), source.toString('utf8'))));
}
if (!action) {
  fs.mkdirSync(output);
  fs.mkdirSync(path.join(output, 'doom3-mp'));
  if (files.has(q4Modules[0])) fs.mkdirSync(path.join(output,'baseoq4'));
}
for (const [file, data] of files) {
  const destination = path.join(output, file);
  if (!action) fs.writeFileSync(destination, data, {flag: 'wx'});
  assert.equal(hash(fs.readFileSync(destination)), hash(data), file);
  console.log(hash(data) + '  ' + file);
}
