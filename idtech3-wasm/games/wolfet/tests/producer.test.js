'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');

test('announcer producer keeps ET checksum order independent of host metadata', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'etjs-pak-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const script = path.join(root, 'scripts/build-etjs-pak.sh');
  const sounds = path.join(root, 'assets/etjs/sound/announcer');
  const pak = path.join(root, 'runtime/legacy/etjs.pk3');
  fs.mkdirSync(path.dirname(script), { recursive: true });
  fs.copyFileSync(path.join(__dirname, '../scripts/build-etjs-pak.sh'), script);
  fs.cpSync(path.join(__dirname, '../assets/etjs'), path.join(root, 'assets/etjs'), { recursive: true });
  const build = zone => execFileSync('sh', [script], { env: { ...process.env, TZ: zone }, stdio: 'pipe' });
  build('UTC');
  const original = fs.readFileSync(pak);
  const names = execFileSync('unzip', ['-Z1', pak], { encoding: 'utf8' }).trim().split('\n');
  assert.deepEqual(names, ['ultrakill', 'multikill', 'monsterkill', 'megakill', 'doublekill']
    .map(name => 'sound/announcer/' + name + '.wav'));
  for (const name of names) {
    const file = path.join(root, 'assets/etjs', name);
    assert.deepEqual(execFileSync('unzip', ['-p', pak, name]), fs.readFileSync(file));
    fs.utimesSync(file, 1000000000, 1000000000);
    fs.chmodSync(file, 0o600);
  }
  build('America/New_York');
  assert.deepEqual(fs.readFileSync(pak), original);
  // A missing payload must leave the last known-good output in place.
  fs.renameSync(sounds, path.join(root, 'backup'));
  assert.throws(() => build('UTC'));
  assert.deepEqual(fs.readFileSync(pak), original);
});
