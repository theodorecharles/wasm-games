#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createHash, webcrypto } = require('node:crypto');

const repo = path.resolve(__dirname, '..');
const sourceRoot = process.env.BUILD_ENGINE_SOURCE_DIR ||
  execFileSync(path.join(repo, 'scripts/fetch-source'), { encoding: 'utf8' }).trim();
const manifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(fs.readFileSync(path.join(repo, 'web/wasm-game-data.json'), 'utf8'));

assert.equal(manifest.identity, false);
assert.equal(manifest.fullscreen, true);
assert.equal(manifest.pointerLock, true);
const sdlSource = fs.readFileSync(path.join(sourceRoot, 'source/build/src/sdlayer.cpp'), 'utf8');
assert.match(sdlSource, /#ifdef __EMSCRIPTEN__\s*(?:\/\/[^\n]+\s*)*g_controllerSupportFlags \|= CONTROLLER_DISABLED;\s*#endif\s*if \(\(g_controllerSupportFlags & CONTROLLER_DISABLED\) == 0\)/,
  'the framework owns browser gamepad selection before SDL opens devices');
assert.match(sdlSource, /void joyScanDevices\(\)\s*{\s*inputdevices &= ~DEV_JOYSTICK;\s*if \(g_controllerSupportFlags & CONTROLLER_DISABLED\)\s*return;/,
  'hotplug must respect disabled native controller scanning');
const baseSource = fs.readFileSync(path.join(sourceRoot, 'source/build/src/baselayer.cpp'), 'utf8');
const sourceFile = (game, name) => fs.readFileSync(path.join(sourceRoot, 'source', game, 'src', name + '.cpp'), 'utf8');
assert.match(sourceFile('blood', 'blood'), /emscripten_cancel_main_loop\(\);\s*ShutDown\(\);[^]*?CustomEvent\("nblood-exit"/);
const duke = sourceFile('duke3d', 'game');
assert.match(duke, /emscripten_cancel_main_loop\(\);[^]*?G_Shutdown\(\);[^]*?CustomEvent\("duke-exit"[^]*?app_exit\(EXIT_SUCCESS\)/);
assert.match(duke, /static void Duke_WasmFrame\(void\)[^]*?if \(g_dukeWasmBonusActive\)\s*\{\s*if \(G_EndOfLevel\(\) == 2\) g_dukeWasmRestartLoop = true;\s*return;/);
assert.match(sourceFile('duke3d', 'screens'), /EVENT_DISPLAYBONUSSCREEN[^]*?videoNextPage\(\);\s*\}\s*#ifdef __EMSCRIPTEN__\s*return;[^]*?g_dukeWasmBonusActive = false;/);
for (const [game, source] of [['blood', 'controls'], ['duke3d', 'player']]) {
  const input = sourceFile(game, source);
  assert.match(input, /!BUTTON\(gamefunc_Move_Forward\) && !BUTTON\(gamefunc_Move_Backward\)[^]*?Build_WasmMovement\(0, keyMove\)/);
  assert.match(input, /!BUTTON\(gamefunc_Strafe_Left\) && !BUTTON\(gamefunc_Strafe_Right\)[^]*?Build_WasmMovement\(1, keyMove\)/);
}
assert.match(baseSource, /wasmControllerKey\([^}]*g_wasmKeyRelease\[scan\] = 0;\s*keySetState\(scan, !!\(next & bit\)\)/,
  'a queued keyboard release must not cancel a new held controller action');
for (const variant of ['blood', 'duke3d']) {
  const config = manifest.variants[variant];
  assert.equal(config.menuCursor, variant === 'blood' ? 'none' : 'native');
  assert.equal(config.displayMode, '4:3');
  assert.equal(config.canvasWidth / config.canvasHeight, 4 / 3);
  assert.equal(config.graphics, true, `${variant} must expose its packaged renderer profiles`);
  assert.equal(config.advanced, true, 'the framework nests its graphics selector inside Advanced');
  assert.doesNotMatch(config.description, /files?|data|cache|container|directory|folder/i,
    `${variant} ready copy must describe the game rather than provisioning`);
  assert.ok(config.provisioningText, `${variant} missing-data copy is required`);
  assert.ok(config.pwa?.icons?.length, `${variant} needs PWA metadata`);
  assert.equal(config.controller?.mode, 'wasdMouse');
  assert.match(config.persistence?.root || '', /^\/home\/web_user\/\.config\//);
}

async function testCachedDigest(policy) {
  const file = process.env.BUILD_ADAPTER_SITE_ROOT
    ? path.join(process.env.BUILD_ADAPTER_SITE_ROOT, 'shared-shell', 'wasm-game-framework.js')
    : path.join(process.env.WASM_FRAMEWORK_DIR || path.resolve(repo, '../../wasm-game-framework'), 'dist', 'wasm-game-framework.js');
  let digests = 0, downloads = 0;
  const warnings = [];
  const env = {
    Blob, File, console: { warn: (message, error) => warnings.push(String(error)) },
    crypto: { subtle: { digest(...args) { digests++; return webcrypto.subtle.digest(...args); } } }
  };
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), env);
  const original = policy.files.find(item => item.magic) || policy.files[0];
  const bytes = Buffer.from('abc1');
  const rule = { ...original, magic: [97, 98, 99], size: 4, sha256: createHash('sha256').update(bytes).digest('hex') };
  const dataset = env.WasmGameFramework.createOwnerDataSet({ ...policy, files: [rule] });
  const source = async () => { downloads++; return new File([bytes], rule.name); };
  const load = () => dataset.load(source, { persist: false });
  await dataset.cache.put(rule.key, new File(['abc2'], rule.name));
  assert.equal((await load()).entries[0].cached, false);
  assert.equal(downloads, 1, 'replace the damaged, same-size entry once');
  assert.match(warnings[0], /SHA-256/);
  assert.equal(digests, 2, 'one digest for the damaged entry and one for its replacement');
  assert.equal((await load()).entries[0].cached, true);
  assert.equal(digests, 3, 'validate a cache hit exactly once');
  assert.equal(downloads, 1);
}

async function exercise(variant, profile = 'classic', { query = '', existingModernized = false, basePath = '/', exitMode } = {}) {
  const publicUrl = value => /^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(value) || value.startsWith(basePath) && basePath !== '/'
    ? value : basePath + value.replace(/^\//, '');
  const isBlood = variant === 'blood';
  const modernized = profile === 'modernized';
  const profileKey = isBlood ? 'bloodProfile' : 'dukeProfile';
  const classicConfig = isBlood ? 'nblood.cfg' : 'eduke32.cfg';
  const adapterRelative = `build-wasm/web/${isBlood ? 'blood' : 'duke3d'}-adapter.js`;
  const source = process.env.BUILD_ADAPTER_SOURCE_REVISION
    ? execFileSync('git', ['-C', repo, 'show', `${process.env.BUILD_ADAPTER_SOURCE_REVISION}:${adapterRelative}`], { encoding: 'utf8' })
    : fs.readFileSync(process.env.BUILD_ADAPTER_SITE_ROOT
      ? path.join(process.env.BUILD_ADAPTER_SITE_ROOT, 'adapters', `${variant}.js`)
      : path.join(repo, `web/${variant}-adapter.js`), 'utf8');
  const events = new Map();
  const canvasEvents = new Map();
  const calls = [];
  const transitions = [];
  const stateChanges = [];
  const loading = [];
  const timers = [];
  const consoleEvents = [];
  let reloads = 0;
  let nativeState = 1;
  let now = 1000;
  let createdPolicy;
  let loadedPolicy;
  let module;
  let nativeMenuId = 100;
  let nativeCaptureTarget = false;
  let failScript = false;
  let fps, frames = 0, reduced = 0, clears = 0;
  const persisted = new Map([
    [`${manifest.variants[variant].persistence.root}/${classicConfig}`, 'existing Classic settings'],
    [`${manifest.variants[variant].persistence.root}/nblood_cvars.cfg`, 'existing Classic console settings'],
    [`${manifest.variants[variant].persistence.root}/settings.cfg`, 'existing Classic bindings']
  ]);
  const modernizedPath = `${manifest.variants[variant].persistence.root}/modernized.cfg`;
  if (existingModernized) persisted.set(modernizedPath, 'existing Modernized settings');

  const canvas = { addEventListener(type, listener) { canvasEvents.set(type, listener); } };
  const document = {
    visibilityState: 'visible',
    documentElement: { dataset: {} },
    addEventListener(type, listener) { events.set(type, listener); },
    createElement(type) { assert.equal(type, 'script'); return {}; },
    head: {
      appendChild(script) {
        if (script.src === basePath + 'adapters/' + variant + '.js') {
          vm.runInContext(source, sandbox, { filename: variant + '-adapter.js' });
          queueMicrotask(script.onload);
          return;
        }
        if (failScript) return queueMicrotask(script.onerror);
        assert.equal(script.src, `${basePath}${variant}${modernized ? '-modernized' : ''}.js`);
        module = sandbox.Module;
        module.FS = {
          filesystems: { IDBFS: {} }, mkdirTree() {}, mount() {}, syncfs(_populate, callback) { callback(); }, chmod() {},
          close(stream) { if (stream.error) throw new Error('native close failed'); },
          cwd() { return manifest.variants[variant].persistence.root; },
          rename(_from, to) { if (to === 'fail.sav') throw new Error('rename failed'); },
          unlink() {},
          analyzePath(path) { return { exists: persisted.has(path) }; },
          writeFile(path, contents) { assert.equal(persisted.has(path), false); persisted.set(path, contents); }
        };
        module.addRunDependency = () => {};
        module.removeRunDependency = () => {};
        module.callMain = arguments_ => calls.push(['callMain', Array.from(arguments_)]);
        const prefix = isBlood ? '_NBlood_Wasm' : '_Duke_Wasm';
        module[`${prefix}RuntimeState`] = () => nativeState;
        module[`${prefix}EnsureMenu`] = () => {
          calls.push(['menu']);
          if (isBlood) nativeState = 2;
        };
        if (isBlood) {
          module._NBlood_WasmCaptureIntent = () => nativeState === 4 ? 1 : 0;
          module._NBlood_WasmCaptureTarget = () => nativeCaptureTarget ? 1 : 0;
        }
        module[`${prefix}SetPointerLock`] = value => calls.push(['capture', value]);
        module[`${prefix}ControlsMask`] = () => 31;
        if (!isBlood) {
          module._Duke_WasmMenuId = () => nativeMenuId;
          module._Duke_WasmMenuEntry = () => 2;
        }
        module[`${prefix}FlushPersistence`] = () => calls.push(['flush']);
        module._Build_WasmControllerFrame = (...values) => calls.push(['controller', ...values]);
        module._Build_WasmKeyEvent = (...values) => calls.push(['key', ...values]);
        module._Build_WasmTextEvent = code => { calls.push(['text', code]); return 1; };
        module._Build_WasmPointerMove = (...values) => calls.push(['pointerMove', ...values]);
        module._Build_WasmPointerDelta = (...values) => calls.push(['pointerDelta', ...values]);
        module._Build_WasmPointerButton = (...values) => calls.push(['pointerButton', ...values]);
        module._Build_WasmRenderMode = () => modernized ? 3 : 0;
        module._Build_WasmRenderWidth = () => modernized ? 1280 : 800;
        module._Build_WasmRenderHeight = () => modernized ? 720 : 600;
        module._Build_WasmRenderBpp = () => modernized ? 32 : 8;
        module._Build_WasmPointerX = () => 400;
        module._Build_WasmPointerY = () => 300;
        module._Build_WasmPointerBits = () => 0;
        module._Build_WasmPointerClickState = () => 0;
        module._Build_WasmPointerReleaseCountdown = () => 0;
        module._Build_WasmInputFrameCount = () => 7;
        module._Build_WasmSetFpsTarget = value => { fps = value; };
        module._Build_WasmSetReducedDetail = value => { reduced = value; };
        module._Build_WasmFpsTarget = () => fps;
        module._Build_WasmPresentedFrames = () => frames;
        queueMicrotask(() => module.onRuntimeInitialized());
      }
    }
  };
  const window = {
    addEventListener(type, listener) { events.set(type, listener); },
    setInterval(callback) { timers.push(callback); return timers.length; },
    clearInterval(id) { if (id) clears++; }
  };
  const sandbox = {
    console: {
      log: (...args) => consoleEvents.push(['log', ...args]),
      warn: (...args) => consoleEvents.push(['warn', ...args]),
      error: (...args) => consoleEvents.push(['error', ...args])
    },
    document, window, URLSearchParams, queueMicrotask,
    WasmGameFramework: { publicUrl },
    performance: { now: () => now }, location: { search: query, reload() { reloads++; } },
    crypto: { subtle: { digest: async () => new ArrayBuffer(32) } },
    fetch: async request => {
      assert.equal(request, basePath + 'wasm-game-data.json');
      return { ok: true, json: async () => dataManifest };
    }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  const familySource = process.env.BUILD_ADAPTER_SOURCE_REVISION
    ? execFileSync('git', ['-C', repo, 'show', process.env.BUILD_ADAPTER_SOURCE_REVISION + ':build-wasm/web/game-adapter.js'], { encoding: 'utf8' })
    : fs.readFileSync(path.join(process.env.BUILD_ADAPTER_SITE_ROOT || path.join(repo, 'web'), 'game-adapter.js'), 'utf8');
  vm.runInContext(familySource, sandbox, { filename: 'game-adapter.js' });
  const adapter = sandbox.WasmGameAdapter;
  const context = {
    variant,
    elements: { canvas, graphicsProfile: { value: query ? 'classic' : profile }, description: {}, play: {} },
    framework: {
      createOwnerDataSet(policy) { createdPolicy = policy; return policy; },
      async mountOwnerFiles(currentModule, data, options) {
        assert.equal(currentModule, module);
        assert.equal(data.policy, createdPolicy);
        assert.equal(options.root, '/game');
        calls.push(['mount']);
      }
    },
    dataClient: {
      async load(policy, options) {
        loadedPolicy = policy;
        for (const rule of policy.files) {
          assert.match(rule.sha256, /^[a-f0-9]{64}$/);
          assert.notEqual(rule.validateCached, false, 'verify the digest of cached owner files');
          assert.equal(rule.validate, undefined, 'allow a single framework digest per file');
        }
        if (!isBlood) {
          options.onProgress({ phase: 'checking-cache', key: policy.files[0].key });
          options.onProgress({ phase: 'downloading', key: policy.files[0].key, received: 1, total: 2 });
          options.onProgress({ phase: 'restored', key: policy.files[0].key });
        }
        return {
          policy,
          entries: policy.files.map(file => ({ cached: true, policy: { ...file, path: file.mountName } }))
        };
      }
    },
    persistence: {
      root: manifest.variants[variant].persistence.root,
      async attach(FS, options) {
        assert.equal(FS, module.FS);
        assert.equal(options.root, manifest.variants[variant].persistence.root);
        calls.push(['persistence', options.root]);
      },
      markDirty() { calls.push(['dirty']); },
      async save() { calls.push(['save']); return [true]; }
    },
    shell: { resumeAudio() {}, engineState() { return transitions.at(-1) || 'launcher'; },
      setDisplay(detail) { calls.push(['display', detail.displayMode, detail.pixelated]); } },
    setLoading(...detail) { loading.push(detail); }, log() {},
    setStatus(...detail) { calls.push(['status', ...detail]); },
    showLauncher() { transitions.push('launcher'); },
    showRuntime(state) { transitions.push(state); },
    setEngineState(state, options) {
      transitions.push(state);
      stateChanges.push({ state, capture: options?.capture === true, event: options?.event });
    }
  };

  assert.equal(adapter.readEngineState(), 'launcher');
  await adapter.init(context);
  assert.equal(adapter.readEngineState(), 'menu');
  {
    assert.equal(document.documentElement.dataset[profileKey], profile);
    assert.equal(context.elements.graphicsProfile.value, profile);
    assert.equal(canvas.width, modernized ? 1280 : 800);
    assert.equal(canvas.height, modernized ? 720 : 600);
    assert.deepEqual(calls.filter(call => call[0] === 'display').at(-1), ['display', modernized ? '16:9' : '4:3', true]);
    adapter.preferencesChanged({ qualityProfile: modernized ? 'classic' : 'modernized' }, context);
    assert.equal(document.documentElement.dataset[profileKey], modernized ? 'classic' : 'modernized');
    adapter.preferencesChanged({ qualityProfile: profile }, context);
  }
  assert.ok(canvasEvents.has('mousemove'), `${variant} must prevent duplicate raw SDL mouse motion`);
  assert.equal(createdPolicy.namespace, dataManifest.variants[variant].namespace || dataManifest.namespace);
  if (exitMode === 'quit') {
    await testCachedDigest(createdPolicy);
    const original = context.dataClient.load;
    context.dataClient.load = async () => { throw new Error('network interrupted'); };
    await assert.rejects(adapter.start(context), /network interrupted/);
    assert.equal(context.elements.graphicsProfile.disabled, false);
    if (isBlood) {
      sandbox.location.search = '?campaign=cryptic';
      context.dataClient.load = async () => ({ entries: [] });
      await assert.rejects(adapter.start(context), /Cryptic Passage/);
      assert.equal(context.elements.graphicsProfile.disabled, false);
      sandbox.location.search = query;
    }
    context.dataClient.load = original;
    adapter.preferencesChanged({ qualityProfile: 'modernized' }, context);
    assert.equal(canvas.width, 1280);
    failScript = true;
    await assert.rejects(adapter.start(context), /Could not load/);
    assert.equal(context.elements.graphicsProfile.disabled, false);
    failScript = false;
    adapter.preferencesChanged({ qualityProfile: profile }, context);
  }
  await adapter.start(context);
  assert.equal(fps, 60);
  assert.equal(reduced, 0);
  adapter.preferencesChanged({ qualityProfile: profile, targetFps: 30, dynamicQuality: true }, context);
  assert.equal(fps, 30);
  timers[0]();
  function sample(count) { now += 1000; frames += count; timers[0](); }
  sample(18); sample(18);
  assert.equal(reduced, 0);
  sample(18);
  assert.equal(reduced, 1);
  for (let i = 0; i < 6; ++i) sample(30);
  assert.equal(reduced, 0);
  assert.equal(document.documentElement.dataset.buildMeasuredFps, '30.0');
  fps = 90; // Simulate an in-game video menu edit.
  sample(30);
  assert.equal(document.documentElement.dataset.buildTargetFps, '90');
  sample(45); sample(45); sample(45);
  assert.equal(reduced, 1);
  adapter.preferencesChanged({ qualityProfile: profile, targetFps: 30, dynamicQuality: false }, context);
  assert.equal(reduced, 0);
  assert.equal(fps, 90, 'unrelated changes must preserve a native frame cap');
  if (exitMode) {
    const event = events.get(isBlood ? 'nblood-exit' : 'duke-exit');
    if (exitMode === 'error') {
      event({ detail: { error: 'Unable to load map' } });
      assert.equal(adapter.readEngineState(), 'crashed');
      assert.equal(calls.some(call => call[0] === 'save'), false);
      return;
    }
    let resolve;
    context.persistence.save = () => new Promise(done => { resolve = done; });
    const stopped = event({ detail: { restart: exitMode === 'restart' } });
    assert.equal(adapter.readEngineState(), 'launcher');
    assert.equal(context.elements.play.disabled, true);
    assert.equal(clears, 1);
    assert.equal(reloads, 0);
    resolve([exitMode !== 'quota']);
    await stopped;
    assert.equal(reloads, exitMode === 'restart' ? 1 : 0);
    if (exitMode !== 'restart') {
      assert.equal(context.elements.play.disabled, false);
      if (exitMode === 'quota') {
        assert.equal(context.elements.play.textContent, 'Retry save and reload');
        context.persistence.save = async () => [true];
      }
      await adapter.start(context);
      assert.equal(reloads, 1);
    }
    assert.equal(calls.filter(call => call[0] === 'callMain').length, 1);
    return;
  }
  {
    assert.equal(module.locateFile(`${variant}.wasm`, '/'), `${basePath}${variant}${modernized ? '-modernized' : ''}.wasm`);
    if (isBlood) assert.equal(module.locateFile('blood.data', '/'), basePath + (modernized ? 'blood-modernized.data' : 'blood.data'));
    else assert.equal(module.locateFile('other.data', '/assets/'), basePath + 'assets/other.data');
    assert.equal(module.locateFile('other.bin', '/assets/'), basePath + 'assets/other.bin');
    assert.equal(module.locateFile('other.bin', basePath + 'assets/'), basePath + 'assets/other.bin', 'already-prefixed engine asset stays singly prefixed');
    assert.equal(context.elements.graphicsProfile.disabled, true);
    const displayCalls = calls.filter(call => call[0] === 'display').length;
    adapter.preferencesChanged({ qualityProfile: modernized ? 'classic' : 'modernized' }, context);
    assert.equal(context.elements.graphicsProfile.value, profile, 'a running engine must not pretend to switch profiles');
    assert.equal(calls.filter(call => call[0] === 'display').length, displayCalls);
    assert.equal(persisted.get(`${manifest.variants[variant].persistence.root}/${classicConfig}`), 'existing Classic settings');
    assert.equal(persisted.get(`${manifest.variants[variant].persistence.root}/nblood_cvars.cfg`), 'existing Classic console settings');
    assert.equal(persisted.get(`${manifest.variants[variant].persistence.root}/settings.cfg`), 'existing Classic bindings');
    assert.equal(persisted.get(modernizedPath), modernized
      ? existingModernized ? 'existing Modernized settings' : '[Screen Setup]\n' : undefined);
  }
  module.printErr('WARN| Found 4 warning(s), 0 error(s).');
  assert.equal(consoleEvents.at(-1)[0], 'log', 'a zero-error summary must not pollute the error console');
  module.printErr('ERROR: renderer initialization failed');
  assert.equal(consoleEvents.at(-1)[0], 'error', 'a real native failure must remain a console error');
  assert.equal(loadedPolicy, createdPolicy);
  if (!isBlood) {
    module.setStatus('Mounting owner data from cache');
    module.monitorRunDependencies(1);
    assert.doesNotMatch(loading.flat().join('\n'), /files?|data|cache|container|browser|mount|verif|directory|folder|path|engine/i,
      'Duke normal loading copy must remain title-focused');
  }
  assert.equal(adapter.readEngineState(), 'gameplay');
  assert.equal(transitions.at(-1), 'gameplay');
  assert.ok(calls.some(call => call[0] === 'mount'));
  assert.ok(calls.some(call => call[0] === 'persistence'));
  {
    const fs = module.FS;
    const save = isBlood ? 'game001.sav' : 'save0001.esv';
    const path = fs.cwd() + '/' + save;
    const before = calls.length;
    fs.close({ path, flags: 0 });
    fs.close({ path: '/game/' + save, flags: 1 });
    fs.close({ path: path + '_tmp', flags: 1 });
    assert.throws(() => fs.close({ path, flags: 2, error: true }), /native close failed/);
    assert.throws(() => fs.rename('x', 'fail.sav'), /rename failed/);
    assert.equal(calls.length, before, 'reads, uncommitted temp files and failed writes must not commit');
    fs.close({ path, flags: 1 });
    await Promise.resolve();
    assert.deepEqual(calls.slice(before), [['dirty'], ['save']], 'commit native save immediately after close');
    await new Promise(setImmediate);
    assert.equal(document.documentElement.dataset.buildSaveState, 'saved');
    if (isBlood) {
      fs.rename(save + '_tmp', './' + save);
      await Promise.resolve();
      assert.equal(document.documentElement.dataset.buildSaveGeneration, '2', 'overwrites commit on rename');
    }
    const original = context.persistence.save;
    context.persistence.save = async () => { throw new Error('quota'); };
    fs.unlink(path);
    await new Promise(setImmediate);
    assert.equal(document.documentElement.dataset.buildSaveState, 'error');
    context.persistence.save = async () => [false];
    fs.close({ path, flags: 2 });
    await new Promise(setImmediate);
    assert.equal(document.documentElement.dataset.buildSaveState, 'error', 'unsupported mount must not report success');
    context.persistence.save = original;
    fs.close({ path, flags: 2 });
    await new Promise(setImmediate);
    assert.equal(document.documentElement.dataset.buildSaveState, 'saved', 'retry clears prior failure');
    fs.close({ path: fs.cwd() + '/settings.cfg', flags: 1 });
    assert.deepEqual(calls.at(-1), ['dirty'], 'debounce config writes through framework');
  }
  {
    let resumes = 0;
    module.SDL2 = { audioContext: {
      state: 'suspended',
      async resume() { this.state = 'running'; resumes++; }
    } };
    const gesture = events.get('wasm-game-framework-user-gesture');
    document.hidden = true;
    gesture();
    assert.equal(resumes, 0);
    document.hidden = false;
    gesture();
    gesture();
    assert.equal(resumes, 1, 'resume the private Module.SDL2 context only when suspended');
    module.SDL2.audioContext.state = 'interrupted';
    gesture();
    assert.equal(resumes, 2);
  }
  events.get('pagehide')();
  assert.deepEqual(calls.slice(-3), [['flush'], ['dirty'], ['save']],
    `${variant} page hide must write native configuration before flushing framework persistence`);
  const launch = calls.find(call => call[0] === 'callMain');
  assert.ok(launch);
  if (!isBlood) assert.deepEqual(launch[1].slice(7), modernized ? ['-cfg', 'modernized.cfg'] : []);
  else {
    assert.equal(launch[1].includes('-cfg=modernized.cfg'), modernized);
    assert.equal(launch[1].includes('-ini=CRYPTIC.INI'), query.includes('campaign=cryptic'));
    if (query.includes('autostart=1')) {
      assert(launch[1].includes('-map=CP01.MAP'));
      assert(launch[1].includes('-quick') && launch[1].includes('-nodemo'));
    }
  }
  assert.ok(launch[1].includes('/game') || launch[1].includes('-game_dir=/game'));
  adapter.inputCaptureChanged(true);
  assert.deepEqual(calls.at(-1), ['capture', 1]);
  adapter.pointerMove({ captured: true, movementX: 17.4, movementY: -8.6 });
  assert.deepEqual(calls.at(-1), ['pointerDelta', 17, -9],
    `${variant} captured gameplay movement must use relative deltas`);
  adapter.pointerMove({ captured: false, x: 300, y: 220 });
  adapter.pointerMove({ captured: false, x: 324, y: 207 });
  assert.deepEqual(calls.at(-1), ['pointerDelta', 24, -13],
    `${variant} must preserve mouse look when an embedded browser declines pointer lock`);
  for (const button of [0, 1, 2]) {
    const before = calls.length;
    adapter.pointerButton({ button, pressed: true, captured: true }, {}, context);
    adapter.pointerButton({ button, pressed: false, captured: true }, {}, context);
    assert.deepEqual(calls.slice(before), [['pointerButton', button, 1], ['pointerButton', button, 0]],
      `${variant} gameplay must forward button press/release without changing the absolute menu pointer`);
  }
  // Reproduce the real shell contract: it does NOT call pointerButton while
  // locked. Exercise physical mouse listeners, not the adapter hook directly.
  const mouse = button => ({button, stopImmediatePropagation() {}});
  for (const button of [0, 1, 2]) {
    const before = calls.length;
    canvasEvents.get('mousedown')(mouse(button));
    canvasEvents.get('mouseup')(mouse(button));
    assert.deepEqual(calls.slice(before), [['pointerButton', button, 1], ['pointerButton', button, 0]],
      `${variant}/${profile}: captured physical clicks must reach native press AND release`);
  }
  {
    adapter.inputCaptureChanged(false);
    const before = calls.length;
    adapter.pointerButton({button: 0, pressed: true}, {}, context);
    adapter.inputCaptureChanged(true);
    // The first press happened unlocked; the framework now omits its release.
    canvasEvents.get('mousedown')(mouse(0));
    events.get('pointerup')(mouse(0));
    events.get('mouseup')(mouse(0));
    canvasEvents.get('mouseup')(mouse(0));
    assert.deepEqual(calls.slice(before).filter(c => c[0] === 'pointerButton'),
      [['pointerButton', 0, 1], ['pointerButton', 0, 0]],
      `${variant}/${profile}: lock acquisition must neither latch fire nor duplicate edges`);
  }
  for (const release of ['pointerup', 'mouseup', 'pointercancel', 'blur']) {
    const before = calls.length;
    canvasEvents.get('mousedown')(mouse(0));
    events.get(release)(mouse(0));
    assert.deepEqual(calls.slice(before).filter(c => c[0] === 'pointerButton'),
      [['pointerButton', 0, 1], ['pointerButton', 0, 0]],
      `${variant}/${profile}: ${release} must release fire even outside the canvas`);
  }
  {
    const before = calls.length;
    for (const button of [0, 2]) canvasEvents.get('mousedown')(mouse(button));
    adapter.inputCaptureChanged(false);
    assert.deepEqual(calls.slice(before).filter(c => c[0] === 'pointerButton'),
      [['pointerButton', 0, 1], ['pointerButton', 2, 1], ['pointerButton', 0, 0], ['pointerButton', 2, 0]],
      `${variant}/${profile}: losing capture must release every held mouse button`);
    const idle = calls.length;
    canvasEvents.get('mousedown')(mouse(0));
    canvasEvents.get('mouseup')(mouse(0));
    assert.equal(calls.length, idle, 'unlocked compatibility events must not bypass native menu policy');
  }
  adapter.controllerFrame({
    deltaMs: 16,
    actions: { forward: 1, right: 1, lookX: 0.5, lookY: -0.25, attack: 1, jump: 1 }
  }, context);
  const controllerCall = calls.at(-1);
  assert.equal(controllerCall[0], 'controller');
  assert.ok(controllerCall[1] & 1, 'controller forward must map to native W');
  assert.ok(controllerCall[1] & 8, 'controller right must map to native D');
  assert.ok(controllerCall[1] & 16, 'controller jump must map to native jump');
  assert.ok(controllerCall[2] > 0, 'right stick must map to native horizontal mouse input');
  assert.ok(controllerCall[3] < 0, 'right stick must map to native vertical mouselook input');
  assert.equal(controllerCall[4] & 1, 1, 'controller trigger must map to native attack');
  adapter.controllerChanged({ activeIndex: null, selection: 'auto' }, context);
  assert.deepEqual(calls.at(-1), ['controller', 0, 0, 0, 0], 'disconnect must release native controller state');
  const axes = [];
  module._Build_WasmMove = (...values) => axes.push(values);
  adapter.controllerFrame({ actions: { forward: 0.25, right: 0.75 } }, context);
  assert.deepEqual(axes.at(-1), [8192, -24575]);
  assert.equal(calls.at(-1)[1] & 15, 0, 'avoid injecting a digital key alongside analog movement');
  adapter.controllerChanged({ activeIndex: null }, context);
  assert.deepEqual(axes.at(-1), [0, 0]);
  adapter.controllerFrame({ actions: { backward: 1, left: 0.5 } }, context);
  assert.deepEqual(axes.at(-1), [-32767, 16384]);
  events.get('blur')();
  assert.deepEqual(axes.at(-1), [0, 0]);
  adapter.controllerFrame({ actions: { backward: 1 } }, context);
  nativeState = 0;
  adapter.controllerFrame({
    deltaMs: 16,
    actions: { up: 1, right: 1, attack: 1, menu: 1, lookX: 1, lookY: 1 }
  }, context);
  const menuControllerCall = calls.at(-1);
  assert.deepEqual(axes.at(-1), [0, 0]);
  delete module._Build_WasmMove;
  assert.equal(menuControllerCall[0], 'controller');
  assert.ok(menuControllerCall[1] & (1 << 11), 'controller up must map to the native menu up key');
  assert.ok(menuControllerCall[1] & (1 << 14), 'controller right must map to the native menu right key');
  assert.ok(menuControllerCall[1] & (1 << 7), 'controller attack must map to the native menu advance key');
  assert.ok(menuControllerCall[1] & (1 << 10), 'controller menu must map to the native menu return key');
  assert.equal(menuControllerCall[2], 0, 'right-stick look must not move the native menu pointer');
  assert.equal(menuControllerCall[3], 0, 'right-stick look must not move the native menu pointer');
  assert.equal(menuControllerCall[4], 0, 'controller attack must not leak into gameplay mouse buttons in menus');
  nativeState = 1;
  adapter.controllerFrame({ actions: { attack: 1, jump: 1 } }, context);
  assert.deepEqual(calls.at(-1), ['controller', 0, 0, 0, 0], 'menu confirmation must not leak into gameplay');
  adapter.controllerFrame({ actions: {} }, context);
  adapter.controllerFrame({ actions: { reload: 1, weapon: 1, attack: 1 } }, context);
  assert.deepEqual(calls.slice(-2), [['key', 0x12, 1], ['controller', 1 << 7, 0, 0, 1]],
    'the X button must reach Open (E) and Y must use Inventory (Enter)');
  adapter.controllerFrame({ actions: {} }, context);
  assert.deepEqual(calls.slice(-2), [['key', 0x12, 0], ['controller', 0, 0, 0, 0]]);
  const forwardKey = { code: 'KeyW', preventDefault() {}, stopPropagation() {} };
  canvasEvents.get('keydown')(forwardKey);
  adapter.controllerFrame({ actions: { forward: 1 } }, context);
  adapter.controllerChanged({ activeIndex: null, selection: 'auto' }, context);
  assert.deepEqual(calls.at(-1), ['key', 0x11, 1], 'controller disconnect cannot release a held physical W');
  events.get('blur')();
  assert.deepEqual(calls.slice(-2), [['key', 0x11, 0], ['controller', 0, 0, 0, 0]], 'blur releases both input sources');
  const look = calls.length;
  for (let n = 0; n < 10; ++n) adapter.controllerFrame({ deltaMs: 4, actions: { lookX: 0.05 } }, context);
  assert.equal(calls.slice(look).reduce((total, frame) => total + frame[2], 0), 2,
    'small per-frame analog look must accumulate across browser frames');
  nativeState = 0;
  adapter.controllerChanged({ activeIndex: null, selection: 'disabled' }, context);
  assert.deepEqual(calls.at(-1), ['controller', 0, 0, 0, 0], 'disabling in a menu must release native controller state');
  nativeState = 1;
  if (isBlood) {
    const nativeSource = fs.readFileSync(path.join(sourceRoot, 'source/blood/src/blood.cpp'), 'utf8');
    const controlsSource = fs.readFileSync(path.join(sourceRoot, 'source/blood/src/controls.cpp'), 'utf8');
    assert.match(nativeSource, /gInputMode == INPUT_MODE_3[\s\S]*return 3;/,
      'Blood debrief must be an authoritative native state');
    assert.match(nativeSource, /gStartNewGame[\s\S]*return 4;/,
      'Blood New Game must publish native loading state');
    assert.match(nativeSource, /NBlood_WasmCaptureIntent[\s\S]*gStartNewGame != 0/,
      'Blood New Game must publish native capture intent');
    assert.match(nativeSource, /NBlood_WasmCaptureTarget[\s\S]*menuDifficulty[\s\S]*menuDifficultyCustom/,
      'Blood must identify stock and custom New Game actions before native dispatch');
    assert.match(nativeSource, /NBlood_WasmEnsureMenu[\s\S]*gGameMenuMgr\.Push\(&menuMainWithSave/,
      'Blood capture loss must synchronously open the native pause menu');
    assert.doesNotMatch(nativeSource, /document\.exitPointerLock/,
      'Blood native diagnostics must not compete with framework pointer-lock ownership');
    assert.match(fs.readFileSync(path.join(sourceRoot, 'source/build/src/sdlayer.cpp'), 'utf8'),
      /emscripten_get_pointerlock_status/,
      'Blood relative mouse mode must observe framework-owned pointer lock');
    assert.match(controlsSource, /#ifdef __EMSCRIPTEN__[\s\S]*gMouseAim = 1;/,
      'Blood pointer-lock input must keep vertical mouselook enabled');

    nativeState = 2;
    timers[0]();
    assert.equal(transitions.at(-1), 'paused');
    nativeState = 3;
    timers[0]();
    assert.equal(transitions.at(-1), 'debrief');
    nativeState = 4;
    assert.equal(adapter.readEngineState(), 'loading');
    assert.equal(adapter.readCaptureIntent(), true);

    nativeState = 0;
    nativeCaptureTarget = true;
    const newGameEvent = {
      code: 'Enter', ctrlKey: false, metaKey: false, altKey: false,
      stopPropagation() {}, preventDefault() {}
    };
    canvasEvents.get('keydown')(newGameEvent);
    assert.equal(adapter.readCaptureIntent(), true,
      'Blood difficulty Enter must publish trusted capture intent before the native frame');
    assert.equal(adapter.readEngineState(), 'loading',
      'Blood must retain capture through the native New Game transition');
    adapter.captureLost({}, context);
    assert.equal(adapter.readCaptureIntent(), false);

    nativeState = 0;
    nativeCaptureTarget = true;
    const bloodClickEvent = { type: 'pointerdown' };
    adapter.pointerButton({ button: 0, pressed: true, x: 400, y: 300 }, bloodClickEvent, context);
    assert.equal(adapter.readCaptureIntent(), true,
      'Blood difficulty click must publish trusted capture intent synchronously');
    assert.deepEqual(stateChanges.at(-1), { state: 'loading', capture: true, event: bloodClickEvent });
    assert.deepEqual(calls.slice(-2), [['pointerMove', 400, 300], ['pointerButton', 0, 1]]);

    nativeState = 1;
    transitions.push('menu');
    const event = { key: 'Enter' };
    events.get('keyup')(event);
    await Promise.resolve();
    assert.deepEqual(stateChanges.at(-1), { state: 'gameplay', capture: true, event });

    adapter.captureLost({}, context);
    assert.deepEqual(calls.at(-1), ['menu']);
    assert.equal(transitions.at(-1), 'paused');
    const menuCalls = calls.filter(call => call[0] === 'menu').length;
    nativeState = 1;
    now += 100;
    events.get('keydown')({ key: 'Escape' });
    adapter.captureLost({}, context);
    assert.equal(calls.filter(call => call[0] === 'menu').length, menuCalls,
      'Escape-triggered capture loss must not inject a second menu action');
  } else {
    const nativeSource = fs.readFileSync(path.join(sourceRoot, 'source/duke3d/src/game.cpp'), 'utf8');
    assert.match(nativeSource, /CONFIG_ReadSettings\(\);\s*OSD_Exec\("autoexec.cfg"\);\s*CONFIG_SetDefaultKeys\(keydefaults, true\);/,
      'Duke must fill missing defaults without resetting the saved keyboard layout');
    assert.match(nativeSource, /KeyboardKeys\[function\]\[0\] == scan \|\| ud\.config\.KeyboardKeys\[function\]\[1\] == scan/,
      'Duke control diagnostics must accept bindings restored in either slot');
    assert.match(nativeSource, /ud\.mouseaiming = 0;\s*g_myAimMode = 1;/,
      'Duke pointer-lock input must start with vertical mouselook enabled');
    // Text and physical scan states are separate native queues. Exercise the
    // real adapter handler with layout-resolved key values, not just key codes.
    const keyboard = (key, code, options = {}, type = 'keydown') => {
      const start = calls.length;
      let prevented = false, stopped = false;
      canvasEvents.get(type)({ key, code, ...options,
        preventDefault() { prevented = true; }, stopPropagation() { stopped = true; } });
      return { calls: calls.slice(start), prevented, stopped };
    };
    for (const [key, code, scan, options] of [
      ['t', 'KeyT', 0x14, {}], ['T', 'KeyT', 0x14, { shiftKey: true }],
      ['A', 'KeyA', 0x1e, {}], ['z', 'KeyY', 0x15, {}],
      [' ', 'Space', 0x39, {}], ['7', 'Digit7', 0x08, {}],
      ['!', 'Digit1', 0x02, { shiftKey: true }],
      ['t', 'KeyT', 0x14, { repeat: true }],
      ['Enter', 'Enter', 0x1c, {}], ['Escape', 'Escape', 0x01, {}],
      ['Backspace', 'Backspace', 0x0e, {}], ['Tab', 'Tab', 0x0f, {}]
    ]) {
      const ascii = { Enter: 13, Escape: 27, Backspace: 8, Tab: 9 }[key] || key.charCodeAt(0);
      const down = keyboard(key, code, options);
      assert.deepEqual(down.calls, [['text', ascii], ['key', scan, 1]]);
      assert.equal(down.prevented, true, 'prevent compatibility keypress duplication');
      assert.equal(down.stopped, true, 'keep SDL from duplicating scan delivery');
      assert.equal(document.documentElement.dataset.buildTextInput, `${ascii}:1`);
      assert.deepEqual(keyboard(key, code, options, 'keyup').calls, [['key', scan, 0]],
        'release must not insert a second character');
    }
    for (const options of [{ ctrlKey: true }, { metaKey: true }, { altKey: true }]) {
      const shortcut = keyboard('t', 'KeyT', options);
      assert.deepEqual(shortcut.calls, [['key', 0x14, 1]]);
      assert.equal(shortcut.prevented, false, 'browser shortcuts must keep their default action');
    }
    for (const [key, options] of [['t', { isComposing: true }], ['Dead', {}],
      ['é', {}], ['💾', {}], ['Unidentified', {}]]) {
      assert.deepEqual(keyboard(key, 'KeyT', options).calls, [['key', 0x14, 1]],
        'do not guess or truncate composition/non-ASCII text into the bitmap-font editor');
    }
    assert.deepEqual(keyboard('<', 'Unidentified'), {
      calls: [['text', 60]], prevented: true, stopped: true
    }, 'a resolved ASCII character does not require a recognized physical scan');
    const textHook = module._Build_WasmTextEvent;
    for (const result of [0, 2]) {
      module._Build_WasmTextEvent = code => { calls.push(['text', code]); return result; };
      const handled = keyboard('t', 'KeyT');
      assert.equal(handled.prevented, true, 'full FIFO or console routing must not trigger SDL fallback');
      assert.equal(document.documentElement.dataset.buildTextInput, `116:${result}`);
    }
    delete module._Build_WasmTextEvent;
    assert.deepEqual(keyboard('t', 'KeyT').calls, [['key', 0x14, 1]], 'older modules retain scan input');
    module._Build_WasmTextEvent = textHook;
    nativeState = 0;
    nativeMenuId = 110;
    const enterEvent = {
      code: 'Enter', ctrlKey: false, metaKey: false, altKey: false,
      stopPropagation() {}, preventDefault() {}
    };
    canvasEvents.get('keydown')(enterEvent);
    assert.equal(adapter.readCaptureIntent(), true, 'Duke difficulty selection must publish capture intent synchronously');
    assert.equal(adapter.readEngineState(), 'loading', 'Duke must remain loading until the native game becomes active');
    assert.deepEqual(calls.at(-1), ['key', 0x1c, 1]);

    nativeState = 1;
    timers[0]();
    assert.equal(adapter.readCaptureIntent(), true,
      'Duke launch intent must survive until the trusted pointer gesture can request pointer lock');
    adapter.inputCaptureChanged(true);
    assert.equal(adapter.readCaptureIntent(), false, 'successful pointer lock must consume Duke capture intent');

    nativeState = 2;
    const resumeEvent = {
      code: 'Escape', ctrlKey: false, metaKey: false, altKey: false,
      stopPropagation() {}, preventDefault() {}
    };
    canvasEvents.get('keydown')(resumeEvent);
    assert.equal(adapter.readCaptureIntent(), true, 'paused Escape must publish synchronous Resume intent');

    nativeState = 0;
    nativeMenuId = 110;
    const dukeClickEvent = { type: 'pointerdown' };
    adapter.pointerButton({ button: 0, pressed: true, x: 400, y: 300 }, dukeClickEvent, context);
    assert.equal(adapter.readCaptureIntent(), true, 'Duke difficulty click must publish trusted capture intent');
    assert.deepEqual(stateChanges.at(-1), { state: 'loading', capture: true, event: dukeClickEvent });
    assert.deepEqual(calls.slice(-2), [['pointerMove', 400, 300], ['pointerButton', 0, 1]]);

    nativeState = 1;
    adapter.captureLost();
    assert.deepEqual(calls.at(-1), ['menu']);
    assert.equal(adapter.readCaptureIntent(), false);

    adapter.inputCaptureChanged(false);
    nativeState = 0;
    const verify = { ...enterEvent, isTrusted: true };
    for (const [id, options] of [
      [300, {}], [1100, {}], [1000, { code: 'KeyN' }], [1000, { ctrlKey: true }],
      [1000, { shiftKey: true }], [1000, { isComposing: true }],
      [1000, { isTrusted: false }], [1000, { repeat: true }]
    ]) {
      nativeMenuId = id;
      const count = stateChanges.length;
      canvasEvents.get('keydown')({ ...verify, ...options });
      assert.equal(stateChanges.length, count, 'never acquire on slot selection, delete or cancel');
      assert.equal(adapter.readCaptureIntent(), false);
    }
    for (const code of ['Enter', 'KeyY']) {
      nativeMenuId = 1000;
      nativeState = 0;
      const event = { ...verify, code };
      const count = stateChanges.length;
      canvasEvents.get('keydown')(event);
      assert.equal(stateChanges.length, count + 1, 'load confirmation requests capture exactly once');
      assert.deepEqual(stateChanges.at(-1), { state: 'loading', capture: true, event });
      adapter.inputCaptureChanged(true);
      now += 3500;
      timers[0]();
      assert.equal(adapter.readEngineState(), 'loading', 'retain true state while textures load');
      assert.equal(adapter.readCaptureIntent(), true);
      nativeState = 1;
      timers[0]();
      assert.equal(adapter.readEngineState(), 'gameplay');
      assert.equal(adapter.readCaptureIntent(), false);
      adapter.inputCaptureChanged(false);
    }
    nativeState = 0;
    canvasEvents.get('keydown')(verify);
    nativeMenuId = 300;
    timers[0]();
    assert.equal(adapter.readEngineState(), 'menu', 'failed restore must not keep the menu locked');
    assert.equal(adapter.readCaptureIntent(), false);
    nativeState = 3;
    assert.equal(adapter.readEngineState(), 'debrief');
    module._Duke_WasmAdvanceReady = () => 0;
    canvasEvents.get('keydown')(verify);
    assert.equal(adapter.readCaptureIntent(), false, 'revealing statistics must not request gameplay input');
    module._Duke_WasmAdvanceReady = () => 1;
    canvasEvents.get('keydown')(verify);
    assert.equal(adapter.readEngineState(), 'loading');
    assert.equal(adapter.readCaptureIntent(), true);
    nativeState = 1;
    adapter.inputCaptureChanged(true);
    assert.equal(adapter.readEngineState(), 'gameplay');
    assert.equal(adapter.readCaptureIntent(), false);
    adapter.inputCaptureChanged(false);
  }
  nativeState = 0;
  nativeCaptureTarget = true;
  nativeMenuId = 110;
  const enter = { code: 'Enter', isTrusted: true, stopPropagation() {}, preventDefault() {} };
  canvasEvents.get('keydown')(enter);
  assert.equal(adapter.readCaptureIntent(), true);
  nativeMenuId = 100;
  nativeCaptureTarget = false;
  timers[0]();
  assert.equal(adapter.readEngineState(), 'menu', 'leaving difficulty cancels transition intent');
  assert.equal(adapter.readCaptureIntent(), false);
  nativeCaptureTarget = true;
  nativeMenuId = 110;
  canvasEvents.get('keydown')(enter);
  assert.equal(adapter.readEngineState(), 'loading');
  now += 31000;
  assert.equal(adapter.readCaptureIntent(), false, 'a denied or stalled transition must expire');
  assert.equal(adapter.readEngineState(), 'menu');
  canvasEvents.get('keydown')(enter);
  canvasEvents.get('keydown')({ ...enter, code: 'Escape' });
  assert.equal(adapter.readEngineState(), 'menu');
  assert.equal(adapter.readCaptureIntent(), false);
  assert.ok(timers.length, 'native state telemetry must remain active');
  timers[0]();
  assert.equal(document.documentElement.dataset[isBlood ? 'bloodControlsValid' : 'dukeControlsValid'], 'true');
  if (!isBlood) {
    assert.equal(document.documentElement.dataset.dukeMenuId, String(nativeMenuId));
    assert.equal(document.documentElement.dataset.dukeMenuEntry, '2');
    assert.match(source, /0\\s\+error/, 'Duke stderr routing must ignore a zero-error summary');
  } else {
    assert.match(source, /0\\s\+error/, 'Blood stderr routing must ignore a zero-error summary');
  }
  if (modernized) {
    module.pauseMainLoop = () => calls.push(['pause']);
    adapter.contextLost({}, context);
    assert.equal(adapter.readEngineState(), 'paused');
    assert.ok(calls.some(call => call[0] === 'pause'));
    adapter.contextRestored({}, context);
    assert.equal(transitions.at(-1), 'paused');
  } else {
    module.onAbort('runtime stopped');
    assert.equal(adapter.readEngineState(), 'crashed');
    assert.equal(transitions.at(-1), 'crashed');
  }
  assert.equal(context.elements.play.textContent, 'Reload game');
  await adapter.start(context);
  assert.equal(reloads, 1);
  assert.equal(calls.filter(call => call[0] === 'callMain').length, 1, 'never run a stale main loop twice');
}

(async () => {
  await exercise('blood');
  await exercise('blood', 'modernized');
  await exercise('blood', 'modernized', { query: '?profile=modernized' });
  await exercise('blood', 'modernized', { existingModernized: true });
  await exercise('blood', 'classic', { query: '?profile=unknown' });
  await exercise('blood', 'classic', { query: '?profile=__proto__' });
  await exercise('blood', 'modernized', { query: '?profile=modernized&campaign=cryptic&autostart=1' });
  await exercise('duke3d');
  await exercise('duke3d', 'modernized');
  await exercise('duke3d', 'modernized', { query: '?profile=modernized' });
  await exercise('duke3d', 'modernized', { existingModernized: true });
  await exercise('duke3d', 'classic', { query: '?profile=unknown' });
  await exercise('duke3d', 'classic', { query: '?profile=__proto__' });
  for (const variant of ['blood', 'duke3d']) {
    for (const exitMode of ['quit', 'quota', 'error', ...(variant === 'blood' ? ['restart'] : [])]) {
      await exercise(variant, 'classic', { exitMode });
    }
    for (const profile of ['classic', 'modernized']) {
      await exercise(variant, profile, { basePath: `/${variant}/` });
    }
  }
  console.log('Build-family state, capture, text/scan input, mount, display, profile, and manifest contracts passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
