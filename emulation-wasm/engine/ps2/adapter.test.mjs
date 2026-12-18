import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = fs.readFileSync(new URL('./game-adapter.js', import.meta.url), 'utf8');
const media = 'b'.repeat(32);

async function setup(profile = 'native', sound = null) {
  const events = new Map(), calls = [], dataset = {}, buttons = new Map(), axes = new Map();
  const listen = (name, fn) => events.set(name, fn);
  let status = 0, frames = 0, scale = 1, dirty = false, pending = 0;
  const native = {
    FS: {},
    _Ps2SetScale(next) { scale = next; calls.push('set ' + next); },
    _Ps2Scale() { return scale; },
    _Ps2Status() { return status; },
    _Ps2Frames() { return frames; },
    _Ps2CardChanged() { const value = dirty; dirty = false; return value; },
    _Ps2Pause(value) { calls.push(value ? 'pause' : 'unpause'); status = value ? 3 : 2; },
    _Ps2ContextLost() { calls.push('release GL'); },
    _Ps2ContextRestored() { calls.push('rebuild GL'); scale = 1; return 1; },
    _Emulation_BrowserReleaseAll() { buttons.clear(); axes.clear(); },
    _emulation_host_set_button(port, index, value) { buttons.set(index, value); },
    _emulation_host_set_axis(port, index, value) { axes.set(index, value); },
    _emulation_host_save_state(slot) { calls.push('save ' + slot); pending = 2; return 1; },
    _Ps2StateResult() { if (--pending) return 0; calls.push('rename snapshot'); return 1; },
    _emulation_host_shutdown() { calls.push('stop requested'); status = 6; },
    _emulation_host_commit_save_data() { calls.push('fflush'); return 1; },
    _Ps2Pump() {
      calls.push('pump');
      if (status === 6) { status = 0; calls.push('stopped'); }
      else frames++;
      return 1;
    },
    ccall(name, type, args, [size, id, root]) {
      assert.equal(name, 'Ps2Boot');
      assert.equal(id, media);
      assert.equal(root, '/persistent/ps2-preview');
      status = 2; frames = 0;
      calls.push('boot');
      return 1;
    }
  };
  // Run service calls on a virtual monotonic clock. Boot/exit awaits
  // continue using ordinary Promise delays, independently of the display.
  let now = 0, serial = 0;
  const timers = new Map();
  const clock = {
    get now() { return now; },
    get count() { return timers.size; },
    get next() { return timers.values().next().value; },
    elapse(ms) { now += ms; },
    fire() {
      const next = this.next;
      if (!next) return;
      timers.delete(next.id);
      now = Math.max(now, next.due);
      next.invoke();
    }
  };
  const sandbox = {
    URL, performance: { now: () => now }, SharedArrayBuffer, crossOriginIsolated: true,
    location: { href: 'https://host.invalid/play/' },
    addEventListener: listen,
    setTimeout(fn, ms, ...args) {
      if (!args.length) return setTimeout(fn, ms);
      const id = ++serial;
      timers.set(id, { id, due: now + ms, invoke: () => fn(...args) });
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
    document: { documentElement: { dataset }, hasFocus: () => true, addEventListener: listen },
    AudioContext: sound?.AudioContext,
    createPs2EmulationModule: async options => {
      if (sound) sound.write = options.writeSamples;
      return native;
    }
  };
  const context = {
    variant: 'ps2', config: { runtimeReady: true, runtime: { script: '/ps2/emulator.js' } },
    framework: { publicUrl(name) {
      if (name === '/controller-profiles.mjs') return new URL('../../adapters/controller-profiles.mjs', import.meta.url).href;
      if (name === '/range-disc.mjs') return 'data:text/javascript,export async function openPs2Disc(client){return client}';
      if (name === '/data-validator.mjs') return new URL('../../web/data-validator.mjs', import.meta.url).href;
      return name;
    } },
    dataClient: { size: 65536, id: media, close() { calls.push('disc closed'); } },
    elements: { canvas: {}, play: { disabled: false } },
    persistence: { root: '/persistent/ps2-preview', async attach() {},
      markDirty() { calls.push('dirty'); }, async save() { calls.push('sync'); },
      async destroy() { calls.push('destroy'); } },
    preferences: { values() { return { qualityProfile: profile }; } },
    shell: { resize() {} }, setStatus(message) { calls.push(message); }, setLoading() {}, showRuntime() {}, showLauncher() {},
    setEngineState(state) { calls.push(state); }, log(msg) { calls.push(msg); }
  };
  vm.runInNewContext(source, sandbox, { importModuleDynamically: vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER });
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  return { adapter, calls, native, dataset, buttons, axes, context, document: sandbox.document,
    event: (name, args) => events.get(name)(args), clock, frame: () => clock.fire(),
    key: code => events.get('keydown')({ code, preventDefault() {} }), card: () => { dirty = true; } };
}

test('Launch profile precedes GS setup. Pressure survives keyboard overrides and disconnect.', async () => {
  const t = await setup('double');
  await t.adapter.start();
  assert(t.calls.indexOf('set 2') < t.calls.indexOf('boot'));
  assert.equal(t.dataset.emulationScale, '2');
  t.adapter.controllerFrame({ gamepad: { buttons: [{ value: 0.5, pressed: true }] } });
  assert.equal(t.buttons.get(4), 0.5);
  t.key('KeyK');
  assert.equal(t.buttons.get(4), 1);
  t.event('keyup', { code: 'KeyK', preventDefault() {} });
  assert.equal(t.buttons.get(4), 0.5);
  t.adapter.controllerChanged({ activeIndex: null });
  assert.equal(t.buttons.get(4), 0);
  t.adapter.preferencesChanged({ qualityProfile: 'native' });
  assert.equal(t.dataset.emulationScale, '2');
  await t.event('pagehide', { persisted: false });
});

test('GL recovery suspends the pump and recreates resources without a reboot, preserving manual pause', async () => {
  const t = await setup('double');
  await t.adapter.start();
  t.adapter.contextLost();
  t.adapter.contextLost();
  assert.equal(t.adapter.readEngineState(), 'paused');
  const length = t.calls.length;
  t.frame();
  assert.equal(t.calls.length, length);
  t.adapter.contextRestored();
  assert.equal(t.adapter.readEngineState(), 'gameplay');
  assert.equal(t.dataset.emulationScale, '1');
  assert.deepEqual(t.calls.filter(c => c.endsWith('GL')), ['release GL', 'rebuild GL']);
  t.key('KeyP');
  t.adapter.contextLost();
  t.adapter.contextRestored();
  assert.equal(t.adapter.readEngineState(), 'paused');
  assert.equal(t.calls.filter(c => c === 'boot').length, 1);
  await t.event('pagehide', { persisted: false });
});

test('Context loss before boot waits for restoration. Card flush survives BFCache.', async () => {
  const t = await setup();
  t.adapter.contextLost();
  const started = t.adapter.start();
  await new Promise(resolve => setTimeout(resolve, 30));
  assert(!t.calls.includes('boot'));
  t.adapter.contextRestored();
  await started;
  t.card();
  t.frame();
  assert.equal(t.calls.at(-1), 'dirty');
  t.card();
  t.document.hidden = true;
  t.event('visibilitychange');
  assert.deepEqual(t.calls.slice(-2), ['dirty', 'sync']);
  await t.event('pagehide', { persisted: true });
  assert(!t.calls.includes('destroy') && !t.calls.includes('stop requested'));
  t.document.hidden = false;
  t.event('pageshow');
  assert.equal(t.adapter.readEngineState(), 'gameplay');
  await t.event('pagehide', { persisted: false });
});

test('Real page exit queues completed writes immediately and waits for F5, VM stop and final flush', async () => {
  const t = await setup();
  await t.adapter.start();
  t.calls.length = 0;
  t.key('F5');
  t.card();
  const done = t.event('pagehide', { persisted: false });
  assert(t.calls.includes('sync') && !t.calls.includes('destroy'));
  await done;
  const expected = ['save 0', 'dirty', 'sync', 'rename snapshot', 'fflush', 'dirty', 'sync',
    'stop requested', 'stopped', 'fflush', 'dirty', 'sync', 'disc closed', 'destroy'];
  assert.deepEqual(t.calls.filter(c => expected.includes(c)), expected);
});

async function settle(t) {
  for (let n = 0; n < 100; n++) {
    if (t.calls.at(-1)?.startsWith('Saving failed.') || t.adapter.readEngineState() !== 'stopped') return;
    await new Promise(resolve => setTimeout(resolve, 5));
  }
  assert.fail('Shutdown did not settle');
}

test('IME releases a tracked key, ignores new composing keys and preserves aliases and pad pressure', async () => {
  const t = await setup();
  await t.adapter.start();
  const composing = { isComposing: true, code: 'ArrowLeft', preventDefault() {} };
  t.event('keydown', composing);
  assert(!t.buttons.get(2));
  t.key('ArrowLeft');
  t.event('keyup', composing);
  assert.equal(t.buttons.get(2), 0);
  t.key('ArrowLeft');
  t.key('KeyA');
  t.event('keyup', composing);
  assert.equal(t.buttons.get(2), 1);
  t.adapter.controllerFrame({ gamepad: { buttons: { 15: 0.45 } } });
  assert.equal(t.buttons.get(2), 0);
  assert.equal(t.buttons.get(3), 0);
  t.event('keyup', { code: 'KeyA', metaKey: true, preventDefault() {} });
  assert.equal(t.buttons.get(3), 0.45);
  await t.event('pagehide', { persisted: false });
});

test('Held axes and buttons wait for neutral after capture loss and F10 without blocking other controls', async () => {
  const t = await setup();
  await t.adapter.start();
  const send = (buttons, axes = []) => t.adapter.controllerFrame({ gamepad: { buttons, axes } });
  send([1], [1.1]);
  assert.equal(t.buttons.get(4), 1);
  assert.equal(t.axes.get(0), 1);
  t.adapter.captureLost();
  send([1, 0.5], [1, -1]);
  assert(!t.buttons.get(4) && !t.axes.get(0));
  assert.equal(t.buttons.get(5), 0.5);
  assert.equal(t.axes.get(1), -1);
  send([]);
  send([1], [1]);
  assert.equal(t.buttons.get(4), 1);
  assert.equal(t.axes.get(0), 1);
  t.key('F10');
  await settle(t);
  await t.adapter.start();
  send([1], [1]);
  assert(!t.buttons.get(4) && !t.axes.get(0));
  send([], [0.1]);
  send([0.65], [-1]);
  assert.equal(t.buttons.get(4), 0.65);
  assert.equal(t.axes.get(0), -1);
  await t.event('pagehide', { persisted: false });
});

test('F10 retries failed, skipped and unavailable storage without replaying shutdown or discarding the mount', async () => {
  const t = await setup();
  await t.adapter.start();
  let attempt = 0;
  t.context.persistence.save = async () => {
    t.calls.push('attempt');
    if (++attempt === 1) throw new Error('Full disk');
    return [attempt > 2];
  };
  for (let n = 1; n <= 2; n++) {
    t.key('F10');
    t.key('F10');
    await settle(t);
    assert.match(t.calls.at(-1), /Press F10 to retry/);
    assert.equal(t.adapter.readEngineState(), 'stopped');
    assert.equal(t.dataset.emulationPersistence, 'failed');
    assert.equal(t.context.elements.play.disabled, true);
    assert.equal(attempt, n);
    assert(!t.calls.includes('destroy') && !t.calls.includes('disc closed') && !t.calls.includes('crashed'));
    await assert.rejects(t.adapter.start(), /Wait for Play!/);
  }
  t.key('F10');
  await settle(t);
  assert.equal(t.adapter.readEngineState(), 'launcher');
  assert.equal(t.context.elements.play.disabled, false);
  assert.equal(t.dataset.emulationPersistence, 'saved');
  assert.equal(attempt, 3);
  for (const event of ['stop requested', 'stopped', 'disc closed'])
    assert.equal(t.calls.filter(c => c === event).length, 1);
  await t.adapter.start();
  await t.event('pagehide', { persisted: false });
});

test('A fatal pump error waits until F10 has recovered the final card sync', async () => {
  const t = await setup();
  await t.adapter.start();
  const pump = t.native._Ps2Pump;
  t.native._Ps2Pump = () => {
    t.native._Ps2Pump = pump;
    throw new Error('Rendering failed');
  };
  const sync = t.context.persistence.save;
  t.context.persistence.save = async () => { throw new Error('Write failed'); };
  t.frame();
  await settle(t);
  assert(!t.calls.includes('crashed'));
  t.context.persistence.save = sync;
  t.key('F10');
  await settle(t);
  assert.deepEqual(t.calls.slice(-4), ['sync', 'disc closed', 'Rendering failed', 'crashed']);
});

test('Page exit retries a failed F10 and avoids detaching the dirty folder on a second failure', async () => {
  const t = await setup();
  await t.adapter.start();
  t.context.persistence.save = async () => { t.calls.push('failed'); throw new Error('Write failed'); };
  t.key('F10');
  await settle(t);
  await t.event('pagehide', { persisted: false });
  assert.equal(t.calls.filter(c => c === 'stop requested').length, 1);
  assert.equal(t.calls.filter(c => c === 'failed').length, 3);
  assert(!t.calls.includes('destroy'));
});

async function soundFixture() {
  const starts = [];
  const sound = {
    AudioContext: class {
      constructor() { sound.ctx = this; this.currentTime = 1; this.state = 'running'; }
      createBuffer(channels, length, rate) {
        const buffers = Array.from({length: channels}, () => new Float32Array(length));
        return { length, duration: length / rate, getChannelData(channel) { return buffers[channel]; } };
      }
      createBufferSource() {
        return { connect() {}, start(at) { this.startAt = at; starts.push(this); },
          stop() { this.stopped = true; } };
      }
    }
  };
  const t = await setup('double', sound);
  t.native._emulation_host_load_state = () => 1;
  t.native._Ps2StateResult = () => 1;
  t.native._Ps2AudioDrops = () => 7;
  await t.adapter.start();
  const push = (at, frames = 720) => {
    sound.ctx.currentTime = at;
    const pcm = new Int16Array(2 * frames);
    pcm[0] = 16384;
    pcm[1] = -8192;
    sound.write(pcm, 44100);
    pcm.fill(0); // The next pump may reuse the native heap immediately.
  };
  return {t, starts, push, sound};
}

test('F9 reserve bridges the observed 3824-output-frame interruption model without losing or repeating a packet', async () => {
  const {t, starts, push} = await soundFixture();
  push(1);
  assert.equal(starts[0].startAt, 1.035);
  t.key('F9');
  assert.equal(starts[0].stopped, true);
  t.frame();
  push(1.25);
  const lapse = 720/44100 + 3824/48000;
  push(1.25 + lapse);
  assert.equal(starts.length, 3);
  assert.equal(starts[2].startAt, starts[1].startAt + starts[1].buffer.duration);
  assert.equal(starts[1].buffer.getChannelData(0)[0], 0.5);
  assert.equal(starts[1].buffer.getChannelData(1)[0], -0.25);
  assert.equal(t.adapter.audioStats().startsAfterLoad, 1);
  assert.equal(t.adapter.audioStats().gaps, 0);
  assert.equal(t.adapter.audioStats().scheduledFrames, 2160);
  await t.event('pagehide', {persisted: false});
});

test('Ordinary scheduling, overflow and native loss have independent observations', async () => {
  const {t, starts, push} = await soundFixture();
  push(1);
  push(1.2);
  assert.equal(starts[1].startAt, 1.2 + 0.035);
  assert.equal(t.adapter.audioStats().gaps, 1);
  assert(Math.abs(t.adapter.audioStats().maxGapMs - (0.2 - 720/44100)*1000) < 0.0001);
  assert.equal(t.adapter.audioStats().nativeDroppedFrames, 7);
  push(1.2, 4096);
  push(1.2);
  push(1.2);
  assert.equal(t.adapter.audioStats().skippedFrames, 720);
  assert.equal(t.adapter.audioStats().scheduledFrames, 4096 + 2160);
  t.key('F5');
  t.frame();
  assert.equal(t.adapter.audioStats().startsAfterLoad, 0);
  await t.event('pagehide', {persisted: false});
});

test('F9 reserve is cleared on pause, context loss and F10 restart', async () => {
  const {t, starts, push} = await soundFixture();
  for (let step=1;step<=3;step++) {
    t.key('F9');
    t.frame();
    if (step===1) { t.key('KeyP'); t.key('KeyP'); }
    if (step===2) { t.adapter.contextLost(); t.adapter.contextRestored(); }
    if (step===3) { t.key('F10'); await settle(t); await t.adapter.start(); }
    push(step);
    assert.equal(starts.at(-1).startAt, step + 0.035);
    assert.equal(t.adapter.audioStats().startsAfterLoad, 0);
  }
  assert.equal(t.adapter.audioStats().scheduledFrames, 720);
  await t.event('pagehide', {persisted: false});
});

test('F9 uses the ordinary lead when a full native drain already fills the reserve', async () => {
  const {t, starts, push} = await soundFixture();
  t.key('F9');
  t.frame();
  push(1,4096);
  push(1.01);
  assert.equal(starts[0].startAt, 1.035);
  assert.equal(starts[1].startAt, starts[0].startAt + 4096/44100);
  assert.equal(t.adapter.audioStats().skippedFrames, 0);
  assert.equal(t.adapter.audioStats().gaps, 0);
  await t.event('pagehide', {persisted: false});
});

for (const hz of [20, 30, 60, 120]) {
  test('GS and PCM queue service stays independent of a ' + hz + ' Hz display', async () => {
    const {t, starts, push, sound} = await soundFixture();
    const {clock} = t;
    let paints = 0, drains = 0, frames = 0, due = 0;
    let produced = 0, sent = 0;
    const duration = 7000;
    const nativePump = t.native._Ps2Pump;
    // Model async worker progress gated by three mailbox handoffs per
    // two frames. Browser paints are interleaved separately from service.
    t.native._Ps2Pump = () => {
      ++drains;
      if (drains % 3 === 0) {
        const target = Math.floor(clock.now * 60 / 1000);
        frames += Math.min(2, target - frames);
        produced = Math.floor((frames * 44100 / 60) / 720) * 720;
      }
      if (produced > sent) {
        push(1 + clock.now / 1000, produced - sent);
        sent = produced;
      }
      return drains % 3 === 0;
    };
    t.native._Ps2Frames = () => frames;
    while (clock.now < duration) {
      assert.equal(clock.count, 1);
      const next = Math.min(clock.next.due, due, duration);
      clock.elapse(next - clock.now);
      sound.ctx.currentTime = 1 + clock.now / 1000;
      if (due <= next) { ++paints; due += 1000 / hz; }
      if (clock.next.due <= next) clock.fire();
    }
    const stats = t.adapter.audioStats();
    assert(Math.abs(paints - duration * hz / 1000) <= 1);
    assert(Math.abs(drains - 840) <= 1);
    assert(Math.abs(frames - 420) <= 2);
    assert(Math.abs(stats.scheduledFrames / 44100 - 7) < 0.05);
    assert.equal(stats.skippedFrames, 0);
    assert.equal(stats.gaps, 0);
    assert.equal(starts.length, 280);
    t.native._Ps2Pump = nativePump;
    await t.event('pagehide', {persisted: false});
    assert.equal(clock.count, 0);
  });
}

test('Slow GS work and a long interruption discard timer debt without a burst', async () => {
  const t = await setup();
  await t.adapter.start();
  const {clock} = t;
  let drains = 0;
  t.native._Ps2Pump = () => { ++drains; clock.elapse(12); return 0; };
  clock.elapse(60000);
  clock.fire();
  assert.equal(drains, 1);
  assert.equal(clock.count, 1);
  assert(clock.next.due >= clock.now + 4 && clock.next.due <= clock.now + 9);
  for (let n = 0; n < 8; n++) {
    clock.fire();
    assert.equal(drains, n + 2);
    assert(clock.next.due >= clock.now + 4);
  }
  t.native._Ps2Pump = () => 0;
  t.native._Ps2Status = () => 0;
  await t.event('pagehide', {persisted: false});
  assert.equal(clock.count, 0);
});

test('No service during visibility loss, GL loss, BFCache or after a stale callback', async () => {
  const t = await setup();
  await t.adapter.start();
  const {clock} = t;
  const stale = clock.next;
  t.document.hidden = true;
  t.event('visibilitychange');
  assert.equal(clock.count, 0);
  clock.elapse(60000);
  t.document.hidden = false;
  t.event('visibilitychange');
  assert.equal(clock.count, 1);
  assert.equal(clock.next.due - clock.now, 8);
  t.adapter.contextLost();
  assert.equal(clock.count, 0);
  t.adapter.contextRestored();
  assert.equal(clock.count, 1);
  t.key('KeyP');
  assert.equal(clock.next.due - clock.now, 33);
  t.key('KeyP');
  assert.equal(clock.next.due - clock.now, 8);
  await t.event('pagehide', {persisted: true});
  assert.equal(clock.count, 0);
  t.event('pageshow');
  const before = t.calls.length;
  stale.invoke();
  assert.equal(t.calls.length, before);
  assert.equal(clock.count, 1);
  const late = clock.next;
  await t.event('pagehide', {persisted: false});
  late.invoke();
  assert.equal(clock.count, 0);
});
