'use strict';
// Production launcher and DOS adapter in one VM. Synthetic browser, media and
// native entry. No guest, browser profile, native game code or HTTP requests.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const framework =
    path.resolve(process.env.WASM_FRAMEWORK_DIR || path.join(__dirname, '../../..', 'wasm-game-framework'));
const shellModule = require(framework + '/dist/wasm-game-framework.js');
const bootstrap = fs.readFileSync(framework + '/dist/wasm-game-bootstrap.js', 'utf8');
const root = path.resolve(process.argv[2] || path.join(__dirname, '../web'));
const adapterSource = fs.readFileSync(root + '/game-adapter.js', 'utf8');
const config = JSON.parse(fs.readFileSync(root + '/wasm-game.json'));
const media = JSON.parse(fs.readFileSync(root + '/wasm-game-data.json'));
const setupFailures = ['abortMount', 'homeTrap', 'homeAbort', 'missingCcall'];
const scenarios = ['homeTrap', 'homeAbort', 'missingCcall', 'diagnosticTrap', 'policy', 'exit', 'abortMount', 'key', 'pad', 'pointer', 'nfs', 'nfsUnlock'];
const run = async (variant, scenario) => {
  const elements = new Map(), buttons = new Set();
  const calls = {main: 0, key: 0, sync: 0, pause: 0, policy: 0, reload: 0};
  let mounted = 0, diagnostic, hooks, mode = 'launcher', nativeOptions, manager;
  const make = id => ({
    id,
    hidden: false,
    disabled: id === 'play',
    style: {},
    attrs: {},
    children: [],
    events: {},
    textContent: '',
    setAttribute(k, v) { this.attrs[k] = v; },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(child) { this.children.push(child); },
    before(button) { buttons.add(button); },
    remove() { buttons.delete(this); },
    addEventListener(k, fn) { this.events[k] = fn; },
    focus() { doc.activeElement = this; },
    dispatch(k, event = {}) {
      return this.events[k]({preventDefault() {}, stopImmediatePropagation() {}, target: this, ...event});
    }
  });
  const get = id => {
    if (!elements.has(id)) elements.set(id, make(id));
    return elements.get(id);
  };
  const doc = {
    documentElement: {dataset: {}, style: {setProperty() {}}},
    visibilityState: 'visible',
    createElement: make,
    getElementById: get,
    createTextNode: data => ({data}),
    addEventListener() {},
    querySelector() { return null; },
    head: {appendChild(node) { node.onload?.(); }}
  };
  const shell = {
    preferences: {save: () => ({}), values: () => ({})},
    resize() {},
    setDisplay() {},
    resumeAudio() {},
    engineState: () => mode,
    setEngineState(state, opts) {
      mode = state;
      hooks.onEngineStateChange({state, ...opts});
    },
    showLauncher() {
      this.setEngineState('launcher');
      get('launcher').hidden = false;
    },
    showLoading() {
      this.setEngineState('loading');
      get('launcher').hidden = true;
    },
    showRuntime() {
      get('runtime').hidden = false;
      get('launcher').hidden = true;
    }
  };
  const FS = {
    filesystems: {IDBFS: {}},
    mkdirTree() {},
    mount() {},
    syncfs(read, done) {
      if (!read) calls.sync++;
      done();
    },
    chmod() {},
    readdir() { return ['.', '..']; },
    analyzePath() { return {exists: true}; },
    writeFile() {},
    chdir() {},
    open() {},
    write() { return 1; },
    close() {},
    rename() {},
    unlink() {}
  };
  const trap = () => {
    calls.key++;
    throw new WebAssembly.RuntimeError('input trap');
  };
  const engine = {
    FS,
    ccall() {
      if (scenario === 'homeTrap') throw new WebAssembly.RuntimeError('setup trap');
      if (scenario === 'homeAbort') nativeOptions.onAbort('aborted during setup');
    },
    _DOSBox_WasmMachineSlices() {
      if (scenario === 'diagnosticTrap') throw new WebAssembly.RuntimeError('counter trap');
      return 1;
    },
    pauseMainLoop() { calls.pause++; },
    _DOSBox_WasmCanvasWidth: () => 640,
    _DOSBox_WasmCanvasHeight: () => 400,
    _DOSBox_WasmControllerKey: trap,
    _DOSBox_WasmControllerMouse: trap,
    _DOSBox_WasmControllerButton: trap,
    callMain() {
      calls.main++;
      if (scenario === 'exit') return 7;
      return 0;
    }
  };
  if (scenario === 'missingCcall') delete engine.ccall;
  const timers = new Map();
  let resize, now = 10000;
  const sandbox = {
    Date: class extends Date { static now() { return now; } },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(node, options) {
        assert.equal(node, hooks.canvas);
        assert.deepEqual([...options.attributeFilter], ['width', 'height']);
        assert.equal(resize, undefined);
        resize = this.callback;
      }
      disconnect() { resize = undefined; }
    },
    document: doc,
    navigator: {},
    URL,
    URLSearchParams,
    console,
    WASM_GAME_VARIANT: variant,
    location: {search: '', href: 'https://fixture.invalid/', reload() { calls.reload++; }},
    setTimeout(callback, ms) {
      if (ms === 1000) diagnostic = callback;
      if ([150, 200, 250].includes(ms)) timers.set(callback, ms);
      return callback;
    },
    clearTimeout(id) { timers.delete(id); },
    addEventListener() {},
    createDosBoxModule: async options => {
      nativeOptions = options;
      assert.equal(options.noInitialRun, true);
      return engine;
    },
    async fetch(route) {
      if (route === '/wasm-game-data.json' && ++calls.policy === 1 && scenario === 'policy')
        return {ok: false, status: 503};
      assert.ok(['/wasm-game.json', '/wasm-game-data.json', '/browser-pointer.conf'].includes(route), route);
      return {ok: true, json: async () => route === '/wasm-game.json' ? config : media, text: async () => ''};
    },
    WasmGameFramework: {
      ...shellModule,
      publicUrl: p => p,
      configure(o) {
        hooks = o;
        return shell;
      },
      createPasswordClient: () => ({status: async () => ({required: false})}),
      createContainerDataClient: () => ({applyGate: async () => ({ready: true}), load: async () => ({})}),
      createOwnerDataSet: policy => policy,
      async mountOwnerFiles() {
        mounted++;
        if (scenario === 'abortMount') nativeOptions.onAbort('late startup failure');
      },
      createPersistenceManager(opts) {
        manager = shellModule.createPersistenceManager({...opts, intervalMs: 0, requestDurability: false});
        return manager;
      }
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(adapterSource, sandbox);
  vm.runInContext(bootstrap, sandbox);
  await new Promise(resolve => setImmediate(resolve));
  const play = () => get('launcher-form').dispatch('submit');
  assert.equal(get('play').disabled, false, 'launcher blocked before Play: ' + get('error').textContent);
  if (scenario === 'policy') {
    await play();
    assert.equal(mode, 'launcher');
    assert.match(get('error').textContent, /503/);
    assert.equal(calls.main, 0);
    assert.equal(manager.status().attached, 0);
    assert.equal(get('play').disabled, false);
  }
  await play();
  if (scenario === 'policy' && variant !== 'nfs') {
    hooks.onInputCaptureChange(true);
    assert.equal(resize, undefined, 'the suite should only watch NFS surface changes');
    hooks.onInputCaptureChange(false);
  }
  if (scenario === 'nfs' || scenario === 'nfsUnlock') {
    assert.equal(mode, 'menu');
    const canvas = hooks.canvas;
    const controls = get('runtime').children.find(e => e.attrs['data-shell-runtime-controls'] === '');
    const toggle = controls.children.find(e => e.attrs.role === 'switch');
    assert.ok(toggle, 'NFS needs an uncaptured path for its native cursor');
    assert.equal(toggle.attrs['aria-checked'], 'false');
    let unlocks = 0;
    const events = [];
    for (const type of ['Key', 'Mouse', 'Button']) {
      engine['_DOSBox_WasmController' + type] = (...args) => events.push([type, ...args]);
    }
    const expect = (...items) => assert.deepEqual(events.splice(0), items);
    const down = {button: 0, type: 'pointerdown', isTrusted: true};
    const up = {...down, type: 'pointerup'};
    const click = expected => {
      canvas.dispatch('pointerdown', down);
      hooks.onPointerButton(down, down);
      canvas.dispatch('mousedown', down);
      hooks.onPointerButton(up, up);
      assert.equal(hooks.readCaptureIntent(), expected);
      canvas.dispatch('mouseup', up);
    };
    const lock = () => {
      doc.pointerLockElement = canvas;
      hooks.onInputCaptureChange(true);
    };
    const unlock = () => {
      doc.pointerLockElement = null;
      hooks.onInputCaptureChange(false);
    };
    doc.exitPointerLock = () => {
      assert.equal(doc.pointerLockElement, canvas);
      unlocks++;
    };
    const move = (x, y, inside = true) =>
        hooks.onPointerMove({captured: false, inside}, {pointerType: 'mouse', clientX: x, clientY: y});
    const menu = actions => hooks.onControllerFrame({actions});
    const fire = ms => {
      now += ms;
      for (const [fn, delay] of [...timers]) {
        if (delay > ms) timers.set(fn, delay - ms);
        else if (timers.delete(fn)) fn();
      }
    };
    if (scenario === 'nfsUnlock') {
      // No resize. Only a delivered Escape or controller equivalent may
      // warrant a second request. Track virtual elapsed time deterministically.
      const pause = source => {
        if (source === 'Escape') {
          canvas.dispatch('keydown', { code: source });
          canvas.dispatch('keyup', { code: source });
        } else {
          menu({ [source]: 1 });
          menu({});
        }
      };
      const expectSingleEscape = () => expect(['Key', 27, 1], ['Key', 27, 0]);
      canvas.width = 640;
      for (const height of [400, 480]) {
        canvas.height = height;
        engine._DOSBox_WasmCanvasHeight = () => height;
        for (const source of ['Escape', 'crouch', 'menu']) {
          const before = unlocks;
          lock();
          fire(1000);
          assert.equal(unlocks, before, 'a stable frame alone is insufficient');
          pause(source);
          assert.equal(unlocks, before + 1);
          fire(249);
          assert.equal(unlocks, before + 1);
          fire(1);
          assert.equal(unlocks, before + 2, 'retry only an unacknowledged explicit unlock');
          fire(600);
          assert.equal(unlocks, before + 2, 'the retry is bounded');
          unlock();
          fire(1000);
          expectSingleEscape();
        }
      }
      const request = doc.exitPointerLock;
      doc.exitPointerLock = () => {
        doc.exitPointerLock = request;
        throw new Error('simulated refused release');
      };
      lock();
      const refused = unlocks;
      pause('Escape');
      fire(250);
      assert.equal(unlocks, refused + 1, 'recover after one thrown browser request');
      unlock();
      fire(150);
      expectSingleEscape();
      for (const result of ['released', 'relocked', 'foreign', 'hidden', 'late']) {
        fire(1000);
        lock();
        pause('menu');
        const after = unlocks;
        if (result === 'released' || result === 'relocked') unlock();
        if (result === 'relocked') lock();
        if (result === 'foreign') doc.pointerLockElement = {};
        if (result === 'hidden') doc.visibilityState = 'hidden';
        fire(result === 'late' ? 1200 : 250);
        assert.equal(unlocks, after, 'do not retry after ' + result);
        doc.visibilityState = 'visible';
        expectSingleEscape();
        if (result !== 'released') unlock();
        fire(1000);
        if (result === 'late') expectSingleEscape();
        else expect();
      }
      lock();
      const free = unlocks;
      toggle.dispatch('click');
      fire(500);
      assert.equal(unlocks, free + 1, 'Free mouse is not a pause intent');
      unlock();
      expect();
      toggle.dispatch('click');
      lock();
      pause('Escape');
      const beforeCrash = unlocks;
      nativeOptions.onAbort('simulated abort during capture');
      fire(500);
      assert.equal(unlocks, beforeCrash, 'no retry after a stopped guest');
      expect(['Key', 27, 1]);
      return;
    }
    move(1, 2);
    move(28, 40);
    click(true);
    expect();
    await Promise.resolve();
    lock();
    menu({menu: 1});
    assert.equal(unlocks, 1);
    unlock();
    unlock();
    menu({menu: 1, crouch: 1});
    menu({crouch: 0.4});
    menu({});
    expect(['Key', 27, 1]);
    fire(150);
    expect(['Key', 27, 0]);
    click(true);
    lock();
    menu({crouch: 1});
    assert.equal(unlocks, 2);
    unlock();
    menu({crouch: 1});
    menu({});
    expect(['Key', 27, 1]);
    fire(150);
    expect(['Key', 27, 0]);
    await Promise.resolve();
    lock();
    canvas.dispatch('keydown', {code: 'ArrowUp'});
    canvas.dispatch('keydown', {code: 'Escape'});
    assert.equal(unlocks, 3);
    unlock();
    canvas.dispatch('keyup', {code: 'Escape'});
    // Driving keys release immediately on unlock, while Escape stays held 150 ms
    // so DOSBox does not drain keydown and keyup in the same GFX_Events poll.
    expect(['Key', 273, 1], ['Key', 27, 1], ['Key', 273, 0]);
    fire(149);
    expect();
    fire(1);
    expect(['Key', 27, 0]);
    lock();
    toggle.dispatch('click');
    assert.equal(unlocks, 4);
    unlock();
    expect();
    assert.equal(toggle.attrs['aria-checked'], 'true');
    move(31, 42);
    move(31.75, 42.5);
    move(32.25, 44.25);
    click(false);
    expect(['Mouse', 1, 2], ['Button', 0, 1], ['Button', 0, 0]);
    canvas.dispatch('mousedown', {button: 2});
    canvas.dispatch('pointerleave');
    canvas.dispatch('mouseup', {button: 2});
    move(300, 200);
    move(295, 201);
    expect(['Button', 1, 1], ['Button', 1, 0], ['Mouse', -5, 1]);
    move(100, 100, false);
    move(50, 50);
    canvas.dispatch('pointercancel');
    move(20, 10);
    expect();
    canvas.dispatch('mousedown', {button: 1});
    canvas.dispatch('blur');
    canvas.dispatch('mouseup', {button: 1});
    expect(['Button', 2, 1], ['Button', 2, 0]);
    lock();
    assert.equal(unlocks, 5, 'release a late pointer lock while in free mode');
    unlock();
    expect();
    doc.pointerLockElement = {};
    menu({menu: 1});
    menu({});
    move(0, 0);
    move(1, 1);
    assert.equal(unlocks, 5, 'must leave foreign locks alone');
    expect(['Key', 27, 1], ['Key', 27, 0]);
    doc.pointerLockElement = null;
    toggle.dispatch('click');
    assert.equal(toggle.attrs['aria-checked'], 'false');
    move(48, 99);
    move(49, 99);
    click(true);
    lock();
    hooks.onPointerMove({captured: true, movementX: 7, movementY: 2}, {});
    expect(['Mouse', 7, 2]);
    const surface = (width, height, nativeHeight = height) => {
      canvas.width = width;
      canvas.height = height;
      engine._DOSBox_WasmCanvasWidth = () => width;
      engine._DOSBox_WasmCanvasHeight = () => nativeHeight;
      resize?.();
    };
    const settle = () => {
      now += 200;
      for (const fn of [...timers.keys()]) if (timers.delete(fn)) fn();
    };
    now += 2000; // beyond the last manual Escape suppression window
    surface(640, 480);
    settle();
    surface(640, 400);
    settle();
    surface(640, 480);
    surface(640, 400);
    settle();
    surface(640, 480, 400);
    settle();
    surface(640, 400);
    settle();
    surface(320, 200);
    settle();
    surface(640, 480);
    settle();
    assert.equal(unlocks, 5, 'ignore initial, transient, mismatched and unrelated surface modes');

    surface(640, 400);
    settle();
    canvas.dispatch('keydown', {code: 'ArrowUp'});
    canvas.dispatch('mousedown', {button: 2});
    surface(640, 480);
    assert.equal(unlocks, 5, 'wait for a stable return');
    settle();
    assert.equal(unlocks, 6, 'release an owned lock on return to the default menu surface');
    unlock();
    unlock();
    settle();
    expect(['Key', 273, 1], ['Button', 1, 1], ['Key', 273, 0], ['Button', 1, 0]);
    assert.equal(resize, undefined);
    assert.equal(toggle.attrs['aria-checked'], 'false');

    lock();
    surface(640, 400);
    settle();
    surface(640, 480);
    doc.pointerLockElement = {};
    settle();
    assert.equal(unlocks, 6, 'never unlock a different element');
    now += 2000;
    unlock();
    settle();
    expect(['Key', 27, 1], ['Key', 27, 0]);

    lock();
    surface(640, 400);
    settle();
    surface(640, 480);
    now += 2000;
    unlock();
    assert.equal(resize, undefined);
    settle();
    assert.equal(unlocks, 6, 'normal unlock cancels pending mode checks');
    expect(['Key', 27, 1], ['Key', 27, 0]);

    lock();
    surface(640, 400);
    settle();
    surface(640, 480);
    settle();
    assert.equal(unlocks, 7);
    now += 2000; // a browser which ignored exitPointerLock
    unlock();
    settle();
    expect(['Key', 27, 1], ['Key', 27, 0]);
    assert.equal(mode, 'menu', 'never claim native game state from pointer movements');
    manager.discard();
    return;
  }
  if (scenario === 'policy') {
    assert.equal(mode, 'menu', 'should successfully retry Play after policy fetch failure');
    assert.equal(calls.policy, 2);
    assert.equal(calls.main, 1);
    manager.discard();
    return;
  }
  if (setupFailures.includes(scenario)) {
    assert.equal(calls.main, 0, 'must never enter main after a failed setup');
    assert.equal(mounted, scenario === 'abortMount' ? 1 : 0, 'must not mount data on an aborted instance');
  }
  if (scenario === 'diagnosticTrap') {
    assert.equal(mode, 'menu');
    manager.markDirty();
    diagnostic();
    diagnostic();
    assert.equal(calls.pause, 1);
  }
  if (['key', 'pad', 'pointer'].includes(scenario)) {
    assert.equal(mode, 'menu');
    manager.markDirty();
    if (scenario === 'key') hooks.canvas.dispatch('keydown', {code: 'Enter'});
    if (scenario === 'pad') hooks.onControllerFrame({actions: {forward: 1}});
    if (scenario === 'pointer') {
      if (variant === 'nfs') {
        hooks.onInputCaptureChange(true);
        hooks.onPointerMove({captured: true, movementX: 4, movementY: 0}, {});
      } else hooks.onControllerFrame({actions: {jump: 1}});
    }
    assert.equal(calls.key, 1);
    assert.equal(calls.pause, 1);
    hooks.onControllerFrame({actions: {forward: 1}});
    assert.equal(calls.key, 1);
  }
  assert.equal(mode, 'crashed', 'fatal error must retain Reload');
  assert.equal(manager.status().attached, 0, 'remove autosave hooks after fatal errors');
  assert.equal(calls.sync, 0);
  assert.equal(buttons.size, 1);
  nativeOptions.onAbort('duplicate');
  await play();
  assert.equal(calls.main, setupFailures.includes(scenario) ? 0 : 1);
  const reload = [...buttons][0];
  reload.dispatch('click');
  reload.dispatch('click');
  assert.equal(calls.reload, 1);
};
(async () => {
  for (const scenario of process.argv[3] ? [process.argv[3]] : scenarios) {
    const variants = scenario === 'pointer' ? ['nfs', 'simcity2000'] :
        ['nfs', 'nfsUnlock'].includes(scenario) ? ['nfs'] :
                                              Object.keys(config.variants);
    for (const id of variants) await run(id, scenario);
    console.log(scenario, variants.length, 'passed');
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
