import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { patchTextureUnits, patchRuntimeHooks } from './xash-webgl.mjs';

const glue = readFileSync(new URL('../native/xash-framework.js', import.meta.url), 'utf8');
const candidate = patchTextureUnits(glue);
assert.equal(patchTextureUnits(candidate), candidate);
assert.throws(() => patchTextureUnits(''), /one Xash/);
assert.throws(() => patchTextureUnits(glue + glue), /one Xash/);

function getQuery(source) {
  const start = source.indexOf('var emscriptenWebGLGet=');
  const end = source.indexOf('var _emscripten_glGetBooleanv=', start);
  assert.ok(start >= 0 && end > start);
  return vm.runInNewContext(source.slice(start, end) + 'emscriptenWebGLGet', {
    GLctx, GL: { recordError: code => errors.push(code) }, HEAP32
  });
}

const HEAP32 = new Int32Array(4);
const errors = [];
const calls = [];
const GLctx = {
  MAX_TEXTURE_IMAGE_UNITS: 0x8872,
  getParameter(name) {
    calls.push(name);
    if (name === this.MAX_TEXTURE_IMAGE_UNITS) return 16;
    if (name === 0x0d33) return 8192;
    return null;
  }
};
getQuery(glue)(0x84e2, 4, 0);
assert.deepEqual(errors.splice(0), [0x0500]);
assert.deepEqual(calls.splice(0), [0x84e2]);
const query = getQuery(candidate);
query(0x84e2, 4, 0);
query(0x0d33, 8, 0);
assert.deepEqual([...HEAP32], [0, 16, 8192, 0]);
assert.deepEqual(calls, [0x8872, 0x0d33]);
assert.deepEqual(errors, []);
query(0xffff, 12, 0);
assert.deepEqual(errors, [0x0500], 'Unrelated GL errors must survive');
console.log('Xash texture limit translation passed with original glue negative control.');

const runtime = patchRuntimeHooks(candidate);
assert.equal(patchRuntimeHooks(runtime), runtime);
assert.throws(() => patchRuntimeHooks(glue.replace('var _eglSwapBuffers=', 'var changed=')), /swap hook/);
assert.throws(() => patchRuntimeHooks(glue.replaceAll('AL.currentCtx.audioCtx', 'different')), /audio backends/);
const hooksStart = runtime.indexOf('Module.goldsourceFrameCount=0;');
const hooksEnd = runtime.indexOf('_eglSwapBuffers.sig=', hooksStart);
const Module = {};
const AL = {};
let lost = false;
const swapBuffers = vm.runInNewContext(runtime.slice(hooksStart, hooksEnd) + '_eglSwapBuffers', {
  Module, AL, EGL: { defaultDisplayInitialized: true, setErrorCode() {} },
  GLctx: { isContextLost: () => lost }
});
assert.equal(swapBuffers(), 1);
assert.equal(Module.goldsourceFrameCount, 1);
lost = true;
assert.equal(swapBuffers(), 0);
assert.equal(Module.goldsourceFrameCount, 1, 'A failed EGL swap must never count as a rendered frame');
assert.deepEqual(Array.from(Module.goldsourceAudioContexts()), [undefined, undefined]);
Module.SDL2 = { audioContext: {} };
AL.currentCtx = { audioCtx: {} };
assert.deepEqual(Array.from(Module.goldsourceAudioContexts()), [Module.SDL2.audioContext, AL.currentCtx.audioCtx]);
AL.currentCtx = null;
assert.equal(Module.goldsourceAudioContexts()[1], undefined, 'Do not retain stale backend handles');
const trapStart = runtime.indexOf('var handleException=');
const trapEnd = runtime.indexOf('var runtimeKeepaliveCounter=', trapStart);
const faults = [];
Module.onAbort = error => faults.push(error);
const handle = vm.runInNewContext(runtime.slice(trapStart, trapEnd) + 'handleException', {
  WebAssembly, Module, ExitStatus: class {}, EXITSTATUS: 0, quit_(_status, error) { throw error; }
});
assert.equal(handle('unwind'), 0);
assert.throws(() => handle(new Error('script failure')), /script failure/);
assert.equal(faults.length, 0);
const trap = new WebAssembly.RuntimeError('wasm trap');
assert.throws(() => handle(trap), /wasm trap/);
assert.deepEqual(faults, [trap]);
console.log('Successful EGL frame counts and module-local audio handles passed.');

// Exercise the actual EGL → Emscripten registration and query path with a
// recording canvas. Xash requests GLES 2.0, queries both version numbers,
// uploads its 16x16 RGBA default texture and only then checks for GL errors.
function contextProbe(source, requested, available = true) {
  function part(first, after) {
    const start = source.indexOf(first);
    const end = source.indexOf(after, start);
    assert.ok(start >= 0 && end > start, 'Missing generated hook ' + first);
    return source.slice(start, end);
  }
  const heap = new Int32Array(128);
  heap.set([0x3098, requested, 0x3038], 1); // EGL_CONTEXT_CLIENT_VERSION, value, EGL_NONE
  const uploads = [];
  let driverError = 0;
  const driver = {
    getParameter(key) { return key === 0x8869 ? 16 : null; },
    getError() { const code = driverError; driverError = 0; return code; },
    texImage2D(...args) { uploads.push(args); }
  };
  const canvas = {
    getContext(type, attributes) {
      assert.equal(type, 'webgl2');
      assert.equal(attributes.stencil, true);
      return available ? driver : null;
    }
  };
  const EGL = { contextAttributes: { stencil: true }, setErrorCode(n) { this.error = n; } };
  const GL = { lastError: 0, getNewId: () => 1, contexts: [], initExtensions() {}, generateTempBuffers() {} };
  const code = [
    'var GLctx; Object.assign(GL, {',
    part('recordError:errorCode=>', ',getNewId:') + ',',
    part('createContext:(canvas,webGLContextAttributes)=>', ',getContext:contextHandle=>'),
    '});',
    part('var _eglCreateContext=', '_eglCreateContext.sig='),
    part('var emscriptenWebGLGet=', 'var _emscripten_glGetBooleanv='),
    part('var _emscripten_glGetError=', '_emscripten_glGetError.sig='),
    part('var _emscripten_glTexImage2D=', '_emscripten_glTexImage2D.sig='),
    '[_eglCreateContext, emscriptenWebGLGet, _emscripten_glTexImage2D, _emscripten_glGetError]'
  ].join('\n');
  const pixels = new Uint8Array(2048);
  const [create, get, upload, error] = vm.runInNewContext(code, {
    GL, EGL, Module: {}, Browser: { getCanvas: () => canvas, moduleContextCreatedCallbacks: [] },
    WebGLRenderingContext: class {}, HEAP32: heap, heapObjectForWebGLType: () => pixels,
    toTypedArrayIndex: pointer => pointer
  });
  const context = create(62000, 0, 0, 4);
  if (!available || requested < 2 || requested > 3) {
    assert.equal(context, 0);
    assert.equal(GL.contexts.length, 0);
    assert.equal(EGL.error, !available ? 0x3009 : 0x3005);
    return;
  }
  assert.equal(context, 62004);
  GL.makeContextCurrent(EGL.context);
  assert.equal(EGL.contextAttributes.majorVersion, requested - 1, 'Preserve the requested EGL attributes');
  assert.equal(GL.currentContext.attributes.stencil, true);
  get(0x821b, 16, 0);
  get(0x821c, 20, 0);
  upload(0xde1, 0, 0x1908, 16, 16, 0, 0x1908, 0x1401, 16);
  assert.deepEqual(uploads, [[0xde1, 0, 0x1908, 16, 16, 0, 0x1908, 0x1401, pixels, 16]]);
  const first = error();
  assert.equal(error(), 0);
  get(0xffff, 24, 0);
  assert.equal(error(), 0x0500, 'Preserve unrelated GL_INVALID_ENUM reports');
  driverError = 0x0502;
  assert.equal(error(), 0x0502, 'Propagate native driver errors');
  return [GL.currentContext.version, heap[4], heap[5], first];
}

assert.deepEqual(contextProbe(candidate, 2), [1, 0, 0, 0x0500], 'Reproduce the original stale upload error');
assert.deepEqual(contextProbe(runtime, 2), [2, 3, 0, 0]);
assert.deepEqual(contextProbe(runtime, 3), [2, 3, 0, 0]);
contextProbe(runtime, 2, false);
contextProbe(runtime, 1);
contextProbe(runtime, 4);
assert.throws(() => patchRuntimeHooks(glue.replace('canvas.getContext("webgl2",', 'canvas.getContext("webgl",')),
  /WebGL 2 context creation/);
assert.throws(() => patchRuntimeHooks(glue.replace('GL.registerContext(ctx,', 'GL.changed(ctx,')),
  /WebGL 2 context registration/);
console.log('Xash WebGL 2 registration, GLES version queries, upload and GL error propagation passed.');
