import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = fs.readFileSync(new URL('../web/game-adapter.js', import.meta.url), 'utf8');
const scheduler = source.slice(source.indexOf('  function scheduleSnesAudio('), source.indexOf('  function stopNative('));

function fixture(rate = 48000, frames = 1024, queued) {
  let now = 0;
  let timer = null;
  let changed = null;
  let sequence = 0, primed = false, starved = 0;
  const logs = [], sources = [];
  const node = {
    bufferSize: frames, connected: true,
    disconnect() { this.connected = false; },
    connect(destination) { assert.equal(destination, context.destination); this.connected = true; },
    onaudioprocess(event) {
      assert.equal(this, node);
      device.currentOutputBuffer = event.outputBuffer;
      const [a, b] = device.currentOutputBuffer.channels;
      let count = frames;
      if (queued !== undefined) {
        if (queued >= 2 * frames + Math.ceil(rate / 15)) primed = true;
        count = primed ? Math.min(frames, queued) : 0;
        queued -= count;
        if (primed) starved += frames - count;
      }
      for (let i = 0; i < count; i++) {
        a[i] = ++sequence;
        b[i] = -sequence;
      }
    }
  };
  const device = { scriptProcessorNode: node };
  const context = {
    destination: {}, state: 'running', sampleRate: rate,
    get currentTime() { return now / rate; },
    createBuffer(n, size, hz) {
      assert.deepEqual([n, size, hz], [2, frames, rate]);
      return { channels: [new Float32Array(size), new Float32Array(size)] };
    },
    createGain() { return { connect() {}, disconnect() {} }; },
    createBufferSource() {
      return {
        connect() {}, disconnect() { this.disconnected = true; },
        start(time) {
          this.at = Math.round(time * rate);
          assert.ok(this.at >= now);
          sources.push(this);
        },
        stop() { this.stopped = true; }
      };
    },
    addEventListener(name, handler) { assert.equal(name, 'statechange'); changed = handler; },
    removeEventListener(name, handler) { assert.equal(changed, handler); changed = null; }
  };
  const module = { SDL2: { audio: device, audioContext: context } };
  if (queued !== undefined) module._Emulation_BrowserAudioQueued = () => queued;
  const start = vm.runInNewContext(scheduler + '\nscheduleSnesAudio', {
    runtime: { context: { log: line => logs.push(line) } },
    setTimeout(fn, delay) {
      assert.equal(timer, null);
      timer = { fn, at: now + delay * rate / 1000 };
      return timer;
    },
    clearTimeout(id) { if (id === timer) timer = null; },
    clearInterval() {}
  });
  const output = start(module);
  const state = next => { context.state = next; changed(); };
  const advance = (delta = 0, supply, timers = true) => {
    now += delta;
    for (const item of sources) {
      if (!item.disconnected && item.at + frames <= now) item.onended?.();
    }
    if (supply !== undefined) {
      queued += supply;
      const current = timer;
      module.emulationAudioRefill?.();
      assert.equal(timer, current);
    }
    if (timers && timer && timer.at <= now) {
      const { fn } = timer;
      timer = null;
      fn();
    }
  };
  return { module, output, start, logs, sources, node, device, state, context, advance,
    queue: () => ({ queued, starved }),
    load() {
      if (queued !== undefined) queued = 0;
      primed = false;
      module.emulationAudioReset();
    }
  };
}

test('SNES output retains every stereo sample across irregular 17–42 ms callback intervals', () => {
  for (const rate of [44100, 48000]) {
    const { module, output, advance, sources, node, device } = fixture(rate);
    assert.equal(node.connected, false);
    assert.equal(node.onaudioprocess, null);
    assert.equal(sources.length, 0);
    advance();
    for (let i = 0; i < 200; i++) advance(Math.round(rate * [17, 33, 35, 42, 23][i % 5] / 1000));
    assert.equal(output.stats.gapFrames, 0);
    assert.equal(output.stats.fallbacks, 0);
    assert.equal(output.stats.submitted, sources.length);
    assert.ok(sources.length > 240);
    assert.equal(new Set(sources.map(item => item.buffer)).size, sources.length);
    assert.equal(device.currentOutputBuffer, undefined);
    for (const [i, item] of sources.entries()) {
      assert.equal(item.at, 256 + i * 1024);
      const [left, right] = item.buffer.channels;
      for (let j = 0; j < 1024; j++) {
        assert.equal(left[j], i * 1024 + j + 1);
        assert.equal(right[j], -left[j]);
      }
    }
    output.stop();
    assert.ok(sources.every(item => item.disconnected));
    assert.equal(module.emulationAudioReset, undefined);
  }
});

test('SNES quickload, graphics pause, suspend and close manage pending output', () => {
  const { module, output, advance, sources, state } = fixture();
  advance();
  assert.equal(sources.length, 3);
  state('suspended');
  advance();
  assert.equal(sources.length, 3);
  state('running');
  advance();
  assert.equal(sources.length, 3);
  module.emulationAudioReset();
  assert.ok(sources.every(item => item.stopped));
  advance();
  assert.equal(sources.length, 6);
  output.pause();
  advance(8192);
  assert.equal(sources.length, 6);
  assert.ok(sources.every(item => item.stopped));
  output.resume();
  advance();
  assert.equal(sources.length, 9);
  assert.equal(output.stats.gapFrames, 0);
  output.stop();
  advance(8192);
  assert.equal(sources.length, 9);
});

test('SNES audio reports true scheduling gaps and restores SDL on unsupported output', () => {
  const { output, start, logs, advance, node, context, sources } = fixture();
  assert.equal(start({}), null);
  advance();
  advance(4800);
  assert.equal(output.stats.gapFrames, 4800 - 3072);
  assert.equal(sources[3].at, 4800 + 256);
  context.createBufferSource = () => { throw new Error('device changed'); };
  advance(1600);
  assert.equal(node.connected, true);
  assert.equal(typeof node.onaudioprocess, 'function');
  assert.equal(output.stats.fallbacks, 1);
  assert.match(logs[0], /device changed/);
});

test('SNES moves complete blocks during catch-up without rearming the audio timer', () => {
  const f = fixture(48000, 1024, 5248);
  const { advance, output, sources, module, queue } = f;
  advance();
  assert.equal(sources.length, 4);
  assert.deepEqual(queue(), { queued: 1152, starved: 0 });
  // A 48 ms stall followed by three 16.33 ms ticks. Timers cannot run
  // while the guest is in the synchronous catch-up loop.
  advance(2304 + 784, 800, false);
  advance(784, 800, false);
  advance(784, 800);
  assert.equal(output.stats.gapFrames, 0);
  assert.equal(output.stats.cooperativeBlocks, 3);
  assert.deepEqual(queue(), { queued: 480, starved: 0 });
  for (const [i, item] of sources.entries()) {
    assert.equal(item.at, 256 + i * 1024);
    const [left, right] = item.buffer.channels;
    for (let j = 0; j < 1024; ++j) {
      assert.equal(left[j], i * 1024 + j + 1);
      assert.equal(right[j], -left[j]);
    }
  }
  const stale = module.emulationAudioRefill;
  output.stop();
  assert.equal(module.emulationAudioRefill, undefined);
  stale();
  assert.equal(sources.length, 7);
});

test('SNES waits for fresh audio and does not repeat an entire silent block after a short read', () => {
  const { advance, queue, output, sources } = fixture(48000, 1024, 5248);
  advance();
  advance(2048);
  advance(2048, 895);
  assert.deepEqual(queue(), { queued: 1023, starved: 0 });
  advance(512, 1);
  assert.deepEqual(queue(), { queued: 0, starved: 0 });
  advance(1024, 1023);
  assert.deepEqual(queue(), { queued: 0, starved: 1 });
  assert.equal(sources.length, 7);
  assert.equal(sources.at(-1).buffer.channels[0][1023], 0);
  const count = output.stats.cooperativeBlocks;
  advance(512, 1024);
  assert.equal(output.stats.cooperativeBlocks, count + 1);
  assert.equal(output.stats.gapFrames, 0);
  assert.deepEqual(queue(), { queued: 0, starved: 1 });
  output.stop();
});

test('SNES skips cooperative scheduling on unverified device paths', () => {
  for (const f of [fixture(), fixture(44100, 1024, 9000), fixture(48000, 512, 9000)]) {
    assert.equal(f.module.emulationAudioRefill, undefined);
    f.output.stop();
  }
});

test('SNES graphics recovery preserves an open native gate after a partial block', () => {
  const { advance, queue, output, sources } = fixture(48000, 1024, 5248);
  advance();
  advance(2048);
  assert.deepEqual(queue(), { queued: 128, starved: 0 });
  output.pause();
  output.resume();
  advance();
  // SDL supplies 128 valid frames and 896 zeros. Do not issue two further
  // empty reads while the video context is returning to active gameplay.
  assert.deepEqual(queue(), { queued: 0, starved: 896 });
  const first = sources.at(-1);
  assert.equal(first.buffer.channels[0][127], 5248);
  assert.equal(first.buffer.channels[0][128], 0);
  advance(512, 1024, false);
  const next = sources.at(-1);
  assert.equal(next.at, first.at + 1024);
  assert.equal(next.buffer.channels[0][0], 5249);
  assert.equal(output.stats.gapFrames, 0);
  assert.equal(output.stats.loads, 0);
  assert.deepEqual(queue(), { queued: 0, starved: 896 });
  output.stop();
});

test('SNES quickload retains total losses and separates pre-read gaps from active losses', () => {
  const { advance, module, output } = fixture(48000, 1024, 0);
  const stats = output.stats;
  advance();
  advance(4608, 5600);
  assert.equal(stats.gapFrames, 1536);
  assert.equal(stats.preReadGapFrames, 1536);
  advance(8192, 6144);
  assert.ok(stats.gapFrames > stats.preReadGapFrames);
  assert.equal(stats.preReadGapFrames, 1536);
  module._Emulation_BrowserAudioMissingFrames = () => 3072;
  module._Emulation_BrowserAudioPrimingFrames = () => 2048;
  module.emulationAudioReset();
  assert.equal(stats.loads, 1);
  assert.equal(stats.lastLoad.gapFrames, stats.gapFrames);
  assert.equal(stats.lastLoad.preReadGapFrames, 1536);
  assert.equal(stats.lastLoad.missingFrames, 3072);
  assert.equal(stats.lastLoad.primingFrames, 2048);
  output.stop();
});

test('SNES first read stays timer-owned even across blocked startup, quickload and a second stall', () => {
  for (const afterLoad of [false, true]) for (const waitingForTimer of [false, true]) {
    const { advance, queue, output, load, sources } = fixture(48000, 1024, 0);
    if (afterLoad) {
      advance();
      advance(4608, 5248);
      assert.equal(output.stats.firstRead.startFrame, 4864);
      load();
      assert.equal(output.stats.lastLoad.firstRead.startFrame, 4864);
      assert.ok(sources.every(s => s.disconnected));
      assert.equal(queue().queued, 0);
    }
    const start = afterLoad ? 4608 : 0;
    if (!waitingForTimer) advance();
    const n = sources.length;
    for (let i = 0; i < 16; i++) advance(800, 800, false);
    assert.equal(sources.length, n);
    assert.equal(output.stats.firstRead, null);
    advance(12288);
    assert.equal(sources.length, n + 6);
    assert.deepEqual(queue(), { queued: 6656, starved: 0 });
    const { firstRead } = output.stats;
    assert.equal(firstRead.available, 12800);
    assert.equal(firstRead.originFrame, start);
    assert.equal(firstRead.readFrame, start + 25088);
    assert.equal(firstRead.startFrame, start + 25344);
    assert.equal(firstRead.load, afterLoad ? 1 : 0);
    assert.equal(firstRead.cooperative, false);
    assert.equal(firstRead.gapFrames, (waitingForTimer ? 0 : 22016) + (afterLoad ? 1536 : 0));
    assert.equal(firstRead.preReadGapFrames, firstRead.gapFrames);
    assert.equal(output.stats.activeGapFrames, 0);
    for (const [i, source] of sources.slice(n).entries()) {
      assert.equal(source.at, firstRead.startFrame + 1024 * i);
      const [l, r] = source.buffer.channels;
      for (let j = 0; j < 1024; j++) {
        assert.equal(l[j], (afterLoad ? 4096 : 0) + i * 1024 + j + 1);
        assert.equal(r[j], -l[j]);
      }
    }
    advance(2048);
    assert.equal(output.stats.submitted, n + 8);
    assert.equal(output.stats.firstRead, firstRead);
    output.stop();
  }
});

test('SNES unverified conversions keep timer ownership and leave first-read evidence unknown', () => {
  for (const f of [fixture(), fixture(44100,1024,20000), fixture(48000,512,20000)]) {
    f.advance();
    f.advance(8192);
    assert.equal(f.output.stats.firstRead, null);
    assert.equal(f.output.stats.activeGapFrames, null);
    assert.ok(f.output.stats.gapFrames > 0);
    f.output.stop();
  }
});

test('SNES audio telemetry separates native shortages, priming, scheduled gaps and first read', () => {
  const { advance, load, module, output } = fixture(48000, 1024, 0);
  const dataset = {};
  const publish = vm.runInNewContext(source.slice(source.indexOf('  function publishTelemetry('),
    source.indexOf('  function startTelemetry(')) + '\npublishTelemetry', {
    runtime: { module, audioOutput: output, state: 'startup' },
    document: { documentElement: { dataset } },
    operationStatus() {}
  });
  module._Emulation_BrowserCoreFrameCount = () => 0;
  module._Emulation_BrowserCoreTimeMs = () => 0;
  module._Emulation_BrowserTargetFps = () => 60;
  module._Emulation_BrowserAudioMissingFrames = () => 3584;
  module._Emulation_BrowserAudioPrimingFrames = () => 3072;
  advance();
  publish();
  assert.equal(dataset.emulationAudioFirstRead, 'null');
  advance(4608, 5248);
  publish();
  assert.equal(JSON.parse(dataset.emulationAudioFirstRead).startFrame, 4864);
  assert.equal(dataset.emulationAudioPreReadGapFrames, '1536');
  assert.equal(dataset.emulationAudioActiveGapFrames, '0');
  assert.equal(dataset.emulationAudioMissingFrames, '3584');
  assert.equal(dataset.emulationAudioPrimingFrames, '3072');
  assert.equal(dataset.emulationAudioStarvedFrames, '512');
  advance(8192, 6144);
  load();
  publish();
  assert.equal(dataset.emulationAudioFirstRead, 'null');
  const previous = JSON.parse(dataset.emulationAudioLastLoad);
  assert.equal(previous.firstRead.startFrame, 4864);
  assert.equal(previous.activeGapFrames, +dataset.emulationAudioActiveGapFrames);
  assert.equal(previous.activeGapFrames + previous.preReadGapFrames, previous.gapFrames);
  assert.equal(dataset.emulationAudioLoadCount, '1');
  output.stop();
});
