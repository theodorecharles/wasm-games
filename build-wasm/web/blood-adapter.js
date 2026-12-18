(() => {
  'use strict';

  let engine = null;
  let ownerData = null;
  let started = false;
  let runtimePromise = null;
  let telemetryTimer = 0;
  let lastEscapeAt = 0;
  let session;
  let stopped = '';
  let attached = false;
  let captureUntil = 0;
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
    classic: { script: '/blood.js', wasm: '/blood.wasm', data: '/blood.data', width: 800, height: 600,
      displayMode: '4:3', note: 'Classic Blood at 800×600 with full mouse look.' },
    modernized: { script: '/blood-modernized.js', wasm: '/blood-modernized.wasm', data: '/blood-modernized.data',
      width: 1280, height: 720, displayMode: '16:9',
      note: 'Modernized Blood: 1280×720 widescreen, OpenGL renderer, and full mouse look.' }
  });

  function applyProfile(ctx, requested) {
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
    document.documentElement.dataset.bloodProfile = profile;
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

  function diagnostics() {
    return globalThis.__bloodWasmDiagnostics = globalThis.__bloodWasmDiagnostics || {
      level: null,
      simulationFrames: 0,
      inputSeen: false,
      lastInput: null,
      inputMode: null,
      gameplayInput: false,
      playerPosition: null,
      running: false
    };
  }

  function nativeState() {
    if (stopped) return stopped;
    if (!started || typeof engine?._NBlood_WasmRuntimeState !== 'function') return 'menu';
    const state = ['menu', 'gameplay', 'paused', 'debrief', 'loading'][engine._NBlood_WasmRuntimeState()] || 'menu';
    if (captureUntil && (performance.now() >= captureUntil ||
        (state === 'menu' && !engine._NBlood_WasmCaptureTarget?.() && !engine._NBlood_WasmCaptureIntent?.()) ||
        !['menu', 'loading'].includes(state))) captureUntil = 0;
    return state === 'menu' && captureUntil ? 'loading' : state;
  }

  function captureIntent() {
    if (captureUntil) nativeState();
    return Boolean(started && (captureUntil ||
      (typeof engine?._NBlood_WasmCaptureIntent === 'function' && engine._NBlood_WasmCaptureIntent())));
  }

  function synchronizeState(ctx, event, captureGameplay) {
    const state = nativeState();
    const shouldCapture = captureGameplay && (state === 'gameplay' || (state === 'loading' && captureIntent()));
    if (state !== ctx.shell.engineState() || shouldCapture) {
      ctx.setEngineState(state, shouldCapture
        ? { capture: true, event }
        : undefined);
    }
    return state;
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
          if (path.endsWith('.wasm')) return globalThis.WasmGameFramework.publicUrl(profiles[profile].wasm);
          if (path.endsWith('.data')) return globalThis.WasmGameFramework.publicUrl(profiles[profile].data);
          return globalThis.WasmGameFramework.publicUrl(prefix + path);
        },
        noInitialRun: true,
        print: (...args) => { console.log('[NBlood WASM]', ...args); ctx.log(args.join(' ')); },
        printErr: (...args) => {
          const line = args.join(' ');
          const actionable = line.replace(/\b0\s+error(?:s|\(s\))?(?=\W|$)/gi, '');
          if (/\b(error|fatal|abort|unreachable)\b/i.test(actionable)) {
            console.error('[NBlood WASM]', ...args);
            ctx.log(`ERROR: ${line}`);
          } else {
            console.log('[NBlood WASM]', ...args);
            ctx.log(line);
          }
        },
        setStatus: message => { if (message) ctx.setLoading('Loading Blood engine…'); },
        monitorRunDependencies: remaining => {
          if (remaining) ctx.setLoading('Loading Blood engine…', `${remaining} dependencies remaining`);
        },
        onRuntimeInitialized: () => resolve(engine),
        onAbort: reason => {
          const message = `Blood stopped: ${reason}`;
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

  async function mountOwnerData(ctx, data) {
    await ctx.framework.mountOwnerFiles(engine, data, {
      root: '/game',
      mode: 'memfs',
      preservePaths: true,
      onProgress(detail) {
        if (detail.phase !== 'mounting' || !detail.total) return;
        ctx.setLoading('Preparing Blood…', `${Math.floor(detail.copied * 100 / detail.total)}%`, 60 + detail.copied * 35 / detail.total);
      }
    });
    engine.FS.chmod('/game', 0o555);
  }

  function launchArguments(data) {
    const parameters = new URLSearchParams(location.search);
    const campaign = parameters.get('campaign') === 'cryptic' ? 'cryptic' : 'blood';
    const intro = parameters.get('intro') === '1';
    const rawDemo = parameters.get('demo') || '';
    const demo = /^[A-Za-z0-9_.-]+\.dem$/i.test(rawDemo) ? rawDemo : '';
    const demos = parameters.get('demos') === '1' || Boolean(demo);
    const autostart = parameters.get('autostart') === '1';
    const paths = new Set(data.entries.map(entry =>
      String(entry.mountName || entry.policy.mountName || entry.policy.name || '').toLowerCase()));
    if (campaign === 'cryptic' && !paths.has('cryptic.ini')) {
      throw new Error('Cryptic Passage was requested but its optional data is not installed in this container.');
    }
    const args = ['-game_dir=/game', '-noautoload', '-nosetup'];
    if (profile === 'modernized') args.push('-cfg=modernized.cfg');
    if (campaign === 'cryptic') args.push('-ini=CRYPTIC.INI');
    if (!intro || autostart) args.push('-quick');
    if (!demos || autostart) args.push('-nodemo');
    else if (demo) args.push(`-playback=${demo}`);
    if (autostart) args.push(campaign === 'cryptic' ? '-map=CP01.MAP' : '-map=E1M1.MAP');
    document.documentElement.dataset.campaign = campaign;
    document.documentElement.dataset.intro = String(intro);
    document.documentElement.dataset.demos = String(demos && !autostart);
    if (demo && !autostart) document.documentElement.dataset.demo = demo;
    else delete document.documentElement.dataset.demo;
    return args;
  }

  function startTelemetry(ctx) {
    window.clearInterval(telemetryTimer);
    telemetryTimer = window.setInterval(() => {
      const state = nativeState();
      session.sample(state);
      if (state !== ctx.shell.engineState()) synchronizeState(ctx, null, false);
      if (typeof engine?._NBlood_WasmControlsMask === 'function') {
        const mask = engine._NBlood_WasmControlsMask();
        document.documentElement.dataset.bloodControlsMask = String(mask);
        document.documentElement.dataset.bloodControlsValid = String(mask === 31);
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
    try { engine?._NBlood_WasmFlushPersistence?.(); }
    catch (error) { console.warn('[NBlood WASM] Could not flush configuration', error); }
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
    captureUntil = 0;
    window.clearInterval(telemetryTimer);
    diagnostics().running = false;
    ctx.log(message);
    session.recovery(state, message);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx, buildSession) {
      session = buildSession;
      const requested = new URLSearchParams(location.search).get('profile');
      applyProfile(ctx, requested || ctx.elements.graphicsProfile.value);
      diagnostics();
      document.documentElement.dataset.audioState = 'not-created';
      document.documentElement.dataset.persistence = 'not-started';
      const manifest = await fetch(globalThis.WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`Blood data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.blood || manifest;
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
        if (scan == null || typeof engine?._Build_WasmKeyEvent !== 'function') return;
        document.documentElement.dataset.buildLastScan = String(scan);
        session.keyEvent(scan, pressed);
        if (pressed && event.code === 'Enter' && nativeState() === 'menu' && engine?._NBlood_WasmCaptureTarget?.()) {
          captureUntil = performance.now() + 30000;
        }
        if (pressed && event.code === 'Escape') captureUntil = 0;
        event.stopPropagation();
        if (nativeState() !== 'gameplay' && !event.ctrlKey && !event.metaKey && !event.altKey) event.preventDefault();
      };
      ctx.elements.canvas.addEventListener('keydown', event => publishKey(event, true));
      ctx.elements.canvas.addEventListener('keyup', event => publishKey(event, false));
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
      // The adapter owns menu input and framework-normalized relative gameplay
      // deltas. Suppress SDL's parallel compatibility event path so
      // menuCursor:none cannot wake a native menu cursor and locked movement
      // is never applied twice.
      ctx.elements.canvas.addEventListener('mousemove', event => event.stopImmediatePropagation(), true);
      document.addEventListener('keyup', event => {
        if (!started || (event.key !== 'Enter' && event.key !== 'Escape')) return;
        queueMicrotask(() => synchronizeState(ctx, event, true));
      });
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape') lastEscapeAt = performance.now();
      }, true);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') { releaseInput(); flushPersistence(); }
        else void ctx.shell.resumeAudio();
      });
      window.addEventListener('pagehide', () => { releaseInput(); flushPersistence(); });
      window.addEventListener('nblood-exit', event => {
        if (!started) return;
        if (event.detail?.error) return stop(ctx, 'crashed', event.detail.error);
        started = false;
        stopped = 'launcher';
        captureUntil = 0;
        diagnostics().running = false;
        window.clearInterval(telemetryTimer);
        return session.exit(event.detail?.restart === true);
      });
    },

    async start(ctx) {
      if (session.requiresReload) return session.reload();
      if (started) return;
      applyProfile(ctx, ctx.elements.graphicsProfile.value);
      void ctx.shell.resumeAudio();
      ctx.setLoading('Preparing Blood…', '', 5);
      const data = await ctx.dataClient.load(ownerData, {
        onProgress(detail) {
          if (detail.phase === 'checking-cache') ctx.setLoading('Preparing Blood…');
          if (detail.phase === 'downloading') {
            const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
            ctx.setLoading('Preparing Blood…', `${percent}%`, Math.min(50, 5 + percent * 0.45));
          }
          if (detail.phase === 'restored') ctx.setLoading('Preparing Blood…');
        }
      });
      document.documentElement.dataset.wasmDataSource = data.entries.every(entry => entry.cached) ? 'cache' : 'container';
      const args = launchArguments(data);
      ctx.setLoading('Loading Blood engine…', '', 55);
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
        // -cfg also selects separate *_cvars.cfg and *_settings.cfg files.
        // Keep the existing save directory and never import/overwrite Classic.
        const configPath = `${ctx.persistence.root}/modernized.cfg`;
        if (!engine.FS.analyzePath(configPath).exists) {
          engine.FS.writeFile(configPath, '[Screen Setup]\n');
          ctx.persistence.markDirty();
        }
      }
      await mountOwnerData(ctx, data);
      started = true;
      diagnostics().running = true;
      ctx.setLoading('Starting Blood…', '', 98);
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
    readCaptureIntent() { return captureIntent(); },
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
      engine?._Build_WasmPointerMove?.(Math.round(detail.x), Math.round(detail.y));
    },
    pointerButton(detail, event, ctx) {
      if (!started) return;
      if (nativeState() === 'gameplay') {
        forwardPointerButton(detail.button, detail.pressed);
        return;
      }
      if (detail.button === 0 && detail.pressed && nativeState() === 'menu' && engine?._NBlood_WasmCaptureTarget?.()) {
        captureUntil = performance.now() + 30000;
        ctx?.setEngineState?.('loading', { capture: true, event });
      }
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
    captureLost(_detail, ctx) {
      releasePointerButtons();
      if (started && performance.now() - lastEscapeAt > 750 &&
          typeof engine?._NBlood_WasmEnsureMenu === 'function') engine._NBlood_WasmEnsureMenu();
      captureUntil = 0;
      if (started) synchronizeState(ctx, null, false);
    },
    inputCaptureChanged(captured) {
      pointerCaptured = Boolean(captured);
      if (!captured) releasePointerButtons();
      document.documentElement.dataset.pointerLocked = String(captured);
      unlockedPointer = null;
      if (captured) captureUntil = 0;
      if (started && typeof engine?._NBlood_WasmSetPointerLock === 'function') {
        engine._NBlood_WasmSetPointerLock(captured ? 1 : 0);
      }
    }
  });
})();
