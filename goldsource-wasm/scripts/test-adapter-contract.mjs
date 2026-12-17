#!/usr/bin/env node
import assert from 'node:assert/strict';
import { createHash, webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { mountCampaignFiles } from '../src/campaign-files.js';
import { offloadSaveIndex } from '../src/save-index.js';
import { fileURLToPath } from 'node:url';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const frameworkSource = readFileSync(path.join(process.env.WASM_FRAMEWORK_DIR ||
  path.resolve(repo, '../../wasm-game-framework'), 'dist/wasm-game-framework.js'), 'utf8');
const source = readFileSync(path.join(repo, 'src/framework-adapter.js'), 'utf8')
  .replace(/^import .*;\n/gm, '');
const config = JSON.parse(readFileSync(path.join(repo, 'web/wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(readFileSync(path.join(repo, 'web/wasm-game-data.json'), 'utf8'));
const variants = ['half-life', 'blue-shift', 'opposing-force', 'counter-strike'];
const nativePatch = readFileSync(path.join(repo, 'patches/xash-framework-contract.patch'), 'utf8');
const menuPatch = readFileSync(path.join(repo, 'patches/xash-no-quit.patch'), 'utf8');

for (const symbol of [
  'WasmGame_RuntimeState', 'WasmGame_CaptureIntent', 'WasmGame_PlayerNameStatus', 'WasmGame_Resize',
  'WasmGame_SetInputCaptured', 'WasmGame_PointerMove', 'WasmGame_PointerDelta',
  'WasmGame_ControllerAction', 'WasmGame_ControllerMouse'
]) {
  assert.match(nativePatch, new RegExp(symbol), `native patch must export ${symbol}`);
}
assert.match(nativePatch, /cl\.players\[cl\.playernum\]\.name/,
  'identity verification must inspect the server-populated scoreboard name');
assert.match(nativePatch, /Key_IsDown\( K_TAB \)[\s\S]*scoreboard/,
  'native state must release capture while the scoreboard is held');
assert.match(nativePatch, /emscripten_get_pointerlock_status[\s\S]*wasm_game_input_captured/,
  'native relative mouse mode must follow framework-owned pointer lock');
assert.match(nativePatch, /Key_Event\( key, pressed \? true : false \)/,
  'controller buttons must enter Xash native key input');
assert.match(nativePatch, /SDL_GetRelativeMouseState[\s\S]*wasm_controller_mouse_x/,
  'controller look must enter Xash native relative-mouse input');
assert.match(menuPatch, /^-\s*AddItem\( customGame \);/m,
  'browser menu patch must remove Custom game');
assert.match(menuPatch, /^-\s*AddItem\( minimizeBtn \);/m,
  'browser menu patch must remove the meaningless minimize control');
assert.doesNotMatch(source, /createPersistentFs/,
  'the adapter must use framework-managed persistence');

assert.equal(config.fullscreen, true);
assert.equal(config.displayMode, 'dynamic');
assert.equal(config.nativeManaged, true);
assert.equal(config.syncBackbuffer, false);
assert.equal(config.resizeTransition, 'immediate');
assert.equal(config.controller.mode, 'wasdMouse');
assert.equal(config.dynamicQuality, true);
assert.deepEqual(config.profiles.map(profile => profile.value), ['webgl2', 'balanced', 'performance']);
assert.equal(config.persistence.root, '/persistent/goldsource/{variant}');

for (const variant of variants) {
  const definition = config.variants[variant];
  assert.ok(definition.pwa?.id && definition.pwa.icons.length === 2, `${variant} needs PWA metadata`);
  assert.doesNotMatch(definition.description, /\b(required|files?|cache(?:d|s|ing)?|provision)\b/i,
    `${variant} ready-state description must only describe the game`);
  assert.match(definition.provisioningText, /files/i, `${variant} missing-data UI needs file guidance`);
  for (const prefix of ['/', '/half-life/', '/nested/goldsource/']) await exerciseVariant(variant, prefix);
  for (const fault of ['before-main', 'after-main', 'timeout', 'restore', 'trap']) await exerciseVariant(variant, '/', fault);
  for (const server of ['', 'match.example.test']) await exerciseVariant(variant, '/', '', server);
}

async function exerciseOwnerCache(framework, policy) {
  // Keep the adapter's validation policy on tiny synthetic files. Corrupt
  // only the last byte so that filename, size and header still agree.
  const blob = (name, value) => Object.assign(new Blob([Uint8Array.of(80, 75, 3, 4, value)]), { name });
  const digest = createHash('sha256').update(Uint8Array.of(80, 75, 3, 4, 1)).digest('hex');
  const files = policy.files.map(file => ({ ...file, size: 5, sha256: digest }));
  const data = framework.createOwnerDataSet({ ...policy, files });
  const requests = [];
  const fetchFile = rule => {
    requests.push(rule.key);
    return blob(rule.name, 1);
  };
  const cold = await data.load(fetchFile);
  assert.equal(cold.entries.length, files.length);
  requests.length = 0;
  assert.ok((await data.load(fetchFile)).entries.every(entry => entry.cached));
  assert.deepEqual(requests, [], 'Valid warm files must stay local');
  const chosen = files.filter(file => file.magic).at(-1);
  await data.cache.put(chosen.key, blob(chosen.name, 2));
  const repaired = await data.load(fetchFile);
  assert.deepEqual(requests, [chosen.key], 'Replace a same-size corrupt archive once without evicting healthy files');
  assert.equal(repaired.entries.filter(entry => !entry.cached).length, 1);
  await data.load(fetchFile);
  assert.equal(requests.length, 1);
  await data.cache.put(chosen.key, blob(chosen.name, 2));
  await assert.rejects(data.load(rule => blob(rule.name, 3)), /SHA-256/);
  assert.equal(await data.cache.get(chosen.key), null, 'Reject a corrupt replacement before caching or mounting it');
}

async function exerciseVariant(variant, prefix, fault = '', server) {
  const search = `?variant=${variant}` + (server === undefined ? '' : '&server=' + encodeURIComponent(server));
  const restoredConfig = prefix === '/nested/goldsource/';
  const legacySampler = prefix === '/half-life/';
  const publicUrl = value => prefix + value.replace(/^(?:\.\/|\/)+/, '');
  const listeners = new Map();
  const emit = (type, event) => {
    for (const listener of listeners.get(type) || []) listener(event);
  };
  const intervals = new Set();
  const notices = new Set();
  const audio = { state: 'suspended', calls: 0, resume() { this.calls++; this.state = 'running'; } };
  const openAl = { ...audio };
  const instances = [];
  const sockets = [];
  const stateHistory = [];
  const stateTransitions = [];
  const loading = [];
  const mounts = [];
  const createdPolicies = [];
  const fsWrites = [];
  const directories = [];
  const lifecycle = [];
  let shellState = 'launcher';
  let saved = 0;
  let now = 1000;
  let nativeState = 0;
  let trapOnPoll = false;
  let nativeName = 'Player';
  let serverName = '';
  const nativeCaptureSignals = [];
  const nativePointerMoves = [];
  const nativePointerDeltas = [];
  const nativeResizes = [];
  const controllerActions = [];
  const controllerMouse = [];
  const frames = new Map();
  const qualitySamples = [];
  let qualityOptions;
  let nextFrameId = 1;
  const persistenceRoots = [];
  const symlinks = [];
  let dirtied = 0;
  let preMainCommands = -1;
  let preMainResizes = -1;
  let preMainCommandAccepted = true;

  class MockNet {
    constructor() { this.incoming = { enqueue() {} }; }
  }

  class MockXash {
    constructor(options) {
      this.options = options;
      this.commands = [];
      this.running = false;
      this.em = {
        Module: {
          goldsourceFrameCount: 0,
          goldsourceAudioContexts: () => [audio, openAl, audio],
          pauseMainLoop() { lifecycle.push('pause'); },
          resumeMainLoop() { lifecycle.push('resume'); },
          ccall(name, _returnType, _argumentTypes, args = []) {
            if (trapOnPoll) throw new sandbox.WebAssembly.RuntimeError('native trap');
            if (name === 'WasmGame_RuntimeState') return nativeState;
            if (name === 'WasmGame_CaptureIntent') return nativeState === 4 ? 1 : 0;
            if (name === 'WasmGame_PlayerNameStatus') {
              if (args[0] !== nativeName) return 0;
              return nativeState === 1 && serverName ? Number(serverName === args[0]) * 2 : 1;
            }
            if (name === 'WasmGame_SetInputCaptured') {
              nativeCaptureSignals.push(args[0]);
              return null;
            }
            if (name === 'WasmGame_PointerMove') {
              nativePointerMoves.push(Array.from(args));
              return null;
            }
            if (name === 'WasmGame_PointerDelta') {
              nativePointerDeltas.push(Array.from(args));
              return null;
            }
            if (name === 'WasmGame_Resize') {
              nativeResizes.push(Array.from(args));
              return null;
            }
            if (name === 'WasmGame_ControllerAction') {
              controllerActions.push(Array.from(args));
              return null;
            }
            if (name === 'WasmGame_ControllerMouse') {
              controllerMouse.push(Array.from(args));
              return null;
            }
            throw new Error(`Unexpected native call ${name}`);
          }
        },
        FS: {
          stat(file) {
            const game = { 'half-life': 'valve', 'blue-shift': 'bshift', 'opposing-force': 'gearbox', 'counter-strike': 'cstrike' }[variant];
            if (restoredConfig && file === `/rwdir/${game}/config.cfg`) return { size: 80 };
            throw new Error('not found');
          },
          mkdirTree(directory) { directories.push(directory); },
          open(file) { return { file, path: file }; },
          write(stream, bytes, _offset, length, position) {
            fsWrites.push({ file: stream.file, length, position, bytes: bytes.slice() });
          },
          close() {},
          chdir(directory) { this.cwd = directory; },
          rmdir(directory) { this.removed = directory; },
          symlink(target, link) { symlinks.push({ target, link }); }
        }
      };
      instances.push(this);
    }
    // The real wrapper reports `running` after WASM initialization, before
    // native main initializes Xash's command pool.
    async init() { this.initialized = true; this.running = true; }
    main() {
      lifecycle.push('main');
      this.running = true;
      if (fault === 'timeout') return;
      this.em.Module.calledRun = true;
      if (fault === 'after-main') throw new Error('main failed while starting');
    }
    Cmd_ExecuteString(command) {
      if (fault === 'restore' && command === 'vid_restart') throw new Error('renderer restart failed');
      this.commands.push(command);
      const match = command.match(/^name "(.*)"$/);
      if (match) nativeName = match[1];
      if (command === 'togglemenu') nativeState = 2;
    }
  }

  class MockSocket {
    static OPEN = 1;
    constructor(endpoint) {
      this.endpoint = String(endpoint);
      this.readyState = MockSocket.OPEN;
      this.messages = [];
      sockets.push(this);
      queueMicrotask(() => this.onmessage?.({
        data: JSON.stringify(['v1:offer', { type: 'offer', sdp: 'test' }])
      }));
    }
    send(message) { this.messages.push(JSON.parse(message)); }
    close() { this.readyState = 3; }
  }

  class MockPeer {
    constructor() { this.connectionState = 'connected'; }
    close() { this.connectionState = 'closed'; }
    async setRemoteDescription(description) {
      this.remoteDescription = description;
      for (const label of ['write', 'read']) {
        const channel = {
          label,
          readyState: 'open',
          send() {},
          close() { this.readyState = 'closed'; }
        };
        this.ondatachannel?.({ channel });
        queueMicrotask(() => channel.onopen?.());
      }
    }
    async addIceCandidate() {}
    async createAnswer() { return { type: 'answer', sdp: 'test' }; }
    async setLocalDescription(description) { this.localDescription = description; }
  }

  const windowObject = {
    addEventListener(type, callback) {
      const entries = listeners.get(type) || [];
      entries.push(callback);
      listeners.set(type, entries);
    },
    removeEventListener(type, callback) {
      listeners.set(type, (listeners.get(type) || []).filter(entry => entry !== callback));
    }
  };
  const sandbox = {
    Blob,
    crypto: webcrypto,
    WebAssembly,
    Net: MockNet,
    Xash3D: MockXash,
    RTCPeerConnection: MockPeer,
    WebSocket: MockSocket,
    URL,
    URLSearchParams,
    Uint8Array,
    Promise,
    Object,
    Math,
    Number,
    String,
    JSON,
    Error,
    console,
    queueMicrotask,
    setTimeout(callback, delay) {
      if (fault === 'timeout' && delay === 10) { now += 30001; queueMicrotask(callback); }
      return 1;
    },
    clearTimeout() {},
    setInterval(callback) { intervals.add(callback); return callback; },
    clearInterval(callback) { intervals.delete(callback); },
    performance: { now: () => now },
    requestAnimationFrame(callback) {
      frames.set(nextFrameId, callback);
      return nextFrameId++;
    },
    cancelAnimationFrame(id) { frames.delete(id); },
    location: {
      href: `https://games.example.test${prefix}${search}`,
      hostname: 'games.example.test',
      protocol: 'https:',
      search
    },
    document: {
      documentElement: { dataset: {} },
      addEventListener: windowObject.addEventListener,
      body: { append(value) { notices.add(value); } },
      createElement() {
        return { setAttribute(key, value) { this[key] = value; }, append(item) { this.message = item; },
          remove() { notices.delete(this); } };
      }
    },
    window: windowObject,
    filesystemUrl: '/artifacts/filesystem.wasm',
    xashUrl: '/artifacts/xash.wasm',
    menuUrl: '/artifacts/menu.wasm',
    webgl2Url: '/artifacts/ref-webgl2.wasm',
    softUrl: '/artifacts/ref-soft.wasm',
    extrasUrl: '/artifacts/extras.pk3',
    mountCampaignFiles,
    offloadSaveIndex,
    hlClientUrl: '/artifacts/hl-client.wasm',
    hlServerUrl: '/artifacts/hl-server.wasm',
    bshiftClientUrl: '/artifacts/bshift-client.wasm',
    bshiftServerUrl: '/artifacts/bshift-server.wasm',
    opforClientUrl: '/artifacts/opfor-client.wasm',
    opforServerUrl: '/artifacts/opfor-server.wasm',
    csMenuUrl: '/artifacts/cs-menu.wasm',
    csClientUrl: '/artifacts/cs-client.wasm',
    csServerUrl: '/artifacts/cs-server.wasm',
    fetch: async resource => {
      if (String(resource) === publicUrl('/wasm-game-data.json')) {
        return { ok: true, json: async () => dataManifest };
      }
      assert.equal(String(resource), publicUrl('/artifacts/extras.pk3'));
      return { ok: true, blob: async () => new Blob([new Uint8Array([80, 75, 3, 4])]) };
    }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(frameworkSource, sandbox, { filename: 'wasm-game-framework.js' });
  vm.runInContext(source, sandbox, { filename: 'framework-adapter.js' });
  const adapter = sandbox.WasmGameAdapter;
  assert.ok(adapter);

  const canvasListeners = new Map();
  const context = {
    variant,
    config: config.variants[variant],
    elements: { canvas: {
      width: 1280,
      height: 720,
      addEventListener(type, listener, capture) { canvasListeners.set(type, { listener, capture }); }
    } },
    preferences: { values: () => ({ playerName: 'Test; "Player"', targetFps: 90 }) },
    framework: {
      createQualityController(options) {
        qualityOptions = options;
        return sandbox.WasmGameFramework.createQualityController({
          ...options,
          getFrameCount: legacySampler ? undefined : options.getFrameCount,
          onSample(detail) {
            qualitySamples.push(detail.fps);
            options.onSample(detail);
          }
        });
      },
      publicUrl,
      requireCapabilities: () => ({ supported: true, missing: [] }),
      createOwnerDataSet(policy) {
        createdPolicies.push(policy);
        assert.ok(policy.files.every(file => file.mount !== false && file.sha256));
        return { policy };
      },
      async mountOwnerFiles(_module, ownerData, options) {
        if (fault === 'before-main' && instances.length === 1) throw new Error('mount failed');
        mounts.push({ ownerData, options });
      }
    },
    persistence: {
      root: `/persistent/goldsource/${variant}`,
      async destroy() { lifecycle.push('detach'); },
      async attach(_FS, options) {
        adapter.preferencesChanged({ playerName: 'Too Early', targetFps: 60 }, context);
        adapter.resize({ bufferWidth: 900, bufferHeight: 500 });
        preMainCommandAccepted = adapter.executeCommand('god');
        preMainCommands = instances[0].commands.length;
        preMainResizes = nativeResizes.length;
        lifecycle.push('persistence');
        persistenceRoots.push(options.root);
        return {
          root: options.root,
          markDirty() { dirtied += 1; },
          async save() { saved += 1; }
        };
      }
    },
    dataClient: { async load(dataSet, { onProgress }) {
      const files = dataSet.policy.files;
      for (const [index, { key, size }] of files.entries()) {
        onProgress({ phase: 'checking-cache', key, total: files.length });
        const warm = prefix === '/half-life/' || (restoredConfig && index % 2 === 0);
        if (!warm) {
          onProgress({ phase: 'downloading', key, received: size / 2, total: size });
          onProgress({ phase: 'downloading', key, received: size, total: size });
        }
        onProgress({ phase: warm ? 'restored' : 'cached', key, total: files.length });
      }
      return dataSet;
    } },
    shell: {
      engineState: () => shellState,
      async resumeAudio() { context.audioResumed = true; }
    },
    setEngineState(state, options) {
      shellState = state;
      stateHistory.push(state);
      stateTransitions.push({ state, capture: options?.capture === true, event: options?.event });
    },
    setLoading(title, detail, percent) { loading.push({ title, detail, percent }); },
    showRuntime(state) { stateHistory.push(`runtime:${state}`); },
    showLoading() { stateHistory.push('loading'); },
    showLauncher() { stateHistory.push('launcher'); },
    log() {}
  };

  await adapter.init(context);
  if (restoredConfig) adapter.resize({ requestedWidth: 280, requestedHeight: 600 });
  assert.equal(canvasListeners.get('mousemove')?.capture, true,
    `${variant} must suppress SDL's duplicate raw mouse path before native startup`);
  const firstClick = canvasListeners.get('pointerdown');
  assert.equal(firstClick?.capture, true, 'Inspect pointerdown before the shell requests lock');
  if (fault === 'before-main') {
    await assert.rejects(adapter.start(context), /mount failed/);
    assert.deepEqual(lifecycle, ['persistence', 'detach']);
    assert.equal(listeners.get('wasm-game-framework-user-gesture').length, 0);
    await adapter.start(context);
    assert.deepEqual(lifecycle, ['persistence', 'detach', 'persistence', 'main']);
    return;
  }
  await adapter.start(context);
  assert.equal(instances.length, 1);
  const engine = instances[0];
  if (server !== undefined) {
    const online = variant === 'counter-strike' || (variant !== 'blue-shift' && Boolean(server));
    assert.equal(engine.options.networked, online, search);
    assert.deepEqual(sockets.map(socket => socket.endpoint),
      online ? [`wss://${server || 'games.example.test'}/websocket`] : [], search);
    emit('beforeunload');
    return;
  }
  if (fault) {
    if (fault === 'restore') {
      adapter.contextLost({}, context);
      adapter.contextRestored({}, context);
    } else if (fault === 'trap') {
      trapOnPoll = true;
      adapter.readEngineState(context);
    }
    assert.equal(shellState, 'crashed', fault);
    assert.equal(engine.em.Module.noInitialRun, true);
    assert.equal(notices.size, 0);
    assert.equal(intervals.size, 0);
    await adapter.start(context);
    assert.equal(instances.length, 1, 'Never schedule a second engine after main');
    assert.equal(lifecycle.filter(event => event === 'main').length, 1);
    return;
  }
  const progress = loading.map(entry => entry.percent).filter(Number.isFinite);
  assert.ok(progress.includes(55));
  assert.deepEqual(progress, [...progress].sort((a, b) => a - b), 'Preparation progress must never go backwards');
  assert.equal(engine.initialized, true);
  assert.equal(engine.running, true);
  for (const value of [...Object.values(engine.options.filesMap), ...Object.values(engine.options.libraries).flatMap(value => typeof value === 'object' ? Object.values(value) : value)]) {
    assert.ok(value.startsWith(prefix + 'artifacts/'), `${variant}: every engine/module URL retains its public prefix`);
  }
  assert.equal(engine.options.localBridgeFallback, false, 'public HTTPS deployments never fall back to localhost');
  if (variant === 'counter-strike') assert.equal(sockets[0].endpoint, 'wss://games.example.test' + prefix + 'websocket');
  assert.equal(preMainCommands, 0,
    `${variant} must not execute console commands before native main initializes cmd_pool`);
  assert.equal(preMainResizes, 0,
    `${variant} must not enter native resize code before native main is ready`);
  assert.equal(preMainCommandAccepted, false,
    `${variant} must reject external commands until native main is ready`);
  assert.deepEqual(lifecycle, ['persistence', 'main'],
    `${variant} must restore persistence before native main`);
  assert.deepEqual(persistenceRoots, [`/persistent/goldsource/${variant}`]);
  assert.deepEqual(symlinks, [{ target: `/persistent/goldsource/${variant}`, link: '/rwdir' }]);
  const directory = { 'half-life': 'valve', 'blue-shift': 'bshift', 'opposing-force': 'gearbox', 'counter-strike': 'cstrike' }[variant];
  assert.ok(directories.includes(`/persistent/goldsource/${variant}/${directory}`));
  assert.equal(engine.em.FS.cwd, '/rwdir', `${variant} must run from the writable framework root`);
  assert.equal(adapter.readEngineState(), 'menu');
  if (prefix === '/') {
    const warnings = [];
    sandbox.console = { ...console, warn: (...args) => warnings.push(args) };
    await exerciseOwnerCache(sandbox.WasmGameFramework, createdPolicies[0]);
    sandbox.console = console;
    assert.equal(warnings.length, 2);
    assert.ok(warnings.every(([, error]) => /SHA-256/.test(error.message)));
  }
  assert.equal(mounts.length, 1);
  assert.equal(mounts[0].options.root, '/rodir');
  assert.equal(mounts[0].options.preservePaths, true);
  assert.ok(createdPolicies[0].files.every(file => !file.key.startsWith('icon-')),
    `${variant} PWA icons must be cached but not mounted into the engine`);
  assert.ok(createdPolicies[0].files.some(file => file.key === 'valve-liblist' && file.mountName === 'valve/liblist.gam'),
    `${variant} must mount the real Valve descriptor before native main`);
  if (variant !== 'half-life') {
    const game = { 'blue-shift': 'bshift', 'opposing-force': 'gearbox', 'counter-strike': 'cstrike' }[variant];
    assert.ok(createdPolicies[0].files.some(file => file.key === `${game}-liblist` && file.mountName === `${game}/liblist.gam`),
      `${variant} must mount its real game descriptor before native main`);
  }
  assert.ok(fsWrites.some(write => write.file === '/rodir/extras.pk3'));
  const persistentStream = engine.em.FS.open('/rwdir/valve/config.cfg', 'w');
  engine.em.FS.write(persistentStream, new Uint8Array([1]), 0, 1, 0);
  assert.equal(dirtied, 1, `${variant} native persistent writes must request a framework flush`);
  assert.ok(loading.every(entry => !/required|cache(?:d|s|ing)?|select .*files/i.test(`${entry.title} ${entry.detail}`)),
    `${variant} normal loading copy must not expose provisioning instructions`);

  const expectedGame = { 'half-life': null, 'blue-shift': 'bshift', 'opposing-force': 'gearbox', 'counter-strike': 'cstrike' }[variant];
  const args = Array.from(engine.options.arguments);
  assert.ok(!args.includes('+volume'));
  assert.equal(engine.commands.includes('volume 0.15'), !restoredConfig, 'Honor restored volume preferences');
  assert.ok(args.includes('-noenginejoy'), 'Xash must not also poll a controller outside framework selection');
  assert.deepEqual(args.slice(args.indexOf('-width'), args.indexOf('-width') + 4),
    restoredConfig ? ['-width', '320', '-height', '686'] : ['-width', '1280', '-height', '720']);
  assert.deepEqual(args.slice(args.indexOf('-rodir'), args.indexOf('-rodir') + 2), ['-rodir', '/rodir']);
  if (expectedGame) assert.deepEqual(args.slice(args.indexOf('-game'), args.indexOf('-game') + 2), ['-game', expectedGame]);
  if (variant === 'counter-strike') {
    assert.equal(args.includes('+sv_cheats'), false, 'multiplayer must not enable cheats');
  } else {
    assert.deepEqual(args.slice(args.indexOf('+sv_cheats'), args.indexOf('+sv_cheats') + 2), ['+sv_cheats', '1'],
      `${variant} must enable cheats for the local single-player server`);
  }
  assert.deepEqual(args.slice(args.indexOf('+name'), args.indexOf('+name') + 2), ['+name', 'Test Player']);
  if (variant === 'blue-shift') {
    const dll = 'dlls/bshift_emscripten_wasm32.wasm';
    assert.equal(engine.options.libraries.client, publicUrl('/artifacts/bshift-client.wasm'));
    assert.equal(engine.options.libraries.server, publicUrl('/artifacts/hl-server.wasm'));
    assert.deepEqual(Array.from(engine.options.dynamicLibraries), [dll]);
    assert.equal(engine.options.filesMap[dll], publicUrl('/artifacts/bshift-server.wasm'));
  } else {
    assert.equal(engine.options.filesMap['dlls/bshift_emscripten_wasm32.wasm'], undefined);
  }
  if (variant === 'opposing-force') {
    assert.equal(engine.options.libraries.client, publicUrl('/artifacts/opfor-client.wasm'),
      'Opposing Force must use its expansion-specific client DLL');
    assert.equal(engine.options.libraries.server, publicUrl('/artifacts/hl-server.wasm'),
      'Opposing Force must keep Xash\'s mandatory generic server slot on the base module');
    assert.deepEqual(Array.from(engine.options.dynamicLibraries), ['dlls/opfor_emscripten_wasm32.wasm'],
      'Opposing Force must preload its server DLL under the Gearbox liblist name');
    assert.equal(engine.options.filesMap['dlls/opfor_emscripten_wasm32.wasm'], publicUrl('/artifacts/opfor-server.wasm'),
      'the Gearbox liblist lookup must resolve to the Opposing Force server DLL');
  }
  if (variant === 'counter-strike') {
    assert.equal(engine.options.networked, true);
    assert.equal(engine.options.renderer, 'gles3compat',
      'Counter-Strike must use the visible WebGL2 renderer instead of the broken software blit loop');
    assert.equal(engine.options.filesMap['/persistent/goldsource/counter-strike/filesystem_stdio.wasm'],
      publicUrl('/artifacts/filesystem.wasm'),
      'the CS DLL dependency must resolve through the persisted /rwdir symlink without a startup error');
    assert.ok(engine instanceof MockXash);
    assert.deepEqual(Array.from(sockets[0].messages.at(-1)), [
      'v1:answer', { type: 'answer', sdp: 'test' }
    ], 'Counter-Strike must answer the versioned signaling protocol used by the dedicated host');
    const BridgeEngine = vm.runInContext('WebRtcXash', sandbox);
    const fallbackProbe = Object.create(BridgeEngine.prototype);
    fallbackProbe.allowLocalFallback = true; // Explicit local-root policy fixture.
    fallbackProbe.endpoint = new URL('ws://127.0.0.1:8017/websocket');
    const attempts = [];
    fallbackProbe.connect = async function () {
      attempts.push(this.endpoint.href);
      if (attempts.length === 1) throw new Error('static game site has no bridge');
    };
    await fallbackProbe.connectWithFallback();
    assert.deepEqual(attempts, [
      'ws://127.0.0.1:8017/websocket', 'ws://127.0.0.1:4192/websocket'
    ], 'the fallback must avoid the Fetch-standard blocked signaling port 4190');
  }

  adapter.preferencesChanged({ playerName: 'Test; "Player"', targetFps: 90 });
  const defaults = [
    'bind w +forward', 'bind s +back', 'bind a +moveleft', 'bind d +moveright',
    'bind CTRL +duck', 'bind r +reload', 'bind b buy', 'bind m chooseteam',
    'bind 1 slot1', 'bind 2 slot2', 'bind 0 slot10',
    'bind MWHEELUP invprev', 'bind MWHEELDOWN invnext',
    'bind MOUSE1 +attack', 'bind MOUSE2 +attack2',
    '+mlook', 'lookstrafe 0', 'lookspring 0', 'm_filter 0'
  ];
  const verifyControls = () => {
    for (const command of defaults) {
      assert.equal(engine.commands.filter(item => item === command).length, restoredConfig ? 0 : 1,
        `${variant} must keep the player's controls across preference changes, reloads and recapture (${command})`);
    }
  };
  verifyControls();
  for (const command of ['name "Test Player"', 'fps_max 90']) {
    assert.ok(engine.commands.includes(command), `${variant} did not apply ${command}`);
  }
  assert.equal(engine.commands.includes('sv_cheats 1'), variant !== 'counter-strike',
    `${variant} cheat policy must match its single-player/multiplayer role`);
  assert.ok(engine.options.arguments.includes('-console'));
  for (const [flag, value] of [['+scr_conspeed', '100000'], ['+con_notifytime', '0']]) {
    const index = engine.options.arguments.indexOf(flag);
    if (variant === 'counter-strike') assert.equal(index, -1);
    else assert.equal(engine.options.arguments[index + 1], value, 'Keep the loading console out of campaign play');
  }

  nativeState = 4;
  assert.equal(adapter.readEngineState(context), 'loading');
  assert.equal(adapter.readCaptureIntent(), true);
  nativeState = 1;
  serverName = 'Test Player';
  assert.equal(adapter.readEngineState(context), 'gameplay');
  const surface = context.elements.canvas;
  const clickForCapture = (changes = {}) => {
    const events = [];
    surface.focus = options => events.push(options.preventScroll ? 'focus' : 'scroll');
    firstClick.listener({ isTrusted: true, button: 0, pointerType: 'mouse',
      preventDefault() { events.push('prevent'); }, ...changes });
    return events;
  };
  assert.deepEqual(clickForCapture(), [], 'A browser without pointer lock retains native input');
  surface.requestPointerLock = () => assert.fail('Only the shell requests pointer lock');
  assert.deepEqual(clickForCapture(), ['prevent', 'focus'], 'A capture click must not attack');
  assert.deepEqual(clickForCapture({ button: 2 }), ['prevent', 'focus'], 'No secondary fire on capture');
  assert.deepEqual(clickForCapture({ pointerType: 'touch' }), []);
  assert.deepEqual(clickForCapture({ isTrusted: false }), []);
  sandbox.document.pointerLockElement = surface;
  assert.deepEqual(clickForCapture(), [], 'The next real shot must reach SDL');
  sandbox.document.pointerLockElement = null;
  for (const state of [0, 2, 3, 4]) {
    nativeState = state;
    assert.deepEqual(clickForCapture(), [], 'Preserve native menu, pause, scoreboard and load input');
  }
  nativeState = 1;
  delete surface.requestPointerLock;
  delete surface.focus;
  adapter.inputCaptureChanged(true, context);
  verifyControls();
  assert.equal(nativeCaptureSignals.at(-1), 1);
  assert.equal(adapter.readEngineState(context), 'gameplay');
  assert.equal(context.audioResumed, true);
  emit('wasm-game-framework-user-gesture');
  assert.deepEqual([audio.calls, openAl.calls], [1, 1]);
  openAl.state = 'interrupted';
  emit('wasm-game-framework-user-gesture');
  assert.deepEqual([audio.calls, openAl.calls], [1, 2], 'Resume only suspended or interrupted engine contexts');
  assert.equal(sandbox.document.documentElement.dataset.goldsourceProfile, 'webgl2');
  assert.ok(engine.commands.includes('r_shadows 1'));
  const balanced = { ...context.preferences.values(), qualityProfile: 'balanced', dynamicQuality: true };
  adapter.preferencesChanged(balanced, context);
  assert.ok(engine.commands.includes('r_decals 256'));
  assert.equal(frames.size, 1);
  const data = sandbox.document.documentElement.dataset;
  const sample = (animationHz, renderedHz) => {
    const completed = qualitySamples.length;
    for (let i = 1; i <= 500; i++) {
      const [id, callback] = frames.entries().next().value;
      frames.delete(id);
      now += 1000 / animationHz;
      engine.em.Module.goldsourceFrameCount +=
        Math.floor(i * renderedHz / animationHz) - Math.floor((i - 1) * renderedHz / animationHz);
      callback(now);
      if (qualitySamples.length > completed) return;
    }
    assert.fail('No quality sample during simulated gameplay');
  };
  assert.equal(typeof qualityOptions.getFrameCount, 'function');
  sample(60, 60);
  assert.equal(data.goldsourceRenderedFps, '60.0');
  assert.equal(data.goldsourceProfile, 'balanced', 'A 90 FPS cap must not penalize a healthy 60 Hz display');
  sample(120, 30);
  assert.equal(data.goldsourceAnimationFps, '120.0');
  assert.ok(Math.abs(Number(data.goldsourceRenderedFps) - 30) < 1);
  assert.ok(Math.abs(qualitySamples.at(-1) - (legacySampler ? 120 : 30)) < 1,
    'Native count support and the prior callback-only sampler must keep separate frame telemetry');
  assert.equal(data.goldsourceProfile, 'performance', 'Use successful native swaps for adaptive decisions');
  assert.ok(engine.commands.includes('r_decals 64'));
  for (let i = 0; i < 9; i++) sample(60, 60);
  assert.equal(data.goldsourceProfile, 'balanced', 'Sustained native recovery can restore detail to the ceiling');
  sample(60, 60);
  assert.equal(data.goldsourceProfile, 'balanced');
  sandbox.document.hidden = true;
  emit('visibilitychange');
  assert.equal(qualityOptions.getFrameCount(), null);
  now += 5000;
  engine.em.Module.goldsourceFrameCount = 0;
  sandbox.document.hidden = false;
  emit('visibilitychange');
  sample(60, 60);
  assert.equal(data.goldsourceRenderedFps, '60.0', 'Do not include hidden time or reset frames');
  sample(60, 0);
  assert.equal(data.goldsourceRenderedFps, '0.0', 'A stalled engine must report zero frames');
  adapter.preferencesChanged({ ...balanced, dynamicQuality: false }, context);
  assert.equal(sandbox.document.documentElement.dataset.goldsourceProfile, 'balanced');
  adapter.pointerMove({ captured: true, movementX: 20, movementY: 21 });
  assert.equal(nativePointerDeltas.length, 0, 'No relative motion while unlocked');
  sandbox.document.pointerLockElement = context.elements.canvas;
  const recenter = { captured: true, canvas: context.elements.canvas, movementX: -936, movementY: -600 };
  adapter.pointerMove(recenter, { timeStamp: 89 });
  emit('pointerlockchange', { timeStamp: 90 });
  adapter.pointerMove(recenter, { timeStamp: 89 });
  assert.equal(nativePointerDeltas.length, 0, 'Ignore stale recenter events on either side of lock acquisition');
  adapter.pointerMove({ captured: true, canvas: {}, movementX: 22, movementY: 23 });
  assert.equal(nativePointerDeltas.length, 0, 'Reject motion from a different canvas');
  adapter.pointerMove(recenter, { timeStamp: 90.1 });
  assert.deepEqual(nativePointerDeltas.pop(), [-936, -600], 'Preserve even a large first movement made after capture');
  sandbox.document.pointerLockElement = null;
  emit('pointerlockchange', { timeStamp: 101 });
  sandbox.document.pointerLockElement = context.elements.canvas;
  adapter.pointerMove(recenter, { timeStamp: 109 });
  assert.equal(nativePointerDeltas.length, 0, 'A previous lock must not authorize events for the next lock');
  emit('pointerlockchange', { timeStamp: 110 });
  adapter.pointerMove({ captured: true, canvas: context.elements.canvas, movementX: 17.4, movementY: -8.6 }, { timeStamp: 111 });
  sandbox.document.pointerLockElement = null;
  emit('pointerlockchange', { timeStamp: 112 });
  assert.deepEqual(nativePointerDeltas.at(-1), [17, -9],
    `${variant} captured framework deltas must reach native Xash relative input`);
  assert.equal(nativePointerMoves.length, 0,
    `${variant} captured movement must never be interpreted as menu coordinates`);
  if (context.config.identity !== false) {
    assert.equal(sandbox.document.documentElement.dataset.goldsourceIdentity, 'server',
      `${variant} must verify the active server/scoreboard player name`);
  }

  const blankActions = {
    forward: 0, backward: 0, left: 0, right: 0, jump: 0, crouch: 0,
    reload: 0, weapon: 0, previousWeapon: 0, nextWeapon: 0, altAttack: 0,
    attack: 0, scoreboard: 0, menu: 0, sprint: 0, melee: 0, lookX: 0, lookY: 0
  };
  const frame = (actions = {}, deltaMs = 16) =>
    adapter.controllerFrame({ deltaMs, actions: { ...blankActions, ...actions } });
  const pad = (axes, buttons = []) => sandbox.WasmGameFramework.normalizeWasdMouseController(
    { axes, buttons }, config.controller);
  frame(pad([0.17, -0.17, 0.13, -0.13]));
  frame({ lookX: 1 }, 0);
  assert.deepEqual(controllerActions, [], 'an idle controller must not release physical keyboard actions');
  assert.deepEqual(controllerMouse, [], 'the initial zero-duration frame must not move the camera');
  controllerActions.length = 0;
  adapter.controllerFrame({ deltaMs: 20, actions: { ...blankActions, forward: 1, attack: 1, lookX: 1 } });
  assert.ok(controllerActions.some(call => call[0] === 0 && call[1] === 1),
    `${variant} left-stick movement must reach native Xash input`);
  assert.ok(controllerActions.some(call => call[0] === 4 && call[1] === 1),
    `${variant} trigger attack must reach native Xash input`);
  assert.deepEqual(controllerMouse.at(-1), [10, 0],
    `${variant} right-stick look must reach native relative-mouse input`);
  frame(pad([0, -1, -1, 1], [0, 0, 0, 0, 0, 0, 0, 1]), 30);
  assert.deepEqual(controllerMouse.at(-1), [-15, 15]);
  adapter.controllerChanged({ connected: false, activeIndex: null, selection: 'auto' });
  assert.ok(controllerActions.some(call => call[0] === 0 && call[1] === 0),
    `${variant} controller removal must release held native input`);

  // The native code maps 10 to MWHEELDOWN (invnext) and 11 to MWHEELUP (invprev).
  for (const [button, action] of Object.entries({
    forward: 0, backward: 1, left: 2, right: 3, attack: 4, altAttack: 5, jump: 6,
    crouch: 7, reload: 8, weapon: 9, nextWeapon: 10, previousWeapon: 11,
    scoreboard: 12, menu: 13, sprint: 14, melee: 15
  })) {
    controllerActions.length = 0;
    frame({ [button]: 1 });
    frame({ [button]: 1 });
    frame();
    assert.deepEqual(controllerActions, [[action, 1], [action, 0]], `${variant} ${button} needs one native press and release`);
  }
  controllerActions.length = 0;
  frame({ scoreboard: 1 });
  nativeState = 3;
  frame({ scoreboard: 1 });
  frame({ scoreboard: 1 });
  assert.deepEqual(controllerActions, [[12, 1]], 'native scoreboard visibility must not pulse Tab');
  frame();
  assert.deepEqual(controllerActions, [[12, 1], [12, 0]]);
  nativeState = 1;
  frame({ menu: 1 });
  nativeState = 2;
  frame({ menu: 1 });
  frame({ menu: 1 });
  frame();
  assert.deepEqual(controllerActions.slice(2), [[13, 1], [13, 0]], 'held Start may not oscillate between menu and gameplay');
  controllerActions.length = 0;
  frame({ attack: 1 });
  nativeState = 4;
  frame({ attack: 1, forward: 1 });
  nativeState = 1;
  frame({ attack: 1, forward: 1 });
  assert.deepEqual(controllerActions, [[16, 1], [16, 0]], 'a held confirmation must not become a gameplay action');
  frame();
  frame({ forward: 1 });
  adapter.controllerChanged({ connected: true, selection: 'disabled', activeIndex: null });
  assert.deepEqual(controllerActions.slice(-2), [[0, 1], [0, 0]]);

  nativeState = 0;
  controllerActions.length = 0;
  adapter.controllerFrame({ deltaMs: 16, actions: { ...blankActions, forward: 1, jump: 1 } });
  assert.ok(controllerActions.some(call => call[0] === 17 && call[1] === 1),
    `${variant} controller movement must navigate native menus`);
  assert.ok(controllerActions.some(call => call[0] === 16 && call[1] === 1),
    `${variant} controller face button must confirm native menus`);
  adapter.controllerChanged({ connected: false, activeIndex: null, selection: 'auto' });

  nativeState = 1;
  adapter.captureLost({}, context);
  adapter.inputCaptureChanged(false, context);
  assert.equal(nativeCaptureSignals.at(-1), 0);
  assert.equal(adapter.readEngineState(context), 'paused');
  assert.ok(engine.commands.includes('togglemenu'));
  await Promise.resolve();
  assert.equal(saved, 2);
  assert.equal(frames.size, 0, 'pause must stop the quality sampler');
  assert.equal(qualityOptions.getFrameCount(), null);
  nativeState = 1;
  assert.equal(adapter.readEngineState(context), 'gameplay');
  assert.ok(engine.commands.includes('host_writeconfig'));
  assert.equal(saved, 3, 'resume must flush the native configuration to the persistent mount');

  const fs = engine.em.FS;
  const slot = '/rwdir/valve/save/quick.sav';
  const archive = fs.open(slot, 'w');
  fs.write(archive, new Uint8Array([1]), 0, 1, 0);
  fs.write(archive, new Uint8Array([2]), 0, 1, 1);
  fs.close(persistentStream);
  fs.close(fs.open(slot, 'r'));
  const unrelated = fs.open('/tmp/save/elsewhere.sav', 'w');
  fs.write(unrelated, new Uint8Array([0]), 0, 1, 0);
  fs.close(unrelated);
  await Promise.resolve();
  assert.equal(saved, 3, 'opening a save, closing a config or writing partial data must not force a sync');
  fs.close(archive);
  const preview = fs.open(`${context.persistence.root}/valve/save/quick.bmp`, 'w');
  fs.write(preview, new Uint8Array([3]), 0, 1, 0);
  fs.close(preview);
  await Promise.resolve();
  assert.equal(saved, 4, 'the slot and preview must flush in one turn without waiting for a timer');
  const nextSlot = fs.open(`${context.persistence.root}/gearbox/SAVE/autosave.SAV`, 'w');
  fs.write(nextSlot, new Uint8Array([4]), 0, 1, 0);
  fs.close(nextSlot);
  await Promise.resolve();
  assert.equal(saved, 5, 'later saves must also request an immediate sync');

  const tabEvent = { key: 'Tab', isTrusted: true, target: context.elements.canvas };
  emit('keydown', tabEvent);
  nativeState = 3;
  assert.equal(adapter.readEngineState(context), 'debrief');
  nativeState = 1;
  emit('keyup', tabEvent);
  await Promise.resolve();
  assert.deepEqual(stateTransitions.at(-1), { state: 'gameplay', capture: true, event: tabEvent });

  const consoleEvent = { key: '`', code: 'Backquote', isTrusted: true, target: context.elements.canvas };
  for (const cancellation of ['blur', 'pointercancel', 'visibilitychange', 'invalid-target', 'untrusted', 'expiry']) {
    nativeState = 0;
    adapter.readEngineState(context);
    emit('keydown', consoleEvent);
    if (cancellation === 'invalid-target') emit('keyup', { ...consoleEvent, target: {} });
    else if (cancellation === 'untrusted') emit('keyup', { ...consoleEvent, isTrusted: false });
    else {
      emit('keyup', consoleEvent);
      if (cancellation === 'expiry') now += 501;
      else emit(cancellation);
    }
    nativeState = 1;
    await Promise.resolve();
    adapter.readEngineState(context);
    assert.equal(stateTransitions.at(-1).capture, false, cancellation);
  }
  nativeState = 0;
  adapter.readEngineState(context);
  emit('keydown', consoleEvent);
  emit('keyup', consoleEvent);
  nativeState = 1;
  await Promise.resolve();
  assert.deepEqual(stateTransitions.at(-1), { state: 'gameplay', capture: true, event: consoleEvent },
    `${variant} closing the console must recapture input from the console-key gesture`);

  nativeState = 0;
  adapter.readEngineState(context);
  const pointerEvent = { type: 'pointerup', button: 0 };
  adapter.pointerMove({ x: 321.4, y: 210.6 });
  adapter.pointerButton({ x: 455.2, y: 312.7, pressed: false }, pointerEvent);
  assert.deepEqual(nativePointerMoves.slice(-2), [[321, 211], [455, 313]],
    `${variant} framework pointer coordinates must reach native menus`);
  nativeState = 1;
  assert.equal(adapter.readEngineState(context), 'gameplay');
  assert.equal(stateTransitions.at(-1).capture, false,
    'Unmatched pointer releases must never authorize later capture outside the shell');

  nativeState = 1;
  adapter.inputCaptureChanged(true, context);
  controllerActions.length = 0;
  frame({ forward: 1 });
  adapter.contextLost({}, context);
  frame({ forward: 1, jump: 1 });
  assert.deepEqual(controllerActions, [[0, 1], [0, 0]], 'lost graphics context must release and suspend gamepad input');
  assert.equal(lifecycle.at(-1), 'pause');
  assert.equal([...notices][0].role, 'status');
  assert.match([...notices][0].message.textContent, /Graphics paused/);
  assert.equal(adapter.readEngineState(), 'paused');
  adapter.contextRestored({}, context);
  assert.equal(lifecycle.at(-1), 'resume');
  assert.equal(notices.size, 0);
  assert.equal(adapter.readEngineState(context), 'gameplay');
  assert.ok(engine.commands.includes('vid_restart'));
  assert.equal(sandbox.document.documentElement.dataset.goldsourceState, 'gameplay');

  const resize = {
    cssWidth: 1000, cssHeight: 600,
    pixelWidth: 1000, pixelHeight: 600,
    bufferWidth: 1000, bufferHeight: 600
  };
  assert.equal(adapter.resize(resize), resize);
  assert.deepEqual(nativeResizes.at(-1), [1000, 600],
    `${variant} must synchronize native render/menu dimensions to the framework backbuffer`);
  for (const [w, h, expected] of [[280, 600, [320, 686]], [640, 200, [768, 240]], [1280, 720, [1280, 720]]]) {
    adapter.resize({ requestedWidth: w, requestedHeight: h, bufferWidth: 1000, bufferHeight: 600 });
    assert.deepEqual(nativeResizes.at(-1), expected);
    assert.deepEqual([context.elements.canvas.width, context.elements.canvas.height], expected);
  }
  const campaign = variant !== 'counter-strike';
  for (const [w, h, dpr, expected] of [
    [1920, 1080, 2, [3840, 2160]], [1280, 720, 3, [3840, 2160]],
    [2560, 1440, 2, [3840, 2160]], [1280, 800, 1.5, [1920, 1200]],
    [900, 1600, 3, [2160, 3840]], [3072, 768, 2, [4096, 1024]],
    [1280, 720, 0, [1280, 720]], [1920, 1080, 2, [3840, 2160]]
  ]) {
    windowObject.devicePixelRatio = dpr;
    const view = { requestedWidth: w, requestedHeight: h, bufferWidth: 640, bufferHeight: 480 };
    adapter.resize(view);
    const pixels = campaign ? expected : [w, h];
    assert.deepEqual(nativeResizes.at(-1), pixels);
    assert.deepEqual([context.elements.canvas.width, context.elements.canvas.height], pixels);
    const count = nativeResizes.length;
    adapter.resize(view);
    assert.equal(nativeResizes.length, count, 'Do not reallocate an unchanged native surface');
  }
  assert.equal(engine.commands.includes('hud_scale 2'), campaign);
  adapter.resize({ bufferWidth: 1280, bufferHeight: 720 });
  assert.deepEqual(nativeResizes.at(-1), [1280, 720], 'Never scale physical sizes twice');
  if (campaign) assert.equal(engine.commands.at(-1), 'hud_scale 1');
  windowObject.devicePixelRatio = 1;
  now += 100;
  emit('keydown', { key: 'Escape', isTrusted: true });
  const togglesBefore = engine.commands.filter(command => command === 'togglemenu').length;
  adapter.captureLost({}, context);
  assert.equal(engine.commands.filter(command => command === 'togglemenu').length, togglesBefore,
    'Escape-triggered capture loss must not toggle the menu twice');
  engine.options.module.printErr('warning: fixture');
  assert.notEqual(shellState, 'crashed');
  if (restoredConfig) engine.options.module.onAbort('abort fixture');
  else if (prefix === '/') engine.options.module.print('Host_Error: fixture');
  else engine.options.module.printErr('Sys_Error: fixture');
  engine.options.module.onAbort('duplicate fixture');
  adapter.contextLost({}, context);
  assert.equal(stateHistory.filter(state => state === 'crashed').length, 1);
  assert.equal(intervals.size, 0);
  assert.equal(listeners.get('wasm-game-framework-user-gesture').length, 0);
  assert.equal(adapter.readEngineState(context), 'crashed', 'stale native state cannot undo a fatal error');
  assert.equal(frames.size, 0);
}

console.log('Verified GoldSource adapter state, capture, controller, persistence, resize, identity, data, and PWA contracts.');
