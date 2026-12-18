#!/usr/bin/env node
// Build a private program overlay. Leave game content, the original launcher,
// framework and all running services alone.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {publicPathRuntime, withQ4ManagedManifest} from './public-path-runtime.mjs';

const root = fileURLToPath(new URL('..', import.meta.url));
const work = process.env.IDTECH4_WORK_ROOT || path.join(root, '.work');
const framework = process.env.WASM_GAME_FRAMEWORK_DIR || path.resolve(root, '../../wasm-game-framework');
const sha = data => createHash('sha256').update(data).digest('hex');
const read = (folder, name) => {
  const file = path.join(folder, name);
  assert(fs.lstatSync(file).isFile(), 'Expected a regular file ' + name);
  return fs.readFileSync(file);
};
const json = (folder, name) => JSON.parse(read(folder, name).toString('utf8'));
const client = {
  'baseoq4/game-mp_wasm32.wasm': '0bca28d70e3e11d5c77f1d0c296b7f30a017e18bdda02c84c1495e01fe85b03a',
  'baseoq4/game-sp_wasm32.wasm': '728ce1cc980a970f6a755b6ee8da6e392707fb257da80b8cbd7edeb85b16cb8c',
  'game-adapter.js': '47ead516443a7092767bdf344565d5b1b3179c8fb70841f6c928fc822a454093',
  'openQ4-client_wasm32.js': 'ad63b156848d3ec2ae16f78e93e808ca972db1c2d72c8cc8b517b2f4d1cfbb1e',
  'openQ4-client_wasm32.wasm': '4a80799e2d811572c956c3591f9eaf684b86162310c92d0d6fc8fca0c6c27355',
  'q4-worker.js': 'a880d06309175cf024567e0723129a03a26eb67625f67d5c26db0b749d7c801d',
  'wasm-game.json': '738155d1061fff115def3c112fa7c2511fff5948fe2bdaa33137ac2fe7f08840'
};

function loopbackServer() {
  const original = read(framework, 'server/static-server.js');
  assert.equal(sha(original), '289bb8a85a944226267df7b798353446c0ac9d2adac0d746071567ad5dbcb8dc',
    'Unexpected framework static server');
  const server = original.toString('utf8').replace(
    "server.listen(port, '0.0.0.0',", "server.listen(port, '127.0.0.1',");
  assert.equal(sha(server), '32c091864aa7708088229f761ced3dfaf4f0214455c1da096f0b55fdd83083b5');
  return Buffer.from(server);
}

function collect(engines, native) {
  const files = new Map();
  const options = {managedQuake4: true};
  const site = path.join(root, 'site');
  const generated = {
    'game-adapter.js': publicPathRuntime('game-adapter.js', read(site, 'game-adapter.js').toString(), options),
    'q4-worker.js': publicPathRuntime('q4-worker.js', read(work, 'openq4/build/web/q4-worker.js').toString(), options),
    'wasm-game.json': withQ4ManagedManifest(read(site, 'wasm-game.json').toString())
  };
  for (const [name, pin] of Object.entries(client)) {
    const body = Object.hasOwn(generated, name) ? Buffer.from(generated[name]) : read(engines, name);
    assert.equal(sha(body), pin, 'Unexpected managed client ' + name);
    files.set('game-site/' + name, body);
  }
  const build = json(native, 'build.json');
  assert.equal(build.sourceLockSha256, sha(read(root, 'source-lock.json')));
  assert.equal(build.sourceDateEpoch, 1797035170);
  for (const file of ['prebuilt-linux.patch', 'roster.patch', 'phase.patch', 'bots.patch', 'live-join.patch',
      'reliable-MsgChannel-h.patch', 'reliable-MsgChannel-cpp.patch', 'reliable-AsyncServer-cpp.patch']) {
    assert.equal(sha(read(root, 'server/quake4/' + file)), build.patches[file]);
  }
  for (const name of ['openQ4-ded_x64', 'baseoq4/game-mp_x64.so']) {
    const body = read(native, name);
    assert.equal(body.readUInt32BE(0), 0x7f454c46);
    assert.equal(body.readUInt16LE(18), 62, 'Expected x86-64 ELF');
    assert.equal(body.length, build.programs[name].bytes);
    assert.equal(sha(body), build.programs[name].sha256, 'Bad native receipt for ' + name);
    files.set('quake4-native/' + name, body);
  }
  for (const name of ['api.cjs', 'runtime.cjs', 'status.cjs', 'supervisor.cjs', 'managed-datagram-relay.cjs']) {
    files.set('quake4-server/' + name, read(root, 'server/quake4/' + name));
  }
  assert.equal(sha(read(framework, 'server/lifecycle.js')),
    '1a4dd5ab6bea84062df6f860de9eb9db53dbdfd3fd9e83278bf45fc2ce6b5c21');
  files.set('wasm-game-framework/server/q4-static.cjs', loopbackServer());
  return files;
}

function packagePrograms(engines, native, output) {
  process.umask(0o077);
  const existing = () => fs.lstatSync(output, {throwIfNoEntry: false});
  assert(!existing(), 'Choose an unused output directory');
  const files = collect(engines, native);
  const ws = json(root, 'server/package-lock.json').packages['node_modules/ws'];
  assert.equal(ws.version, '8.21.3');
  const manifest = {variant: 'quake4-mp', ws: {version: ws.version, integrity: ws.integrity}, files: {}};
  const scratch = fs.mkdtempSync(path.join(path.dirname(output), '.q4-mp-'));
  try {
    for (const name of [...files.keys()].sort()) {
      const mode = name === 'quake4-native/openQ4-ded_x64' ? 0o555 : 0o444;
      const file = path.join(scratch, name);
      const data = files.get(name);
      fs.mkdirSync(path.dirname(file), {recursive: true});
      fs.writeFileSync(file, data, {flag: 'wx'});
      fs.chmodSync(file, mode);
      const pin = sha(data);
      assert.equal(sha(fs.readFileSync(file)), pin);
      manifest.files[name] = {bytes: data.length, sha256: pin, mode: '0' + mode.toString(8)};
    }
    fs.writeFileSync(path.join(scratch, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', {flag: 'wx'});
    assert(!existing(), 'Output already exists');
    fs.renameSync(scratch, output);
  } finally {
    fs.rmSync(scratch, {recursive: true, force: true});
  }
}

assert.equal(process.argv.length, 5, 'Usage: node scripts/package-q4-managed.mjs ENGINES NATIVE OUTPUT');
packagePrograms(...process.argv.slice(2).map(file => path.resolve(file)));
