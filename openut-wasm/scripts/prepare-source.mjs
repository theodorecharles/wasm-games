#!/usr/bin/env node
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const game = path.join(root, 'games/unreal-tournament');
const lock = JSON.parse(fs.readFileSync(path.join(game, 'sources.json'), 'utf8')).repositories[0];
const destination = path.resolve(process.argv[2] || path.join(root, '.work/SurrealEngine'));
assert(process.argv.length <= 3, 'Usage: node scripts/prepare-source.mjs [DESTINATION]');
const git = (...args) => execFileSync('git', ['-C', destination, ...args], {
  encoding: 'utf8', env: { ...process.env, GIT_TERMINAL_PROMPT: '0' }
}).trim();

for (const patch of lock.patches) {
  assert.equal(createHash('sha256').update(fs.readFileSync(path.join(game, patch))).digest('hex'),
    lock.patchSha256[patch], `Patch checksum changed: ${patch}`);
}
if (!fs.existsSync(destination)) {
  fs.mkdirSync(destination, { recursive: true });
  git('init', '-q');
  git('remote', 'add', 'origin', lock.repository);
  git('fetch', '--depth=1', 'origin', lock.commit);
  git('checkout', '--detach', 'FETCH_HEAD');
}
assert.equal(git('remote', 'get-url', 'origin'), lock.repository, 'Unexpected source repository');
assert.equal(git('rev-parse', 'HEAD'), lock.commit, 'Unexpected source commit');
assert.equal(git('rev-parse', 'HEAD^{tree}'), lock.tree, 'Unexpected original tree');
git('diff', '--exit-code', '--quiet'); // Never overwrite local engine edits.
const indexTree = git('write-tree');
if (indexTree === lock.tree) {
  assert.equal(git('status', '--porcelain'), '', 'Refusing to patch a checkout with local files');
  for (const patch of lock.patches) {
    git('apply', '--check', '--index', path.join(game, patch));
    git('apply', '--index', path.join(game, patch));
  }
} else {
  assert.equal(indexTree, lock.patchedTree, 'Prepared source differs from the lock');
}
assert.equal(git('write-tree'), lock.patchedTree, 'Patched source tree differs from the lock');
console.log(JSON.stringify({ source: destination, repository: lock.repository,
  commit: lock.commit, tree: lock.tree, patchedTree: lock.patchedTree }, null, 2));
