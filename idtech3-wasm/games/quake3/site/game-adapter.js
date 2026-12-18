(function () {
  'use strict';

  const PROFILE_CVARS = Object.freeze({
    high: Object.freeze({ r_picmip: '0', r_lodbias: '0', r_subdivisions: '4' }),
    balanced: Object.freeze({ r_picmip: '1', r_lodbias: '1', r_subdivisions: '8' }),
    performance: Object.freeze({ r_picmip: '2', r_lodbias: '2', r_subdivisions: '16' })
  });

  let context;
  let module;
  let dataSet;
  let ownerData;
  let ownerFilesMounted = false;
  let started = false;
  let nativeReady = false;
  let currentAttempt;
  let interruption = '';
  let recoveryTimer = 0;
  let recoverySave;
  let recoveryOutcome = '';
  let recoveryCopies = 0;
  // During a graphics interruption, remember native writes locally. Calling
  // markDirty here would schedule another debounce outside our retry budget.
  let lateRecoveryWrite = false;
  let joining = false;
  let pointerSerial = 0;
  let captureGestureTarget = '';
  let resumeKey = null;
  let eventSlots = [];
  let nextEventSlot = 0;
  let stateTimer = 0;
  const controllerHeld = new Set();
  const blockedButtons = new Set();
  let previousActions = {};
  let controllerMode = '';
  let lookX = 0;
  let lookY = 0;
  let reportedEngineState = '';
  let resizeSerial = 0;
  const resizeEvents = [];
  const engineTransitions = [];
  let quality;
  let targetFps = 60;
  let nextFrame = null;
  let completedFrames = 0;
  let sampleStart = null;
  let sampleFrames = 0;
  let callbackCount = 0;
  let callbackStart = null;
  let callbackGapMax = 0;
  let nativeStepMax = 0;
  let appliedProfile = 'balanced';
  let lastResize = Object.freeze({ width: 1280, height: 720 });

  function cleanName(value) {
    return String(value || 'Player').replace(/[;\n\r]/g, '').slice(0, 32) || 'Player';
  }

  function nativeString(value) {
    const bytes = new TextEncoder().encode(`${value}\0`);
    const pointer = module._malloc(bytes.length);
    globalThis.HEAPU8.set(bytes, pointer);
    return Object.freeze({ pointer, free: () => module._free(pointer) });
  }

  function setCvar(name, value) {
    if (!nativeReady || globalThis.ABORT === true) return;
    const key = nativeString(name);
    const text = nativeString(String(value));
    try { module._Cvar_Set(key.pointer, text.pointer); } finally { text.free(); key.free(); }
  }

  function getCvar(name) {
    if (!nativeReady || globalThis.ABORT === true) return '';
    const key = nativeString(name);
    try { return globalThis.Pointer_stringify(module._Cvar_VariableString(key.pointer)); } finally { key.free(); }
  }

  // Cvar_Set2 checks pending values even for a forced write. If the desired
  // value is already pending, re-setting it does nothing. Writing the active
  // value first clears the pending change. This also matters when the active
  // value is right but an older q3config.cfg mode is queued for the next map.
  function setDisplayCvar(name, value) {
    const active = getCvar(name);
    if (active && active !== String(value)) setCvar(name, active);
    setCvar(name, value);
  }

  function publishMode() {
    setDisplayCvar('r_mode', '-1');
    setDisplayCvar('r_customwidth', lastResize.width);
    setDisplayCvar('r_customheight', lastResize.height);
    setDisplayCvar('r_customPixelAspect', '1');
    setDisplayCvar('r_fullscreen', '0');
  }

  function applyProfile(profile) {
    appliedProfile = profile;
    for (const [name, value] of Object.entries(PROFILE_CVARS[profile])) setDisplayCvar(name, value);
    document.documentElement.dataset.q3QualityProfile = profile;
  }

  function publishDisplaySettings() {
    publishMode();
    setCvar('com_maxfps', targetFps);
    applyProfile(appliedProfile);
  }

  function allocateEventSlots() {
    if (eventSlots.length) return;
    eventSlots = Array.from({ length: 128 }, () => module._malloc(28));
  }

  function eventPointer() {
    allocateEventSlots();
    const pointer = eventSlots[nextEventSlot];
    nextEventSlot = (nextEventSlot + 1) % eventSlots.length;
    globalThis.HEAPU8.fill(0, pointer, pointer + 28);
    return pointer;
  }

  function pushMouseMove(x, y, dx, dy) {
    if (!nativeReady || !globalThis.SDL) return;
    const pointer = eventPointer();
    globalThis.HEAP32[pointer >> 2] = 0x400;
    globalThis.HEAPU8[pointer + 8] = globalThis.SDL.buttonState || 0;
    globalThis.HEAP32[(pointer + 12) >> 2] = Math.round(x);
    globalThis.HEAP32[(pointer + 16) >> 2] = Math.round(y);
    globalThis.HEAP32[(pointer + 20) >> 2] = Math.round(dx);
    globalThis.HEAP32[(pointer + 24) >> 2] = Math.round(dy);
    globalThis.SDL.events.push(pointer);
  }

  function publishMenuPointer(detail) {
    pointerSerial += 1;
    setCvar('ui_wasmPointerX', Math.round(detail.x));
    setCvar('ui_wasmPointerY', Math.round(detail.y));
    setCvar('ui_wasmPointerSerial', pointerSerial);
  }

  function pushMouseButton(button, pressed, x, y) {
    if (!nativeReady || !globalThis.SDL) return;
    const pointer = eventPointer();
    globalThis.HEAP32[pointer >> 2] = pressed ? 0x401 : 0x402;
    globalThis.HEAPU8[pointer + 8] = Number(button) + 1;
    globalThis.HEAPU8[pointer + 9] = pressed ? 1 : 0;
    globalThis.HEAP32[(pointer + 12) >> 2] = Math.round(x);
    globalThis.HEAP32[(pointer + 16) >> 2] = Math.round(y);
    const mask = 1 << Number(button);
    globalThis.SDL.buttonState = pressed ? globalThis.SDL.buttonState | mask : globalThis.SDL.buttonState & ~mask;
    globalThis.SDL.events.push(pointer);
  }

  function pushEscape() {
    if (!nativeReady || !globalThis.SDL) return;
    pushKey(41, 27, true);
    pushKey(41, 27, false);
  }

  function pushKey(scancode, keycode, pressed) {
    if (!nativeReady || !globalThis.SDL) return;
    const pointer = eventPointer();
    globalThis.HEAP32[pointer >> 2] = pressed ? 0x300 : 0x301;
    globalThis.HEAPU8[pointer + 8] = pressed ? 1 : 0;
    globalThis.HEAP32[(pointer + 12) >> 2] = scancode;
    globalThis.HEAP32[(pointer + 16) >> 2] = keycode;
    globalThis.HEAP32[(pointer + 24) >> 2] = keycode;
    globalThis.SDL.events.push(pointer);
  }

  // The QuakeJS SDL shim encodes non-printable keys with scan + 1024,
  // not the desktop SDL2 key mask. ioq3 translates keysym.sym, not scan.
  const controllerKeys = {
    up: [82, 1106], down: [81, 1105], menuLeft: [80, 1104], menuRight: [79, 1103],
    accept: [40, 13], menu: [41, 27], forward: [26, 119], backward: [22, 115],
    left: [4, 97], right: [7, 100], jump: [44, 32], crouch: [6, 99],
    previousWeapon: [47, 91], nextWeapon: [48, 93], melee: [30, 49],
    sprint: [225, 1249], scoreboard: [43, 9]
  };

  function controllerKey(name, pressed) {
    if (controllerHeld.has(name) === pressed) return;
    if (pressed) controllerHeld.add(name);
    else controllerHeld.delete(name);
    if (name === 'attack' || name === 'zoom') {
      pushMouseButton(name === 'attack' ? 0 : 1, pressed, 0, 0);
    } else {
      pushKey(...controllerKeys[name], pressed);
    }
  }

  function releaseController() {
    for (const name of controllerHeld) controllerKey(name, false);
    controllerMode = '';
    previousActions = {};
    blockedButtons.clear();
    lookX = lookY = 0;
  }

  function publishController(detail) {
    if (!nativeReady || !globalThis.SDL) return;
    const actions = detail.actions || {};
    const state = nativeEngineState();
    if (state !== controllerMode) {
      // A held trigger must not select a menu item or fire on a new spawn.
      for (const name of controllerHeld) controllerKey(name, false);
      for (const name of ['attack', 'jump', 'crouch', 'menu', 'reload']) {
        if (previousActions[name] > 0.4) blockedButtons.add(name);
      }
      controllerMode = state;
      lookX = lookY = 0;
    }
    previousActions = actions;
    for (const name of blockedButtons) if (!(actions[name] > 0.4)) blockedButtons.delete(name);
    const held = name => actions[name] > 0.4 && !blockedButtons.has(name);
    if (state === 'menu' || state === 'paused') {
      controllerKey('up', held('forward'));
      controllerKey('down', held('backward'));
      controllerKey('menuLeft', held('left'));
      controllerKey('menuRight', held('right'));
      controllerKey('accept', held('jump') || held('attack'));
      controllerKey('menu', held('crouch') || held('menu'));
    } else if (state === 'gameplay') {
      for (const name of ['forward', 'backward', 'left', 'right', 'jump', 'crouch',
        'sprint', 'scoreboard', 'menu', 'attack', 'melee', 'previousWeapon']) {
        controllerKey(name, held(name));
      }
      // Quake III has no manual reload. X uses the current holdable.
      controllerKey('accept', held('reload'));
      controllerKey('nextWeapon', held('nextWeapon') || held('weapon'));
      controllerKey('zoom', held('altAttack'));
      const delta = Math.min(50, Math.max(0, detail.deltaMs ?? 16));
      lookX += (actions.lookX || 0) * delta;
      lookY += (actions.lookY || 0) * delta;
      const dx = Math.trunc(lookX), dy = Math.trunc(lookY);
      lookX -= dx;
      lookY -= dy;
      if (dx || dy) pushMouseMove(0, 0, dx, dy);
    }
  }

  async function flushPersistence(recovery = false) {
    if (!nativeReady && !(recovery === true && interruption === 'paused')) return 'unavailable';
    const dataset = document.documentElement.dataset;
    try {
      context.persistence.markDirty();
      const saves = await context.persistence.save();
      if (saves !== true && !(Array.isArray(saves) && saves.length && saves.every(value => value === true))) {
        dataset.q3Persistence = 'unavailable';
        return 'unavailable';
      }
      dataset.q3Persistence = 'ready';
      dataset.q3PersistenceSaves = String(Number(dataset.q3PersistenceSaves || 0) + 1);
      return 'saved';
    } catch (error) {
      dataset.q3Persistence = 'failed';
      context.log(`[save] ${error?.message || error}`);
      return 'failed';
    }
  }

  function onFileWritten(path) {
    if (!path?.startsWith(context.persistence.root + '/')) return;
    if (interruption) {
      if (interruption === 'paused' && recoveryCopies) lateRecoveryWrite = true;
      return;
    }
    if (!nativeReady) return;
    // Q3 closes q3config.cfg after writing its cvars and bindings. Save now
    // while the page is active. Debounce the remaining native files.
    if (/\.cfg$/i.test(path)) void flushPersistence();
    else context.persistence.markDirty();
  }

  function resetFrameTiming() {
    nextFrame = sampleStart = callbackStart = null;
    callbackCount = callbackGapMax = nativeStepMax = 0;
    const data = document.documentElement.dataset;
    delete data.q3MeasuredFps;
    delete data.q3CallbacksFps;
    delete data.q3PacingSkipped;
    delete data.q3CallbackGapMaxMs;
    delete data.q3NativeStepMaxMs;
  }

  function preMainLoop() {
    if (interruption || globalThis.ABORT === true) return false;
    const start = performance.now();
    if (callbackStart !== null) callbackGapMax = Math.max(callbackGapMax, start - callbackStart);
    callbackStart = start;
    callbackCount++;
    const now = document.timeline?.currentTime ?? start;
    if (nextFrame !== null && now + 0.5 < nextFrame) return false;
    const period = 1000 / targetFps;
    // Preserve fractional deadlines on displays whose refresh rate isn't an
    // integer multiple of the cap. Discard missed frames after a load/stall.
    if (nextFrame === null || now - nextFrame >= period) nextFrame = now;
    nextFrame += period;
    return true;
  }

  function postMainLoop() {
    if (interruption) return;
    completedFrames++;
    const end = performance.now();
    if (callbackStart !== null) nativeStepMax = Math.max(nativeStepMax, end - callbackStart);
    const now = document.timeline?.currentTime ?? end;
    if (sampleStart !== null && now - sampleStart < 1000) return;
    const data = document.documentElement.dataset;
    if (sampleStart !== null) {
      const frames = completedFrames - sampleFrames;
      const scale = 1000 / (now - sampleStart);
      data.q3MeasuredFps = String(Math.round(frames * scale));
      data.q3CallbacksFps = String(Math.round(callbackCount * scale));
      data.q3PacingSkipped = String(callbackCount - frames);
      data.q3CallbackGapMaxMs = callbackGapMax.toFixed(1);
      data.q3NativeStepMaxMs = nativeStepMax.toFixed(1);
    }
    data.q3Frames = String(completedFrames);
    callbackCount = callbackGapMax = nativeStepMax = 0;
    sampleStart = now;
    sampleFrames = completedFrames;
  }

  function selectedProfile(values) {
    return Object.hasOwn(PROFILE_CVARS, values.qualityProfile) ? values.qualityProfile : 'balanced';
  }

  function frameLimit(values) {
    return Math.max(20, Math.min(240, Number(values.targetFps) || 60));
  }

  function applyPreferences(values) {
    if (!nativeReady) return;
    quality?.stop();
    targetFps = frameLimit(values);
    resetFrameTiming();
    document.documentElement.dataset.q3TargetFps = String(targetFps);
    setCvar('name', cleanName(values.playerName));
    setCvar('com_maxfps', targetFps);
    const profiles = Object.keys(PROFILE_CVARS);
    const ceiling = selectedProfile(values);
    applyProfile(ceiling);
    quality = context.framework.createQualityController({
      profiles: profiles.slice(profiles.indexOf(ceiling)),
      initialIndex: 0,
      targetFps,
      enabled: values.dynamicQuality,
      getFrameCount: () => nativeReady && reportedEngineState === 'gameplay' ? completedFrames : null,
      apply: applyProfile
    });
    quality.start();
  }

  function nativeEngineState() {
    if (interruption) return interruption;
    if (!nativeReady) return started ? 'loading' : 'launcher';
    const menu = getCvar('ui_nativeMenu') === '1';
    const active = getCvar('cg_wasmActive') === '1';
    const paused = getCvar('cl_paused') === '1';
    if (menu && paused) return 'paused';
    // JOIN has begun once the QVM raises capture intent, but player control is
    // not gameplay until cgame accepts its first valid snapshot.
    if (menu && getCvar('ui_captureIntent') === '1') return 'loading';
    if (menu) return 'menu';
    return active ? 'gameplay' : 'loading';
  }

  function updateEngineState() {
    const next = nativeEngineState();
    if (next !== reportedEngineState) {
      const transition = Object.freeze({
        from: reportedEngineState || null,
        to: next,
        at: performance.now(),
        pointerLocked: document.pointerLockElement === context.elements.canvas
      });
      reportedEngineState = next;
      // A renderer reinitialization can consume archived cvars without a DOM
      // resize. Preserve the controller's live profile across map changes.
      if (next === 'gameplay' || next === 'menu') publishDisplaySettings();
      // The native main menu survives disconnects. Retire the browser-owned
      // JOINING label only after a real snapshot reaches gameplay, otherwise
      // returning to that menu incorrectly still looks like a pending join.
      if (next === 'gameplay') setCvar('ui_joinGameStatus', '');
      if (engineTransitions.length < 32) engineTransitions.push(transition);
      context.log(`[engine state] ${transition.from || 'initial'} -> ${next}`);
    }
    // SDL can consume a short key press after keyup. Allow the next monitor
    // tick to see the real menu-to-game transition, then consume it once.
    if (resumeKey && (next !== 'paused' || performance.now() > resumeKey.expires)) {
      const { event, expires } = resumeKey;
      resumeKey = null;
      if (next === 'gameplay' && performance.now() <= expires) {
        context.setEngineState(next, { capture: true, event });
        return;
      }
    }
    context.setEngineState(next);
  }

  async function requestJoin() {
    setCvar('ui_joinGameRequested', '0');
    if (joining) return;
    joining = true;
    setCvar('ui_joinGameStatus', 'WAKING ARENA...');
    try {
      const wake = context.framework.createWakeClient({
        statusUrl: '/status', wakeUrl: '/wake', timeout: 60000,
        onStatus: status => {
          const label = status?.state === 'running' ? 'ARENA READY' : `ARENA ${String(status?.state || 'STARTING').toUpperCase()}`;
          setCvar('ui_joinGameStatus', label);
        }
      });
      const status = await wake.ensureRunning({ playerName: cleanName(context.preferences.values().playerName) });
      if (!nativeReady) return;
      const port = location.port || (location.protocol === 'https:' ? '443' : '80');
      // q3config.cfg is executed asynchronously after callMain returns. Apply
      // framework identity again immediately before the native connect command,
      // and pass it through the UI QVM so name + connect are one native action.
      const playerName = cleanName(context.preferences.values().playerName);
      publishDisplaySettings();
      setCvar('name', playerName);
      setCvar('ui_joinGameName', playerName);
      setCvar('ui_joinGameIssued', '0');
      setCvar('ui_joinGameAddress', `${location.hostname}:${port}`);
      setCvar('ui_joinGameStatus', `JOINING ${String(status.map || 'ARENA').toUpperCase()}...`);
      setCvar('ui_joinGameReady', '1');
    } catch (error) {
      setCvar('ui_captureIntent', '0');
      setCvar('ui_joinGameStatus', 'ARENA UNAVAILABLE');
      context.log(error?.stack || error);
    } finally {
      joining = false;
    }
  }

  function monitor() {
    clearInterval(stateTimer);
    let configured = false;
    stateTimer = setInterval(() => {
      if (!nativeReady) return;
      // The legacy Emscripten abort() and exit() paths set a global flag
      // without invoking the separate QuakeJS platform exit callback.
      if (globalThis.ABORT === true) {
        reportCrash('Quake III stopped unexpectedly. Restart the game to continue.');
        return;
      }
      // QuakeJS runs q3config.cfg asynchronously after callMain. Reapply
      // the launch options once on admission to the native menu.
      if (!configured && getCvar('ui_nativeMenu') === '1') {
        applyPreferences(context.preferences.values());
        configured = true;
      }
      if (getCvar('ui_joinGameRequested') === '1') requestJoin();
      // A JOIN lock can be granted before the first client snapshot. Keep the
      // native intent through that honest loading interval; clear it only once
      // the player is active and the canvas is actually captured.
      if (getCvar('cg_wasmActive') === '1' &&
          document.pointerLockElement === context.elements.canvas &&
          getCvar('ui_captureIntent') === '1') {
        setCvar('ui_captureIntent', '0');
      }
      updateEngineState();
      document.documentElement.dataset.q3NativeActive = getCvar('cg_wasmActive') || '0';
      document.documentElement.dataset.q3CaptureIntent = getCvar('ui_captureIntent') || '0';
      document.documentElement.dataset.q3JoinIssued = getCvar('ui_joinGameIssued') || '0';
      document.documentElement.dataset.q3NativeName = getCvar('name');
      document.documentElement.dataset.q3ResizeSerial = String(resizeSerial);
      document.documentElement.dataset.q3ResizeApplied = getCvar('cg_wasmActive') === '1'
        ? getCvar('cg_wasmResizeApplied') || '0'
        : getCvar('ui_wasmResizeApplied') || '0';
      document.documentElement.dataset.q3CaptureTarget = getCvar('ui_wasmCaptureTarget');
      document.documentElement.dataset.q3PointerSerial = String(pointerSerial);
      document.documentElement.dataset.q3PointerApplied = getCvar('ui_wasmPointerApplied') || '0';
      document.documentElement.dataset.q3NativePointer = `${getCvar('ui_wasmPointerAppliedX') || '0'}x${getCvar('ui_wasmPointerAppliedY') || '0'}`;
      document.documentElement.dataset.q3AudioState = globalThis.SDL?.audioContext?.state ||
        (globalThis.SDL?.audio ? 'initialized' : 'unavailable');
      // During context loss getParameter can return null before the DOM event.
      const gl = globalThis.GLctx;
      const viewport = gl && !gl.isContextLost?.() ? gl.getParameter(gl.VIEWPORT) : null;
      if (viewport?.length === 4) {
        document.documentElement.dataset.q3NativeViewport = Array.from(viewport).join('x');
        document.documentElement.dataset.q3NativeResolution = `${getCvar('r_customwidth')}x${getCvar('r_customheight')}`;
        document.documentElement.dataset.q3NativeMode = getCvar('r_mode');
        document.documentElement.dataset.q3NativePixelAspect = getCvar('r_customPixelAspect');
        document.documentElement.dataset.q3NativeFpsLimit = getCvar('com_maxfps');
        document.documentElement.dataset.q3NativeProfileCvars =
          [getCvar('r_picmip'), getCvar('r_lodbias'), getCvar('r_subdivisions')].join('/');
        document.documentElement.dataset.q3Backbuffer = `${module.canvas.width}x${module.canvas.height}`;
      } else {
        delete document.documentElement.dataset.q3NativeViewport;
      }
    }, 100);
  }

  function resetRuntimeTelemetry() {
    resetFrameTiming();
    const data = document.documentElement.dataset;
    data.q3NativeActive = data.q3CaptureIntent = '0';
    delete data.q3NativeViewport;
    delete data.q3NativeResolution;
    delete data.q3NativeMode;
    delete data.q3NativePixelAspect;
    delete data.q3NativeFpsLimit;
    delete data.q3NativeProfileCvars;
  }

  // A successful sync can still leave a later write dirty. Allow one
  // follow-up for that revision or a transient failure, under the original
  // deadline. Never replay a native config command or retry a discarded mount.
  async function saveBeforeReload() {
    setSaveOutcome('pending');
    while (recoveryCopies < 2) {
      ++recoveryCopies;
      lateRecoveryWrite = false;
      let result;
      try {
        result = await flushPersistence(true);
        if (result === 'saved' && hasDirtyMount()) {
          result = 'dirty';
        }
      } catch (error) {
        result = 'failed';
      }
      if (interruption !== 'paused') return;
      if (recoveryCopies === 1 && (result === 'failed' || result === 'dirty')) continue;
      setSaveOutcome(result || 'unavailable');
      return;
    }
  }

  function setSaveOutcome(outcome) {
    recoveryOutcome = outcome;
    if (document.documentElement) document.documentElement.dataset.q3RecoverySave = outcome;
  }

  function hasDirtyMount() {
    if (lateRecoveryWrite) return true;
    try { return context.persistence.status?.()?.mounts?.some(m => m.dirty); }
    catch { return true; }
  }

  function saveNotice() {
    if (recoveryOutcome === 'saved' && hasDirtyMount()) setSaveOutcome('dirty');
    if (recoveryOutcome === 'pending') setSaveOutcome('timeout');
    return recoveryOutcome && recoveryOutcome !== 'saved'
      ? ' Could not confirm the final settings save.' : '';
  }

  // No renderer exists while owner data is still loading. Hold the
  // first script until restoration, and never run a second native start.
  function pauseStartup(attempt) {
    interruption = 'paused';
    if (!attempt.scriptStarted) {
      attempt.graphics = new Promise(resolve => { attempt.release = resolve; });
    }
    context.setEngineState('paused', { message: 'Graphics interrupted during startup.' });
    const timer = window.setTimeout(() => {
      if (recoveryTimer === timer) restartRenderer();
    }, 5000);
    recoveryTimer = timer;
  }

  function releaseStartup() {
    const attempt = currentAttempt;
    if (!attempt?.graphics) return false;
    attempt.graphics = null;
    attempt.release();
    attempt.release = null;
    return true;
  }

  function resumeStartup() {
    if (!releaseStartup()) return false;
    window.clearTimeout(recoveryTimer);
    recoveryTimer = 0;
    interruption = '';
    context.setEngineState('loading');
    return true;
  }

  function reportCrash(message) {
    releaseStartup();
    if (interruption === 'crashed') return;
    if (recoveryTimer) window.clearTimeout(recoveryTimer);
    interruption = 'crashed';
    resetRuntimeTelemetry();
    nativeReady = false;
    clearInterval(stateTimer);
    quality?.stop?.();
    context.setEngineState('crashed', { message });
  }

  function restartRenderer() {
    if (interruption === 'paused') reportCrash('Quake III needs to restart to rebuild its graphics resources.' + saveNotice());
  }

  async function loadEngine() {
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = context.framework.publicUrl('/ioquake3.js');
      script.onload = resolve;
      script.onerror = () => reject(new Error('Could not load the QuakeJS client engine.'));
      document.head.appendChild(script);
    });
  }

  async function launch(attempt) {
    context.setLoading('Preparing Quake III Arena…', 'Starting arena…', 5);
    ownerData = await context.dataClient.load(dataSet, {
      onProgress: detail => {
        if (interruption) return;
        const position = Number(detail.index || 0) + 1;
        context.setLoading('Preparing Quake III Arena…', `Starting arena… ${position}/9`, Math.min(60, position * 6));
      }
    });

    if (interruption === 'crashed') return;
    const qvmEntries = await Promise.all(['ui', 'cgame'].map(async name => {
      const response = await fetch(context.framework.publicUrl(`/qvm/${name}.qvm`));
      if (!response.ok) throw new Error(`The framework ${name} QVM is missing.`);
      return {
        file: new File([await response.blob()], `${name}.qvm`, { type: 'application/octet-stream' }),
        mountName: `vm/${name}.qvm`
      };
    }));
    const entries = [...ownerData.entries, ...qvmEntries];

    const values = context.preferences.values();
    while (attempt.graphics) await attempt.graphics;
    if (interruption) return;
    const width = Math.max(2, lastResize.width);
    const height = Math.max(2, lastResize.height);
    const profile = PROFILE_CVARS[selectedProfile(values)];
    attempt.scriptStarted = true;
    globalThis.ioq3 = {
      noInitialRun: true,
      // Sys_FS_Startup completes through an asynchronous browser callback.
      // Keep the historical Emscripten runtime alive after _main returns so
      // that callback can mount owner PAKs and resume the native main loop.
      noExitRuntime: true,
      noImageDecoding: true,
      noAudioDecoding: true,
      wasmGameWebSocketUrl: `${location.protocol === 'https:' ? 'wss://' : 'ws://'}${location.host}${context.framework.publicUrl('/ws')}`,
      canvas: context.elements.canvas,
      viewport: context.elements.runtime,
      elementPointerLock: false,
      preMainLoop,
      postMainLoop,
      onFileWritten: path => {
        if (attempt === currentAttempt) onFileWritten(path);
      },
      print: value => context.log(value),
      printErr: value => context.log(value),
      exitHandler: reason => {
        if (attempt !== currentAttempt || interruption) return;
        if (!attempt.entered) {
          attempt.failure = new Error('Quake III stopped during initialization.');
          return;
        }
        context.log(`[engine exit] ${String(reason || 'runtime stopped')}`);
        reportCrash('Quake III stopped unexpectedly. Restart the game to continue.');
      }
    };
    // This QuakeJS build prefers an existing global Module over ioq3.
    // A rejected restore can otherwise keep the previous engine on retry.
    globalThis.Module = globalThis.ioq3;
    await loadEngine();
    if (interruption) return;
    if (attempt.failure) throw attempt.failure;
    module = globalThis.ioq3;
    try {
      await context.persistence.attach(globalThis.FS, { root: context.persistence.root });
      if (interruption) return;
      if (typeof document !== 'undefined' && document.documentElement) {
        document.documentElement.dataset.q3Persistence = 'ready';
      }
    } catch (error) {
      if (typeof document !== 'undefined' && document.documentElement) {
        document.documentElement.dataset.q3Persistence = 'failed';
      }
      throw error;
    }
    // SYSC resumes the native client via ProxyCallback after async mount.
    // A stopped instance must never re-enter the client or hide Reload.
    const canResume = () => attempt === currentAttempt && !interruption && globalThis.ABORT !== true;
    globalThis.SYSC.FS_Startup = callback => {
      if (!canResume()) return;
      // The engine restarts its search path when it connects. Owner files
      // are already resident and read-only after the first startup.
      if (ownerFilesMounted) {
        callback(null);
        return;
      }
      context.framework.mountOwnerFiles(globalThis.FS, entries, { root: '/base/baseq3', preservePaths: true })
        .then(() => {
          if (!canResume()) return;
          ownerFilesMounted = true;
          callback(null);
        }, error => {
          if (!canResume()) return;
          context.log(`[owner mount] ${error?.stack || error}`);
          callback(error);
        });
    };
    globalThis.SYSC.FS_Shutdown = callback => callback(null);
    globalThis.SYS.LoadingDescription = () => {
      if (canResume()) context.setLoading('Starting arena…', '', 70);
    };
    globalThis.SYS.LoadingProgress = value => {
      if (canResume()) context.setLoading('Starting arena…', '', 70 + Math.round((Number(value) || 0) * 20));
    };
    globalThis.SYS.PromptEULA = callback => callback(new Error('Owner PAK validation unexpectedly requested the demo installer.'));
    context.setLoading('Starting arena…', '', 70);
    if (attempt.failure) throw attempt.failure;
    if (interruption) return;
    attempt.entered = true;
    module.callMain([
      '+set', 'fs_homepath', context.persistence.root, '+set', 'fs_basepath', '/base', '+set', 'fs_game', 'baseq3',
      '+set', 'com_introplayed', '1', '+set', 'com_hunkMegs', '128', '+set', 'r_mode', '-1',
      '+set', 'r_customwidth', String(width), '+set', 'r_customheight', String(height),
      '+set', 'r_customPixelAspect', '1',
      '+set', 'r_allowResize', '1', '+set', 'r_fullscreen', '0', '+set', 's_useOpenAL', '0',
      '+set', 'name', cleanName(values.playerName), '+set', 'com_maxfps', String(frameLimit(values)),
      '+set', 'r_picmip', profile.r_picmip, '+set', 'r_lodbias', profile.r_lodbias,
      '+set', 'r_subdivisions', profile.r_subdivisions
    ]);
    if (interruption) return;
    if (globalThis.ABORT === true) throw new Error('Quake III stopped during native startup.');
    nativeReady = true;
    applyPreferences(values);
    context.showRuntime('menu');
    monitor();
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(nextContext) {
      context = nextContext;
      const policy = await fetch(context.framework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => response.json());
      dataSet = context.framework.createOwnerDataSet(policy);
      context.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.repeat) return;
        resumeKey = nativeReady && nativeEngineState() === 'paused'
          ? { event, expires: performance.now() + 500 } : null;
      }, true);
      document.addEventListener('keyup', event => {
        if (event.key === 'Escape' && resumeKey) updateEngineState();
      }, true);
      window.addEventListener('blur', () => { resumeKey = null; releaseController(); });
      document.addEventListener('pointermove', event => {
        if (!nativeReady || document.pointerLockElement !== context.elements.canvas) return;
        pushMouseMove(0, 0, event.movementX || 0, event.movementY || 0);
      }, true);
      document.addEventListener('pointerdown', event => {
        if (nativeReady && document.pointerLockElement === context.elements.canvas) pushMouseButton(event.button, true, 0, 0);
      }, true);
      document.addEventListener('pointerup', event => {
        if (nativeReady && document.pointerLockElement === context.elements.canvas) pushMouseButton(event.button, false, 0, 0);
      }, true);
      document.addEventListener('visibilitychange', () => {
        resetFrameTiming();
        if (document.visibilityState === 'hidden') {
          releaseController();
          flushPersistence();
        }
        else void context.shell.resumeAudio();
      });
      window.addEventListener('pagehide', flushPersistence);
    },

    async start() {
      if (started || interruption) return;
      started = true;
      const attempt = currentAttempt = { entered: false };
      try {
        await launch(attempt);
      } catch (error) {
        if (interruption) {
          // A late loader rejection must not dismiss the Reload action.
          if (interruption === 'paused') restartRenderer();
          return;
        }
        currentAttempt = null;
        if (attempt.entered) {
          // Core10 offers a second Play for thrown preflight errors. A native
          // exit followed by a throw must keep its terminal Reload action.
          context.log(error?.stack || error);
          reportCrash('Quake III stopped unexpectedly. Restart the game to continue.');
          return;
        }
        started = nativeReady = ownerFilesMounted = false;
        clearInterval(stateTimer);
        quality?.stop?.();
        await context.persistence.destroy?.();
        throw error;
      }
    },

    contextLost(event) {
      // The bundled QuakeJS listener uses a blocking alert instead of the
      // framework recovery UI. The shell already prevented default handling.
      event?.stopImmediatePropagation?.();
      if (interruption || !currentAttempt) return;
      if (!nativeReady) return pauseStartup(currentAttempt);
      releaseController();
      resumeKey = null;
      interruption = 'paused';
      resetRuntimeTelemetry();
      // The preMainLoop gate still blocks frames if the pause hook fails.
      try { module.pauseMainLoop?.(); }
      catch (error) { context.log('[graphics] Cannot pause the native loop: ' + error); }
      clearInterval(stateTimer);
      quality?.stop?.();
      recoverySave = saveBeforeReload();
      nativeReady = false;
      context.setEngineState('paused', { message: 'Quake III lost its graphics context.' });
      recoveryTimer = window.setTimeout(restartRenderer, 5000);
    },
    async contextRestored() {
      if (interruption !== 'paused' || resumeStartup()) return;
      // The framework discards queued persistence on a fatal transition.
      // Give the final write a chance to complete before offering Reload.
      await recoverySave;
      // A late native close can land after the first sync but before restore.
      // Every restore callback must join the same second write.
      if (interruption !== 'paused') return;
      if (recoveryOutcome === 'saved' && recoveryCopies === 1 && hasDirtyMount()) {
        recoverySave = saveBeforeReload();
      }
      await recoverySave;
      restartRenderer();
    },

    readEngineState() {
      return nativeEngineState();
    },

    readCaptureIntent() {
      return nativeReady && getCvar('ui_captureIntent') === '1';
    },

    controllerFrame(detail) {
      publishController(detail);
    },

    controllerChanged(detail) {
      if (detail.activeIndex == null || detail.selection === 'disabled') releaseController();
    },

    resize(detail) {
      // Q3's menu/pointer coordinates remain virtual 640x480, but the physical
      // WebGL drawing buffer must follow even a viewport smaller than that.
      lastResize = Object.freeze({ width: Math.max(2, detail.requestedWidth), height: Math.max(2, detail.requestedHeight) });
      document.documentElement.dataset.q3ResizeRequested = `${lastResize.width}x${lastResize.height}`;
      const visibleCanvas = context.elements.canvas;
      if (!nativeReady || typeof module.setCanvasSize !== 'function') {
        if (visibleCanvas.width !== lastResize.width) visibleCanvas.width = lastResize.width;
        if (visibleCanvas.height !== lastResize.height) visibleCanvas.height = lastResize.height;
        return;
      }
      // Let QuakeJS own the shared canvas mutation. Pre-setting the attributes
      // here made setCanvasSize a no-op and left glConfig stale.
      if (module.canvas.width !== lastResize.width || module.canvas.height !== lastResize.height) {
        // Update CSS/drawing-buffer dimensions immediately without scheduling
        // QuakeJS's historical one-second SDL debounce. The source-built UI
        // QVM consumes this serial on its next frame and runs vid_restart fast,
        // which updates glConfig/UI/cgame against the existing WebGL context.
        // Suppress QuakeJS's historical SDL resize event: its prebuilt client
        // schedules that path one second later. The patched UI/cgame QVMs own
        // the immediate `vid_restart fast` command against these forced cvars.
        // Publish the forced native mode before changing the drawing buffer.
        // This prevents the outgoing native size from being fed back if the
        // framework observes layout while QuakeJS is between the browser
        // mutation and its fast mode update.
        const nativeBefore = `${getCvar('r_customwidth')}x${getCvar('r_customheight')}`;
        publishMode();
        const nativeAfter = `${getCvar('r_customwidth')}x${getCvar('r_customheight')}`;
        document.documentElement.dataset.q3ResizeCvarWrite = nativeAfter;
        module.setCanvasSize(lastResize.width, lastResize.height, true);
        resizeSerial += 1;
        setCvar('ui_wasmResizeSerial', resizeSerial);
        setCvar('cg_wasmResizeSerial', resizeSerial);
        if (resizeEvents.length < 16) {
          resizeEvents.push(Object.freeze({ requested: `${lastResize.width}x${lastResize.height}`, nativeBefore, nativeAfter }));
          document.documentElement.dataset.q3ResizeEvents = JSON.stringify(resizeEvents);
        }
      }
    },

    pointerMove(detail) {
      if (!nativeReady) return;
      if (document.pointerLockElement === context.elements.canvas) return;
      publishMenuPointer(detail);
    },

    pointerButton(detail) {
      if (!nativeReady) return;
      if (document.pointerLockElement === context.elements.canvas) return;
      publishMenuPointer(detail);
      if (detail.pressed) {
        captureGestureTarget = getCvar('ui_wasmCaptureTarget');
      } else {
        const target = captureGestureTarget;
        captureGestureTarget = '';
        if (target === 'join' || target === 'resume') {
          // The QVM advertised this exact action from native hover state before
          // the click. Expose intent synchronously during pointer-up so the
          // framework can request capture while Chrome activation is live.
          setCvar('ui_captureIntent', '1');
          document.documentElement.dataset.q3CaptureGesture = target;
        }
      }
      pushMouseButton(detail.button, detail.pressed, detail.x, detail.y);
    },

    captureLost() {
      // The framework refreshes native state before this fallback. An
      // ordinary Escape is already paused; an external lock loss still needs
      // to open the native menu synchronously.
      if (nativeEngineState() === 'gameplay') pushEscape();
    },
    inputCaptureChanged(captured) {
      document.documentElement.dataset.q3PointerLocked = String(captured);
      if (captured && getCvar('cg_wasmActive') === '1' && getCvar('ui_captureIntent') === '1') {
        setCvar('ui_captureIntent', '0');
      }
    },
    preferencesChanged(values) { applyPreferences(values); }
  });
})();
