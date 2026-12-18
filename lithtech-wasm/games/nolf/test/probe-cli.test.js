'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const data = process.env.WASM_GAME_DATA_ROOT || path.join(root, '..', 'data', 'nolf', 'game');
const rez = path.join(data, 'NOLF.REZ');
const build = path.join(root, 'build-host');
const cli = path.join(build, 'nolf_probe_cli');

function run(cmd, args) {
  const result = spawnSync(cmd, args, { encoding: 'utf8' });
  if (result.status !== 0) {
    throw new Error(`${cmd} ${args.join(' ')}\n${result.stdout}\n${result.stderr}`);
  }
  return result;
}

if (!fs.existsSync(rez)) {
  assert.ok(!process.env.WASM_GAME_DATA_ROOT, 'Missing NOLF archive: ' + rez);
  process.stdout.write('probe cli skipped (no owner NOLF.REZ)\n');
  process.exit(0);
}

run('cmake', ['-S', path.join(root, 'native'), '-B', build]);
run('cmake', ['--build', build, '--target', 'nolf_probe_cli', '--parallel', '1']);
const probe = spawnSync(cli, [rez], { encoding: 'utf8' });
process.stdout.write(probe.stdout || '');
process.stderr.write(probe.stderr || '');
assert.equal(probe.status, 0, probe.stderr);
assert.match(probe.stdout, /header=ok/);
assert.match(probe.stdout, /NOLF\.REZ/);
process.stdout.write('probe cli ok\n');
