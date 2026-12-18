import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

// Exercise the browser-only part of the native SDL input path independently
// of a full runtime or a display. Never modify the caller's checkout.
const game = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const root = process.env.OPENRCT2_SOURCE_DIR || path.resolve(game, '../../.work/openrct2');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'openrct2-browser-'));
try {
  const paths = ['UiContext.cpp', 'input/InputManager.cpp', 'drawing/engines/HardwareDisplayDrawingEngine.cpp']
    .map(file => 'src/openrct2-ui/' + file);
  for (const name of paths) {
    const file = path.join(temp, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.copyFileSync(path.join(root, name), file);
  }
  const patch = path.join(game, 'patches/browser-input-display.patch');
  const read = name => fs.readFileSync(path.join(temp, name), 'utf8');
  if (!read(paths[0]).includes('TrackBrowserKeys')) {
    execFileSync('git', ['apply', patch], { cwd: temp });
  }
  execFileSync('git', ['apply', '--reverse', '--check', patch], { cwd: temp });
  const [ui, input, renderer] = paths.map(read);
  assert.match(ui, /TrackBrowserKeys\(e, _browserKeys\)/);
  assert.match(ui, /GetKeysState\(\) override\s*\{\s*#ifdef __EMSCRIPTEN__\s*return _browserKeys/);
  assert.match(ui, /EM_ASM_INT\(\{ return Module\['canvas'\]\.width/);
  assert.match(ui, /EM_ASM_INT\(\{ return Module\['canvas'\]\.height/);
  assert.match(input, /const auto\* keys = OpenRCT2::ContextGetKeysState\(\);/);
  assert.match(renderer, /Module\['openrct2Present'\]\(HEAPU8\.subarray/);
  const helper = ui.match(/    static void TrackBrowserKeys\([\s\S]*?\n    \}/)?.[0];
  assert.ok(helper);
  const fixture = `
#include <SDL.h>
#include <cassert>
#include <cstdint>
${helper}
int main() {
    uint8_t held[SDL_NUM_SCANCODES]{};
    auto key = [&](SDL_Scancode code, bool down) {
        SDL_Event e{};
        e.type = down ? SDL_KEYDOWN : SDL_KEYUP;
        e.key.keysym.scancode = code;
        TrackBrowserKeys(e, held);
        return e.key.repeat != 0;
    };
    assert(!key(SDL_SCANCODE_UP, true));
    assert(held[SDL_SCANCODE_UP]);
    assert(key(SDL_SCANCODE_UP, true));
    assert(!key(SDL_SCANCODE_RIGHT, true));
    assert(held[SDL_SCANCODE_UP] && held[SDL_SCANCODE_RIGHT]);
    assert(!key(SDL_SCANCODE_UP, false));
    assert(!held[SDL_SCANCODE_UP] && held[SDL_SCANCODE_RIGHT]);
    key(SDL_SCANCODE_RIGHT, false);
    key(SDL_SCANCODE_LSHIFT, true);
    key(SDL_SCANCODE_RSHIFT, true);
    key(SDL_SCANCODE_RCTRL, true);
    key(SDL_SCANCODE_LSHIFT, false);
    assert((SDL_GetModState() & KMOD_SHIFT) && (SDL_GetModState() & KMOD_CTRL));
    key(SDL_SCANCODE_RETURN, true);
    key(SDL_SCANCODE_RETURN, false);
    assert((SDL_GetModState() & KMOD_SHIFT) && (SDL_GetModState() & KMOD_CTRL));
    key(SDL_SCANCODE_RSHIFT, false);
    assert(!(SDL_GetModState() & KMOD_SHIFT));
    key(SDL_SCANCODE_RCTRL, false);
    assert(SDL_GetModState() == KMOD_NONE);
    SDL_Event unrelated{};
    unrelated.type = SDL_MOUSEMOTION;
    TrackBrowserKeys(unrelated, held);
    for (auto value : held) assert(!value);
}
`;
  const flags = execFileSync('pkg-config', ['--cflags', '--libs', 'sdl2'], { encoding: 'utf8' }).trim().split(/\s+/);
  const binary = path.join(temp, 'test');
  fs.writeFileSync(binary + '.cpp', fixture);
  execFileSync(process.env.CXX || 'c++', ['-std=c++20', '-Wall', '-Wextra', '-Werror', binary + '.cpp', ...flags, '-o', binary]);
  execFileSync(binary);
  console.log('OpenRCT2 native browser input passed SDL2 hold, repeat, diagonal and modifier checks. Worker display wiring verified.');
} finally {
  fs.rmSync(temp, { force: true, recursive: true });
}

// Validate the actual generated glue without instantiating or starting the
// game. In particular, the presenter receives just the logical frame, not the
// entire shared heap. Test a fresh view after a simulated memory growth too.
if (process.argv[2]) {
  const build = process.argv[2];
  const js = fs.readFileSync(path.join(build, 'openrct2.js'), 'utf8');
  const wasm = fs.readFileSync(path.join(build, 'openrct2.wasm'));
  assert.ok(WebAssembly.validate(wasm), 'invalid browser client Wasm');
  const exports = new Set(WebAssembly.Module.exports(new WebAssembly.Module(wasm)).map(e => e.name));
  for (const name of ['Resize', 'Key', 'ContextWidth', 'ContextHeight', 'WindowScale', 'PointerMove']) {
    const binding = js.match(new RegExp('Module\\["_OpenRCT2Wasm_' + name + '"\\]=wasmExports\\["([^"]+)"\\]'));
    assert.ok(binding && exports.has(binding[1]), 'missing native binding ' + name);
  }
  const presenter = js.match(/\(\$0,\$1,\$2\)=>\{Module\["openrct2Present"\]\([^{}]*\)\}/)?.[0];
  assert.ok(presenter, 'missing generated OpenRCT2 presenter');
  const frames = [];
  const scope = {
    Module: { openrct2Present(pixels, width, height) { frames.push({ pixels, width, height }); } },
    growMemViews() { scope.HEAPU8 = scope.memory; }
  };
  const present = vm.runInNewContext('(' + presenter + ')', scope);
  for (const [offset, width, height] of [[12, 3, 4], [32, 8, 6]]) {
    const size = width * height * 4;
    scope.memory = new Uint8Array(new SharedArrayBuffer(offset + size + 8));
    scope.memory.fill(42, offset, offset + size);
    present(offset, width, height);
    const frame = frames.shift();
    assert.equal(frame.width, width);
    assert.equal(frame.height, height);
    assert.equal(frame.pixels.buffer, scope.memory.buffer);
    assert.equal(frame.pixels.byteOffset, offset);
    assert.equal(frame.pixels.length, size);
    assert.ok(frame.pixels.every(v => v === 42));
  }
  // Exercise the SDK's actual mount implementation as well as our adapter
  // mocks. The worker must preserve both files, even with the same basename.
  const fsSource = js.match(/var WORKERFS=\{[\s\S]*?\};var /)?.[0];
  assert.ok(fsSource, 'missing generated WORKERFS');
  const workerFs = vm.runInNewContext(fsSource.slice(0, -4) + 'WORKERFS', {
    ENVIRONMENT_IS_WORKER: true,
    FileReaderSync: class {},
    assert, FS: { createNode: (parent, name) => ({ parent, name }) }
  });
  const files = ['one', 'two'].map(name => new File([name], name + '/Park.sc6'));
  const tree = workerFs.mount({ opts: { files } });
  assert.equal(tree.contents.one.contents['Park.sc6'].contents, files[0]);
  assert.equal(tree.contents.two.contents['Park.sc6'].contents, files[1]);
  // Verify the generated main loop actually honors the worker's pacing veto.
  // Run the two generated dispatch methods against a counter only.
  const dispatch = js.match(/(init\(\)\{Module\["preMainLoop"\][\s\S]*?\}),nextRAF:/)?.[1];
  assert.ok(dispatch, 'missing generated main loop hooks');
  let now = 0;
  const worker = { self: { addEventListener() {} }, performance: { now: () => now } };
  vm.runInNewContext(fs.readFileSync(path.join(game, 'web/openrct2-worker.js'), 'utf8'), worker);
  const loop = vm.runInNewContext('const MainLoop = { preMainLoop: [], postMainLoop: [], ' + dispatch +
    ' }; MainLoop.init(); MainLoop', {
    Module: { preMainLoop: worker.frameDue }, ABORT: false, callUserCallback: fn => fn()
  });
  for (const rate of [60, 90, 120, 144]) for (const fps of [20, 30, 40]) {
    let frames = 0;
    worker.setFrameRate(fps);
    for (let i = 0; i < rate * 5; i++) {
      now = i * 1000 / rate;
      loop.runIter(() => frames++);
    }
    assert.equal(frames, fps * 5, 'native iterations for ' + fps + ' FPS at ' + rate + ' Hz');
  }
  console.log('Generated Emscripten dispatch respected all 12 worker pacing combinations.');
  console.log('Generated OpenRCT2 Wasm bindings, presenter and nested WORKERFS mounts passed.');
}
