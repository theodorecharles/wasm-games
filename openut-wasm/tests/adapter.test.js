'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/game-adapter.js'), 'utf8');
const manifest = require('../web/wasm-game.json');
const shell = process.env.WASM_GAME_FRAMEWORK_JS ||
  path.resolve(__dirname, '../../../wasm-game-framework/dist/wasm-game-framework.js');
const shellTest = process.env.WASM_GAME_FRAMEWORK_JS || fs.existsSync(shell) ? test : test.skip;

async function fixture(options = {}) {
  const calls = [];
  const events = {};
  const log = (...values) => calls.push(values);
  const root = '/save/openut-wasm';
  const mount = {
    root,
    async save() {
      log('save');
      const result = world.syncResults?.shift() ?? true;
      if (result instanceof Error) throw result;
      return result;
    },
    markDirty: () => log('dirty')
  };
  const audio = {
    state: 'running',
    async suspend() { this.state = 'suspended'; log('suspend'); },
    async resume() { this.state = 'running'; log('resume'); }
  };
  const world = {
    state: 3,
    queueMicrotask,
    document: {
      hidden: false,
      addEventListener(type, fn) { events[type] = fn; },
      createElement(tag) {
        assert.equal(tag, 'button');
        return { addEventListener(type, fn) { this[type] = fn; }, focus() { log('focus', this.textContent); } };
      }
    },
    addEventListener(type, fn) { events[type] = fn; },
    location: { reload() { log('reload'); } },
    performance: { now: () => world.time },
    time: 100,
    WasmGameFramework: { publicUrl: url => '/openut' + url },
    async OPENUT(input) {
      world.options = input;
      const files = new Set(['/game/System/Default.ini', '/game/System/DefUser.ini', ...(world.saved || [])]);
      return {
        FS: {
          mkdirTree() {},
          chmod(path, mode) { log('chmod', path, mode); },
          getPath(node) { return node.target; },
          write(stream, bytes) { return bytes.length; },
          writeFile(file, bytes) {
            files.add(file);
            this.write({ node: { target: file } }, bytes);
          },
          analyzePath(file) { return { exists: files.has(file) }; },
          readFile(file) { assert(files.has(file)); return new Uint8Array([1, 2]); },
          symlink(saved, file) { log('symlink', saved, file); }
        },
        openutAudio: { context: audio },
        callMain(args) { log('main', ...args); return world.exitCode; },
        ccall(name, _returnType, _types, args) {
          if (name === 'Openut_RuntimeState') return world.state;
          if (name === 'Openut_CaptureIntent') return world.state === 3;
          log(name.replace('Openut_', ''), ...args);
          if (name === 'Openut_DebugState') return world.snapshot ?? JSON.stringify({ frames: world.frames });
        }
      };
    }
  };
  const context = {
    elements: {
      canvas: { width: 640, height: 480 },
      loadingStatus: { setAttribute(key, value) { log(key, value); } },
      loadingDetail: { after(...buttons) { world.buttons = buttons; } }
    },
    framework: {
      requireCapabilities(request) { assert(request.webgl2 && request.wasm && request.audio); return { supported: true }; },
      async mountOwnerFiles(_module, media, spec) {
        log('mount', spec.root, ...media.map(entry => entry.mountName));
        assert.equal(spec.preservePaths, true);
        if (world.failMount) throw new Error('owner data missing');
      }
    },
    dataClient: { media: { async load(_, { onProgress }) {
      log('media');
      for (const event of world.progress || []) onProgress(event);
      return world.media || [];
    } } },
    preferences: { values: () => ({ playerName: '  Lab"; Test ', ...options }) },
    persistence: { root, async attach() { log('attach'); return mount; }, async destroy() { log('destroy'); } },
    showRuntime: state => log('runtime', state),
    showLoading() {}, setLoading(message, _, percent) { log('loading', percent); }, setEngineState: state => log('state', state), log
  };
  vm.runInNewContext(source, world);
  const adapter = world.WasmGameAdapter;
  await adapter.init(context);
  adapter.resize({ requestedWidth: 1920, requestedHeight: 1080 });
  return {
    adapter, context, world, events, audio, calls,
    start: () => adapter.start(context),
    rows: name => calls.filter(entry => entry[0] === name).map(entry => entry.slice(1)),
    pad: (actions, deltaMs = 16) => adapter.controllerFrame({ actions, deltaMs })
  };
}

test('first frame uses the requested viewport and launcher preferences, with one startup', async () => {
  const { start, world, rows, adapter } = await fixture({ qualityProfile: 'balanced', targetFps: 120 });
  await Promise.all([start(), start()]);
  assert.equal(world.options.locateFile('openut.wasm'), '/openut/runtime/openut.wasm');
  assert.deepEqual(rows('main'), [['--game', '/game', '--home', '/save/openut-wasm', '--name', 'Lab Test']]);
  assert.deepEqual(rows('SetPlayerName'), [['Lab Test']]);
  assert.equal(rows('dirty').length, 2);
  assert.deepEqual(rows('symlink').at(-1), ['/save/openut-wasm/config/SE-User.ini', '/game/System/SE-User.ini']);
  assert.deepEqual(rows('SetFrameRate'), [[120]]);
  assert.deepEqual(rows('SetResolution'), [[1440, 810]]);
  adapter.resize({ requestedWidth: 960, requestedHeight: 540 });
  assert.deepEqual(rows('SetResolution').at(-1), [720, 405]);
  adapter.preferencesChanged({ qualityProfile: 'performance', targetFps: 30 });
  assert.deepEqual(rows('SetFrameRate').at(-1), [30]);
  assert.deepEqual(rows('SetResolution').at(-1), [480, 270]);
  adapter.preferencesChanged({ qualityProfile: 'default', targetFps: 60 });
  assert.deepEqual(rows('SetResolution').at(-1), [960, 540]);
  assert.deepEqual(manifest.fpsTargets, [30, 60, 120]);
  assert.equal(manifest.controller.mode, 'wasdMouse');
});

test('owner files use native case and seed only missing slots, then save the INI and slot together', async () => {
  const { world, rows, start, events } = await fixture();
  world.media = { entries: ['system\\CORE.U', 'SYSTEM/DeFuSeR.INI', 'maps/ENTRY.UNR', 'MAPS/DM-X.UNR',
    'textures/Stone.UTX', 'SAVE/SAVE0.USA', 'save/save1.usa'].map(name => ({ file: { name } })) };
  world.saved = ['/save/openut-wasm/Save/Save0.usa'];
  world.progress = [{ index: 0, total: 2 }, { phase: 'downloading-media', total: 100 }, { index: 1, total: 2 }];
  await start();
  assert.deepEqual(rows('loading').flat(), [8, 30, 50, 55, 70, 90]);
  assert.deepEqual(rows('mount'), [
    ['/game', 'System/Core.u', 'System/DefUser.ini', 'Maps/Entry.unr', 'Maps/DM-X.unr', 'Textures/Stone.utx'],
    ['/save/openut-wasm/Save', 'Save1.usa']
  ]);
  assert.deepEqual(rows('symlink')[0], ['/save/openut-wasm/Save', '/game/Save']);
  assert.deepEqual(rows('chmod'), [['/save/openut-wasm/Save/Save1.usa', 0o644]]);
  const { FS } = world.__openutModule;
  const stream = { path: '/game/Save/Save1.usa', node: { target: '/save/openut-wasm/Save/Save1.usa' } };
  FS.write(stream, [1, 2, 3]);
  FS.write(stream, [4, 5, 6]);
  assert.equal(rows('save').length, 0);
  await Promise.resolve();
  assert.equal(rows('FlushSettings').length, 1);
  assert.equal(rows('save').length, 1);
  events.pagehide();
  assert.equal(rows('FlushSettings').length, 2);
});

test('a failed native entry point never shows a running game or commits partial saves', async () => {
  const { world, context, rows, start } = await fixture();
  let discarded = 0;
  context.persistence.discard = () => discarded++;
  world.exitCode = 1;
  await assert.rejects(start(), /failed to initialize/);
  world.exitCode = 0;
  world.state = 0;
  await assert.rejects(start(), /failed to initialize/);
  assert.equal(discarded, 2);
  assert.equal(rows('runtime').length, 0);
  world.state = 2;
  await start();
  assert.deepEqual(rows('runtime'), [['menu']]);
});

test('launcher and live name changes use the same UTF-8 byte and option boundaries', async () => {
  const prefix = 'x'.repeat(27);
  const { adapter, start, rows } = await fixture({ playerName: prefix + 'é' });
  await start();
  assert.equal(rows('main')[0].at(-1), prefix);
  assert.deepEqual(rows('SetPlayerName'), [[prefix]]);
  adapter.preferencesChanged({ playerName: 'y'.repeat(24) + '🎯!' });
  assert.equal(rows('SetPlayerName').at(-1)[0], 'y'.repeat(24) + '🎯');
  adapter.preferencesChanged({ playerName: ' Pat?#|;Test ' });
  assert.equal(rows('SetPlayerName').at(-1)[0], 'Pat Test');
});

test('quit waits for a confirmed save and supports repeated retry without a second reload', async () => {
  const { start, world, rows, adapter, context } = await fixture();
  context.persistence.discard = () => assert.fail('pending state must survive until save succeeds');
  await start();
  world.syncResults = [new Error('quota exceeded'), false, true];
  world.options.onOpenutState(0);
  world.options.onOpenutState(0);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(rows('role'), [['alert']]);
  assert.equal(rows('reload').length, 0);
  assert.equal(adapter.readEngineState(), 'loading');
  const [retry, discard] = world.buttons;
  assert.equal(retry.textContent, 'Retry save');
  assert.equal(discard.textContent, 'Reload without saving');
  await retry.click();
  assert.equal(rows('reload').length, 0);
  await Promise.all([retry.click(), retry.click(), discard.click()]);
  assert.equal(rows('reload').length, 1);
  assert.equal(rows('save').length, 3);
});

test('graphics recovery ignores input until a successful save or explicit discard', async () => {
  const { start, world, context, adapter, pad, rows, events, audio } = await fixture();
  await start();
  let discarded = 0;
  context.persistence.discard = () => discarded++;
  world.syncResults = [false, false];
  adapter.contextLost();
  adapter.contextLost();
  pad({ attack: 1 });
  events['wasm-game-framework-user-gesture']();
  events.visibilitychange();
  assert.equal(audio.state, 'suspended');
  assert.deepEqual(rows('SetPaused'), [[1]]);
  assert.equal(rows('ControllerButton').length, 0);
  await adapter.contextRestored();
  assert.equal(discarded, 0);
  assert.equal(rows('reload').length, 0);
  world.buttons[1].click();
  world.buttons[1].click();
  assert.equal(discarded, 1);
  assert.equal(rows('reload').length, 1);
});

test('successful graphics recovery performs one reload without presenting discard', async () => {
  const { start, adapter, rows, world } = await fixture();
  await start();
  adapter.contextLost();
  await Promise.all([adapter.contextRestored(), adapter.contextRestored()]);
  assert.equal(rows('reload').length, 1);
  assert.equal(world.buttons, undefined);
});

test('adaptive resolution reacts to sustained cost and respects the selected ceiling and floor', async () => {
  const { start, world, rows, adapter } = await fixture({ qualityProfile: 'balanced' });
  await start();
  const sample = world.options.onOpenutPerformance;
  for (let i = 0; i < 4; i++) sample(26);
  assert.equal(rows('SetResolution').length, 1);
  adapter.preferencesChanged({ dynamicQuality: true });
  sample(18);
  assert.deepEqual(rows('SetResolution').at(-1), [1440, 810]);
  sample(22);
  assert.deepEqual(rows('SetResolution').at(-1), [1200, 675]);
  for (let i = 0; i < 10; i++) sample(26);
  assert.deepEqual(rows('SetResolution').at(-1), [960, 540]);
  for (let i = 0; i < 10; i++) sample(4);
  assert.deepEqual(rows('SetResolution').at(-1), [1440, 810]);
});

async function meterFixture(options) {
  const game = await fixture(options);
  const { world, context } = game;
  const dataset = {};
  world.document.documentElement = { dataset };
  world.document.timeline = { currentTime: 0 };
  const pending = new Map();
  let next = 0;
  const scope = {
    document: world.document,
    requestAnimationFrame(fn) { pending.set(++next, fn); return next; },
    cancelAnimationFrame(id) { pending.delete(id); }
  };
  vm.runInNewContext(fs.readFileSync(shell, 'utf8'), scope);
  context.framework.createQualityController = scope.WasmGameFramework.createQualityController;
  function paint(now, frames) {
    if (world.document.timeline) world.document.timeline.currentTime = now;
    world.frames = frames;
    assert.equal(pending.size, 1, 'exactly one active sample loop');
    const [id, callback] = pending.entries().next().value;
    pending.delete(id);
    callback(now);
  }
  function transition(state) {
    world.state = state;
    world.options.onOpenutState(state);
  }
  await game.start();
  return { ...game, dataset, pending, paint, transition };
}

shellTest('framework measures native completions, stalls and resets independently of browser paints', async () => {
  const { paint, rows, dataset, adapter } = await meterFixture({ targetFps: 120, dynamicQuality: true });
  assert.equal(dataset.openutTargetFps, '120');
  for (let n = 0; n <= 60; n++) paint(n * 1000 / 60, 400 + Math.floor(n / 2));
  assert.equal(dataset.openutMeasuredFps, '30.0');
  assert.equal(rows('DebugState').length, 2, 'avoid serializing players on each animation frame');
  paint(2000, 430);
  assert.equal(dataset.openutMeasuredFps, '0.0');
  paint(3000, 1);
  assert.equal(dataset.openutMeasuredFps, undefined);
  paint(4000, 80);
  assert.equal(dataset.openutMeasuredFps, '79.0');
  assert.equal(rows('SetResolution').length, 1, 'monitor rate alone must not change resolution');
  adapter.preferencesChanged({ targetFps: 30 });
  assert.equal(dataset.openutTargetFps, '30');
  assert.equal(dataset.openutMeasuredFps, undefined);
  paint(4500, 120);
  paint(5500, 150);
  assert.equal(dataset.openutMeasuredFps, '30.0');
  paint(8000, 210);
  assert.equal(dataset.openutMeasuredFps, undefined);
  paint(9000, 238);
  assert.equal(dataset.openutMeasuredFps, '28.0');
});

shellTest('a long paint gap clears the last FPS even without a document timeline', async () => {
  const { paint, dataset, world } = await meterFixture();
  delete world.document.timeline;
  paint(0, 0);
  paint(1000, 60);
  assert.equal(dataset.openutMeasuredFps, '60.0');
  paint(3000, 70);
  assert.equal(dataset.openutMeasuredFps, undefined);
  paint(4000, 97);
  assert.equal(dataset.openutMeasuredFps, '27.0');
});

for (const missing of ['timeline', 'counter']) {
  shellTest('snapshot reads stay bounded without the ' + missing, async () => {
    const { paint, dataset, rows, world } = await meterFixture();
    if (missing === 'timeline') delete world.document.timeline;
    else world.snapshot = '{}';
    for (let n = 0; n <= 120; n++) paint(n * 1000 / 120, Math.floor(n / 4));
    assert.equal(rows('DebugState').length, 2, missing);
    assert.equal(dataset.openutMeasuredFps, missing === 'timeline' ? '30.0' : undefined);
    world.snapshot = null;
    paint(2000, 60);
    paint(3000, 90);
    assert.equal(dataset.openutMeasuredFps, '30.0');
  });
}

shellTest('framework excludes loading, pause, debrief and hidden frames and stops on interruption', async () => {
  const { world, paint, transition, pending, dataset, events, adapter } = await meterFixture();
  let time = 0;
  for (const state of [1, 2, 4, 5]) {
    paint(time, 800);
    assert.equal(dataset.openutMeasuredFps, undefined);
    paint(time + 1000, 860);
    assert.equal(dataset.openutMeasuredFps, '60.0');
    transition(state);
    assert.equal(pending.size, 0);
    assert.deepEqual(dataset, {});
    transition(3);
    time += 3000;
  }
  paint(time, 900);
  world.document.hidden = true;
  events.visibilitychange();
  assert.equal(pending.size, 0);
  world.document.hidden = false;
  events.visibilitychange();
  paint(time + 300, 1400);
  paint(time + 1300, 1444);
  assert.equal(dataset.openutMeasuredFps, '44.0');
  adapter.contextLost();
  assert.equal(pending.size, 0);
  assert.deepEqual(dataset, {});
});

shellTest('a missing counter, quit or crash never reports browser cadence as engine FPS', async () => {
  for (const state of [0, 6]) {
    const { paint, dataset, world, transition, pending } = await meterFixture();
    world.snapshot = '{}';
    paint(0, 0);
    paint(1000, 60);
    assert.equal(dataset.openutMeasuredFps, undefined);
    world.snapshot = null;
    paint(2000, 100);
    paint(3000, 145);
    assert.equal(dataset.openutMeasuredFps, '45.0');
    transition(state);
    assert.equal(pending.size, 0);
    assert.deepEqual(dataset, {});
  }
});

shellTest('an unreadable native snapshot stops only the observer', async () => {
  const { paint, world, dataset, pending, adapter } = await meterFixture();
  world.snapshot = '{';
  paint(0, 1);
  assert.equal(pending.size, 0);
  assert.deepEqual(dataset, {});
  assert.equal(adapter.readEngineState(), 'gameplay');
});

test('a legacy controller that only counts browser paints cannot publish engine FPS', async () => {
  const { start, context, world } = await fixture();
  const dataset = {};
  world.document.documentElement = { dataset };
  context.framework.createQualityController = options => ({
    start() { options.onSample({ fps: 144 }); }, stop() {}
  });
  await start();
  assert.equal(dataset.openutMeasuredFps, undefined);
});

test('controller preserves analog motion, sends each edge once and releases on disconnect and change', async () => {
  const { start, rows, pad, adapter } = await fixture();
  await start();
  adapter.controllerChanged({ selection: 'auto', connected: true, activeIndex: 1 });
  const input = { left: 0.05, forward: 0.85, lookX: 0.25, lookY: -0.1, attack: 1, altAttack: 1 };
  pad(input, 0);
  assert.equal(rows('ControllerLook').length, 0);
  pad(input, 20);
  assert.deepEqual(rows('ControllerMove').at(-1), [-0.05, 0.85]);
  assert.deepEqual(rows('ControllerLook'), [[3, -1]]);
  assert.deepEqual(rows('ControllerButton'), [[7, 1], [9, 1]]);
  adapter.controllerChanged({ selection: 'auto', connected: true, activeIndex: 2 });
  assert.deepEqual(rows('ControllerButton').slice(-2), [[7, 0], [9, 0]]);
  assert.deepEqual(rows('ControllerMove').at(-1), [0, 0]);
  pad({ right: 1, jump: 1 });
  adapter.controllerChanged({ selection: 'disabled', activeIndex: null });
  assert.deepEqual(rows('ControllerButton').slice(-2), [[8, 1], [8, 0]]);
  assert.deepEqual(rows('ControllerMove').slice(-2), [[1, 0], [0, 0]]);
});

test('a menu transition does not leak held actions or trigger Escape twice', async () => {
  const { start, adapter, world, pad, rows } = await fixture();
  await start();
  pad({ forward: 1, menu: 1 });
  world.state = 2;
  adapter.inputCaptureChanged(false);
  pad({ forward: 1, menu: 1 });
  assert.deepEqual(rows('ControllerMove'), [[0, 1], [0, 0]]);
  assert.deepEqual(rows('ControllerButton'), [[6, 1], [6, 0]]);
  pad({});
  pad({ right: 1 });
  pad({ jump: 1 });
  world.state = 3;
  pad({ jump: 1 });
  assert.deepEqual(rows('ControllerButton').slice(2), [[4, 1], [4, 0], [5, 1], [5, 0]]);
  pad({});
  pad({ jump: 1 });
  assert.deepEqual(rows('ControllerButton').at(-1), [8, 1]);
});

test('all native button mappings release on the next neutral frame', async () => {
  const { start, pad, rows } = await fixture();
  await start();
  const buttons = ['menu', 'attack', 'jump', 'altAttack', 'crouch', 'previousWeapon', 'nextWeapon',
    'scoreboard', 'sprint', 'melee', 'reload', 'weapon'];
  for (const [index, button] of buttons.entries()) {
    pad({ [button]: 1 });
    pad({});
    assert.deepEqual(rows('ControllerButton').slice(-2), [[6 + index, 1], [6 + index, 0]]);
  }
});

test('menu stick uses native cursor coordinates and disconnect releases the trigger', async () => {
  const { start, world, pad, rows, adapter } = await fixture();
  world.state = 2;
  await start();
  pad({ lookX: 1, lookY: -1 }, 50);
  assert.deepEqual(rows('PointerMove').at(-1), [344, 216, 0]);
  adapter.pointerMove({ x: 638, y: 1, captured: false });
  pad({ lookX: 1, lookY: -1, attack: 1 }, 25);
  pad({ attack: 1 });
  adapter.controllerChanged({ connected: false });
  assert.deepEqual(rows('PointerButton'), [[0, 1, 639, 0], [0, 0, 639, 0]]);
  assert.equal(rows('ControllerLook').length, 0);
});

test('missing owner data releases the filesystem and retries with a fresh engine', async () => {
  const { start, world, rows } = await fixture();
  world.failMount = true;
  await assert.rejects(start(), /owner data missing/);
  assert.equal(world.__openutModule, undefined);
  assert.equal(rows('destroy').length, 1);
  world.failMount = false;
  await start();
  assert.equal(rows('attach').length, 2);
  assert.deepEqual(rows('runtime'), [['gameplay']]);
});

test('capture loss, audio gestures, visibility and abort preserve real shell state', async () => {
  const { start, world, events, audio, rows, adapter, context, pad } = await fixture();
  await start();
  adapter.captureLost({}, context);
  assert.equal(rows('OpenMenu').length, 1);
  events.keydown({ key: 'Escape' });
  adapter.captureLost({}, context);
  assert.equal(rows('OpenMenu').length, 1);
  world.document.hidden = true;
  events.visibilitychange();
  events['wasm-game-framework-user-gesture']();
  assert.equal(audio.state, 'suspended');
  world.document.hidden = false;
  events['wasm-game-framework-user-gesture']();
  assert.equal(audio.state, 'running');
  world.options.onAbort('runtime trap');
  assert.equal(adapter.readEngineState(), 'crashed');
  assert.deepEqual(rows('state').at(-1), ['crashed']);
  pad({ attack: 1 });
  assert.equal(rows('ControllerButton').length, 0);
});
