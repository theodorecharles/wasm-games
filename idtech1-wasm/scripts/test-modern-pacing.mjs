#!/usr/bin/env node
// Exercise the actual timing decisions in isolation, without booting an engine.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dsda = process.env.DSDA_SOURCE_DIR || path.join(repo, 'references/dsda-doom');
const zan = process.env.ZANDRONUM_SOURCE_DIR || path.join(repo, '.work/zandronum');
const read = (root, file) => fs.readFileSync(path.join(root, file), 'utf8');
const main = read(dsda, 'prboom2/src/d_main.c');
const video = read(dsda, 'prboom2/src/SDL/i_video.c');
const hardware = read(zan, 'src/sdl/hardware.cpp');
function excerpt(text, first, after) {
  const start = text.indexOf(first);
  const end = text.indexOf(after, start + first.length);
  assert.ok(start >= 0 && end > start, first);
  return text.slice(start, end);
}
const timing = excerpt(main, 'EMSCRIPTEN_KEEPALIVE int I_BrowserTargetFPS', 'EMSCRIPTEN_KEEPALIVE unsigned int I_BrowserRuntimeState');
const counter = excerpt(main, 'static unsigned long browser_frame_count;', 'EMSCRIPTEN_KEEPALIVE int I_BrowserPlayerX');
const setter = excerpt(hardware, 'extern "C" EMSCRIPTEN_KEEPALIVE void I_BrowserSetTargetFPS', '#endif');
const frame = excerpt(main, 'static void D_DoomFrame(void)', 'static void D_DoomLoop(void)');
assert.match(frame, /if \(!D_BrowserFrameDue\(\)\)\s*return;/);
assert.doesNotMatch(frame, /browser_frame_count/);
assert.match(main, /#ifndef __EMSCRIPTEN__\s*dsda_LimitFPS\(\);\s*#endif/);
assert.match(video, /SDL_RenderPresent\(sdl_renderer\);\s*#ifdef __EMSCRIPTEN__\s*I_BrowserFramePresented\(\);/);
assert.match(video, /gld_Finish\(\);\s*#ifdef __EMSCRIPTEN__\s*I_BrowserFramePresented\(\);/);
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'idtech1-fps-'));
function compile(language, input) {
  const dest = path.join(temp, language);
  execFileSync(language === 'c' ? 'cc' : 'c++', ['-Wall', '-Werror', '-x', language, '-', '-o', dest], { input });
  execFileSync(dest, [], { timeout: 3000 });
}
try {
  compile('c', [
    '#include <assert.h>', '#include <stdbool.h>', '#define EMSCRIPTEN_KEEPALIVE',
    'typedef bool dboolean;',
    'enum { dsda_config_fps_limit, dsda_config_background_fps_limit, dsda_arg_timedemo, dsda_arg_fastdemo };',
    'static int caps[] = {120, 35}, focused = 1, demo;',
    'static double now;',
    'static double emscripten_get_now(void) { return now; }',
    'static int I_WindowFocused(void) { return focused; }',
    'static int dsda_Flag(int flag) { return demo; }',
    'static int dsda_IntConfig(int key) { return caps[key]; }',
    'static void dsda_UpdateIntConfig(int key, int value, bool persist) { assert(!persist); caps[key] = value; }',
    timing, counter,
    'int main(void) {',
    '  const int targets[] = {60, 90, 120}, displays[] = {60, 75, 90, 120, 144, 165, 240};',
    '  for (unsigned t = 0; t < 3; t++) {',
    '    const int fps = targets[t];',
    '    I_BrowserSetTargetFPS(fps);',
    '    I_BrowserSetTargetFPS(0); I_BrowserSetTargetFPS(61); I_BrowserSetTargetFPS(1000);',
    '    assert(I_BrowserTargetFPS() == fps);',
    '    for (unsigned d = 0; d < 7; d++) {',
    '      const int hz = displays[d];',
    '      int expected = 20 * (fps < hz ? fps : hz), presented = 0;',
    '      double start = now + 10000.0;',
    '      for (int i = 0; i < hz * 20; i++) {',
    '        now = start + i * 1000.0 / hz;',
    '        if (D_BrowserFrameDue()) ++presented;',
    '      }',
    '      assert(presented == expected);',
    '    }',
    '  }',
    '  assert(I_BrowserFrameCount() == 0);',
    '  I_BrowserFramePresented(); assert(I_BrowserFrameCount() == 1);',
    '  now += 60000; assert(D_BrowserFrameDue()); assert(!D_BrowserFrameDue());',
    '  focused = 0; assert(D_BrowserFrameDue()); now += 15; assert(!D_BrowserFrameDue());',
    '  now += 15; assert(D_BrowserFrameDue());',
    '  focused = 1; assert(D_BrowserFrameDue()); assert(!D_BrowserFrameDue());',
    '  demo = 1; assert(D_BrowserFrameDue()); assert(D_BrowserFrameDue());',
    '  return 0;',
    '}'
  ].join('\n'));
  compile('c++', [
    '#include <cassert>', '#define EMSCRIPTEN_KEEPALIVE',
    'static bool cl_capfps = true; static int vid_maxfps = 200;',
    setter,
    'int main() {',
    '  I_BrowserSetTargetFPS(1); assert(cl_capfps && vid_maxfps == 200);',
    '  I_BrowserSetTargetFPS(60); assert(!cl_capfps && vid_maxfps == 60);',
    '  I_BrowserSetTargetFPS(120); assert(!cl_capfps && vid_maxfps == 120);',
    '  I_BrowserSetTargetFPS(90); assert(!cl_capfps && vid_maxfps == 90);',
    '  I_BrowserSetTargetFPS(999); assert(!cl_capfps && vid_maxfps == 90);',
    '}'
  ].join('\n'));
  console.log('PASS DSDA callback scheduling across 21 rate pairs, frame accounting, pause gaps, background cadence, Zandronum setters');
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
