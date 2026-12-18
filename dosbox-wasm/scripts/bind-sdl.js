#!/usr/bin/env node
'use strict';

// Insert a small bridge *inside* MODULARIZE. Both release JS loaders keep
// SDL private. Reuse the Web Audio context unlocked by Play without replacing
// the browser's AudioContext constructor or changing the paired Wasm module.
const fs = require('node:fs');

function bindBrowserAudio(Module, SDL) {
  if (Module.dosboxAudioContext) SDL.audioContext = Module.dosboxAudioContext;
  Module.resumeDosBoxAudio = () => {
    const audio = SDL.audioContext;
    if (audio?.state === 'suspended' || audio?.state === 'interrupted') return audio.resume();
  };
}

// Each image uses the same loader. Only the affected variant installs a
// converter. If a future build couples the PC speaker in native DOSBox,
// retire the Duke bridge here to avoid filtering that stream twice.
function coupleDukeSpeaker(SDL) {
  if (globalThis.WASM_GAME_VARIANT !== 'duke1') return;
  const fill = SDL.fillWebAudioBufferFromHeap;
  let stream, rate, alpha, gain;
  const levels = [];
  SDL.fillWebAudioBufferFromHeap = function (ptr, frames, buffer) {
    fill.call(this, ptr, frames, buffer);
    if (!frames) return;
    // Use the SDL buffer rate, before Web Audio resampling. History belongs
    // to a channel and stream, never to a particular Web Audio buffer.
    if (stream !== SDL.audio || rate !== buffer.sampleRate) {
      stream = SDL.audio;
      rate = buffer.sampleRate;
      alpha = -Math.expm1(-2 * Math.PI * 15 / rate);
      gain = 1 - alpha / 2;
      levels.length = 0;
    }
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      const samples = buffer.getChannelData(c);
      let level = levels[c] ?? samples[0];
      for (let i = 0; i < frames; i++) {
        const delta = samples[i] - level;
        level += alpha * delta;
        samples[i] = delta * gain;
      }
      levels[c] = level;
    }
  };
}

function coupleSimCityAudio(SDL) {
  if (globalThis.WASM_GAME_VARIANT !== 'simcity2000') return;
  const fill = SDL.fillWebAudioBufferFromHeap;
  let stream, rate, b0, a1, a2;
  const state = [];
  SDL.fillWebAudioBufferFromHeap = function (ptr, frames, buffer) {
    fill.call(this, ptr, frames, buffer);
    if (!frames) return;
    // SimCity's sustained musical notes can carry a large positive offset.
    // Apply a 12 Hz Butterworth high-pass before browser resampling. Maintain
    // two history values per channel across SDL buffers, including rests.
    if (stream !== SDL.audio || rate !== buffer.sampleRate) {
      stream = SDL.audio;
      rate = buffer.sampleRate;
      const k = Math.tan(Math.PI * 12 / rate);
      b0 = 1 / (1 + Math.SQRT2 * k + k * k);
      a1 = 2 * (k * k - 1) * b0;
      a2 = (1 - Math.SQRT2 * k + k * k) * b0;
      state.length = 0;
    }
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      const samples = buffer.getChannelData(c);
      const history = state[c] || (state[c] = [0, 0]);
      let [z1, z2] = history;
      for (let i = 0; i < frames; i++) {
        const x = b0 * samples[i];
        const y = x + z1;
        z1 = z2 - 2 * x - a1 * y;
        z2 = x - a2 * y;
        samples[i] = Math.max(-1, Math.min(1, y));
      }
      history[0] = z1;
      history[1] = z2;
    }
  };
}

// MODULARIZE keeps SDL private. Stringify standalone functions so the
// bridge shares the loader's SDL instance without exposing it globally.
const audioBridge = '(' + bindBrowserAudio.toString() + ')(Module, SDL);' +
  '(' + coupleDukeSpeaker.toString() + ')(SDL);' +
  '(' + coupleSimCityAudio.toString() + ')(SDL);';

function install(source) {
  const marker = 'Module["FS"]=FS;';
  if (source.split(marker).length !== 2 || !source.includes('SDL.openAudioContext()') ||
      !source.includes('SDL.audioContext=new AudioContext') || !source.includes('fillWebAudioBufferFromHeap(') ||
      source.includes('resumeDosBoxAudio')) {
    throw new Error('Unexpected DOSBox SDL module layout. Review the browser audio bridge.');
  }
  return source.replace(marker, () => marker + audioBridge);
}

if (require.main === module) {
  const [input, output] = process.argv.slice(2);
  if (!input || !output || input === output) throw new Error('Expected distinct input and output JS paths.');
  fs.writeFileSync(output, install(fs.readFileSync(input, 'utf8')));
}
module.exports = { install, bindBrowserAudio, audioBridge };
