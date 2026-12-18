(() => {
  'use strict';

  let engine = null;
  let ownerData = null;
  let variant = 'wolf3d';
  let runtimePromise = null;
  let starting = null;
  let failed = null;
  let exited = false;
  let started = false;
  let stateTimer = 0;
  let saveKey = null;
  let pendingCommit = null;
  let returning = null;
  let sampleTime, frameStart, frameTarget;
  let lastEscapeAt = -Infinity;
  let persistentMount = null;
  let publicUrl = null;
  const controllerHeld = new Set();
  const controllerPending = new Set();
  let controllerState = '';
  let controllerButtons = 0;
  let carryButtons = 0;
  const profiles = new Map([
    ['classic', [320, 240]], ['compact', [640, 480]],
    ['default', [960, 720]], ['high', [1280, 960]]
  ]);

  const engines = Object.freeze({
    wolf3d: '/wolf3d.js',
    spear: '/spear.js'
  });

  function gameTitle() {
    return variant === 'spear' ? 'Spear of Destiny' : 'Wolfenstein 3D';
  }

  const controllerKeys = Object.freeze({
    backspace: 8, enter: 13, escape: 27, yes: 121, no: 110,
    up: 273, down: 274, right: 275, left: 276
  });

  function nativeState(code) {
    if (failed) return 'crashed';
    if (!started) return starting ? 'loading' : 'launcher';
    const current = code ?? engine._WolfWasm_BrowserRuntimeState();
    // A shell or controller read can observe a brief load, restart or
    // different panel between polls. Don't carry Enter into the next one.
    if (saveKey) {
      if (current === 2 && saveKey.saved) saveKey.returned = true;
      else if (current !== 4 || saveKey.returned) cancelSaveKey();
    }
    return ['loading', 'menu', 'gameplay', 'debrief', 'paused', 'loading', 'loading', 'crashed',
      'paused', 'debrief'][current] || 'loading';
  }

  function captureIntent() {
    const intent = Boolean(started && typeof engine?._WolfWasm_BrowserCaptureIntent === 'function' &&
      engine._WolfWasm_BrowserCaptureIntent());
    if (intent) cancelSaveKey();
    return intent;
  }

  function cancelSaveKey() { saveKey = null; }

  function saveSurfaceActive(ctx) {
    const { canvas, runtime } = ctx.elements;
    return globalThis.navigator?.userActivation?.isActive === true &&
      !document.hidden && document.hasFocus?.() === true && !document.pointerLockElement &&
      canvas.isConnected && !canvas.hidden && !runtime?.hidden &&
      document.activeElement && [canvas, runtime, document.body, document.documentElement].includes(document.activeElement) &&
      !document.activeElement?.isContentEditable;
  }

  function synchronizeState(ctx, code) {
    const state = nativeState(code);
    const prior = ctx.shell.engineState();
    // A label confirm can spend longer than the shell's ordinary key
    // window writing the save, syncing IDBFS and finishing the native fade.
    // Only a confirmed save going directly back to play may reuse Enter.
    const key = code === 2 && prior === 'paused' ? saveKey : null;
    const now = performance.now();
    if (saveKey && (code !== 4 || now > saveKey.until || !saveSurfaceActive(ctx))) cancelSaveKey();
    if (state !== 'gameplay') resetFrameSample();
    if (prior !== state) {
      // Leave the normal path to the shared shell. It consumes Enter
      // itself on transitions within the original 500 ms window.
      if (key?.saved && now > key.after && now <= key.until && saveSurfaceActive(ctx))
        ctx.setEngineState(state, { capture: true, event: key.event });
      else ctx.setEngineState(state);
    }
    return state;
  }

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = source;
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load ${source}.`));
      document.head.appendChild(script);
    });
  }

  function trackPersistentWrites(FS, mount, ctx) {
    if (!mount || typeof FS.write !== 'function') return;
    const changed = new WeakSet();
    const originalWrite = FS.write.bind(FS);
    FS.write = (stream, ...args) => {
      const written = originalWrite(stream, ...args);
      const path = String(stream?.path || (stream?.node && typeof FS.getPath === 'function' ? FS.getPath(stream.node) : '') || '');
      if (written > 0 && !engine.wolfCommitting && !path.endsWith('.pending') &&
          (path === mount.root || path.startsWith(`${mount.root}/`))) {
        changed.add(stream);
        mount.markDirty();
      }
      return written;
    };
    // A complete native save or config record is durable sooner than the
    // periodic fallback. Never force a sync midway through the record.
    if (typeof FS.close === 'function') {
      const originalClose = FS.close.bind(FS);
      FS.close = stream => {
        const result = originalClose(stream);
        if (changed.delete(stream)) void mount.save().catch(error => ctx.log(error));
        return result;
      };
    }
  }

  // The proxy worker writes and validates a temporary file first. It waits
  // for the sync result before it updates the menu or reports success.
  function installSaveCommit(module, mount, ctx) {
    const fs = module.FS;
    async function commit(temp, path) {
      if (!path.startsWith(mount.root + '/') || temp !== path + '.pending') return false;
      let previous, replaced = false;
      try {
        const exists = fs.analyzePath(path).exists;
        const mtime = exists ? Number(fs.stat(path).mtime) : 0;
        if (exists) previous = fs.readFile(path);
        fs.rename(temp, path);
        replaced = true;
        // IDBFS compares timestamps and can miss same-millisecond changes.
        fs.utime(path, Date.now(), Math.max(Date.now(), mtime + 1));
        mount.markDirty();
        if (!await mount.save()) throw new Error('Browser storage is unavailable.');
        return true;
      } catch (error) {
        if (replaced) {
          if (previous) fs.writeFile(path, previous);
          else fs.unlink(path);
          mount.markDirty();
        }
        ctx.log(`[Wolf4SDL] Save failed: ${error}`);
        return false;
      }
    }
    module.wolfCommit = (temp, path) => {
      if (module.wolfCommitting) return -1;
      const key = saveKey;
      if (key) {
        const slot = variant === 'spear' ? /^savegam\d\.sod$/i : /^savegam\d\.wl6$/i;
        if (key.saved || !slot.test(String(path).slice(mount.root.length + 1))) cancelSaveKey();
      }
      module.wolfCommitting = true;
      module.wolfCommitResult = 0;
      document.documentElement.dataset.wolfSaveStatus = 'saving';
      pendingCommit = commit(temp, path).catch(error => {
        ctx.log(`[Wolf4SDL] Restore failed: ${error}`);
        return false;
      }).then(ok => {
        if (key && key === saveKey) {
          if (ok) key.saved = true;
          else cancelSaveKey();
        }
        module.wolfCommitResult = ok ? 1 : -1;
        module.wolfCommitting = false;
        document.documentElement.dataset.wolfSaveStatus = ok ? 'saved' : 'failed';
        pendingCommit = null;
        return ok;
      });
      return 0;
    };
  }

  function controllerKey(code, pressed) {
    if (!started || typeof engine?._WolfWasm_BrowserControllerKey !== 'function') return;
    const next = Boolean(pressed);
    if (controllerHeld.has(code) === next) return;
    if (next) controllerHeld.add(code);
    else controllerHeld.delete(code);
    controllerPending.add(code);
    engine._WolfWasm_BrowserControllerKey(code, next ? 1 : 0);
  }

  function releaseController() {
    // A button can be up while its short tap is still pending on the worker.
    if (started) for (const code of controllerPending) engine._WolfWasm_BrowserControllerKey(code, -1);
    controllerPending.clear();
    controllerHeld.clear();
    if (started && controllerState === 'gameplay') engine._WolfWasm_BrowserControllerFrame(0, 0, 0, -1);
    controllerState = '';
    controllerButtons = carryButtons = 0;
  }

  function applyControllerFrame(detail) {
    if (!started || !detail?.actions) return;
    const actions = detail.actions;
    if (saveKey && Object.values(actions).some(value => Math.abs(value) >= 0.4)) cancelSaveKey();
    const state = nativeState();
    const active = value => Number(value) >= 0.4;
    const buttons = (active(actions.attack) ? 1 : 0) |
      (active(actions.jump) || active(actions.reload) ? 2 : 0) |
      (active(actions.sprint) || active(actions.crouch) ? 4 : 0) |
      (active(actions.previousWeapon) ? 8 : 0) |
      (active(actions.nextWeapon) || active(actions.weapon) ? 16 : 0) |
      (active(actions.melee) ? 32 : 0) | (active(actions.menu) ? 64 : 0) |
      (active(actions.altAttack) ? 128 : 0);
    if (controllerState !== state) {
      // A held Start must not cancel its own pause. A held menu selection
      // must not be interpreted as a new action once the level begins.
      const held = controllerButtons;
      releaseController();
      carryButtons = held;
      controllerState = state;
    }
    controllerButtons = buttons;
    carryButtons &= buttons;
    const fresh = buttons & ~carryButtons;
    if (state === 'loading' || state === 'crashed') return;
    if (state !== 'gameplay') {
      controllerKey(controllerKeys.up, active(actions.forward));
      controllerKey(controllerKeys.down, active(actions.backward));
      controllerKey(controllerKeys.left, active(actions.left));
      controllerKey(controllerKeys.right, active(actions.right));
      controllerKey(controllerKeys.enter, (fresh & 1) || ((fresh & 2) && active(actions.jump)));
      controllerKey(controllerKeys.backspace, (fresh & 2) && active(actions.reload));
      controllerKey(controllerKeys.escape, (fresh & (64 | 128)) || ((fresh & 4) && active(actions.crouch)));
      controllerKey(controllerKeys.yes, (fresh & 16) && active(actions.weapon));
      controllerKey(controllerKeys.no, fresh & 8);
      return;
    }

    // Native PollControls scales by engine tics and combines with keyboard
    // state. Right-stick turn never requires browser pointer lock.
    const axis = value => Math.round(Math.max(-1, Math.min(1, value || 0)) * 100);
    engine._WolfWasm_BrowserControllerFrame(
      axis((actions.right || 0) - (actions.left || 0)),
      axis((actions.backward || 0) - (actions.forward || 0)),
      axis(actions.lookX), fresh);
  }

  async function sha256Hex(file) {
    if (!globalThis.crypto?.subtle) throw new Error('SHA-256 verification requires HTTPS or localhost.');
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  }

  function failEngine(ctx, reason) {
    if (failed) return failed;
    cancelSaveKey();
    failed = new Error(`${gameTitle()} stopped: ${reason}. Reload the page to restart.`);
    window.clearInterval(stateTimer);
    stopWallQuality();
    resetFrameSample();
    // A failed Wasm instance cannot safely be entered again, even to release input.
    started = false;
    ctx.log(failed.message);
    ctx.setEngineState('crashed', { message: failed.message });
    ctx.setStatus?.(failed.message, true);
    return failed;
  }

  function prepareIndexedVideo() {
    const { SDL } = globalThis;
    SDL.defaults.copyOnLock = false;
    const original = SDL.copyIndexedColorData;
    if (typeof original !== 'function' || typeof globalThis.growMemViews !== 'function' ||
        !(globalThis.HEAPU8 instanceof Uint8Array) || !('discardOnLock' in SDL.defaults)) return;

    // Every Wolf surface is indexed. Its authoritative pixels stay in Wasm,
    // and SDL_SetColors writes alpha 255 for each entry, including during fades.
    // Reuse the ImageData instead of reading the previous canvas on each lock.
    SDL.defaults.discardOnLock = true;
    SDL.defaults.opaqueFrontBuffer = false;
    SDL.copyIndexedColorData = function(surface) {
      const { width, height, image, buffer, colors32 } = surface;
      const count = width * height;
      if (arguments.length !== 1 || !buffer || !colors32 || colors32.length !== 256 ||
          !image?.data || image.data.byteLength !== count * 4) return original.apply(this, arguments);

      // The worker waits on this synchronous unlock. Refresh the shared heap
      // view once per upload, and use the actual dimensions of small latch tiles.
      globalThis.growMemViews();
      const heap = globalThis.HEAPU8;
      if (buffer + count > heap.length) return original.apply(this, arguments);
      const pixels = image.data32 ||= new Uint32Array(image.data.buffer, image.data.byteOffset, count);
      for (let i = 0; i < count; ++i) pixels[i] = colors32[heap[buffer + i]];
    };
  }

  async function loadEngine(ctx) {
    if (runtimePromise) return runtimePromise;
    runtimePromise = new Promise((resolve, reject) => {
      engine = globalThis.Module = {
        canvas: ctx.elements.canvas,
        locateFile: file => publicUrl(`/${file}`),
        noInitialRun: true,
        preRun: [prepareIndexedVideo],
        print: (...args) => ctx.log(`[Wolf4SDL] ${args.join(' ')}`),
        printErr: (...args) => {
          const line = args.join(' ');
          ctx.log(`[Wolf4SDL] ${line}`);
          if (line.startsWith('worker sent an error!')) reject(failEngine(ctx, line));
        },
        onAbort: reason => reject(failEngine(ctx, reason)),
        setStatus: message => { if (message) ctx.setLoading(`Loading ${gameTitle()} engine…`); },
        monitorRunDependencies: remaining => {
          if (remaining) ctx.setLoading(`Loading ${gameTitle()} engine…`, `${remaining} dependencies remaining`);
        },
        onRuntimeInitialized: () => resolve(engine)
      };
      loadScript(publicUrl(engines[variant])).catch(error => {
        // No script executed. A transient network failure may be retried
        // without creating a second pthread or native game loop.
        runtimePromise = null;
        engine = null;
        reject(error);
      });
    });
    return runtimePromise;
  }

  function returnToLauncher(ctx) {
    // Repeated Play requests during native shutdown share the same flush.
    if (!returning) returning = finishExit(ctx).finally(() => { returning = null; });
    return returning;
  }

  async function finishExit(ctx) {
    cancelSaveKey();
    // A proxied worker cannot run main twice. On an explicit native Quit,
    // wait for the final config write before restoring a fresh launch page.
    exited = true;
    started = false;
    window.clearInterval(stateTimer);
    stopWallQuality();
    resetFrameSample();
    ctx.showLoading();
    ctx.setLoading('Saving settings…');
    try {
      // Wait for the slot transaction to finish before taking the final
      // snapshot. A failed write may still be restoring the prior slot.
      if (pendingCommit && !await pendingCommit) {
        if (!failed) {
          ctx.showLauncher();
          ctx.setStatus('The last save failed. Press Play to retry syncing existing files.', true);
        }
        return;
      }
      if (failed) return;
      if (!await persistentMount.save()) throw new Error('Storage is unavailable.');
      if (!failed) window.location.reload();
    } catch (error) {
      if (failed) return;
      ctx.showLauncher();
      ctx.setStatus(`Could not save settings. Press Play to retry. ${error.message}`, true);
    }
  }

  let wallQuality;

  function prepareWallQuality(ctx) {
    const field = ctx.elements.dynamicQuality;
    if (ctx.config?.dynamicQuality !== true || !field) return;
    const profile = ctx.elements.graphicsProfile;
    if (profile) {
      const refresh = () => {
        field.disabled = profile.value === 'classic';
        field.title = field.disabled ? 'Classic already uses the original wall resolution.' :
          'Temporarily reduce horizontal wall detail when frame delivery falls behind.';
      };
      profile.addEventListener('change', refresh);
      refresh();
    }
    // Past shells saved true from a hidden checkbox. Only honor a stored
    // preference after that checkbox was explicitly changed for this game.
    const key = 'wolf4sdl-family.wall-detail-v1.' + variant;
    const explicit = ctx.framework.readLaunchPreferences(ctx.config, location.search, variant);
    let chosen = false;
    try { chosen = localStorage.getItem(key) === '1'; } catch (_) {}
    field.checked = explicit.dynamicQuality ?? (chosen && field.checked);
    field.addEventListener('change', () => {
      try { localStorage.setItem(key, '1'); } catch (_) {}
    });
  }

  function stopWallQuality() {
    wallQuality?.stop();
    wallQuality = undefined;
    delete document.documentElement.dataset.wolfWallSpan;
  }

  function setupWallQuality(ctx, width) {
    if (ctx.config?.dynamicQuality !== true || width < 640) return;
    if (typeof engine._WolfWasm_BrowserWallSpan !== 'function' ||
        typeof ctx.framework.createQualityController !== 'function') {
      if (ctx.elements.dynamicRow) ctx.elements.dynamicRow.hidden = true;
      ctx.log('Adaptive wall detail unavailable. Continuing at full detail.');
      return;
    }
    const levels = width >= 1280 ? [1, 2, 4] : [1, 2];
    wallQuality = ctx.framework.createQualityController({
      profiles: levels,
      targetFps: frameTarget,
      sampleCount: 60,
      cooldown: 3000,
      enabled: false,
      getFrameCount: () => nativeState() === 'gameplay'
        ? engine._WolfWasm_BrowserPresentedFrames() >>> 0 : null,
      apply(span) {
        if (!started || failed) return;
        document.documentElement.dataset.wolfWallSpan = String(engine._WolfWasm_BrowserWallSpan(span));
      }
    });
    updateWallQuality(ctx.preferences?.values()?.dynamicQuality);
  }

  function updateWallQuality(enabled) {
    if (!wallQuality) return;
    const state = wallQuality.state();
    if (enabled === undefined) enabled = state.enabled;
    if (state.enabled === enabled && state.targetFps === frameTarget) return;
    wallQuality.stop();
    wallQuality.setTargetFps(frameTarget);
    wallQuality.setEnabled(enabled);
    if (state.index) wallQuality.setProfile(0);
    if (enabled) wallQuality.start();
  }


  function resetFrameSample() {
    sampleTime = undefined;
    delete document.documentElement.dataset.wolfFps;
  }

  function applyFrameRate(value) {
    const fps = Number(value);
    const next = engine._WolfWasm_BrowserFrameRate([30, 35, 60, 70].includes(fps) ? fps : 70);
    if (next !== frameTarget) resetFrameSample();
    frameTarget = next;
    document.documentElement.dataset.wolfFpsTarget = String(next);
  }

  function startStatePolling(ctx) {
    window.clearInterval(stateTimer);
    stateTimer = window.setInterval(() => {
      if (!started) return;
      const code = engine._WolfWasm_BrowserRuntimeState();
      if (code === 6) return void returnToLauncher(ctx);
      if (code === 7) return void failEngine(ctx, 'Native engine error');
      const state = synchronizeState(ctx, code);
      const stats = document.documentElement.dataset;
      const frames = engine._WolfWasm_BrowserPresentedFrames() >>> 0;
      stats.wolfPresentedFrames = String(frames);
      const now = performance.now();
      // Discard intervals that straddle a cap change, hidden tab or sleep.
      if (document.hidden || (sampleTime !== undefined && now - sampleTime > 2000)) resetFrameSample();
      if (state === 'gameplay' && !document.hidden && (sampleTime === undefined || now - sampleTime >= 1000)) {
        if (sampleTime !== undefined)
          stats.wolfFps = (((frames - frameStart) >>> 0) * 1000 / (now - sampleTime)).toFixed(1);
        sampleTime = now;
        frameStart = frames;
      }
      if (typeof engine?._WolfWasm_BrowserControlsMask === 'function') {
        const mask = engine._WolfWasm_BrowserControlsMask();
        document.documentElement.dataset.wolf3dControlsMask = String(mask);
        document.documentElement.dataset.wolf3dControlsValid = String(mask === 31);
      }
      if (typeof engine?._WolfWasm_BrowserInputDiagnostics === 'function') {
        document.documentElement.dataset.wolfInputFlags = String(engine._WolfWasm_BrowserInputDiagnostics(0));
        document.documentElement.dataset.wolfKeyEdges = String(engine._WolfWasm_BrowserInputDiagnostics(1));
        document.documentElement.dataset.wolfMouseEdges = String(engine._WolfWasm_BrowserInputDiagnostics(2));
        document.documentElement.dataset.wolfMouseSample = String(engine._WolfWasm_BrowserInputDiagnostics(3));
      }
      if (typeof engine?._WolfWasm_BrowserPreparedDigiSounds === 'function') {
        document.documentElement.dataset.wolfAudioPrepared = String(engine._WolfWasm_BrowserPreparedDigiSounds());
        document.documentElement.dataset.wolfAudioDigiStarts = String(engine._WolfWasm_BrowserDigiStarts());
        document.documentElement.dataset.wolfAudioActive = String(engine._WolfWasm_BrowserActiveDigiChannels());
      }
    }, 100);
  }

  async function launch(ctx) {
    void ctx.shell.resumeAudio();
    const requested = ctx.preferences?.values()?.qualityProfile;
    const profile = profiles.has(requested) ? requested : 'default';
    const [width, height] = profiles.get(profile);
    ctx.elements.canvas.width = width;
    ctx.elements.canvas.height = height;
    document.documentElement.dataset.wolfProfile = profile;
    ctx.setLoading(`Preparing ${gameTitle()}…`, '', 5);
    const data = await ctx.dataClient.load(ownerData, {
      onProgress(detail) {
        if (detail.phase === 'checking-cache') ctx.setLoading(`Preparing ${gameTitle()}…`);
        if (detail.phase === 'downloading') {
          const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
          ctx.setLoading(`Preparing ${gameTitle()}…`, `${percent}%`, Math.min(55, 5 + percent / 2));
        }
        if (detail.phase === 'restored') ctx.setLoading(`Preparing ${gameTitle()}…`);
      }
    });
    document.documentElement.dataset.wasmDataSource = data.entries.every(entry => entry.cached) ? 'cache' : 'container';
    ctx.setLoading(`Loading ${gameTitle()} engine…`, '', 60);
    await loadEngine(ctx);
    if (failed) throw failed;
    if (['RuntimeState', 'MenuPointer', 'ControllerFrame', 'ControllerKey', 'FrameRate', 'PresentedFrames', 'Continue'].some(
      name => typeof engine['_WolfWasm_Browser' + name] !== 'function')) {
      throw failEngine(ctx, 'Stale engine files');
    }
    ctx.setLoading(`Preparing ${gameTitle()}…`, '', 75);
    await ctx.framework.mountOwnerFiles(engine, data, {
      root: '/game',
      mode: 'memfs',
      onProgress(detail) {
        if (detail.phase === 'mounting' && detail.total) {
          ctx.setLoading(`Preparing ${gameTitle()}…`, `${Math.floor(detail.copied * 100 / detail.total)}%`,
            75 + detail.copied * 20 / detail.total);
        }
      }
    });
    if (failed) throw failed;
    persistentMount = await ctx.persistence.attach(engine.FS, { root: ctx.persistence.root });
    if (failed) throw failed;
    trackPersistentWrites(engine.FS, persistentMount, ctx);
    installSaveCommit(engine, persistentMount, ctx);
    try {
      applyFrameRate(ctx.preferences?.values()?.targetFps);
      started = true;
      ctx.setLoading(`Starting ${gameTitle()}…`, '', 98);
      try {
        engine.callMain(['--res', String(width), String(height), '--datadir', '/game', '--configdir', persistentMount.root]);
      } catch (error) {
        if (error !== 'unwind') throw error;
      }
      if (failed) throw failed;
      const initialState = nativeState();
      if (initialState === 'crashed') throw new Error('Native engine error');
      ctx.showRuntime(initialState);
      setupWallQuality(ctx, width);
      startStatePolling(ctx);
    } catch (error) {
      // Once the write hooks are installed, replaying this launch would
      // attach storage twice and potentially start another native worker.
      throw failEngine(ctx, error);
    }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx) {
      const capability = ctx.framework.requireCapabilities({
        wasm: true, indexedDb: true, workers: true, sharedArrayBuffer: true
      });
      if (!capability.supported) throw new Error(`This browser is missing: ${capability.missing.join(', ')}.`);
      variant = String(ctx.variant || 'wolf3d').toLowerCase();
      if (!Object.hasOwn(engines, variant)) throw new Error(`Unsupported Wolf4SDL variant: ${variant}.`);
      prepareWallQuality(ctx);
      publicUrl = value => ctx.framework.publicUrl(value);
      // Emscripten's packaged SDL driver still resolves its display as
      // "#canvas" even when Module.canvas points at the framework element.
      ctx.elements.canvas.id = 'canvas';
      const manifest = await fetch(publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`${gameTitle()} data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.[variant];
      if (!policy) throw new Error(`Wolf4SDL data policy is missing variant: ${variant}.`);
      ownerData = ctx.framework.createOwnerDataSet({
        namespace: policy.namespace,
        version: policy.version,
        files: policy.files.map(spec => ({
          ...spec,
          // Wolf4SDL's Unix data probe uses lowercase DOS extensions while
          // Steam commonly installs uppercase filenames.
          mountName: spec.name.toLowerCase(),
          validate: async file => {
            ctx.setLoading(`Preparing ${gameTitle()}…`);
            if (await sha256Hex(file) !== spec.sha256) throw new Error(`${spec.name} failed SHA-256 verification.`);
          }
        }))
      });
      ctx.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      // The framework owns absolute menu coordinates and captured movementX.
      // Suppress SDL's parallel raw motion so it cannot double-count deltas.
      ctx.elements.canvas.addEventListener('mousemove', event => event.stopImmediatePropagation(), true);
      const cancelMenuPointer = () => {
        if (started) engine?._WolfWasm_BrowserMenuPointer?.(0, 0, -2, 0);
      };
      ctx.elements.canvas.addEventListener('pointercancel', cancelMenuPointer);
      window.addEventListener('pointerdown', cancelSaveKey, true);
      document.addEventListener('focusin', () => {
        if (saveKey && !saveSurfaceActive(ctx)) cancelSaveKey();
      });
      document.addEventListener('visibilitychange', () => { cancelSaveKey(); resetFrameSample(); });
      ctx.elements.canvas.addEventListener('lostpointercapture', () => {
        if (!captureIntent()) cancelMenuPointer();
      });
      window.addEventListener('blur', () => {
        cancelSaveKey();
        cancelMenuPointer();
        releaseController();
        lastEscapeAt = -Infinity;
      });
      // The shared framework owns trusted Enter/Escape recapture. A keyup
      // by itself must not steal focus from another control or window.
      document.addEventListener('keydown', event => {
        if (event.isTrusted && !event.repeat) cancelSaveKey();
        if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey ||
            (event.target && ![ctx.elements.canvas, document.body, document.documentElement].includes(event.target))) return;
        if (started && event.isTrusted && event.target && event.key === 'Enter' && !event.repeat && !event.shiftKey &&
            !event.isComposing && !event.target?.isContentEditable && !engine.wolfCommitting &&
            ctx.shell.engineState() === 'paused' && engine._WolfWasm_BrowserRuntimeState() === 4 &&
            saveSurfaceActive(ctx)) {
          const now = performance.now();
          saveKey = { event, after: now + 500, until: now + 4000, saved: false };
        }
        if (started && event.isTrusted && !event.repeat && ['Enter', ' ', 'Escape'].includes(event.key) &&
            engine._WolfWasm_BrowserContinue()) {
          event.stopImmediatePropagation();
          event.preventDefault();
          ctx.setEngineState('loading', { capture: true, event });
          return;
        }
        if (started && event.isTrusted && event.key === 'Escape' && nativeState() === 'gameplay')
          lastEscapeAt = performance.now();
      }, true);
    },

    async start(ctx) {
      cancelSaveKey();
      if (failed) throw failed;
      if (starting) return starting;
      if (exited) return returnToLauncher(ctx);
      if (started) {
        void ctx.shell.resumeAudio();
        ctx.showRuntime(nativeState());
        return;
      }
      starting = launch(ctx).catch(error => {
        // The bootstrap offers Play again for a rejected launch. A poisoned
        // Wasm runtime needs the reload action already shown by failEngine.
        if (!failed || ctx.shell.engineState() !== 'crashed') throw error;
      });
      try { await starting; } finally { starting = null; }
    },

    readEngineState() { return nativeState(); },
    readCaptureIntent() { return captureIntent(); },
    preferencesChanged(values) {
      if (!started) return;
      if (values?.targetFps != null) applyFrameRate(values.targetFps);
      updateWallQuality(values?.dynamicQuality);
    },
    pointerMove(detail) {
      if (!started) return;
      if (detail?.captured === true) {
        engine?._WolfWasm_BrowserControllerMouse?.(Math.round(detail.movementX || 0), 0);
      } else if (['menu', 'paused'].includes(nativeState()) && detail?.inside !== false &&
                 Number.isFinite(detail?.x) && Number.isFinite(detail?.y)) {
        engine?._WolfWasm_BrowserMenuPointer?.(Math.floor(detail.x), Math.floor(detail.y), -1, 0);
      }
    },
    pointerButton(detail) {
      if (!started || detail?.captured === true) return;
      if (detail?.inside === false || !Number.isFinite(detail?.x) || !Number.isFinite(detail?.y)) {
        engine?._WolfWasm_BrowserMenuPointer?.(0, 0, -2, 0);
        return;
      }
      if (detail.button === 0 && detail.pressed === false && engine._WolfWasm_BrowserContinue()) return;
      if (['menu', 'paused'].includes(nativeState()))
        engine._WolfWasm_BrowserMenuPointer(Math.floor(detail.x), Math.floor(detail.y), Number(detail.button), detail.pressed ? 1 : 0);
    },
    captureLost(_detail, ctx) {
      if (failed) return;
      if (started && performance.now() - lastEscapeAt > 750 &&
          typeof engine?._WolfWasm_BrowserOpenMenu === 'function') engine._WolfWasm_BrowserOpenMenu();
      lastEscapeAt = -Infinity;
      if (started) synchronizeState(ctx);
      if (!pendingCommit && !exited) persistentMount?.save().catch(error => ctx.log(error));
    },
    inputCaptureChanged(captured) {
      cancelSaveKey();
      // The worker may not have consumed the click when Chrome grants lock.
      if (started && !captureIntent()) engine?._WolfWasm_BrowserMenuPointer?.(0, 0, -2, 0);
      if (captured) lastEscapeAt = -Infinity;
      if (started && typeof engine?._WolfWasm_BrowserSetInputCaptured === 'function') {
        engine._WolfWasm_BrowserSetInputCaptured(captured ? 1 : 0);
      }
    },
    controllerFrame(detail) {
      applyControllerFrame(detail);
    },
    controllerChanged(detail) {
      if (!detail?.connected || detail.selection === 'disabled' || detail.activeIndex == null) releaseController();
    }
  });
})();
