(function () {
  'use strict';

  const ENGINES = Object.freeze({
    'rtcw-sp': Object.freeze({
      label: 'single-player', script: '/iowolfsp.js', wasm: '/iowolfsp.wasm',
      qvmRoot: '/qvm/sp', qvms: Object.freeze(['cgame.sp.qvm', 'qagame.sp.qvm', 'ui.sp.qvm'])
    }),
    'rtcw-mp': Object.freeze({
      label: 'multiplayer', script: '/iowolfmp.js', wasm: '/iowolfmp.wasm',
      qvmRoot: '/qvm/mp', qvms: Object.freeze(['cgame.mp.qvm', 'qagame.mp.qvm', 'ui.mp.qvm'])
    })
  });
  const STATE_NAMES = Object.freeze(['menu', 'gameplay', 'paused', 'debrief', 'loading']);
  const QUALITY_LEVELS = Object.freeze({ performance: 0, balanced: 1, high: 2 });
  const MENU_PAKS = Object.freeze({
    'rtcw-sp': '/menus/sp_wasm.pk3',
    'rtcw-mp': '/menus/mp_wasm.pk3'
  });
  let context;
  let engineSpec;
  let ownerDataSet;
  let module;
  let started = false;
  let starting = false;
  let currentAttempt;
  let interruption = '';
  let recoveryTimer = 0;
  let recoverySave;
  let recoveryOutcome = '';
  let recoveryCopies = 0;
  // During a graphics interruption, remember native writes locally. Calling
  // markDirty here would schedule another debounce outside our retry budget.
  let lateRecoveryWrite = false;
  let reportedState = 'launcher';
  let stateTimer = 0;
  let lastConfigurationWrite = 0;
  let lastEscapeAt = 0;
  const audioScheduler = createRtcwAudio();
  const framePacer = createFramePacer();
  let lastResize = Object.freeze({ width: 1024, height: 768 });
  let appliedDisplay = null;
  let wakeClient = null;
  let joinPending = false;
  let joinPromise = null;
  let captureFrame = 0;
  let captureGesture = 0;
  let captureKey = '';
  let capturePointer = false;
  let controllerMode = '';
  let previousActions = {};
  let lookX = 0;
  let lookY = 0;
  const controllerHeld = new Set();
  const blockedButtons = new Set();

  // RTCW_BrowserTranslateControllerKey maps these values to native ioRTCW
  // key numbers. ASCII inputs use the same bindings as the keyboard.
  const movementKeys = {
    forward: 119, backward: 115, left: 97, right: 100, jump: 32, crouch: 99,
    reload: 114, weapon: 101, previousWeapon: 1030, nextWeapon: 1031,
    altAttack: 1021, attack: 1020, scoreboard: 9, sprint: 1010, melee: 49, menu: 27
  };

  function releaseController() {
    if (controllerHeld.size) engineFunction('ControllerReleaseAll')?.();
    controllerHeld.clear();
    blockedButtons.clear();
    controllerMode = '';
    previousActions = {};
    lookX = lookY = 0;
  }

  function publishController(detail) {
    const send = engineFunction('ControllerKey');
    if (!started || !send) return;
    const actions = detail.actions || {};
    const state = nativeState();
    if (state !== controllerMode) {
      if (controllerHeld.size) engineFunction('ControllerReleaseAll')?.();
      controllerHeld.clear();
      // A single press must not both pick a menu item and act in the world.
      for (const name of ['attack', 'jump', 'crouch', 'menu']) {
        if (previousActions[name] > 0.4) blockedButtons.add(name);
      }
      controllerMode = state;
      lookX = lookY = 0;
    }
    previousActions = actions;
    for (const name of blockedButtons) if (!(actions[name] > 0.4)) blockedButtons.delete(name);
    const held = name => actions[name] > 0.4 && !blockedButtons.has(name);
    function set(key, down) {
      if (controllerHeld.has(key) === down) return;
      if (down) controllerHeld.add(key);
      else controllerHeld.delete(key);
      send(key, down ? 1 : 0);
    }
    if (state === 'gameplay') {
      for (const name in movementKeys) set(movementKeys[name], held(name));
      const delta = Math.min(50, Math.max(0, detail.deltaMs ?? 16));
      lookX += (actions.lookX || 0) * delta;
      lookY += (actions.lookY || 0) * delta;
      const dx = Math.trunc(lookX), dy = Math.trunc(lookY);
      lookX -= dx;
      lookY -= dy;
      if (dx || dy) engineFunction('ControllerLook')?.(dx, dy);
    } else if (state === 'menu' || state === 'paused' || state === 'debrief') {
      set(1001, held('forward'));
      set(1002, held('backward'));
      set(1003, held('left'));
      set(1004, held('right'));
      set(13, held('jump') || held('attack'));
      set(27, held('menu') || held('crouch'));
    }
  }

  function hasSavedConfig() {
    const name = context.variant === 'rtcw-sp' ? 'wolfconfig.cfg' : 'wolfconfig_mp.cfg';
    try { return module.FS.stat(`${context.persistence.root}/main/${name}`).size > 0; }
    catch (_) { return false; }
  }

  function cleanName(value) {
    return String(value || 'Player').replace(/[^A-Za-z0-9 _-]/g, '').trim().slice(0, 32) || 'Player';
  }

  function engineFunction(name) {
    if (interruption) return null;
    const value = module?.[`_RTCW_Browser${name}`];
    return typeof value === 'function' ? value : null;
  }

  function rawNativeState() {
    const read = engineFunction('RuntimeState');
    if (!read) return started ? 'loading' : 'launcher';
    return STATE_NAMES[read()] || 'menu';
  }

  function nativeState() {
    if (interruption) return interruption;
    const state = rawNativeState();
    if (joinPending && state === 'menu') return 'loading';
    if (joinPending && state !== 'menu' && state !== 'launcher') joinPending = false;
    return state;
  }

  function nativeCaptureIntent() {
    return joinPending || Boolean(engineFunction('CaptureIntent')?.());
  }

  function displayForState(state) {
    if (state === 'gameplay' || state === 'paused' || state === 'debrief') {
      return Object.freeze({ displayMode: 'dynamic', fit: 'fill' });
    }
    return Object.freeze({ displayMode: '4:3', fit: 'contain' });
  }

  function applyDisplayForState(state) {
    if (!context?.shell?.setDisplay) return;
    const next = displayForState(state);
    if (appliedDisplay && appliedDisplay.displayMode === next.displayMode && appliedDisplay.fit === next.fit) {
      return;
    }
    appliedDisplay = next;
    context.shell.setDisplay(next);
    if (context.elements?.canvas) {
      document.documentElement.dataset.rtcwDisplayMode = next.displayMode;
    }
  }

  function synchronizeState(event, capture) {
    if (!context) return nativeState();
    const state = nativeState();
    applyDisplayForState(state);
    const shouldCapture = Boolean(capture && nativeCaptureIntent() &&
      (state === 'loading' || state === 'gameplay'));
    if (state !== reportedState || shouldCapture) {
      reportedState = state;
      context.setEngineState(state, shouldCapture ? { capture: true, event } : undefined);
    }
    return state;
  }

  function cancelCaptureCheck() {
    captureGesture += 1;
    if (captureFrame) window.cancelAnimationFrame(captureFrame);
    captureFrame = 0;
  }

  function captureAfterNativeFrame(event) {
    cancelCaptureCheck();
    const gesture = captureGesture;
    const deadline = performance.now() + 2000;
    const check = () => {
      captureFrame = 0;
      if (gesture !== captureGesture || performance.now() > deadline ||
          document.visibilityState === 'hidden') return;
      const state = nativeState();
      const ready = nativeCaptureIntent() && (state === 'loading' || state === 'gameplay');
      synchronizeState(event, ready);
      if (ready || state === 'crashed' || state === 'launcher') return;
      captureFrame = window.requestAnimationFrame(check);
    };
    // SDL may consume the DOM event on a later engine frame. Keep the actual
    // gesture briefly, but never capture merely because a menu item was clicked.
    queueMicrotask(check);
  }

  function profileArguments(values) {
    const level = QUALITY_LEVELS[values.qualityProfile] ?? QUALITY_LEVELS.balanced;
    return [
      '+set', 'r_picmip', String(2 - level),
      '+set', 'r_lodbias', String(2 - level),
      '+set', 'r_subdivisions', String(level === 2 ? 4 : (level === 1 ? 8 : 16)),
      '+set', 'r_dynamiclight', level > 0 ? '1' : '0'
    ];
  }

  function engineArguments(values) {
    return [
      '+set', 'fs_basepath', '/game',
      '+set', 'fs_homepath', context.persistence.root,
      '+set', 'fs_cdpath', '',
      '+set', 'fs_game', '',
      '+set', 'vm_cgame', '2',
      '+set', 'vm_game', '2',
      '+set', 'vm_ui', '2',
      '+set', 'r_fullscreen', '0',
      '+set', 'r_mode', '-1',
      '+set', 'r_customwidth', String(lastResize.width),
      '+set', 'r_customheight', String(lastResize.height),
      '+set', 'r_allowResize', '1',
      '+set', 'r_colorbits', '32',
      '+set', 'r_texturebits', '32',
      '+set', 'r_ext_multitexture', context.variant === 'rtcw-sp' ? '1' : '0',
      '+set', 'r_ignoreFastPath', context.variant === 'rtcw-sp' ? '0' : '1',
      '+set', 'r_lightmap', '0',
      '+set', 'r_greyscale', '0',
      '+set', 'r_textureMode', 'GL_LINEAR_MIPMAP_LINEAR',
      '+set', 'r_primitives', '2',
      '+set', 'r_norefresh', '0',
      '+set', 'r_skipBackEnd', '0',
      '+set', 'cg_norender', '0',
      '+set', 'in_joystick', '0',
      '+set', 'net_enabled', '1',
      '+set', 'net_socksEnabled', '0',
      '+set', 'com_maxfps', String(targetFps(values)),
      '+set', 'com_introplayed', '1',
      '+set', 'name', cleanName(values.playerName),
      ...profileArguments(values),
      ...(context.variant === 'rtcw-sp' ? ['+set', 'model', 'bj2'] : ['+set', 'cl_motd', '0', '+set', 'net_port', '27951'])
    ];
  }

  function loadEngine(attempt) {
    return new Promise((resolve, reject) => {
      const timeout = window.setTimeout(() => reject(new Error('RTCW engine initialization timed out.')), 30000);
      globalThis.Module = {
        canvas: context.elements.canvas,
        noInitialRun: true,
        preMainLoop: framePacer.before,
        postMainLoop: framePacer.after,
        locateFile(path) {
          return path.endsWith('.wasm') ? context.framework.publicUrl(engineSpec.wasm) :
            new URL(context.framework.publicUrl(path), new URL(context.framework.publicUrl(engineSpec.script), location.href)).href;
        },
        print(value) { console.log('[RTCW WASM]', value); context.log(value); },
        printErr(value) { console.error('[RTCW WASM]', value); context.log(`ERROR: ${value}`); },
        setStatus(value) { if (!interruption && value) context.setLoading('Starting Return to Castle Wolfenstein…'); },
        onAbort(reason) {
          if (attempt !== currentAttempt || interruption) return;
          window.clearTimeout(timeout);
          context.log(`RTCW stopped: ${reason}`);
          attempt.failure = new Error(`RTCW engine aborted: ${reason}`);
          if (attempt.entered) reportCrash('Return to Castle Wolfenstein stopped unexpectedly. Restart the game to continue.');
          reject(attempt.failure);
        },
        rtcwPersistenceChanged(immediate) {
          if (attempt !== currentAttempt) return;
          if (interruption) {
            if (interruption === 'paused' && recoveryCopies) lateRecoveryWrite = true;
            return;
          }
          context.persistence.markDirty();
          if (immediate) void flushPersistence();
        },
        websocket: context.variant === 'rtcw-mp' ? {
          url: `${location.protocol === 'https:' ? 'wss://' : 'ws://'}${location.host}${context.framework.publicUrl('/ws')}`
        } : undefined,
        onRuntimeInitialized() {
          if (attempt !== currentAttempt) return;
          window.clearTimeout(timeout);
          resolve(globalThis.Module);
        }
      };
      const script = document.createElement('script');
      script.src = context.framework.publicUrl(engineSpec.script);
      script.async = true;
      script.onerror = () => {
        window.clearTimeout(timeout);
        reject(new Error(`Could not load the RTCW ${engineSpec.label} engine.`));
      };
      document.body.appendChild(script);
    });
  }

  async function loadQvms() {
    return Promise.all(engineSpec.qvms.map(async name => {
      const response = await fetch(context.framework.publicUrl(`${engineSpec.qvmRoot}/${name}`), { cache: 'no-store' });
      if (!response.ok) throw new Error(`The generated RTCW ${name} runtime is missing.`);
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (bytes.length < 4 || bytes[0] !== 0x45 || bytes[1] !== 0x14 || bytes[2] !== 0x72 || bytes[3] !== 0x12) {
        throw new Error(`The generated RTCW ${name} runtime is invalid.`);
      }
      return Object.freeze({
        file: new File([bytes], name, { type: 'application/octet-stream' }),
        mountName: `vm/${name}`
      });
    }));
  }

  async function loadMenuPak() {
    const url = MENU_PAKS[context.variant];
    if (!url) return [];
    const response = await fetch(context.framework.publicUrl(url), { cache: 'no-store' });
    if (!response.ok) throw new Error('The RTCW browser menu pack is missing.');
    const bytes = await response.arrayBuffer();
    const name = url.slice(url.lastIndexOf('/') + 1);
    return [Object.freeze({
      file: new File([bytes], name, { type: 'application/octet-stream' }),
      mountName: name
    })];
  }

  async function flushPersistence() {
    const data = document.documentElement.dataset;
    try {
      const saves = await context.persistence.save();
      const confirmed = saves === true || (Array.isArray(saves) && saves.length && saves.every(value => value === true));
      data.rtcwPersistence = confirmed ? 'ready' : 'unavailable';
      return confirmed ? 'saved' : 'unavailable';
    } catch (error) {
      data.rtcwPersistence = 'failed';
      context.log(`RTCW save flush failed: ${error?.message || error}`);
      return 'failed';
    }
  }

  function writeConfiguration(flush) {
    if (!started) return;
    const write = engineFunction('WriteConfiguration');
    write?.();
    context.persistence.markDirty();
    lastConfigurationWrite = performance.now();
    if (flush) return flushPersistence();
    return Boolean(write);
  }

  function setPlayerName(value) {
    const setName = engineFunction('SetPlayerName');
    if (!setName || typeof module?.stringToNewUTF8 !== 'function') return;
    const pointer = module.stringToNewUTF8(cleanName(value));
    try { setName(pointer); } finally { module._free(pointer); }
  }

  function nativeJoinServer(values) {
    const join = engineFunction('JoinServer');
    if (!join || typeof module?.stringToNewUTF8 !== 'function') {
      throw new Error('The RTCW multiplayer join seam is unavailable.');
    }
    const address = module.stringToNewUTF8('127.0.0.1:27960');
    const name = module.stringToNewUTF8(cleanName(values.playerName));
    try {
      if (!join(address, name)) throw new Error('RTCW rejected the managed server address.');
    } finally {
      module._free(name);
      module._free(address);
    }
  }

  function beginManagedJoin(event) {
    if (context.variant !== 'rtcw-mp' || !started) return Promise.resolve();
    if (joinPromise) return joinPromise;
    joinPending = true;
    engineFunction('ArmCaptureIntent')?.();
    context.showRuntime('loading');
    context.setEngineState('loading', event ? { capture: true, event } : undefined);
    document.documentElement.dataset.rtcwServerState = 'starting';
    context.log('Starting the RTCW multiplayer server…');
    joinPromise = wakeClient.ensureRunning({ variant: 'rtcw-mp', map: 'mp_depot' }).then(status => {
      if (interruption) return;
      document.documentElement.dataset.rtcwServerState = status.state || 'running';
      const values = context.preferences.values();
      setPlayerName(values.playerName);
      nativeJoinServer(values);
      context.log('Joining mp_depot…');
      return status;
    }).catch(error => {
      if (interruption) return;
      joinPending = false;
      engineFunction('CancelCaptureIntent')?.();
      document.documentElement.dataset.rtcwServerState = 'failed';
      context.log(`RTCW arena unavailable: ${error.message || error}`);
      context.showRuntime('menu');
      context.setEngineState('menu');
      throw error;
    }).finally(() => {
      joinPromise = null;
    });
    return joinPromise;
  }

  function targetFps(values) {
    return Math.max(20, Math.min(240, Number(values.targetFps) || 60));
  }

  // The 48 kHz SDL2 browser path uses two mutable ScriptProcessor buffers.
  // Hand the existing SDL mixer a fresh stereo buffer for each deadline so
  // the audio thread cannot loop stale samples while a main task is late.
  function createRtcwAudio() {
    let audio = null;
    let rejected = null;
    const stats = { submitted: 0, gapFrames: 0, peakLead: 0, failures: 0, blocked: 0 };

    function attach(sdl, device) {
      const ctx = sdl.audioContext;
      const node = device.scriptProcessorNode;
      const mix = node?.onaudioprocess;
      const rate = ctx?.sampleRate;
      const block = node?.bufferSize;
      if (rate !== 48000 || block !== 512 || typeof mix !== 'function' ||
          !ctx.createBuffer || !ctx.createBufferSource || !ctx.createGain ||
          !ctx.addEventListener || !ctx.removeEventListener) return null;
      const output = ctx.createGain();
      const pending = new Set();
      const frame = () => Math.round(ctx.currentTime * rate);
      const guard = 256;
      let next = null;
      let timer = null;
      let available = 0;
      let stopped = false;
      let busy = false;

      function clear() {
        clearTimeout(timer);
        timer = null;
        next = null;
        available = 0;
        for (const source of pending) {
          source.onended = null;
          try { source.stop(); } catch {}
          source.disconnect();
        }
        pending.clear();
      }

      function stateChanged() {
        if (ctx.state === 'closed') stop();
        else if (ctx.state !== 'running') clear();
      }

      function stop() {
        if (stopped) return;
        stopped = true;
        clear();
        ctx.removeEventListener('statechange', stateChanged);
        output.disconnect();
      }

      function fill() {
        if (stopped || busy) return;
        if (sdl.audio !== device || ctx.state === 'closed') return stop();
        if (ctx.state !== 'running' || document.visibilityState === 'hidden') return clear();
        clearTimeout(timer);
        timer = null;
        busy = true;
        try {
          const target = frame() + guard + 3 * block;
          while (available > 0 && (next === null || next <= target)) {
            const buffer = ctx.createBuffer(2, block, rate);
            try {
              mix.call(node, { outputBuffer: buffer });
            } finally {
              device.currentOutputBuffer = undefined;
            }
            if (stopped) return;
            available--;
            const now = frame();
            if (next === null) next = now + guard;
            if (next < now) {
              stats.gapFrames += now + guard - next;
              next = now + guard;
            }
            const source = ctx.createBufferSource();
            source.buffer = buffer;
            source.connect(output);
            source.onended = () => { pending.delete(source); source.disconnect(); };
            pending.add(source);
            source.start(next / rate);
            next += block;
            stats.peakLead = Math.max(stats.peakLead, next - now);
            stats.submitted++;
          }
          if (available > 0) {
            timer = setTimeout(fill, Math.max(2, Math.ceil(1000 * (next - frame() - guard - 3 * block) / rate)));
          } else {
            stats.blocked++;
          }
        } catch (error) {
          stop();
          stats.failures++;
          rejected = device;
          if (sdl.audio === device && ctx.state !== 'closed') {
            node.onaudioprocess = mix;
            node.connect(ctx.destination);
          }
          context.log('RTCW audio scheduler returned to SDL. ' + error);
        } finally {
          busy = false;
        }
      }

      try {
        output.connect(ctx.destination);
        ctx.addEventListener('statechange', stateChanged);
        node.disconnect();
        node.onaudioprocess = null;
      } catch (error) {
        stop();
        node.onaudioprocess = mix;
        node.connect(ctx.destination);
        throw error;
      }
      return {
        device, clear, stop,
        frame() {
          // The verified SDL DMA ring holds ten callbacks. Never consume a
          // whole turn without another native main-loop iteration.
          available = 9;
          fill();
        }
      };
    }

    return {
      stats,
      frame() {
        const sdl = module?.SDL2;
        const device = sdl?.audio;
        if (audio && device !== audio.device) { audio.stop(); audio = null; }
        if (!device || rejected === device || sdl.audioContext?.state !== 'running') return;
        if (!audio) {
          try { audio = attach(sdl, device); }
          catch (error) {
            rejected = device;
            stats.failures++;
            context.log('RTCW audio scheduler unavailable. ' + error);
          }
        }
        audio?.frame();
      },
      suspend() { audio?.clear(); },
      stop() { audio?.stop(); audio = null; }
    };
  }

  // Both browser engines bypass the native com_maxfps sleep. Returning false
  // to Emscripten skips one iteration without blocking input or starting a
  // second loop. A separate browser RAF would count those skipped frames too.
  function createFramePacer() {
    let fps = 60, next = null, sampleStart = null, completed = 0;
    let adaptive = false, ceiling = 1, level = 1, slow = 0, fast = 0;

    function reset() {
      next = sampleStart = null;
      completed = slow = fast = 0;
    }

    function configure(values) {
      fps = targetFps(values);
      adaptive = Boolean(values.dynamicQuality);
      level = ceiling = QUALITY_LEVELS[values.qualityProfile] ?? QUALITY_LEVELS.balanced;
      reset();
      const data = document.documentElement.dataset;
      data.rtcwTargetFps = String(fps);
      delete data.rtcwMeasuredFps;
      engineFunction('ApplyPreferences')?.(level, fps);
    }

    function before() {
      if (!started || interruption) return false;
      const now = document.timeline?.currentTime ?? performance.now();
      const interval = 1000 / fps;
      if (next !== null && now + 0.5 < next) return false;
      // Preserve fractional deadlines on high-refresh displays, but never
      // accumulate a catch-up burst after a long load or suspended tab.
      if (next === null || now - next >= interval) next = now;
      next += interval;
      return true;
    }

    function after() {
      if (!started || interruption || document.visibilityState === 'hidden') return;
      audioScheduler.frame();
      const now = performance.now();
      if (sampleStart === null) {
        sampleStart = now;
        return;
      }
      completed++;
      const elapsed = now - sampleStart;
      if (elapsed < 1000) return;
      const measured = completed * 1000 / elapsed;
      document.documentElement.dataset.rtcwMeasuredFps = measured.toFixed(1);
      completed = 0;
      sampleStart = now;
      if (!adaptive || nativeState() !== 'gameplay') {
        slow = fast = 0;
        return;
      }
      // A capped loop cannot exceed its own target to signal headroom.
      slow = measured < fps * 0.88 ? slow + 1 : 0;
      fast = measured >= fps * 0.98 ? fast + 1 : 0;
      if (slow >= 4 && level > 0) level--;
      else if (fast >= 10 && level < ceiling) level++;
      else return;
      slow = fast = 0;
      engineFunction('ApplyPreferences')?.(level, fps);
    }

    return { configure, before, after, reset };
  }

  function applyPreferences(values) {
    if (!started) return;
    framePacer.configure(values);
    if (context.variant === 'rtcw-mp') setPlayerName(values.playerName);
  }

  function startMonitor() {
    window.clearInterval(stateTimer);
    stateTimer = window.setInterval(() => {
      if (!started) return;
      if (context.variant === 'rtcw-mp' && engineFunction('JoinRequested')?.()) {
        beginManagedJoin(null).catch(() => undefined);
      }
      if (performance.now() - lastConfigurationWrite >= 5000) writeConfiguration(false);
      synchronizeState(null, false);
      const data = document.documentElement.dataset;
      data.rtcwAudioBlocks = String(audioScheduler.stats.submitted);
      data.rtcwAudioGapFrames = String(audioScheduler.stats.gapFrames);
      data.rtcwAudioPeakLead = String(audioScheduler.stats.peakLead);
      data.rtcwAudioFallbacks = String(audioScheduler.stats.failures);
      data.rtcwAudioBlocked = String(audioScheduler.stats.blocked);
      const width = engineFunction('RenderWidth')?.() || 0;
      const height = engineFunction('RenderHeight')?.() || 0;
      document.documentElement.dataset.rtcwRenderSize = `${width}x${height}`;
      document.documentElement.dataset.rtcwControlsMask = String(engineFunction('ControlsMask')?.() || 0);
      document.documentElement.dataset.rtcwNativeState = nativeState();
    }, 250);
  }

  function stopMonitoring() {
    audioScheduler.stop();
    started = false;
    joinPending = false;
    cancelCaptureCheck();
    window.clearInterval(stateTimer);
    framePacer.reset();
    delete document.documentElement.dataset.rtcwMeasuredFps;
    document.documentElement.dataset.rtcwNativeState = interruption || 'launcher';
  }

  // A successful sync can still leave a later write dirty. Allow one
  // follow-up for that revision or a transient failure, under the original
  // deadline. Never replay a native config command or retry a discarded mount.
  async function saveBeforeReload(configWritten) {
    setSaveOutcome('pending');
    while (recoveryCopies < 2) {
      ++recoveryCopies;
      lateRecoveryWrite = false;
      let result;
      try {
        result = await flushPersistence();
        if (result === 'saved' && hasDirtyMount()) {
          result = 'dirty';
        }
      } catch (error) {
        result = 'failed';
      }
      if (interruption !== 'paused') return;
      if (recoveryCopies === 1 && (result === 'failed' || result === 'dirty')) continue;
      // Syncing an older file does not confirm a failed native config write.
      setSaveOutcome(result === 'saved' && !configWritten ? 'failed' : result);
      return;
    }
  }

  function setSaveOutcome(outcome) {
    recoveryOutcome = outcome;
    if (document.documentElement) document.documentElement.dataset.rtcwRecoverySave = outcome;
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
    stopMonitoring();
    context.setEngineState('crashed', { message });
  }

  function restartRenderer() {
    if (interruption === 'paused') reportCrash('Return to Castle Wolfenstein needs to restart to rebuild its graphics resources.' + saveNotice());
  }

  async function launch(attempt) {
    void context.shell.resumeAudio();
    const values = context.preferences.values();
    context.setLoading('Preparing Return to Castle Wolfenstein…', '', 5);
    const ownerData = await context.dataClient.load(ownerDataSet, {
      onProgress(detail) {
        if (interruption) return;
        if (detail.phase === 'downloading') {
          const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
          context.setLoading('Preparing Return to Castle Wolfenstein…', `${percent}%`, Math.min(55, 5 + percent / 2));
        }
      }
    });
    if (interruption === 'crashed') return;
    if (!interruption) context.setLoading('Starting Return to Castle Wolfenstein…', '', 60);
    const [qvms, menuPak] = await Promise.all([loadQvms(), loadMenuPak()]);
    while (attempt.graphics) await attempt.graphics;
    if (interruption) return;
    attempt.scriptStarted = true;
    module = await loadEngine(attempt);
    if (interruption) return;
    if (attempt.failure) throw attempt.failure;
    document.documentElement.dataset.rtcwPersistence = 'restoring';
    try {
      await context.persistence.attach(module.FS, { root: context.persistence.root });
    } catch (error) {
      document.documentElement.dataset.rtcwPersistence = 'failed';
      throw error;
    }
    if (interruption) return;
    if (attempt.failure) throw attempt.failure;
    const restoredControls = hasSavedConfig();
    document.documentElement.dataset.rtcwPersistence = 'ready';
    context.log(`Mounted RTCW menu pack ${menuPak.map(entry => entry.mountName).join(', ') || 'none'}.`);
    await context.framework.mountOwnerFiles(module.FS, [...ownerData.entries, ...qvms, ...menuPak], {
      root: '/game/main', preservePaths: true
    });
    if (interruption) return;
    if (context.elements.canvas.width !== lastResize.width) context.elements.canvas.width = lastResize.width;
    if (context.elements.canvas.height !== lastResize.height) context.elements.canvas.height = lastResize.height;
    if (attempt.failure) throw attempt.failure;
    const args = engineArguments(values);
    attempt.entered = true;
    try {
      module.callMain(args);
    } catch (error) {
      if (error !== 'unwind') throw error;
    }
    if (interruption) return;
    started = true;
    // callMain has already executed the persisted config, including custom
    // bindings. Install the browser defaults on first launch only.
    if (!restoredControls) engineFunction('ConfigureControls')?.();
    applyPreferences(values);
    writeConfiguration(false);
    reportedState = nativeState();
    applyDisplayForState(reportedState);
    context.showRuntime(reportedState);
    context.shell.resize();
    context.setEngineState(reportedState);
    startMonitor();
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(nextContext) {
      context = nextContext;
      engineSpec = ENGINES[context.variant];
      if (!engineSpec) throw new Error(`Unsupported RTCW variant: ${context.variant}.`);
      // Emscripten's packaged SDL2 backend uses this selector for its native
      // window, WebGL surface, events, and pointer-lock queries.
      context.elements.canvas.id = 'canvas';
      context.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      context.elements.canvas.addEventListener('mousemove', event => {
        if (document.pointerLockElement !== context.elements.canvas) event.stopImmediatePropagation();
      }, true);
      const manifest = await fetch(context.framework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`RTCW provisioning policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.[context.variant];
      if (!policy) throw new Error(`RTCW provisioning policy has no ${context.variant} variant.`);
      ownerDataSet = context.framework.createOwnerDataSet({
        namespace: `${manifest.namespace}-${context.variant}`,
        version: manifest.version,
        files: policy.files.map(file => ({ ...file, mountName: file.name.toLowerCase() }))
      });
      applyDisplayForState('menu');
      if (context.variant === 'rtcw-mp') {
        wakeClient = context.framework.createWakeClient({
          statusUrl: '/status', wakeUrl: '/wake', timeout: 60000,
          onStatus(status) {
            document.documentElement.dataset.rtcwServerState = status?.state || 'unknown';
          }
        });
      }
      document.addEventListener('keydown', event => {
        if (!started) return;
        if (event.key === 'Escape') lastEscapeAt = performance.now();
        const state = nativeState();
        if ((event.key === 'Enter' && (state === 'menu' || state === 'paused')) ||
            (event.key === 'Escape' && state === 'paused')) {
          captureKey = event.key;
          engineFunction('ArmCaptureIntent')?.();
        } else if (event.key === 'Escape') {
          captureKey = '';
          cancelCaptureCheck();
        }
      }, true);
      document.addEventListener('keyup', event => {
        if (!started || (event.key !== 'Enter' && event.key !== 'Escape')) return;
        if (captureKey === event.key) captureAfterNativeFrame(event);
        else queueMicrotask(() => synchronizeState(event, false));
        captureKey = '';
      });
      document.addEventListener('visibilitychange', () => {
        framePacer.reset();
        if (document.visibilityState === 'hidden') {
          audioScheduler.suspend();
          cancelCaptureCheck();
          releaseController();
          writeConfiguration(true);
        }
      });
      window.addEventListener('blur', () => {
        captureKey = '';
        capturePointer = false;
        cancelCaptureCheck();
        releaseController();
      });
      window.addEventListener('pagehide', () => writeConfiguration(true));
    },

    async start() {
      if (started || starting || interruption) return;
      starting = true;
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
          // An exception following native entry needs a full restart. Letting
          // it escape here would restore Play on an already aborted engine.
          context.log(error?.stack || error);
          reportCrash('Return to Castle Wolfenstein stopped unexpectedly. Restart the game to continue.');
          return;
        }
        stopMonitoring();
        await context.persistence.destroy?.();
        module = null;
        throw error;
      } finally {
        starting = false;
      }
    },

    contextLost() {
      if (interruption || !currentAttempt) return;
      if (!started) return pauseStartup(currentAttempt);
      // engineFunction blocks native calls during interruption. Pause the loop
      // first, then release input and commit config before closing that gate.
      // The preMainLoop gate still blocks frames if the pause hook fails.
      try { module.pauseMainLoop?.(); }
      catch (error) { context.log('[graphics] Cannot pause the native loop: ' + error); }
      let configWritten = false;
      try {
        releaseController();
        configWritten = writeConfiguration(false);
      } catch (error) {
        context.log(`RTCW graphics recovery could not flush configuration: ${error?.message || error}`);
      }
      if (interruption) return;
      interruption = 'paused';
      recoverySave = saveBeforeReload(configWritten);
      stopMonitoring();
      context.setEngineState('paused', { message: 'Return to Castle Wolfenstein lost its graphics context.' });
      // A missing restore event or stalled IDBFS write must not hide Reload.
      recoveryTimer = window.setTimeout(restartRenderer, 5000);
    },
    async contextRestored() {
      if (interruption !== 'paused' || resumeStartup()) return;
      // Neither build can recreate the renderer in place. The framework
      // discards queued syncfs work on crash, so first let the flush settle.
      await recoverySave;
      // A late native close can land after the first sync but before restore.
      // Every restore callback must join the same second write.
      if (interruption !== 'paused') return;
      if (recoveryOutcome === 'saved' && recoveryCopies === 1 && hasDirtyMount()) {
        recoverySave = saveBeforeReload(true);
      }
      await recoverySave;
      restartRenderer();
    },

    readEngineState() { return nativeState(); },
    readCaptureIntent() { return nativeCaptureIntent(); },
    controllerFrame(detail) { publishController(detail); },
    controllerChanged(detail) {
      if (detail.activeIndex == null || detail.selection === 'disabled') releaseController();
    },
    resize(detail) {
      if (interruption) return;
      lastResize = Object.freeze({
        width: Math.max(2, Math.min(8192, Math.round(detail.cssWidth || detail.requestedWidth))),
        height: Math.max(2, Math.min(8192, Math.round(detail.cssHeight || detail.requestedHeight)))
      });
      document.documentElement.dataset.rtcwResizeRequested = `${lastResize.width}x${lastResize.height}`;
      document.documentElement.dataset.rtcwDisplayMode = appliedDisplay?.displayMode || '4:3';
      if (!started) {
        context.elements.canvas.width = lastResize.width;
        context.elements.canvas.height = lastResize.height;
        return;
      }
      engineFunction('Resize')?.(lastResize.width, lastResize.height);
      document.documentElement.dataset.rtcwRenderSize = `${engineFunction('RenderWidth')?.() || 0}x${engineFunction('RenderHeight')?.() || 0}`;
    },
    pointerMove(detail) {
      if (!started || detail.captured) return;
      engineFunction('PointerPosition')?.(detail.x, detail.y);
      document.documentElement.dataset.rtcwMenuPointer = `${Math.round(detail.x)}x${Math.round(detail.y)}`;
    },
    pointerButton(detail, event) {
      if (!started || detail.button !== 0) return;
      if (!detail.pressed) {
        if (capturePointer) captureAfterNativeFrame(event);
        capturePointer = false;
        return;
      }
      const state = nativeState();
      if (state !== 'menu' && state !== 'paused') return;
      if (context.variant === 'rtcw-mp' && state === 'menu') {
        if (!engineFunction('JoinTarget')?.()) return;
        capturePointer = true;
        // Framework pointer handlers run synchronously and cannot await errors.
        // beginManagedJoin has already restored the menu and reported the error.
        return beginManagedJoin(event).catch(() => undefined);
      }
      capturePointer = true;
      engineFunction('ArmCaptureIntent')?.();
    },
    captureLost(_detail, nextContext) {
      if (!started) return;
      engineFunction('SetInputCaptured')?.(0);
      if (nativeState() === 'gameplay' && performance.now() - lastEscapeAt > 750) {
        engineFunction('OpenMenu')?.();
      }
      synchronizeState(null, false);
      nextContext?.setEngineState?.(nativeState());
    },
    inputCaptureChanged(captured) {
      if (captured) cancelCaptureCheck();
      engineFunction('SetInputCaptured')?.(captured ? 1 : 0);
      document.documentElement.dataset.rtcwPointerLocked = String(Boolean(captured));
    },
    preferencesChanged(values) { applyPreferences(values); },
    persistenceChanged(detail) {
      // Core10 publishes initialized, supported and lastError on each sync.
      document.documentElement.dataset.rtcwPersistence = detail?.lastError ? 'failed'
        : detail?.supported === false ? 'unavailable'
        : detail?.state || detail?.phase || (detail?.initialized ? 'ready' : 'restoring');
    }
  });
})();
