#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const web = path.resolve(process.argv[2] || path.join(__dirname, '../web'));
const { bindBrowserAudio } = require('./bind-sdl');
const framework = require(path.join(process.env.WASM_FRAMEWORK_DIR || path.resolve(__dirname, '../../..', 'wasm-game-framework'),
  'dist/wasm-game-framework.js'));
const source = fs.readFileSync(path.join(web, 'game-adapter.js'), 'utf8');
const config = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game.json'), 'utf8'));
const dataManifest = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game-data.json'), 'utf8'));
const expectedFiles = {
  jill1: 28,
  jill2: 27,
  jill3: 34,
  jazz: 66,
  duke1: 55,
  duke2: 7,
  gta: 89,
  nfs: 360,
  simcity2000: 30
};
const expectedControllerKeys = {
  jill1: [304, 308, 13, 27, 110, 121, 118],
  jill2: [304, 308, 13, 27, 110, 121, 118],
  jill3: [304, 308, 13, 27, 110, 121, 118],
  jazz: [308, 32, 306, 304, 27, 13, 112, 110, 121],
  duke1: [306, 308, 13, 27, 114, 115],
  duke2: [306, 308, 13, 27, 110, 121],
  gta: [32, 306, 13, 122, 120, 9, 287, 286],
  nfs: [32, 13, 9, 27, 97, 122],
  simcity2000: [13, 27, 278, 279, 304, 306]
};
const forbiddenNormalCopy = /files?|data|cache|container|browser|mount|verif|director(?:y|ies)|folders?|paths?|legal|licen[cs]|copyright|warrant/i;

assert.equal(config.identity, false);
assert.equal(config.graphics, true);
assert.deepEqual(config.profiles.map(entry => entry.value), ['sharp', 'smooth']);
assert.equal(config.defaultProfile, 'sharp');
assert.equal(config.fps, false, 'the guest video clock is native');
assert.equal(config.dynamicQuality, false);
assert.equal(config.pointerLock, false);
assert.equal(config.menuCursor, 'none');
assert.equal(config.variants.simcity2000.menuCursor, 'native');
assert.equal(config.variants.nfs.pointerLock, true);
assert.equal(config.variants.nfs.menuCursor, 'native');
assert.ok(Object.entries(config.variants).every(([variant, value]) =>
  variant === 'nfs' || value.pointerLock !== true), 'only NFS requests relative pointer capture');
assert.equal(config.fullscreen, true);
assert.equal(config.displayMode, '4:3');
assert.equal(config.controller.mode, 'wasdMouse');
assert.equal(config.persistence.root, '/persistent/dosbox/{variant}');
assert.doesNotMatch(config.description, forbiddenNormalCopy,
  'suite ready copy must stay game-focused');
const persistenceRoots = new Set();
for (const [variant, value] of Object.entries(config.variants)) {
  assert.doesNotMatch(value.description, forbiddenNormalCopy,
    `${variant} ready copy must stay game-focused`);
  assert.ok(value.icon);
  assert.equal((value.controller || config.controller).mode, 'wasdMouse', variant);
  assert.ok(value.pwa?.icons?.length);
  const persistenceRoot = config.persistence.root.replace('{variant}', variant);
  assert.match(persistenceRoot, new RegExp(`/persistent/dosbox/${variant}$`));
  assert.ok(!persistenceRoots.has(persistenceRoot), `${variant} needs an isolated IDBFS root`);
  persistenceRoots.add(persistenceRoot);
  const manifest = dataManifest.variants[variant];
  assert.equal(manifest?.files.length, expectedFiles[variant], `${variant} has the curated file set`);
  assert.ok(manifest.executable);
  assert.ok(manifest.commands.includes(manifest.executable) ||
    manifest.commands.some(command => command.includes(manifest.executable)));
  assert.ok(manifest.commands.every(command => typeof command === 'string' && command.trim()));
  assert.ok(manifest.dosboxArguments.every(argument => typeof argument === 'string' && argument.trim()));
  assert.equal(new Set(manifest.files.map(file => file.key)).size, manifest.files.length);
  assert.equal(new Set(manifest.files.map(file => file.mountName || file.name)).size, manifest.files.length);
  for (const file of manifest.files) {
    assert.match(file.sha256, /^[a-f0-9]{64}$/);
    assert.ok(file.size > 0);
  }
}
assert.deepEqual(Object.keys(config.variants), Object.keys(expectedFiles));
assert.deepEqual(Object.keys(dataManifest.variants), Object.keys(expectedFiles));
assert.equal(persistenceRoots.size, 9);

async function exercise(variant, { existingSound, soundStatus = 200, sourceOverride = source, keyboardProbe, terminal, basePath = '/' } = {}) {
  const publicUrl = value => value.startsWith(basePath) && basePath !== '/'
    ? value : basePath + value.replace(/^\//, '');
  const transitions = [];
  const launches = [];
  const nativeInput = [];
  const loading = [];
  let createdPolicy;
  let loadedPolicy;
  let moduleOptions;
  let dirtyCount = 0;
  let saveCount = 0;
  let discarded = false;
  let resumed = 0;
  const audio = {
    state: 'suspended',
    resume() { resumed++; this.state = 'running'; return Promise.resolve(); }
  };
  const profiles = [];
  const canvasListeners = new Map();
  const documentListeners = new Map();
  const windowListeners = new Map();
  const persistenceRoot = `/persistent/dosbox/${variant}`;
  const home = '/dosbox-session';
  const gameRoot = `${home}/game`;
  const soundPath = `${gameRoot}/GTADOS/DIG.INI`;
  const files = new Map(existingSound === undefined ? [] : [[soundPath, existingSound]]);
  const configRoot = `${home}/.dosbox`;
  function element(type) {
    const listeners = new Map(), attributes = new Map();
    return {
      tagName: type.toUpperCase(), children: [], style: {}, listeners,
      addEventListener(name, listener) { listeners.set(name, listener); },
      setAttribute(name, value) { attributes.set(name, value); },
      getAttribute(name) { return attributes.get(name); },
      appendChild(child) { this.children.push(child); },
      focus() {
        if (document.activeElement === canvas) canvasListeners.get('blur')?.();
        document.activeElement = this;
      }
    };
  }
  const canvas = {
    setAttribute(name, value) { this[name] = value; },
    width: 640,
    height: 400,
    addEventListener(type, listener) { canvasListeners.set(type, listener); },
    focus() { document.activeElement = canvas; launches.push(['focus']); }
  };
  const nativeWrite = (stream, buffer) => {
    files.set(stream.path, buffer);
    launches.push(['write', stream.path, buffer.length]);
    return buffer.length;
  };
  const module = {
    FS: {
      chdir(directory) { launches.push(['chdir', directory]); },
      chmod(file, mode) { launches.push(['chmod', file, mode]); },
      writeFile(file, contents) { files.set(file, contents); launches.push(['writeFile', file, contents]); },
      analyzePath(file) { return { exists: files.has(file), path: file }; },
      stat(file) { return { size: files.get(file).byteLength, mtime: 0 }; },
      mkdirTree() {}, utime() {},
      open(path) { return { path }; },
      readdir() { return ['.', '..']; },
      readFile(file) { return files.get(file); },
      rename(from, to) { files.set(to, files.get(from)); files.delete(from); },
      unlink(file) { files.delete(file); },
      getPath(node) { return node.path; },
      close(stream) { if (stream.failed) throw new Error('close failed'); },
      write: nativeWrite
    },
    ccall(name, returnType, argumentTypes, arguments_) {
      launches.push(['ccall', name, returnType, Array.from(argumentTypes), Array.from(arguments_)]);
    },
    callMain(arguments_) {
      launches.push(['callMain', Array.from(arguments_)]);
      if (terminal === 'abort') {
        moduleOptions.onAbort('diagnostic');
        throw new Error('startup unwound after abort');
      }
      if (terminal === 'trap') throw new WebAssembly.RuntimeError('trap in main');
      throw 'unwind';
    },
    _DOSBox_WasmControllerKey(code, pressed) { nativeInput.push(['key', code, pressed]); },
    _DOSBox_WasmControllerMouse(x, y) { nativeInput.push(['mouse', x, y]); },
    _DOSBox_WasmControllerButton(button, pressed) { nativeInput.push(['button', button, pressed]); },
    _DOSBox_WasmCanvasWidth() { return terminal === 'empty' ? 0 : 640; },
    _DOSBox_WasmCanvasHeight() { return 400; }
  };
  const document = {
    visibilityState: 'visible',
    addEventListener(type, listener) { documentListeners.set(type, listener); },
    createElement: element,
    head: {
      appendChild(script) {
        assert.equal(script.src, basePath + 'dosbox.js');
        sandbox.createDosBoxModule = async options => {
          moduleOptions = options;
          assert.equal(options.dosboxAudioContext, audio);
          assert.equal(options.noInitialRun, true);
          Object.assign(module, options);
          bindBrowserAudio(module, {});
          return module;
        };
        queueMicrotask(script.onload);
      }
    }
  };
  const sandbox = {
    console, document, AudioContext: function () { return audio; }, WasmGameFramework: { publicUrl },
    addEventListener(type, listener) { windowListeners.set(type, listener); },
    setTimeout(callback) { callback(); return 1; },
    crypto: { subtle: { digest: async () => new ArrayBuffer(32) } },
    fetch: async request => {
      if (request === basePath + 'gta-sound.ini') return {
        ok: soundStatus === 200, status: soundStatus,
        text: async () => fs.readFileSync(path.join(web, 'gta-sound.ini'), 'utf8')
      };
      if (request === basePath + 'browser-pointer.conf') return {
        ok: true,
        text: async () => fs.readFileSync(path.join(web, 'browser-pointer.conf'), 'utf8')
      };
      assert.equal(request, basePath + 'wasm-game-data.json');
      return { ok: true, json: async () => dataManifest };
    }
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(sourceOverride, sandbox, { filename: 'game-adapter.js' });
  const adapter = sandbox.WasmGameAdapter;
  const context = {
    variant,
    config: config.variants[variant],
    elements: { canvas, runtime: element('section') },
    framework: {
      createOwnerDataSet(policy) { createdPolicy = policy; return policy; },
      async mountOwnerFiles(currentModule, data, options) {
        assert.equal(currentModule, module);
        assert.equal(data.policy, createdPolicy);
        assert.equal(options.root, gameRoot);
        assert.equal(options.reuseExisting, false, 'every retry uses freshly verified media');
        assert.equal(options.preservePaths, dataManifest.variants[variant].preservePaths === true);
        launches.push(['mount', options.root]);
      }
    },
    persistence: {
      root: persistenceRoot,
      async attach(FS, options) {
        assert.equal(FS, module.FS);
        assert.equal(options.root, persistenceRoot);
        launches.push(['attach', options.root]);
      },
      markDirty() { dirtyCount++; },
      discard() { discarded = true; },
      async save() { saveCount++; }
    },
    dataClient: {
      async load(policy, options) {
        loadedPolicy = policy;
        await assert.rejects(
          policy.files[0].validate({ arrayBuffer: async () => new ArrayBuffer(0) }),
          /failed SHA-256 verification/
        );
        options.onProgress({ phase: 'checking-cache', key: policy.files[0].key });
        options.onProgress({ phase: 'downloading', key: policy.files[0].key, received: 1, total: 2 });
        options.onProgress({ phase: 'restored', key: policy.files[0].key });
        return { policy, entries: policy.files.map(file => ({ policy: file })) };
      }
    },
    preferences: { values: () => ({ qualityProfile: 'smooth' }) },
    shell: {
      async resumeAudio() {},
      setDisplay(options) { profiles.push(options.pixelated); }
    },
    setLoading(...detail) { loading.push(detail); }, log() {},
    setEngineState(state) { transitions.push(state); },
    showRuntime(state) { transitions.push(state); }
  };

  assert.equal(adapter.readEngineState(), 'launcher');
  await adapter.init(context);
  const controls = context.elements.runtime.children[0].children;
  const modeButton = controls.find(control => control.getAttribute('aria-pressed') != null);
  const saveStatus = controls.find(control => control.getAttribute('role') === 'status');
  assert.ok(saveStatus.hidden);
  if (variant === 'nfs') {
    assert.match(context.config.description, /Showcase is unavailable/);
    assert.equal(controls[0].textContent, 'Return to launcher');
  }
  const hasMode = ['jill1', 'jill2', 'jill3', 'jazz', 'duke1', 'duke2'].includes(variant);
  assert.equal(Boolean(modeButton), hasMode, `${variant}: scope movement controls to six platformers`);
  if (hasMode) {
    assert.equal(modeButton.disabled, true, 'mode control must wait until the game starts');
    assert.equal(modeButton.type, 'button');
    assert.equal(modeButton.getAttribute('aria-pressed'), 'false');
    assert.match(modeButton.textContent, /Off/);
    assert.match(modeButton.title, /Arrow keys work in either mode/);
    assert.match(config.variants[variant].description, /Turn it off for menus and save names/);
  }
  const pending = adapter.start(context);
  assert.equal(resumed, 1, 'unlock audio synchronously in Play');
  assert.equal(adapter.readEngineState(), 'loading');
  adapter.controllerFrame({ actions: { forward: 1 } }, context);
  assert.equal(nativeInput.length, 0, 'discovery input must not reach the DOS guest during startup');
  if (variant === 'gta' && existingSound === undefined && soundStatus !== 200) {
    await assert.rejects(pending, /GTA sound configuration failed with HTTP 503/);
    assert.equal(adapter.readEngineState(), 'launcher');
    assert.ok(!launches.some(call => call[0] === 'callMain'));
    soundStatus = 200;
    await adapter.start(context);
    assert.equal(adapter.readEngineState(), 'menu');
    assert.equal(launches.filter(call => call[0] === 'attach').length, 1, 'retry must reuse the existing IDBFS mount');
    assert.equal(launches.filter(call => call[0] === 'callMain').length, 1);
    return;
  }
  // Bootstrap keeps Reload only if a terminal start resolves after the
  // crash state, rather than rejecting into the retryable Play path.
  await pending;
  if (terminal) {
    assert.deepEqual(transitions, ['loading', 'crashed']);
    assert.equal(adapter.readEngineState(), 'crashed');
    assert.ok(discarded);
    await assert.rejects(adapter.start(context), /Reload this game/);
    return;
  }
  assert.equal(canvas['data-dosbox-state'], 'guest-running');
  for (const type of ['keydown', 'pointerdown', 'wasm-game-framework-user-gesture']) {
    windowListeners.get('blur')();
    audio.state = 'suspended';
    windowListeners.get(type)({ isTrusted: true });
    assert.equal(audio.state, 'running', `${variant} must resume SDL audio on ${type}`);
  }
  assert.deepEqual(profiles, [false], 'apply the initial smooth scaling preference');
  adapter.preferencesChanged({ qualityProfile: 'sharp' }, context);
  assert.deepEqual(profiles, [false, true], 'apply display changes through the framework');
  assert.equal(createdPolicy.namespace, dataManifest.variants[variant].namespace);
  assert.deepEqual(createdPolicy.files.map(file => file.mountName),
    dataManifest.variants[variant].files.map(file => file.mountName || file.name));
  assert.equal(loadedPolicy, createdPolicy);
  moduleOptions.setStatus('Mounting owner data from cache');
  assert.doesNotMatch(loading.flat().join('\n'), forbiddenNormalCopy,
    'normal loading copy must remain title-focused');
  assert.equal(adapter.readEngineState(), 'menu');
  assert.equal(moduleOptions.keyboardListeningElement, canvas,
    'SDL must not capture keys used on HTML controls');
  if (hasMode) assert.equal(modeButton.disabled, false);
  if (keyboardProbe) await keyboardProbe({ canvasListeners, modeButton, module, adapter, context });
  const enterEvent = {
    code: 'Enter', repeat: false,
    stopImmediatePropagation() {}, preventDefault() {}
  };
  canvasListeners.get('keydown')(enterEvent);
  canvasListeners.get('keyup')(enterEvent);
  assert.deepEqual(nativeInput.slice(-2), [['key', 13, 1], ['key', 13, 0]],
    `${variant} must explicitly queue browser Enter into native DOSBox`);
  for (const [code, value] of [['ArrowLeft', 276], ['ArrowRight', 275], ['KeyA', 97], ['Backspace', 8]]) {
    const event = { ...enterEvent, code };
    canvasListeners.get('keydown')(event);
    canvasListeners.get('keyup')(event);
    assert.deepEqual(nativeInput.slice(-2), [['key', value, 1], ['key', value, 0]],
      `${variant} must forward ${code} press and release`);
  }
  checkKeyboardPolicy({ variant, adapter, context, canvasListeners, documentListeners, windowListeners,
    document, modeButton, nativeInput });
  const pointerStart = nativeInput.length;
  adapter.pointerMove({ captured: false, movementX: 20, movementY: 30 }, null, context);
  if (variant === 'nfs') {
    const mouseEvent = { ...enterEvent, button: 0 };
    let suppressed = 0;
    canvasListeners.get('mousemove')({ stopImmediatePropagation() { suppressed++; } });
    assert.equal(suppressed, 1, 'NFS must suppress the duplicate SDL DOM mouse path');
    const click = { isTrusted: true, button: 0, type: 'pointerup' };
    canvasListeners.get('pointerdown')(click);
    adapter.pointerButton(click, { ...click, isTrusted: false }, context);
    assert.equal(adapter.readCaptureIntent(), false, 'untrusted mouse input cannot request pointer lock');
    adapter.pointerButton(click, click, context);
    assert.equal(adapter.readCaptureIntent(), true, 'an NFS menu click grants one capture request');
    await Promise.resolve();
    assert.equal(adapter.readCaptureIntent(), false, 'capture intent expires with the event');
    document.pointerLockElement = canvas;
    adapter.inputCaptureChanged(true, context);
    canvasListeners.get('mousedown')(mouseEvent);
    canvasListeners.get('mouseup')(mouseEvent);
    assert.equal(nativeInput.length, pointerStart, 'the acquisition click must not select a native menu item');

    adapter.pointerMove({ captured: true, movementX: 0.6, movementY: -0.4 }, null, context);
    adapter.pointerMove({ captured: true, movementX: 0.6, movementY: -0.4 }, null, context);
    adapter.pointerMove({ captured: true, movementX: 0.1, movementY: -0.4 }, null, context);
    assert.deepEqual(nativeInput.slice(pointerStart), [['mouse', 1, 0], ['mouse', 0, -1]],
      'captured NFS motion must be queued once, retaining fractional deltas');
    canvasListeners.get('pointerdown')(click);
    canvasListeners.get('mousedown')(mouseEvent);
    canvasListeners.get('mousedown')(mouseEvent);
    canvasListeners.get('mouseup')(mouseEvent);
    assert.deepEqual(nativeInput.slice(-2), [['button', 0, 1], ['button', 0, 0]],
      'captured NFS button changes must be delivered exactly once');
    canvasListeners.get('mousedown')({ ...mouseEvent, button: 2 });
    adapter.controllerChanged({ connected: false });
    assert.deepEqual(nativeInput.at(-1), ['button', 1, 1], 'unplugging a pad cannot release the physical right button');
    canvasListeners.get('mouseup')({ ...mouseEvent, button: 2 });
    assert.deepEqual(nativeInput.at(-1), ['button', 1, 0]);

    canvasListeners.get('mousedown')(mouseEvent);
    canvasListeners.get('keydown')({ ...enterEvent, code: 'ArrowUp' });
    document.pointerLockElement = null;
    adapter.inputCaptureChanged(false, context);
    assert.deepEqual(nativeInput.slice(-4, -2), [['key', 273, 0], ['button', 0, 0]],
      'capture loss must release held NFS keys and buttons');
    adapter.captureLost({}, context);
    assert.deepEqual(nativeInput.slice(-2), [['key', 27, 1], ['key', 27, 0]],
      'capture loss must return control to the native pause/menu UI');
    const paused = nativeInput.length;
    adapter.captureLost({}, context);
    assert.equal(nativeInput.length, paused, 'repeated loss notification must not inject Escape twice');
    const released = nativeInput.length;
    canvasListeners.get('mousedown')(mouseEvent);
    adapter.pointerMove({ captured: false, movementX: 50, movementY: 60 }, null, context);
    adapter.pointerMove({ captured: true, movementX: 0.8, movementY: -0.8 }, null, context);
    assert.equal(nativeInput.length, released, 'released motion/buttons are ignored and capture loss clears fractional motion');
    adapter.inputCaptureChanged(false, context);
    adapter.inputCaptureChanged(true, context);
    canvasListeners.get('keydown')({ ...enterEvent, code: 'Escape' });
    canvasListeners.get('keyup')({ ...enterEvent, code: 'Escape' });
    const escaped = nativeInput.length;
    adapter.inputCaptureChanged(false, context);
    adapter.captureLost({}, context);
    assert.equal(nativeInput.length, escaped, 'a delivered Escape must not be doubled by capture loss');
  } else {
    adapter.pointerMove({ captured: true, movementX: 20, movementY: 30 }, null, context);
    adapter.inputCaptureChanged(false, context);
    assert.equal(nativeInput.length, pointerStart, `${variant}: NFS relative mouse policy must not leak`);
    if (variant === 'simcity2000') {
      const physical = { button: 0, stopImmediatePropagation() { assert.fail('normal mouse input must reach SDL'); } };
      canvasListeners.get('mousedown')(physical);
      adapter.controllerFrame({ actions: { jump: 1 } }, context);
      adapter.controllerChanged({ connected: false });
      assert.equal(nativeInput.length, pointerStart, 'a pad must not interrupt a real mouse drag');
      canvasListeners.get('mouseup')(physical);
      adapter.controllerFrame({ actions: { jump: 1 } }, context);
      let suppressed = 0;
      const overlapping = { button: 0, stopImmediatePropagation() { suppressed++; }, preventDefault() {} };
      canvasListeners.get('mousedown')(overlapping);
      canvasListeners.get('mouseup')(overlapping);
      assert.equal(suppressed, 2, 'a mouse click must not interrupt a gamepad drag');
      adapter.controllerChanged({ connected: false });
      assert.deepEqual(nativeInput.slice(pointerStart), [['button', 0, 1], ['button', 0, 0]]);
      canvasListeners.get('mousedown')(physical);
      windowListeners.get('mouseup')({ button: 0, target: document });
      assert.deepEqual(nativeInput.at(-1), ['button', 0, 0], 'release a drag ending outside the canvas');
    } else assert.ok(!canvasListeners.has('mousedown'), `${variant}: native SDL mouse input must remain installed`);
  }
  assert.deepEqual(transitions, ['loading', 'menu']);
  const invocation = launches.find(call => call[0] === 'callMain');
  assert.ok(invocation);
  const absolutePointer = variant === 'nfs' || variant === 'simcity2000';
  assert.deepEqual(invocation[1], [
    ...dataManifest.variants[variant].dosboxArguments,
    '-userconf',
    ...(absolutePointer ? ['-conf', '/browser-pointer.conf'] : []),
    '-conf', '/controller.conf',
    ...dataManifest.variants[variant].commands.flatMap(command => [
      '-c', command.replaceAll('/game', gameRoot)
    ])
  ]);
  const operations = launches.map(call => call[0]);
  assert.ok(operations.indexOf('attach') < operations.indexOf('mount'));
  assert.ok(operations.indexOf('mount') < operations.indexOf('callMain'));
  const configWrites = launches.filter(call => call[0] === 'writeFile');
  assert.deepEqual(configWrites.splice(configWrites.findIndex(call => call[1] === '/controller.conf'), 1)[0], ['writeFile', '/controller.conf', '[joystick]\njoysticktype=none\n'],
    'the final DOSBox override disables parallel SDL joystick polling');
  const seedSound = variant === 'gta' && existingSound === undefined;
  assert.deepEqual(configWrites, absolutePointer ? [[
    'writeFile', '/browser-pointer.conf', fs.readFileSync(path.join(web, 'browser-pointer.conf'), 'utf8')
  ]] : seedSound ? [[
    'writeFile', soundPath, fs.readFileSync(path.join(web, 'gta-sound.ini'), 'utf8')
  ]] : [], `${variant} must only apply its intended defaults`);
  if (variant === 'gta') {
    assert.equal(files.get(soundPath), existingSound ?? fs.readFileSync(path.join(web, 'gta-sound.ini'), 'utf8'));
    if (seedSound) {
      assert.match(files.get(soundPath), /^DRIVER\s+SB16\.DIG$/m);
      assert.ok(operations.indexOf('writeFile') < operations.indexOf('callMain'));
    }
  }
  if (absolutePointer) {
    assert.match(configWrites[0][2], /^autolock=false$/m);
    assert.match(configWrites[0][2], /^sensitivity=100$/m);
    assert.ok(operations.indexOf('writeFile') < operations.indexOf('callMain'));
  }
  assert.deepEqual(launches.find(call => call[0] === 'ccall'), [
    'ccall', 'DOSBox_WasmSetHome', null, ['string'], [home]
  ]);
  assert.ok(launches.some(call => call[0] === 'chdir' && call[1] === gameRoot));
  assert.equal(launches.filter(call => call[0] === 'chmod').length,
    dataManifest.variants[variant].files.length);
  assert.ok(launches.filter(call => call[0] === 'chmod').every(call =>
    call[1].startsWith(`${gameRoot}/`) && call[2] === 0o600));
  assert.ok(moduleOptions && moduleOptions.canvas === canvas);
  assert.equal(moduleOptions.locateFile('dosbox.wasm'), basePath + 'dosbox.wasm');
  assert.equal(moduleOptions.locateFile('/dosbox.wasm'), basePath + 'dosbox.wasm');
  assert.equal(moduleOptions.locateFile(basePath + 'dosbox.wasm'), basePath + 'dosbox.wasm');

  const configStream = { path: `${configRoot}/dosbox-0.74-3.conf` };
  const saveStream = { path: `${gameRoot}/SAVE.DAT` };
  const tempStream = { path: '/tmp/not-persistent' };
  module.FS.write(configStream, new Uint8Array(4));
  module.FS.write(saveStream, new Uint8Array(8));
  module.FS.write(tempStream, new Uint8Array(2));
  assert.equal(dirtyCount, 0, 'open writes cannot change IDBFS');
  assert.match(saveStatus.textContent, /Saving/);
  module.FS.close(tempStream);
  module.FS.close({ path: `${gameRoot}/READONLY.DAT` });
  saveStream.failed = true;
  assert.throws(() => module.FS.close(saveStream), /close failed/);
  await Promise.resolve();
  assert.match(saveStatus.textContent, /failed/);
  assert.equal(saveCount, 0, 'unmodified, temporary or failed closes must not commit a save');
  saveStream.failed = false;
  module.FS.write(saveStream, new Uint8Array(4));
  module.FS.close(saveStream);
  module.FS.close(configStream);
  await Promise.resolve();
  assert.equal(dirtyCount, 2, 'successful config and save closes mark IDBFS dirty');
  assert.ok(saveStatus.hidden);
  adapter.persistenceChanged({ dirty: true, lastError: 'quota' });
  assert.match(saveStatus.textContent, /sync failed/);
  adapter.persistenceChanged({ dirty: false });
  assert.ok(saveStatus.hidden);
  assert.equal(saveCount, 1, 'commit the final header and config in one sync after close');

  checkControllerPolicy({ variant, adapter, context, nativeInput, document, documentListeners });

  moduleOptions.onAbort('diagnostic stop');
  if (hasMode) assert.equal(modeButton.disabled, true);
  assert.equal(adapter.readEngineState(), 'crashed');
  assert.equal(transitions.at(-1), 'crashed');
  assert.ok(discarded, 'do not flush an aborted runtime over the last good save');
  await assert.rejects(adapter.start(context), /Reload this game/, 'a crashed runtime cannot be reused');
  const afterAbort = nativeInput.length;
  adapter.controllerFrame({ actions: { forward: 1, lookX: 1, jump: 1 }, deltaMs: 16 }, context);
  assert.equal(nativeInput.length, afterAbort, 'a crashed module cannot accept input');
}

function checkControllerPolicy({ variant, adapter, context, nativeInput, document, documentListeners }) {
  const pad = { index: 0, id: 'DOS fixture', mapping: 'standard', axes: [0, 0, 1, -1],
    buttons: Array.from({ length: 16 }, () => ({ value: 1, pressed: true })) };
  let next;
  const events = new EventTarget();
  const pads = [pad];
  const manager = framework.createControllerManager({
    ...config.controller, navigatorTarget: { getGamepads: () => pads }, eventTarget: events,
    requestAnimationFrame(callback) { next = callback; return 1; },
    cancelAnimationFrame() { next = null; },
    onFrame: frame => adapter.controllerFrame(frame, context),
    onChange: change => adapter.controllerChanged(change, context),
    now: () => 0
  });
  const expected = [273, 274, 275, 276, ...expectedControllerKeys[variant]].sort((a, b) => a - b);
  const checkKeys = (start, edge) => {
    const events = nativeInput.slice(start).filter(event => event[0] === 'key');
    assert.ok(events.every(event => event[2] === edge));
    assert.deepEqual(events.map(event => event[1]).sort((a, b) => a - b), expected,
      `${variant}: exactly one native key ${edge ? 'press' : 'release'} for every mapped action`);
    const buttons = nativeInput.slice(start).filter(event => event[0] === 'button');
    assert.deepEqual(buttons, variant === 'simcity2000' ? [['button', 0, edge], ['button', 1, edge]] : []);
  };
  let start = nativeInput.length;
  manager.start();
  checkKeys(start, 1);
  assert.ok(!nativeInput.slice(start).some(event => event[0] === 'mouse'), 'the initial zero-time frame must not move the cursor');
  start = nativeInput.length;
  next(20);
  assert.deepEqual(nativeInput.slice(start), variant === 'simcity2000' ? [['mouse', 10, -10]] : [],
    'a held pad must not repeat key edges');
  start = nativeInput.length;
  manager.select('disabled');
  checkKeys(start, 0);
  manager.select('auto');
  next(40);
  start = nativeInput.length;
  pad.connected = false;
  manager.refresh();
  checkKeys(start, 0);
  const second = { ...pad, index: 1, buttons: [{}, {}, { pressed: true, value: 1 }], axes: [], connected: true };
  pads.push(second);
  pad.connected = true;
  manager.select('disabled');
  start = nativeInput.length;
  next(60);
  assert.equal(nativeInput.length, start, 'both pads stay silent when disabled');
  manager.select(manager.state().controllers.find(p => p.index === 1).key);
  next(80);
  events.dispatchEvent(new Event('blur'));
  next(100);
  assert.deepEqual(nativeInput.slice(start), [['key', 13, 1], ['key', 13, 0]],
    'only the selected same-model pad reaches DOS and blur releases it');
  events.dispatchEvent(new Event('focus'));
  next(120);
  second.connected = false;
  next(140);
  next(160);
  assert.deepEqual(nativeInput.slice(start + 2), [['key', 13, 1], ['key', 13, 0]],
    'disconnecting a selected pad must not hand control to another held device');
  manager.stop();
  pad.connected = true;
  const button = index => framework.normalizeWasdMouseController({ buttons: { [index]: { value: 1 } } });
  const frame = actions => adapter.controllerFrame({ actions, deltaMs: 20 }, context);
  start = nativeInput.length;
  frame(button(2));
  frame({});
  assert.deepEqual(nativeInput.slice(start), [['key', 13, 1], ['key', 13, 0]], `${variant}: X must accept a native menu choice`);
  if (variant === 'nfs') {
    start = nativeInput.length;
    frame(button(5)); frame({}); frame(button(4)); frame({});
    frame(button(7)); frame({ forward: 0.5 }); frame({ forward: 0.3 });
    frame(button(6)); frame({});
    assert.deepEqual(nativeInput.slice(start), [97, 122, 273, 274].flatMap(code =>
      [['key', code, 1], ['key', code, 0]]), 'shift in both directions, throttle, brake and release hysteresis');
  }
  start = nativeInput.length;
  frame({ right: 1 });
  document.visibilityState = 'hidden';
  documentListeners.get('visibilitychange')();
  frame({ right: 1 });
  assert.deepEqual(nativeInput.slice(start), [['key', 275, 1], ['key', 275, 0]], 'hiding a game must release held inputs');
  document.visibilityState = 'visible';
}

function checkKeyboardPolicy({ variant, adapter, context, canvasListeners, documentListeners, windowListeners,
  document, modeButton, nativeInput }) {
  const dispatch = (type, code, extra = {}) => {
    let stopped = false, prevented = false;
    canvasListeners.get(type)({ code, repeat: false, ...extra,
      stopImmediatePropagation() { stopped = true; }, preventDefault() { prevented = true; }
    });
    assert.ok(stopped && prevented, `${variant}: ${type} ${code} must not fall through to SDL`);
  };
  const down = (code, extra) => dispatch('keydown', code, extra);
  const up = code => dispatch('keyup', code);
  const tap = code => { down(code); up(code); };
  const equalSince = (index, expected, why) => assert.deepEqual(nativeInput.slice(index), expected, `${variant}: ${why}`);
  const keys = [['KeyW', 119, 273], ['KeyA', 97, 276], ['KeyS', 115, 274], ['KeyD', 100, 275]];
  for (const [physical, value] of keys) {
    const index = nativeInput.length;
    tap(physical);
    equalSince(index, [['key', value, 1], ['key', value, 0]], 'original mode must preserve WASD letters');
  }
  for (const [left, right, value] of [
    ['ShiftLeft', 'ShiftRight', 304], ['ControlLeft', 'ControlRight', 306],
    ['AltLeft', 'AltRight', 308], ['Enter', 'NumpadEnter', 13]
  ]) {
    const index = nativeInput.length;
    down(left); down(right); up(left);
    equalSince(index, [['key', value, 1]], 'physical aliases must keep their own ownership');
    up(right);
    equalSince(index, [['key', value, 1], ['key', value, 0]], 'last physical alias releases the DOS key');
  }
  let index = nativeInput.length;
  down('KeyS'); down('KeyS'); down('KeyS', { repeat: true }); up('KeyS'); up('KeyS');
  equalSince(index, [['key', 115, 1], ['key', 115, 0]], 'repeats, duplicates and unmatched releases are consumed');
  const controller = actions => adapter.controllerFrame({ actions, deltaMs: 20 }, context);
  for (const keyboardReleasesFirst of [true, false]) {
    index = nativeInput.length;
    down('ArrowUp'); controller({ forward: 1 });
    if (keyboardReleasesFirst) up('ArrowUp');
    else adapter.controllerChanged({ connected: false });
    equalSince(index, [['key', 273, 1]], 'keyboard and controller must not release each other');
    if (keyboardReleasesFirst) adapter.controllerChanged({ connected: false });
    else up('ArrowUp');
    equalSince(index, [['key', 273, 1], ['key', 273, 0]], 'last input source releases the DOS key');
  }
  if (modeButton) {
    const toggle = () => modeButton.listeners.get('click')();
    toggle();
    assert.equal(modeButton.getAttribute('aria-pressed'), 'true');
    assert.match(modeButton.textContent, /On/);
    assert.equal(document.activeElement, context.elements.canvas, 'mode toggle restores game focus');
    for (const [physical, , value] of keys) {
      index = nativeInput.length;
      tap(physical);
      equalSince(index, [['key', value, 1], ['key', value, 0]], 'WASD mode must send native arrow keys');
    }
    for (const [physical, value] of [['ArrowUp', 273], ['ArrowDown', 274], ['ArrowLeft', 276], ['ArrowRight', 275],
      ['KeyQ', 113], ['Digit9', 57], ['Backspace', 8], ['Tab', 9], ['Escape', 27]]) {
      index = nativeInput.length;
      tap(physical);
      equalSince(index, [['key', value, 1], ['key', value, 0]], 'WASD mode must preserve other keys and arrows');
    }
    for (const first of ['KeyW', 'ArrowUp']) {
      const second = first === 'KeyW' ? 'ArrowUp' : 'KeyW';
      index = nativeInput.length;
      down(first); down(second); up(first);
      equalSince(index, [['key', 273, 1]], 'W and Up must not release each other');
      up(second);
      equalSince(index, [['key', 273, 1], ['key', 273, 0]], 'last movement alias releases Up');
    }
    index = nativeInput.length;
    down('KeyW'); toggle();
    equalSince(index, [['key', 273, 1], ['key', 273, 0]], 'mode change releases the original translated key');
    down('KeyW', { repeat: true }); up('KeyW');
    equalSince(index, [['key', 273, 1], ['key', 273, 0]], 'held key must not turn into text after switching modes');
    assert.equal(modeButton.getAttribute('aria-pressed'), 'false');
    index = nativeInput.length;
    for (const physical of ['KeyW', 'KeyA', 'KeyS', 'KeyD', 'Digit9', 'Digit0', 'Digit6', 'Backspace', 'Digit6', 'Enter']) tap(physical);
    equalSince(index, [119, 97, 115, 100, 57, 48, 54, 8, 54, 13].flatMap(value => [
      ['key', value, 1], ['key', value, 0]
    ]), 'switching off restores save-name characters, Backspace and Enter');
    index = nativeInput.length;
    down('KeyA'); toggle(); up('KeyA');
    equalSince(index, [['key', 97, 1], ['key', 97, 0]], 'switching on releases a held letter without a phantom arrow');
    index = nativeInput.length;
    down('KeyW'); down('ShiftLeft'); down('Tab', { shiftKey: true });
    equalSince(index, [['key', 273, 1], ['key', 304, 1], ['key', 273, 0], ['key', 304, 0]],
      'Shift+Tab releases movement/modifiers and never sends Tab to DOS');
    assert.equal(document.activeElement, modeButton, 'Shift+Tab must reach the visible control');
    let prevented = false;
    modeButton.listeners.get('keydown')({ code: 'Escape', preventDefault() { prevented = true; } });
    assert.ok(prevented);
    assert.equal(document.activeElement, context.elements.canvas, 'Escape leaves controls without a native menu action');
    for (const loss of ['blur', 'window-blur', 'visibilitychange']) {
      index = nativeInput.length;
      down('KeyW'); down('ArrowUp'); down('KeyD');
      if (loss === 'blur') canvasListeners.get('blur')();
      else if (loss === 'window-blur') windowListeners.get('blur')();
      else {
        document.visibilityState = 'hidden';
        documentListeners.get('visibilitychange')();
        document.visibilityState = 'visible';
      }
      for (const code of ['KeyW', 'ArrowUp', 'KeyD']) up(code);
      equalSince(index, [['key', 273, 1], ['key', 275, 1], ['key', 273, 0], ['key', 275, 0]],
        `${loss} releases held movement exactly once`);
    }
    toggle();
    assert.equal(modeButton.getAttribute('aria-pressed'), 'false');
  } else {
    index = nativeInput.length;
    down('Tab', { shiftKey: true }); up('Tab');
    equalSince(index, [['key', 9, 1], ['key', 9, 0]], 'platformer focus shortcut must not leak to other games');
  }
}

if (require.main === module) (async () => {
  const { adapterForImage } = require('./adapter-for-image');
  const suite = fs.readFileSync(path.join(__dirname, '../web/game-adapter.js'), 'utf8');
  const common = adapterForImage(suite, 'jill1');
  assert.notEqual(common, suite);
  assert.ok(source === common || source === suite, 'tested adapter must match the source or a standalone package');
  assert.doesNotMatch(common, /watchNfsSurface|stopSurfaceWatch|surfaceUnlockUntil/);
  assert.equal(adapterForImage(suite, 'suite'), suite);
  assert.throws(() => adapterForImage(suite, 'typo'), /Unknown DOSBox variant/);
  assert.throws(() => adapterForImage(common, 'nfs'), /Unexpected DOSBox adapter/);
  assert.throws(() => adapterForImage(suite.replace('function watchNfsSurface', 'function changed'), 'jazz'),
    /Review changes/);
  for (const variant of Object.keys(config.variants)) {
    const packaged = adapterForImage(suite, variant);
    assert.equal(packaged, variant === 'nfs' ? suite : common, variant);
    await exercise(variant, { sourceOverride: packaged });
  }
  for (const variant of Object.keys(config.variants)) await exercise(variant, { basePath: `/${variant}/` });
  await exercise('gta', { existingSound: 'DEVICE None\nDRIVER NULL\n' });
  await exercise('gta', { existingSound: '' });
  await exercise('gta', { soundStatus: 503 });
  for (const variant of Object.keys(config.variants)) {
    for (const terminal of ['abort', 'trap', 'empty']) await exercise(variant, { terminal });
  }
  for (const [name, original, replacement, expected] of [
    ['missing movement translation', 'runtime.wasd ? (wasdKeys[event.code] || original) : original',
      'original', /WASD mode must send native arrow keys/],
    ['blanket letter remap', 'runtime.wasd ? (wasdKeys[event.code] || original) : original',
      '(wasdKeys[event.code] || original)', /must forward KeyA/],
    ['unowned alias release', 'if (wasDown !== isDown) nativeKey(code, isDown);',
      'nativeKey(code, pressed);', /physical aliases must keep their own ownership/],
    ['held key across toggle', 'if (button.disabled) return;\n      releaseKeyboard();',
      'if (button.disabled) return;', /mode change releases the original translated key/]
  ]) {
    const changed = source.replace(original, replacement);
    assert.notEqual(changed, source, `${name}: negative control must alter the real adapter`);
    await assert.rejects(exercise('jill1', { sourceOverride: changed }), expected, name);
  }
  const oldRepeat = source.replace("if (!original || runtime.state !== 'guest-running') return;",
    "if (!original || runtime.state !== 'guest-running' || (pressed && event.repeat)) return;");
  assert.notEqual(oldRepeat, source);
  await assert.rejects(exercise('jill1', { sourceOverride: oldRepeat }), /must not fall through to SDL/);
  console.log('DOSBox adapter persistence, controller, loading, guest state, audio, abort, display, and PWA contracts passed for 9 variants');
  console.log('WASD/typing policy, physical/controller ownership, focus/repeat cleanup and 5 negative controls passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});

module.exports = { exercise };
