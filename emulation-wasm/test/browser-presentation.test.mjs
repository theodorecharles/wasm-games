import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const host = fs.readFileSync(new URL('../engine/src/jg_browser_host.cpp', import.meta.url), 'utf8');
function body(start, end) {
  const a = host.indexOf(start), b = host.indexOf(end, a + 1);
  assert(a >= 0 && b > a);
  return host.slice(a, b);
}

function check(t, code) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'emulation-host-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const out = path.join(dir, 'check');
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-x', 'c++', '-', '-o', out], { input: code });
  execFileSync(out, { cwd: dir, stdio: 'pipe' });
}

test('SDL failures do not count presentations, lose pending recovery or signal false readiness', t => {
  check(t, [
    '#include <cassert>', '#include <cstdio>', '#include <cstdint>',
    'uint8_t pixels[16]{};',
    'struct Video { uint8_t* buf = pixels; unsigned x=0,y=0,w=2,h=2,p=2; float aspect=1; } video;',
    'struct { Video* video; bool context_lost=false,running=true,first_frame=false;',
    'unsigned presentation_failures=0,frames=0; int output_width=2,output_height=2,renderer=1,texture=1; } host{&video};',
    'int fault, callbacks, flips, errors;',
    'bool ensure_texture() { return fault!=1; }',
    'int SDL_UpdateTexture(int,void*,const void*,int) { return fault==2?-1:0; }',
    'int SDL_SetRenderDrawColor(int,int,int,int,int) { return fault==3?-1:0; }',
    'int SDL_RenderClear(int) { return fault==4?-1:0; }',
    'int SDL_RenderCopy(int,int,void*,void*) { return fault==5?-1:0; }',
    'void SDL_RenderPresent(int) { ++flips; }',
    'const char* SDL_GetError() { return "injected"; }',
    'void browser_frame_presented(int,int,float,unsigned long) { ++callbacks; }',
    'void browser_video_error() { ++errors; }',
    body('void presentation_failed(', 'unsigned keyboard_button('),
    'int main() {',
    ' for(fault=1;fault<=5;fault++) {',
    '   host = {&video}; flips=callbacks=errors=0;',
    '   render_frame(); render_frame();',
    '   assert(!host.first_frame && !host.frames && !callbacks && !flips && host.running);',
    '   host.context_lost=true; render_frame(); host.context_lost=false;',
    '   assert(!errors && host.running);',
    '   int prev=fault; fault=0; render_frame(); fault=prev;',
    '   assert(host.first_frame && host.frames==1 && flips==1 && callbacks==1);',
    '   render_frame(); render_frame(); assert(host.running && !errors); render_frame();',
    '   assert(!host.running && errors==1 && host.frames==1 && flips==1 && callbacks==1);',
    ' }',
    '}'
  ].join('\n'));
});

test('A rejected, empty or interrupted quicksave preserves the previous PS1 state', t => {
  check(t, [
    '#include <cassert>', '#include <cstdio>', '#include <fstream>', '#include <string>',
    '#include <algorithm>', '#include <filesystem>',
    'struct { std::string state_path="."; bool game_loaded=true; } host;',
    'int fault, commits;',
    'void browser_persistence_dirty(int value) { commits+=value; }',
    'int jg_state_save(const char* path) {',
    '  std::ofstream stream(path);',
    '  if (fault!=2) stream << (fault ? "partial" : "complete");',
    '  if (fault==3) throw 1;',
    '  return fault!=1;',
    '}',
    body('std::string state_file(', 'unsigned core_button_index('),
    body('extern "C" int emulation_host_save_state(', 'extern "C" int emulation_host_load_state('),
    'std::string contents() { std::ifstream stream(state_file(0)); std::string s; stream>>s; return s; }',
    'int main() {',
    ' std::ofstream(state_file(0)) << "original";',
    ' for(fault=1;fault<=3;++fault) {',
    '   assert(!emulation_host_save_state(0) && contents()=="original" && !commits);',
    '   assert(!std::filesystem::exists("slot0.state.pending"));',
    ' }',
    ' fault=0; assert(emulation_host_save_state(0) && contents()=="complete" && commits==1);',
    ' std::filesystem::create_directory(state_file(1));',
    ' assert(!emulation_host_save_state(1) && commits==1 && !std::filesystem::exists("slot1.state.pending"));',
    '}'
  ].join('\n'));
});
