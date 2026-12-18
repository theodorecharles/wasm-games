(() => {
  'use strict';

  let engine = null;
  let ownerData = null;
  let started = false;
  let runtimePromise = null;
  let telemetryTimer = 0;
  let session;
  let stopped = '';
  let attached = false;
  let captureIntent = false;
  let pending = null;

  function clearIntent() {
    pending = null;
    captureIntent = false;
  }

  function beginIntent(code, menuId = null) {
    pending = { code, menuId, until: performance.now() + 30000 };
    captureIntent = true;
  }
  let unlockedPointer = null;
  let pointerCaptured = false;
  const pressedPointerButtons = new Set();

  function forwardPointerButton(button, pressed) {
    if (!started || ![0, 1, 2].includes(button)) return;
    if (pressedPointerButtons.has(button) === Boolean(pressed)) return;
    if (pressed) pressedPointerButtons.add(button);
    else pressedPointerButtons.delete(button);
    engine?._Build_WasmPointerButton?.(button, pressed ? 1 : 0);
  }

  function releasePointerButtons() {
    for (const button of [...pressedPointerButtons]) forwardPointerButton(button, false);
  }
  let profile = 'classic';
  let launchProfile = null;
  const profiles = Object.freeze({
    classic: { script: '/duke3d.js', wasm: '/duke3d.wasm', width: 800, height: 600,
      displayMode: '4:3', note: 'Classic Duke Nukem 3D at 800×600 with full mouse look.' },
    modernized: { script: '/duke3d-modernized.js', wasm: '/duke3d-modernized.wasm', width: 1280, height: 720,
      displayMode: '16:9', note: 'Modernized Duke Nukem 3D: 1280×720 widescreen, OpenGL renderer, and full mouse look.' }
  });

  function applyProfile(ctx, requested) {
    // An Emscripten runtime cannot change renderers without a fresh page load.
    profile = launchProfile || (Object.hasOwn(profiles, requested) ? requested : 'classic');
    const selected = profiles[profile];
    ctx.elements.graphicsProfile.value = profile;
    ctx.elements.description.textContent = selected.note;
    ctx.elements.description.hidden = false;
    if (!launchProfile) {
      ctx.elements.canvas.width = selected.width;
      ctx.elements.canvas.height = selected.height;
      ctx.shell.setDisplay({ displayMode: selected.displayMode, pixelated: true });
    }
    document.documentElement.dataset.dukeProfile = profile;
    return selected;
  }

  const browserScanCodes = Object.freeze({
    Escape: 0x01, Digit1: 0x02, Digit2: 0x03, Digit3: 0x04, Digit4: 0x05, Digit5: 0x06,
    Digit6: 0x07, Digit7: 0x08, Digit8: 0x09, Digit9: 0x0a, Digit0: 0x0b, Minus: 0x0c,
    Equal: 0x0d, Backspace: 0x0e, Tab: 0x0f, KeyQ: 0x10, KeyW: 0x11, KeyE: 0x12,
    KeyR: 0x13, KeyT: 0x14, KeyY: 0x15, KeyU: 0x16, KeyI: 0x17, KeyO: 0x18,
    KeyP: 0x19, BracketLeft: 0x1a, BracketRight: 0x1b, Enter: 0x1c, ControlLeft: 0x1d,
    KeyA: 0x1e, KeyS: 0x1f, KeyD: 0x20, KeyF: 0x21, KeyG: 0x22, KeyH: 0x23,
    KeyJ: 0x24, KeyK: 0x25, KeyL: 0x26, Semicolon: 0x27, Quote: 0x28, Backquote: 0x29,
    ShiftLeft: 0x2a, Backslash: 0x2b, KeyZ: 0x2c, KeyX: 0x2d, KeyC: 0x2e,
    KeyV: 0x2f, KeyB: 0x30, KeyN: 0x31, KeyM: 0x32, Comma: 0x33, Period: 0x34,
    Slash: 0x35, ShiftRight: 0x36, AltLeft: 0x38, Space: 0x39, F1: 0x3b, F2: 0x3c,
    F3: 0x3d, F4: 0x3e, F5: 0x3f, F6: 0x40, F7: 0x41, F8: 0x42, F9: 0x43,
    F10: 0x44, F11: 0x57, F12: 0x58, ControlRight: 0x9d, AltRight: 0xb8,
    Home: 0xc7, ArrowUp: 0xc8, PageUp: 0xc9, ArrowLeft: 0xcb, ArrowRight: 0xcd,
    End: 0xcf, ArrowDown: 0xd0, PageDown: 0xd1, Insert: 0xd2, Delete: 0xd3
  });

  function nativeStateCode() {
    if (!started || typeof engine?._Duke_WasmRuntimeState !== 'function') return 0;
    return engine._Duke_WasmRuntimeState();
  }

  function nativeState() {
    if (stopped) return stopped;
    const code = nativeStateCode();
    // Keep capture during slow texture uploads. Clear an abandoned action
    // as soon as its native menu changes or the confirmation times out.
    if (pending && (performance.now() >= pending.until ||
        (code === 1 ? pointerCaptured || pending.menuId === 1000 :
          code !== pending.code || (pending.menuId != null && engine._Duke_WasmMenuId?.() !== pending.menuId)))) {
      clearIntent();
    }
    if (code === 1) return 'gameplay';
    if (code === 2) return 'paused';
    if (code === 3 && !captureIntent) return 'debrief';
    return captureIntent ? 'loading' : 'menu';
  }

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = globalThis.WasmGameFramework.publicUrl(source);
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load ${source}.`));
      document.head.appendChild(script);
    });
  }

  async function loadEngine(ctx) {
    if (runtimePromise) return runtimePromise;
    runtimePromise = new Promise((resolve, reject) => {
      engine = globalThis.Module = {
        canvas: ctx.elements.canvas,
        locateFile(path, prefix) {
          return globalThis.WasmGameFramework.publicUrl(path.endsWith('.wasm') ? profiles[profile].wasm : prefix + path);
        },
        noInitialRun: true,
        print: (...args) => { console.log('[Duke WASM]', ...args); ctx.log(args.join(' ')); },
        printErr: (...args) => {
          const line = args.join(' ');
          // The CON compiler writes its success summary to stderr and includes
          // the phrase "0 error(s)".  Keep real failures red without turning
          // that successful summary into a browser-console error.
          const actionable = line.replace(/\b0\s+error(?:s|\(s\))?(?=\W|$)/gi, '');
          if (/\b(error|fatal|abort|unreachable)\b/i.test(actionable)) {
            console.error('[Duke WASM]', ...args);
            ctx.log(`ERROR: ${line}`);
          } else {
            console.log('[Duke WASM]', ...args);
            ctx.log(line);
          }
        },
        setStatus: message => { if (message) ctx.setLoading('Preparing Duke Nukem 3D…'); },
        monitorRunDependencies: remaining => {
          if (remaining) ctx.setLoading('Preparing Duke Nukem 3D…');
        },
        onRuntimeInitialized: () => resolve(engine),
        onAbort: reason => {
          const message = `Duke Nukem 3D stopped: ${reason}`;
          stop(ctx, 'crashed', message);
          reject(new Error(message));
        }
      };
      loadScript(profiles[profile].script).catch(error => {
        runtimePromise = null;
        reject(error);
      });
    });
    return runtimePromise;
  }

  function startTelemetry(ctx) {
    window.clearInterval(telemetryTimer);
    telemetryTimer = window.setInterval(() => {
      const state = nativeState();
      session.sample(state);
      if (state !== ctx.shell.engineState()) ctx.setEngineState(state);
      if (typeof engine?._Duke_WasmControlsMask === 'function') {
        const mask = engine._Duke_WasmControlsMask();
        document.documentElement.dataset.dukeControlsMask = String(mask);
        document.documentElement.dataset.dukeControlsValid = String(mask === 31);
      }
      if (typeof engine?._Duke_WasmMenuId === 'function') {
        document.documentElement.dataset.dukeMenuId = String(engine._Duke_WasmMenuId());
      }
      if (typeof engine?._Duke_WasmMenuEntry === 'function') {
        document.documentElement.dataset.dukeMenuEntry = String(engine._Duke_WasmMenuEntry());
      }
      if (typeof engine?._Build_WasmRenderMode === 'function') {
        document.documentElement.dataset.buildRenderMode = String(engine._Build_WasmRenderMode());
        document.documentElement.dataset.buildRenderSize = `${engine._Build_WasmRenderWidth()}x${engine._Build_WasmRenderHeight()}`;
        document.documentElement.dataset.buildRenderBpp = String(engine._Build_WasmRenderBpp());
      }
      if (typeof engine?._Build_WasmPointerClickState === 'function') {
        document.documentElement.dataset.buildNativePointer = `${engine._Build_WasmPointerX()},${engine._Build_WasmPointerY()}`;
        document.documentElement.dataset.buildNativePointerBits = String(engine._Build_WasmPointerBits());
        document.documentElement.dataset.buildNativeClickState = String(engine._Build_WasmPointerClickState());
        document.documentElement.dataset.buildPointerRelease = String(engine._Build_WasmPointerReleaseCountdown());
        document.documentElement.dataset.buildInputFrames = String(engine._Build_WasmInputFrameCount());
      }
      if (typeof engine?._Build_WasmPointerDeltaEvents === 'function') {
        document.documentElement.dataset.buildPointerDelta =
          `${engine._Build_WasmPointerDeltaX()},${engine._Build_WasmPointerDeltaY()}`;
        document.documentElement.dataset.buildPointerDeltaEvents = String(engine._Build_WasmPointerDeltaEvents());
      }
      const audioContext = engine?.SDL2?.audioContext;
      if (audioContext) document.documentElement.dataset.audioState = audioContext.state;
    }, 250);
  }

  function flushPersistence() {
    if (!started) return;
    try { engine?._Duke_WasmFlushPersistence?.(); }
    catch (error) { console.warn('[Duke WASM] Could not flush configuration', error); }
    void session.saveNow();
  }

  function releaseInput() {
    if (!started) return;
    releasePointerButtons();
    session.releaseInput();
    unlockedPointer = null;
  }

  function stop(ctx, state, message) {
    stopped = state;
    started = false;
    clearIntent();
    window.clearInterval(telemetryTimer);
    ctx.log(message);
    session.recovery(state, message);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx, buildSession) {
      session = buildSession;
      const requested = new URLSearchParams(location.search).get('profile');
      applyProfile(ctx, requested || ctx.elements.graphicsProfile.value);
      document.documentElement.dataset.audioState = 'not-created';
      document.documentElement.dataset.persistence = 'not-started';
      const manifest = await fetch(globalThis.WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`Duke Nukem 3D data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.duke3d || manifest;
      ownerData = ctx.framework.createOwnerDataSet({
        namespace: policy.namespace || manifest.namespace,
        version: policy.version || manifest.version,
        // The framework verifies the signed-off manifest digest on cache
        // reads and downloads, then evicts and replaces damaged entries.
        files: policy.files.map(spec => ({ ...spec, mountName: spec.name }))
      });
      ctx.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      const publishKey = (event, pressed) => {
        if (!started) return;
        const scan = browserScanCodes[event.code];
        document.documentElement.dataset.buildLastKey = `${event.code || 'unknown'}:${pressed ? 'down' : 'up'}`;
        let textHandled = false;
        if (pressed && !event.isComposing && !event.ctrlKey && !event.metaKey && !event.altKey &&
            typeof engine?._Build_WasmTextEvent === 'function') {
          // event.key already includes the user's layout, Shift and Caps Lock.
          // Duke's bitmap-font editor consumes ASCII characters separately
          // from physical scan states; do not guess characters from event.code.
          const controls = { Enter: 13, Escape: 27, Backspace: 8, Tab: 9 };
          const code = Object.hasOwn(controls, event.key) ? controls[event.key] :
            typeof event.key === 'string' && event.key.length === 1 ? event.key.charCodeAt(0) : 0;
          if (code > 0 && code < 128) {
            const result = engine._Build_WasmTextEvent(code);
            document.documentElement.dataset.buildTextInput = `${code}:${result}`;
            textHandled = true;
          }
        }
        // Suppress the later compatibility keypress after this character has
        // been routed, including when the native FIFO/console consumes it.
        if (textHandled) {
          event.preventDefault();
          event.stopPropagation();
        }
        if (scan == null || typeof engine?._Build_WasmKeyEvent !== 'function') return;
        document.documentElement.dataset.buildLastScan = String(scan);
        session.keyEvent(scan, pressed);
        if (pressed && event.code === 'Enter' && nativeStateCode() === 0 && engine?._Duke_WasmMenuId?.() === 110) {
          beginIntent(0, 110);
        }
        if (pressed && event.isTrusted && !event.repeat && event.code === 'Enter' &&
            nativeStateCode() === 3 && engine._Duke_WasmAdvanceReady?.() && !pending) {
          beginIntent(3);
          ctx.setEngineState('loading', { capture: true, event });
        }
        if (pressed && event.isTrusted && !event.repeat && !event.isComposing &&
            !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey &&
            (event.code === 'Enter' || event.code === 'KeyY') &&
            nativeStateCode() === 0 && engine._Duke_WasmMenuId?.() === 1000 && !pending) {
          beginIntent(0, 1000);
          ctx.setEngineState('loading', { capture: true, event });
        }
        if (pressed && event.code === 'Escape') {
          // Escape opens the menu from gameplay and closes it from pause.  The
          // latter is a trusted Resume gesture and must publish intent before
          // the native frame consumes the queued key.
          clearIntent();
          if (nativeStateCode() === 2) beginIntent(2);
        }
        event.stopPropagation();
        if (nativeState() !== 'gameplay' && !event.ctrlKey && !event.metaKey && !event.altKey) event.preventDefault();
      };
      ctx.elements.canvas.addEventListener('keydown', event => publishKey(event, true));
      ctx.elements.canvas.addEventListener('keyup', event => publishKey(event, false));
      // The framework publishes normalized pointer events to pointerButton().
      // Keep SDL's compatibility mouse events from clearing the same short
      // click before the native menu consumes it on its next frame.
      // The framework forwards unlocked pointer buttons only. While locked,
      // route native mouse edges here before suppressing SDL's duplicate path.
      // Track ownership so the click that acquires lock cannot lose its release.
      ctx.elements.canvas.addEventListener('mousedown', event => {
        if (pointerCaptured) forwardPointerButton(event.button, true);
        event.stopImmediatePropagation();
      }, true);
      ctx.elements.canvas.addEventListener('mouseup', event => {
        forwardPointerButton(event.button, false);
        event.stopImmediatePropagation();
      }, true);
      window.addEventListener('pointerup', event => forwardPointerButton(event.button, false), true);
      window.addEventListener('mouseup', event => forwardPointerButton(event.button, false), true);
      window.addEventListener('pointercancel', releasePointerButtons, true);
      window.addEventListener('blur', releaseInput);
      ctx.elements.canvas.addEventListener('mousemove', event => event.stopImmediatePropagation(), true);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') { releaseInput(); flushPersistence(); }
        else void ctx.shell.resumeAudio();
      });
      window.addEventListener('pagehide', () => { releaseInput(); flushPersistence(); });
      window.addEventListener('duke-exit', event => {
        if (!started) return;
        if (event.detail?.error) return stop(ctx, 'crashed', event.detail.error);
        started = false;
        stopped = 'launcher';
        clearIntent();
        window.clearInterval(telemetryTimer);
        return session.exit(event.detail?.restart === true);
      });
    },

    async start(ctx) {
      if (session.requiresReload) return session.reload();
      if (started) return;
      applyProfile(ctx, ctx.elements.graphicsProfile.value);
      void ctx.shell.resumeAudio();
      ctx.setLoading('Preparing Duke Nukem 3D…', '', 5);
      const data = await ctx.dataClient.load(ownerData, {
        onProgress(detail) {
          if (detail.phase === 'checking-cache') ctx.setLoading('Preparing Duke Nukem 3D…');
          if (detail.phase === 'downloading') {
            const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
            ctx.setLoading('Preparing Duke Nukem 3D…', `${percent}%`, Math.min(50, 5 + percent * 0.45));
          }
          if (detail.phase === 'restored') ctx.setLoading('Preparing Duke Nukem 3D…');
        }
      });
      document.documentElement.dataset.wasmDataSource = data.entries.every(entry => entry.cached) ? 'cache' : 'container';
      ctx.setLoading('Preparing Duke Nukem 3D…', '', 55);
      launchProfile = profile;
      ctx.elements.graphicsProfile.disabled = true;
      await loadEngine(ctx);
      document.documentElement.dataset.persistence = 'loading';
      if (!attached) {
        await ctx.persistence.attach(engine.FS, { root: ctx.persistence.root });
        session.attach(engine);
        attached = true;
      }
      document.documentElement.dataset.persistence = 'ready';
      if (profile === 'modernized') {
        // Native -cfg also separates its companion *_settings.cfg. Keep saves
        // in the existing game directory, without importing or replacing the
        // user's Classic configuration when this profile is first launched.
        const configPath = `${ctx.persistence.root}/modernized.cfg`;
        if (!engine.FS.analyzePath(configPath).exists) {
          engine.FS.writeFile(configPath, '[Screen Setup]\n');
          ctx.persistence.markDirty();
        }
      }
      await ctx.framework.mountOwnerFiles(engine, data, {
        root: '/game',
        mode: 'memfs',
        preservePaths: true,
        onProgress(detail) {
          if (detail.phase !== 'mounting' || !detail.total) return;
          ctx.setLoading('Preparing Duke Nukem 3D…', `${Math.floor(detail.copied * 100 / detail.total)}%`, 60 + detail.copied * 35 / detail.total);
        }
      });
      engine.FS.chmod('/game', 0o555);
      started = true;
      ctx.setLoading('Starting Duke Nukem 3D…', '', 98);
      const args = ['-game_dir', '/game', '-gamegrp', 'DUKE3D.GRP', '-noautoload', '-nosetup', '-nologo'];
      if (profile === 'modernized') args.push('-cfg', 'modernized.cfg');
      try { engine.callMain(args); }
      catch (error) {
        if (error !== 'unwind') {
          if (!stopped) stop(ctx, 'crashed', String(error));
          throw error;
        }
      }
      if (stopped) return;
      session.preferences();
      ctx.showRuntime(nativeState());
      startTelemetry(ctx);
    },

    readEngineState() { return nativeState(); },
    preferencesChanged(values, ctx) {
      applyProfile(ctx, values.qualityProfile);
      if (started) session.preferences(values);
    },
    startFailed(ctx, error) {
      if (!runtimePromise) {
        launchProfile = null;
        ctx.elements.graphicsProfile.disabled = false;
        engine = null;
      } else if (!stopped) {
        stop(ctx, 'paused', 'Engine initialization failed. Reload to try again. ' + error.message);
      }
    },
    readCaptureIntent() {
      if (pending) nativeState();
      return captureIntent;
    },
    pointerMove(detail) {
      if (!started) return;
      if (detail.captured === true) {
        unlockedPointer = null;
        engine?._Build_WasmPointerDelta?.(Math.round(detail.movementX || 0), Math.round(detail.movementY || 0));
        return;
      }
      if (nativeState() === 'gameplay') {
        const next = { x: Math.round(detail.x), y: Math.round(detail.y) };
        if (unlockedPointer) {
          engine?._Build_WasmPointerDelta?.(next.x - unlockedPointer.x, next.y - unlockedPointer.y);
        }
        unlockedPointer = next;
        return;
      }
      unlockedPointer = null;
      document.documentElement.dataset.buildPointer = `${Math.round(detail.x)},${Math.round(detail.y)}`;
      engine?._Build_WasmPointerMove?.(Math.round(detail.x), Math.round(detail.y));
    },
    pointerButton(detail, event, ctx) {
      if (!started) return;
      if (nativeState() === 'gameplay') {
        forwardPointerButton(detail.button, detail.pressed);
        return;
      }
      if (detail.button === 0 && detail.pressed && nativeStateCode() === 0 && engine?._Duke_WasmMenuId?.() === 110) {
        beginIntent(0, 110);
        ctx?.setEngineState?.('loading', { capture: true, event });
      }
      document.documentElement.dataset.buildPointerButton = `${detail.button}:${detail.pressed ? 'down' : 'up'}@${Math.round(detail.x)},${Math.round(detail.y)}`;
      engine?._Build_WasmPointerMove?.(Math.round(detail.x), Math.round(detail.y));
      forwardPointerButton(detail.button, detail.pressed);
    },
    controllerFrame(detail) {
      if (started && !document.hidden && document.hasFocus?.() !== false) {
        session.controllerFrame(detail, nativeState() !== 'gameplay');
      }
    },
    controllerChanged(detail) {
      if (started && (detail.activeIndex == null || detail.selection === 'disabled')) session.releaseController();
    },
    contextLost(_event, ctx) {
      if (!started) return;
      releaseInput();
      engine.pauseMainLoop?.();
      flushPersistence();
      stop(ctx, 'paused', 'Graphics context lost. Reload the game to restore the renderer from your latest save.');
    },
    contextRestored(_event, ctx) {
      if (stopped === 'paused') ctx.setStatus('Graphics available again. Reload to rebuild the renderer.');
    },
    captureLost() {
      releasePointerButtons();
      if (started && nativeStateCode() === 1 && typeof engine?._Duke_WasmEnsureMenu === 'function') {
        engine._Duke_WasmEnsureMenu();
      }
      clearIntent();
    },
    inputCaptureChanged(captured) {
      pointerCaptured = Boolean(captured);
      if (!captured) releasePointerButtons();
      document.documentElement.dataset.pointerLocked = String(captured);
      unlockedPointer = null;
      if (captured && nativeStateCode() === 1) clearIntent();
      if (started && typeof engine?._Duke_WasmSetPointerLock === 'function') {
        engine._Duke_WasmSetPointerLock(captured ? 1 : 0);
      }
    }
  });
})();
