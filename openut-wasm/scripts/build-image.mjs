#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const framework = path.resolve(process.env.WASM_FRAMEWORK_DIR || path.join(root, '../../wasm-game-framework'));
const lock = JSON.parse(fs.readFileSync(path.join(root, 'build-lock.json')));
const release = JSON.parse(fs.readFileSync(path.join(root, '.work/latest-release.json')));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const git = (...args) => execFileSync('git', ['-C', framework, ...args], { encoding: 'utf8' }).trim();
assert.equal(git('rev-parse', 'HEAD'), lock.framework.commit, 'Framework revision differs from lock');
assert.equal(git('status', '--porcelain'), '', 'Framework checkout contains unrecorded changes');
assert(['git@github.com:theodorecharles/wasm-game-framework.git', lock.framework.repository]
  .includes(git('remote', 'get-url', 'origin')), 'Unexpected framework repository');
assert.equal(JSON.parse(fs.readFileSync(path.join(framework, 'package.json'))).version, lock.framework.version);
for (const [name, hash] of Object.entries(release.inputs.runtime))
  assert.equal(sha(fs.readFileSync(path.join(root, 'runtime', name))), hash, `Rebuild changed runtime source: ${name}`);
const sources = JSON.parse(fs.readFileSync(path.join(root, 'games/unreal-tournament/sources.json'))).repositories[0];
assert.deepEqual(sources, release.inputs.source, 'Rebuild after changing the source lock');
const web = Object.fromEntries(fs.readdirSync(path.join(root, 'web')).sort()
  .map(name => [name, sha(fs.readFileSync(path.join(root, 'web', name)))]));
const receipt = { runtime: release.identity, artifacts: release.artifacts, source: sources,
  framework: lock.framework, nodeImage: lock.nodeImage, web,
  dockerfile: sha(fs.readFileSync(path.join(root, 'Dockerfile.runtime'))) };
const identity = sha(JSON.stringify(receipt));
const context = path.join(root, '.work/image-contexts', identity);
fs.mkdirSync(context, { recursive: true });
fs.cpSync(path.join(root, 'web'), path.join(context, 'site'), { recursive: true });
fs.mkdirSync(path.join(context, 'site/runtime'), { recursive: true });
for (const [name, detail] of Object.entries(release.artifacts)) {
  const bytes = fs.readFileSync(path.join(release.release, 'runtime', name));
  assert.equal(sha(bytes), detail.sha256, `Runtime artifact changed: ${name}`);
  fs.writeFileSync(path.join(context, 'site/runtime', name), bytes);
}
fs.mkdirSync(path.join(context, 'framework'), { recursive: true });
for (const name of ['dist', 'server', 'package.json'])
  fs.cpSync(path.join(framework, name), path.join(context, 'framework', name), { recursive: true });
fs.copyFileSync(path.join(framework, 'docker/static/entrypoint.sh'), path.join(context, 'framework/entrypoint.sh'));
fs.copyFileSync(path.join(root, 'Dockerfile.runtime'), path.join(context, 'Dockerfile'));
fs.writeFileSync(path.join(context, 'image-receipt.json'), JSON.stringify(receipt, null, 2) + '\n');
execFileSync(process.execPath, [path.join(framework, 'scripts/check-game-package.js'), path.join(context, 'site')], { stdio: 'inherit' });
const image = `openut-wasm:release-${identity.slice(0, 12)}`;
execFileSync('docker', ['build', '--build-arg', `NODE_IMAGE=${lock.nodeImage}`,
  '--build-arg', `SOURCE_COMMIT=${sources.commit}`, '--build-arg', `FRAMEWORK_COMMIT=${lock.framework.commit}`,
  '--build-arg', `RUNTIME_IDENTITY=${release.identity}`, '-t', image, context], { stdio: 'inherit' });
const imageId = execFileSync('docker', ['image', 'inspect', image, '--format', '{{.Id}}'], { encoding: 'utf8' }).trim();
const result = { identity, image, imageId, context, receipt };
fs.writeFileSync(path.join(root, '.work/latest-image.json'), JSON.stringify(result, null, 2) + '\n');
console.log(JSON.stringify(result, null, 2));
