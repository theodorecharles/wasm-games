#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync, spawnSync} from 'node:child_process';

const root = fileURLToPath(new URL('../', import.meta.url));
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(root, '.work'));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'prey-scene-'));
try {
  const generate = name => execFileSync(process.execPath, [path.join(root, 'scripts/stage-capture-sources.mjs'),
    name, work, temp]);
  for (const [name, sourceDir] of [['prey', 'prey-d3wasm/neo'], ['q4', 'openq4/src']]) {
    generate(name);
    const menu = fs.readFileSync(path.join(temp, sourceDir, 'framework/Session_menu.cpp'), 'latin1');
    assert.match(menu, /!idStr::Icmp\( cmd, "close" \)[\s\S]*?if \( mapSpawned \) \{\s+ID4WASM_MenuIntent\( 3 \);\s+ExitMenu\(\);/,
      name + ' must signal an actual Resume before leaving the native menu');
  }
  const read = name => fs.readFileSync(path.join(temp, 'prey-d3wasm/neo', name), 'latin1');
  const player = read('game/Game_local.cpp').match(/extern "C" int ID4WASM_PreyPlayerState\(\) \{[\s\S]*?\n\}/);
  const session = read('sys/linux/main.cpp').match(/static int PREYWASM_CurrentBrowserState\( void \) \{[\s\S]*?\n\}/);
  assert.ok(player && session);
  for (const previous of [true, false]) {
    const classifier = previous ? 'int ID4WASM_PreyPlayerState() {return gameLocal.inCinematic ? 5 : 1;}' : player[0];
    fs.writeFileSync(path.join(temp, 'prey-scene.h'), classifier + '\n' + session[0]);
    const out = path.join(temp, 'scene');
    execFileSync('c++', ['-std=c++17', '-I', temp, path.join(root, 'tests/prey-scene.cpp'), '-o', out]);
    const result = spawnSync(out, {encoding: 'utf8'});
    assert.equal(result.status, previous ? 17 : 0, result.stderr);
  }
  console.log('Prey opening, private view, player control, missing player, pause, console and both native Resume hooks passed');
} finally {
  fs.rmSync(temp, {recursive: true, force: true});
}
