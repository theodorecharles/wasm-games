#!/usr/bin/env node
'use strict';

// Exercise the generated SDL conversion and inserted bridge in isolation.
// No browser audio device, DOSBox instance or game data is required.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');
const { install, audioBridge } = require('./bind-sdl');

const loader = readFileSync(process.argv[2] || join(__dirname, '../web/dist/dosbox.js'), 'utf8');
assert.equal(loader.split(audioBridge).length, 2, 'expected one audio bridge in the built loader');
assert.throws(() => install(loader), /Unexpected DOSBox SDL/, 'cannot install twice');
const start = loader.indexOf('fillWebAudioBufferFromHeap(');
const end = loader.indexOf(',joystickEventState:1', start);
assert.ok(start >= 0 && end > start, 'review generated SDL converter layout');
const converter = loader.slice(start, end);

function create(variant) {
  const sandbox = { Module: {}, WASM_GAME_VARIANT: variant };
  const SDL = runInNewContext('({' + converter + '})', sandbox);
  sandbox.SDL = SDL;
  const original = SDL.fillWebAudioBufferFromHeap;
  runInNewContext(audioBridge, sandbox);
  assert.equal(SDL.fillWebAudioBufferFromHeap !== original, ['duke1', 'simcity2000'].includes(variant));
  const reset = () => { SDL.audio = { format: 32784, channels: 2 }; }; // AUDIO_S16LSB
  reset();

  function render(input, sampleRate, blocks) {
    const frames = input.length / 2;
    const output = new Float32Array(input.length);
    sandbox.HEAP16 = input;
    for (let cursor = 0, n = 0; cursor < frames; n++) {
      const size = Math.min(blocks[n % blocks.length], frames - cursor);
      const data = [new Float32Array(size), new Float32Array(size)];
      SDL.fillWebAudioBufferFromHeap(4 * cursor, size, {
        getChannelData: channel => data[channel], numberOfChannels: 2, sampleRate
      });
      for (let i = 0; i < size; i++) {
        output[2 * (cursor + i)] = data[0][i];
        output[2 * (cursor + i) + 1] = data[1][i];
      }
      cursor += size;
    }
    return output;
  }
  return { reset, render };
}

const fixture = new Int16Array([5000, -5000, -5000, 5000, 0, 0, -32768, 32767]);
for (const variant of ['jill1', 'jill2', 'jill3', 'jazz', 'duke2', 'gta', 'nfs', 'suite', undefined]) {
  const out = create(variant).render(fixture, 44100, [2]);
  assert.deepEqual(Array.from(out), Array.from(fixture, sample => sample / 32768));
}

function check(variant, rate) {
  const duke = variant === 'duke1';
  const offset = duke ? -5000 : 11000;
  const frequency = duke ? 997 : 58;
  const input = new Int16Array(rate * 4);
  for (let i = 0; i < 2 * rate; i++) {
    input[2 * i] = offset + Math.round(3500 * Math.sin(i * 2 * Math.PI * frequency / rate));
    input[2 * i + 1] = duke ? 5000 : 0;
  }
  const a = create(variant), b = create(variant);
  const output = a.render(input, rate, [1, 511, 63, 8192, 17]);
  assert.deepEqual(output, b.render(input, rate, [2 * rate]), 'filter must span buffers');
  let sum = 0, energy = 0, source = 0;
  for (let i = 0; i < 2 * rate; i++) {
    const x = output[2 * i];
    assert.equal(output[2 * i + 1], 0, 'channel cross-talk');
    if (i < rate) continue; // Discard the startup transient.
    sum += x;
    energy += x * x;
    source += ((input[2 * i] - offset) / 32768) ** 2;
  }
  assert.ok(Math.abs(sum / rate) < 1e-7, 'remaining DC offset');
  assert.ok(Math.abs(10 * Math.log10(energy / source)) < 0.01, 'audible tone gain');
  const silence = new Int16Array(2 * rate);
  assert.ok(a.render(silence, rate, [1024]).subarray(rate).every(x => Math.abs(x) < 1e-9), 'ringing in silence');
  a.render(input, rate, [257]);
  a.reset();
  assert.ok(a.render(silence, rate, [256]).every(x => x === 0), 'stale history across streams');
  assert.ok(b.render(silence, rate + 100, [256]).every(x => x === 0), 'stale history across rates');
  if (!duke) {
    const transition = new Int16Array(4 * rate);
    transition.fill(-32768, 0, 2 * rate);
    transition.fill(32767, 2 * rate);
    const guarded = b.render(transition, rate, [1024]);
    assert.ok(guarded.every(x => Number.isFinite(x) && Math.abs(x) <= 1), 'bounded SimCity output');
    assert.ok(guarded.subarray(3 * rate).every(x => Math.abs(x) < 1e-9), 'DC after a rail transition');
  }
}

for (const rate of [8000, 11025, 22050, 32000, 44100, 48000, 49716, 96000]) {
  check('duke1', rate);
  check('simcity2000', rate);
}
console.log('SDL variant selection, signed PCM, DC filtering, stereo isolation, gain and resets passed at 8 rates');
