/* global WasmGameAdapter, OPENUT */
(() => {
  'use strict';

  const runtimeUrl = name => globalThis.WasmGameFramework.publicUrl(`/runtime/${name}`);
  const STATE_NAMES = Object.freeze(['launcher', 'loading', 'menu', 'gameplay', 'paused', 'debrief', 'crashed']);

  const runtime = {
    context: null,
    module: null,
    bootLog: [],
    persist: null,
    started: false,
    failed: false,
    interrupted: false,
    exiting: false,
    starting: null,
    lastEscapeAt: -Infinity,
    requestedSize: null,
    profileScale: 1,
    scale: 1,
    targetFps: 60,
    frameMeter: null,
    adaptive: false,
    pressure: 0,
    controllerHeld: new Set(),
    controllerMode: null,
    controllerIndex: null,
    moving: false,
    menuPointer: null,
    menuPressed: false,
    waitingForNeutral: false,
    lookCarryX: 0,
    lookCarryY: 0
  };

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const documentRef = globalThis.document;
      if (!documentRef?.createElement || !documentRef.head) {
        reject(new Error(`Could not load ${source}.`));
        return;
      }
      const script = documentRef.createElement('script');
      script.src = source;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error(`Could not load ${source}.`));
      documentRef.head.appendChild(script);
    });
  }

  async function createNativeModule(options) {
    if (typeof globalThis.OPENUT !== 'function') {
      await loadScript(runtimeUrl('openut.js'));
    }
    if (typeof globalThis.OPENUT !== 'function') {
      throw new Error('Unreal Tournament engine factory is missing.');
    }
    return globalThis.OPENUT({
      noInitialRun: true,
      canvas: options.canvas,
      locateFile(name) {
        return runtimeUrl(name);
      },
      print: options.print,
      printErr: options.print,
      onOpenutState: options.onState,
      onOpenutPerformance: measureFrame,
      onAbort(reason) {
        options.print?.(`aborted: ${reason}`);
        if (runtime.started) reportFailure(runtime.context, String(reason));
      }
    });
  }

  function ccall(name, returnType, argumentTypes, args) {
    const module = runtime.module;
    if (!module) return returnType === 'number' ? 0 : null;
    if (typeof module.ccall === 'function') {
      return module.ccall(name, returnType, argumentTypes, args);
    }
    const fn = module[`_${name}`];
    if (typeof fn !== 'function') return returnType === 'number' ? 0 : null;
    return fn.apply(module, args || []);
  }

  function nativeState() {
    if (runtime.failed) return 'crashed';
    if (runtime.exiting) return 'loading';
    if (!runtime.started) return 'launcher';
    const code = Number(ccall('Openut_RuntimeState', 'number', [], [])) || 0;
    return STATE_NAMES[code] || 'crashed';
  }

  function captureIntent() {
    return Boolean(runtime.started && ccall('Openut_CaptureIntent', 'number', [], []));
  }

  function sanitizeName(value) {
    const clean = String(value || 'Player').replace(/[\u0000-\u001f\u007f;"?#|\ud800-\udfff]/gu, ' ')
      .replace(/\s+/g, ' ').trim();
    // Emscripten passes UTF-8 to the engine, which counts bytes.
    let result = '', length = 0;
    for (const character of clean) {
      const code = character.codePointAt(0);
      length += code <= 0x7f ? 1 : code <= 0x7ff ? 2 : code <= 0xffff ? 3 : 4;
      if (length > 28) break;
      result += character;
    }
    return result.trim() || 'Player';
  }

  function applyIdentity(name) {
    if (!runtime.module) return;
    ccall('Openut_SetPlayerName', null, ['string'], [sanitizeName(name)]);
  }

  function reportFailure(context, message) {
    // Do not re-enter a stopped Wasm instance from late input callbacks.
    runtime.started = false;
    runtime.failed = true;
    stopFrameMeter();
    releaseController();
    context.persistence.discard?.();
    runtime.persist = null;
    context.showLoading();
    context.setLoading('Unreal Tournament stopped', message || 'Reload the page to restart.', 0);
    context.setEngineState('crashed');
  }

  async function saveSettings() {
    try { return await runtime.persist?.save() === true; }
    catch (error) { runtime.context.log(error); return false; }
  }

  async function saveAndReload() {
    if (runtime.exiting || runtime.failed) return;
    runtime.exiting = true;
    runtime.started = false;
    stopFrameMeter();
    const context = runtime.context;
    context.showLoading();
    context.setLoading('Saving Unreal Tournament…', '', 95);
    if (await saveSettings()) {
      globalThis.location.reload();
      return;
    }

    // The renderer has stopped. Preserve the mounted filesystem until a
    // successful sync or an explicit decision to abandon pending changes.
    const retry = document.createElement('button');
    const discard = document.createElement('button');
    retry.type = discard.type = 'button';
    retry.textContent = 'Retry save';
    discard.textContent = 'Reload without saving';
    const prompt = () => {
      context.setLoading('Could not save changes',
        'Check available browser storage and retry. Reloading now can lose unsaved progress.', 95);
      retry.disabled = discard.disabled = false;
      retry.focus();
    };
    retry.addEventListener('click', async () => {
      if (retry.disabled) return;
      retry.disabled = discard.disabled = true;
      context.setLoading('Saving Unreal Tournament…', '', 95);
      if (await saveSettings()) globalThis.location.reload();
      else prompt();
    });
    discard.addEventListener('click', () => {
      if (discard.disabled) return;
      retry.disabled = discard.disabled = true;
      context.persistence.discard();
      globalThis.location.reload();
    });
    context.elements.loadingStatus.setAttribute('role', 'alert');
    context.elements.loadingDetail.after(retry, discard);
    prompt();
  }

  function trackPersistentWrites(FS, mount) {
    if (!mount || typeof FS?.write !== 'function') return;
    const originalWrite = FS.write.bind(FS);
    let savingSlot = false;
    FS.write = (stream, ...args) => {
      const written = originalWrite(stream, ...args);
      const path = String((stream?.node && typeof FS.getPath === 'function' ? FS.getPath(stream.node) : stream?.path) || '');
      if (path === mount.root || path.startsWith(`${mount.root}/`)) mount.markDirty();
      if (runtime.started && !savingSlot && path.startsWith(`${mount.root}/Save/`)) {
        // SaveGameToSlot writes MapNameN into the User INI after serializing
        // the level. Flush both together once this native tick completes.
        savingSlot = true;
        queueMicrotask(() => {
          savingSlot = false;
          if (!runtime.started || runtime.persist !== mount) return;
          ccall('Openut_FlushSettings', null, [], []);
          void saveSettings();
        });
      }
      return written;
    };
  }

  // Validation and UT on Windows ignore case. The Wasm filesystem and
  // the engine's initial game and INI detection require exact names.
  const directories = ['System', 'Maps', 'Textures', 'Music', 'Sounds', 'Save'];
  const systemFiles = ['Core.u', 'Engine.u', 'UnrealTournament.u', 'BotPack.u',
    'Default.ini', 'DefUser.ini', 'User.ini', 'UnrealTournament.ini', 'SE-User.ini', 'SE-UnrealTournament.ini'];
  function mountPath(path) {
    const parts = path.replaceAll('\\', '/').split('/');
    const exact = (names, value) => names.find(item => item.toLowerCase() === value.toLowerCase()) || value;
    parts[0] = exact(directories, parts[0]);
    if (parts.length === 2) {
      if (parts[0] === 'System') parts[1] = exact(systemFiles, parts[1]);
      if (parts[0] === 'Maps') parts[1] = exact(['CityIntro.unr', 'Entry.unr'], parts[1]);
      if (parts[0] === 'Save') parts[1] = parts[1].replace(/^save(\d+)\.usa$/i, 'Save$1.usa');
      parts[1] = parts[1].replace(/\.(u|utx|umx|uax|unr|int)$/i, ext => ext.toLowerCase());
    }
    return parts.join('/');
  }

  async function mountInstallation(context, module, media) {
    const { FS } = module;
    const saveRoot = `${runtime.persist.root}/Save`;
    const packages = [], seeds = [];
    for (const entry of Array.isArray(media.entries) ? media.entries : media) {
      const file = entry.file || entry;
      const path = mountPath(entry.mountName || file.name);
      if (!path.startsWith('Save/')) packages.push({ file, mountName: path });
      else {
        const name = path.slice(5);
        if (!FS.analyzePath(`${saveRoot}/${name}`).exists) seeds.push({ file, mountName: name });
      }
    }
    await context.framework.mountOwnerFiles(module, packages, { root: '/game', preservePaths: true });
    FS.mkdirTree(saveRoot);
    if (seeds.length) {
      // Import any original saves only on first use. Keep newer local slots.
      await context.framework.mountOwnerFiles(module, seeds, { root: saveRoot, preservePaths: true });
      for (const seed of seeds) FS.chmod(`${saveRoot}/${seed.mountName}`, 0o644);
    }
    FS.symlink(saveRoot, '/game/Save');
  }

  function setResolution() {
    if (!runtime.started || runtime.interrupted || !runtime.requestedSize) return;
    const { width, height } = runtime.requestedSize;
    const scale = Math.min(runtime.scale, 8192 / Math.max(width, height));
    const targetWidth = Math.max(2, Math.round(width * scale));
    const targetHeight = Math.max(2, Math.round(height * scale));
    ccall('Openut_SetResolution', null, ['number', 'number'], [targetWidth, targetHeight]);
  }

  function graphics(values) {
    if (values?.qualityProfile !== undefined) runtime.profileScale = values.qualityProfile === 'performance' ? 0.5 :
      values.qualityProfile === 'balanced' ? 0.75 : 1;
    if (values?.targetFps !== undefined) runtime.targetFps = [30, 60, 120].includes(Number(values.targetFps)) ?
      Number(values.targetFps) : 60;
    if (values?.dynamicQuality !== undefined) runtime.adaptive = values.dynamicQuality === true;
    runtime.pressure = 0;
    runtime.scale = runtime.profileScale;
    if (runtime.started) {
      ccall('Openut_SetFrameRate', null, ['number'], [runtime.targetFps]);
      setResolution();
      updateFrameMeter(nativeState());
    }
  }

  function stopFrameMeter() {
    runtime.frameMeter?.stop();
    runtime.frameMeter = null;
    const data = document.documentElement?.dataset;
    if (data) {
      delete data.openutMeasuredFps;
      delete data.openutTargetFps;
    }
  }

  function updateFrameMeter(state) {
    stopFrameMeter();
    runtime.pressure = 0;
    if (!runtime.started || runtime.interrupted || document.hidden || state !== 'gameplay') return;
    const { framework } = runtime.context;
    if (!framework.createQualityController) return;
    const data = document.documentElement.dataset;
    const targetFps = runtime.targetFps;
    data.openutTargetFps = String(targetFps);
    let lastRead = null, completed = null;
    // Measure delivery independently of the frame-cost policy below. A 60 Hz
    // screen can cap delivery even when the renderer has ample headroom.
    runtime.frameMeter = framework.createQualityController({
      profiles: [runtime.profileScale], enabled: false, targetFps, sampleCount: targetFps,
      getFrameCount(frameTime) {
        if (!runtime.started || runtime.interrupted || document.hidden || nativeState() !== 'gameplay') {
          lastRead = completed = null;
          delete data.openutMeasuredFps;
          return null;
        }
        // RC2 exposes the counter in a snapshot containing every player.
        // Read at the framework's one-second boundaries. Older shells
        // expose the same animation timestamp via the document timeline.
        const now = frameTime ?? document.timeline?.currentTime;
        if (now != null && lastRead != null && now >= lastRead && now - lastRead < 1000) return completed;
        let count;
        try {
          count = JSON.parse(ccall('Openut_DebugState', 'string', [], [])).frames;
        } catch (error) {
          stopFrameMeter();
          runtime.context.log(error);
          return null;
        }
        if (!Number.isSafeInteger(count) || count < 0) count = null;
        // A large callback gap can make this read a new baseline. Never
        // leave the previous reading visible when the shell skips a window.
        if (now != null || count == null || count < completed) delete data.openutMeasuredFps;
        completed = count;
        // Retry missing counters once per measurement window.
        lastRead = now;
        return completed;
      },
      onSample({ fps }) {
        // Older shells sample browser paints without calling getFrameCount.
        if (completed != null) data.openutMeasuredFps = fps.toFixed(1);
      }
    });
    runtime.frameMeter.start();
  }

  function measureFrame(frameMs) {
    if (!runtime.started || !runtime.adaptive || !Number.isFinite(frameMs) || frameMs <= 0) return;
    // The engine reports its own frame cost over 1.5 s windows, excluding
    // waiting for the monitor. Never scale down just because a screen is 60 Hz.
    const load = frameMs * runtime.targetFps / 1000;
    runtime.pressure = load > 0.95 ? Math.max(0, runtime.pressure) + 1 :
      load < 0.6 ? Math.min(0, runtime.pressure) - 1 : 0;
    if (runtime.pressure < 2 && runtime.pressure > -3) return;
    const scale = Math.min(runtime.profileScale, Math.max(0.5, runtime.scale - Math.sign(runtime.pressure) * 0.125));
    runtime.pressure = 0;
    if (runtime.scale !== scale) {
      runtime.scale = scale;
      setResolution();
    }
  }

  function releaseController(waitForNeutral = false) {
    if (waitForNeutral && (runtime.controllerHeld.size > 0 || runtime.moving || runtime.menuPressed)) runtime.waitingForNeutral = true;
    if (runtime.started) {
      for (const code of runtime.controllerHeld) ccall('Openut_ControllerButton', null, ['number', 'number'], [code, 0]);
      if (runtime.moving) ccall('Openut_ControllerMove', null, ['number', 'number'], [0, 0]);
      if (runtime.menuPressed) menuButton(false);
    }
    runtime.menuPressed = false;
    runtime.menuPointer = null;
    runtime.moving = false;
    runtime.controllerHeld.clear();
    runtime.lookCarryX = 0;
    runtime.lookCarryY = 0;
  }

  function holdButton(code, pressed) {
    const next = Boolean(pressed);
    if (runtime.controllerHeld.has(code) === next) return;
    if (next) runtime.controllerHeld.add(code);
    else runtime.controllerHeld.delete(code);
    ccall('Openut_ControllerButton', null, ['number', 'number'], [code, next ? 1 : 0]);
  }

  function menuButton(pressed) {
    if (runtime.menuPressed === pressed) return;
    runtime.menuPressed = pressed;
    const { x, y } = runtime.menuPointer;
    ccall('Openut_PointerButton', null, ['number', 'number', 'number', 'number'],
      [0, pressed ? 1 : 0, Math.round(x), Math.round(y)]);
  }

  function moveMenuPointer(actions, deltaMs) {
    const { width, height } = runtime.context.elements.canvas;
    const point = runtime.menuPointer ||= { x: width / 2, y: height / 2 };
    const speed = Math.max(width, height) * 0.00075 * deltaMs;
    point.x = Math.max(0, Math.min(width - 1, point.x + (Number(actions.lookX) || 0) * speed));
    point.y = Math.max(0, Math.min(height - 1, point.y + (Number(actions.lookY) || 0) * speed));
    ccall('Openut_PointerMove', null, ['number', 'number', 'number'], [Math.round(point.x), Math.round(point.y), 0]);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      runtime.context = context;
      const capability = context.framework?.requireCapabilities?.({ wasm: true, webgl2: true, indexedDb: true, audio: true });
      if (capability && !capability.supported) {
        throw new Error(`This browser is missing: ${capability.missing.join(', ')}.`);
      }
      if (context.elements?.canvas) {
        context.elements.canvas.id = 'canvas';
        context.elements.canvas.addEventListener?.('contextmenu', event => event.preventDefault());
      }
      globalThis.document?.addEventListener?.('keydown', event => {
        if (event.key === 'Escape') runtime.lastEscapeAt = (globalThis.performance?.now?.() || Date.now());
      }, true);
      globalThis.addEventListener?.('pagehide', () => {
        if (runtime.started) ccall('Openut_FlushSettings', null, [], []);
      });
      globalThis.addEventListener?.('wasm-game-framework-user-gesture', () => {
        if (runtime.exiting || runtime.interrupted || runtime.failed) return;
        const audio = runtime.module?.openutAudio?.context;
        if (audio?.state === 'suspended' && !globalThis.document.hidden) {
          void audio.resume().catch(error => context.log(error));
        }
      });
      globalThis.document?.addEventListener?.('visibilitychange', () => {
        if (!runtime.started || runtime.interrupted) return;
        const audio = runtime.module?.openutAudio?.context;
        if (globalThis.document.hidden) {
          stopFrameMeter();
          releaseController(true);
          ccall('Openut_OpenMenu', null, [], []);
          void audio?.suspend?.().catch(error => context.log(error));
          void saveSettings();
        } else {
          updateFrameMeter(nativeState());
          void audio?.resume?.().catch(error => context.log(error));
        }
      });
    },

    async start(context) {
      if (runtime.exiting || runtime.interrupted) return;
      if (runtime.failed) throw new Error('Reload the page to restart Unreal Tournament.');
      if (runtime.started) {
        context.showRuntime(nativeState());
        return;
      }
      if (runtime.starting) {
        await runtime.starting;
        return;
      }

      runtime.starting = (async () => {
        context.showLoading?.();
        context.setLoading('Starting Unreal Tournament…', '', 8);
        void context.shell?.resumeAudio?.();

        const media = await context.dataClient.media.load(undefined, {
          onProgress(detail) {
            if (!Number.isInteger(detail.index)) return;
            const total = Math.max(1, Number(detail.total) || 1);
            const index = Math.min(total, detail.index + 1);
            context.setLoading('Restoring Unreal Tournament…', detail.name || '', 10 + Math.round((index / total) * 40));
          }
        });

        context.setLoading('Loading engine…', '', 55);
        const module = await createNativeModule({
          canvas: context.elements.canvas,
          onState(code) {
            if (!runtime.started) return;
            const state = STATE_NAMES[code] || 'crashed';
            if (state === 'crashed') {
              reportFailure(context, runtime.module.openutError);
              return;
            }
            if (state === 'launcher') {
              // Native Quit tears down SDL. Start a fresh module on the next Play.
              void saveAndReload();
              return;
            }
            updateFrameMeter(state);
            context.setEngineState(state);
          },
          print: (...args) => {
            const line = args.join(' ');
            runtime.bootLog.push(line);
            if (runtime.bootLog.length > 500) runtime.bootLog.shift();
            context.log?.(`[UT99] ${line}`);
          }
        });
        runtime.module = module;
        globalThis.__openutModule = module;

        context.setLoading('Restoring saves…', '', 70);
        runtime.persist = await context.persistence.attach(module.FS, {
          root: context.persistence.root
        });
        trackPersistentWrites(module.FS, runtime.persist);

        await mountInstallation(context, module, media);

        // Keep generated engine configs in IDBFS while retaining the native
        // System/SE-*.ini lookup paths. Owner media is only copied into MEMFS.
        const configRoot = `${runtime.persist.root}/config`;
        module.FS.mkdirTree(configRoot);
        for (const [base, fallback] of [['UnrealTournament', 'Default'], ['User', 'DefUser']]) {
          const nativePath = `/game/System/SE-${base}.ini`;
          const savedPath = `${configRoot}/SE-${base}.ini`;
          if (!module.FS.analyzePath(savedPath).exists) {
            const seed = [nativePath, `/game/System/${base}.ini`, `/game/System/${fallback}.ini`]
              .find(path => module.FS.analyzePath(path).exists);
            if (!seed) throw new Error(`Missing ${base} configuration defaults`);
            module.FS.writeFile(savedPath, module.FS.readFile(seed));
          }
          if (module.FS.analyzePath(nativePath).exists) module.FS.unlink(nativePath);
          module.FS.symlink(savedPath, nativePath);
        }

        const preferences = context.preferences?.values?.();
        const playerName = sanitizeName(preferences?.playerName);
        context.setLoading('Entering runtime…', '', 90);
        if (typeof module.callMain !== 'function') throw new Error('The Unreal Tournament runtime is incomplete.');
        const exitCode = module.callMain([
          '--game', '/game',
          '--home', runtime.persist.root,
          '--name', playerName
        ]);
        if (module.openutError) throw new Error(module.openutError);
        const state = ccall('Openut_RuntimeState', 'number', [], []);
        if ((typeof exitCode === 'number' && exitCode !== 0) || !STATE_NAMES[state] || state === 0 || state === 6) {
          throw new Error('Unreal Tournament failed to initialize. Check the installed game files.');
        }
        applyIdentity(playerName);
        runtime.started = true;
        graphics(preferences);
        context.showRuntime(nativeState());
      })();

      try {
        await runtime.starting;
      } catch (error) {
        runtime.started = false;
        stopFrameMeter();
        if (runtime.persist) {
          if (context.persistence.discard) context.persistence.discard();
          else await context.persistence.destroy().catch(failure => context.log(failure));
          runtime.persist = null;
        }
        if (globalThis.__openutModule === runtime.module) delete globalThis.__openutModule;
        runtime.module = null;
        throw error;
      } finally {
        runtime.starting = null;
      }
    },

    readEngineState() {
      return nativeState();
    },

    readBootLog() {
      return runtime.bootLog.slice();
    },

    readCaptureIntent() {
      return captureIntent();
    },

    resize(detail) {
      const width = Number(detail.requestedWidth);
      const height = Number(detail.requestedHeight);
      if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return;
      runtime.requestedSize = { width, height };
      setResolution();
    },

    pointerMove(detail) {
      if (!runtime.started || runtime.interrupted) return;
      if (detail?.captured === true) {
        ccall('Openut_PointerMove', null, ['number', 'number', 'number'], [
          Math.round(detail.movementX || 0),
          Math.round(detail.movementY || 0),
          1
        ]);
        return;
      }
      runtime.menuPointer = { x: detail.x || 0, y: detail.y || 0 };
      ccall('Openut_PointerMove', null, ['number', 'number', 'number'], [
        Math.round(detail.x || 0),
        Math.round(detail.y || 0),
        0
      ]);
    },

    pointerButton(detail) {
      if (!runtime.started || runtime.interrupted) return;
      ccall('Openut_PointerButton', null, ['number', 'number', 'number', 'number'], [
        Number(detail.button) || 0,
        detail.pressed ? 1 : 0,
        Math.round(detail.x || 0),
        Math.round(detail.y || 0)
      ]);
    },

    controllerFrame(detail) {
      if (!runtime.started || runtime.interrupted || !detail?.actions || globalThis.document.hidden) return;
      const actions = detail.actions;
      const state = nativeState();
      const menu = state === 'menu' || state === 'paused' || state === 'debrief';
      if (!menu && state !== 'gameplay') {
        releaseController(true);
        return;
      }
      const active = value => Number(value) >= 0.4;
      if (runtime.controllerMode !== menu) {
        releaseController(runtime.controllerMode !== null);
        runtime.controllerMode = menu;
      }
      // A button held through Enter/Resume must not immediately jump,
      // reopen the pause menu or keep moving after the menu takes focus.
      if (runtime.waitingForNeutral) {
        if (Object.values(actions).some(value => Math.abs(value) >= 0.4)) return;
        runtime.waitingForNeutral = false;
      }
      const deltaMs = Math.max(0, Math.min(100, Number(detail.deltaMs ?? 16.667)));
      if (menu) {
        holdButton(1, active(actions.forward));
        holdButton(2, active(actions.backward));
        holdButton(3, active(actions.left));
        holdButton(4, active(actions.right));
        holdButton(5, active(actions.jump));
        holdButton(6, active(actions.menu) || active(actions.crouch));
        // UWindow has mouse-only tabs and drop-downs. Right stick and
        // trigger use the same absolute native coordinates as the mouse.
        const pressed = active(actions.attack);
        if (actions.lookX || actions.lookY || pressed !== runtime.menuPressed) moveMenuPointer(actions, deltaMs);
        menuButton(pressed);
        return;
      }
      const x = (Number(actions.right) || 0) - (Number(actions.left) || 0);
      const y = (Number(actions.forward) || 0) - (Number(actions.backward) || 0);
      if (runtime.moving || x || y) ccall('Openut_ControllerMove', null, ['number', 'number'], [x, y]);
      runtime.moving = Boolean(x || y);
      runtime.lookCarryX += (Number(actions.lookX) || 0) * deltaMs * 0.65;
      runtime.lookCarryY += (Number(actions.lookY) || 0) * deltaMs * 0.65;
      const dx = Math.trunc(runtime.lookCarryX);
      const dy = Math.trunc(runtime.lookCarryY);
      runtime.lookCarryX -= dx;
      runtime.lookCarryY -= dy;
      if (dx || dy) ccall('Openut_ControllerLook', null, ['number', 'number'], [dx, dy]);
      holdButton(7, active(actions.attack));
      holdButton(8, active(actions.jump));
      holdButton(9, active(actions.altAttack));
      holdButton(10, active(actions.crouch));
      holdButton(11, active(actions.previousWeapon));
      holdButton(12, active(actions.nextWeapon));
      holdButton(13, active(actions.scoreboard));
      holdButton(14, active(actions.sprint));
      holdButton(15, active(actions.melee));
      holdButton(16, active(actions.reload));
      holdButton(17, active(actions.weapon));
      holdButton(6, active(actions.menu));
    },

    controllerChanged(detail) {
      const next = detail?.connected && detail.selection !== 'disabled' ? detail.activeIndex : null;
      if (next == null || next !== runtime.controllerIndex) {
        releaseController();
        runtime.controllerMode = null;
        runtime.waitingForNeutral = false;
        runtime.controllerIndex = next;
      }
    },

    preferencesChanged(values) {
      if (runtime.interrupted || runtime.exiting) return;
      if (values && ('qualityProfile' in values || 'targetFps' in values || 'dynamicQuality' in values)) graphics(values);
      if (runtime.started && values && Object.prototype.hasOwnProperty.call(values, 'playerName')) {
        applyIdentity(values.playerName);
      }
    },

    inputCaptureChanged(captured) {
      if (runtime.started) {
        if (!captured) releaseController(true);
        ccall('Openut_SetInputCaptured', null, ['number'], [captured ? 1 : 0]);
        const state = nativeState();
        if (captured && state !== 'gameplay' && !(state === 'loading' && captureIntent())) {
          runtime.context.setEngineState(state);
        }
      }
    },

    captureLost(_detail, context) {
      const now = globalThis.performance?.now?.() || Date.now();
      if (runtime.started && !runtime.interrupted && now - runtime.lastEscapeAt > 750) {
        ccall('Openut_OpenMenu', null, [], []);
      }
      void saveSettings();
    },

    contextLost() {
      if (!runtime.started || runtime.interrupted) return;
      runtime.interrupted = true;
      stopFrameMeter();
      releaseController();
      ccall('Openut_FlushSettings', null, [], []);
      if (!runtime.started) return;
      ccall('Openut_SetPaused', null, ['number'], [1]);
      void runtime.module.openutAudio?.context?.suspend?.().catch(error => runtime.context.log(error));
      void saveSettings();
      runtime.context.showLoading();
      runtime.context.setLoading('Graphics device interrupted', 'The game will restart when graphics become available.', 0);
      runtime.context.setEngineState('paused');
    },

    contextRestored() {
      // WebGL object handles from the old context are invalid. Reload preserves
      // browser settings while constructing a complete fresh renderer.
      if (runtime.started && runtime.interrupted) return saveAndReload();
    }
  });
})();
