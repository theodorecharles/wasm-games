(() => {
  'use strict';

  // Session-only, explicit local music. Do not pass these files to the game
  // data policy, save data, caches or network. Inserted inside the delegate.
  function selectDisc(files, variant, combined) {
    const first = variant === 'quake';
    const accepted = first ? /^(?:track)?(0[2-9]|1[01])\.(ogg|wav|flac|mp3)$/i
                           : /^(?:track)?(0[2-9]|1\d|2[01])\.ogg$/i;
    const found = new Map();
    for (const file of files) {
      const match = accepted.exec(file.name);
      if (!match || !file.size) continue;
      const number = Number(match[1]);
      if (!combined && number > 11) continue;
      if (found.has(number)) throw new Error('Choose one file per track number.');
      found.set(number, file);
    }
    // Combined bank numbering is Yamagi getMappedGOGtrack(). Per-disc files
    // match the engine's requested track numbers without translation.
    const xatrix = [9, 13, 14, 7, 16, 2, 15, 3, 4, 18];
    const tracks = new Map();
    let size = 0;
    for (let cd = 2; cd <= 11; ++cd) {
      let fileNo = cd;
      if (combined && variant === 'quake2-xatrix') fileNo = xatrix[cd - 2];
      if (combined && variant === 'quake2-rogue') fileNo = cd + 10;
      const file = found.get(fileNo);
      if (file) {
        tracks.set(cd, file);
        size += file.size;
      }
    }
    if (!first && size > 160 * 1024 * 1024)
      throw new Error('Select up to 160 MiB of Ogg Vorbis tracks per session.');
    return tracks;
  }

  function musicPicker(ctx, variant) {
    const first = variant === 'quake';
    const picker = document.createElement('input');
    picker.type = 'file';
    if (!('files' in picker)) return () => new Map();
    picker.multiple = true;
    picker.accept = first ? '.ogg,.wav,.flac,.mp3' : '.ogg';
    picker.style.maxWidth = '100%';
    const box = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Optional local soundtrack';
    const label = document.createElement('label');
    label.textContent = first
      ? 'Select 02 through 11 or track02 through track11 in a supported OGG, WAV, FLAC or MP3 format.'
      : 'Select Ogg Vorbis tracks named 02.ogg through 11.ogg or track02.ogg through track11.ogg.';
    const combined = document.createElement('input');
    combined.type = 'checkbox';
    const combinedLabel = document.createElement('label');
    combinedLabel.append(combined, ' Use combined Quake II collection numbers 02–21 for this mission pack');
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.textContent = 'Clear tracks';
    const info = document.createElement('p');
    info.setAttribute('aria-live', 'polite');
    let tracks = new Map();
    function refresh() {
      let message;
      try {
        tracks = selectDisc(picker.files || [], variant, combined.checked);
        message = tracks.size ? tracks.size + (tracks.size === 1 ? ' track selected for this session.' : ' tracks selected for this session.')
          : picker.files?.length ? 'No matching track numbers.' : 'Local files stay in this tab.';
      } catch (error) {
        tracks = new Map();
        message = error.message;
      }
      info.textContent = message + ' You can play without music.';
    }
    picker.addEventListener('change', refresh);
    combined.addEventListener('change', refresh);
    clear.addEventListener('click', () => { picker.value = ''; refresh(); });
    label.append(picker);
    box.append(summary, label);
    if (variant === 'quake2-rogue' || variant === 'quake2-xatrix') box.append(combinedLabel);
    box.append(info, clear);
    ctx.elements.play.insertAdjacentElement('beforebegin', box);
    refresh();
    return () => new Map(tracks);
  }

  // Quake II decodes the selected files in the engine's own OGG subsystem.
  // The passed root belongs to MEMFS and is separate from the IDBFS userdir.
  async function mountDisc(FS, tracks, expansion, log) {
    if (!tracks.size) return;
    const mod = ['xatrix', 'rogue'].includes(expansion) ? expansion : 'baseq2';
    const dir = '/data/' + mod + '/music';
    try {
      FS.mkdirTree(dir);
      for (const [number, file] of tracks) {
        const name = dir + '/' + String(number).padStart(2, '0') + '.ogg';
        try {
          const bytes = new Uint8Array(await file.arrayBuffer());
          const firstPacket = 27 + bytes[26];
          // Ogg is a container. The selected file must start with Vorbis,
          // not Opus. Leave full stream decoding to the engine's stb_vorbis.
          if (bytes.length !== file.size || bytes.length < 35 || bytes[4] !== 0 ||
              !bytes[26] || bytes[27] < 7 ||
              String.fromCharCode(...bytes.subarray(0, 4)) !== 'OggS' ||
              String.fromCharCode(...bytes.subarray(firstPacket, firstPacket + 7)) !== '\x01vorbis')
            throw new Error('Unsupported stream');
          FS.writeFile(name, bytes, {canOwn: true});
          FS.chmod(name, 0o444);
        } catch {
          try { FS.unlink(name); } catch {}
          log('Music track ' + number + ' could not be loaded as Ogg Vorbis.');
        }
      }
      FS.chmod(dir, 0o555);
    } catch {
      log('Could not prepare optional local music. Continuing without it.');
    }
  }


  let musicFiles = () => new Map();
  let engine = null;
  let ownerData = null;
  let reportedState = 'menu';
  let qualityController = null;
  let qualitySettings = null;
  let pendingResize = null;
  let menuPointerId = null;
  let telemetryTimer = 0;
  let lastEscapeAt = 0;
  let quickloadGesture = null;
  let lastConfigWriteAt = 0;
  let started = false;
  let failedMain = false;
  let graphicsRecovery = null;
  let controllerIndex = null;
  let controllerState = 'menu';
  let launchMode = 'single';
  let launchButtonsInstalled = false;
  let wakeClient = null;
  let gameVariant = 'quake2';
  const controllerHeld = new Map();
  const controllerBlocked = new Set();
  const controllerActions = Object.freeze([
    'forward', 'backward', 'left', 'right', 'jump', 'crouch', 'reload', 'weapon',
    'previousWeapon', 'nextWeapon', 'altAttack', 'attack', 'scoreboard', 'menu', 'sprint', 'melee'
  ]);
  const nativeKey = Object.freeze({
    tab: 9, enter: 13, escape: 27, space: 32, up: 1001, down: 1002, left: 1003, right: 1004,
    shift: 1010, mouse1: 1020, mouse2: 1021, wheelDown: 1030, wheelUp: 1031
  });
  const controllerGameplayKeys = Object.freeze([
    119, 115, 97, 100, nativeKey.space, 99, 114, 113, nativeKey.wheelDown, nativeKey.wheelUp,
    nativeKey.mouse2, nativeKey.mouse1, nativeKey.tab, nativeKey.escape, nativeKey.shift, 101
  ]);
  const controllerMenuKeys = Object.freeze([
    nativeKey.up, nativeKey.down, nativeKey.left, nativeKey.right, nativeKey.enter, nativeKey.escape,
    0, 0, 0, 0, 0, 0, 0, nativeKey.escape, 0, 0
  ]);
  const expansionByVariant = Object.freeze({
    'quake2-xatrix': 'xatrix',
    'quake2-rogue': 'rogue'
  });
  const expansionStartMap = Object.freeze({ xatrix: 'xswamp', rogue: 'rmine1' });

  function websocketUrl(pathname) {
    const url = new URL(globalThis.WasmGameFramework.publicUrl(String(pathname || '/ws/quake2')), location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return url.href;
  }

  const openingMaps = {
    quake2: ['q2dm1', 'q2dm2', 'q2dm3', 'q2dm4', 'q2dm5', 'q2dm6', 'q2dm7', 'q2dm8'],
    'quake2-xatrix': ['xdm1', 'xdm2', 'xdm3', 'xdm4', 'xdm5', 'xdm6', 'xdm7'],
    'quake2-rogue': ['rdm1', 'rdm2', 'rdm3', 'rdm4', 'rdm5', 'rdm6', 'rdm7',
      'rdm8', 'rdm9', 'rdm10', 'rdm11', 'rdm12', 'rdm13', 'rdm14']
  };

  let mapSelect = null;

  function installMapChoice(play, levels) {
    const box = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Deathmatch map';
    const label = document.createElement('label');
    label.textContent = 'Map for a new room';
    const select = document.createElement('select');
    select.id = 'deathmatch-map';
    for (const map of [...levels, 'rotate']) {
      const option = document.createElement('option');
      option.value = map;
      option.textContent = map === 'rotate' ? 'Rotate on new room' :
        map === levels[0] ? map + ' (default)' : map;
      select.append(option);
    }
    const hint = document.createElement('p');
    hint.textContent = 'Joining an open room keeps its current map.';
    label.append(select);
    box.append(summary, label, hint);
    play.before(box);
    mapSelect = select;
  }

  function deathmatchStart(levels) {
    const chosen = mapSelect?.value;
    if (chosen === 'rotate') return { rotateMaps: true };
    return { map: levels.includes(chosen) ? chosen : levels[0] };
  }

  function installLaunchButtons(ctx) {
    const form = ctx.elements.form;
    const play = ctx.elements.play;
    if (!form || !play || launchButtonsInstalled) return;
    const expansion = expansionByVariant[gameVariant];
    play.textContent = expansion ? 'Join Co-op' : 'New Game';
    installMapChoice(play, openingMaps[gameVariant]);
    play.addEventListener('click', () => { launchMode = 'single'; });
    const buttons = [];
    function addMode(id, label, mode) {
      const button = document.createElement('button');
      button.id = id;
      button.type = 'button';
      button.textContent = label;
      button.addEventListener('click', () => {
        if (button.disabled || play.disabled || play.hidden || started) return;
        launchMode = mode;
        form.requestSubmit(play);
      });
      play.insertAdjacentElement('afterend', button);
      buttons.push(button);
      return button;
    }
    addMode('join-deathmatch', 'Join Deathmatch', 'deathmatch');
    if (expansion) {
      const solo = addMode('solo-campaign', 'Solo Campaign', 'solo');
      solo.title = 'Start a game or load a save on this device.';
      play.title = 'Join the shared campaign. Solo saves stay on this device.';
    }
    const mirror = () => {
      for (const button of buttons) {
        button.hidden = play.hidden;
        button.disabled = play.disabled || started;
      }
    };
    mirror();
    if (typeof MutationObserver === 'function') {
      new MutationObserver(mirror).observe(play, {
        attributes: true, attributeFilter: ['disabled', 'hidden']
      });
    }
    launchButtonsInstalled = true;
  }

  function nativeState() {
    if (failedMain) return 'crashed';
    if (graphicsRecovery) return 'paused';
    if (!started || typeof engine?._Q2Web_RuntimeState !== 'function') return 'menu';
    return ['menu', 'gameplay', 'paused', 'debrief', 'loading'][engine._Q2Web_RuntimeState()] || 'menu';
  }

  function captureIntent() {
    return Boolean(started && !graphicsRecovery && engine?._Q2Web_CaptureIntent?.());
  }

  function runtimeFailure(ctx, message) {
    if (failedMain) return;
    failedMain = true;
    started = false;
    if (graphicsRecovery) window.clearInterval(graphicsRecovery.timer);
    graphicsRecovery = null;
    window.clearInterval(telemetryTimer);
    qualityController?.stop();
    delete document.documentElement.dataset.quake2MeasuredFps;
    ctx.log(message);
    ctx.setEngineState('crashed', { message });
  }

  function checkGraphicsRecovery(ctx, attempt) {
    if (attempt !== graphicsRecovery || document.hidden) return;
    try {
      const restarting = attempt.before !== null;
      if (restarting && engine._Q2Web_PresentedFrames() !== attempt.before) {
        window.clearInterval(attempt.timer);
        graphicsRecovery = null;
        // Wait for a native swap after the deferred vid_restart. Do not
        // request pointer capture before a new user gesture.
        ctx.showRuntime();
        synchronizeState(ctx, null, false);
        const values = ctx.preferences.values();
        const previous = qualityController;
        startDynamicQuality(ctx, values.qualityProfile, Number(values.targetFps) || 60, Boolean(values.dynamicQuality));
        if (previous === qualityController) qualityController?.start();
        applyViewport();
        startTelemetry(ctx);
        return;
      }
      // Give each phase 15 seconds of visible checks. A background tab
      // can suspend rendering until it is brought back to the foreground.
      if (++attempt.ticks < 150) return;
      if (restarting) engine._Q2Web_ContextLost();
      runtimeFailure(ctx, restarting
        ? 'Quake II did not present a frame after restarting its renderer.'
        : 'The browser could not restore Quake II graphics.');
    } catch (error) {
      runtimeFailure(ctx, `Quake II graphics restart failed: ${error.message || error}`);
    }
  }

  function synchronizeState(ctx, event, captureGameplay) {
    const state = nativeState();
    reportedState = state;
    const shouldCapture = captureGameplay && (state === 'gameplay' || (state === 'loading' && captureIntent()));
    if (state !== ctx.shell.engineState() || shouldCapture) {
      ctx.setEngineState(state, shouldCapture
        ? { capture: true, event }
        : undefined);
    }
    return state;
  }

  function rememberQuickload(ctx, event) {
    if (!event.isTrusted || event.repeat) return;
    quickloadGesture = null;
    if (!started || graphicsRecovery || event.key !== 'F9' || event.isComposing ||
        event.ctrlKey || event.metaKey || event.altKey || event.shiftKey ||
        !['menu', 'paused'].includes(ctx.shell.engineState()) || document.hidden ||
        document.hasFocus?.() === false || event.target?.isContentEditable ||
        ![ctx.elements.canvas, ctx.elements.runtime, document.body, document.documentElement].includes(event.target)) return;
    quickloadGesture = { event, at: performance.now() };
  }

  function resumeQuickload(ctx) {
    const gesture = quickloadGesture;
    quickloadGesture = null;
    if (!started || failedMain || graphicsRecovery) return;
    const active = globalThis.navigator?.userActivation?.isActive;
    const capture = Boolean(gesture && !document.hidden && document.hasFocus?.() !== false &&
      active !== false && performance.now() - gesture.at <= (active ? 3000 : 500));
    synchronizeState(ctx, gesture?.event, capture);
  }

  function safeName(value) {
    const name = String(value || '').replace(/[^A-Za-z0-9 _-]/g, '').trim().slice(0, 15) || 'Ranger';
    // Cbuf_AddEarlyCommands turns +set arguments into command text.
    return name.includes(' ') ? `"${name}"` : name;
  }

  function matchesStatus(status, requested) {
    return !status.admissionWake && status.engine === 'quake2' && (status.expansion || '') === requested.expansion &&
      status.mode === requested.mode;
  }

  function renderViewport(width, height) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null;
    const scale = Math.min(8192 / Math.max(width, height), Math.max(1, 320 / width, 200 / height));
    return {
      width: Math.max(320, Math.round(width * scale)),
      height: Math.max(200, Math.round(height * scale))
    };
  }

  function browserViewport() {
    const viewport = window.visualViewport;
    return renderViewport(viewport?.width || window.innerWidth, viewport?.height || window.innerHeight) ||
      { width: 640, height: 360 };
  }

  function applyViewport() {
    if (!pendingResize || !started || graphicsRecovery || !engine?._Q2Web_ResizeViewport) return;
    const { width, height } = pendingResize;
    if (engine._Q2Web_ResizeViewport(width, height) !== 0) pendingResize = null;
  }

  function menuPointer(detail, phase) {
    if (!started || graphicsRecovery || detail.captured || !engine?._Q2Web_MenuPointer) return;
    const { normalizedX: x, normalizedY: y } = detail;
    if (detail.inside === false || !Number.isFinite(x) || !Number.isFinite(y)) {
      if (phase) engine._Q2Web_MenuPointer(-1, -1, phase);
      return;
    }
    engine._Q2Web_MenuPointer(x, y, phase);
  }

  function graphicsArguments(profile, fps, viewport) {
    const profiles = {
      medium: ['+set', 'r_msaa_samples', '0', '+set', 'r_anisotropic', '2', '+set', 'r_shadows', '0', '+set', 'cl_particles', '0', '+set', 'cl_lights', '0'],
      high: ['+set', 'r_msaa_samples', '2', '+set', 'r_anisotropic', '8', '+set', 'r_shadows', '0', '+set', 'cl_particles', '1', '+set', 'cl_lights', '1'],
      ultra: ['+set', 'r_msaa_samples', '4', '+set', 'r_anisotropic', '16', '+set', 'r_shadows', '1', '+set', 'cl_particles', '1', '+set', 'cl_lights', '1']
    };
    return [
      '+set', 'vid_renderer', 'gles3',
      '+set', 'vid_fullscreen', '0',
      '+set', 'r_mode', '-1',
      '+set', 'r_customwidth', String(viewport.width),
      '+set', 'r_customheight', String(viewport.height),
      '+set', 'vid_maxfps', String(fps),
      ...(profiles[profile] || profiles.high)
    ];
  }

  async function loadEngineScript(soloPack) {
    // Different factories keep a failed launch from binding the wrong game
    // module on retry. Only local solo play loads the expansion executable.
    const factory = soloPack ? 'createQuake2_' + soloPack : 'createQuake2Module';
    const source = soloPack ? '/quake2-' + soloPack + '.js' : '/quake2.js?v=20260821-expansions3';
    if (typeof globalThis[factory] !== 'function') {
      await new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = globalThis.WasmGameFramework.publicUrl(source);
        script.onload = resolve;
        script.onerror = () => reject(new Error('Could not load ' + source.split('?')[0] + '.'));
        document.head.appendChild(script);
      });
    }
    if (typeof globalThis[factory] !== 'function') {
      throw new Error('The selected Quake II engine did not initialize. Reload to retry.');
    }
    return globalThis[factory];
  }

  function releaseController(changingState = false) {
    if (!changingState) controllerBlocked.clear();
    else {
      // A held Start/B button must not immediately close the menu it opened.
      for (const action of controllerHeld.keys()) controllerBlocked.add(action);
    }
    controllerHeld.clear();
    if (started && typeof engine?._Q2Web_ControllerReleaseAll === 'function') {
      engine._Q2Web_ControllerReleaseAll();
    }
  }

  function writeConfiguration(ctx, flush) {
    if (!started || typeof engine?._Q2Web_WriteConfiguration !== 'function') return;
    engine._Q2Web_WriteConfiguration();
    lastConfigWriteAt = performance.now();
    if (flush) ctx.persistence.save().catch(error => ctx.log(`Quake II config flush failed: ${error.message || error}`));
  }

  function sendControllerFrame(detail) {
    if (!started || graphicsRecovery || !detail?.actions || typeof engine?._Q2Web_ControllerKey !== 'function') return;
    const state = nativeState();
    if (state !== controllerState) {
      releaseController(true);
      controllerState = state;
    }
    const keys = state === 'gameplay' || state === 'loading' ? controllerGameplayKeys : controllerMenuKeys;
    for (let action = 0; action < controllerActions.length; action += 1) {
      const name = controllerActions[action];
      const value = Number(detail.actions[name]) || 0;
      if (controllerBlocked.has(name)) {
        if (value <= 0.35) controllerBlocked.delete(name);
        continue;
      }
      const heldKey = controllerHeld.get(name) || 0;
      const wasDown = heldKey !== 0;
      const isDown = wasDown ? value > 0.35 : value >= 0.55;
      if (isDown === wasDown) continue;
      if (isDown) {
        const key = keys[action];
        if (!key) continue;
        const alreadyDown = [...controllerHeld.values()].includes(key);
        controllerHeld.set(name, key);
        if (!alreadyDown) engine._Q2Web_ControllerKey(key, 1);
      } else {
        controllerHeld.delete(name);
        if (![...controllerHeld.values()].includes(heldKey)) engine._Q2Web_ControllerKey(heldKey, 0);
      }
    }
    if (state === 'gameplay' && typeof engine._Q2Web_ControllerLook === 'function') {
      const seconds = Math.max(0, Math.min(0.05, (Number(detail.deltaMs) || 0) / 1000));
      engine._Q2Web_ControllerLook(
        (Number(detail.actions.lookX) || 0) * 720 * seconds,
        (Number(detail.actions.lookY) || 0) * 720 * seconds
      );
    }
  }

  function startDynamicQuality(ctx, ceilingName, targetFps, enabled) {
    const settings = [ceilingName, targetFps, enabled].join('/');
    if (qualitySettings === settings) return;
    qualitySettings = settings;
    engine._Q2Web_SetFrameRate?.(targetFps);
    const levels = { medium: 0, high: 1, ultra: 2 };
    const profiles = ceilingName === 'ultra' ? ['ultra', 'high', 'medium'] :
      ceilingName === 'high' ? ['high', 'medium'] : ['medium'];
    qualityController?.stop();
    delete document.documentElement.dataset.quake2MeasuredFps;
    qualityController = ctx.framework.createQualityController({
      profiles,
      targetFps,
      enabled,
      getFrameCount() {
        // Menus and loading can run at a different rate from gameplay.
        // Returning null also discards the partial window on either side.
        if (nativeState() !== 'gameplay' || typeof engine._Q2Web_PresentedFrames !== 'function') {
          delete document.documentElement.dataset.quake2MeasuredFps;
          return null;
        }
        return engine._Q2Web_PresentedFrames() >>> 0;
      },
      apply(name, detail) {
        engine?._Q2Web_ApplyQuality(levels[name]);
        globalThis.__quake2Quality = { level: levels[name], name, targetFps, reason: detail.reason };
      },
      onSample(detail) {
        document.documentElement.dataset.quake2MeasuredFps = detail.fps.toFixed(1);
      }
    });
    qualityController.setProfile?.(0);
    qualityController.start();
  }

  function startTelemetry(ctx) {
    window.clearInterval(telemetryTimer);
    telemetryTimer = window.setInterval(() => {
      if (!started || graphicsRecovery) return;
      applyViewport();
      if (typeof engine._Q2Web_AudioCallbacks === 'function') {
        document.documentElement.dataset.quake2Audio = [
          engine._Q2Web_AudioCallbacks(),
          engine._Q2Web_AudioNonzeroCallbacks()
        ].join(',');
      }
      if (typeof engine._Q2Web_ControlsMask === 'function') {
        const mask = engine._Q2Web_ControlsMask();
        document.documentElement.dataset.quake2ControlsMask = String(mask);
        document.documentElement.dataset.quake2ControlsValid = String(mask === 255);
      }
      if (typeof engine._Q2Web_RenderWidth === 'function') {
        const renderWidth = engine._Q2Web_RenderWidth();
        const renderHeight = engine._Q2Web_RenderHeight();
        document.documentElement.dataset.quake2RenderSize = `${renderWidth}x${renderHeight}`;
      }
      if (typeof engine._Q2Web_ViewWidth === 'function') {
        document.documentElement.dataset.quake2View = [
          engine._Q2Web_ViewWidth(),
          engine._Q2Web_ViewHeight(),
          engine._Q2Web_FovX100() / 100,
          engine._Q2Web_FovY100() / 100
        ].join(',');
      }
      if (typeof engine._Q2Web_NetworkState === 'function') {
        document.documentElement.dataset.quake2Network = [
          engine._Q2Web_NetworkState(),
          engine._Q2Web_NetworkPacketsSent(),
          engine._Q2Web_NetworkPacketsReceived()
        ].join(',');
      }
      if (typeof engine._Q2Web_Connected === 'function') {
        document.documentElement.dataset.quake2Connected = String(Boolean(engine._Q2Web_Connected()));
        document.documentElement.dataset.quake2Pose = [
          engine._Q2Web_OriginX100() / 100,
          engine._Q2Web_OriginY100() / 100,
          engine._Q2Web_OriginZ100() / 100,
          engine._Q2Web_YawX100() / 100
        ].join(',');
      }
      if (performance.now() - lastConfigWriteAt >= 5000) writeConfiguration(ctx, false);
      const state = nativeState();
      if (state !== reportedState) {
        synchronizeState(ctx, null, false);
        engine._Q2Web_SetInputCaptured(ctx.shell.inputCaptured() ? 1 : 0);
      }
    }, 250);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx) {
      // Emscripten's packaged SDL2 video backend targets "#canvas" for its
      // native window size, event, pointer-lock, and EGL surface calls.  The
      // framework has already retained this element by reference, so assign
      // the required selector before the modularized engine creates SDL.
      ctx.elements.canvas.id = 'canvas';
      gameVariant = String(ctx.variant || 'quake2');
      wakeClient = typeof ctx.framework.createWakeClient === 'function'
        ? ctx.framework.createWakeClient({
          statusUrl: '/status', wakeUrl: '/wake', interval: 250, timeout: 45000,
          matchesStatus,
          onStatus(status) {
            if (!status) return;
            document.documentElement.dataset.quake2ServerState = String(status.state || 'unknown');
            document.documentElement.dataset.quake2ServerPeers = String(status.peers || 0);
            document.documentElement.dataset.quake2ServerBots = String(status.bots || 0);
          }
        }) : null;
      installLaunchButtons(ctx);
      if (ctx.elements.play) musicFiles = musicPicker(ctx, gameVariant);
      const manifest = await fetch(globalThis.WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`Quake II data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.[gameVariant] || manifest.variants?.quake2 || manifest;
      ownerData = ctx.framework.createOwnerDataSet({
        namespace: policy.namespace || manifest.namespace,
        version: policy.version || manifest.version,
        // The framework verifies the manifest digest on cached and fresh files.
        files: policy.files.map(spec => ({ ...spec, mountName: spec.name }))
      });
      ctx.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      if (expansionByVariant[gameVariant]) {
        window.addEventListener?.('keydown', event => rememberQuickload(ctx, event), true);
        window.addEventListener?.('blur', () => { quickloadGesture = null; });
      }
      document.addEventListener('keyup', event => {
        if (!started || (event.key !== 'Enter' && event.key !== 'Escape')) return;
        queueMicrotask(() => synchronizeState(ctx, event, true));
      });
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape') lastEscapeAt = performance.now();
      }, true);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {
          quickloadGesture = null;
          writeConfiguration(ctx, true);
        }
      });
      window.addEventListener?.('pagehide', () => writeConfiguration(ctx, true));
    },

    async start(ctx) {
      if (failedMain) throw new Error('Reload this page to restart Quake II after a native failure.');
      if (started) return;
      void ctx.shell.resumeAudio();
      const preferences = ctx.preferences.values();
      const expansion = expansionByVariant[gameVariant] || '';
      document.documentElement.dataset.quake2Expansion = expansion || 'baseq2';
      const soloPack = launchMode === 'solo' ? expansion : '';
      const userRoot = soloPack ? ctx.persistence.root + '-solo' : ctx.persistence.root;
      const deathmatch = launchMode === 'deathmatch';
      const opening = deathmatch ? deathmatchStart(openingMaps[gameVariant]) : null;
      const managed = deathmatch || (expansion && !soloPack);
      if (managed && !wakeClient) throw new Error('This framework build does not provide managed multiplayer wake support.');
      const clientNumber = new URLSearchParams(location.search).get('client');
      const name = deathmatch && /^[1-9]\d{0,7}$/.test(clientNumber)
        ? `Browser${clientNumber}`
        : safeName(preferences.playerName);
      const profile = preferences.qualityProfile;
      const fps = Number(preferences.targetFps) || 60;
      const viewport = browserViewport();
      ctx.setLoading('Preparing Quake II…', '', 5);
      const preparedData = await ctx.dataClient.load(ownerData, {
        onProgress(detail) {
          if (detail.phase === 'checking-cache') ctx.setLoading('Preparing Quake II…');
          if (detail.phase === 'downloading') {
            const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
            ctx.setLoading('Preparing Quake II…', `${percent}%`, Math.min(55, 5 + percent / 2));
          }
          if (detail.phase === 'restored') ctx.setLoading('Preparing Quake II…');
        }
      });
      document.documentElement.dataset.wasmDataSource = preparedData.entries.every(entry => entry.cached) ? 'cache' : 'container';
      ctx.setLoading('Loading Quake II engine…', '', 60);
      const createModule = await loadEngineScript(soloPack);
      engine = await createModule({
        noInitialRun: true,
        canvas: ctx.elements.canvas,
        quake2OwnerData: preparedData,
        quake2Expansion: expansion,
        ...(soloPack ? { quake2MenuQuickload: () => resumeQuickload(ctx) } : {}),
        quake2InstallMusic: fs => mountDisc(fs, musicFiles(), expansion, message => ctx.log(message)),
        quake2WebSocketUrl: '',
        quake2PersistenceChanged(immediate) {
          ctx.persistence.markDirty();
          if (immediate) ctx.persistence.save().catch(error => ctx.log(`Quake II save flush failed: ${error.message || error}`));
        },
        print: value => { console.log('[Quake II WASM]', value); ctx.log(value); },
        printErr: value => { console.error('[Quake II WASM]', value); ctx.log(`ERROR: ${value}`); },
        setStatus: value => { if (value) ctx.setLoading('Loading Quake II engine…'); },
        onAbort(reason) {
          if (started) {
            runtimeFailure(ctx, `Quake II stopped: ${reason}`);
            return;
          }
          ctx.log(`Quake II stopped: ${reason}`);
          ctx.showRuntime('crashed');
        },
        onAssetError: error => ctx.log(error?.stack || error)
      });
      engine.quake2WebSocketUrl = '';
      try {
        await ctx.persistence.attach(engine.FS, { root: userRoot });
      } catch (error) {
        // The next Play must instantiate a fresh module after IDBFS failed.
        engine = null;
        throw error;
      }
      // Wait for the local loader and save restore before starting a server.
      let multiplayerServer = null;
      if (managed) {
        try {
          ctx.setLoading(deathmatch ? 'Waking Quake II deathmatch…' : 'Starting expansion campaign…',
            expansion
              ? `Starting the native ${expansion === 'xatrix' ? 'The Reckoning' : 'Ground Zero'} game server.`
              : 'Starting 3ZB2 with two server bots.', 96);
          const requested = {
            engine: 'quake2', variant: gameVariant, expansion,
            mode: deathmatch ? 'deathmatch' : 'campaign',
            bots: expansion ? 0 : 2,
            ...(deathmatch ? opening : { map: expansionStartMap[expansion] })
          };
          multiplayerServer = await wakeClient.ensureRunning(requested);
          if (!matchesStatus(multiplayerServer, requested)) {
            throw new Error('A different game mode is running on this server. Try joining again.');
          }
          document.documentElement.dataset.quake2Connect = String(multiplayerServer.connect || '');
          document.documentElement.dataset.quake2WsPath = String(multiplayerServer.wsPath || '');
          if (!multiplayerServer.wsPath) throw new Error('The game server did not provide a room address.');
          engine.quake2WebSocketUrl = websocketUrl(multiplayerServer.wsPath);
          engine._Q2Web_NetworkConnect?.();
        } catch (error) {
          // Only a pre-main restore exists here. Detach its autosave hooks
          // before Play can retry with another room, module or local save.
          ctx.persistence.discard?.();
          engine = null;
          if (error?.message === 'Server wake failed with HTTP 409.') {
            const action = deathmatch ? 'Join Deathmatch' : 'Join Co-op';
            throw new Error(`Another game mode is in use. Try ${action} again when the room is free.`);
          }
          throw error;
        }
      }
      try {
        const args = ['-datadir', '/data', '-userdir', userRoot,
          '+set', 'name', name, ...graphicsArguments(profile, fps, viewport)];
        if (expansion) args.push('+set', 'game', expansion);
        // The native Game menu offers difficulty selection and Load Game.
        // Never issue a newgame command before the player chooses a slot.
        if (soloPack) args.push('+menu_game');
        if (multiplayerServer) {
          args.push('+connect', String(multiplayerServer.connect || '127.0.0.1:27910'));
          ctx.log(expansion
            ? `${deathmatch ? 'Deathmatch' : 'Campaign'}: connecting to the framework-managed ${expansion} game server through the datagram relay.`
            : 'Deathmatch: connecting to the framework-managed 3ZB2 server through the datagram relay.');
        }
        engine.callMain(args);
      } catch (error) {
        if (error !== 'unwind') {
          failedMain = true;
          throw error;
        }
      }
      if (multiplayerServer && typeof engine._Q2Web_NetworkConnect === 'function') {
        engine._Q2Web_NetworkConnect();
      }
      started = true;
      if (ctx.shell.inputCaptured()) engine._Q2Web_SetInputCaptured(1);
      controllerState = nativeState();
      ctx.showRuntime();
      ctx.shell.resize();
      reportedState = nativeState();
      ctx.setEngineState(reportedState);
      startDynamicQuality(ctx, profile, fps, Boolean(preferences.dynamicQuality));
      startTelemetry(ctx);
    },

    readEngineState() { return nativeState(); },
    readCaptureIntent() { return captureIntent(); },
    contextLost(_event, ctx) {
      if (!started || (graphicsRecovery && graphicsRecovery.before === null)) return;
      if (graphicsRecovery) window.clearInterval(graphicsRecovery.timer);
      const attempt = graphicsRecovery = { before: null, ticks: 0, timer: 0 };
      menuPointerId = null;
      window.clearInterval(telemetryTimer);
      qualityController?.stop();
      delete document.documentElement.dataset.quake2MeasuredFps;
      try {
        releaseController();
        engine._Q2Web_ContextLost();
        writeConfiguration(ctx, true);
        ctx.showLoading();
        ctx.setLoading('Quake II graphics interrupted', 'Waiting for the browser to restore WebGL…', 0);
        ctx.setEngineState('paused');
        if (attempt === graphicsRecovery) {
          attempt.timer = window.setInterval(() => checkGraphicsRecovery(ctx, attempt), 100);
        }
      } catch (error) {
        runtimeFailure(ctx, `Quake II could not pause its renderer: ${error.message || error}`);
      }
    },
    contextRestored(_event, ctx) {
      if (!started || !graphicsRecovery || graphicsRecovery.before !== null) return;
      try {
        graphicsRecovery.before = engine._Q2Web_PresentedFrames();
        graphicsRecovery.ticks = 0;
        ctx.setLoading('Restarting Quake II graphics', 'Waiting for the first rendered frame…', 0);
        engine._Q2Web_ContextRestored();
      } catch (error) {
        runtimeFailure(ctx, `Quake II graphics restart failed: ${error.message || error}`);
      }
    },
    resize(detail) {
      pendingResize = renderViewport(detail.requestedWidth, detail.requestedHeight);
      applyViewport();
    },
    preferencesChanged(values, ctx) {
      if (!started || graphicsRecovery) return;
      startDynamicQuality(ctx, values.qualityProfile, Number(values.targetFps) || 60, Boolean(values.dynamicQuality));
    },
    captureLost(_detail, ctx) {
      if (!started || graphicsRecovery) return;
      engine._Q2Web_SetInputCaptured(0);
      if (performance.now() - lastEscapeAt > 750) engine._Q2Web_EnsureMenu();
      synchronizeState(ctx, null, false);
    },
    inputCaptureChanged(captured) {
      menuPointerId = null;
      if (started && !graphicsRecovery) engine._Q2Web_SetInputCaptured(captured ? 1 : 0);
    },
    pointerMove(detail) { menuPointer(detail, 0); },
    pointerButton(detail, event) {
      if (!started || graphicsRecovery || detail.button !== 0 || detail.captured) return;
      const id = event?.pointerId ?? 'mouse';
      if (detail.pressed) {
        menuPointerId = id;
        menuPointer(detail, 1);
      } else if (menuPointerId === id) {
        menuPointerId = null;
        menuPointer(detail, 2);
      }
    },
    controllerFrame(detail) { sendControllerFrame(detail); },
    controllerChanged(detail) {
      const nextIndex = Number.isInteger(detail?.activeIndex) ? detail.activeIndex : null;
      if (detail?.selection === 'disabled' || nextIndex !== controllerIndex) releaseController();
      controllerIndex = nextIndex;
    }
  });
})();
