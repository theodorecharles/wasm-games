import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import vm from 'node:vm';
import { spawnSync } from 'node:child_process';
import { runtimeIcon, runtimeManifest } from '../scripts/generate-runtime-manifest.mjs';
import { withEpisodeRuntime } from '../scripts/stage-side-controller.mjs';

const read = name => fs.readFileSync(new URL('../' + name, import.meta.url), 'utf8');

// Match just the reviewed SDK expressions. No generated launcher or real
// game binary is needed to exercise the emitted branches.
const episodeLauncher = `
  function open(filename, jsflags, handle = 0) {
    filename = PATH.normalize(filename);
    return 1;
  }
  function fetchBinary(url, xhr) {
    return new Uint8Array(/** @type{!ArrayBuffer} */(xhr.response));
  }
  function header(binary) {
    var int32View = new Uint32Array(new Uint8Array(binary.subarray(0, 24)).buffer);
        var magicNumberFound = int32View[0] == 0x6d736100;
    return magicNumberFound;
  }
  function init($0) { SDL2.audioContext = new AudioContext(); }
  function render(e, $2, $3) {
    SDL2.audio.currentOutputBuffer = e['outputBuffer']; dynCall('vi', $2, [$3]);
  }
  function copy(channelData, c, buf = 0, numChannels = 2) {
    for (let j = 0; j < channelData.length; j++) {
      channelData[j] = HEAPF32[buf + (j*numChannels + c)];
    }
  }
  ({ open, fetchBinary, header, init, render, copy });
`;

test('episode relinks preserve local library lookup, read errors and module boundaries', async () => {
  const scope = {
    PATH: { normalize: name => name }, LDSO: { loadedLibsByName: {} },
    sharedModules: {}, preloadedWasm: {}, HEAPU32: new Uint32Array(8),
    findLibraryFS: () => false, dlSetError: msg => { scope.reason = msg; },
    failIf: (condition, msg) => { if (condition) throw Error(msg); }
  };
  const { open, fetchBinary, header } = vm.runInNewContext(withEpisodeRuntime(episodeLauncher), scope);
  for (const file of ['libsourcevr.so', 'libvideo_bink.so', 'libvideo_webm.so', 'libstdshader_dbg.so',
    'libstdshader_dx6.so', 'libstdshader_dx7.so', 'libstdshader_dx8.so']) {
    assert.equal(open(file, {}), 0);
    assert.ok(scope.reason.endsWith(file));
    await assert.rejects(open(file, {loadAsync: true}), /Optional library/);
    for (const table of [scope.LDSO.loadedLibsByName, scope.sharedModules, scope.preloadedWasm]) {
      table[file] = {};
      assert.equal(open(file, {}), 1);
      delete table[file];
    }
  }
  assert.equal(open('libclient.so', {}), 1);
  scope.HEAPU32[7] = 1;
  assert.equal(open('libsourcevr.so', {}), 1);
  scope.HEAPU32[7] = 0;
  scope.findLibraryFS = () => true;
  assert.equal(open('libsourcevr.so', {}), 1);
  assert.throws(() => fetchBinary('example.so', {status: 404}), /HTTP 404.*example.so/);
  const data = Uint8Array.from([99,0,97,115,109,1,0,0,0]);
  assert.equal(header(fetchBinary('ok', {status: 200, response: data.buffer}).subarray(1)), true);
  assert.equal(header(data), false);
  assert.throws(() => header(data.subarray(2)), /truncated/);
  assert.throws(() => withEpisodeRuntime(episodeLauncher.replace('PATH.normalize', 'other')), /count/);
});

test('episode audio retains channel order and the SDL callback and reports timing gaps', () => {
  const calls = [], options = [], dataset = {}, SDL2 = { audio: {} };
  const scope = {
    SDL2, document: {documentElement: {dataset}},
    HEAPF32: [1, -1, NaN, Infinity, 1.5, -2, .25, -.75],
    dynCall: (sig, fn, args) => calls.push([sig, fn, ...args]),
    AudioContext: class {
      constructor(o) { options.push(o?.latencyHint); this.sampleRate = 48000; }
    }
  };
  const { init, render, copy } = vm.runInNewContext(withEpisodeRuntime(episodeLauncher), scope);
  init(1);
  init(0);
  assert.deepEqual(options, [undefined, 'balanced']);
  const left = Array(4), right = Array(4);
  copy(left, 0); copy(right, 1);
  assert.deepEqual(left, [.95, 0, .9999, .25 * .95]);
  assert.deepEqual(right, [-.95, 0, -.9999, -.75 * .95]);
  const outputBuffer = {length: 2048};
  for (const playbackTime of [0, 2048 / 48000, (4096 + 256) / 48000, NaN])
    render({playbackTime, outputBuffer}, 22, 73);
  assert.equal(SDL2.audio.currentOutputBuffer, outputBuffer);
  assert.deepEqual(calls, Array(4).fill(['vi', 22, 73]));
  assert.deepEqual(dataset, {sourceAudioRate: '48000', sourceAudioCallbacks: '3', sourceAudioMaxLateFrames: '256'});
  scope.AudioContext = class { constructor(o) { if (o) throw new TypeError('unsupported'); } };
  assert.doesNotThrow(() => init(0));
  scope.AudioContext = class { constructor() { throw Error('device error'); } };
  assert.throws(() => init(0), /device error/);
});

test('all four packaged Source games expose the supported launcher options', () => {
  const config = JSON.parse(read('web/wasm-game.json'));
  const icons = new Set();
  for (const variant of ['hl2', 'portal', 'episodic', 'ep2', 'lostcoast']) {
    const game = runtimeManifest(config, variant);
    assert.equal(game.controller.mode, 'wasdMouse');
    assert.deepEqual(game.profiles.map(p => p.value), variant !== 'portal'
      ? ['default', 'quality', 'ultra', 'performance'] : ['default', 'quality', 'performance']);
    if (variant !== 'portal') {
      for (const key of ['displayMode', 'nativeManaged', 'pointerWidth', 'pointerHeight']) {
        assert.equal(game.variants[variant][key], game[key]);
      }
      assert.equal(game.displayMode, 'dynamic');
      assert.equal(game.nativeManaged, true);
      assert.equal(game.pointerWidth, null);
      assert.equal(game.pointerHeight, null);
      assert.equal(game.syncBackbuffer, false);
      assert.ok(game.fpsTargets.includes(120));
    } else {
      assert.equal(game.displayMode, '16:9');
      assert.equal(game.nativeManaged, false);
      assert.equal(game.pointerWidth, 1280);
      assert.equal(game.pointerHeight, 720);
    }
    assert.ok(game.fpsTargets.includes(game.defaultFps));
    for (const key of ['graphics', 'advanced', 'fps', 'identity', 'fullscreen']) assert.equal(game[key], true);
    assert.equal(game.dynamicQuality, true);
    assert.equal(game.defaultDynamicQuality, false);
    assert.deepEqual(game.pwa, game.variants[variant].pwa);
    const icon = runtimeIcon(variant);
    if (variant === 'episodic' || variant === 'ep2' || variant === 'lostcoast') {
      const key = variant === 'lostcoast' ? 'lostcoast' : 'episode';
      assert.equal(icon, null);
      assert.equal(game.icon, '/' + key + '-icon.png');
      assert.equal(game.variants[variant].icon, game.icon);
      assert.equal(game.background, '/' + key + '-background.png');
      assert.equal(game.variants[variant].background, game.background);
      assert.deepEqual(game.pwa.icons, [{src:game.icon, sizes:'512x512', type:'image/png', purpose:'any'}]);
      assert.doesNotMatch(JSON.stringify(game), /icon\.svg/);
      continue;
    }
    assert.ok(game.pwa.icons.some(icon => icon.src === '/icon.svg' && icon.sizes === 'any'));
    assert.match(icon, /viewBox="0 0 512 512"/);
    assert.ok(!icons.has(icon)); icons.add(icon);
  }
});

function controllerEvents() {
  const events = [];
  const heap = new Uint8Array(new SharedArrayBuffer(256));
  let stack = 256;
  const scope = {
    Module: {}, HEAPU8: heap, HEAP32: new Int32Array(heap.buffer), HEAPF32: new Float32Array(heap.buffer),
    stackSave: () => stack, stackAlloc: bytes => (stack -= bytes), stackRestore: old => { stack = old; },
    wasmExports: { SDL_PushEvent(address) {
      assert.equal(address, 200);
      events.push(Buffer.from(heap.subarray(address, address + 56)));
      return 1;
    } }
  };
  vm.runInNewContext(read('scripts/side-module-pre.js'), scope);
  const send = scope.Module.sourceWasmControllerInput;
  assert.ok(send('key', 26, true));
  assert.ok(send('key', 26, false));
  assert.ok(send('key', 224, true));
  assert.ok(send('motion', 0, false, 640, 360, -19, 14));
  assert.ok(send('button', 3, true, 310, 111));
  assert.ok(send('button', 3, false, 310, 111));
  assert.ok(send('wheel', -1));
  assert.equal(send('invalid'), false);
  scope.wasmExports.SDL_PushEvent = () => { throw Error('queue'); };
  assert.throws(() => send('key', 26, false), /queue/);
  assert.equal(stack, 256);
  return events;
}

test('native input packets reuse the wasm32 stack and never dispatch DOM events', () => {
  const events = controllerEvents();
  assert.deepEqual(events.map(e => e.readUInt32LE()), [0x300, 0x301, 0x300, 0x400, 0x401, 0x402, 0x403]);
  assert.equal(events[0].readInt32LE(16), 26);
  assert.equal(events[2].readInt32LE(20), 0x40000000 | 224);
  assert.equal(events[3].readInt32LE(28), -19);
  assert.equal(events[4][16], 3);
  assert.equal(events[6].readInt32LE(20), -1);
  assert.equal(events[6].readFloatLE(32), -1);
});

test('only the worker owning the transferred surface reports WebGL loss once', () => {
  const self = new EventTarget(), surface = new EventTarget(), messages = [];
  vm.runInNewContext(read('scripts/side-module-pre.js'), {
    ENVIRONMENT_IS_PTHREAD: true, Module: {}, self, postMessage: message => messages.push(message)
  });
  const run = () => self.dispatchEvent(new MessageEvent('message', { data: {
    cmd: 'run', offscreenCanvases: { canvas: { offscreenCanvas: surface } }
  }}));
  run(); run();
  const event = new Event('webglcontextlost', { cancelable: true });
  surface.dispatchEvent(event);
  assert.equal(event.defaultPrevented, true);
  surface.dispatchEvent(new Event('webglcontextlost'));
  assert.deepEqual(JSON.parse(JSON.stringify(messages)), [
    { cmd: 'callHandler', handler: 'sourceWasmGraphicsLost', args: [] }
  ]);
});

test('real SDL 2 pushes and consumes each generated event', t => {
  const flags = spawnSync('pkg-config', ['--cflags', '--libs', 'sdl2'], { encoding: 'utf8' });
  if (flags.status !== 0 || spawnSync('cc', ['--version']).status !== 0) return t.skip('SDL 2 development headers or cc unavailable');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'source-sdl-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const check = path.join(dir, 'check');
  const compile = spawnSync('cc', ['-x', 'c', '-', '-o', check, ...flags.stdout.trim().split(/\s+/)], {
    encoding: 'utf8', input: `
      #include <assert.h>
      #include <stdio.h>
      #include <SDL.h>
      int main(void) {
        SDL_Event event;
        assert(sizeof(event) == 56);
        assert(SDL_Init(SDL_INIT_EVENTS) == 0);
        while (fread(&event, sizeof(event), 1, stdin)) {
          if (event.type == SDL_MOUSEWHEEL) assert(event.wheel.y == -1);
          assert(SDL_PushEvent(&event) == 1);
        }
        #define NEXT(kind) assert(SDL_PollEvent(&event) && event.type == kind)
        NEXT(SDL_KEYDOWN); assert(event.key.keysym.scancode == SDL_SCANCODE_W && event.key.keysym.sym == SDLK_w && event.key.state == SDL_PRESSED);
        NEXT(SDL_KEYUP); assert(event.key.state == SDL_RELEASED);
        NEXT(SDL_KEYDOWN); assert(event.key.keysym.sym == SDLK_LCTRL);
        NEXT(SDL_MOUSEMOTION); assert(event.motion.x == 640 && event.motion.y == 360 && event.motion.xrel == -19 && event.motion.yrel == 14);
        NEXT(SDL_MOUSEBUTTONDOWN); assert(event.button.button == SDL_BUTTON_RIGHT && event.button.x == 310 && event.button.y == 111);
        NEXT(SDL_MOUSEBUTTONUP); assert(event.button.state == SDL_RELEASED);
        NEXT(SDL_MOUSEWHEEL);
        // sdl2-compat translates through SDL 3, retaining only preciseY.
        #if SDL_VERSION_ATLEAST(2, 0, 18)
          assert(event.wheel.preciseY == -1);
        #else
          assert(event.wheel.y == -1);
        #endif
        SDL_Quit();
        return 0;
      }
    `
  });
  assert.equal(compile.status, 0, compile.stderr);
  const result = spawnSync(check, [], { input: Buffer.concat(controllerEvents()), cwd: dir });
  assert.equal(result.status, 0, result.stderr.toString());
});
