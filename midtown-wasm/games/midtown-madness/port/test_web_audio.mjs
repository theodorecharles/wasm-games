// Offline recording nodes exercise the exact --pre-js source without an audio device.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';
import {createTestWindow} from './test_audio_window.mjs';

const script = new vm.Script(readFileSync(new URL('./web_audio.js', import.meta.url), 'utf8'),
  {filename: 'web_audio.js'});

function fixture(options = {}) {
  const {win, contexts} = createTestWindow(options);
  const sandbox = {window: win, AudioContext: win.AudioContext, HEAPU8: new Uint8Array(65536)};
  script.runInNewContext(sandbox);
  assert.equal(contexts.length, 0, 'loading pre-js must not open an audio context');
  return {api: sandbox.MM1WebAudio, contexts, win, sandbox};
}

test('suspended clock waits for a trusted gesture and retries failed resumes', async () => {
  const options = {state: 'suspended', blocked: true};
  const {api, contexts, win} = fixture(options);
  assert.equal(api.ready(), false);
  assert.equal(api.open(), true);
  assert.equal(api.open(), true);
  assert.equal(contexts.length, 1);
  const ctx = contexts[0];
  assert.equal(api.ready(), true);
  assert.equal(api.context(), ctx);
  assert.equal(win.count('keydown'), 1);
  const id = api.create(new Uint8Array(8000), 1, 8, 8000);
  assert(api.play(id, false));
  win.emit('pointerdown', false);
  assert.equal(ctx.resumes, 0);
  assert.equal(api.status(id), 1);
  assert.equal(api.cursor(id), 0);
  win.emit('pointerdown');
  await Promise.resolve();
  assert.equal(ctx.resumes, 1);
  assert.equal(win.count('keydown'), 1);
  options.blocked = false;
  win.emit('keydown');
  await Promise.resolve();
  assert.equal(ctx.resumes, 2);
  assert.equal(win.count('keydown'), 0);
  ctx.currentTime = .25;
  assert.equal(api.cursor(id), 2000);
  ctx.change('interrupted');
  assert.equal(win.count('touchend'), 1);
  win.emit('touchend');
  assert.equal(ctx.resumes, 3);
  ctx.change('suspended');
  api.close();
  api.close();
  await Promise.resolve();
  assert.equal(ctx.closes, 1);
  assert.equal(ctx.count('statechange'), 0);
  assert.equal(win.count('pointerdown'), 0);
  assert.equal(ctx.sources[0].stops, 1);
  assert.equal(api.context(), null);
  assert.equal(api.ready(), false);
  assert.equal(api.status(id), -1);
  assert(api.open());
  assert.notEqual(api.create(new Uint8Array(1), 1, 8, 8000), id);
  api.close();
});

test('decodes unsigned 8-bit and little-endian signed 16-bit PCM from unaligned heap slices', () => {
  const {api, sandbox} = fixture();
  assert(api.open());
  const heap = sandbox.HEAPU8;
  heap.set([0, 128, 255, 64, 128, 0], 3);
  const id = api.create(heap.subarray(3, 9), 2, 8, 11025);
  assert(id > 0);
  const eight = api.voice(id).clip.buffer;
  heap.fill(0);
  assert.equal(eight.sampleRate, 11025);
  assert.deepEqual([...eight.getChannelData(0)], [-1, 127 / 128, 0]);
  assert.deepEqual([...eight.getChannelData(1)], [0, -.5, -1]);
  heap.set([0, 128, 255, 127, 0, 64, 255, 255], 1);
  const stereo = api.create(heap.subarray(1, 9), 2, 16, 44100);
  const sixteen = api.voice(stereo).clip.buffer;
  assert.deepEqual([...sixteen.getChannelData(0)], [-1, .5]);
  assert.deepEqual([...sixteen.getChannelData(1)], [32767 / 32768, -1 / 32768]);
  const mono = api.create(heap.subarray(1, 9), 1, 16, 96000);
  assert.equal(api.voice(mono).clip.buffer.numberOfChannels, 1);
  assert.deepEqual([...api.voice(mono).clip.buffer.getChannelData(0)], [-1, 32767 / 32768, .5, -1 / 32768]);
  api.close();
});

test('voice and master gain and independent stereo balance use hundredths of a decibel', () => {
  const {api} = fixture();
  assert(api.open());
  const id = api.create(new Uint8Array(8000), 1, 8, 8000);
  const v = api.voice(id);
  assert(api.setVolume(id, -2000));
  assert(api.setPan(id, 4000));
  assert.equal(v.gain.gain.value, .1);
  assert.equal(v.gain.channelCount, 2);
  assert.equal(v.gain.channelCountMode, 'explicit');
  assert.equal(v.gain.channelInterpretation, 'speakers');
  assert.equal(v.gain.outputs[0].target, v.pan);
  assert.deepEqual(v.pan.outputs.map(o => o.from), [0, 1]);
  assert.equal(v.pan.outputs[0].target, v.left);
  assert.equal(v.pan.outputs[1].target, v.right);
  assert.equal(v.left.gain.value, .01);
  assert.equal(v.right.gain.value, 1);
  assert.equal(v.left.outputs[0].to, 0);
  assert.equal(v.right.outputs[0].to, 1);
  assert.equal(v.left.outputs[0].target, v.output);
  assert.equal(v.right.outputs[0].target, v.output);
  assert(api.setMasterVolume(-4000));
  assert(api.setMasterPan(-2000));
  const master = v.output.outputs[0].target;
  const upmix = master.outputs[0].target;
  const split = upmix.outputs[0].target;
  assert(api.setStereo(false));
  assert.equal(master.channelCountMode, 'explicit');
  assert.equal(master.channelCount, 1);
  assert.equal(upmix.channelCountMode, 'explicit');
  assert.equal(upmix.channelCount, 2);
  assert(api.setStereo(true));
  assert.equal(master.channelCount, 2);
  assert.equal(master.gain.value, .01);
  assert.equal(split.outputs[0].target.gain.value, 1);
  assert.equal(split.outputs[1].target.gain.value, .1);
  const output = split.outputs[0].target.outputs[0].target;
  assert.equal(output.outputs[0].target, api.context().destination);
  assert(api.setVolume(id, -10000));
  assert(api.setPan(id, -10000));
  assert.equal(v.gain.gain.value, 0);
  assert.equal(v.left.gain.value, 1);
  assert.equal(v.right.gain.value, 0);
  v.spatial = api.context().createGain();
  v.gain.disconnect();
  v.gain.connect(v.spatial);
  v.spatial.connect(v.pan);
  assert(api.release(id));
  assert.equal(v.clip, null);
  for (const node of [v.gain, v.spatial, v.pan, v.left, v.right, v.output])
    assert.equal(node.outputs.length, 0);
  api.close();
  assert.equal(output.outputs.length, 0);
});

test('byte seeking, frequency changes and Doppler preserve sample positions across stops and loops', () => {
  const {api} = fixture();
  assert(api.open());
  const ctx = api.context();
  const id = api.create(new Uint8Array(32000), 2, 16, 8000);
  assert.equal(api.status(id), 0);
  assert(api.seek(id, 4003));
  assert.equal(api.cursor(id), 4000);
  assert(api.play(id, true));
  const first = api.voice(id).source;
  const stale = first.onended;
  assert.equal(first.outputs[0].target, api.voice(id).gain);
  assert.deepEqual(first.starts, [{time: 0, offset: .125}]);
  assert.equal(api.status(id), 5);
  ctx.currentTime = .125;
  assert(api.setFrequency(id, 16000));
  assert.equal(api.cursor(id), 8000);
  assert.equal(first.playbackRate.value, 2);
  ctx.currentTime = .25;
  assert.equal(api.cursor(id), 16000);
  assert(api.setDoppler(id, .5));
  assert.equal(first.playbackRate.value, 1);
  ctx.currentTime = .5;
  assert.equal(api.cursor(id), 24000);
  assert(api.setFrequency(id, 0));
  assert.equal(first.playbackRate.value, .5);
  ctx.currentTime = 1.25;
  assert.equal(api.cursor(id), 4000);
  assert(api.stop(id));
  assert.equal(api.status(id), 0);
  assert.equal(first.stops, 1);
  ctx.currentTime = 2;
  assert.equal(api.cursor(id), 4000);
  assert(api.play(id, true));
  const second = api.voice(id).source;
  stale();
  assert.equal(api.voice(id).source, second);
  assert.deepEqual(second.starts, [{time: 2, offset: .125}]);
  assert.equal(second.playbackRate.value, .5);
  assert(api.setDoppler(id, 1));
  assert(api.seek(id, 24001));
  assert.equal(second.stops, 1);
  assert.equal(api.cursor(id), 24000);
  assert(api.play(id, false));
  assert.equal(ctx.sources.length, 3);
  assert.equal(api.status(id), 1);
  ctx.currentTime = 2.25;
  assert.equal(api.status(id), 0);
  assert.equal(api.cursor(id), 0);
  assert(api.play(id, false));
  api.voice(id).source.onended();
  assert.equal(api.status(id), 0);
  assert.equal(api.cursor(id), 0);
  api.close();
});

test('fill replaces shared PCM while each active duplicate retains its own cursor and gain', () => {
  const options = {};
  const {api} = fixture(options);
  assert(api.open());
  const pcm = new Uint8Array(8000).fill(128);
  const a = api.create(pcm, 1, 8, 8000);
  const b = api.duplicate(a);
  const c = api.duplicate(b);
  assert(a && b && c && a !== b && b !== c);
  assert(api.setVolume(a, -2000));
  assert(api.play(a, true));
  assert(api.seek(b, 2000));
  assert(api.play(b, false));
  assert(api.seek(c, 1500));
  const ctx = api.context();
  const one = api.voice(a).source, two = api.voice(b).source;
  assert.equal(one.buffer, two.buffer);
  assert.equal(ctx.buffers.length, 1);
  ctx.currentTime = .25;
  pcm.fill(192);
  assert.equal(api.fill(a, pcm.subarray(0, 7500)), false);
  options.rejectSource = 4; // Failing the second replacement must keep both original sources.
  assert.equal(api.fill(a, pcm), false);
  assert.equal(api.voice(a).source, one);
  assert.equal(api.voice(b).source, two);
  assert.equal(one.stops + two.stops, 0);
  assert.equal(ctx.sources[2].stops, 1);
  assert.equal(ctx.sources[3].outputs.length, 0);
  assert(api.fill(b, pcm));
  const first = api.voice(a).source;
  const second = api.voice(b).source;
  assert.equal(first.buffer, second.buffer);
  assert.notEqual(first.buffer, one.buffer);
  assert.equal(first.buffer.getChannelData(0)[0], .5);
  assert.equal(one.stops + two.stops, 2);
  assert.equal(api.voice(a).gain.gain.value, .1);
  assert.equal(api.voice(b).gain.gain.value, 1);
  assert.equal(api.status(a), 5);
  assert.equal(api.status(b), 1);
  assert.equal(api.status(c), 0);
  assert.equal(api.cursor(a), 2000);
  assert.equal(api.cursor(b), 4000);
  assert.equal(api.cursor(c), 1500);
  assert.deepEqual(first.starts, [{time: .25, offset: .25}]);
  assert.deepEqual(second.starts, [{time: .25, offset: .5}]);
  assert(api.release(a));
  assert.equal(api.status(a), -1);
  assert(api.play(c, false));
  assert.equal(api.voice(c).source.buffer, second.buffer);
  assert.equal(api.voice(b).source, second);
  api.close();
});

test('reports unsupported formats, unavailable contexts, failed starts and expired handles', () => {
  const unavailable = fixture({unavailable: true}).api;
  assert.equal(unavailable.open(), false);
  assert.equal(unavailable.ready(), false);
  assert.equal(unavailable.setStereo(false), false);
  const options = {noBuffer: true};
  const {api} = fixture(options);
  const bytes = new Uint8Array(8);
  assert.equal(api.create(bytes, 1, 8, 8000), 0);
  assert(api.open());
  assert.equal(api.create(bytes, 1, 8, 8000), 0);
  options.noBuffer = false;
  for (const [pcm, channels, bits, rate] of [
    [null, 1, 8, 8000], [new Int16Array(4), 1, 16, 8000], [new Uint8Array(), 1, 8, 8000],
    [bytes.subarray(0, 7), 2, 16, 22050], [bytes, 3, 8, 22050], [bytes, 1, 24, 44100],
    [bytes, 1, 8, 7999], [bytes, 2, 16, 96001], [bytes, 1, 8, NaN],
  ]) assert.equal(api.create(pcm, channels, bits, rate), 0);
  const id = api.create(bytes, 1, 8, 8000);
  assert(id);
  options.rejectSource = 1;
  assert.equal(api.play(id, false), false);
  assert.equal(api.status(id), 0);
  assert(api.play(id, true));
  options.rejectSource = 3;
  const source = api.voice(id).source;
  assert.equal(api.seek(id, 2), false);
  assert.equal(api.voice(id).source, source);
  assert.equal(api.seek(id, 8), false);
  assert.equal(api.seek(id, -1), false);
  assert.equal(api.setDoppler(id, 0), false);
  assert.equal(api.setFrequency(id, -1), false);
  assert.equal(api.setVolume(id, Infinity), false);
  assert.equal(api.setPan(id, NaN), false);
  assert(api.release(id));
  assert.equal(api.release(id), false);
  assert.equal(api.voice(id), null);
  assert.equal(api.duplicate(id), 0);
  assert.equal(api.status(id), -1);
  assert.equal(api.cursor(id), -1);
  assert.equal(api.stop(id), false);
  assert.equal(api.play(id, true), false);
  assert.equal(api.fill(id, bytes), false);
  assert.equal(api.seek(id, 0), false);
  assert.equal(api.setDoppler(id, 1), false);
  api.context().change('closed');
  assert.equal(api.ready(), false);
  assert(api.open());
  api.close();
});


// Propagate a single PCM frame through the recorded gain/balance topology.
// This models mono and stereo speaker connections only, with a single voice.
function gainFrame(node, input) {
  assert.equal(node.channelCountMode, 'explicit');
  assert.equal(node.channelInterpretation, 'speakers');
  assert([1, 2].includes(node.channelCount));
  const [left, right = left] = input;
  const samples = node.channelCount === 1 ? [(left + right) / 2] : [left, right];
  return samples.map(value => value * node.gain.value);
}

function dryFrame(voice) {
  const buffer = voice.source.buffer;
  const input = Array.from({length: buffer.numberOfChannels}, (_, i) => buffer.getChannelData(i)[0]);
  const target = node => node.outputs[0].target;
  const balanced = (split, samples) => split.outputs.map(({target: gain, from}) =>
    gain.gain.value * samples[from]);
  assert.equal(target(voice.source), voice.gain);
  assert.equal(target(voice.gain), voice.pan);
  const pair = balanced(voice.pan, gainFrame(voice.gain, input));
  const master = target(voice.output);
  const stereo = target(master);
  return balanced(target(stereo), gainFrame(stereo, gainFrame(master, pair)));
}

function nearPair(actual, expected) {
  assert.equal(actual.length, 2);
  for (let i = 0; i < 2; i++) {
    assert(Math.abs(actual[i] - expected[i]) < 1e-7, actual + ' should equal ' + expected);
  }
}

test('mono positional input stays mono at the panner with stereo balance on bypass', () => {
  const {api, sandbox} = fixture();
  const heap = sandbox.HEAPU8.buffer;
  sandbox.HEAPU32 = new Uint32Array(heap);
  sandbox.HEAP32 = new Int32Array(heap);
  sandbox.HEAPF32 = new Float32Array(heap);
  vm.runInContext(readFileSync(new URL('./web_spatial.js', import.meta.url), 'utf8'), sandbox);
  const spatial = sandbox.MM1Spatial;
  assert(api.open());
  const id = api.create(new Uint8Array(8000).fill(192), 1, 8, 8000);
  assert(api.play(id, true));
  const v = api.voice(id);
  const source = v.source;
  nearPair(dryFrame(v), [.5, .5]);
  const i = 16;
  sandbox.HEAPU32[i] = 64;
  sandbox.HEAPU32.set([360, 360], i + 7);
  sandbox.HEAPF32.set([0, 0, 1], i + 9);
  sandbox.HEAPF32.set([1, 10], i + 13);
  for (const x of [0, 1, -1]) {
    sandbox.HEAPF32.set([x, 0, x ? 0 : 1], i + 1);
    sandbox.HEAPU32[i + 15] = 0;
    assert(spatial.source(id, i * 4));
    const panner = v.spatial;
    assert.equal(v.gain.outputs[0].target, panner);
    assert.equal(panner.outputs[0].target, v.pan);
    assert.equal(panner.channelCount, 1, 'dual mono must not reach the equal-power panner as stereo');
    assert.equal(panner.channelCountMode, 'explicit');
    assert.equal(panner.channelInterpretation, 'speakers');
    sandbox.HEAPU32[i + 15] = 2;
    assert(spatial.source(id, i * 4));
    assert.equal(v.source, source);
    assert.equal(panner.outputs.length, 0);
    assert(api.setPan(id, 2000));
    nearPair(dryFrame(v), [.05, .5]);
    assert(api.setPan(id, 0));
  }
  assert(spatial.release(id));
  api.close();
});

test('master downmix precedes balance and a new output accepts restored controls', () => {
  const {api, contexts} = fixture();
  const samples = new Uint8Array([192, 96, 128, 128]);
  for (let pass = 0; pass < 2; ++pass) {
    assert(api.open());
    const id = api.create(samples, 2, 8, 8000);
    assert(api.play(id, true));
    const voice = api.voice(id);
    nearPair(dryFrame(voice), [.5, -.25]);
    assert(api.setMasterVolume(-2000));
    assert(api.setMasterPan(-2000));
    nearPair(dryFrame(voice), [.05, -.0025]);
    assert(api.setStereo(false));
    nearPair(dryFrame(voice), [.0125, .00125]);
    assert(api.setPan(id, 10000));
    nearPair(dryFrame(voice), [-.0125, -.00125]);
    assert(api.setStereo(true));
    nearPair(dryFrame(voice), [0, -.0025]);
    const stale = voice.source.onended;
    api.close();
    assert.equal(contexts[pass].closes, 1);
    assert.equal(api.status(id), -1);
    assert.equal(voice.output.outputs.length, 0);
    stale();
    assert.equal(api.ready(), false);
  }
});
