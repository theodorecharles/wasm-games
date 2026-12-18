(function () {
  'use strict';

  const scancodes = Object.freeze({
    Escape: 41, Enter: 40, NumpadEnter: 88, Backspace: 42, Tab: 43, Space: 44,
    Minus: 45, Equal: 46, BracketLeft: 47, BracketRight: 48, Backslash: 49,
    Semicolon: 51, Quote: 52, Backquote: 53, Comma: 54, Period: 55, Slash: 56,
    CapsLock: 57, F1: 58, F2: 59, F3: 60, F4: 61, F5: 62, F6: 63,
    F7: 64, F8: 65, F9: 66, F10: 67, F11: 68, F12: 69,
    PrintScreen: 70, ScrollLock: 71, Pause: 72,
    Insert: 73, Home: 74, PageUp: 75, Delete: 76, End: 77, PageDown: 78,
    ArrowRight: 79, ArrowLeft: 80, ArrowDown: 81, ArrowUp: 82,
    NumLock: 83, NumpadDivide: 84, NumpadMultiply: 85, NumpadSubtract: 86,
    NumpadAdd: 87, Numpad1: 89, Numpad2: 90, Numpad3: 91, Numpad4: 92,
    Numpad5: 93, Numpad6: 94, Numpad7: 95, Numpad8: 96, Numpad9: 97,
    Numpad0: 98, NumpadDecimal: 99,
    ControlLeft: 224, ShiftLeft: 225, AltLeft: 226, MetaLeft: 227,
    ControlRight: 228, ShiftRight: 229, AltRight: 230, MetaRight: 231
  });
  const runtime = {
    context: null,
    worker: null,
    state: 'launcher',
    stateBeforeContextLoss: 'launcher',
    drawCount: 0,
    framebufferVariation: 0,
    cursorX: 0,
    cursorY: 0,
    contextWidth: 0,
    contextHeight: 0,
    windowScale: 1,
    browserKeys: new Set(),
    padKeys: new Set(),
    mouseButtons: new Set(),
    padButtons: new Set(),
    pointerId: null,
    pointer: { normalizedX: 0.5, normalizedY: 0.5 },
    display: null,
    profile: 0,
    quality: 0,
    dynamicQuality: false,
    targetFps: 40,
    qualityController: null,
    pageHidden: false,
    contextLost: false,
    transferred: false,
    started: false,
    nativeStarted: false,
    pendingResize: null,
    canvasWidth: 0,
    canvasHeight: 0,
    configBytes: 0,
    indexBytes: 0,
    hotCacheFiles: 0,
    hotCacheBytes: 0,
    pointerEvents: 0,
    keyEvents: 0,
    installationFiles: null,
    audioBridge: null,
    audioSink: null,
    audio: {
      state: 'unavailable', sampleRate: 0, buffers: 0, dropped: 0, frames: 0,
      queuedSeconds: 0, underruns: 0, underrunSeconds: 0,
      highWaterQueuedSeconds: 0, sequenceGaps: 0
    }
  };

  function groupedMediaFiles(entries) {
    const groups = new Map([['Data', []], ['ObjData', []], ['Scenarios', []], ['Tracks', []]]);
    const files = runtime.installationFiles(entries, entry => entry.mountName || entry.file?.name);
    for (const [name, entry] of files) {
      const parts = name.split('/');
      const directory = parts[0] === 'RCT1' ? `RCT1/${parts[1]}` : parts[0];
      if (!groups.has(directory)) groups.set(directory, []);
      const relative = name.slice(directory.length + 1);
      const source = entry.file;
      if (!(source instanceof Blob)) throw new Error(`${name} is not backed by a browser Blob.`);
      const file = new File([source], relative, {
        type: source.type,
        lastModified: source.lastModified || 0
      });
      if (file.name !== relative) throw new Error(`Unable to preserve installation path: ${name}`);
      groups.get(directory).push(file);
    }
    for (const [directory, values] of groups) {
      if (!values.length) throw new Error(`The ${directory} directory is empty.`);
    }
    return Array.from(groups, ([directory, files]) => ({ directory, files }));
  }

  function nativeState() {
    return runtime.state;
  }

  function keyScan(code) {
    if (scancodes[code]) return scancodes[code];
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3) - 61;
    if (/^Digit[1-9]$/.test(code)) return 30 + Number(code.slice(5)) - 1;
    if (code === 'Digit0') return 39;
    return 0;
  }

  function keyModifiers(event) {
    return (event.shiftKey ? 0x0003 : 0) |
      (event.ctrlKey ? 0x00c0 : 0) |
      (event.altKey ? 0x0300 : 0) |
      (event.metaKey ? 0x0c00 : 0);
  }

  const profiles = ['native', 'balanced', 'classic'];
  const scales = [1, 0.75, 0.5];

  function resizeRenderer() {
    const display = runtime.display;
    if (!display) return;
    // OpenRCT2 uses a minimum 720x480 window. Keep the aspect unchanged
    // when a small viewport cannot support the requested downscale.
    // A small browser window still needs a large enough native surface.
    // Bound artificial enlargement during extreme or transient aspect changes.
    const minimum = Math.max(720 / display.width, 480 / display.height);
    const scale = Math.max(scales[runtime.quality], Math.min(minimum, 8192 / Math.max(display.width, display.height)));
    const width = Math.round(display.width * scale);
    const height = Math.round(display.height * scale);
    if (runtime.pendingResize?.width === width && runtime.pendingResize.height === height) return;
    runtime.pendingResize = { width, height };
    if (runtime.nativeStarted) post('resize', runtime.pendingResize);
  }

  function measuringGameplay() {
    return runtime.nativeStarted && runtime.state === 'gameplay' && !document.hidden &&
      !runtime.pageHidden && !runtime.contextLost;
  }

  function syncQuality() {
    if (measuringGameplay()) runtime.qualityController?.start();
    else {
      runtime.qualityController?.stop();
      delete document.documentElement.dataset.openrct2MeasuredFps;
    }
  }

  function applyPreferences(values = {}) {
    const profile = Math.max(0, profiles.indexOf(values.qualityProfile));
    const dynamicQuality = values.dynamicQuality === true;
    const targetFps = [20, 30, 40].includes(Number(values.targetFps)) ? Number(values.targetFps) : 40;
    if (runtime.qualityController && runtime.profile === profile && runtime.targetFps === targetFps &&
        runtime.dynamicQuality === dynamicQuality) return;
    runtime.qualityController?.stop();
    delete document.documentElement.dataset.openrct2MeasuredFps;
    runtime.profile = runtime.quality = profile;
    runtime.dynamicQuality = dynamicQuality;
    runtime.targetFps = targetFps;
    // The worker reports cumulative native draws every 250 ms. Sample on
    // the main thread so a stalled worker still registers zero completed
    // frames. Four seconds keeps one report of jitter below the thresholds.
    runtime.qualityController = runtime.context.framework.createQualityController({
      profiles: profiles.slice(profile), targetFps, enabled: dynamicQuality,
      sampleCount: targetFps * 4, cooldown: 4000,
      getFrameCount: () => measuringGameplay() ? runtime.drawCount : null,
      onSample({ fps }) { document.documentElement.dataset.openrct2MeasuredFps = fps.toFixed(1); },
      apply(name) {
        runtime.quality = profiles.indexOf(name);
        resizeRenderer();
        publishTelemetry();
      }
    });
    syncQuality();
    resizeRenderer();
    if (runtime.nativeStarted) post('frame-rate', { targetFps });
    publishTelemetry();
  }

  function publishTelemetry(detail, stateOptions) {
    if (detail) {
      if (!runtime.contextLost) runtime.state = String(detail.state || runtime.state);
      const draws = Math.max(0, Number(detail.drawCount) || 0);
      if (draws < runtime.drawCount) delete document.documentElement.dataset.openrct2MeasuredFps;
      runtime.drawCount = draws;
      runtime.framebufferVariation = Math.max(0, Number(detail.framebufferVariation) || 0);
      runtime.cursorX = Number(detail.cursorX) || 0;
      runtime.cursorY = Number(detail.cursorY) || 0;
      runtime.contextWidth = Math.max(0, Number(detail.contextWidth) || 0);
      runtime.contextHeight = Math.max(0, Number(detail.contextHeight) || 0);
      runtime.windowScale = Math.max(0.01, Number(detail.windowScale) || 1);
      runtime.canvasWidth = Math.max(0, Number(detail.canvasWidth) || 0);
      runtime.canvasHeight = Math.max(0, Number(detail.canvasHeight) || 0);
      runtime.configBytes = Math.max(0, Number(detail.configBytes) || 0);
      runtime.indexBytes = Math.max(0, Number(detail.indexBytes) || 0);
      runtime.hotCacheFiles = Math.max(0, Number(detail.hotCacheFiles) || 0);
      runtime.hotCacheBytes = Math.max(0, Number(detail.hotCacheBytes) || 0);
      runtime.pointerEvents = Math.max(0, Number(detail.pointerEvents) || 0);
      runtime.keyEvents = Math.max(0, Number(detail.keyEvents) || 0);
      syncQuality();
    }
    if (runtime.context?.shell.engineState?.() !== runtime.state) runtime.context?.setEngineState(runtime.state, stateOptions);
    const html = document.documentElement;
    html.dataset.openrct2Profile = profiles[runtime.profile];
    html.dataset.openrct2RenderProfile = profiles[runtime.quality];
    html.dataset.openrct2TargetFps = String(runtime.targetFps);
    html.dataset.openrct2DynamicQuality = String(runtime.dynamicQuality);
    html.dataset.openrct2State = runtime.state;
    html.dataset.openrct2DrawCount = String(runtime.drawCount);
    html.dataset.openrct2FramebufferVariation = String(runtime.framebufferVariation);
    html.dataset.openrct2CursorX = String(runtime.cursorX);
    html.dataset.openrct2CursorY = String(runtime.cursorY);
    html.dataset.openrct2ContextWidth = String(runtime.contextWidth);
    html.dataset.openrct2ContextHeight = String(runtime.contextHeight);
    html.dataset.openrct2WindowScale = String(runtime.windowScale);
    html.dataset.openrct2CanvasWidth = String(runtime.canvasWidth);
    html.dataset.openrct2CanvasHeight = String(runtime.canvasHeight);
    html.dataset.openrct2ConfigBytes = String(runtime.configBytes);
    html.dataset.openrct2IndexBytes = String(runtime.indexBytes);
    html.dataset.openrct2HotCacheFiles = String(runtime.hotCacheFiles);
    html.dataset.openrct2HotCacheBytes = String(runtime.hotCacheBytes);
    html.dataset.openrct2PointerEvents = String(runtime.pointerEvents);
    html.dataset.openrct2KeyEvents = String(runtime.keyEvents);
    html.dataset.openrct2AudioState = runtime.audio.state;
    html.dataset.openrct2AudioSampleRate = String(runtime.audio.sampleRate);
    html.dataset.openrct2AudioBuffers = String(runtime.audio.buffers);
    html.dataset.openrct2AudioDropped = String(runtime.audio.dropped);
    html.dataset.openrct2AudioFrames = String(runtime.audio.frames);
    html.dataset.openrct2AudioQueuedSeconds = String(runtime.audio.queuedSeconds || 0);
    html.dataset.openrct2AudioUnderruns = String(runtime.audio.underruns || 0);
    html.dataset.openrct2AudioUnderrunSeconds = String(runtime.audio.underrunSeconds || 0);
    html.dataset.openrct2AudioHighWaterSeconds = String(runtime.audio.highWaterQueuedSeconds || 0);
    html.dataset.openrct2AudioSequenceGaps = String(runtime.audio.sequenceGaps || 0);
  }

  function post(type, detail) {
    runtime.worker?.postMessage({ type, ...(detail || {}) });
  }

  function acceptsInput() {
    return runtime.nativeStarted && !runtime.contextLost && !document.hidden && !runtime.pageHidden;
  }

  // Two devices can hold the same native button. Only the first press and
  // last release belong in the engine queue, including on unplug or blur.
  function inputEdge(owner, other, code, pressed) {
    if (owner.has(code) === pressed) return false;
    if (pressed) owner.add(code);
    else owner.delete(code);
    return !other.has(code);
  }

  function pointerEdge(owner, other, button, pressed) {
    if (inputEdge(owner, other, button, pressed)) {
      post('pointer-button', { button, pressed: Number(pressed), ...runtime.pointer });
    }
  }

  function releaseController() {
    for (const button of runtime.padButtons) pointerEdge(runtime.padButtons, runtime.mouseButtons, button, false);
    for (const scancode of runtime.padKeys) {
      if (!runtime.browserKeys.has(scancode)) post('key', { scancode, pressed: 0, modifiers: 0 });
    }
    runtime.padKeys.clear();
    runtime.context?.shell.setControllerCursor?.(null);
  }

  function releasePointer(event) {
    if (event && event.pointerId !== runtime.pointerId) return;
    runtime.pointerId = null;
    for (const button of runtime.mouseButtons) pointerEdge(runtime.mouseButtons, runtime.padButtons, button, false);
  }

  function releaseInputs() {
    releaseController();
    releasePointer();
    for (const scancode of runtime.browserKeys) post('key', { scancode, pressed: 0, modifiers: 0 });
    runtime.browserKeys.clear();
  }

  function rememberPointer(detail) {
    const canvas = runtime.context.elements.canvas;
    runtime.pointer = {
      normalizedX: Math.max(0, Math.min(1, detail.normalizedX ?? detail.x / canvas.width)),
      normalizedY: Math.max(0, Math.min(1, detail.normalizedY ?? detail.y / canvas.height))
    };
  }

  const padShortcuts = [
    [2, scancodes.Escape], [3, scancodes.Enter], [4, scancodes.PageUp],
    [5, scancodes.PageDown], [8, scancodes.Backspace], [9, scancodes.Pause]
  ];

  function controllerFrame(detail) {
    if (!acceptsInput() ||
        !['menu', 'paused', 'gameplay'].includes(runtime.state) || !detail?.gamepad) {
      if (runtime.padKeys.size || runtime.padButtons.size) releaseController();
      return;
    }
    const { axes, buttons } = detail.gamepad;
    const down = i => Boolean(buttons[i]?.pressed || buttons[i]?.value >= 0.5);
    const axis = i => {
      const value = Number(axes[i]) || 0;
      return Math.sign(value) * Math.max(0, (Math.abs(value) - 0.18) / 0.82) ** 2;
    };
    const dx = axis(0) + 0.22 * (axis(2) + Number(down(15)) - Number(down(14)));
    const dy = axis(1) + 0.22 * (axis(3) + Number(down(13)) - Number(down(12)));
    const left = down(0) || down(7);
    const right = down(1) || down(6);
    if (dx || dy || left || right) {
      const width = runtime.display?.width || runtime.context.elements.canvas.width;
      const height = runtime.display?.height || runtime.context.elements.canvas.height;
      const distance = Math.min(50, Math.max(0, Number(detail.deltaMs) || 0)) * height / 1000;
      const point = runtime.pointer;
      point.normalizedX = Math.max(0, Math.min(1, point.normalizedX + dx * distance / width));
      point.normalizedY = Math.max(0, Math.min(1, point.normalizedY + dy * distance / height));
      runtime.context.shell.setControllerCursor(point);
      if (dx || dy) post('pointer-move', point);
    }
    pointerEdge(runtime.padButtons, runtime.mouseButtons, 0, left);
    pointerEdge(runtime.padButtons, runtime.mouseButtons, 2, right);
    for (const [button, scancode] of padShortcuts) {
      const pressed = down(button);
      if (inputEdge(runtime.padKeys, runtime.browserKeys, scancode, pressed)) {
        post('key', { scancode, pressed: Number(pressed), modifiers: 0 });
      }
    }
  }

  function keyboardInput(event, pressed) {
    if (!acceptsInput()) return;
    // A key can be released after composition starts or focus moves to a
    // shell control. Forward the release without consuming the control's key.
    const editing = event.isComposing || event.target?.isContentEditable ||
      event.target?.closest?.('input, textarea, select, button, a[href], [role="textbox"]');
    if (pressed && editing) return;
    const scancode = keyScan(event.code);
    if (!scancode || (pressed && event.repeat && !runtime.browserKeys.has(scancode))) return;
    if (inputEdge(runtime.browserKeys, runtime.padKeys, scancode, pressed) || (pressed && event.repeat)) {
      post('key', { scancode, pressed: pressed ? 1 : 0, modifiers: keyModifiers(event), repeat: Boolean(event.repeat) });
    }
    if (editing) return;
    if (pressed && !event.repeat && !event.ctrlKey && !event.metaKey && !event.altKey && event.key.length === 1) {
      post('text-input', { text: event.key });
    }
    if (['Escape', 'Enter', 'Tab', 'Backspace', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', ' '].includes(event.key)) {
      event.preventDefault();
    }
  }

  function controlledShutdown(event) {
    runtime.pageHidden = true;
    syncQuality();
    if (!runtime.worker) return;
    releaseInputs();
    post('persist');
    if (event.persisted) void runtime.audioSink?.suspend();
    else void runtime.audioSink?.close();
  }

  function waitForFirstDraw(context, groups, native) {
    return new Promise((resolve, reject) => {
      const worker = runtime.worker = new Worker(context.framework.publicUrl('/openrct2-worker.js'), { name: 'openrct2-runtime' });
      let settled = false;
      let dead = false;
      let timeout;
      const finish = (callback, value) => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        callback(value);
      };
      const fail = error => {
        if (dead) return;
        dead = true;
        clearTimeout(timeout);
        releaseInputs();
        worker.terminate();
        if (runtime.worker === worker) runtime.worker = null;
        runtime.nativeStarted = false;
        runtime.contextLost = false;
        syncQuality();
        runtime.state = 'crashed';
        const sink = runtime.audioSink;
        runtime.audioSink = null;
        void sink?.close().catch(() => {});
        publishTelemetry(null, { message: String(error?.message || error).split('\n')[0] });
        finish(reject, error);
      };
      timeout = setTimeout(() => fail(new Error('OpenRCT2 did not draw its first frame within ten minutes. Reload to try again.')), 600000);
      worker.addEventListener('message', event => {
        if (dead || runtime.worker !== worker) return;
        const message = event.data || {};
        if (message.type === 'status') {
          context.setLoading(message.title || 'Starting OpenRCT2…', message.detail || '', message.progress);
          return;
        }
        if (message.type === 'log') {
          context.log(message.text || '');
          return;
        }
        if (message.type === 'persistence') {
          document.documentElement.dataset.openrct2Persistence = JSON.stringify(message.status || {});
          return;
        }
        if (message.type === 'audio') {
          runtime.audioSink?.enqueue(message);
          return;
        }
        if (message.type === 'audio-error') {
          context.log(`Audio bridge warning: ${message.text || 'unknown worker audio error'}`);
          return;
        }
        if (message.type === 'surface-lost') {
          if (runtime.nativeStarted) {
            context.showLoading();
            globalThis.WasmGameAdapter.contextLost();
          }
          context.setLoading('OpenRCT2 display interrupted', 'Waiting for the display to recover.');
          return;
        }
        if (message.type === 'surface-restored') {
          globalThis.WasmGameAdapter.contextRestored();
          if (runtime.nativeStarted) context.showRuntime(nativeState());
          context.setLoading(runtime.nativeStarted ? 'Running' : 'Starting OpenRCT2…', '');
          return;
        }
        if (message.type === 'state') {
          publishTelemetry(message);
          if (message.drawCount > 0) finish(resolve);
          return;
        }
        if (message.type === 'error') {
          fail(new Error(message.text || 'OpenRCT2 worker failed.'));
        }
      });
      worker.addEventListener('error', event => {
        fail(new Error(event.message || 'OpenRCT2 worker crashed.'));
      });
      try {
        const canvas = context.elements.canvas.transferControlToOffscreen();
        runtime.transferred = true;
        worker.postMessage({
          type: 'start',
          canvas,
          width: runtime.pendingResize?.width ?? Math.max(2, canvas.width),
          height: runtime.pendingResize?.height ?? Math.max(2, canvas.height),
          targetFps: runtime.targetFps,
          groups,
          native: { ...native, ...Object.fromEntries(['script', 'wasm', 'data'].map(key => [key,
            new URL(context.framework.publicUrl(native[key]), location.href).href])) },
          basePath: context.framework.publicUrl('/'),
          framework: context.config.framework,
          persistence: {
            namespace: context.persistence.namespace,
            root: context.persistence.root,
            debounceMs: context.config.persistence?.debounceMs,
            intervalMs: context.config.persistence?.intervalMs,
            requestDurability: context.config.persistence?.requestDurability
          },
          audioSampleRate: runtime.audioSink?.context?.sampleRate || 48000
        }, [canvas]);
      } catch (error) { fail(error); }
    });
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      runtime.context = context;
      runtime.installationFiles = (await import(context.framework.publicUrl('/data-validator.mjs'))).installationFiles;
      runtime.audioBridge = await import(context.framework.publicUrl('/openrct2-audio-bridge.mjs'));
      context.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      context.elements.canvas.addEventListener('wheel', event => {
        if (!acceptsInput()) return;
        event.preventDefault();
        context.shell.setControllerCursor(null);
        post('pointer-wheel', { deltaX: Math.sign(event.deltaX), deltaY: Math.sign(event.deltaY) });
      }, { passive: false });
      context.elements.canvas.addEventListener('pointercancel', releasePointer);
      context.elements.canvas.addEventListener('lostpointercapture', releasePointer);
      // Fall back to the window when the pointer was released before the
      // browser could capture it, or capture isn't supported.
      globalThis.addEventListener('pointerup', releasePointer);
      globalThis.addEventListener('pointercancel', releasePointer);
      document.addEventListener('keydown', event => keyboardInput(event, true), true);
      document.addEventListener('keyup', event => keyboardInput(event, false), true);
      globalThis.addEventListener('blur', releaseInputs);
      globalThis.addEventListener('pagehide', controlledShutdown);
      globalThis.addEventListener('pageshow', event => {
        runtime.pageHidden = false;
        syncQuality();
        if (event.persisted && runtime.nativeStarted && !document.hidden && !runtime.contextLost) void runtime.audioSink?.resume();
      });
      document.addEventListener('visibilitychange', () => {
        syncQuality();
        if (document.hidden) {
          releaseInputs();
          // The IDBFS mount lives in the worker, which has no document
          // visibility events. Flush even if Web Audio is unavailable.
          if (runtime.nativeStarted) post('persist');
          void runtime.audioSink?.suspend();
        } else if (runtime.started && !runtime.contextLost && !runtime.pageHidden) void runtime.audioSink?.resume();
      });
    },

    async start(context) {
      if (runtime.transferred && !runtime.worker) {
        throw new Error('Reload this page to restart the OpenRCT2 display.');
      }
      if (runtime.started) {
        if (!runtime.nativeStarted) return;
        context.showRuntime(nativeState());
        context.shell.resize?.();
        return;
      }
      if (typeof context.shell.setControllerCursor !== 'function') {
        throw new Error('OpenRCT2 needs a framework with controller cursor support.');
      }
      runtime.started = true;
      runtime.state = 'loading';
      try {
        applyPreferences(context.preferences?.values());
        const AudioContextCtor = globalThis.AudioContext || globalThis.webkitAudioContext;
        runtime.audioSink = runtime.audioBridge.createMainAudioSink({
          AudioContextCtor,
          onState(state) {
            runtime.audio = state;
            publishTelemetry();
          }
        });
        void runtime.audioSink?.resume();
        context.setLoading('Preparing OpenRCT2…', 'Restoring the selected installation.', 5);
        await context.shell.resumeAudio();
        let progress = 8;
        context.setLoading('Restoring installation…', '', progress);
        // Restore the 2,975+ IndexedDB-backed installation Blobs serially so
        // Chromium's Mojo BlobRegistry::Register does not kill the renderer
        // tab (bad message reason 123) under 12-way concurrent File wrapping.
        const media = await context.dataClient.media.load(undefined, {
          concurrency: 1,
          onProgress(detail) {
            // Download chunks report byte totals. Only completed files have
            // an index. Updating once per percent also bounds DOM writes.
            if (!Number.isInteger(detail.index) || !(detail.total > 0)) return;
            const next = 8 + Math.round(Math.min(1, (detail.index + 1) / detail.total) * 42);
            if (next <= progress) return;
            progress = next;
            context.setLoading('Restoring installation…', detail.name || '', progress);
          }
        });
        const groups = groupedMediaFiles(media.entries);
        context.setLoading('Starting OpenRCT2…', 'Mounting the installation in the native worker.', 55);
        await waitForFirstDraw(context, groups, context.config.runtime);
        runtime.nativeStarted = true;
        syncQuality();
        if (runtime.pendingResize) post('resize', runtime.pendingResize);
        context.log(`[openrct2-wasm] ${media.entries.length} files mounted through worker-backed WORKERFS`);
        context.showRuntime(nativeState());
        context.shell.resize?.();
        context.setLoading('Running', '', 100);
      } catch (error) {
        runtime.worker?.terminate();
        runtime.worker = null;
        runtime.started = false;
        runtime.nativeStarted = false;
        syncQuality();
        const sink = runtime.audioSink;
        runtime.audioSink = null;
        void sink?.close().catch(() => {});
        runtime.state = 'crashed';
        publishTelemetry();
        throw error;
      }
    },

    resize(detail) {
      const width = Math.max(2, Math.floor(detail.requestedWidth));
      const height = Math.max(2, Math.floor(detail.requestedHeight));
      runtime.display = { width, height };
      resizeRenderer();
      publishTelemetry();
    },

    readEngineState() { return nativeState(); },
    readCaptureIntent() { return false; },
    pointerMove(detail, event) {
      if (!acceptsInput() || detail?.captured !== false || event?.isPrimary === false) return;
      if (runtime.pointerId !== null && event?.pointerId !== runtime.pointerId) return;
      rememberPointer(detail);
      post('pointer-move', runtime.pointer);
      // A mouse emits pointerdown only on the first button and pointerup
      // only on the last. Chord transitions arrive on pointermove.
      if (runtime.pointerId !== null && Number.isInteger(event?.buttons)) {
        pointerEdge(runtime.mouseButtons, runtime.padButtons, 0, Boolean(event.buttons & 1));
        pointerEdge(runtime.mouseButtons, runtime.padButtons, 2, Boolean(event.buttons & 2));
        if (!event.buttons) releasePointer(event);
      }
    },
    pointerButton(detail, event) {
      if (!acceptsInput() || event?.isPrimary === false) return;
      if (runtime.pointerId !== null && event?.pointerId !== runtime.pointerId) return;
      rememberPointer(detail);
      if (event?.pointerId != null) {
        if (!detail.pressed) return releasePointer(event);
        runtime.pointerId = event.pointerId;
        try { runtime.context.elements.canvas.setPointerCapture?.(event.pointerId); }
        catch { /* The global pointerup handler still releases this drag. */ }
      }
      pointerEdge(runtime.mouseButtons, runtime.padButtons, detail.button, Boolean(detail.pressed));
    },
    controllerFrame,
    controllerChanged(detail) {
      if (detail.activeIndex == null || detail.selection === 'disabled') releaseController();
    },
    captureLost() { releaseInputs(); },
    inputCaptureChanged() {},
    preferencesChanged(values) { applyPreferences(values); },
    contextLost() {
      if (!runtime.nativeStarted || runtime.contextLost) return;
      runtime.contextLost = true;
      syncQuality();
      runtime.stateBeforeContextLoss = runtime.state;
      releaseInputs();
      if (runtime.nativeStarted) post('persist');
      runtime.state = 'paused';
      void runtime.audioSink?.suspend();
      publishTelemetry();
    },
    contextRestored() {
      if (!runtime.contextLost) return;
      runtime.contextLost = false;
      runtime.state = runtime.stateBeforeContextLoss;
      syncQuality();
      publishTelemetry();
      if (!document.hidden && !runtime.pageHidden) void runtime.audioSink?.resume();
      runtime.context?.shell.resize?.();
    }
  });
})();
