#!/usr/bin/env node
// No game instantiation, real clock or audio device. Use the build's raw
// generated/ loaders for the strict ABI tests, or check a packaged dist/.
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import { checkLoader, linkLoader } from '../wasm/crispy-audio/link.mjs';

const repo = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const scheduler = readFileSync(join(repo, 'wasm/crispy-audio/sdl-output.js'), 'utf8');
const explicit = process.env.IDTECH1_CRISPY_AUDIO_FIXTURES;
const fixtures = explicit || join(repo, 'web/dist');

for (const game of ['doom', 'heretic', 'hexen']) {
  const path = join(fixtures, 'crispy-' + game + '.js');
  test(game + ' generated SDL hooks and drift checks',
    {skip: !explicit && !existsSync(path) && 'Build Crispy to test SDK output'}, () => {
      const source = readFileSync(path, 'utf8');
      const installed = source.includes('function startCrispyOutput');
      const output = installed ? source : linkLoader(source);
      checkLoader(output);
      assert.ok(output.includes(scheduler.trim()));
      assert.throws(() => linkLoader(output), /SDL open hook/);
      assert.throws(() => checkLoader(output + '\n)'), SyntaxError);
      for (const [hook, marker] of [
        ['runtime', 'var ABORT=false;'],
        ['init', 'SDL2.audio={}'],
        ['copy', 'var numChannels=SDL2.audio.currentOutputBuffer'],
        ['open', installed ? 'function startCrispyOutput' : 'SDL2.audio.scriptProcessorNode=SDL2.audioContext'],
        ['close', installed ? 'if(SDL2.audio.stopOutput)' : 'if(SDL2.audio.scriptProcessorNode!=undefined)'],
      ]) {
        const check = installed ? checkLoader : linkLoader;
        assert.throws(() => check(source.replace(marker, 'unexpected')), new RegExp('SDL ' + hook + ' hook'));
        if (hook !== 'runtime') {
          // An unchanged marker with a different body must also fail.
          assert.throws(() => check(source.replace(marker, marker + ' ')), new RegExp('SDL ' + hook + ' hook'));
          assert.throws(() => check(source + ',987654:($0)=>{' + marker + '}'), new RegExp('SDL ' + hook + ' hook'));
        }
      }
      // Rebuilding unrelated game code can move the numeric EM_ASM addresses.
      if (!installed) checkLoader(linkLoader(source.replace(/,(\d+):(?=[($])/g, (_, n) => ',' + (Number(n)+8) + ':')));
    });
}

function device(state = 'running') {
  const timers = new Map(), pending = new Set(), listeners = new Set(), output = [];
  let wall = 0, frame = 0, generated = 0, connected = false, aborted = false;
  const env = {
    navigator: {userActivation: {hasBeenActive: false}},
    setTimeout(fn, ms) { timers.set(fn, wall + Math.round(ms * 48)); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  };
  const context = {
    state, sampleRate: 48000, destination: {},
    get currentTime() { return Math.floor(frame / 128) * 128 / 48000; },
    addEventListener(type, fn) { assert.equal(type, 'statechange'); listeners.add(fn); },
    removeEventListener(type, fn) { assert.equal(type, 'statechange'); listeners.delete(fn); },
    createGain() {
      return { connect(dst) { assert.equal(dst, context.destination); connected = true; },
        disconnect() { connected = false; } };
    },
    createBuffer(channels, frames, rate) {
      assert.deepEqual([channels, frames, rate], [2, 1024, 48000]);
      return [new Float32Array(frames), new Float32Array(frames)];
    },
    createBufferSource() {
      return {
        connect() { assert(connected); },
        disconnect() { pending.delete(this); },
        start(at) {
          const start = Math.round(at * 48000);
          assert(start >= frame);
          output.push({start, block: this.buffer});
          this.end = start + 1024;
          pending.add(this);
        },
        stop() { this.stopped = true; },
      };
    },
  };
  const audio = {}, sdl = {audio, audioContext: context};
  const start = runInNewContext('(' + scheduler + ')', env);
  start(sdl, 2, 1024, () => {
    const [left, right] = audio.currentOutputBuffer;
    for (let i = 0; i < left.length; ++i) {
      left[i] = generated / 65536;
      right[i] = -left[i];
      generated++;
    }
  }, () => aborted);
  assert.equal(generated, 0, 'SDL device initialization must finish before the first callback');

  function advance(samples) {
    wall += samples;
    if (context.state === 'running') frame += samples;
    for (const source of pending) if (source.end <= frame) source.onended?.();
    for (const [fn, deadline] of [...timers]) if (deadline <= wall) {
      timers.delete(fn);
      fn();
    }
    assert.equal(audio.currentOutputBuffer, undefined);
  }
  function setState(state) {
    context.state = state;
    for (const fn of listeners) fn();
    advance(0);
  }
  function stopped() {
    assert.equal(connected, false);
    assert.equal(timers.size + listeners.size + pending.size, 0);
  }
  return {audio, output, advance, setState, stopped, abort() { aborted = true; }};
}

test('immutable native slices tolerate 128–896 frames of late callback delivery', () => {
  const d = device();
  d.advance(0);
  assert.equal(d.output.length, 3);
  for (const late of [128, 256, 384, 512, 768, 896]) d.advance(1024 + late);
  assert.equal(d.audio.queueStats.underruns, 0);
  assert.equal(d.audio.queueStats.peakLeadFrames, 3200);
  assert(d.output.length > 10);
  let position = 0;
  for (const {start, block} of d.output) {
    assert.equal(start, 128 + position);
    for (let i = 0; i < 1024; ++i) {
      assert.equal(block[0][i], position / 65536);
      assert.equal(block[1][i], -position / 65536);
      position++;
    }
  }
  d.audio.stopOutput();
  d.stopped();
});

test('a stall reprimes once without replaying consumed slices', () => {
  const d = device();
  d.advance(0);
  d.advance(8192);
  assert.equal(d.output.length, 6);
  assert.equal(d.audio.queueStats.underruns, 1);
  assert.equal(d.audio.queueStats.gapFrames, 5120);
  assert.equal(d.output[3].start, 8320);
  assert.equal(d.output[3].block[0][0], 3072 / 65536);
  d.abort();
  d.advance(2048);
  d.stopped();
});

test('pre-activation callbacks never play and suspension freezes the queue', () => {
  const d = device('suspended');
  d.advance(0);
  assert.equal(d.audio.queueStats.primingCallbacks, 1);
  assert.equal(d.output.length, 0);
  d.setState('running');
  assert.equal(d.output[0].block[0][0], 1024 / 65536);
  d.setState('suspended');
  d.advance(48000);
  d.setState('running');
  assert.equal(d.output.length, 3);
  d.advance(1152);
  assert.equal(d.output.length, 4);
  d.audio.stopOutput();
  d.stopped();
});
