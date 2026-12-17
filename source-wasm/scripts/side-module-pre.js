Module['sourceWasmRuntime'] = 'pthread-side-module-v1';

// The SDL/WebGL context belongs to the transferred canvas on the game
// pthread. Its events do not bubble to the document's placeholder canvas.
if (typeof ENVIRONMENT_IS_PTHREAD !== 'undefined' && ENVIRONMENT_IS_PTHREAD &&
    typeof self !== 'undefined' && typeof self.addEventListener === 'function') {
  const watched = new WeakSet();
  let frameClock;
  // The pinned liblauncher.so imports SDL_GL_SwapWindow directly. Increment
  // only on return, and share the counter once instead of posting every frame.
  Module['sourceWasmObserveSwap'] = swap => function (window) {
    const result = swap(window);
    if (!frameClock) {
      frameClock = new Int32Array(new SharedArrayBuffer(4));
      postMessage({ cmd: 'callHandler', handler: 'sourceWasmFrameClock', args: [frameClock.buffer] });
    }
    Atomics.add(frameClock, 0, 1);
    return result;
  };
  self.addEventListener('message', ({ data }) => {
    if (data?.cmd !== 'run' || !data.offscreenCanvases) return;
    for (const entry of Object.values(data.offscreenCanvases)) {
      const canvas = entry?.offscreenCanvas;
      if (!canvas?.addEventListener || watched.has(canvas)) continue;
      watched.add(canvas);
      canvas.addEventListener('webglcontextlost', event => {
        event.preventDefault();
        postMessage({ cmd: 'callHandler', handler: 'sourceWasmGraphicsLost', args: [] });
      }, { once: true });
    }
  }, true);
}

// SDL_PushEvent is a thread-safe queue operation. Do not call any game
// globals on the UI thread. The game pthread owns SDL_PollEvent and the
// translation of SDL events into Source's keyboard and mouse input.
// Layout matches SDL 2 on wasm32, including its 56-byte event union.
Module['sourceWasmControllerInput'] = (kind, value, down, x, y, dx, dy) => {
  if (typeof wasmExports.SDL_PushEvent !== 'function') return false;
  const saved = stackSave();
  try {
    const event = stackAlloc(56);
    const word = event >>> 2;
    HEAPU8.fill(0, event, event + 56);
    if (kind === 'key') {
      HEAP32[word] = down ? 0x300 : 0x301;
      HEAPU8[event + 12] = down ? 1 : 0;
      HEAP32[word + 4] = value;
      HEAP32[word + 5] = value >= 4 && value <= 29 ? 97 + value - 4
        : ({ 30: 49, 40: 13, 41: 27, 43: 9, 44: 32 }[value] ?? (0x40000000 | value));
    } else if (kind === 'button') {
      HEAP32[word] = down ? 0x401 : 0x402;
      HEAPU8[event + 16] = value;
      HEAPU8[event + 17] = down ? 1 : 0;
      HEAPU8[event + 18] = 1;
      HEAP32[word + 5] = x;
      HEAP32[word + 6] = y;
    } else if (kind === 'motion') {
      HEAP32[word] = 0x400;
      HEAP32[word + 5] = x;
      HEAP32[word + 6] = y;
      HEAP32[word + 7] = dx;
      HEAP32[word + 8] = dy;
    } else if (kind === 'wheel') {
      HEAP32[word] = 0x403;
      HEAP32[word + 5] = value;
      HEAPF32[word + 8] = value; // SDL 2.0.18+ also reads preciseY.
    } else return false;
    return wasmExports.SDL_PushEvent(event) === 1;
  } finally {
    stackRestore(saved);
  }
};
