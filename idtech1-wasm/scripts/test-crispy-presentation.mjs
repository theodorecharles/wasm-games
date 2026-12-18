#!/usr/bin/env node
// Compile only the resize branch, frame counter and SDL timing guard against
// stand-ins. No game loop, asset, window, or real browser runs in this test.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = process.env.IDTECH1_CRISPY_SOURCE_DIR || path.join(repo, '.work/crispy-doom');
const read = file => fs.readFileSync(path.join(source, 'src', file), 'utf8');
const video = read('i_video.c');
const browser = read('i_browser.c');
function excerpt(text, first, after) {
  const offset = text.indexOf(first);
  const end = text.indexOf(after, offset);
  assert.ok(offset >= 0 && end > offset, first);
  return text.slice(offset, end);
}
const resize = excerpt(video, '    if (need_resize)', '    UpdateGrab();');
const report = excerpt(video, '    SDL_RenderPresent(renderer);', '#ifndef CRISPY_WASM');
const motion = excerpt(video, 'static unsigned int resize_mouse_resets;', '#endif');
assert.match(video, /ResetMouseOnBrowserResize\(\);\s*#endif\s*I_ReadMouse\(\);/);
assert.match(video, /ResetMouseOnBrowserResize\(\);\s*#endif\s*I_ReadMouseUncapped\(\);/);
const hooks = excerpt(browser, 'static browser_frame_fn browser_frame;', 'EMSCRIPTEN_KEEPALIVE unsigned int I_BrowserRuntimeState');
assert.match(video, /SDL_WINDOWEVENT_RESIZED:\s*need_resize = true;/);
assert.match(fs.readFileSync(path.join(repo, 'wasm/CMakeLists.txt'), 'utf8'), /--wrap=SDL_GL_SetSwapInterval/);
const fixture = `
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#define EMSCRIPTEN_KEEPALIVE
typedef void (*browser_frame_fn)(void);
static int calls, presents, textures, saves, renderer;
static bool need_resize, palette_to_set;
static int width = 1440, height = 1080, dx, dy;
static int *screen = &width;
static void SDL_GetWindowSize(int *win, int *w, int *h) {
    assert(win == screen); *w = width; *h = height;
}
static void SDL_GetRelativeMouseState(int *x, int *y) {
    *x = dx; *y = dy; dx = dy = 0;
}
${motion}
static void CreateUpscaledTexture(bool force) { assert(!force); ++textures; }
static void SDL_RenderPresent(int value) { assert(value == renderer); ++presents; }
static void M_SaveDefaults(void) { ++saves; }
static void tick(void) { ++calls; }
int __real_SDL_GL_SetSwapInterval(int interval) { ++calls; return interval; }
${hooks}
static void display(void) {
${resize}
${report}
}
int main(void) {
    dx = 17;
    ResetMouseOnBrowserResize();
    assert(dx == 17 && !I_BrowserResizeMouseResets());
    width = 960; height = 720; dx = dy = 0;
    ResetMouseOnBrowserResize();
    assert(!I_BrowserResizeMouseResets());
    width = 1440; height = 1080; dx = -710; dy = 31;
    ResetMouseOnBrowserResize();
    assert(!dx && !dy && I_BrowserResizeMouseResets() == 1);
    dx = -710; dy = 31;
    ResetMouseOnBrowserResize();
    assert(dx == -710 && dy == 31 && I_BrowserResizeMouseResets() == 1);
    assert(__wrap_SDL_GL_SetSwapInterval(1) == 0);
    I_BrowserSaveDefaults();
    assert(calls == 0 && saves == 0);
    browser_frame = tick;
    assert(__wrap_SDL_GL_SetSwapInterval(1) == 1 && calls == 1);
    I_BrowserSaveDefaults();
    assert(saves == 1);
    for (int i = 0; i < 100; ++i) {
        BrowserFrame(NULL);
        assert(I_BrowserFrameCount() == (unsigned)i);
        need_resize = true;
        palette_to_set = false;
        display();
        assert(!need_resize && palette_to_set);
        assert(textures == i + 1 && presents == i + 1);
        assert(I_BrowserFrameCount() == (unsigned)presents);
    }
    display();
    assert(textures == 100 && presents == 101 && I_BrowserFrameCount() == 101);
    return 0;
}
`;
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'idtech1-present-'));
try {
  const binary = path.join(temp, 'test');
  execFileSync('cc', ['-std=c99', '-DCRISPY_WASM=1', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
    { input: fixture });
  execFileSync(binary, [], { timeout: 3000 });
  console.log('PASS Crispy pre-loop swap guard, native defaults, resize mouse reset, 100 consecutive resizes and presentation counts');
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
