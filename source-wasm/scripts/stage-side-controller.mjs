#!/usr/bin/env node
// Upgrade the pre-js in the reviewed Emscripten 4.0.9 launchers without
// relinking or modifying any private native artifact in place.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { Script } from 'node:vm';
import { pathToFileURL } from 'node:url';

const digest = value => createHash('sha256').update(value).digest('hex');
const launchers = new Set([
  'ed28a7c636b6fdc2225c68e353bfe3f581c6fa4fba1c2f09d03e228648143efb',
  'b6d69e2a12136a206bf8873227269759cb2225e218fdbf6f5536d329caa96c6a'
]);
const expectedWasm = '1c093647ef671d4b4b245368c641a2fcbcdd2a57bbf53af83e356e206ba8899f';

// Instrument just the side-module import getter, never the global SDL export
// or the shared symbol table. A different SDK layout must be reviewed first.
export function withFrameCounter(source) {
  const marker = /(if \(prop in wasmImports && !wasmImports\[prop\]\.stub\) \{\s*(?:\/\/[^\n]*\s*)?var res = wasmImports\[prop\];\s*)return res;/g;
  if ((source.match(marker) || []).length !== 1 || !source.includes("Module['sourceWasmObserveSwap'] =")) {
    throw new Error('Unexpected side module import dispatch. Review the native frame clock hook.');
  }
  const patched = source.replace(marker, "$1return prop === 'SDL_GL_SwapWindow' && ENVIRONMENT_IS_PTHREAD ? Module['sourceWasmObserveSwap'](res) : res;");
  new Script(patched);
  return patched;
}

function once(text, needle, replacement) {
  const pieces = text.split(needle);
  if (pieces.length !== 2) throw new Error('Review failed, unexpected count for ' + needle);
  return pieces.join(replacement);
}

// Apply the shared HL2 runtime fixes to fresh Emscripten 4.0.9 output.
// Keep them in the build so a relink cannot silently drop the SDL changes.
export function withEpisodeRuntime(before) {
  // Optional shaders and media backends are absent in the HL2 packages.
  // Respect the loader's local, shared and preloaded alternatives.
  // Reject before allocating a DSO so a second probe cannot see a stale handle.
  const normalize = 'filename = PATH.normalize(filename);';
  let js = once(before, normalize, normalize + `
      if (/^lib(?:sourcevr|video_(?:bink|webm)|stdshader_(?:dbg|dx[678]))\\.so$/.test(filename) &&
          !LDSO.loadedLibsByName[filename] && !sharedModules[filename] && !preloadedWasm[filename] &&
          !HEAPU32[(handle + 28) >> 2] && !findLibraryFS(filename)) {
        const reason = 'Optional library is absent from this Source package: ' + filename;
        if (jsflags.loadAsync) return Promise.reject(new Error(reason));
        dlSetError(reason);
        return 0;
      }`);
  // Preserve actual errors for other missing, misrouted and truncated files.
  const workerRead = 'return new Uint8Array(/** @type{!ArrayBuffer} */(xhr.response));';
  js = once(js, workerRead, `if (xhr.status < 200 || xhr.status >= 300) {
        throw new Error('HTTP ' + xhr.status + ' reading binary ' + url);
      }
      ` + workerRead);
  js = once(js, `var int32View = new Uint32Array(new Uint8Array(binary.subarray(0, 24)).buffer);
        var magicNumberFound = int32View[0] == 0x6d736100;`,
    `failIf(binary.byteLength < 8, 'truncated WebAssembly module');
        var magicNumberFound = new DataView(binary.buffer, binary.byteOffset, 4).getUint32(0, true) == 0x6d736100;`);

  // Keep SDL's fixed S16 stereo callback, sample count and conversion path.
  // Let the browser choose the device sample rate. A balanced latency hint
  // gives the renderer scheduling margin without changing SDL queue sizes.
  js = once(js, 'SDL2.audioContext = new AudioContext();', `if ($0) { SDL2.audioContext = new AudioContext(); }
    else {
      try { SDL2.audioContext = new AudioContext({ latencyHint: 'balanced' }); }
      catch (error) {
        if (!['TypeError', 'NotSupportedError'].includes(error?.name)) throw error;
        SDL2.audioContext = new AudioContext();
      }
    }`);
  // SRC interpolation can overshoot after SDL converts signed PCM to float.
  // Reserve 0.45 dB of headroom before the destination and contain invalid
  // samples locally. Input channels and all unrelated audio systems are intact.
  js = once(js, 'channelData[j] = HEAPF32[buf + (j*numChannels + c)];',
    `const sample = HEAPF32[buf + (j*numChannels + c)];
        channelData[j] = Number.isFinite(sample) ? Math.min(0.9999, Math.max(-0.9999, sample * 0.95)) : 0;`);
  const output = "SDL2.audio.currentOutputBuffer = e['outputBuffer']; dynCall('vi', $2, [$3]);";
  js = once(js, output, `const stream = SDL2.audio;
    const at = e.playbackTime;
    const rate = SDL2.audioContext.sampleRate;
    const output = e['outputBuffer'];
    if (rate > 0 && Number.isFinite(at) && at >= 0 && output.length > 0) {
      // Track only scheduling observations. A discontinuity does not establish
      // an audible dropout. A tap or device can skip independently of SDL.
      const delta = Math.round((at - (stream.sourceExpectedAt ?? at)) * rate);
      stream.sourceExpectedAt = at + output.length / rate;
      stream.sourceCallbacks = (stream.sourceCallbacks || 0) + 1;
      if (delta > 128) stream.sourceMaxLateFrames = Math.max(delta, stream.sourceMaxLateFrames || 0);
      if ((stream.sourceCallbacks === 1 || !(stream.sourceCallbacks % 32) || delta > 128) &&
          typeof document !== 'undefined' && document.documentElement?.dataset) {
        const data = document.documentElement.dataset;
        data.sourceAudioRate = String(rate);
        data.sourceAudioCallbacks = String(stream.sourceCallbacks);
        data.sourceAudioMaxLateFrames = String(stream.sourceMaxLateFrames || 0);
      }
    }
    ` + output);
  new Script(js);
  return js;
}

export function withController(original, wasm) {
  if (!launchers.has(digest(original)) || digest(wasm) !== expectedWasm) {
    throw new Error('Unrecognized launcher pair. Use the normal private build with side-module-pre.js.');
  }
  const exports = WebAssembly.Module.exports(new WebAssembly.Module(wasm));
  if (!exports.some(entry => entry.kind === 'function' && entry.name === 'SDL_PushEvent')) {
    throw new Error('Source main module does not export the SDL event queue.');
  }
  const old = "Module['sourceWasmRuntime'] = 'pthread-side-module-v1';\n";
  const pieces = original.split(old);
  const pre = fs.readFileSync(new URL('./side-module-pre.js', import.meta.url), 'utf8');
  if (pieces.length !== 2 || !pre.startsWith(old)) throw new Error('Unexpected Source pre-js.');
  return withFrameCounter(pieces.join(pre));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , root, output] = process.argv;
  if (!root || !output) throw new Error('Expected a private launcher directory and a new private output file.');
  if (root === '--instrument-swap') {
    const source = fs.readFileSync(output, 'utf8');
    const launcher = withFrameCounter(source);
    const sharedRuntime = ['hl2', 'episodic', 'lostcoast', 'portal'].includes(process.argv[4]);
    fs.writeFileSync(output, sharedRuntime ? withEpisodeRuntime(launcher) : launcher);
    process.exit(0);
  }
  const source = fs.readFileSync(path.join(root, 'source-engine.js'), 'utf8');
  const wasm = fs.readFileSync(path.join(root, 'source-engine.wasm'));
  const patched = withController(source, wasm);
  fs.writeFileSync(output, patched, { flag: 'wx', mode: 0o600 });
  console.log(JSON.stringify({ before: digest(source), after: digest(patched), wasm: digest(wasm) }));
}
