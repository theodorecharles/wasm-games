#!/usr/bin/env node
// Compile the adapter's native exports and polling functions with deterministic
// movement and menu fixtures. This does not drive a physical USB device.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = process.env.WOLF4SDL_SOURCE_DIR || path.join(root, '.work/wolf4sdl');
const read = name => fs.readFileSync(path.join(source, name), 'utf8');
const play = read('wl_play.cpp');
const menu = read('wl_menu.cpp');
const main = read('wl_main.cpp');
const input = read('id_in.cpp');
const agent = read('wl_agent.cpp');
const defs = read('wl_def.h');

function section(source, start, stop) {
  const from = source.indexOf(start);
  const to = source.indexOf(stop, from + start.length);
  assert.ok(from >= 0 && to > from, 'missing native section ' + start);
  return source.slice(from, to);
}

const panel = section(menu, 'US_ControlPanel (ScanCode scancode)', 'void EnableEndGameMenuItem()');
assert.match(main, /WriteConfig \(\);[\s\S]*ShutdownId \(\);[\s\S]*WolfWasmRuntimeState = \*error \|\| WolfWebConfigFailed \? 7 : 6;/);
assert.match(play, /WolfWasmRuntimeState = 8;[\s\S]*WolfWasmRuntimeState = 2;/);
assert.match(play, /ex_died[\s\S]*gamestate\.lives > 0/);
assert.match(read('wl_inter.cpp'), /WolfWasmRuntimeState = 9;[\s\S]*WolfWasmRuntimeState = 5;/);
assert.match(main, /#ifndef WOLF4SDL_WEB\s*sdlFlags \|= SDL_INIT_JOYSTICK;\s*#endif/);
assert.match(main, /#ifndef WOLF4SDL_WEB\s*int numJoysticks = SDL_NumJoysticks\(\);/);
assert.match(input, /#ifndef WOLF4SDL_WEB\s*if\(param_joystickindex >= 0[^#]+SDL_WM_GrabInput\(SDL_GRAB_ON\);\s*}\s*#endif/);
assert.match(panel, /WolfWebPanelScope browserPanel;[\s\S]*CP_CheckQuick[\s\S]*finishup:/);
assert.match(menu, /WebLoadMenu = true;\s*#endif\s*which = HandleMenu \(&LSItems[\s\S]*WebLoadMenu = false;/);
assert.match(menu, /items\[row\].active && \(item_i == &NewItems[\s\S]*ingame && row == backtodemo[\s\S]*WebLoadMenu && SaveGamesAvail\[row\]/);
assert.match(play, /PollKeyboardButtons \(\);[\s\S]*PollBrowserController\(\);[\s\S]*PollKeyboardMove \(\);/);
const functions = [
  section(defs, 'enum\n{\n    bt_nobutton', '#define NUMWEAPONS'),
  'bool buttonstate[NUMBUTTONS];',
  section(play, 'static std::atomic<uint64_t> WebPadFrame', '#endif'),
  section(read('wl_draw.cpp'), 'static std::atomic<int> WolfWebFps', '#endif'),
  section(agent, 'void ControlMovement (objtype *ob)\n{', '\n}') + '\n}',
  section(menu, 'static WolfWebMenuPointer WebMenuPointer', '#endif'),
  section(main, 'std::atomic<int> WolfWasmRuntimeState(0);', 'extern "C" EMSCRIPTEN_KEEPALIVE int WolfWasm_BrowserControlsMask')
];
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'wolf-browser-input-'));
try {
  fs.writeFileSync(path.join(temp, 'browser-functions.h'), functions.join('\n'));
  fs.writeFileSync(path.join(temp, 'save-production.h'), [
    section(main, 'int32_t DoChecksum(byte *source', '/*\n==================\n=\n= SaveTheGame'),
    section(main, 'boolean SaveTheGame(FILE *file', '\n}') + '\n}',
    section(menu, 'static bool WolfWebSaveSlot(', '#endif')
  ].join('\n'));
  for (const variant of ['wolf3d', 'spear']) {
    const binary = path.join(temp, variant);
    execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-O1', '-fsanitize=undefined',
      '-fno-sanitize-recover=all', '-DWOLF4SDL_WEB', ...(variant === 'spear' ? ['-DSPEAR'] : []),
      '-I', source, '-I', temp, path.join(root, 'tests/browser-controls.cpp'), '-o', binary]);
    const output = execFileSync(binary, [], { encoding: 'utf8', timeout: 10000 });
    console.log(variant, output.trim());
    execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-O1', '-fsanitize=undefined',
      '-fno-sanitize-recover=all', '-DWOLF4SDL_WEB', ...(variant === 'spear' ? ['-DSPEAR'] : []),
      '-I', temp, path.join(root, 'tests/save-slots.cpp'), '-o', binary]);
    console.log(variant, execFileSync(binary, [], { cwd: temp, encoding: 'utf8', timeout: 10000 }).trim());
  }
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
