#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { GAMES, matchGame } = require('../server/classic-match');
const { execFileSync } = require('node:child_process');

const repo = path.resolve(__dirname, '..');
const frameworkDir = process.env.WASM_FRAMEWORK_DIR || path.resolve(repo, '../../wasm-game-framework');
const frameworkSource = fs.readFileSync(path.join(frameworkDir, 'dist/wasm-game-framework.js'), 'utf8');
const crispySource = process.env.IDTECH1_TEST_CRISPY_SOURCE || execFileSync(path.join(repo, 'scripts', 'fetch-crispy-source.sh'), {
  encoding: 'utf8'
}).trim();
const source = fs.readFileSync(process.env.IDTECH1_TEST_ADAPTER || path.join(repo, 'web/game-adapter.js'), 'utf8');
const config = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game-data.json'), 'utf8'));
const modernVariants = new Set(['doom', 'doom2', 'tnt', 'plutonia', 'heretic', 'hexen', 'chex']);
const browserVideoSource = fs.readFileSync(path.join(crispySource, 'src/i_video.c'), 'utf8');
const browserSeamSource = fs.readFileSync(path.join(crispySource, 'src/i_browser.c'), 'utf8');
const classicBuildSource = fs.readFileSync(path.join(repo, 'wasm/CMakeLists.txt'), 'utf8');
const dsdaPatch = fs.readFileSync(path.join(repo, 'patches/dsda-wasm.patch'), 'utf8');
const zandronumPatch = fs.readFileSync(path.join(repo, 'patches/zandronum-wasm.patch'), 'utf8');

assert.match(classicBuildSource, /-lidbfs\.js/,
  'classic Emscripten builds must expose IDBFS to framework persistence');
assert.match(dsdaPatch, /-lidbfs\.js/,
  'modern Emscripten builds must expose IDBFS to framework persistence');

assert.match(browserVideoSource, /emscripten_get_pointerlock_status/,
  'classic native input must observe framework-owned pointer lock');
assert.match(browserSeamSource, /I_BrowserSetInputCaptured/,
  'classic native input needs an explicit framework capture seam');
assert.match(browserSeamSource, /I_BrowserControllerKey[\s\S]*SDL_PushEvent/,
  'classic controller input must enter SDL native events');
assert.match(browserSeamSource, /I_BrowserControllerWheel[\s\S]*SDL_MOUSEWHEEL/,
  'classic controller weapon cycling must enter SDL native wheel events');
assert.match(dsdaPatch, /emscripten_get_pointerlock_status/,
  'modern native input must observe framework-owned pointer lock');
assert.match(dsdaPatch, /I_BrowserSetInputCaptured/,
  'modern native input needs an explicit framework capture seam');
assert.match(dsdaPatch, /I_BrowserControllerMouse[\s\S]*SDL_PushEvent/,
  'modern controller look must enter SDL native events');
assert.match(dsdaPatch, /I_BrowserControllerWheel[\s\S]*SDL_MOUSEWHEEL/,
  'modern controller weapon cycling must enter SDL native wheel events');
assert.match(dsdaPatch, /I_BrowserScreenWidth[\s\S]*SCREENWIDTH/,
  'modern native resize must expose the authoritative backbuffer width');
assert.match(dsdaPatch, /I_BrowserScreenHeight[\s\S]*SCREENHEIGHT/,
  'modern native resize must expose the authoritative backbuffer height');
assert.match(dsdaPatch, /SDL_RENDERER_ACCELERATED/,
  'modern software scenes must request accelerated SDL browser presentation');
assert.match(dsdaPatch, /I_BrowserAudioDeviceCount[\s\S]*browser_audio_device_count/,
  'modern audio must expose the active native mixer-device count');
assert.match(dsdaPatch, /I_BrowserAudioCallbackCount[\s\S]*browser_audio_callback_count/,
  'modern audio must expose native mixer callback progress');
assert.match(dsdaPatch, /static void M_InvokeCheat[\s\S]*func == \(void \(\*\)\(\)\)cheat_pw[\s\S]*func\(\);/,
  'modern cheats must dispatch zero-argument and integer handlers with exact WebAssembly signatures');
assert.match(dsdaPatch, /argbuf\[-cht->arg\] = '\\0';/,
  'modern parameterized cheats must receive a terminated argument buffer');
assert.match(dsdaPatch, /TryRunTics[\s\S]*event loop[\s\S]*outer browser frame/,
  'modern interpolation must yield each frame to the browser instead of blocking at 35 Hz');
assert.match(dsdaPatch, /#ifndef __EMSCRIPTEN__[\s\S]*is released under[\s\S]*ABSOLUTELY NO WARRANTY/,
  'modern browser startup must keep the native licensing banner out of the visible loading console');
assert.match(zandronumPatch, /emscripten_websocket_send_binary/,
  'Modernized multiplayer must send native Zandronum datagrams over its browser relay');
assert.match(zandronumPatch, /I_BrowserControllerKey[\s\S]*MessagePump/,
  'Modernized multiplayer keyboard input must enter Zandronum native SDL events');
assert.match(zandronumPatch, /I_BrowserControllerMouse[\s\S]*PostMouseMove/,
  'Modernized multiplayer mouse-look must enter Zandronum native SDL events');
assert.match(zandronumPatch, /SDL\.defaults\.discardOnLock = true/,
  'Zandronum must use the supported indexed SDL browser framebuffer path');
assert.match(zandronumPatch, /I_BrowserResizeViewport[\s\S]*NewWidth = g_BrowserWidth;[\s\S]*setmodeneeded = true;/,
  'queue Zandronum viewport requests for the native screen-change path');
assert.match(zandronumPatch, /I_BrowserScreenWidth[\s\S]*SCREENWIDTH[\s\S]*I_BrowserScreenHeight[\s\S]*SCREENHEIGHT/,
  'report the actual Zandronum backbuffer');
assert.match(zandronumPatch, /I_BrowserTargetFPS[\s\S]*vid_maxfps[\s\S]*emscripten_get_now[\s\S]*1000\.0 \/ fps/,
  'pace the browser main loop using the selected native ceiling');
assert.match(zandronumPatch, /CLIENT_GetConnectionState\(\) != CTS_ACTIVE \|\| !players\[consoleplayer\]\.mo/,
  'a pending Zandronum snapshot is not a controllable game');
assert.match(zandronumPatch, /__start_yreg[\s\S]*__stop_yreg/,
  'Zandronum must retain its static actor and MAPINFO registries in WebAssembly');
assert.match(source, /modernDeathmatch = modern && deathmatch[\s\S]*modernDeathmatch \? 'zandronum\.js'/,
  'Modernized Join Deathmatch must select Zandronum instead of the single-player DSDA engine');
assert.doesNotMatch(source, /createPersistentFs/,
  'the adapter must use framework-managed persistence');

async function exercise(variant, requestedProfile, options = {}) {
  let nativeState = 0;
  let waitingForLaunch = options.deathmatch && requestedProfile !== 'modernized' ? 1 : 0;
  let openMenuCalls = 0;
  const nativeResizes = [];
  const stateChanges = [];
  const displayChanges = [];
  const cursorChanges = [];
  const intervals = [];
  const animationFrames = new Map();
  let frameId = 0;
  const timeouts = new Map();
  const documentListeners = new Map();
  const windowListeners = new Map();
  let engineScript;
  const dispatchDocument = (type, event) => {
    for (const listener of documentListeners.get(type) || []) listener(event);
  };
  let shellState = 'launcher';
  let resumeAudioCalls = 0;
  let now = 1000;
  const captureSignals = [];
  let ownerDataPolicy = null;
  const lifecycle = [];
  const preparation = [];
  let releasePreparation;
  function delayPreparation(stage, late) {
    if (stage !== options.pendingStep) return;
    return new Promise(resolve => {
      releasePreparation = () => { late?.(); resolve(); };
    });
  }
  let loadSignal;
  const hidden = new EventTarget();
  const writes = [];
  let discarded = 0;
  function prepare(step) {
    preparation.push(step);
    if (options.prepareFailure === step) throw new Error('Synthetic failure at ' + step);
    if (options.prepareFailure === 'escape-' + step) dispatchDocument('keydown', { key: 'Escape' });
    if (options.prepareFailure === 'abort-' + step) abort('module unavailable');
  }
  const controllerKeys = [];
  const controllerButtons = [];
  const controllerMouse = [];
  const controllerWheels = [];
  let persistenceSaves = 0;
  let persistenceDirty = 0;
  let persistenceDestroyed = 0;
  let nativePaused = false;
  let nativeResumes = 0;
  const saves = [], recoveryControls = new Set(), crashes = [];
  const storage = options.restartGate?.storage || new Map();
  const key = 'idtech1:restart:' + (options.basePath || '/');
  const trusted = { isTrusted: true };
  const submits = [], silenced = [], cleared = [], loading = [];
  let reloads = 0;
  let nativeConfigSaves = 0;
  let nativeMenuVisible = !options.deathmatch;
  let menuTarget = 0, menuLaunches = 0, saveResult = 1;
  const logs = [];
  let abort, exit;
  let nativeWidth = 1280;
  let nativeHeight = 720;
  let nativeFrames = 1;
  let nativeTarget = options.targetFps || 120;
  const fpsChanges = [];
  const files = new Set();
  const fileData = new Map();

  const FS = {
    mkdirTree() {},
    writeFile(path, bytes) {
      files.add(path);
      fileData.set(path, typeof bytes === 'string' ? bytes : new TextDecoder().decode(bytes));
    },
    readFile(path) {
      if (!files.has(path)) throw new Error('missing');
      return fileData.get(path) || '';
    },
    stat(path) { if (!files.has(path)) throw new Error('missing'); return {}; },
    mkdir() {},
    rename() {},
    truncate() {},
    unlink(path) { if (path.endsWith('/missing')) throw new Error('missing'); },
    write(_stream, _buffer, _offset, length) { return length; }
  };
  const engine = {
    FS,
    callMain(args) {
      lifecycle.push(['main', Array.from(args)]);
      if (options.recovery === 'exitStart') exit(0);
      if (options.failMain) throw new Error('Native start failed');
      if (options.recovery === 'trapStart') throw new WebAssembly.RuntimeError('fatal startup trap');
      if (options.recovery === 'fatalStart') {
        abort('fatal start');
        throw new Error('native abort');
      }
      if (options.recovery === 'rejection') return Promise.reject(new Error('fatal rejection'));
    },
    pauseMainLoop() {
      if (options.recovery === 'throwingPause') throw new Error('no active loop');
      nativePaused = true;
    },
    resumeMainLoop() { nativeResumes++; nativePaused = false; },
    _I_BrowserRuntimeState: () => nativeState,
    _I_BrowserWaitingLaunch: () => waitingForLaunch,
    _I_BrowserOpenMenu() { openMenuCalls += 1; nativeState = 0; },
    _I_BrowserSaveDefaults() { nativeConfigSaves++; return requestedProfile === 'modernized' ? saveResult : undefined; },
    _I_BrowserResizeViewport(width, height) {
      nativeResizes.push([width, height]);
      nativeWidth = width;
      nativeHeight = height;
    },
    _I_BrowserScreenWidth: () => nativeWidth,
    _I_BrowserScreenHeight: () => nativeHeight,
    _I_BrowserSetInputCaptured(value) { captureSignals.push(value); },
    _I_BrowserControllerKey(code, pressed) { controllerKeys.push([code, pressed]); },
    _I_BrowserControllerButton(button, pressed) { controllerButtons.push([button, pressed]); },
    _I_BrowserControllerMouse(dx, dy) { controllerMouse.push([dx, dy]); },
    _I_BrowserControllerWheel(y) { controllerWheels.push(y); },
    _I_BrowserFrameCount: () => nativeFrames,
    _I_BrowserTargetFPS: () => nativeTarget,
    _I_BrowserSetTargetFPS(value) { nativeTarget = value; fpsChanges.push(value); },
    _I_BrowserAudioDeviceCount: () => 1,
    _I_BrowserAudioCallbackCount: () => 42,
    _I_BrowserPlayerX: () => 2,
    _I_BrowserPlayerY: () => 3,
    _I_BrowserPlayerAngle: () => 4,
    _I_BrowserViewPitch: () => 5,
    _I_BrowserAttackDown: () => 1
  };
  if (requestedProfile === 'modernized') {
    engine._I_BrowserMenuActive = () => Number(nativeState === 0 && nativeMenuVisible);
    engine._I_BrowserMenuCaptureTarget = (x, y) => {
      assert.equal(x, 41);
      assert.equal(y, 16);
      return menuTarget;
    };
    if (!options.deathmatch) engine._I_BrowserMenuLaunchCount = () => menuLaunches;
  }
  if (options.recovery && !(options.deathmatch && requestedProfile === 'modernized')) {
    // RC6 exposes a Crispy queue stop or DSDA ScriptProcessor on Module.SDL2.
    // Zandronum uses a private SDL1 object with no such interface.
    engine.SDL2 = {
      audioContext: { async close() { silenced.push('closed'); } },
      audio: requestedProfile === 'modernized' ? {
        scriptProcessorNode: { onaudioprocess() {}, disconnect() { silenced.push('disconnected'); } },
        silenceTimer: 927
      } : { stopOutput() { silenced.push('stopped'); } }
    };
  }
  const canvas = { id: 'game-canvas', addEventListener() {}, focus() {} };
  const elements = {
    canvas,
    console: { before(button) { recoveryControls.add(button); } },
    loadingStatus: { setAttribute() {} },
    graphicsProfile: { value: requestedProfile },
    fpsRow: { hidden: false },
    dynamicRow: { hidden: false },
    description: { textContent: '', hidden: true }
  };
  let deathmatchButton, pendingLaunch;
  const joinEvent = { type: 'click', isTrusted: !options.untrusted };
  const wakeRequests = [];
  if (options.deathmatch) {
    elements.form = {
      requestSubmit() {
        assert.equal(adapter.readCaptureIntent(), joinEvent.isTrusted,
          'Join must preserve its target before the shell shows its loading overlay');
        pendingLaunch = adapter.start(context);
      }
    };
    elements.play = { addEventListener() {}, insertAdjacentElement(_position, button) { deathmatchButton = button; } };
  }
  if (options.restartGate) {
    elements.launcher = { hidden: false };
    elements.play = { disabled: true, hidden: true, addEventListener() {}, insertAdjacentElement() {} };
    elements.form = { requestSubmit(button) {
      assert.equal(button, elements.play);
      submits.push(true);
      pendingLaunch = adapter.start(context);
    } };
  }
  const sandbox = {
    WasmGameFramework: { publicUrl: target => (options.basePath || '/') + String(target).replace(/^\//, '') },
    URL,
    URLSearchParams,
    AbortController,
    WebAssembly,
    TextEncoder,
    console: options.prepareFailure || options.hideDuringWake || options.pendingStep ? { ...console, error() {} } : console,
    location: { search: options.narrow ? '?renderScale=0.5' : '', href: 'http://localhost/',
      reload() {
        if (options.recovery === 'reloadBlocked') throw new Error('navigation denied');
        reloads++;
      } },
    queueMicrotask,
    performance: { now: () => now,
      getEntriesByType: kind => kind === 'navigation' ? [{type: options.restartGate?.type || 'reload'}] : [] },
    fetch: async (target, init) => {
      assert.ok(String(target).startsWith(options.basePath || '/'), `network fetch must remain inside its game prefix: ${target}`);
      target = '/' + String(target).slice((options.basePath || '/').length);
      if (String(target) === '/wake') {
        preparation.push('wake');
        assert.equal(init.method, 'POST', 'every deathmatch selection must send metadata');
        const metadata = JSON.parse(init.body);
        wakeRequests.push(metadata);
        if (options.hideDuringWake) {
          assert.equal(context.persistence.status().attached, 1);
          adapter.resize({ requestedWidth: 1600, requestedHeight: 1200 });
          adapter.contextLost({}, context);
          assert.equal(nativeResizes.length, 0, 'never enter a renderer before main');
          assert.equal(nativePaused, false);
          hidden.dispatchEvent(new Event('pagehide'));
          await new Promise(resolve => setImmediate(resolve));
          assert.deepEqual(writes, [], 'an idle client must not write a stale IDBFS snapshot during selection');
        }
        if (options.stalledWake) {
          const wait = () => new Promise((resolve, reject) => {
            assert.ok(init.signal instanceof AbortSignal);
            init.signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true });
            if (options.stalledWake === 'escape') dispatchDocument('keydown', { key: 'Escape' });
            else if (options.stalledWake === 'abort') abort('room unavailable');
            else timeouts.get(45000)();
          });
          if (options.stalledWake === 'body') return { ok: true, json: wait };
          return wait();
        }
        return { ok: !options.wakeError, status: options.wakeError ? 409 : 200,
          json: async () => options.wakeError ? { error: 'Deathmatch is busy' } : {
            state: 'running', variant: options.wrongVariant ? 'wrong-game' : variant,
            map: options.badMap ? options.map : options.map ?? GAMES[variant].maps[0],
            mode: requestedProfile === 'modernized' ? 'modernized' : 'classic',
            wsPath: `/ws/${requestedProfile === 'modernized' ? 'zandronum' : 'classic'}?match=test-session`,
            connect: requestedProfile === 'modernized' ? '127.0.0.1:10666' : '1', peers: 0
          }
        };
      }
      if (String(target) === '/wasm-game-data.json') {
        return { ok: true, json: async () => dataManifest };
      }
      if (options.prepareFailure === 'escape-support') {
        assert.equal(init.signal, loadSignal);
        prepare('support');
        init.signal.throwIfAborted();
      }
      return { ok: true, arrayBuffer: async () => new ArrayBuffer(8) };
    },
    document: {
      documentElement: { dataset: {} },
      head: {
        appendChild(script) {
          assert.ok(script.src.startsWith(options.basePath || '/'), 'engine scripts must retain the game prefix');
          engineScript = new URL(script.src, sandbox.location.href).href;
          const factory = async config => {
            abort = config.onAbort;
            exit = config.onExit;
            prepare('factory');
            if (options.pendingStep === 'factory') await delayPreparation('factory', () => {
              config.setStatus('late factory');
              config.onAbort('cancelled module');
            });
            return engine;
          };
          if (script.src.includes('dsda-doom')) sandbox.createDsdaDoom = factory;
          else if (script.src.includes('zandronum')) sandbox.createZandronum = factory;
          else if (script.src.includes('heretic')) sandbox.createCrispyHeretic = factory;
          else if (script.src.includes('hexen')) sandbox.createCrispyHexen = factory;
          else sandbox.createCrispyDoom = factory;
          if (options.pendingStep === 'script') {
            releasePreparation = () => script.onload?.();
          } else script.onload();
        }
      },
      createElement: () => ({
        addEventListener(type, callback) { this[type] = callback; },
        remove() { recoveryControls.delete(this); }
      }),
      addEventListener(type, listener) {
        if (!documentListeners.has(type)) documentListeners.set(type, []);
        documentListeners.get(type).push(listener);
      }
    },
    window: {
      sessionStorage: {
        setItem(name, value) {
          if (options.recovery === 'storageBlocked') throw new Error('quota denied');
          storage.set(name, value);
        },
        getItem(name) { return storage.get(name) || null; },
        removeItem(name) { storage.delete(name); }
      },
      innerWidth: 1280, innerHeight: 720,
      visualViewport: options.narrow ? { width: 360, height: 300 } : { width: 1280, height: 720 },
      addEventListener(type, callback) { windowListeners.set(type, callback); },
      setInterval(callback) { intervals.push(callback); return intervals.length; },
      clearInterval(id) { cleared.push(id); },
      clearTimeout(id) { timeouts.delete(id); },
      setTimeout(callback, ms) { timeouts.set(ms, callback); return ms; }
    }
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(source, sandbox, { filename: 'web/game-adapter.js' });
  const adapter = sandbox.WasmGameAdapter;
  const framework = {
    document: sandbox.document,
    setTimeout: () => 1, clearTimeout() {},
    requestAnimationFrame(callback) { animationFrames.set(++frameId, callback); return frameId; },
    cancelAnimationFrame(id) { animationFrames.delete(id); }
  };
  if (options.adaptive || options.recovery || options.hideDuringWake || options.pendingStep) vm.runInNewContext(frameworkSource, framework);
  const context = {
    variant,
    config: config.variants[variant],
    elements,
    preferences: { values: () => ({ qualityProfile: requestedProfile, targetFps: options.targetFps || 120,
      dynamicQuality: Boolean(options.adaptive),
      playerName: '  -Demo "Ted";\n  96  ' }) },
    framework: {
      createQualityController: framework.WasmGameFramework?.createQualityController,
      requireCapabilities: () => ({ supported: true, missing: [] }),
      createOwnerDataSet: policy => { ownerDataPolicy = policy; return policy; },
      mountOwnerFiles: async (_module, _data, config) => {
        prepare('mount');
        return delayPreparation('mount', () => config.onProgress({ copied: 3, total: 5 }));
      }
    },
    dataClient: {
      load: async (policy, settings) => {
        loadSignal = settings.signal;
        prepare('data');
        if (options.pendingStep === 'data') await delayPreparation('data',
          () => settings.onProgress({ phase: 'cached' }));
        if (options.prepareFailure === 'escape-data') loadSignal.throwIfAborted();
        return { entries: policy.files.map(file => ({ cached: true, file: new Blob([]), policy })) };
      }
    },
    persistence: {
      root: `/persistent/idtech1/${variant}`,
      async destroy() { persistenceDestroyed += 1; },
      discard() { discarded += 1; },
      async attach(targetFs, options) {
        assert.equal(targetFs, FS);
        assert.equal(options.root, this.root);
        lifecycle.push(['restore', options.root]);
        prepare('restore');
        return {
          root: options.root,
          markDirty() { persistenceDirty += 1; },
          async save() { persistenceSaves += 1; return true; }
        };
      }
    },
    shell: {
      engineState: () => shellState,
      inputCaptured: () => Boolean(options.deathmatch && !options.untrusted),
      setDisplay(display) { displayChanges.push(display); },
      setMenuCursor(mode) { cursorChanges.push(mode); },
      async resumeAudio() {
        resumeAudioCalls += 1;
        if (resumeAudioCalls === 1 && options.pendingStep === 'audio') return delayPreparation('audio');
        if (resumeAudioCalls === 2 && options.recovery === 'audioAfterMain') throw new Error('fatal audio setup');
        if (options.recovery === 'starting' && resumeAudioCalls === 2) adapter.contextLost({}, context);
      },
      resize() {
        if (options.recovery === 'resizeAfterMain') throw new Error('fatal resize setup');
        if (options.adaptive) adapter.resize({ requestedWidth: 1280, requestedHeight: 720 });
      }
    },
    setStatus() {}, setLoading(...args) { loading.push(args); }, log(value) { logs.push(value); },
    setEngineState(state, options) {
      shellState = state;
      if (state === 'crashed') {
        crashes.push(options?.message);
        context.persistence.discard?.(); // bootstrap drops all mounts as soon as "crashed" is published
      }
      stateChanges.push({ state, capture: options?.capture === true, event: options?.event });
    },
    showLoading() { shellState = 'loading'; },
    showRuntime(state) { shellState = state; }
  };

  if (options.recovery) {
    // Use the actual framework's persistence queues. The fake FS exposes each
    // asynchronous IDBFS commit to the test so no disk or browser is required.
    if (options.recovery === 'noPause') delete engine.pauseMainLoop;
    FS.filesystems = { IDBFS: {} };
    FS.mount = () => {};
    FS.syncfs = (populate, done) => populate ? done() : saves.push(done);
    context.persistence = framework.WasmGameFramework.createPersistenceManager({
      root: context.persistence.root, intervalMs: 0, requestDurability: false
    });
  }
  if (options.hideDuringWake || options.pendingStep) {
    FS.filesystems = { IDBFS: {} };
    FS.mount = () => {};
    FS.syncfs = function (populate, done) {
      assert.equal(this, FS, 'IDBFS sync retains its native receiver');
      if (populate && options.pendingStep === 'restore') {
        releasePreparation = () => done();
        return;
      }
      if (!populate) writes.push(lifecycle.some(([step]) => step === 'main'));
      done();
    };
    context.persistence = framework.WasmGameFramework.createPersistenceManager({
      root: context.persistence.root, intervalMs: 0, debounceMs: 5000, requestDurability: false, pageTarget: hidden
    });
  }
  await adapter.init(context);
  assert.equal(canvas.id, 'canvas', `${variant} binds the framework canvas to SDL2's native selector`);
  if (options.restartGate) {
    const gate = options.restartGate;
    assert.equal(storage.has(key), false, 'consume the request before touching launcher controls');
    assert.equal(submits.length, 0, 'no launch before data readiness');
    const slot = '/persistent/idtech1/' + variant + '/existing-slot';
    FS.writeFile(slot, 'untouched');
    windowListeners.get('wasm-game-framework-data-status')?.({ detail: { ready: !gate.noData } });
    assert.equal(submits.length, 0, 'wait for the bootstrap continuation');
    elements.play.disabled = Boolean(gate.disabled);
    elements.play.hidden = Boolean(gate.hiddenPlay);
    elements.launcher.hidden = Boolean(gate.hiddenLauncher);
    sandbox.document.hidden = Boolean(gate.background);
    if (gate.wrongState) shellState = 'gameplay';
    timeouts.get(0)?.();
    assert.equal(submits.length, Number(Boolean(gate.allow)));
    if (gate.allow) {
      await pendingLaunch;
      assert.deepEqual(lifecycle.map(([step]) => step), ['restore','main']);
      const args = lifecycle[1][1];
      assert.equal(args.some(x => ['-connect','-wss','-loadgame','-savegame'].includes(x)), false);
      assert.equal(engineScript.endsWith(requestedProfile === 'modernized' ? '/dsda-doom.js'
        : ['heretic','hexen'].includes(variant) ? '/crispy-' + variant + '.js' : '/crispy-doom.js'), true);
      assert.equal(adapter.readEngineState(), 'menu');
    } else assert.equal(lifecycle.length, 0);
    assert.equal(wakeRequests.length, 0);
    assert.equal(reloads, 0, 'never enter a reload loop');
    assert.equal(fileData.get(slot), 'untouched');
    return;
  }
  if (options.classicConfig) {
    const configPath = `/persistent/idtech1/${variant}/default.cfg`;
    files.add(configPath);
    fileData.set(configPath, options.classicConfig);
    if (options.classicBackup) {
      files.add(`${configPath}.pre-scancode-fix`);
      fileData.set(`${configPath}.pre-scancode-fix`, options.classicBackup);
    }
  }
  const extraPath = `/persistent/idtech1/${variant}/crispy.cfg`;
  FS.writeFile(extraPath, 'key_map_toggle 15\nsnd_channels 24\ncrispy_hires 42\nplayer_name "Previous"\n');
  if (requestedProfile === 'modernized') {
    const configPath = `/persistent/idtech1/${variant}/dsda-doom.cfg`;
    files.add(configPath);
    fileData.set(configPath, [
      'videomode                  "OpenGL"',
      'screen_resolution          "640x480"',
      'custom_resolution          "640x480"',
      `mouse_sensitivity_horiz   ${options.migrated ? 42 : 3}`,
      'palette_onbonus            1',
      `input_forward              ${options.migrated ? 120 : 273} -1 -1`,
      'input_fire                   0 0 -1',
      'user_setting               7',
      ''
    ].join('\n'));
    if (options.migrated) {
      const versionPath = `${configPath}.wasm-profile-version`;
      files.add(versionPath);
      fileData.set(versionPath, '2\n');
    }
  }
  if (options.deathmatch) {
    deathmatchButton.click(joinEvent);
    if (joinEvent.isTrusted) {
      assert.deepEqual(stateChanges.at(-1), { state: 'loading', capture: true, event: joinEvent },
        'trusted Join requests capture before the first await');
      if (options.stalledDownload) {
        timeouts.get(45000)();
        assert.equal(adapter.readCaptureIntent(), false);
        assert.equal(stateChanges.at(-1).capture, false, 'slow downloads release early capture');
      }
    } else {
      assert.equal(stateChanges.some(change => change.capture), false);
    }
  } else {
    pendingLaunch = adapter.start(context);
  }
  if (options.pendingStep) {
    const tick = () => new Promise(resolve => setImmediate(resolve));
    await tick();
    assert.equal(typeof releasePreparation, 'function', 'stalled at ' + options.pendingStep);
    dispatchDocument('keydown', { key: 'Escape' });
    await Promise.race([assert.rejects(pendingLaunch, /cancelled/), tick().then(() => {
      throw new Error('Escape left Join waiting on ' + options.pendingStep);
    })]);
    assert.equal(shellState, 'launcher');
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(timeouts.size, 0);
    assert.equal(context.persistence.status().attached, 0);
    assert.equal(wakeRequests.length, 0);
    assert.deepEqual(lifecycle, []);
    assert.deepEqual(writes, []);
    options.pendingStep = null;
    deathmatchButton.click(joinEvent);
    await pendingLaunch;
    const before = loading.length;
    releasePreparation();
    await tick();
    assert.equal(loading.length, before, 'an abandoned task cannot overwrite status on the new client');
    assert.equal(adapter.readEngineState(), 'loading');
    assert.equal(context.persistence.status().attached, 1, 'late IDBFS completion cannot add another mount');
    assert.equal(wakeRequests.length, 1);
    assert.equal(lifecycle.filter(([action]) => action === 'main').length, 1);
    assert.equal(nativePaused, false);
    hidden.dispatchEvent(new Event('pagehide'));
    await tick();
    assert.deepEqual(writes, [true], 'only the replacement mount can save on pagehide');
    context.persistence.discard();
    return;
  }
  if (options.hideDuringWake) {
    if (options.wakeError) {
      await assert.rejects(pendingLaunch, /Deathmatch is busy/);
      assert.equal(context.persistence.status().attached, 0);
      assert.equal(lifecycle.length, 0);
      hidden.dispatchEvent(new Event('pagehide'));
      await new Promise(resolve => setImmediate(resolve));
      assert.deepEqual(writes, []);
      options.wakeError = false;
      deathmatchButton.click(joinEvent);
    }
    await pendingLaunch;
    assert.equal(context.persistence.status().attached, 1);
    assert.deepEqual(writes, []);
    hidden.dispatchEvent(new Event('pagehide'));
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(writes, [true], 'restore pagehide writes once the native client starts');
    context.persistence.discard();
    return;
  }
  function noClient(expectedDiscards = 1) {
    assert.equal(lifecycle.some(([step]) => step === 'main'), false);
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(shellState, 'launcher');
    assert.equal(timeouts.size, 0);
    assert.equal(discarded, expectedDiscards, 'detach restored state before retry');
    assert.equal(persistenceDestroyed, 0, 'never flush a client which did not reach main');
    assert.equal(persistenceDirty + persistenceSaves, 0);
    assert.equal(nativePaused, false, 'no native loop to pause during preparation');
    assert.match(fileData.get(extraPath), /player_name "Previous"/, 'no changes to preferences');
  }
  if (options.prepareFailure) {
    const step = options.prepareFailure;
    const expected = step.startsWith('abort-') ? /ABORT: module unavailable/ :
      step.startsWith('escape-') ? /cancelled/ : /Synthetic failure at/;
    await assert.rejects(pendingLaunch, expected);
    assert.equal(wakeRequests.length, 0, 'unready clients must not start a match');
    if (step.startsWith('escape-') || step.startsWith('abort-')) assert.equal(loadSignal.aborted, true);
    assert.equal(preparation.at(-1), step.replace(/^(escape|abort)-/, ''), 'stop at the failed preparation step');
    noClient(step.endsWith('-restore') ? 1 : 0);
    options.prepareFailure = null;
    preparation.length = 0;
    deathmatchButton.click(joinEvent);
    await pendingLaunch;
    assert.deepEqual(preparation, ['data', 'factory', 'mount', 'restore', 'wake']);
    assert.equal(wakeRequests.length, 1);
    assert.equal(lifecycle.filter(([action]) => action === 'main').length, 1);
    assert.equal(timeouts.size, 0);
    return;
  }
  if (options.wakeError || options.wrongVariant || options.badMap) {
    await assert.rejects(pendingLaunch, options.wakeError ? /Deathmatch is busy/ : /did not select/);
    assert.deepEqual(preparation, ['data', 'factory', 'mount', 'restore', 'wake']);
    noClient();
    return;
  }
  if (options.stalledWake) {
    const expected = options.stalledWake === 'abort' ? /ABORT: room unavailable/ :
      options.stalledWake === 'escape' ? /cancelled/ : /did not respond/;
    await assert.rejects(pendingLaunch, expected);
    assert.deepEqual(preparation, ['data', 'factory', 'mount', 'restore', 'wake']);
    noClient();
    options.stalledWake = false;
    deathmatchButton.click(joinEvent);
    await pendingLaunch;
    assert.equal(wakeRequests.length, 2, 'a failed wake must allow a fresh request');
    assert.equal(lifecycle.filter(([action]) => action === 'main').length, 1);
    assert.equal(timeouts.size, 0);
    return;
  }
  if (options.failMain) {
    await assert.rejects(pendingLaunch, /Native start failed/);
    assert.equal(nativePaused, true);
    assert.equal(persistenceDestroyed, 1);
    assert.equal(shellState, 'launcher');
    const oldAbort = abort, oldExit = exit;
    options.failMain = false;
    await adapter.start(context);
    oldExit(0);
    oldAbort('late error from the abandoned module');
    assert.equal(adapter.readEngineState(), 'menu');
    assert.equal(intervals.length, 1);
    return;
  }
  if (options.recovery) {
    // A deadlocked launch otherwise leaves only unresolved promises and Node
    // would exit successfully without ever reaching the assertions below.
    await Promise.race([pendingLaunch, new Promise((_, reject) => setImmediate(() =>
      reject(new Error('startup deadlocked awaiting IDBFS teardown'))))]);
  } else await pendingLaunch;
  if (options.recovery) {
    const tick = () => new Promise(resolve => setImmediate(resolve));
    if (options.recovery.startsWith('exit')) {
      const mode = options.recovery;
      const button = text => Array.from(recoveryControls).find(b => b.textContent === text);
      const filename = context.persistence.root + '/existing-slot';
      FS.writeFile(filename, 'unchanged');
      storage.set(key, 'must not survive a normal quit');
      if (mode === 'exitStart') {
        assert.equal(intervals.length, 0);
      } else {
        nativeState = 1;
        intervals.at(-1)();
        await tick();
        if (saves.length) { saves.shift()(); await tick(); }
        if (mode === 'exitInFlight') void context.persistence.save();
        FS.write({ path: context.persistence.root + '/preferences' }, new Uint8Array([1]), 0, 1);
        exit(mode === 'exitError' ? 7 : 0);
      }
      const d = sandbox.document.documentElement.dataset;
      assert.equal(d.doomExitStatus, mode === 'exitError' ? '7' : '0');
      assert.equal(d.doomRuntime, mode === 'exitError' ? 'recovering' : 'exiting');
      assert.equal(adapter.readCaptureIntent(), false);
      assert.equal(adapter.readEngineState(), 'loading');
      assert.equal(shellState, 'loading');
      assert.equal(nativePaused, true);
      assert.equal(animationFrames.size, 0);
      assert.equal(reloads, 0);
      if (engine.SDL2) assert.ok(silenced.includes('closed'));
      exit(8);
      abort('late');
      adapter.contextLost({}, context);
      adapter.contextRestored({}, context);
      intervals.at(-1)?.();
      await tick();
      assert.equal(context.persistence.status().attached, 1);
      assert.equal(saves.length, 1, 'one queued sync');
      assert.equal(crashes.length, 0);
      assert.equal(d.doomExitStatus, mode === 'exitError' ? '7' : '0');
      if (mode === 'exitInFlight' || mode === 'exitWrite') {
        if (mode === 'exitWrite') FS.rename('/tmp/config', context.persistence.root + '/preferences');
        saves.shift()();
        await tick();
        assert.equal(saves.length, 1, 'pending snapshot must be followed by final copy');
        assert.equal(reloads, 0);
      }
      if (mode === 'exitRetry' || mode === 'exitSkip') {
        saves.shift()(new Error('quota'));
        await tick();
        assert.equal(context.persistence.status().attached, 1);
        assert.equal(reloads, 0);
        assert.ok(button('Retry save'));
        const skip = button('Continue without saving');
        skip.click({isTrusted:false});
        assert.equal(reloads, 0);
        if (mode === 'exitSkip') skip.click(trusted);
        else {
          const retry = button('Retry save');
          retry.click();
          retry.click();
          await tick();
          assert.equal(saves.length, 1);
        }
      }
      if (mode === 'exitSlow') {
        timeouts.get(10000)();
        assert.equal(reloads, 0, 'no timeout-based auto skip');
        button('Continue without saving').click(trusted);
        assert.equal(reloads, 1);
      }
      if (mode === 'exitBlocked') options.recovery = 'reloadBlocked';
      if (mode !== 'exitSkip') saves.shift()();
      await tick();
      if (mode === 'exitError') {
        assert.equal(reloads, 0);
        assert.equal(crashes.length, 1);
        assert.match(crashes[0], /status 7/);
        assert.equal(shellState, 'crashed');
        return;
      }
      if (mode === 'exitBlocked') {
        assert.equal(context.persistence.status().attached, 1);
        const retry = button('Return to launcher');
        retry.click({isTrusted:false});
        assert.equal(reloads, 0);
        options.recovery = 'exitBlocked';
        retry.click(trusted);
        retry.click(trusted);
      }
      assert.equal(context.persistence.status().attached, 0);
      assert.equal(storage.has(key), false, 'no auto-restart marker');
      assert.equal(reloads, 1);
      assert.equal(crashes.length, 0);
      assert.equal(nativeResumes, 0);
      assert.equal(d.doomRuntime, 'exited');
      assert.equal(saves.length, 0);
      assert.equal(fileData.get(filename), 'unchanged');
      assert.equal(recoveryControls.size, 0);
      assert.equal(shellState, 'loading', 'no stale gameplay state while navigating');
      if (mode === 'exitCancelled') {
        timeouts.get(2500)();
        assert.equal(reloads, 1, 'never auto-reload repeatedly');
        const retry = button('Return to launcher');
        retry.click({isTrusted:false});
        assert.equal(reloads, 1);
        retry.click(trusted);
        assert.equal(reloads, 2);
      }
      await assert.rejects(adapter.start(context), /reload/);
      return;
    }
    if (['starting', 'fatalStart', 'rejection', 'trapStart', 'audioAfterMain', 'resizeAfterMain'].includes(options.recovery)) {
      assert.equal(intervals.length, 0, 'failed startup must never reach ready');
    } else if (options.recovery === 'menu') {
      waitingForLaunch = 0;
      nativeMenuVisible = true;
      now += 32000;
      intervals.at(-1)();
      adapter.contextLost({}, context);
      assert.equal(nativeConfigSaves, 1, 'include native menu settings in the single recovery flush');
    } else {
      nativeState = 1;
      intervals.at(-1)();
      await tick();
      if (saves.length) { saves.shift()(); await tick(); } // menu exit preference flush
      if (options.recovery === 'inFlight') void context.persistence.save();
      FS.write({ path: context.persistence.root + '/slot' }, new Uint8Array([1]), 0, 1);
      if (options.recovery === 'abort') abort('fatal callback');
      else if (['trapEvent', 'trapRejection'].includes(options.recovery)) {
        windowListeners.get('error')({ filename: engineScript, error: new Error('unrelated') });
        windowListeners.get('unhandledrejection')({ reason: new WebAssembly.RuntimeError('other module') });
        assert.equal(nativePaused, false, 'unrelated page errors do not stop this module');
        const error = new WebAssembly.RuntimeError('fatal engine trap');
        if (options.recovery === 'trapEvent') windowListeners.get('error')({ filename: engineScript, error });
        else {
          error.stack += '\n    at callUserCallback (' + engineScript + ':1:94)';
          windowListeners.get('unhandledrejection')({ reason: error });
        }
      } else adapter.contextLost({}, context);
    }
    if (options.recovery === 'loss') {
      adapter.contextRestored?.({}, context);
      assert.equal(nativeResumes, 0, 'there is no native renderer reconstruction hook');
    }
    assert.equal(crashes.length, 0, 'bootstrap must not discard pending IDBFS operations');
    assert.equal(adapter.readCaptureIntent(), false);
    const fatal = ['abort', 'fatalStart', 'rejection', 'trapStart', 'audioAfterMain', 'resizeAfterMain', 'trapEvent', 'trapRejection'].includes(options.recovery);
    assert.equal(shellState, fatal ? 'loading' : 'paused');
    if (engine.SDL2) {
      if (requestedProfile === 'modernized') {
        assert.deepEqual(silenced, ['disconnected','closed']);
        assert.equal(engine.SDL2.audio.scriptProcessorNode.onaudioprocess, null);
        assert.ok(cleared.includes(927));
      } else assert.deepEqual(silenced, ['stopped','closed']);
    }
    if (!['noPause', 'throwingPause'].includes(options.recovery)) assert.equal(nativePaused, true);
    assert.equal(animationFrames.size, 0);
    const resizes = nativeResizes.length;
    adapter.contextLost({}, context);
    if (options.recovery !== 'lateRestore') adapter.contextRestored?.({}, context);
    adapter.resize({ requestedWidth: 800, requestedHeight: 600 });
    assert.equal(nativeResizes.length, resizes, 'no resize may reach the failed module');
    abort('late callback');
    intervals.at(-1)?.();
    await tick();
    assert.equal(saves.length, 1, 'one final save even with duplicate callbacks');
    assert.equal(crashes.length, 0);
    assert.equal(nativeResumes, 0);
    assert.equal(adapter.readEngineState(), fatal ? 'loading' : 'paused');
    const button = text => Array.from(recoveryControls).find(b => b.textContent === text);
    assert.equal(button('Restart engine'), undefined, 'never leave during a pending commit');
    let lostSave = false;
    if (options.recovery === 'inFlight') {
      saves.shift()();
      await tick();
      assert.equal(crashes.length, 0, 'wait for queued flush after an older save');
      assert.equal(saves.length, 1);
    } else if (options.recovery === 'lateWrite') {
      FS.write({ path: context.persistence.root + '/slot' }, new Uint8Array([2]), 0, 1);
      saves.shift()();
      await tick();
      assert.equal(crashes.length, 0, 'an intervening write requires a second sync');
      assert.equal(saves.length, 1);
    } else if (options.recovery === 'retry' || options.recovery === 'skip') {
      saves.shift()(new Error('quota exhausted'));
      await tick();
      assert.equal(crashes.length, 0, 'retain the dirty mount on failure');
      const retry = button('Retry save');
      assert.ok(retry);
      if (options.recovery === 'skip') {
        lostSave = true;
        button('Continue without saving').click();
        retry.click();
      } else {
        retry.click();
        retry.click();
        await tick();
        assert.equal(saves.length, 1);
      }
    } else if (options.recovery === 'stalled') {
      const watchdog = timeouts.get(10000);
      assert.ok(watchdog);
      watchdog();
      lostSave = true;
      button('Continue without saving').click();
    }
    if (saves.length) saves.shift()();
    await tick();
    if (!fatal && !lostSave) {
      assert.equal(crashes.length, 0, 'keep the adapter available for a later restoration');
      assert.equal(adapter.readEngineState(), 'paused');
      assert.equal(shellState, 'paused');
      assert.equal(storage.size, 0);
      assert.equal(reloads, 0);
      assert.equal(timeouts.size, 0);
      if (options.recovery === 'lateRestore') {
        assert.ok(button('Return to launcher'));
        assert.equal(button('Restart engine'), undefined);
        adapter.contextRestored({}, context);
      }
      const first = button('Restart engine');
      assert.equal(Boolean(first), !options.deathmatch);
      adapter.contextLost({}, context);
      first?.click(trusted);
      assert.equal(reloads, 0, 'a new loss cancels any stale restart control');
      assert.equal(button('Restart engine'), undefined);
      adapter.contextRestored({}, context);
      adapter.contextRestored({}, context);
      assert.equal(recoveryControls.size, options.deathmatch ? 1 : 2);
      const action = () => button(options.deathmatch ? 'Return to launcher' : 'Restart engine');
      action().click({isTrusted:false});
      assert.equal(reloads, 0);
      if (options.recovery === 'afterFlush') {
        FS.write({path:context.persistence.root + '/slot'}, new Uint8Array([3]), 0, 1);
        action().click(trusted);
        assert.equal(reloads, 0);
        assert.equal(storage.size, 0);
        assert.equal(recoveryControls.size, 0);
        await tick();
        assert.equal(saves.length, 1);
        saves.shift()();
        await tick();
      }
      const selected = action();
      selected.click(trusted);
      selected.click(trusted);
      if (options.recovery === 'reloadBlocked') {
        assert.equal(storage.size, 0, 'navigation failure cancels the marker');
        assert.equal(reloads, 0);
        assert.equal(context.persistence.status().attached, 1, 'keep storage available on failed reload');
        assert.ok(button('Return to launcher'));
        assert.equal(loading.at(-1)[0], 'Reload unavailable');
        return;
      }
      if (options.recovery === 'storageBlocked' && !options.deathmatch) {
        assert.equal(storage.size, 0);
        assert.equal(reloads, 0);
        assert.equal(loading.at(-1)[0], 'Restart unavailable');
        button('Return to launcher').click(trusted);
      }
      assert.equal(reloads, 1, 'double-clicks navigate once at most');
      assert.equal(context.persistence.status().attached, 0, 'the retiring document must not flush on pagehide');
      assert.equal(recoveryControls.size, 0);
      assert.equal(nativeResumes, 0);
      if (options.deathmatch || options.recovery === 'storageBlocked') {
        assert.equal(storage.size, 0, 'returning to the launcher must never auto-join');
        return;
      }
      const marker = JSON.parse(storage.get(key));
      assert.deepEqual(Object.keys(marker).sort(), ['mode','profile','time','variant']);
      assert.equal(marker.variant, variant);
      assert.equal(marker.mode, 'single');
      assert.equal(marker.profile, requestedProfile);
      if (options.recovery === 'loss') {
        const fresh = restartGate => exercise(variant,requestedProfile,{basePath:options.basePath,restartGate});
        const mutate = changes => new Map([[key,JSON.stringify({...marker,...changes})]]);
        await fresh({storage,allow:true});
        await fresh({storage});
        if (variant === 'doom') {
          for (const changes of [{type:'navigate'},{noData:true},{disabled:true},{hiddenPlay:true},
            {hiddenLauncher:true},{background:true},{wrongState:true}]) {
            await fresh({storage:mutate({}),...changes});
          }
          for (const changes of [{profile:'bad'},{variant:'chex'},{mode:'deathmatch'},
            {time:Date.now()-60000},{time:Date.now()+60000},{time:null}]) {
            await fresh({storage:mutate(changes)});
          }
          await fresh({storage:new Map([[key,'invalid']])});
          await fresh({storage:new Map([['another-prefix',JSON.stringify(marker)]])});
        }
      }
      await assert.rejects(adapter.start(context), /reload/);
      return;
    }
    assert.equal(crashes.length, 1, 'one handoff to the bootstrap reload button');
    assert.match(crashes[0], fatal ? /fatal/ : /graphics context/i);
    if (lostSave) assert.match(crashes[0], /may not have been saved/);
    assert.equal(recoveryControls.size, 0);
    assert.equal(timeouts.size, 0);
    assert.equal(adapter.readEngineState(), 'crashed');
    assert.equal(shellState, 'crashed');
    await assert.rejects(adapter.start(context), /reload/);
    return;
  }
  assert.equal(timeouts.size, 0, 'clear preflight watchdog after native startup');
  assert.equal(elements.dynamicRow.hidden, requestedProfile !== 'modernized');
  if (options.liveFps) {
    const change = targetFps => adapter.preferencesChanged({ ...context.preferences.values(), targetFps }, context);
    assert.deepEqual(fpsChanges, [], 'startup already supplied the selected ceiling');
    change(90); change(90); change(60); change(120);
    if (requestedProfile !== 'modernized') {
      assert.deepEqual(fpsChanges, [], 'Classic profiles use fixed pacing');
      return;
    }
    assert.deepEqual(fpsChanges, [90, 60, 120], 'live ceiling is independent of adaptive resolution');
    nativeTarget = 35;
    change(120);
    assert.equal(nativeTarget, 35, 'unrelated preferences preserve player native menu changes');
    change(90);
    assert.equal(nativeTarget, 90);
    const nativeSetter = engine._I_BrowserSetTargetFPS;
    delete engine._I_BrowserSetTargetFPS;
    change(120);
    assert.equal(nativeTarget, 90, 'legacy client ceiling remains in force');
    engine._I_BrowserSetTargetFPS = nativeSetter;
    adapter.contextLost({}, context);
    change(60);
    assert.equal(nativeTarget, 90, 'suspended modules must not receive settings');
    options.targetFps = 60;
    adapter.contextRestored?.({}, context);
    assert.equal(nativeTarget, 90, 'lost renderers cannot accept live updates');
    return;
  }
  if (options.adaptive) {
    if (requestedProfile !== 'modernized') {
      assert.equal(animationFrames.size, 0, 'fixed Classic presets have no quality sampling');
      assert.equal(nativeResizes.length, 0);
      return;
    }
    const sample = (frames, count = 1) => {
      for (let i = 0; i < count; ++i) {
        now += 1000;
        nativeFrames += frames;
        intervals.at(-1)();
        assert.equal(animationFrames.size, 1, 'one framework sample loop');
        const [id, callback] = animationFrames.entries().next().value;
        animationFrames.delete(id);
        callback(now);
      }
    };
    sample(0, 6);
    assert.deepEqual(nativeResizes, [[1280, 720]], 'menus and waiting for a snapshot do not reduce resolution');
    nativeState = 1;
    sample(15, 2);
    assert.deepEqual(nativeResizes.at(-1), [1120, 630], 'native frame deficit scales only the backbuffer');
    sample(120, 5);
    assert.deepEqual(nativeResizes.at(-1), [1280, 720], 'sustained capped delivery restores full size');
    nativeState = 2;
    sample(0, 5);
    nativeState = 1;
    sandbox.document.hidden = true;
    sample(0, 4);
    sandbox.document.hidden = false;
    sample(0);
    assert.deepEqual(nativeResizes.at(-1), [1280, 720], 'pause and background reset the native baseline');
    sample(0);
    assert.deepEqual(nativeResizes.at(-1), [1120, 630], 'stationary gameplay counter reports zero FPS');
    adapter.preferencesChanged({ ...context.preferences.values(), dynamicQuality: false }, context);
    assert.deepEqual(nativeResizes.at(-1), [1280, 720], 'disabling quality restores the initial scale');
    assert.equal(animationFrames.size, 0);
    adapter.preferencesChanged({ ...context.preferences.values(), targetFps: 60 }, context);
    assert.deepEqual(fpsChanges, [60], 'adaptive and native ceilings update together');
    sample(60, 4);
    assert.deepEqual(nativeResizes.at(-1), [1280, 720], 'a lower target avoids unnecessary downscaling');
    adapter.contextLost({}, context);
    assert.equal(animationFrames.size, 0);
    adapter.contextRestored?.({}, context);
    assert.equal(animationFrames.size, 0);
    abort('adaptive engine stopped');
    assert.equal(animationFrames.size, 0);
    return;
  }
  if (options.deathmatch) {
    assert.equal(adapter.readEngineState(), options.untrusted || options.stalledDownload ? 'menu' : 'loading');
    if (options.cancelJoin || options.expireJoin) {
      if (options.cancelJoin) dispatchDocument('keydown', { key: 'Escape' });
      else now += 31000;
      intervals.at(-1)();
      assert.equal(adapter.readCaptureIntent(), false);
      assert.equal(shellState, 'menu');
      nativeState = 1;
      waitingForLaunch = 0;
      intervals.at(-1)();
      assert.equal(stateChanges.at(-1).capture, false, 'cancelled Join cannot steal capture');
      return;
    }
    if (!options.untrusted && !options.stalledDownload) assert.deepEqual(captureSignals, [1], 'SDL learns about earlier capture');
    nativeState = 1;
    waitingForLaunch = 0;
    intervals.at(-1)();
    assert.equal(shellState, 'gameplay');
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(stateChanges.at(-1).capture, false, 'no duplicate request after the countdown');
  }
  if (options.browserMenus) {
    const tick = intervals.at(-1);
    const click = (pressed, event = {}, point = {}) => adapter.pointerButton({
      x: 41.9, y: 16.3, pressed, inside: true, button: 0, ...point
    }, { isTrusted: true, isPrimary: true, pointerId: 2, ...event }, context);
    nativeState = 0;
    nativeMenuVisible = true;
    tick();
    const initialSaves = nativeConfigSaves;
    const initialFlushes = persistenceSaves;
    click(true); click(false);
    assert.equal(adapter.readCaptureIntent(), false, 'non-final menu items cannot request capture');
    menuTarget = 2;
    click(false);
    assert.equal(adapter.readCaptureIntent(), false, 'orphan release');
    for (const [event, point] of [[{ isTrusted: false }], [{ isPrimary: false }], [{ pointerId: 3 }],
      [{}, { button: 1 }], [{}, { inside: false }], [{}, { x: NaN }]]) {
      click(true); click(false, event, point);
      assert.equal(adapter.readCaptureIntent(), false);
    }
    click(true); menuTarget++; click(false);
    assert.equal(adapter.readCaptureIntent(), false, 'different slot or skill');
    for (const type of ['pointercancel', 'lostpointercapture', 'keydown']) {
      click(true);
      dispatchDocument(type, { key: 'Escape' });
      click(false);
      assert.equal(adapter.readCaptureIntent(), false, type);
    }
    click(true); now += 2500; click(false);
    assert.equal(adapter.readCaptureIntent(), false, 'expired press');
    click(true);
    assert.equal(adapter.readCaptureIntent(), false, 'only completed gestures can request capture');
    click(false);
    assert.equal(adapter.readCaptureIntent(), true);
    assert.equal(adapter.readEngineState(), 'loading');
    now += 1600;
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(adapter.readEngineState(), 'menu', 'blocked transition releases capture');
    click(true); click(false);
    dispatchDocument('keydown', { key: 'Escape' });
    assert.equal(adapter.readCaptureIntent(), false);
    click(true);
    if (!options.deathmatch) {
      // DSDA can consume the press before DOM pointerup.
      menuLaunches++;
      menuTarget = 0;
      nativeMenuVisible = false;
    }
    click(false);
    assert.equal(adapter.readCaptureIntent(), true, 'release exposes trusted final intent synchronously');
    tick();
    assert.equal(shellState, 'loading');
    nativeState = 1;
    tick();
    assert.equal(adapter.readCaptureIntent(), false);
    assert.equal(shellState, 'gameplay');
    assert.equal(nativeConfigSaves - initialSaves, 1);
    assert.equal(persistenceSaves - initialFlushes, 1);
    assert.equal(controllerButtons.length, 0, 'SDL receives the physical click only once');
    nativeState = 0;
    nativeMenuVisible = true;
    tick();
    nativeMenuVisible = false;
    tick(); tick();
    assert.equal(shellState, 'menu');
    assert.equal(nativeConfigSaves - initialSaves, 2, 'settings close at title screen');
    nativeMenuVisible = true;
    sandbox.document.hidden = true;
    dispatchDocument('visibilitychange', {});
    assert.equal(nativeConfigSaves - initialSaves, 3, 'hidden while settings open');
    assert.equal(persistenceSaves - initialFlushes, 3);
    saveResult = 0;
    nativeMenuVisible = false;
    tick();
    assert.equal(persistenceSaves - initialFlushes, 3, 'failed native write is not reported as a save');
    assert.match(logs.at(-1), /Could not write native preferences/);
    delete engine._I_BrowserSaveDefaults;
    delete engine._I_BrowserMenuActive;
    delete engine._I_BrowserMenuCaptureTarget;
    click(true); click(false);
    nativeState = 1;
    tick();
    assert.equal(adapter.readCaptureIntent(), false, 'old clients without hooks');
    return;
  }
  assert.equal(cursorChanges.at(-1), requestedProfile === 'modernized'
    ? (options.deathmatch ? 'native' : 'browser') : 'none');
  // All engines already have SDL physical input. Only Zandronum needs the
  // captured relative-motion shim; no engine should reinject physical keys.
  const bridgedMotion = requestedProfile === 'modernized' && options.deathmatch;
  const keyStart = controllerKeys.length;
  const buttonStart = controllerButtons.length;
  const wheelStart = controllerWheels.length;
  for (const key of ['w', 'Enter', 'Escape']) {
    dispatchDocument('keydown', { key, target: canvas });
    dispatchDocument('keyup', { key, target: canvas });
  }
  for (const button of [0, 1, 2]) {
    dispatchDocument('pointerdown', { button, target: canvas });
    dispatchDocument('pointerup', { button, target: canvas });
  }
  dispatchDocument('wheel', { deltaY: -100, target: canvas });
  assert.equal(controllerKeys.length - keyStart, 0,
    `${variant}/${requestedProfile} physical keys have only one input owner`);
  assert.equal(controllerButtons.length - buttonStart, 0,
    `${variant}/${requestedProfile} physical mouse buttons have only one input owner`);
  assert.equal(controllerWheels.length - wheelStart, 0,
    `${variant}/${requestedProfile} physical wheel has only one input owner`);
  const mouseStart = controllerMouse.length;
  sandbox.document.pointerLockElement = canvas;
  dispatchDocument('pointermove', { target: canvas, movementX: 13, movementY: -2 });
  assert.deepEqual(controllerMouse.slice(mouseStart), bridgedMotion ? [[13, -2]] : [],
    'captured relative motion has exactly one engine-specific owner');
  sandbox.document.pointerLockElement = null;
  await Promise.resolve();
  now += 3000;
  if (options.deathmatch) {
    assert.deepEqual(wakeRequests, [{ engine: requestedProfile === 'modernized' ? 'zandronum' : 'classic',
      variant, profile: requestedProfile }]);
    assert.equal(lifecycle[1][0], 'main');
    const args = lifecycle[1][1];
    assert.ok(args.includes('-connect'));
    assert.ok(args.some(value => value.includes('?match=test-session')),
      'the native client must receive the selected match identifier');
    assert.equal(fileData.has('/zandronum.pk3'), requestedProfile === 'modernized');
    const map = options.map ?? GAMES[variant].maps[0];
    assert.equal(sandbox.document.documentElement.dataset.doomServerMap, map);
    if (requestedProfile !== 'modernized') {
      assert.ok(args.includes('-warp'));
      assert.deepEqual(Array.from(args.slice(args.indexOf('-warp') + 1)), matchGame(variant, map).warp);
      assert.equal(args[args.indexOf('-nodes') + 1], '0', 'native bot controller owns the joining window');
      assert.ok(!args.includes('-nosound') && !args.includes('-nomusic'), 'Classic network audio remains enabled');
      assert.equal(args[args.indexOf('-extraconfig') + 1], extraPath);
      assert.match(fileData.get(extraPath), /^player_name "Demo Ted 96"$/m,
        'Crispy reads the sanitized name from its extra config');
      assert.doesNotMatch(fileData.get(extraPath), /Previous/, 'do not override the selected name');
    } else {
      assert.equal(args[args.indexOf('+name') + 1], 'Demo Ted 96');
      assert.ok(!args.includes('-warp') && !args.includes('+map'), 'server snapshot owns the modern map');
      assert.equal(args[args.indexOf('-config') + 1], `/persistent/idtech1/${variant}/zandronum.ini`);
      assert.equal(args[args.indexOf('+cl_capfps') + 1], '0');
      assert.equal(args[args.indexOf('+vid_maxfps') + 1], String(options.targetFps || 120));
      if (options.narrow) {
        assert.equal(args[args.indexOf('-width') + 1], '320');
        assert.equal(args[args.indexOf('-height') + 1], '267', 'retain the narrow viewport aspect at the native floor');
      } else {
        adapter.resize({ requestedWidth: 1111, requestedHeight: 777 });
        assert.deepEqual(nativeResizes.at(-1), [1111, 777]);
        adapter.resize({ requestedWidth: 7680, requestedHeight: 4320 });
        assert.deepEqual(nativeResizes.at(-1), [5760, 3240], 'keep aspect inside Zandronum limits');
      }
    }
    adapter.controllerFrame({ deltaMs: 16, actions: { forward: 1, attack: 1, lookX: 0.9 } });
    if (bridgedMotion) assert.ok(controllerMouse.at(-1)[0] > 0, 'Zandronum native mouse look');
    assert.ok(controllerKeys.some(([key, pressed]) => key === 119 && pressed === 1),
      'physical SDL ownership must not disable gamepad movement');
    assert.ok(controllerButtons.some(([button, pressed]) => button === 1 && pressed === 1),
      'physical SDL ownership must not disable gamepad firing');
    adapter.controllerChanged({ connected: false, selection: 'disabled', activeIndex: null });
    assert.ok(controllerButtons.some(([button, pressed]) => button === 1 && pressed === 0),
      'gamepad disconnect still releases attack');
    return;
  }
  assert.equal(lifecycle[0][0], 'restore', `${variant} restores persistence before native main`);
  assert.equal(lifecycle[1][0], 'main', `${variant} starts native main after persistence restore`);
  assert.ok(lifecycle[1][1].includes(`/persistent/idtech1/${variant}`),
    `${variant} points native saves/config at its isolated persistence root`);
  if (requestedProfile === 'modernized') {
    const config = fileData.get(`/persistent/idtech1/${variant}/dsda-doom.cfg`);
    assert.match(config, /videomode\s+"Software"/,
      `${variant} migrates legacy black-canvas OpenGL configs to the software compositor`);
    assert.match(config, /screen_resolution\s+"1280x720"/,
      `${variant} refreshes its persisted modernized viewport before native main`);
    assert.match(config, /user_setting\s+7/,
      `${variant} preserves unrelated persisted settings during compositor migration`);
    assert.match(config, /input_fire\s+157 0 -1/, 'DSDA must accept Ctrl and physical mouse buttons');
    assert.equal(fileData.get(`/persistent/idtech1/${variant}/dsda-doom.cfg.wasm-profile-version`), '2\n',
      `${variant} records the completed Modernized profile migration`);
    if (options.migrated) {
      assert.match(config, /mouse_sensitivity_horiz\s+42/,
        `${variant} preserves a returning user's mouse sensitivity`);
      assert.match(config, /palette_onbonus\s+1/,
        `${variant} preserves a returning user's post-migration palette choice`);
      assert.match(config, /input_forward\s+120 -1 -1/,
        `${variant} preserves a returning user's post-migration key binding`);
    } else {
      assert.match(config, /dsda_fps_limit\s+120/,
        `${variant} applies the selected 120 FPS ceiling`);
      assert.match(config, /palette_onbonus\s+0/,
        `${variant} removes the reported yellow pickup-palette flash`);
      assert.match(config, /snd_samplecount\s+128/,
        `${variant} applies the low-latency browser audio slice`);
      assert.match(config, /dsda_parallel_sfx_limit\s+1/,
        `${variant} suppresses same-tic duplicate sound effects`);
      assert.match(config, /movement_vertmouse\s+0/,
        `${variant} keeps vertical mouse movement disabled`);
      assert.match(config, /allow_freelook\s+0/,
        `${variant} keeps vertical freelook disabled`);
      assert.match(config, /use_game_controller\s+0/,
        `${variant} disables DSDA's duplicate browser gamepad path`);
      assert.match(config, /input_forward\s+119 -1 -1/,
        `${variant} migrates the default forward binding to W`);
    }
  } else {
    const classic = fileData.get(`/persistent/idtech1/${variant}/default.cfg`);
    const profile = fileData.get(extraPath);
    assert.match(profile, /key_map_toggle 15\nsnd_channels 24/, 'preserve custom bindings and audio values');
    assert.doesNotMatch(profile, /crispy_hires 42/, 'apply profile-owned values to returning players');
    if (options.customClassic) {
      assert.equal(classic, options.classicConfig, 'customized classic layouts must remain byte-identical');
      assert.equal(fileData.has(`/persistent/idtech1/${variant}/default.cfg.pre-scancode-fix`), false);
    } else {
      assert.match(classic, /key_up\s+17/, `${variant} encodes W as DOS scan code 17`);
      assert.match(classic, /key_strafeleft\s+30/, `${variant} encodes A as DOS scan code 30`);
      assert.match(classic, /key_use\s+57/, `${variant} encodes Space as DOS scan code 57`);
      if (options.classicConfig) {
        assert.match(classic, /mouse_sensitivity 42/, 'migration preserves unrelated preferences');
        assert.equal(fileData.get(`/persistent/idtech1/${variant}/default.cfg.pre-scancode-fix`),
          options.classicBackup || options.classicConfig, 'migration preserves the original backup');
      }
    }
    assert.match(classic, /novert 1/, `${variant} keeps classic vertical mouse movement disabled`);
    if (requestedProfile === 'original') {
      assert.match(profile, /crispy_hires 0/, `${variant} preserves the Original low-resolution renderer`);
      assert.match(profile, /crispy_uncapped 0/, `${variant} preserves the Original 35 Hz timing`);
    } else {
      assert.match(profile, /crispy_hires 1/, `${variant} preserves the Smooth high-resolution renderer`);
      assert.match(profile, /crispy_uncapped 1/, `${variant} preserves the Smooth uncapped timing`);
    }
  }
  FS.write({ path: `/persistent/idtech1/${variant}/save.dsg` }, new Uint8Array([1]), 0, 1);
  assert.equal(persistenceDirty, 1, `${variant} marks native persistent writes dirty`);
  const save = `/persistent/idtech1/${variant}/save.dsg`;
  FS.write({ path: save }, new Uint8Array(), 0, 0);
  FS.rename('/tmp/slot', '/tmp/other');
  FS.unlink(`/persistent/idtech1/${variant}-other/slot`);
  assert.throws(() => FS.unlink(`${save}/missing`), /missing/);
  assert.equal(persistenceDirty, 1, 'failed, empty or unrelated writes must not trigger saves');
  FS.rename('/tmp/slot', save);
  FS.truncate(save, 0);
  FS.unlink(save);
  assert.equal(persistenceDirty, 4, 'atomic saves and removal update the persistent mount');
  assert.equal(adapter.readEngineState(), 'menu', `${variant} starts in the native menu`);
  assert.equal(adapter.readCaptureIntent(), false, `${variant} has no asynchronous loading transition`);
  assert.ok(displayChanges.length > 0, `${variant} applies its selected profile`);
  assert.equal(displayChanges.at(-1).displayMode,
    requestedProfile === 'modernized' ? 'dynamic' : '4:3',
    `${variant} applies the profile's exact aspect policy`);
  assert.equal(displayChanges.at(-1).pixelated, requestedProfile === 'original',
    `${variant} applies the profile's exact filtering policy`);
  assert.equal(ownerDataPolicy.validator.module, '/data-validator.mjs', `${variant} uses the shared downstream validator`);
  assert.equal(ownerDataPolicy.files.every(file => file.validator?.policy?.family), true,
    `${variant} preserves per-file structural policy for browser validation`);
  assert.equal(ownerDataPolicy.files.some(file => file.sha256), false,
    `${variant} does not recreate a digest allowlist in its adapter`);

  nativeState = 1;
  intervals.at(-1)();
  assert.equal(shellState, 'gameplay', `${variant} publishes native gameplay`);
  assert.equal(sandbox.document.documentElement.dataset.doomAttackDown, '1',
    `${variant} publishes native attack-button state for end-to-end input verification`);
  nativeState = 3;
  intervals.at(-1)();
  assert.equal(shellState, 'debrief', `${variant} releases capture for debrief`);

  nativeState = 0;
  intervals.at(-1)();
  const delayedKeyEvent = { key: 'Enter' };
  const beforeMenuClose = nativeConfigSaves;
  const beforeMenuFlush = persistenceSaves;
  dispatchDocument('keyup', delayedKeyEvent);
  await Promise.resolve();
  nativeState = 1;
  intervals.at(-1)();
  assert.equal(stateChanges.at(-1).state, 'gameplay');
  assert.equal(nativeConfigSaves - beforeMenuClose, 1);
  assert.equal(persistenceSaves - beforeMenuFlush, 1);
  assert.equal(stateChanges.at(-1).capture, false, 'only the framework consumes a trusted menu keydown');

  const beforeRelease = stateChanges.length;
  const keyEvent = { key: 'Escape' };
  dispatchDocument('keyup', keyEvent);
  await Promise.resolve();
  assert.equal(stateChanges.length, beforeRelease,
    `${variant} must not relock after an unrelated Escape keyup`);

  adapter.captureLost({}, context);
  assert.equal(openMenuCalls, 1, `${variant} opens its native menu when capture is lost`);
  assert.equal(shellState, 'menu', `${variant} immediately publishes menu after capture loss`);
  adapter.inputCaptureChanged(true, context);
  adapter.inputCaptureChanged(false, context);
  assert.deepEqual(captureSignals.slice(-2), [1, 0], `${variant} synchronizes native relative-mouse mode`);
  assert.ok(resumeAudioCalls >= 2, `${variant} resumes audio from captured input`);

  nativeState = 1;
  adapter.controllerFrame({ deltaMs: 16, actions: {} }, context);
  assert.equal(controllerKeys.length, 0, 'neutral gamepad must not release physical held keys');
  assert.equal(controllerButtons.length, 0, 'neutral gamepad must not release physical buttons');
  adapter.controllerFrame({ deltaMs: 16, actions: {
    forward: 1, backward: 0, left: 0, right: 0, lookX: 0.8, lookY: -0.4,
    attack: 1, altAttack: 0, jump: 0, crouch: 0, reload: 0, weapon: 0,
    previousWeapon: 0, nextWeapon: 1, scoreboard: 0, menu: 0, sprint: 0, melee: 0
  } }, context);
  assert.ok(controllerKeys.some(([code, pressed]) => code === 119 && pressed === 1),
    `${variant} maps controller movement into native W input`);
  if (requestedProfile === 'modernized') {
    assert.ok(controllerKeys.some(([code, pressed]) => code === 1073742048 && pressed === 1),
      'DSDA receives a key for fire as it ignores injected SDL mouse button state');
  } else {
    assert.ok(controllerButtons.some(([button, pressed]) => button === 1 && pressed === 1),
      `${variant} maps controller attack into the native mouse queue`);
  }
  assert.ok(controllerKeys.some(([key, pressed]) => key === 101 && pressed),
    `${variant} SDL2 right stick reaches the actual native turn key`);
  assert.equal(controllerMouse.length, 0, 'SDL2 ignores synthetic motion in its relative state poll');
  assert.equal(controllerMouse.slice(mouseStart + (bridgedMotion ? 1 : 0)).every(([, dy]) => dy === 0), true,
    `${variant} never maps right-stick movement into vertical Doom look`);
  assert.equal(controllerWheels.at(-1), 1, `${variant} maps weapon cycling into a native wheel event`);
  adapter.controllerChanged({ connected: false, selection: 'auto', activeIndex: null }, context);
  assert.ok(controllerKeys.some(([code, pressed]) => code === 119 && pressed === 0),
    `${variant} releases held controller movement after disconnect`);
  assert.ok(controllerKeys.some(([key, pressed]) => key === 101 && !pressed),
    'disconnect releases the right stick');
  if (requestedProfile === 'modernized') {
    assert.ok(controllerKeys.some(([key, pressed]) => key === 1073742048 && !pressed),
      'disconnect releases DSDA Ctrl');
  }

  const frame = actions => adapter.controllerFrame({ deltaMs: 16, actions: Object.freeze(actions) }, context);
  const physicalW = { code: 'KeyW', key: 'w', target: canvas };
  const physicalMouse = { button: 0, target: canvas };
  const mixedKeyStart = controllerKeys.length;
  const mixedButtonStart = controllerButtons.length;
  dispatchDocument('keydown', physicalW);
  dispatchDocument('mousedown', physicalMouse);
  const mixed = { forward: 1, attack: requestedProfile !== 'modernized' ? 1 : 0 };
  frame(mixed);
  frame({});
  frame(mixed);
  assert.equal(controllerKeys.length, mixedKeyStart, 'stick release preserves a physical W hold');
  assert.equal(controllerButtons.length, mixedButtonStart, 'trigger release preserves a physical mouse hold');
  dispatchDocument('keyup', physicalW);
  dispatchDocument('mouseup', physicalMouse);
  frame(mixed);
  frame({});
  assert.deepEqual(controllerKeys.slice(mixedKeyStart), [[119, 1], [119, 0]],
    'when W is released, the stick resumes movement until neutral');
  if (mixed.attack) assert.deepEqual(controllerButtons.slice(mixedButtonStart), [[1, 1], [1, 0]]);

  const pauseStart = controllerKeys.length;
  const held = { menu: 1, attack: 1, forward: 1 };
  frame(held);
  nativeState = 0;
  dispatchDocument('pointerlockchange', {});
  frame(held);
  frame(held);
  const menuPresses = () => controllerKeys.slice(pauseStart)
    .filter(([code, pressed]) => pressed && [27, 13, 1073741906].includes(code));
  assert.deepEqual(menuPresses(), [[27, 1]], 'holding Start through menu entry must not resume or select');
  frame({});
  frame({ attack: 1 });
  frame({});
  frame({ menu: 1 });
  assert.deepEqual(menuPresses(), [[27, 1], [13, 1], [27, 1]], 'new presses still navigate the menu');
  frame({});

  nativeState = 1;
  shellState = 'gameplay';
  now += 100;
  dispatchDocument('keydown', { key: 'Escape' });
  adapter.captureLost({}, context);
  assert.equal(openMenuCalls, 1, `${variant} does not inject a second menu action after Escape`);
  await Promise.resolve();
  assert.ok(persistenceSaves >= 1, `${variant} requests a high-value persistence flush on capture loss`);

  adapter.resize({ requestedWidth: 1111, requestedHeight: 777 });
  if (requestedProfile === 'modernized') {
    assert.deepEqual(nativeResizes.at(-1), [1111, 777], `${variant} resizes its native backbuffer immediately`);
    now += 900;
    nativeFrames += 120;
    intervals.at(-1)();
    assert.equal(sandbox.document.documentElement.dataset.doomBackbuffer, '1111x777',
      `${variant} reports the authoritative native backbuffer after resize`);
    assert.equal(sandbox.document.documentElement.dataset.doomTargetFps, '120',
      `${variant} reports its configured native FPS ceiling`);
    assert.equal(sandbox.document.documentElement.dataset.doomAudioDevices, '1',
      `${variant} reports exactly one active native mixer device`);
    assert.equal(sandbox.document.documentElement.dataset.doomAudioCallbacks, '42',
      `${variant} reports native mixer callback progress`);
    assert.equal(sandbox.document.documentElement.dataset.doomFps, '120.0',
      `${variant} measures delivered browser main-loop frames`);
  } else {
    assert.equal(nativeResizes.length, 0, `${variant} keeps the fixed classic backbuffer`);
  }
  abort('engine terminated');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(nativePaused, true);
  nativeState = 1;
  intervals.at(-1)();
  assert.equal(shellState, 'crashed', 'stale poll cannot overwrite a fatal state');
  assert.equal(adapter.readEngineState(), 'crashed');
}

(async () => {
  let interrupted = 0;
  if (!process.env.IDTECH1_RECOVERY_CASE) {
    for (const pendingStep of ['audio', 'data', 'script', 'factory', 'mount', 'restore']) {
      if (process.env.IDTECH1_STALL_CASE && process.env.IDTECH1_STALL_CASE !== pendingStep) continue;
      for (const variant of Object.keys(config.variants)) {
        for (const profile of ['original', 'smooth', 'modernized']) {
          await exercise(variant, profile, { pendingStep, deathmatch: true, basePath: '/prefix-test/' });
          interrupted++;
        }
      }
    }
    assert.ok(interrupted);
    console.log('Verified %d stalled Join cancellations, fresh starts and late completions.', interrupted);
    if (process.env.IDTECH1_STALL_CASE) return;
  }
  let preparations = 0;
  for (const variant of Object.keys(config.variants)) {
    for (const profile of ['original', 'smooth', 'modernized']) {
      const failures = ['factory', 'data', 'mount', 'restore', 'escape-data', 'escape-factory',
        'escape-mount', 'escape-restore', 'abort-factory', 'abort-mount', 'abort-restore'];
      if (variant === 'chex' || profile === 'modernized') failures.push('escape-support');
      for (const prepareFailure of failures) {
        await exercise(variant, profile, { deathmatch: true, prepareFailure, basePath: '/prefix-test/' });
        preparations++;
      }
    }
  }
  console.log('Verified %d interrupted client preparations and retries before server selection.', preparations);
  for (const variant of Object.keys(config.variants)) {
    for (const profile of ['original', 'smooth', 'modernized']) {
      await exercise(variant, profile, { deathmatch: true, hideDuringWake: true, wakeError: true });
    }
  }
  console.log('Verified 21 pre-main pagehide, busy-room, retry and post-main pagehide sequences with framework IDBFS.');
  if (process.env.IDTECH1_PREPARE_ONLY) return;
  let recoveries = 0;
  for (const variant of Object.keys(config.variants)) {
    for (const profile of ['original', 'smooth', 'modernized']) {
      for (const deathmatch of [false, true]) {
        const cases = ['loss', 'starting', 'abort', 'fatalStart', 'rejection', 'menu', 'inFlight',
          'trapStart', 'trapEvent', 'trapRejection', 'audioAfterMain', 'resizeAfterMain',
          'lateWrite', 'retry', 'skip', 'stalled', 'noPause', 'throwingPause',
          'lateRestore', 'afterFlush', 'storageBlocked', 'reloadBlocked',
          'exit', 'exitStart', 'exitError', 'exitWrite', 'exitInFlight',
          'exitRetry', 'exitSkip', 'exitSlow', 'exitBlocked', 'exitCancelled'];
        for (const recovery of cases) {
          if (process.env.IDTECH1_RECOVERY_CASE && process.env.IDTECH1_RECOVERY_CASE !== recovery) continue;
          try { await exercise(variant, profile, { deathmatch, recovery, adaptive: true, basePath: '/prefix-test/' }); }
          catch (error) { console.error({ variant, profile, deathmatch, recovery }); throw error; }
          recoveries++;
        }
      }
    }
  }
  assert.ok(recoveries);
  console.log('Verified %d recovery scenarios with framework IDBFS scheduling.', recoveries);
  if (process.env.IDTECH1_RECOVERY_CASE) return;
  assert.equal(config.fullscreen, true);
  assert.equal(config.identity, true);
  assert.equal(config.dynamicQuality, true);
  assert.equal(config.defaultDynamicQuality, false);
  assert.equal(config.controller.mode, 'wasdMouse');
  assert.equal(config.persistence.root, '/persistent/idtech1/{variant}');
  assert.deepEqual(Object.keys(config.variants), Object.keys(dataManifest.variants));
  assert.equal(Object.keys(config.variants).length, 7);
  const legacyClassic = 'key_up 119\nkey_down 115\nkey_strafeleft 97\nkey_straferight 100\n' +
    'key_left 113\nkey_right 101\nkey_use 32\nmouse_sensitivity 42\nnovert 1\n';
  for (const [variant, policy] of Object.entries(config.variants)) {
    assert.equal(policy.pwa.icons.length, 2, `${variant} supplies both PWA icon sizes`);
    assert.ok(policy.icon, `${variant} supplies launcher/favicon artwork`);
    assert.equal(dataManifest.variants[variant].files.every(file => file.validator), true);
    await exercise(variant, 'original');
    await exercise(variant, 'smooth');
    await exercise(variant, 'smooth', { adaptive: true });
    await exercise(variant, 'smooth', { liveFps: true });
    await exercise(variant, 'modernized', { liveFps: true });
    await exercise(variant, 'modernized', { liveFps: true, deathmatch: true });
    await exercise(variant, 'modernized', { adaptive: true });
    await exercise(variant, 'modernized', { adaptive: true, deathmatch: true });
    for (const profile of ['original', 'smooth', 'modernized']) await exercise(variant, profile, { basePath: '/prefix-test/' });
    for (const profile of ['original', 'smooth', 'modernized']) {
      for (const map of GAMES[variant].maps)
        await exercise(variant, profile, { deathmatch: true, map });
    }
    await exercise(variant, 'original', { classicConfig: legacyClassic });
    await exercise(variant, 'smooth', { classicConfig: legacyClassic.replaceAll('\n', '\r\n'),
      classicBackup: 'earlier backup must not be overwritten\n' });
    await exercise(variant, 'smooth', { classicConfig: legacyClassic.replace('key_up 119', 'key_up 18'),
      customClassic: true });
    if (modernVariants.has(variant)) {
      await exercise(variant, 'modernized', { browserMenus: true });
      await exercise(variant, 'modernized', { browserMenus: true, deathmatch: true });
      assert.equal(policy.resizeTransition, 'immediate');
      await exercise(variant, 'modernized');
      await exercise(variant, 'modernized', { migrated: true });
    }
  }
  await exercise('doom', 'modernized', { deathmatch: true, wakeError: true });
  await exercise('doom', 'modernized', { deathmatch: true, wrongVariant: true });
  for (const [variant, map] of [['chex', 'E1M3'], ['doom', undefined], ['hexen', 'MAP07'],
    ['heretic', 'MAP02'], ['doom2', 'E1M1'], ['plutonia', 'MAP01; foo'], ['tnt', ['MAP01']]]) {
    for (const profile of ['original', 'smooth', 'modernized'])
      await exercise(variant, profile, { deathmatch: true, badMap: true, map });
  }
  console.log('Verified 60 native client map selections and 21 rejected map responses.');
  for (const stalledWake of ['headers', 'body', 'escape', 'abort']) {
    await exercise('doom', 'modernized', { deathmatch: true, stalledWake, untrusted: stalledWake === 'headers' });
  }
  await exercise('doom', 'modernized', { deathmatch: true, cancelJoin: true });
  await exercise('doom', 'modernized', { deathmatch: true, targetFps: 90 });
  await exercise('doom', 'modernized', { deathmatch: true, stalledDownload: true, narrow: true, basePath: '/prefix-test/' });
  await exercise('doom2', 'smooth', { deathmatch: true, expireJoin: true });
  await exercise('hexen', 'smooth', { deathmatch: true, untrusted: true });
  await exercise('chex', 'smooth', { failMain: true });
  console.log('Verified all 7 id Tech 1 variants across controller, persistence, profile, state, capture, resize, PWA, and data-cache contracts.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
