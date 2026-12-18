#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const lock = JSON.parse(fs.readFileSync(path.join(root, 'build-lock.json')));
const sources = JSON.parse(fs.readFileSync(path.join(root, 'games/unreal-tournament/sources.json')));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const runtimeHashes = () => Object.fromEntries(fs.readdirSync(path.join(root, 'runtime')).sort()
  .map(name => [name, sha(fs.readFileSync(path.join(root, 'runtime', name)))]));
const runtime = runtimeHashes();
const inputs = { sdk: lock.sdkImage, source: sources.repositories[0], runtime, buildType: 'Release' };
const identity = sha(JSON.stringify(inputs));
const source = `.work/source-${inputs.source.patchedTree.slice(0, 12)}`;
const build = process.env.OPENUT_BUILD_DIR || `.work/build-release-${inputs.source.patchedTree.slice(0, 12)}`;
assert(/^\.work\/build-[a-z0-9-]+$/.test(build), 'Build directory must be a private .work/build-* directory');
const release = path.join(root, '.work/releases', identity);
execFileSync(process.execPath, [path.join(root, 'scripts/prepare-source.mjs'), path.join(root, source)], { stdio: 'inherit' });
const run = args => execFileSync('docker', ['run', '--rm', '--mount', `type=bind,src=${root},dst=/work`,
  '-w', '/work', lock.sdkImage, ...args], { stdio: 'inherit' });
run(['emcmake', 'cmake', '-S', source, '-B', build, '-G', 'Unix Makefiles',
  '-DCMAKE_BUILD_TYPE=Release', '-DOPENUT_WASM_DIR=/work/runtime']);
run(['cmake', '--build', build, '--target', 'SurrealEngine', '-j', process.env.OPENUT_BUILD_JOBS || '12']);
assert.deepEqual(runtimeHashes(), runtime, 'Runtime sources changed while compiling');
assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root, 'games/unreal-tournament/sources.json'))), sources,
  'Source lock changed while compiling');
fs.mkdirSync(path.join(release, 'runtime'), { recursive: true });
const artifacts = {};
for (const name of ['openut.js', 'openut.wasm', 'openut.data']) {
  const bytes = fs.readFileSync(path.join(root, build, name));
  artifacts[name] = { sha256: sha(bytes), bytes: bytes.length };
  fs.writeFileSync(path.join(release, 'runtime', name), bytes);
}
const receipt = { identity, inputs, artifacts, source, build, release };
fs.writeFileSync(path.join(release, 'build.json'), JSON.stringify(receipt, null, 2) + '\n');
fs.writeFileSync(path.join(root, '.work/latest-release.json'), JSON.stringify(receipt, null, 2) + '\n');
console.log(JSON.stringify(receipt, null, 2));
