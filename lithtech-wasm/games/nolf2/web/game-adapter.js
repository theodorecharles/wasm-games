/* global WasmGameFramework, createNolf2Engine */
'use strict';

(() => {
  const asset = name => typeof WasmGameFramework.publicUrl === 'function'
    ? WasmGameFramework.publicUrl('/' + name) : new URL(name, document.baseURI).href;
  const nativeStates = [
    'loading', 'gameplay', 'loading', 'loading', 'menu', 'menu',
    'paused', 'menu', 'paused', 'debrief', 'loading'
  ];
  const archiveNames = {game:'GAME.REZ', game2:'GAME2.REZ', gamedll:'GAMEDLL.REZ', sound:'SOUND.REZ', engine:'Engine.REZ'};
  let engine, context;
  let ended = false;
  let quitSaved = false;
  let qualityProfile, pendingQuality, frameTarget;
  let failed = false;
  let running = false;
  let session = 0;
  let lastPadState = '';
  let lastButtons = 0;
  let heldAcrossState = 0;

  // The bit order matches the command table in port/engine/sdl_input.cpp.
  // Y activates, Back opens the mission log, and the right stick click
  // toggles the flashlight. Menu navigation uses native VK key edges.
  const actions = ['forward', 'backward', 'left', 'right', 'jump', 'crouch',
    'reload', 'weapon', 'previousWeapon', 'nextWeapon', 'altAttack', 'attack',
    'scoreboard', 'sprint', 'melee', 'menu'];

  function releasePad() {
    if (running && !failed && lastPadState) {
      engine._nolf2_browser_controller_reset();
      engine._nolf2_browser_menu_keys(0);
    }
    lastPadState = '';
    lastButtons = heldAcrossState = 0;
  }

  function controllerFrame(detail) {
    if (!running || failed || !detail.actions) return;
    const state = nativeState();
    const buttons = actions.reduce((mask, key, i) =>
      detail.actions[key] > 0.25 ? mask | (1 << i) : mask, 0);
    // Suppress cross-screen repeats, e.g. pressing A to confirm cannot
    // immediately jump or accept another screen when a save finishes loading.
    // The title splash and the first menu are both uncaptured UI. A button
    // held while skipping the splash must be released before it can select.
    const padState = state === 'menu' && engine._nolf2_browser_state() === 4 ? 'splash' : state;
    if (lastPadState !== padState) {
      if (lastPadState === 'gameplay') engine._nolf2_browser_controller_reset();
      heldAcrossState = lastButtons;
    }
    heldAcrossState &= buttons;
    lastPadState = padState;
    lastButtons = buttons;
    const down = buttons & ~heldAcrossState;
    const play = state === 'gameplay';
    const ui = ['menu', 'paused', 'debrief'].includes(state);
    const scale = Math.min(50, Math.max(0, detail.deltaMs || 0)) * 0.65;
    engine._nolf2_browser_controller(play ? down & 0x7fff : 0,
      play ? (detail.actions.lookX || 0) * scale : 0,
      play ? (detail.actions.lookY || 0) * scale : 0);
    // Arrow bits 0-3 and A / B already line up with Enter / Escape.
    const escape = (play || ui) && (down & (1 << 15)) ? 32 : 0;
    engine._nolf2_browser_menu_keys((ui ? down & 63 : 0) | escape);
  }

  function nativeState() {
    if (failed) return 'crashed';
    if (ended) return 'launcher';
    if (!engine) return 'loading';
    const state = engine._nolf2_browser_state();
    if (state === 7 && engine._nolf2_browser_capture_intent()) return 'loading';
    return nativeStates[state] || 'loading';
  }

  function loadEngine() {
    if (typeof createNolf2Engine === 'function') return Promise.resolve();
    return new Promise((resolve,reject) => {
      const script = document.createElement('script');
      script.src = asset('nolf2_engine.js');
      script.onload = resolve;
      script.onerror = () => reject(new Error('The NOLF2 engine could not be loaded.'));
      document.head.appendChild(script);
    });
  }

  // SDL 2.32 exposes its stereo mixer through this per-device event handler.
  // An overdue ScriptProcessor can play either of its old buffers again.
  // Feed the same handler fresh one-shot buffers on the existing context.
  let playback;
  function stopPlayback() {
    playback?.close();
    playback = undefined;
  }

  function updatePlayback() {
    const sdl = engine.SDL2;
    const audio = sdl?.audio;
    const ac = sdl?.audioContext;
    const node = audio?.scriptProcessorNode;
    if (playback?.live()) {
      playback.fill();
      return;
    }
    stopPlayback();
    if (node?.bufferSize !== 1024 || typeof node.onaudioprocess !== 'function' ||
        !ac || !['running','suspended','interrupted'].includes(ac.state) || !ac.createGain || !ac.createBufferSource ||
        !ac.createBuffer || !Number.isFinite(ac.sampleRate) || ac.sampleRate < 8000 || ac.sampleRate > 192000) return;

    const owner = engine, id = session;
    const mix = node.onaudioprocess;
    const bus = ac.createGain();
    const sources = new Map();
    const rate = ac.sampleRate;
    const frames = node.bufferSize;
    const target = Math.ceil(rate * 0.080);
    const limit = Math.ceil(target / frames);
    const fade = Math.min(384,Math.ceil(rate * 0.003));
    let closed = false, timer, end = 0;

    function live() {
      return !closed && running && !failed && !ended && id === session && engine === owner &&
        owner.SDL2 === sdl && sdl.audio === audio && sdl.audioContext === ac &&
        ac.state !== 'closed' && audio.scriptProcessorNode === node && node.onaudioprocess === null;
    }

    function close() {
      if (closed) return;
      closed = true;
      clearInterval(timer);
      if (audio.silenceTimer !== undefined) {
        clearInterval(audio.silenceTimer);
        audio.silenceTimer = audio.silenceBuffer = undefined;
      }
      for (const source of sources.keys()) {
        source.onended = null;
        try { source.stop(); } catch (_) {}
        source.disconnect();
      }
      sources.clear();
      bus.disconnect();
    }

    function fill() {
      if (!live()) { close(); return; }
      // Leave SDL's startup activation / discard timer in charge until running.
      if (ac.state !== 'running') return;
      const clock = Math.round(ac.currentTime * rate);
      // A throttled event queue can deliver onended late.
      for (const [source,until] of sources) {
        if (until > clock - frames) break;
        source.onended = null;
        source.disconnect();
        sources.delete(source);
      }
      const deadline = clock + target;
      for (let i = 0; i < limit && end < deadline; ++i) {
        const block = ac.createBuffer(2,frames,rate);
        mix.call(node,{outputBuffer:block});
        if (!live()) { close(); return; }
        const now = Math.round(ac.currentTime * rate);
        const source = ac.createBufferSource();
        source.buffer = block;
        source.connect(bus);
        source.onended = () => { sources.delete(source); source.disconnect(); };
        // A synchronous level load may outlast the queue. Fade out once
        // when it drains and start fresh, without replay or catch-up.
        const gain = bus.gain;
        if (end <= now + fade + 128) {
          end = Math.max(end, now + 256);
          gain.setValueAtTime(0,end / rate);
          gain.linearRampToValueAtTime(1,(end + fade) / rate);
        } else {
          gain.cancelScheduledValues((end - fade) / rate);
        }
        sources.set(source,end + frames);
        source.start(end / rate);
        end += frames;
        gain.setValueAtTime(1,(end - fade) / rate);
        gain.linearRampToValueAtTime(0,end / rate);
      }
    }

    bus.connect(ac.destination);
    node.onaudioprocess = null;
    node.disconnect();
    playback = {live,fill,close};
    timer = setInterval(guarded(fill), 10);
    context.log('SDL stereo one-shot queue enabled at ' + rate + ' Hz.');
    fill();
  }

  function fail(reason) {
    if (failed || ended) return;
    try { releasePad(); } catch (_) { /* An aborted WASM instance may reject calls. */ }
    failed = true;
    stopPlayback();
    ++session;
    if (running) {
      try { engine._nolf2_browser_halt(); } catch (_) {}
    }
    running = false;
    const message = String(reason?.message || reason || 'LithTech stopped unexpectedly.').slice(0,320);
    context.log(message);
    context.setEngineState('crashed',{message});
  }

  function guarded(callback) {
    return (...args) => {
      if (failed || ended) return;
      try { return callback(...args); } catch (error) { fail(error); }
    };
  }

  // A level transition may release a lock acquired on a loading screen.
  // Retry in the next trusted movement gesture. The framework owns the
  // request, including pending and denied requests and pointer-lock loss.
  function captureMovement(event) {
    if (!running || !event.isTrusted || event.repeat || event.isComposing || event.defaultPrevented ||
        event.ctrlKey || event.altKey || event.metaKey || event.target?.isContentEditable ||
        !['KeyW','KeyA','KeyS','KeyD','ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Space'].includes(event.code)) return;
    const {canvas, runtime} = context.elements;
    const doc = canvas.ownerDocument;
    if (!doc) return;
    const targets = [canvas, runtime, doc.body, doc.documentElement];
    if (!canvas.isConnected || canvas.hidden || runtime?.hidden || doc.hidden ||
        doc.hasFocus?.() === false || doc.pointerLockElement ||
        !targets.includes(event.target) || doc.activeElement?.isContentEditable ||
        (doc.activeElement && !targets.includes(doc.activeElement))) return;
    const shell = context.shell;
    if (typeof shell?.requestInputCapture !== 'function' ||
        !['loading','gameplay'].includes(shell.engineState?.()) || nativeState() !== 'gameplay' ||
        !engine._nolf2_browser_capture_intent()) return;
    shell.requestInputCapture(event);
  }

  function preferencesChanged(values) {
    if (!running) return;
    // BrowserPacer.set restarts the deadline. Preserve it when the shell
    // reports unrelated changes to controller, display or profile settings.
    const requested = Number(values?.targetFps);
    const target = requested === 30 || requested === 120 ? requested : 60;
    if (frameTarget !== target) {
      engine._nolf2_browser_fps(target);
      frameTarget = target;
    }
    if (qualityProfile === values?.qualityProfile) return;
    qualityProfile = values?.qualityProfile;
    pendingQuality = ['low','medium','high','hd','fullhd'].indexOf(qualityProfile);
  }

  // The SDL instance cannot be restarted in place. Finish all pending writes
  // before offering a reload, including when quit follows F6 immediately.
  async function finishQuit(ctx) {
    const play = ctx.elements.play;
    ctx.showLauncher();
    play.disabled = true;
    ctx.setStatus('Saving progress and settings…', false);
    try {
      await ctx.persistence.save();
      ctx.persistence.discard();
      quitSaved = true;
      ctx.setStatus('Game closed. Restart to reload the game.', false);
      play.textContent = 'Restart game';
    } catch (error) {
      ctx.log(String(error?.message || error).slice(0,320));
      ctx.setStatus('Changes could not be saved. Check browser storage and retry before closing this tab.', true);
      play.textContent = 'Retry save and restart';
    } finally {
      play.disabled = false;
    }
  }

  async function start(ctx) {
    if (ended) {
      if (!quitSaved) await finishQuit(ctx);
      if (quitSaved) location.reload();
      return;
    }
    stopPlayback();
    context = ctx;
    qualityProfile = undefined;
    pendingQuality = -1;
    frameTarget = undefined;
    const current = ++session;
    releasePad();
    engine = null;
    failed = running = false;
    ctx.showLoading();
    ctx.setLoading('Checking the retail archives…','',15);
    try {
      const [runtime, data, object] = await Promise.all([
        import(asset('lith-browser.mjs')),
        ctx.dataClient.status(),
        fetch(asset('libobject.so')).then(response => {
          if (!response.ok) throw new Error('NOLF2 ObjectDLL is unavailable.');
          return response.arrayBuffer();
        }),
        loadEngine()
      ]);
      if (!data.ready || data.files.length !== 5 || new Set(data.files.map(file => file.key)).size !== 5 ||
          data.files.some(file => !file.valid || !Object.hasOwn(archiveNames, file.key)))
        throw new Error('Install all five retail NOLF2 archives to play.');
      ctx.setLoading('Starting LithTech…','',75);
      ctx.elements.canvas.id = 'canvas';
      engine = await createNolf2Engine({
        canvas: ctx.elements.canvas, noInitialRun: true,
        locateFile: name => asset(name), print: ctx.log, printErr: ctx.log,
        onAbort: reason => { if (session === current) fail(reason); }
      });
      for (const symbol of ['controller','controller_reset','menu_keys','stop_code','state','pause','capture_intent',
                            'quality','fps','menu_click','halt']) {
        if (typeof engine['_nolf2_browser_'+symbol] !== 'function')
          throw new Error('The NOLF2 engine and adapter versions differ. Refresh the game to load the current build.');
      }
      await runtime.mountArchives({module:engine,ctx,files:data.files,status:data,archiveNames,asset,
        host:globalThis,limit:128,onReadError:error => { if (session === current) fail(error); }});
      engine.FS.writeFile('/game/libobject.so',new Uint8Array(object));
      await runtime.attachLegacySaves(ctx,engine);
      if (current !== session) return;
      ctx.showRuntime('loading');
      ctx.elements.canvas.focus();
      const exitCode = engine.callMain([]);
      if (exitCode) throw new Error('LithTech startup exited with code '+exitCode);
      if (current !== session) return;
      running = true;
      preferencesChanged(ctx.preferences?.values?.());
      let previous, displayMode;
      const reflectState = guarded(() => {
        if (current !== session) return;
        const stop = engine._nolf2_browser_stop_code();
        if (stop === -1) {
          releasePad();
          running = false;
          ended = true;
          stopPlayback();
          return finishQuit(ctx);
        }
        if (stop) return fail('LithTech stopped ('+stop+'). Reload to resume from your last save.');
        updatePlayback();
        if (pendingQuality >= 0 && engine._nolf2_browser_quality(pendingQuality)) pendingQuality = -1;
        // Follow the real SDL backbuffer, including a native Display change
        // or a restored profile. Never stretch a 4:3 mode into widescreen.
        const {width, height} = ctx.elements.canvas;
        const mode = width > 0 && width * 9 === height * 16 ? '16:9' : '4:3';
        if (displayMode !== mode) {
          ctx.shell?.setDisplayMode?.(mode);
          displayMode = mode;
        }
        const state = nativeState();
        if (state !== previous) { ctx.setEngineState(state); previous = state; }
        if (current === session) requestAnimationFrame(reflectState);
      });
      reflectState();
    } catch (error) {
      if (current === session) fail(error);
      throw error;
    }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    init(ctx) {
      context = ctx;
      window.addEventListener('blur',guarded(releasePad));
      window.addEventListener('keydown',guarded(captureMovement),true);
    },
    start,
    readEngineState: nativeState,
    readCaptureIntent: () => running && Boolean(engine._nolf2_browser_capture_intent()),
    pointerButton: guarded((detail,event) => {
      if (!running || !event?.isTrusted || detail.button !== 0 || detail.inside === false ||
          !['menu','paused','debrief'].includes(nativeState())) return;
      engine._nolf2_browser_menu_click(detail.pressed ? 1 : 0, Math.round(detail.x), Math.round(detail.y));
    }),
    pointerMove() {}, // SDL handles movement and all captured gameplay buttons.
    controllerFrame: guarded(controllerFrame),
    controllerChanged: guarded(detail => {
      if (detail.activeIndex == null || detail.selection === 'disabled') releasePad();
    }),
    preferencesChanged: guarded(preferencesChanged),
    contextLost(event) {
      event.preventDefault();
      if (engine) fail('The graphics context was lost. Reload to restore the renderer.');
    },
    contextRestored() {}, // The old WebGL resources are invalid. Require explicit reload.
    captureLost: guarded(() => {
      if (nativeState() === 'gameplay') {
        engine._nolf2_browser_controller_reset();
        engine._nolf2_browser_pause();
      }
    })
  });
})();
