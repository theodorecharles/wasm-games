import assert from 'node:assert/strict';

// The Xash WebGL2 renderer asks the desktop GL_MAX_TEXTURE_UNITS question.
// It uses fragment samplers in place of fixed-function texture stages. Query
// that limit on the current context without changing WebGL's global methods.
export function patchTextureUnits(source) {
  const query = 'var emscriptenWebGLGet=(name_,p,type)=>{';
  const translation = 'if(name_===0x84e2)name_=GLctx.MAX_TEXTURE_IMAGE_UNITS;';
  assert.equal(source.split(query).length, 2, 'Expected one Xash Emscripten GL query function');
  if (source.includes(query + translation)) return source;
  return source.replace(query, query + translation);
}

// The renderer requests GLES 2.0. EGL maps that to WebGL 1, but this build
// opens WebGL 2 exclusively. Register the context we actually obtained so
// Emscripten can answer GL_MAJOR_VERSION and GL_MINOR_VERSION correctly.
// Keep the original EGL request intact, including for failed creations.
function patchWebGL2Registration(source) {
  const open = 'var ctx=canvas.getContext("webgl2",webGLContextAttributes);if(!ctx)return 0;';
  const register = 'var handle=GL.registerContext(ctx,webGLContextAttributes);';
  const corrected = 'var handle=GL.registerContext(ctx,{...webGLContextAttributes,majorVersion:2});';
  assert.equal(source.split(open).length, 2, 'Expected one WebGL 2 context creation');
  if (source.includes(open + corrected)) return source;
  assert.ok(source.includes(open + register), 'Unrecognized WebGL 2 context registration');
  return source.replace(open + register, open + corrected);
}

// Hook this build's SDL/EGL boundary, without wrapping the browser's WebGL or
// AudioContext prototypes. Only a successful swap represents a submitted frame.
export function patchRuntimeHooks(source) {
  source = patchWebGL2Registration(source);
  const swap = 'var _eglSwapBuffers=(dpy,surface)=>{';
  const success = 'EGL.setErrorCode(12288);return 1}return 0};_eglSwapBuffers.sig=';
  const count = 'Module.goldsourceFrameCount++;';
  const uncaught = 'if(e instanceof ExitStatus||e=="unwind"){return EXITSTATUS}quit_(1,e)';
  const trap = 'if(e instanceof WebAssembly.RuntimeError)Module.onAbort?.(e);';
  const expose = 'Module.goldsourceFrameCount=0;' +
    'Module.goldsourceAudioContexts=()=>[Module.SDL2?.audioContext,AL.currentCtx?.audioCtx];';
  assert.equal(source.split(swap).length, 2, 'Expected one Xash EGL swap hook');
  const start = source.indexOf(swap);
  const end = source.indexOf('_eglSwapBuffers.sig=', start);
  assert.ok(end > start && source.startsWith(success, end - success.indexOf('_eglSwapBuffers.sig=')),
    'Unrecognized successful Xash swap branch');
  assert.ok(source.includes('AL.currentCtx.audioCtx') && source.includes('Module["SDL2"]'),
    'Unrecognized Xash audio backends');
  assert.equal(source.split(uncaught).length, 2, 'Unrecognized Xash callback error handling');
  // SDL changes relative mode during level transitions. A module using
  // framework capture may acknowledge an existing lock, but must never
  // queue another request or release one behind the shell's back.
  const acquire = 'var _emscripten_request_pointerlock=(target,deferUntilInEventHandler)=>{target=findEventTarget(target);';
  const release = 'var _emscripten_exit_pointerlock=()=>{JSEvents.removeDeferredCalls(requestPointerLock);';
  const follow = 'if(Module.goldsourcePointerCanvas)return target===Module.goldsourcePointerCanvas&&document.pointerLockElement===target?0:-2;';
  const retain = 'if(Module.goldsourcePointerCanvas)return 0;';
  for (const [hook, guard] of [[acquire, follow], [release, retain]]) {
    assert.equal(source.split(hook).length, 2, 'Expected one Xash pointer-lock hook');
    if (!source.includes(hook + guard)) source = source.replace(hook, hook + guard);
  }
  if (source.includes(expose + swap) && source.includes(count + success) && source.includes(trap + uncaught)) return source;
  const withSwaps = source.slice(0, start) + expose + source.slice(start).replace(success, count + success);
  return withSwaps.replace(uncaught, trap + uncaught);
}
