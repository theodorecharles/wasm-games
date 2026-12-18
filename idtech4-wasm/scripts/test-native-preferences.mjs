#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const root = fileURLToPath(new URL('../', import.meta.url));
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(root, '.work'));
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'id4-preferences-'));
const engines = {base: 'd3wasm/neo', sabot: 'd3wasm-sabot/neo', roe: 'd3wasm/neo',
  q4: 'openq4/src', prey: 'prey-d3wasm/neo'};
try {
  const setters = new Set();
  for (const [name, folder] of Object.entries(engines)) {
    if (name === 'sabot' && !fs.existsSync(path.join(work, folder))) continue;
    execFileSync(process.execPath, [path.join(root, 'scripts/stage-capture-sources.mjs'), name, work, temporary]);
    const main = fs.readFileSync(path.join(temporary, folder, 'sys/linux/main.cpp'), 'latin1');
    const setter = main.match(/extern "C" EMSCRIPTEN_KEEPALIVE int ID4WASM_BrowserPreferences\([\s\S]*?\n\}/);
    assert.ok(setter, name);
    setters.add(setter[0]);
    // All four engines already replay +set after their config chain. Preserve
    // that guarantee before accepting an SDK or engine update.
    const common = fs.readFileSync(path.join(work, folder, 'framework/Common.cpp'), 'latin1');
    const init = common.match(/void idCommonLocal::Init\([\s\S]*?\n\}/)[0];
    const game = common.match(/void idCommonLocal::InitGame\([\s\S]*?\n\}/)[0];
    assert.match(game, /exec autoexec\.cfg[\s\S]*?cmdSystem->ExecuteCommandBuffer\(\);[\s\S]*?StartupVariable\(\s*NULL, false\s*\);/);
    assert.match(init, /InitGame\(\);[\s\S]*?AddStartupCommands\(\)/);
  }
  assert.equal(setters.size, 1, 'same dedicated setter in each native target');
  fs.writeFileSync(path.join(temporary, 'native-preferences.h'), [...setters][0]);
  const executable = path.join(temporary, 'preferences');
  execFileSync('c++', ['-std=c++17', '-I', temporary, path.join(root, 'tests/native-preferences.cpp'), '-o', executable]);
  execFileSync(executable);
  console.log('id Tech 4 post-config startup ordering and native preference updates passed');
} finally {
  fs.rmSync(temporary, {recursive: true, force: true});
}
