'use strict';
// No browser, real playback devices, retail media or client startup.
// Optionally pass the separately built test-audio-driver.c JS fixture.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../downstream/worker/cod2-audio.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

class Events {
  constructor() { this.callbacks = new Map(); }
  addEventListener(name, fn) { this.callbacks.set(name, fn); }
  removeEventListener(name, fn) { assert.equal(this.callbacks.get(name), fn); this.callbacks.delete(name); }
  fire(name, event) { this.callbacks.get(name)?.(event); }
}
function param() {
  return { value: 0, setTargetAtTime(v) { this.value = v; } };
}
class FakeNode {
  constructor() {
    this.outputs = [];
    for (const p of ['gain','playbackRate','threshold','knee','ratio','attack','release']) this[p] = param();
  }
  connect(...args) { this.outputs.push(args); }
  disconnect() { this.outputs = []; }
  start(when, offset) { this.when = when; this.offset = offset; }
  stop() { this.stopped = true; }
}
const contexts = [];
class FakeContext {
  constructor() {
    contexts.push(this);
    this.sources = [];
    this.gains = [];
    this.decodes = [];
    this.currentTime = 1;
    this.sampleRate = 48000;
    this.state = 'suspended';
  }
  createGain() { const node = new FakeNode(); this.gains.push(node); return node; }
  createBufferSource() { const node = new FakeNode(); this.sources.push(node); return node; }
  createChannelMerger() { return new FakeNode(); }
  createChannelSplitter() { return new FakeNode(); }
  createDynamicsCompressor() { return new FakeNode(); }
  createBuffer(channels, frames, rate) {
    const pcm = Array.from({ length:channels }, () => new Float32Array(frames));
    return { length:frames, numberOfChannels:channels, duration:frames/rate,
      getChannelData(ch) { return pcm[ch]; } };
  }
  decodeAudioData(bytes) {
    assert.ok(bytes.byteLength);
    return new Promise((resolve, reject) => this.decodes.push({ resolve, reject }));
  }
  async resume() { this.state = 'running'; }
  async close() { this.state = 'closed'; }
}

async function run() {
  const bare = vm.runInNewContext(source + '\ncreateCod2Audio();', {});
  bare.resume();
  bare.handle({ op:'reset' });
  bare.close();

  const page = new Events(), doc = new Events(), errors = [];
  const factory = vm.runInNewContext(source + '\ncreateCod2Audio;', {
    AudioContext: FakeContext, window:page, document:doc, Uint8Array
  });
  const bridge = factory({ log: value => errors.push(value) });
  page.fire('pointerdown', { isTrusted:false });
  assert.equal(contexts.length, 0);
  bridge.resume();
  const [ctx] = contexts;
  assert.equal(ctx.state, 'running');
  ctx.state = 'suspended';
  page.fire('keydown', { isTrusted:true, repeat:false });
  assert.equal(ctx.state, 'running');
  assert.equal(contexts.length, 1);
  const packet = { id:0, op:'play', channels:2, bits:16, rate:8000,
    frames:2, data:Uint8Array.of(0,64,0,192,0,128,255,127),
    left:0.8, right:0.4, speed:1.25, offset:0, loop:true };
  bridge.handle(packet);
  const first = ctx.sources[0];
  assert.deepEqual([...first.buffer.getChannelData(0)], [0.5,-1]);
  assert.deepEqual([...first.buffer.getChannelData(1)], [-0.5,32767/32768]);
  assert.equal(first.loop, true);
  assert.equal(first.playbackRate.value, 1.25);
  bridge.handle({ ...packet, op:'change', left:0, speed:0.5 });
  assert.equal(ctx.gains[1].gain.value, 0);
  assert.equal(ctx.gains[2].gain.value, 0.4);
  assert.equal(first.playbackRate.value, 0.5);
  page.fire('blur');
  assert.equal(ctx.gains[0].gain.value, 0);
  doc.hidden = true;
  page.fire('focus');
  assert.equal(ctx.gains[0].gain.value, 0);
  doc.hidden = false;
  doc.fire('visibilitychange');
  assert.equal(ctx.gains[0].gain.value, 1);

  const mono = { ...packet, channels:1, bits:8, data:Uint8Array.of(128,192) };
  bridge.handle(mono);
  assert.ok(first.stopped);
  const second = ctx.sources[1];
  assert.deepEqual([...second.buffer.getChannelData(0)], [0,0.5]);
  const splitter = second.outputs[0][0];
  assert.deepEqual(splitter.outputs.map(out => out[1]), [0,0]);
  bridge.handle({ op:'stop', id:0 });
  assert.ok(second.stopped);

  const compressed = { ...packet, id:5, bits:0, frames:8000 };
  bridge.handle(compressed);
  bridge.handle({ op:'stop', id:5 });
  ctx.decodes[0].resolve(ctx.createBuffer(2,48000,48000));
  await flush();
  assert.equal(ctx.sources.length, 2, 'stopped asynchronous decode must not play');
  bridge.handle(compressed);
  bridge.handle({ ...compressed, op:'change', speed:0.5, left:0.22 });
  ctx.currentTime += 0.25;
  ctx.decodes[1].resolve(ctx.createBuffer(2,48000,48000));
  await flush();
  assert.equal(ctx.sources[2].offset, 0.125);
  assert.equal(ctx.sources[2].playbackRate.value, 0.5);
  assert.equal(ctx.gains.at(-2).gain.value, 0.22);
  bridge.handle({ op:'reset' });
  assert.ok(ctx.sources[2].stopped);

  const raw = { ...mono, id:3, op:'raw', frames:800, data:new Uint8Array(800), speed:1, loop:false };
  for (let n=0; n<20; n++) bridge.handle(raw);
  assert.equal(ctx.sources[4].when, ctx.sources[3].when + 0.1);
  assert.ok(ctx.sources.length <= 9, 'bounded queue');
  bridge.handle({ op:'stop', id:3 });
  assert.ok(ctx.sources.every(item => item.stopped));
  assert.deepEqual(errors, []);

  if (process.argv[2]) {
    const createFixture = require(path.resolve(process.argv[2]));
    const packets = [];
    const fixture = await createFixture({
      onAudio(value) {
        const packet = structuredClone(value, { transfer: value.data ? [value.data.buffer] : [] });
        packets.push(packet);
        bridge.handle(packet);
      }
    });
    const result = fixture._cod2_audio_fixture();
    assert.equal(result, 0, 'native driver check at C line ' + result);
    const starts = packets.filter(p => p.op === 'play');
    assert.equal(starts.length, 4);
    assert.equal(starts[0].rate, 8000);
    assert.equal(starts[0].speed, 2);
    assert.equal(starts[0].offset, 0.25);
    assert.equal(starts[1].speed, 1);
    assert.ok(starts[1].offset >= 0.25);
    assert.equal(starts[2].loop, true);
    assert.equal(starts[2].left, 0);
    assert.equal(starts[2].right, 0.5);
    const pan = packets.find(p => p.op === 'change' && p.id === starts[2].id);
    assert.equal(pan.left, 0.5);
    assert.equal(pan.right, 0);
    assert.equal(starts[3].bits, 0);
    assert.equal(starts[3].frames, 2304);
    assert.equal(starts[3].data.length, 844);
    assert.equal(packets.at(-1).op, 'reset');
    ctx.decodes.at(-1).resolve(ctx.createBuffer(2,48000,48000));
    await flush();
    assert.ok(ctx.sources.every(item => item.stopped));
    console.log('Patched WASM driver fixture passed with ' + packets.length + ' worker packets');
  }
  assert.deepEqual(errors, []);
  bridge.handle({ ...packet, frames:65536 });
  assert.match(errors[0], /Invalid/);
  bridge.handle(compressed);
  const count = ctx.sources.length;
  bridge.close();
  bridge.close();
  ctx.decodes.at(-1).resolve(ctx.createBuffer(2,48000,48000));
  await flush();
  assert.equal(ctx.sources.length, count);
  assert.equal(ctx.state, 'closed');
  assert.equal(page.callbacks.size + doc.callbacks.size, 0);
  console.log('CoD2 audio bridge tests passed using simulated Web Audio');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
