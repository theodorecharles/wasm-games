import { strict as assert } from 'node:assert';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

test('host keeps cartridge time on slow and high refresh displays with bounded recovery', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'emulation-clock-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const out = path.join(temp, 'clock');
  const include = fileURLToPath(new URL('../engine/include/', import.meta.url));
  const host = fs.readFileSync(new URL('../engine/src/jg_browser_host.cpp', import.meta.url), 'utf8');
  const cap = host.match(/kCoreSystemName = "snes";\s*constexpr unsigned kMaxCatchupFrames = (\d+);/);
  assert.ok(cap);
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-I', include, '-x', 'c++', '-', '-o', out], {
    input: `
      #include <cassert>
      #include <cmath>
      #include "browser_frame_clock.h"
      int main() {
        for (double fps : {60.098812, 50.006979}) {
          const double interval = 1000.0 / fps;
          for (int hz : {24, 30, 50, 60, 75, 120, 144}) {
            BrowserFrameClock timer;
            unsigned total = 0;
            for (int i = 0; i <= 30 * hz; ++i) {
              timer.advance(i * 1000.0 / hz, interval);
              unsigned count = 0;
              while (count < ${cap[1]} && timer.take(interval)) ++count;
              total += count;
              if (i == 0) assert(count == 1);
            }
            assert(std::abs(total - 30 * fps) <= 1.0);
            timer.advance(1000000.0, interval);
            assert(timer.take(interval) && !timer.take(interval));
            timer.advance(1000200.0, interval);
            int pending = 0;
            while (timer.take(interval)) ++pending;
            assert(pending == 5);
            timer.reset();
            timer.advance(0, interval);
            assert(timer.take(interval) && !timer.take(interval));
          }
        }
      }
    `
  });
  execFileSync(out);
});

test('SNES audio tolerates changing callback rates, loading and short recording stalls', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'snes-audio-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const out = path.join(temp, 'audio');
  const include = fileURLToPath(new URL('../engine/include/', import.meta.url));
  const source = fileURLToPath(new URL('./native/snes-audio-clock.cpp', import.meta.url));
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-O2', '-I', include, source, '-o', out]);
  const results = execFileSync(out, { encoding: 'utf8' });
  assert.match(results, /Runs 768, old watermark failures [1-9]\d*, revised failures 0/);
  assert.match(results, /Stress runs 1536, RC6 failures [1-9]\d*, revised failures 0/);
});

test('SDL swap interval runs after main loop registration and before the first guest tick', () => {
  const host = fs.readFileSync(new URL('../engine/src/jg_browser_host.cpp', import.meta.url), 'utf8');
  const register = 'emscripten_set_main_loop_arg(main_loop, nullptr, 0, 0);';
  assert.equal(host.split(register).length, 2);
  assert.ok(host.indexOf('host.initialized = true;') < host.indexOf(register));
  assert.ok(host.indexOf(register) < host.indexOf('if (!initialize_sdl())'));
  assert.ok(host.indexOf('if (!initialize_sdl())') < host.indexOf('host.running = true;'));
  assert.match(host, /void main_loop\(void \*\) \{\s*if \(!host.running \|\| host.context_lost\) return;/);
  assert.match(host, /if \(!emulation_host_boot\(&options\)\) \{[^}]*emulation_host_shutdown\(\);/);
  assert.match(host, /void emulation_host_shutdown\(void\) \{[^}]*emscripten_cancel_main_loop\(\);/);
});

test('SNES post-resampler headroom preserves normal samples and rounds peaks on both rails', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'snes-level-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const out = path.join(temp, 'peak');
  const include = fileURLToPath(new URL('../engine/include/', import.meta.url));
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-I', include, '-x', 'c++', '-', '-o', out], {
    input: `
      #include <cassert>
      #include <cmath>
      #include "snes_audio.h"
      int main() {
        float previous = 0;
        for (int i = 0; i <= 2000; i++) {
          const float input = i / 1000.0f, output = snesLimitPeak(input);
          if (i <= 900) assert(input == output);
          if (i) assert(output > previous);
          assert(output < 1 && snesLimitPeak(-input) == -output);
          previous = output;
        }
        assert(snesLimitPeak(INFINITY) == 0 && snesLimitPeak(NAN) == 0);
      }
    `
  });
  execFileSync(out);
});

test('direct SDL and scheduled SNES audio withhold the first read until their own reserve', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'emulation-clock-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const out = path.join(temp, 'gate');
  const include = fileURLToPath(new URL('../engine/include/', import.meta.url));
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-I', include, '-x', 'c++', '-', '-o', out], {
    input: `
      #include <cassert>
      #include "browser_frame_clock.h"
      template<class Gate>
      void check(unsigned threshold) {
        Gate gate;
        for (int load = 0; load < 3; ++load) {
          assert(!gate.ready(0, 1024, 48000));
          assert(!gate.ready(threshold - 1, 1024, 48000));
          assert(gate.ready(threshold, 1024, 48000));
          assert(gate.ready(256, 1024, 48000));
          assert(gate.ready(0, 1024, 48000));
          gate.reset();
        }
      }
      int main() {
        check<DirectAudioGate>(3648);
        check<SnesAudioGate>(5248);
      }
    `
  });
  execFileSync(out);
});

test('direct audio preserves partial ticks, sample alignment and the catch-up limit', t => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'direct-audio-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const out = path.join(temp, 'clock');
  const include = fileURLToPath(new URL('../engine/include/', import.meta.url));
  execFileSync(process.env.CXX || 'c++', ['-std=c++17', '-I', include, '-x', 'c++', '-', '-o', out], {
    input: '#include <cassert>\n#include "browser_frame_clock.h"\n' + String.raw`
      int main() {
        BrowserFrameClock direct, scheduled;
        for (auto* clock : {&direct, &scheduled}) {
          const bool partial = clock == &direct;
          clock->advance(0, 16, partial);
          assert(clock->take(16));
          clock->advance(15, 16, partial);
          assert(!clock->take(16));
          clock->advance(90, 16, partial);
          for (int i = 0; i < 5; ++i) assert(clock->take(16));
          assert(!clock->take(16));
          clock->advance(96, 16, partial);
          assert(clock->take(16) == partial);
          clock->advance(296, 16, partial);
          for (int i = 0; i < 5; ++i) assert(clock->take(16));
          assert(!clock->take(16));
          clock->advance(800, 16, partial);
          assert(clock->take(16) && !clock->take(16));
        }
        DirectAudioGate gate;
        for (int i = 0; i < 3; ++i) {
          gate.reset();
          gate.observe(0, 1, 2);
          gate.observe(20, 1, 2);
          assert(gate.prefix(3647, 1024, 48000, 3, 75) == 1024);
          assert(!gate.started);
          const auto padding = gate.prefix(3648, 1024, 48000, 3, 75);
          assert(padding == 528 || padding == 529);
          assert(gate.prefix(1, 1024, 48000, 3, 80) == 0);
          gate.observe(130, 2, 800);
          assert(gate.prefix(0, 1024, 48000, 3, 137) == 0);
          gate.reset();
          gate.observe(0, 1, 200);
          assert(gate.prefix(3648, 1024, 48000, 3, 70) == 1024);
          assert(gate.prefix(3648, 1024, 48000, 3, 90) == 512);
          assert(gate.prefix(0, 1024, 48000, 3, 110) == 0);
          gate.reset();
          gate.observe(0, 1, 200);
          gate.observe(400, 1, 2);
          assert(gate.prefix(3648, 1024, 48000, 3, 500) == 0);
        }
      }
    `
  });
  execFileSync(out);
});
