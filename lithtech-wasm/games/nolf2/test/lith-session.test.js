'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const data = process.env.WASM_GAME_DATA_ROOT || path.join(root, '..', 'data', 'nolf2', 'game');
const build = path.join(root, 'build-host');
const cli = path.join(build, 'nolf2_lith_cli');

function run(cmd, args) {
  const result = spawnSync(cmd, args, { encoding: 'utf8' });
  if (result.status !== 0) {
    throw new Error(`${cmd} ${args.join(' ')}\n${result.stdout}\n${result.stderr}`);
  }
  return result;
}

function scenario(name, ...args) {
  const result = spawnSync(cli, [data, name, ...args], { encoding: 'utf8' });
  process.stdout.write(result.stdout || '');
  process.stderr.write(result.stderr || '');
  assert.equal(result.status, 0, `${name}: ${result.stderr}`);
  return result.stdout;
}

if (!fs.existsSync(data)) {
  assert.ok(!process.env.WASM_GAME_DATA_ROOT, 'Missing NOLF2 data directory: ' + data);
  process.stdout.write('lith session skipped (no owner data)\n');
  process.exit(0);
}

run('cmake', ['-S', path.join(root, 'native'), '-B', build]);
run('cmake', ['--build', build, '--target', 'nolf2_lith_cli', '-j']);

scenario('render');
const menu = scenario('menu');
assert.match(menu, /state=menu/);
assert.match(menu, /level=/);
scenario('look-move');
scenario('fire-gadget');
scenario('detect-death');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'nolf2-save-'));
try {
  scenario('objective-save', path.join(temp, 'quicksave.txt'));
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
process.stdout.write('lith session ok\n');
