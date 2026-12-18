import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';

const adapterSource = fs.readFileSync(new URL('../web/game-adapter.js', import.meta.url), 'utf8');
const manifest = JSON.parse(fs.readFileSync(new URL('../web/wasm-game.json', import.meta.url)));
const data = JSON.parse(fs.readFileSync(new URL('../web/wasm-game-data.json', import.meta.url)));
const id = 'a'.repeat(32);
const secondId = 'b'.repeat(32);

function storage(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'emulator-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

async function setup(t, variant, options = {}) {
  const root = options.root || storage(t);
  const prefix = '/games/' + variant;
  // Mirror the prepared locked image. Unstaged manifests default to false.
  const config = { ...manifest.variants[variant], runtimeReady: true };
  const local = name => {
    const target = path.join(root, name);
    assert.ok(target.startsWith(root + '/'));
    return target;
  };
  const handlers = new Map();
  const calls = [];
  const buttons = new Map();
  const axes = new Map();
  let fail = options.fail;
  const addEventListener = (name, fn, capture) => handlers.set(name, { fn, capture });
  const sandbox = {
    performance: { now: options.clock || (() => 0) },
    URL, TextEncoder, setTimeout, clearTimeout, clearInterval, setInterval, addEventListener,
    requestAnimationFrame(callback) { callback(); },
    document: {
      addEventListener,
      documentElement: { dataset: {} },
      createElement() { return {}; },
      head: { appendChild(script) { calls.push(script.src); script.onload(); } }
    },
    location: { href: 'https://example.test' + prefix + '/?game=' + variant, reload() { calls.push('reload'); } },
    fetch: async url => {
      assert.equal(url, prefix + '/wasm-game-data.json');
      return { ok: true, json: () => data };
    },
    confirm(message) { return options.confirm?.(message) || false; },
    async [config.runtime.factory](hooks) {
      assert.equal(hooks.locateFile('emulator.wasm'), prefix + config.runtime.wasm);
      assert.equal(hooks.locateFile('emulator.worker.js'),
        'https://example.test' + prefix + '/cores/' + variant + '/emulator.worker.js');
      // Each module instance starts with fresh volatile MEMFS directories.
      fs.rmSync(local('/console-session'), { recursive: true, force: true });
      const FS = {
        mkdirTree(name) { fs.mkdirSync(local(name), { recursive: true }); },
        symlink(target, link) { fs.symlinkSync(local(target), local(link)); },
        analyzePath(name) { return { exists: fs.existsSync(local(name)) }; },
        writeFile(name, bytes) { fs.writeFileSync(local(name), bytes); },
        readFile(name) { return fs.readFileSync(local(name)); },
        rename(from, to) { fs.renameSync(local(from), local(to)); }
      };
      let slot;
      return {
        FS,
        callMain(argv) {
          const session = argv[argv.indexOf('--persistent-root') + 1];
          assert.equal(session, variant === 'ps1' && !options.legacyHost ? '/persistent/ps1' : '/console-session');
          this.savePath = session + '/saves';

          if (options.legacyHost) {
            slot = session + '/states/slot0.state';
          } else {
            slot = argv[argv.indexOf('--state-root') + 1] + '/slot0.state';
          }
          FS.writeFile(session + '/config/host-v1.cfg', 'config');
          if (fail) { fail = false; throw new Error('Startup failed'); }
          if (options.videoError) hooks.emulationVideoError();
          else hooks.emulationFramePresented({ width: 256, height: 224, aspect: 4 / 3 });
        },
        ...options.counters,
        _Emulation_BrowserRuntimeState: () => options.nativeStatus ?? 2,
        _Emulation_BrowserStateOperationStatus() { return this.operation || 0; },
        finish(next) {
          this.operation = next;
          if (next === 2) {
            FS.writeFile(slot, options.contents || 'saved');
            hooks.emulationPersistenceChanged(true);
          }
        },
        _Emulation_BrowserHostVersion: options.legacyHost ? undefined : () => 2,
        _Emulation_BrowserSetScaleMode(mode) { this.scale = mode; },
        _Emulation_BrowserScaleMode() { return this.scale; },
        _Emulation_BrowserContextLost() { this.lost = true; },
        _Emulation_BrowserContextRestored() { this.lost = false; return options.restoreError ? 0 : 1; },
        post: hooks.postMainLoop,
        videoError: hooks.emulationVideoError,
        rumble: hooks.emulationRumble,
        _Emulation_BrowserSetButton(port, button, value) { assert.equal(port, 0); buttons.set(button, value); },
        _Emulation_BrowserSetAxis(port, axis, value) { assert.equal(port, 0); axes.set(axis, value); },
        _Emulation_BrowserReleaseAll() { buttons.clear(); axes.clear(); },
        _Emulation_BrowserShutdown() { calls.push('shutdown'); },
        _Emulation_BrowserSaveState(index) {
          assert.equal(index, 0);
          if (options.defer) {
            this.operation = 1;
            return 1;
          }
          this.finish(2);
        },
        _Emulation_BrowserLoadState(index) {
          assert.equal(index, 0);
          this.operation = FS.analyzePath(slot).exists ? 3 : -2;
          calls.push(this.operation === 3 ? FS.readFile(slot).toString() : 'missing');
        }
      };
    }
  };
  const context = {
    config, variant,
    elements: { canvas: { addEventListener }, play: { disabled: false } },
    preferences: { values() { return { qualityProfile: options.profile || 'pixel' }; } },
    framework: {
      publicUrl(resource) {
        if (resource === '/controller-profiles.mjs') {
          calls.push('load profiles');
          return new URL('../adapters/controller-profiles.mjs', import.meta.url).href;
        }
        if (resource === '/data-validator.mjs') return new URL('../web/data-validator.mjs', import.meta.url).href;
        return prefix + resource;
      },
      createOwnerDataSet: policy => policy,
      async mountOwnerFiles(module, entries, opts) {
        if (opts.root === '/firmware') assert.equal(entries.length, 3);
        if (opts.root === '/media') module.mounts = entries;
        return { root: opts.root };
      }
    },
    shell: {
      resumeAudio() {}, resize() {},
      setDisplay(display) { this.pixelated = display.pixelated; },
      controller: { async rumble(effect) { calls.push([effect.magnitude, effect.duration]); } }
    },
    dataClient: {
      load: async () => ({ entries: [{}] }),
      media: { load: async () => ({ entry: { id: options.media || id }, entries: options.entries || [{}],
        primary: options.primary || 'game', validation: options.validation }) }
    },
    persistence: {
      root: '/persistent/' + variant,
      async attach(FS, opts) { return { root: opts.root }; },
      async destroy() { calls.push('destroy'); },
      async save() {
        calls.push('commit');
        if (options.saveError) throw new Error('Storage is full.');
      },
      markDirty() { calls.push('dirty'); }
    },
    log(line) { calls.push(line); },
    setLoading() {}, showRuntime() {}, showLoading() {}, showLauncher() {},
    setStatus(message) { calls.push(message); },
    setEngineState(state) { calls.push(state); }
  };
  vm.runInNewContext(adapterSource, sandbox, {
    importModuleDynamically: vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER
  });
  const adapter = sandbox.WasmGameAdapter;
  await adapter.init(context);
  const fire = (name, detail = {}) => handlers.get(name).fn(detail);
  t.after(() => fire('pagehide'));
  const key = (code, pressed = true, properties = {}) => {
    const name = pressed ? 'keydown' : 'keyup';
    assert.equal(handlers.get(name).capture, true);
    const flags = { blocked: false, prevented: false };
    fire(name, {
      code, ...properties,
      stopImmediatePropagation() { flags.blocked = true; },
      preventDefault() { flags.prevented = true; }
    });
    return flags;
  };
  const pad = (pressed, values = []) => adapter.controllerFrame({
    gamepad: { buttons: Object.fromEntries(pressed.map(i => [i, { pressed: true, value: 1 }])), axes: values }
  });
  const start = () => adapter.start(context);
  if (!options.fail && !options.videoError) {
    await start();
    assert.equal(adapter.readEngineState(), 'gameplay');
    assert.ok(calls.includes('load profiles'));
    assert.ok(calls.includes('https://example.test' + prefix + config.runtime.script));
    assert.ok(fs.existsSync(local('/persistent/' + variant + '/config/host-v1.cfg')));
  }
  return { sandbox, adapter, context, key, pad, start, fire, calls, buttons, axes };
}

for (const variant of ['nes', 'snes', 'ps1']) {
  test(variant + ' composition only releases keyboard actions already held by the game', async t => {
    const { key, buttons } = await setup(t, variant);
    const composing = { isComposing: true };
    const untouched = { blocked: false, prevented: false };
    const captured = { blocked: true, prevented: true };
    assert.deepEqual(key('ArrowLeft', true, composing), untouched);
    assert.deepEqual(key('ArrowLeft', false, composing), untouched);
    assert.equal(buttons.size, 0);
    assert.deepEqual(key('ArrowLeft'), captured);
    assert.equal(buttons.get(2), 1);
    assert.deepEqual(key('ArrowLeft', false, composing), captured);
    assert.equal(buttons.get(2), 0);
    key('KeyA');
    key('ArrowLeft');
    key('ArrowLeft', false, composing);
    assert.equal(buttons.get(2), 1);
    key('KeyA', false, composing);
    assert.equal(buttons.get(2), 0);
  });

  test(variant + ' keyboard aliases and controller release are independent', async t => {
    const { adapter, context, key, pad, buttons, fire } = await setup(t, variant);
    assert.deepEqual(key('KeyW'), { blocked: true, prevented: true });
    assert.equal(buttons.get(0), 1);
    key('ArrowUp');
    key('KeyW', false);
    assert.equal(buttons.get(0), 1);
    pad([12, 9]);
    key('ArrowUp', false);
    assert.equal(buttons.get(0), 1);
    assert.equal(buttons.get(13), 1);
    key('KeyK');
    pad([]);
    assert.equal(buttons.get(0), 0);
    assert.equal(buttons.get(13), 0);
    const face = variant === 'ps1' ? 4 : 5;
    assert.equal(buttons.get(face), 1);
    pad([9]);
    adapter.controllerChanged({ activeIndex: null, selection: 'disabled' }, context);
    assert.equal(buttons.get(face), 1);
    assert.equal(buttons.get(13), 0);
    fire('blur');
    assert.equal(buttons.size, 0);
    assert.deepEqual(key('KeyW', true, { ctrlKey: true }), { blocked: false, prevented: false });
    assert.equal(buttons.size, 0);
  });
}

test('SNES left stick drives the d-pad with a deadzone and simultaneous directions', async t => {
  const { pad, buttons } = await setup(t, 'snes');
  pad([], [0.1, -0.2]);
  assert.equal(buttons.size, 0);
  pad([0], [-0.75, 0.52]);
  assert.equal(buttons.get(2), 1);
  assert.equal(buttons.get(1), 1);
  assert.equal(buttons.get(4), 1);
  pad([14], [0, 0]);
  assert.equal(buttons.get(1), 0);
  assert.equal(buttons.get(2), 1);
});

test('PS1 axes preserve both sticks, drop drift and reset on focus and context loss', async t => {
  const { adapter, context, pad, axes, buttons, calls, fire, sandbox } = await setup(t, 'ps1');
  pad([2], [0.10, -1, 0.8, 1]);
  assert.equal(axes.has(0), false);
  assert.equal(axes.get(1), -1);
  assert.ok(axes.get(2) > 0.7 && axes.get(2) < 0.8);
  assert.equal(axes.get(3), 1);
  assert.equal(buttons.get(6), 1);
  sandbox.document.hidden = true;
  fire('visibilitychange');
  pad([2], [1]);
  assert.equal(axes.size, 0);
  assert.equal(buttons.size, 0);
  sandbox.document.hidden = false;
  pad([2], [1]);
  adapter.contextLost({}, context);
  assert.equal(sandbox.EmulationWasmModule.lost, true);
  assert.equal(axes.size, 0);
  assert.equal(buttons.size, 0);
  assert.equal(calls.at(-1), 'paused');
  adapter.contextRestored({}, context);
  assert.equal(sandbox.EmulationWasmModule.lost, false);
  assert.equal(calls.at(-1), 'gameplay');
});

test('display profile applies to the console texture and shell scaling together', async t => {
  const { adapter, context, sandbox } = await setup(t, 'snes', { profile: 'smooth' });
  assert.equal(sandbox.EmulationWasmModule.scale, 1);
  assert.equal(context.shell.pixelated, false);
  adapter.preferencesChanged({ qualityProfile: 'pixel' }, context);
  assert.equal(sandbox.EmulationWasmModule.scale, 0);
  assert.equal(context.shell.pixelated, true);
});

test('failed GL restoration does not resume a broken native display', async t => {
  const { adapter, context, sandbox } = await setup(t, 'nes', { restoreError: true });
  adapter.contextLost({}, context);
  await adapter.contextRestored({}, context);
  assert.equal(adapter.readEngineState(), 'crashed');
  assert.equal(context.elements.play.disabled, true);
  assert.equal(sandbox.EmulationWasmModule, undefined);
});

test('PS1 upload failure wakes first-frame startup without publishing gameplay', async t => {
  const { start, calls, sandbox } = await setup(t, 'ps1', { videoError: true });
  await assert.rejects(start(), /could not present video/);
  assert(!calls.includes('gameplay'));
  assert.equal(sandbox.EmulationWasmModule, undefined);
});

test('PS1 failed GL recovery flushes cards before framework discard', async t => {
  const { calls, adapter, context } = await setup(t, 'ps1', { restoreError: true });
  let commit;
  context.persistence.save = () => new Promise(resolve => { calls.push('commit'); commit = resolve; });
  adapter.contextLost({}, context);
  const finished = adapter.contextRestored({}, context);
  assert.deepEqual(calls.slice(-2), ['shutdown', 'commit']);
  assert(!calls.includes('crashed'));
  commit();
  await finished;
  assert.deepEqual(calls.slice(-2), ['destroy', 'crashed']);
});

test('PS1 failed recovery plus storage error keeps the card mount available for F10 retry', async t => {
  const options = { restoreError: true, saveError: true };
  const { calls, adapter, context, key } = await setup(t, 'ps1', options);
  adapter.contextLost({}, context);
  await adapter.contextRestored({}, context);
  assert.match(calls.at(-1), /Press F10 to retry/);
  assert(!calls.includes('crashed') && !calls.includes('destroy'));
  options.saveError = false;
  key('F10');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.slice(-3), ['commit', 'destroy', 'reload']);
  assert.equal(calls.filter(c => c === 'shutdown').length, 1);
});

test('PS1 Analog switch, L3 and R3 reach distinct native buttons and rumble follows active port', async t => {
  const { sandbox, calls, key, buttons } = await setup(t, 'ps1');
  for (const [code, index] of [['KeyM', 16], ['KeyZ', 14], ['KeyX', 15]]) {
    key(code);
    assert.equal(buttons.get(index), 1);
    key(code, false);
    assert.equal(buttons.get(index), 0);
  }
  const count = calls.length;
  sandbox.EmulationWasmModule.rumble(0, 0.85, 24);
  sandbox.EmulationWasmModule.rumble(1, 0.7, 12);
  sandbox.document.hidden = true;
  sandbox.EmulationWasmModule.rumble(0, 0.6, 11);
  assert.deepEqual(calls.slice(count), [[0.85, 24]]);
});

test('F5 and F9 isolate quicksaves by media ID across reloads', async t => {
  const root = storage(t);
  for (const [media, contents] of [[id, 'first'], [secondId, 'second']]) {
    const { key, fire, calls, sandbox } = await setup(t, 'snes', { root, media, contents, legacyHost: media === id });
    assert.deepEqual(key('F5'), { prevented: true, blocked: true });
    assert.deepEqual(calls.slice(-2), ['dirty', 'commit']);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(sandbox.document.documentElement.dataset.emulationPersistence, 'saved');
    fire('pagehide');
  }
  for (const [media, contents] of [[id, 'first'], [secondId, 'second']]) {
    const { key, calls, fire } = await setup(t, 'snes', { root, media });
    key('F9');
    assert.equal(calls.at(-1), contents);
    fire('pagehide');
  }
});

test('legacy states require an explicit import and are left intact', async t => {
  const root = storage(t);
  const { key, sandbox, calls } = await setup(t, 'nes', { root });
  const legacy = path.join(root, 'persistent/nes/states/slot0.state');
  fs.writeFileSync(legacy, 'legacy');
  key('F9');
  assert.ok(!calls.includes('legacy'));
  sandbox.confirm = () => true;
  key('F9');
  assert.equal(calls.at(-1), 'legacy');
  key('F5');
  key('F9');
  assert.equal(calls.at(-1), 'saved');
  assert.equal(fs.readFileSync(legacy, 'utf8'), 'legacy');
});

test('failed native start tears down once, allows retry, and respects page preservation', async t => {
  const { adapter, start, calls, fire, sandbox } = await setup(t, 'nes', { fail: true });
  await assert.rejects(start(), /Startup failed/);
  assert.deepEqual(calls.slice(-3), ['crashed', 'shutdown', 'destroy']);
  assert.equal(sandbox.EmulationWasmModule, undefined);
  await start();
  fire('pagehide', { persisted: true });
  assert.equal(adapter.readEngineState(), 'gameplay');
  fire('pagehide');
  assert.equal(adapter.readEngineState(), 'stopped');
  assert.equal(sandbox.EmulationWasmModule, undefined);
  assert.equal(calls.filter(value => value === 'shutdown').length, 2);
});

test('F10 can cancel, then flushes native save RAM before navigating and preserves failed writes for retry', async t => {
  const options = { saveError: true };
  const { adapter, context, key, calls, sandbox } = await setup(t, 'snes', options);
  key('F10');
  assert.equal(adapter.readEngineState(), 'gameplay');
  sandbox.confirm = () => true;
  key('F10');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.slice(-3, -1), ['shutdown', 'commit']);
  assert.match(calls.at(-1), /Press F10 to retry/);
  assert.equal(context.elements.play.disabled, true);
  assert.ok(!calls.includes('destroy'));
  assert.ok(!calls.includes('reload'));
  options.saveError = false;
  key('F10');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.slice(-3), ['commit', 'destroy', 'reload']);
  assert.equal(calls.filter(value => value === 'shutdown').length, 1);
});

for (const [variant, filenames] of [['nes', ['sav','ups']], ['snes', ['srm','rtc','psr']]]) {
  test(variant + ' unload writes survive failed graphics recovery and storage retry', async t => {
    const root = storage(t);
    const options = { root, restoreError: true, saveError: true };
    const { sandbox, calls, adapter, context, key } = await setup(t, variant, options);
    const module = sandbox.EmulationWasmModule;
    const unload = module._Emulation_BrowserShutdown;
    const names = filenames.map(ext => 'game.' + ext);
    module._Emulation_BrowserShutdown = () => {
      for (const name of names) module.FS.writeFile(module.savePath + '/' + name, name);
      unload();
    };
    adapter.contextLost({}, context);
    await adapter.contextRestored({}, context);
    assert.deepEqual(calls.slice(-3, -1), ['shutdown', 'commit']);
    assert.match(calls.at(-1), /Press F10 to retry/);
    assert(!calls.includes('crashed') && !calls.includes('destroy'));
    for (const name of names) {
      assert.equal(fs.readFileSync(path.join(root, 'persistent', variant, 'saves', id, name), 'utf8'), name);
    }
    options.saveError = false;
    key('F10');
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls.slice(-3), ['commit', 'destroy', 'reload']);
    assert.equal(calls.filter(c => c === 'shutdown').length, 1);
  });

  test(variant + ' battery saves survive colliding basenames, legacy imports and later restarts', async t => {
    const root = storage(t);
    const parent = path.join(root, 'persistent', variant, 'saves');
    fs.mkdirSync(parent, { recursive: true });
    // The native UTF-8 stem mapper replaces both bytes of é and the space.
    const names = filenames.map(ext => 'A___B.' + ext);
    const ext = variant === 'nes' ? '.nes' : '.sfc';
    for (const name of names) fs.writeFileSync(path.join(parent, name), 'legacy-' + name);
    for (const [media, primary, allow] of [[id, 'folder/Aé B' + ext, true], [secondId, 'A___B' + ext, false]]) {
      let prompts = 0;
      const current = await setup(t, variant, { root, media, primary, confirm(message) {
        assert.match(message, /Copy the older battery data/);
        assert.ok(message.includes(primary));
        prompts++;
        return allow;
      } });
      assert.equal(prompts, 1);
      const module = current.sandbox.EmulationWasmModule;
      for (const name of names) {
        const filename = module.savePath + '/' + name;
        assert.equal(module.FS.analyzePath(filename).exists, allow);
        if (allow) assert.equal(module.FS.readFile(filename).toString(), 'legacy-' + name);
        module.FS.writeFile(filename, media);
      }
      current.fire('pagehide');
    }
    for (const media of [id, secondId]) {
      const current = await setup(t, variant, { root, media, primary: 'A___B' + ext,
        confirm() { assert.fail('Existing battery slots cannot be overwritten on launch'); } });
      const module = current.sandbox.EmulationWasmModule;
      for (const name of names) {
        assert.equal(module.FS.readFile(module.savePath + '/' + name).toString(), media);
        assert.equal(fs.readFileSync(path.join(parent, name), 'utf8'), 'legacy-' + name);
      }
      current.fire('pagehide');
    }
  });
}

test('PS1 keeps shared memory cards and normalizes only the mounted CUE', async t => {
  const file = new Blob(['FILE "Audio\\disc.bin" BINARY\r\nTRACK 01 MODE2/2352\r\n']);
  const entries = [{ mountName: 'game/test.cue', file }, { mountName: 'game/audio/DISC.BIN', file: new Blob([]) }];
  const { sandbox } = await setup(t, 'ps1', { entries, primary: 'game/test.cue', validation: { metadata: { normalizeCue: true } } });
  const module = sandbox.EmulationWasmModule;
  assert.equal(module.savePath, '/persistent/ps1/saves');
  assert.match(await module.mounts[0].file.text(), /FILE "audio\/DISC.BIN" BINARY/);
  assert.match(await file.text(), /Audio\\disc.bin/);
  assert.equal(module.mounts[1], entries[1]);
});

test('F10 waits for a queued F5 before unloading and performs the last storage commit', async t => {
  const { key, sandbox, calls } = await setup(t, 'snes', { defer: true, confirm: () => true });
  const module = sandbox.EmulationWasmModule;
  key('F5');
  key('F10');
  key('F10');
  assert.equal(module.operation, 1);
  assert.ok(!calls.includes('shutdown'));
  module.finish(2);
  await new Promise(resolve => setTimeout(resolve, 35));
  assert.deepEqual(calls.slice(-6), ['dirty', 'commit', 'shutdown', 'commit', 'destroy', 'reload']);
  assert.equal(calls.filter(x => x === 'shutdown').length, 1);
});

test('F5 failure during exit leaves the game running for a retry', async t => {
  const { key, sandbox, adapter, calls } = await setup(t, 'nes', { defer: true, confirm: () => true });
  const module = sandbox.EmulationWasmModule;
  key('F5');
  key('F10');
  module.finish(-1);
  await new Promise(resolve => setTimeout(resolve, 35));
  assert.equal(adapter.readEngineState(), 'gameplay');
  assert.ok(!calls.includes('shutdown'));
  assert.match(calls.at(-1), /Press F5 to retry/);
  key('F5');
  module.finish(2);
  key('F10');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.at(-1), 'reload');
});

test('missing F9 reports an error and spontaneous native stop flushes before recovery', async t => {
  const options = {};
  const { key, adapter, calls, start } = await setup(t, 'ps1', options);
  await assert.rejects(start(), /already running/);
  key('F9');
  adapter.resize({ cssWidth: 640, cssHeight: 480 });
  assert.match(calls.at(-1), /Could not load/);
  options.nativeStatus = 1;
  adapter.resize({ cssWidth: 640, cssHeight: 480 });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.slice(-4), ['shutdown', 'commit', 'destroy', 'crashed']);
  assert.equal(adapter.readEngineState(), 'crashed');
});

test('SNES telemetry distinguishes emulated ticks, presentations and audio gaps', async t => {
  const { sandbox } = await setup(t, 'snes', {
    counters: {
      _Emulation_BrowserFrameCount: () => 30,
      _Emulation_BrowserCoreFrameCount: () => 60,
      _Emulation_BrowserCoreTimeMs: () => 722.7,
      _Emulation_BrowserTargetFps: () => 60.098812,
      _Emulation_BrowserAudioFrameCount: () => 48000,
      _Emulation_BrowserAudioMissingFrames: () => 1248,
      _Emulation_BrowserAudioPrimingFrames: () => 1024,
      _Emulation_BrowserAudioQueued: () => 2048
    }
  });
  const data = sandbox.document.documentElement.dataset;
  assert.equal(data.emulationFrameCount, '30');
  assert.equal(data.emulationCoreFrameCount, '60');
  assert.equal(data.emulationCoreTimeMs, '723');
  assert.equal(data.emulationTargetFps, '60.098812');
  assert.equal(data.emulationAudioFrameCount, '48000');
  assert.equal(data.emulationAudioMissingFrames, '1248');
  assert.equal(data.emulationAudioPrimingFrames, '1024');
  assert.equal(data.emulationAudioStarvedFrames, '224');
  assert.equal(data.emulationAudioQueued, '2048');
});

for (const variant of ['nes', 'snes', 'ps1']) {
  test(variant + ' startup distinguishes black presentations without blocking controls or restore', async t => {
    let now = 0, frame = 0, samples = 0, active, color = 0;
    const { context, sandbox, adapter, key, buttons, calls } = await setup(t, variant, {
      clock: () => now, counters: { _Emulation_BrowserFrameCount: () => frame }
    });
    const { canvas } = context.elements;
    canvas.width = 1440;
    canvas.height = 1080;
    context.elements.runtime = {
      appendChild(node) { assert.equal(active, undefined); active = node; }
    };
    const source = new Uint8ClampedArray(64 * 48 * 4);
    for (let i = 3; i < source.length; i += 4) source[i] = 255;
    sandbox.document.createElement = tag => tag === 'canvas' ? {
      getContext(name) {
        assert.equal(name, '2d');
        return {
          clearRect() {},
          drawImage(original, ...args) {
            assert.equal(original, canvas);
            assert.deepEqual(args, [0, 0, 64, 48]);
          },
          getImageData() {
            samples++;
            source[source.length - 2] = color;
            return { data: source };
          }
        };
      }
    } : {
      style: {}, setAttribute(name, value) { this[name] = value; },
      remove() { active = undefined; }
    };
    const post = sandbox.EmulationWasmModule.post;
    const data = sandbox.document.documentElement.dataset;
    assert.equal(data.emulationHostVersion, '2');
    assert.equal(data.emulationMediaId, id);
    assert.equal(data.emulationVideoState, 'pending');
    now = 449; frame = 8; post();
    now = 450; post(); // No new presentation.
    assert.equal(samples, 0);
    frame++; post();
    assert.equal(data.emulationVideoState, 'blank');
    assert.equal(samples, 1);
    assert.equal(active.role, 'status');
    assert.equal(active.style.pointerEvents, 'none');
    assert.equal(adapter.readEngineState(), 'gameplay');
    key('ArrowLeft');
    assert.equal(buttons.get(2), 1);
    key('ArrowLeft', false);
    key('F9');
    assert.ok(calls.includes('missing'));
    now = 600; frame++; post();
    assert.equal(samples, 1);
    now = 750; frame++; post();
    assert.equal(samples, 2);
    color = 1;
    now = 1050; frame++; post();
    assert.equal(data.emulationVideoState, 'visible');
    assert.equal(data.emulationVisibleSampleMs, '1050');
    assert.equal(data.emulationVisibleSampleFrame, '12');
    assert.equal(active, undefined);
    color = 0;
    now = 2000; frame++; post();
    assert.equal(samples, 3);
    assert.equal(data.emulationVideoState, 'visible');
  });
}

test('unsupported or restricted video sampling never fails or delays gameplay', async t => {
  for (const blocked of [true, false]) {
    let now = 0;
    const { sandbox, context, adapter } = await setup(t, 'ps1', {
      clock: () => now, legacyHost: true, counters: { _Emulation_BrowserFrameCount: () => 2 }
    });
    context.elements.runtime = { appendChild() { throw new Error('unexpected badge'); } };
    Object.assign(context.elements.canvas, { width: 100, height: 80 });
    sandbox.document.createElement = () => ({
      getContext() { if (blocked) throw new Error('readback blocked'); return null; }
    });
    now = 600;
    sandbox.EmulationWasmModule.post();
    assert.equal(sandbox.document.documentElement.dataset.emulationVideoState, 'unverified');
    assert.equal(sandbox.document.documentElement.dataset.emulationHostVersion, '');
    assert.equal(adapter.readEngineState(), 'gameplay');
  }
});

test('startup notice cleans up after timeout, context loss and shutdown, never samples hidden frames', async t => {
  for (const end of ['timeout', 'loss', 'shutdown']) {
    let now = 0, frame = 1, count = 0, removed = 0;
    const { sandbox, context, adapter, fire } = await setup(t, 'snes', {
      clock: () => now, counters: { _Emulation_BrowserFrameCount: () => frame }
    });
    context.elements.runtime = { appendChild() {} };
    Object.assign(context.elements.canvas, { width: 100, height: 80 });
    sandbox.document.createElement = tag => tag === 'canvas' ? {
      getContext() {
        return { clearRect() {}, drawImage() {}, getImageData() { count++; return { data: [0,0,0,255] }; } };
      }
    } : { style: {}, setAttribute() {}, remove() { removed++; } };
    const post = sandbox.EmulationWasmModule.post;
    now = 450; sandbox.document.hidden = true; post();
    assert.equal(count, 0);
    sandbox.document.hidden = false; frame++; post();
    assert.equal(count, 1);
    if (end === 'loss') adapter.contextLost({}, context);
    if (end === 'shutdown') fire('pagehide');
    now = 6001; frame++; post();
    assert.equal(removed, 1);
    assert.equal(count, 1);
    assert.equal(sandbox.document.documentElement.dataset.emulationVideoState, 'unverified');
  }
});
