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

  // Quake's native CD hooks request numerical tracks. Keep at most one object
  // URL alive. A blocked play request retries on a later trusted interaction.
  function quakeDisc(tracks, log, host = globalThis) {
    if (!tracks.size) return null;
    const doc = host.document;
    let audio = null, url = '', current = 0, paused = false, gain = 1, retry = false;
    function release() {
      retry = false;
      current = 0;
      if (audio) {
        audio.onerror = null;
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
        audio = null;
      }
      if (url) host.URL.revokeObjectURL(url);
      url = '';
    }
    function attempt() {
      if (!audio || paused || doc.hidden) return;
      const active = audio;
      retry = false;
      const failure = error => {
        if (active !== audio || paused || doc.hidden || error?.name === 'AbortError') return;
        if (error?.name === 'NotAllowedError') retry = true;
        else {
          log('Music track ' + current + ' could not be played by this browser.');
          release();
        }
      };
      try { active.play()?.catch(failure); }
      catch (error) { failure(error); }
    }
    function gesture(event) { if (event.isTrusted && retry) attempt(); }
    function visibility() { if (doc.hidden) audio?.pause(); else attempt(); }
    function pagehide(event) { if (event.persisted) audio?.pause(); else close(); }
    function close() {
      release();
      tracks.clear();
      doc.removeEventListener('pointerdown', gesture, true);
      doc.removeEventListener('keydown', gesture, true);
      doc.removeEventListener('visibilitychange', visibility);
      host.removeEventListener('pagehide', pagehide);
      host.removeEventListener('pageshow', visibility);
    }
    doc.addEventListener('pointerdown', gesture, true);
    doc.addEventListener('keydown', gesture, true);
    doc.addEventListener('visibilitychange', visibility);
    host.addEventListener('pagehide', pagehide);
    host.addEventListener('pageshow', visibility);
    return {
      play(track, looping) {
        if (audio && track === current && !audio.ended) {
          audio.loop = !!looping;
          paused = false;
          attempt();
          return;
        }
        release();
        if (!tracks.has(track)) return;
        current = track;
        paused = false;
        try {
          url = host.URL.createObjectURL(tracks.get(track));
          audio = new host.Audio();
          audio.loop = !!looping;
          audio.volume = gain;
          audio.onerror = () => {
            log('Music track ' + track + ' is unavailable or unsupported.');
            release();
          };
          audio.src = url;
          attempt();
        } catch {
          release();
          log('Optional local music is unavailable.');
        }
      },
      gain(value) {
        gain = Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 0;
        if (audio) audio.volume = gain;
      },
      pause() { paused = true; audio?.pause(); },
      resume() { paused = false; attempt(); },
      stop: release,
      close
    };
  }

  let musicFiles = () => new Map();
  let engine = null;
  let ownerData = null;
  let started = false;
  let failedMain = false;
  let runtimePromise = null;
  let stateTimer = 0;
  let fpsController = null;
  let qualitySettings = null;
  let resolutionScale = 1;
  let lastEscapeAt = 0;
  let lastConfigWriteAt = 0;
  let controllerIndex = null;
  let controllerState = 'menu';
  let profile = 'original';
  let pendingResize = null;
  let launchMode = 'single';
  let deathmatchButton = null;
  let wakeClient = null;
  const dispatchedMenuKeys = new Set();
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
    nativeKey.mouse2, nativeKey.mouse1, nativeKey.tab, nativeKey.escape, nativeKey.shift, 102
  ]);
  const controllerMenuKeys = Object.freeze([
    nativeKey.up, nativeKey.down, nativeKey.left, nativeKey.right, nativeKey.enter, nativeKey.escape,
    0, 0, 0, 0, 0, 0, 0, nativeKey.escape, 0, 0
  ]);

  function websocketUrl(pathname) {
    const url = new URL(globalThis.WasmGameFramework.publicUrl(String(pathname || '/ws/quake')), location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return url.href;
  }

  const openingMaps = ['dm2', 'dm3', 'dm4', 'dm5', 'dm6', 'dm1'];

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
    if (!form || !play || deathmatchButton) return;
    play.textContent = 'New Game';
    installMapChoice(play, openingMaps);
    play.addEventListener('click', () => { launchMode = 'single'; });
    const deathmatch = document.createElement('button');
    deathmatch.id = 'join-deathmatch';
    deathmatch.type = 'button';
    deathmatch.textContent = 'Join Deathmatch';
    deathmatch.hidden = play.hidden;
    deathmatch.disabled = play.disabled;
    deathmatch.addEventListener('click', () => {
      if (deathmatch.disabled || started) return;
      launchMode = 'deathmatch';
      form.requestSubmit(play);
    });
    play.insertAdjacentElement('afterend', deathmatch);
    const mirror = () => {
      deathmatch.hidden = play.hidden;
      deathmatch.disabled = play.disabled || started;
    };
    if (typeof MutationObserver === 'function') {
      new MutationObserver(mirror).observe(play, {
        attributes: true, attributeFilter: ['disabled', 'hidden']
      });
    }
    deathmatchButton = deathmatch;
  }

  function nativeState() {
    if (failedMain) return 'crashed';
    if (!started || typeof engine?._Q1_BrowserRuntimeState !== 'function') return 'menu';
    return ['menu', 'gameplay', 'paused', 'debrief', 'loading'][engine._Q1_BrowserRuntimeState()] || 'menu';
  }

  function captureIntent() {
    return Boolean(started && typeof engine?._Q1_BrowserCaptureIntent === 'function' &&
      engine._Q1_BrowserCaptureIntent());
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

  function safeName(value) {
    // WinQuake's command line parser treats a hyphen as a new option.
    return String(value || '').replace(/-/g, '_').replace(/[^A-Za-z0-9 _]/g, '').trim().slice(0, 15) || 'Ranger';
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
        noInitialRun: true,
        quakeEngineStarted: false,
        quakePersistenceChanged(immediate) {
          ctx.persistence.markDirty();
          if (immediate) ctx.persistence.save().catch(error => ctx.log(`Quake save flush failed: ${error.message || error}`));
        },
        print: (...args) => ctx.log(`[Quake] ${args.join(' ')}`),
        printErr: (...args) => ctx.log(`[Quake] ${args.join(' ')}`),
        onAbort: reason => {
          engine?.quakeDisc?.close();
          failedMain = started;
          if (started) {
            started = false;
            window.clearInterval(stateTimer);
            fpsController?.stop();
            delete document.documentElement.dataset.quakeMeasuredFps;
          }
          ctx.log(`Quake stopped: ${reason}`);
          ctx.setEngineState('crashed', { message: `Quake stopped: ${reason}` });
          reject(new Error(`Quake stopped: ${reason}`));
        },
        setStatus: message => {
          if (message) ctx.setLoading('Loading Quake engine…');
        },
        monitorRunDependencies: remaining => {
          if (remaining) ctx.setLoading('Loading Quake engine…', `${remaining} dependencies remaining`);
        },
        onRuntimeInitialized: () => resolve(engine)
      };
      loadScript('/quake1.js').catch(reject);
    });
    try { return await runtimePromise; }
    catch (error) {
      runtimePromise = null;
      engine = null;
      throw error;
    }
  }

  function releaseController(changingState = false) {
    if (!changingState) controllerBlocked.clear();
    else {
      // A held Start/B button must not immediately close the menu it opened.
      for (const action of controllerHeld.keys()) controllerBlocked.add(action);
    }
    controllerHeld.clear();
    if (started && typeof engine?._Q1_BrowserControllerReleaseAll === 'function') {
      engine._Q1_BrowserControllerReleaseAll();
    }
  }

  function writeConfiguration(ctx, flush) {
    if (!started || typeof engine?._Q1_BrowserWriteConfiguration !== 'function') return;
    engine._Q1_BrowserWriteConfiguration();
    lastConfigWriteAt = performance.now();
    if (flush) ctx.persistence.save().catch(error => ctx.log(`Quake config flush failed: ${error.message || error}`));
  }

  function resumeEngineAudio(ctx) {
    void ctx.shell.resumeAudio();
    if (started && typeof engine?._SNDDMA_BrowserResumeAudio === 'function') {
      engine._SNDDMA_BrowserResumeAudio();
    }
  }

  function resizeFramebuffer(detail) {
    if (detail) {
      const { requestedWidth: width, requestedHeight: height } = detail;
      if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return;
      pendingResize = detail;
    }
    if (!started || !pendingResize || typeof engine?._Q1_BrowserResize !== 'function') return;
    if (profile === 'original') {
      engine._Q1_BrowserResize(640, 480);
      return;
    }
    const { requestedWidth: w, requestedHeight: h } = pendingResize;
    // WinQuake caps at MAXWIDTH x MAXHEIGHT. Fit first, or all three
    // quality levels collapse to the same framebuffer on a 4K display.
    const ceiling = Math.min(1, 1280 / w, 1024 / h);
    const factor = Math.max(320 / w, 200 / h, ceiling * resolutionScale);
    const even = value => Math.round(value / 2) * 2;
    engine._Q1_BrowserResize(Math.min(1280, even(w * factor)), Math.min(1024, even(h * factor)));
  }

  function applyProfile(ctx, values) {
    profile = values?.qualityProfile === 'modernized' ? 'modernized' : 'original';
    resolutionScale = 1;
    if (ctx.elements.dynamicRow) {
      ctx.elements.dynamicRow.hidden = profile !== 'modernized' || ctx.config.dynamicQuality !== true;
    }
    if (started) engine._Q1_BrowserSetProfile?.(profile === 'modernized' ? 1 : 0);
    const detail = ctx.shell.setDisplay?.({
      displayMode: profile === 'modernized' ? 'dynamic' : '4:3',
      pixelated: profile !== 'modernized'
    });
    resizeFramebuffer(detail || ctx.shell.resize?.());
  }

  function applyFrameRate(ctx, values) {
    const targetFps = Number(values?.targetFps) === 30 ? 30 : 60;
    const enabled = profile === 'modernized' && ctx.config.dynamicQuality === true && values?.dynamicQuality === true;
    const settings = [profile, targetFps, enabled].join('/');
    if (qualitySettings === settings) return;
    qualitySettings = settings;
    fpsController?.stop();
    delete document.documentElement.dataset.quakeMeasuredFps;
    engine._Q1_BrowserSetFrameRate?.(targetFps);
    // These steps affect the native buffer only. Keep the chosen aspect
    // policy and the original unscaled viewport for the next resize.
    const scales = { full: 1, balanced: 0.75, half: 0.5 };
    resolutionScale = 1;
    resizeFramebuffer();
    fpsController = ctx.framework.createQualityController({
      profiles: enabled ? Object.keys(scales) : ['full'], targetFps, enabled,
      apply(level) {
        if (!started || resolutionScale === scales[level]) return;
        resolutionScale = scales[level];
        resizeFramebuffer();
      },
      getFrameCount() {
        if (nativeState() !== 'gameplay' || typeof engine._Q1_BrowserPresentedFrames !== 'function') {
          delete document.documentElement.dataset.quakeMeasuredFps;
          return null;
        }
        return engine._Q1_BrowserPresentedFrames() >>> 0;
      },
      onSample({ fps }) {
        document.documentElement.dataset.quakeMeasuredFps = fps.toFixed(1);
      }
    });
    fpsController.start();
  }

  function dispatchTrustedMenuKey(ctx, event) {
    if (!started || event.repeat || (event.key !== 'Enter' && event.key !== 'Escape') ||
        typeof engine?._Q1_BrowserDispatchMenuKey !== 'function') return false;
    const code = event.code || event.key;
    if (!engine._Q1_BrowserDispatchMenuKey(event.key === 'Enter' ? 13 : 27)) return false;
    dispatchedMenuKeys.add(code);
    event.preventDefault?.();
    event.stopImmediatePropagation?.();
    resumeEngineAudio(ctx);
    synchronizeState(ctx, event, true);
    return true;
  }

  function sendControllerFrame(detail) {
    if (!started || !detail?.actions || typeof engine?._Q1_BrowserControllerKey !== 'function') return;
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
        if (!alreadyDown) engine._Q1_BrowserControllerKey(key, 1);
      } else {
        controllerHeld.delete(name);
        if (![...controllerHeld.values()].includes(heldKey)) engine._Q1_BrowserControllerKey(heldKey, 0);
      }
    }
    if (state === 'gameplay' && typeof engine._Q1_BrowserControllerLook === 'function') {
      const seconds = Math.max(0, Math.min(0.05, (Number(detail.deltaMs) || 0) / 1000));
      engine._Q1_BrowserControllerLook(
        (Number(detail.actions.lookX) || 0) * 720 * seconds,
        (Number(detail.actions.lookY) || 0) * 720 * seconds
      );
    }
  }

  function startTelemetry(ctx) {
    window.clearInterval(stateTimer);
    stateTimer = window.setInterval(() => {
      const state = nativeState();
      if (state !== ctx.shell.engineState()) ctx.setEngineState(state);
      if (typeof engine?._SNDDMA_BrowserCallbacks === 'function') {
        document.documentElement.dataset.quakeAudio = [
          engine._SNDDMA_BrowserCallbacks(),
          engine._SNDDMA_BrowserNonzeroCallbacks()
        ].join(',');
        if (typeof engine._SNDDMA_BrowserAudioState === 'function') {
          document.documentElement.dataset.quakeAudioState = String(engine._SNDDMA_BrowserAudioState());
        }
      }
      if (typeof engine?._Q1_BrowserControlsValid === 'function') {
        document.documentElement.dataset.quakeControlsValid = String(Boolean(engine._Q1_BrowserControlsValid()));
        document.documentElement.dataset.quakeControlsMask = String(engine._Q1_BrowserControlsMask());
        if (typeof engine._Q1_BrowserSensitivityX100 === 'function') {
          document.documentElement.dataset.quakeSensitivity = String(engine._Q1_BrowserSensitivityX100() / 100);
        }
      }
      if (typeof engine?._Q1_BrowserRenderWidth === 'function') {
        document.documentElement.dataset.quakeRender = [
          engine._Q1_BrowserRenderWidth(), engine._Q1_BrowserRenderHeight()
        ].join('x');
        document.documentElement.dataset.quakeProfile =
          engine._Q1_BrowserModernized?.() ? 'modernized' : 'original';
        if (typeof engine._Q1_BrowserPixelAspectX1000 === 'function') {
          document.documentElement.dataset.quakePixelAspect =
            String(engine._Q1_BrowserPixelAspectX1000() / 1000);
        }
      }
      if (typeof engine?._Q1_BrowserDemoPlayback === 'function') {
        document.documentElement.dataset.quakeDemoPlayback =
          String(Boolean(engine._Q1_BrowserDemoPlayback()));
      }
      if (typeof engine?._Q1_BrowserMenuActive === 'function') {
        document.documentElement.dataset.quakeMenuActive =
          String(Boolean(engine._Q1_BrowserMenuActive()));
      }
      if (typeof engine?._Q1Web_NetworkState === 'function') {
        document.documentElement.dataset.quakeNetwork = [
          engine._Q1Web_NetworkState(),
          engine._Q1Web_NetworkPacketsSent(),
          engine._Q1Web_NetworkPacketsReceived()
        ].join(',');
      }
      if (typeof engine?._Q1_BrowserConnected === 'function') {
        document.documentElement.dataset.quakeConnected =
          String(Boolean(engine._Q1_BrowserConnected()));
        document.documentElement.dataset.quakePose = [
          engine._Q1_BrowserOriginX100() / 100,
          engine._Q1_BrowserOriginY100() / 100,
          engine._Q1_BrowserOriginZ100() / 100,
          engine._Q1_BrowserYawX100() / 100
        ].join(',');
      }
      if (performance.now() - lastConfigWriteAt >= 5000) writeConfiguration(ctx, false);
    }, 250);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx) {
      // Emscripten's packaged SDL2 video backend targets "#canvas" for its
      // native window size, event, and pointer-lock calls.  The framework has
      // already retained this element by reference, so give the same canvas
      // the selector SDL requires before SDL_Init creates the native window.
      ctx.elements.canvas.id = 'canvas';
      wakeClient = typeof ctx.framework.createWakeClient === 'function'
        ? ctx.framework.createWakeClient({
          statusUrl: '/status', wakeUrl: '/wake', interval: 250, timeout: 45000,
          matchesStatus: status => status.engine === 'quake' && !status.admissionWake,
          onStatus(status) {
            if (launchMode !== 'deathmatch' || !status) return;
            document.documentElement.dataset.quakeServerState = String(status.state || 'unknown');
            document.documentElement.dataset.quakeServerPeers = String(status.peers || 0);
            document.documentElement.dataset.quakeServerBots = String(status.bots || 0);
          }
        }) : null;
      installLaunchButtons(ctx);
      if (ctx.elements.play) musicFiles = musicPicker(ctx, 'quake');
      const manifest = await fetch(globalThis.WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`Quake data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = manifest.variants?.quake || manifest;
      ownerData = ctx.framework.createOwnerDataSet({
        namespace: policy.namespace || manifest.namespace,
        version: policy.version || manifest.version,
        // The framework verifies the manifest digest on cached and fresh files.
        files: policy.files.map(spec => ({ ...spec, mountName: spec.name }))
      });
      ctx.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape') lastEscapeAt = performance.now();
        dispatchTrustedMenuKey(ctx, event);
      }, true);
      document.addEventListener('keyup', event => {
        const code = event.code || event.key;
        if (!dispatchedMenuKeys.delete(code)) return;
        event.preventDefault?.();
        event.stopImmediatePropagation?.();
      }, true);
      ctx.elements.canvas.addEventListener('pointerdown', () => resumeEngineAudio(ctx), { passive: true });
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') writeConfiguration(ctx, true);
      });
      window.addEventListener?.('pagehide', () => writeConfiguration(ctx, true));
      applyProfile(ctx, ctx.preferences?.values());
    },

    async start(ctx) {
      if (failedMain) throw new Error('Reload this page to restart Quake after a native failure.');
      if (started) return;
      void ctx.shell.resumeAudio();
      const deathmatch = launchMode === 'deathmatch';
      const opening = deathmatch ? deathmatchStart(openingMaps) : null;
      if (deathmatch && !wakeClient) throw new Error('This framework build does not provide managed multiplayer wake support.');
      ctx.setLoading('Preparing Quake…', '', 5);
      const data = await ctx.dataClient.load(ownerData, {
        onProgress(detail) {
          if (detail.phase === 'checking-cache') ctx.setLoading('Preparing Quake…');
          if (detail.phase === 'downloading') {
            const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
            ctx.setLoading('Preparing Quake…', `${percent}%`, Math.min(55, 5 + percent / 2));
          }
          if (detail.phase === 'restored') ctx.setLoading('Preparing Quake…');
        }
      });
      document.documentElement.dataset.wasmDataSource = data.entries.every(entry => entry.cached) ? 'cache' : 'container';
      ctx.setLoading('Loading Quake engine…', '', 60);
      await loadEngine(ctx);
      engine.quakeWebSocketUrl = '';
      ctx.setLoading('Preparing Quake…', '', 75);
      await ctx.framework.mountOwnerFiles(engine, data, {
        root: '/id1',
        mode: 'memfs',
        onProgress(detail) {
          if (detail.phase === 'mounting' && detail.total) {
            ctx.setLoading('Preparing Quake…', `${Math.floor(detail.copied * 100 / detail.total)}%`, 75 + detail.copied * 20 / detail.total);
          }
        }
      });
      await ctx.persistence.attach(engine.FS, { root: ctx.persistence.root });
      // Wait for the local loader and save restore before starting a server.
      let multiplayerServer = null;
      if (deathmatch) {
        try {
          ctx.setLoading('Waking Quake deathmatch…', 'Starting FrikBotNex with two server bots.', 96);
          multiplayerServer = await wakeClient.ensureRunning({
            engine: 'quake', variant: 'quake', bots: 2, ...opening
          });
          if (multiplayerServer.engine !== 'quake') throw new Error('A different game is running on this server. Try joining again.');
          if (!multiplayerServer.wsPath) throw new Error('The game server did not provide a room address.');
          engine.quakeWebSocketUrl = websocketUrl(multiplayerServer.wsPath);
        } catch (error) {
          // Only a pre-main restore exists here. Detach its autosave hooks
          // before Play can retry with another room, module or local save.
          ctx.persistence.discard?.();
          if (error?.message === 'Server wake failed with HTTP 409.') {
            throw new Error('Another game mode is in use. Try Join Deathmatch again when the room is free.');
          }
          throw error;
        }
      }
      started = true;
      engine.quakeEngineStarted = true;
      controllerState = nativeState();
      const clientNumber = new URLSearchParams(location.search).get('client');
      const name = deathmatch && /^[1-9]\d{0,7}$/.test(clientNumber)
        ? `Browser${clientNumber}`
        : safeName(ctx.preferences?.values().playerName);
      ctx.setLoading('Starting Quake…', '', 98);
      const args = ['-userdir', ctx.persistence.root, '+name', name];
      if (profile === 'modernized') args.push('-modernized');
      if (multiplayerServer) {
        args.push('+connect', String(multiplayerServer.connect || '127.0.0.1:26000'));
        ctx.log('Deathmatch: connecting to the framework-managed FrikBotNex server through the datagram relay.');
      }
      engine.quakeDisc = quakeDisc(musicFiles(), message => ctx.log(message));
      try { engine.callMain(args); }
      catch (error) {
        if (error !== 'unwind') {
          engine?.quakeDisc?.close();
          failedMain = true;
          started = false;
          throw error;
        }
      }
      if (ctx.shell.inputCaptured()) engine._Q1_BrowserSetInputCaptured?.(1);
      applyFrameRate(ctx, ctx.preferences?.values());
      resumeEngineAudio(ctx);
      ctx.showRuntime(nativeState());
      startTelemetry(ctx);
    },

    readEngineState() { return nativeState(); },
    readCaptureIntent() { return captureIntent(); },
    resize(detail) { resizeFramebuffer(detail); },
    captureLost(_detail, ctx) {
      if (started) engine._Q1_BrowserSetInputCaptured?.(0);
      if (started && performance.now() - lastEscapeAt > 750 &&
          typeof engine?._Q1_BrowserOpenMenu === 'function') engine._Q1_BrowserOpenMenu();
      synchronizeState(ctx, null, false);
    },
    inputCaptureChanged(captured) {
      if (started && typeof engine?._Q1_BrowserSetInputCaptured === 'function') {
        engine._Q1_BrowserSetInputCaptured(captured ? 1 : 0);
      }
    },
    controllerFrame(detail) { sendControllerFrame(detail); },
    controllerChanged(detail) {
      const nextIndex = Number.isInteger(detail?.activeIndex) ? detail.activeIndex : null;
      if (detail?.selection === 'disabled' || nextIndex !== controllerIndex) releaseController();
      controllerIndex = nextIndex;
    },
    preferencesChanged(values, ctx) {
      if (!started || values.qualityProfile !== profile) applyProfile(ctx, values);
      if (started) applyFrameRate(ctx, values);
    }
  });
})();
