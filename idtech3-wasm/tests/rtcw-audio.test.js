'use strict';

// Exercise the complete adapter with synthetic SDL samples and an inert clock.
// All DOM, transport, persistence, native and Web Audio calls are local fakes.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const adapterSource = fs.readFileSync(path.resolve(__dirname, '../games/rtcw/site/game-adapter.js'), 'utf8');

async function fixture(variant, sampleRate = 48000) {
  const data = {}, visible = {}, timers = new Map(), live = new Set(), seen = new WeakSet();
  let clock = 0, start = null, submitted = 0, callback = 0, monitor, stateChange, attached = true;
  let fail = false, join = false, joined = 0, inGame = false, wake;
  const audio = {
    sampleRate, state: 'running', destination: {},
    get currentTime() { return clock / sampleRate; },
    addEventListener(name, fn) { assert.equal(name, 'statechange'); stateChange = fn; },
    removeEventListener(name, fn) { assert.equal(fn, stateChange); stateChange = null; },
    createGain() { return {connect() {}, disconnect() {}}; },
    createBuffer(channels, n, rate) {
      assert.deepEqual([channels, n, rate], [2, 512, sampleRate]);
      const samples = [new Float32Array(n), new Float32Array(n)];
      return { getChannelData: i => samples[i] };
    },
    createBufferSource() {
      if (fail) throw new Error('synthetic allocation failure');
      return {
        connect() {}, disconnect() { live.delete(this); }, stop() { this.stopped = true; },
        start(t) {
          const at = Math.round(t * sampleRate);
          assert(at >= clock && (start === null || at >= start));
          assert(!attached && !seen.has(this.buffer));
          assert.equal(device.currentOutputBuffer, undefined);
          seen.add(this.buffer);
          assert.equal(this.buffer.getChannelData(0)[0], callback);
          assert.equal(this.buffer.getChannelData(1)[0], -callback);
          start = this.end = at + 512;
          assert(this.end - clock <= 2304);
          ++submitted;
          live.add(this);
        }
      };
    }
  };
  const mix = ({outputBuffer}) => {
    device.currentOutputBuffer = outputBuffer;
    outputBuffer.getChannelData(0).fill(++callback);
    outputBuffer.getChannelData(1).fill(-callback);
  };
  const node = {
    bufferSize: 512, onaudioprocess: mix,
    disconnect() { attached = false; },
    connect(dest) { assert.equal(dest, audio.destination); attached = true; }
  };
  const device = {scriptProcessorNode: node};
  const document = {
    documentElement: {dataset: data}, visibilityState: 'visible',
    addEventListener(k, fn) { visible[k] = fn; }, createElement() { return {}; },
    body: { appendChild() {
      const mod = sandbox.Module;
      Object.assign(mod, {
        SDL2: {audioContext: audio, audio: device}, FS: {stat: () => ({size: 1})},
        callMain() {}, pauseMainLoop() {}, _free() {}, stringToNewUTF8() {return 1;},
        _RTCW_BrowserRuntimeState() { return inGame ? 1 : 0; },
        _RTCW_BrowserJoinRequested() { const requested = join; join = false; return requested; },
        _RTCW_BrowserJoinServer() { joined++; inGame = true; return 1; }
      });
      mod.onRuntimeInitialized();
    }}
  };
  const sandbox = {
    document, File, queueMicrotask, addEventListener() {},
    performance: {now: () => clock / 48},
    location: {protocol: 'https:', host: 'example.invalid', href: 'https://example.invalid/'},
    setInterval(fn) { monitor = fn; return 1; }, clearInterval() { monitor = null; },
    setTimeout(fn, ms) { timers.set(fn, clock + ms * 48); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    fetch: async () => ({
      ok: true, json: async () => ({namespace:'fixture', version:1, variants:{[variant]:{files:[]}}}),
      arrayBuffer: async () => Uint8Array.of(0x45, 0x14, 0x72, 0x12).buffer
    })
  };
  sandbox.window = sandbox;
  const context = {
    variant, elements: {canvas: {addEventListener() {}}},
    preferences: {values: () => ({targetFps:60,qualityProfile:'balanced',playerName:'Test'})},
    shell: {setDisplay() {}, resumeAudio() {}, resize() {}},
    framework: {
      publicUrl: p => p, createOwnerDataSet: () => ({}), mountOwnerFiles: async () => {},
      createWakeClient() { return {ensureRunning: () => new Promise(resolve => {wake = resolve;})}; }
    },
    dataClient: {load:async () => ({entries: []})},
    persistence: {root:'/test', attach: async () => {}, markDirty() {}, save:async () => [true]},
    setLoading() {}, log() {}, setEngineState() {}, showRuntime() {}
  };
  vm.runInNewContext(adapterSource, sandbox);
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  await adapter.start();
  return {
    adapter, data, node, mix, live, timers,
    get attached() { return attached; },
    get submitted() { return submitted; },
    get joined() { return joined; },
    join() { join = true; monitor(); },
    async online() { wake({state:'running'}); await new Promise(resolve => setImmediate(resolve)); },
    fail() { fail = true; },
    hide(hidden) { document.visibilityState = hidden ? 'hidden' : 'visible'; start = null; visible.visibilitychange(); },
    suspend(value) { audio.state = value ? 'suspended' : 'running'; start = null; stateChange(); },
    crash() { sandbox.Module.onAbort('synthetic failure'); },
    advance(frames, guest = true) {
      clock += frames;
      for (const item of live) if (item.end <= clock) item.onended();
      for (const [fn, at] of [...timers]) if (at <= clock) { timers.delete(fn); fn(); }
      if (guest && sandbox.Module.preMainLoop() !== false) sandbox.Module.postMainLoop();
      monitor?.();
    }
  };
}

for (const id of ['rtcw-sp', 'rtcw-mp']) {
  test(id + ' feeds fresh samples on scheduled iterations with bounded lead', async () => {
    const h = await fixture(id);
    for (let i = 0; i < 90; i++) h.advance(1600);
    assert.equal(h.data.rtcwAudioGapFrames, '0');
    assert.equal(h.data.rtcwAudioFallbacks, '0');
    assert.equal(h.data.rtcwAudioPeakLead, '2304');
    assert(+h.data.rtcwAudioBlocks > 270);
    h.advance(24000);
    assert(+h.data.rtcwAudioGapFrames > 20000);
    h.crash();
    assert.equal(h.live.size, 0);
    assert.equal(h.timers.size, 0);
  });

  test(id + ' stops before exhausting the native ring and drops old sources on hide', async () => {
    const h = await fixture(id);
    h.advance(1600);
    for (let i = 0; i < 18; ++i) h.advance(576, false);
    assert.equal(h.submitted, 9);
    assert(+h.data.rtcwAudioBlocked > 0);
    h.advance(1600);
    const old = [...h.live];
    assert(old.length > 0);
    h.hide(true);
    assert(old.every(node => node.stopped));
    h.advance(48000);
    assert.equal(h.live.size, 0);
    h.hide(false);
    h.advance(1600);
    assert(h.live.size > 0);
    h.suspend(true);
    assert.equal(h.live.size, 0);
    h.suspend(false);
    h.advance(1600);
    assert(h.live.size > 0);
    h.adapter.contextLost();
    assert.equal(h.live.size, 0);
    assert.equal(h.adapter.readEngineState(), 'paused');
    await h.adapter.contextRestored();
    assert.equal(h.adapter.readEngineState(), 'crashed');
    assert.equal(h.timers.size, 0);
  });

  test(id + ' preserves unmatched devices and restores SDL on Web Audio failure', async () => {
    const old = await fixture(id, 44100);
    old.advance(1600);
    assert(old.attached && old.node.onaudioprocess === old.mix);
    assert.equal(old.submitted, 0);
    const h = await fixture(id);
    h.advance(1600);
    h.fail();
    h.advance(1600);
    assert(h.attached && h.node.onaudioprocess === h.mix);
    assert.equal(h.live.size, 0);
    assert.equal(h.timers.size, 0);
    h.advance(1600);
    assert.equal(h.data.rtcwAudioFallbacks, '1');
  });
}

test('RTCW MP retains the same audio device while the managed server transitions online', async () => {
  const h = await fixture('rtcw-mp');
  h.advance(1600);
  h.join();
  h.advance(1600);
  assert.equal(h.data.rtcwServerState, 'starting');
  assert.equal(h.joined, 0);
  const prior = h.submitted;
  await h.online();
  h.advance(1600);
  assert.equal(h.joined, 1);
  assert.equal(h.data.rtcwServerState, 'running');
  assert.equal(h.adapter.readEngineState(), 'gameplay');
  assert(h.submitted > prior && !h.attached);
  assert.equal(h.data.rtcwAudioGapFrames, '0');
  assert.equal(h.data.rtcwAudioFallbacks, '0');
});
