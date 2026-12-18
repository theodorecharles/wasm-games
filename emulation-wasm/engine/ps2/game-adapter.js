// Play! development adapter. Only stage-preview.mjs installs it, in a PS2-only site.
(() => {
  'use strict';

  const keys = new Map();
  const heldAcrossRelease = new Set();
  const axes = ['left.x', 'left.y', 'right.x', 'right.y'];
  const buttons = ['up', 'down', 'left', 'right', 'cross', 'circle', 'square', 'triangle',
    'l1', 'r1', 'l2', 'r2', 'select', 'start', 'l3', 'r3'];
  const sources = new Set();
  let state = 'launcher';
  let pad = new Map();
  let context, profile, disc, module, audio;
  let playAt = 0;
  let restoreLead = false;
  // Counts are in input stereo frames. Keep scheduled silence distinct
  // from a scheduling hole, and measure the VM and browser independently.
  const sound = {
    scheduledFrames: 0, skippedFrames: 0, startsAfterLoad: 0,
    gaps: 0, totalGapMs: 0, maxGapMs: 0
  };
  function audioStats() {
    return { ...sound, nativeDroppedFrames: module?._Ps2AudioDrops?.() ?? null,
      queuedMs: Math.max(0, (playAt - (audio?.currentTime || 0)) * 1000) };
  }
  // The GS mailbox and VM audio queue belong to the browser thread.
  // One nonblocking drain per paint starves the VM on slower displays.
  const servicePeriod = 1000 / 120;
  let serviceTimer, deadline = 0, generation = 0;
  let pending;
  let manuallyPaused = false;
  let closing;
  let needsFlush = false;
  let exitError;
  let lost = false;
  let pageHidden = false;
  let leaving = false;
  let launching;
  let scale = 1;
  const url = resource => new URL(context.framework.publicUrl(resource), location.href).href;
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  const log = error => context.log(String(error?.message || error));

  function resumeAudio() {
    if (!audio || audio.state !== 'suspended' || document.hidden || pageHidden || manuallyPaused || lost) return;
    void audio.resume().catch(log);
  }
  function flushAudio() {
    for (const source of sources) source.stop();
    sources.clear();
    playAt = 0;
    restoreLead = false;
  }
  function writeSamples(data, rate) {
    if (audio?.state !== 'running' || state !== 'gameplay' || document.hidden) return;
    const now = audio.currentTime;
    if (playAt > now + 0.15) {
      sound.skippedFrames += data.length / 2;
      return;
    }
    const buffer = audio.createBuffer(2, data.length / 2, rate);
    for (let c = 0; c < 2; ++c) {
      const channel = buffer.getChannelData(c);
      for (let i = 0; i < channel.length; ++i) channel[i] = data[i * 2 + c] / 32768;
    }
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.connect(audio.destination);
    source.onended = () => sources.delete(source);
    sources.add(source);
    if (playAt <= now) {
      // The first pump after F9 can be followed by a long frame while
      // graphics are restored. Protect a 112 ms scheduling window without
      // adding reserve to a large packet that already covers the delay.
      const reserve = restoreLead ? Math.max(0.035, Math.min(0.095, 0.112 - buffer.duration)) : 0.035;
      const start = now + reserve;
      if (playAt) {
        const gap = (start - playAt) * 1000;
        ++sound.gaps;
        sound.maxGapMs = Math.max(sound.maxGapMs, gap);
        sound.totalGapMs += gap;
      }
      if (restoreLead) ++sound.startsAfterLoad;
      restoreLead = false;
      playAt = start;
    }
    sound.scheduledFrames += buffer.length;
    source.start(playAt);
    playAt += buffer.duration;
  }

  function pressure(action) {
    return Array.from(keys.values()).includes(action) ? 1 : pad.get(action) || 0;
  }
  function publish(action) {
    const name = action?.replace(/^ps2\./, '');
    const value = pad.get(action) || 0;
    const axis = axes.indexOf(name);
    if (axis >= 0) return module._emulation_host_set_axis(0, axis, value);
    const button = buttons.indexOf(name);
    if (button < 0) return;
    const amount = pressure(action);
    if (button < 4) {
      // Opposite directions share a physical rocker. Neutralize both until
      // one source releases, then restore the remaining source's pressure.
      const opposite = button ^ 1;
      const other = pressure('ps2.' + buttons[opposite]);
      module._emulation_host_set_button(0, opposite, amount ? 0 : other, Number(!amount && other > 0));
      module._emulation_host_set_button(0, button, other ? 0 : amount, Number(!other && amount > 0));
      return;
    }
    module._emulation_host_set_button(0, button, amount, Number(amount > 0));
  }
  function updatePad(next) {
    const previous = pad;
    pad = next;
    for (const action of new Set([...previous.keys(), ...pad.keys()])) {
      if (previous.get(action) !== pad.get(action)) publish(action);
    }
  }
  function release() {
    keys.clear();
    for (const action of pad.keys()) heldAcrossRelease.add(action);
    pad.clear();
    module?._Emulation_BrowserReleaseAll();
  }
  function controllerFrame({ gamepad }) {
    if (!gamepad || !profile) return;
    const next = new Map();
    for (const [index, control] of Object.entries(profile.gamepad.axes)) {
      const value = Math.max(-1, Math.min(1, Number(gamepad.axes?.[index]) || 0));
      if (Math.abs(value) > 0.15) next.set(profile.actions[control], Math.sign(value) * (Math.abs(value) - 0.15) / 0.85);
    }
    for (const [index, control] of Object.entries(profile.gamepad.buttons)) {
      const button = gamepad.buttons?.[index];
      const pressure = typeof button === 'number' ? button : Number(button?.value) || Number(!!button?.pressed);
      if (pressure > 0) next.set(profile.actions[control], Math.min(1, pressure));
    }
    // Keep a held input from leaking into a new game. New buttons and
    // other axes remain usable while an old control waits for neutral.
    for (const action of heldAcrossRelease) {
      if (!next.delete(action)) heldAcrossRelease.delete(action);
    }
    if (state !== 'gameplay' || document.hidden || !document.hasFocus()) {
      for (const action of next.keys()) heldAcrossRelease.add(action);
      return;
    }
    updatePad(next);
  }
  async function flush() {
    if (!module._emulation_host_commit_save_data()) throw new Error('Flushing memory cards failed.');
    context.persistence.markDirty();
    const result = await context.persistence.save({ force: true });
    if (result === false || (Array.isArray(result) && (!result.length || result.includes(false))))
      throw new Error('The PS2 save folder is unavailable.');
  }
  function cardChanges() {
    // MCServ has already flushed its streams on the VM thread. Mark IDBFS
    // dirty now, even when the game never requests an emulator snapshot.
    if (module?._Ps2CardChanged()) context.persistence.markDirty();
  }
  function saveCompletedWrites() {
    cardChanges();
    return context.persistence.save().catch(log);
  }
  function graphicsPreference(values) {
    const next = values?.qualityProfile === 'double' ? 2 : 1;
    if (next !== scale && (state === 'gameplay' || state === 'paused'))
      log('PS2 resolution changes take effect on the next launch.');
    scale = next;
  }
  function reportScale() {
    const actual = module._Ps2Scale();
    document.documentElement.dataset.emulationScale = String(actual);
    if (actual !== scale) log('Using native PS2 resolution for this WebGL context.');
  }
  function stateOperation(save) {
    if (pending) return;
    const request = save ? module._emulation_host_save_state : module._emulation_host_load_state;
    if (!request(0)) return log(save ? 'Save is busy.' : 'No snapshot for this disc.');
    release();
    if (!save) {
      flushAudio();
      restoreLead = true;
    }
    pending = save ? 'saving' : 'loading';
    document.documentElement.dataset.emulationPersistence = pending;
  }
  async function finishState(result) {
    const save = pending === 'saving';
    pending = 'syncing';
    try {
      if (result < 0) throw new Error('Snapshot operation failed.');
      if (save) await flush();
      document.documentElement.dataset.emulationPersistence = save ? 'saved' : 'loaded';
      log(save ? 'Saved snapshot.' : 'Loaded snapshot.');
    } catch (error) {
      document.documentElement.dataset.emulationPersistence = 'failed';
      if (module._Ps2Status() === 3) {
        manuallyPaused = true;
        applyPause();
      }
      log(error);
    } finally {
      pending = null;
    }
  }
  function applyPause() {
    if (state !== 'gameplay' && state !== 'paused') return;
    const pause = document.hidden || pageHidden || manuallyPaused || lost;
    if (pause) {
      release();
      flushAudio();
    } else resumeAudio();
    module._Ps2Pause(Number(pause));
    state = pause ? 'paused' : 'gameplay';
    context.setEngineState(state);
    startService();
  }
  function keyboard(event, pressed) {
    const code = event.code;
    const releasing = !pressed && keys.has(code);
    if (!releasing && (event.isComposing || event.metaKey || event.altKey || event.ctrlKey)) return;
    if (code === 'F10' && !event.shiftKey && (needsFlush || state === 'gameplay' || state === 'paused')) {
      event.preventDefault();
      if (pressed && !event.repeat) void exit();
      return;
    }
    if (state !== 'gameplay' && state !== 'paused') return;
    const control = profile.keyboard[code];
    if (!control && !['KeyP', 'F5', 'F9'].includes(code)) return;
    event.preventDefault();
    if (event.repeat) return;
    if (pressed) resumeAudio();
    if (code === 'KeyP') {
      if (pressed) {
        manuallyPaused = !manuallyPaused;
        applyPause();
      }
    } else if (code === 'F5' || code === 'F9') {
      if (pressed) stateOperation(code === 'F5');
    } else if (state === 'gameplay') {
      const action = profile.actions[control] || control;
      if (pressed) keys.set(code, action);
      else keys.delete(code);
      publish(action);
    }
  }

  function pump() {
    if (lost) return 0;
    const presented = module._Ps2Pump();
    cardChanges();
    if (pending && pending !== 'syncing') {
      const result = module._Ps2StateResult();
      if (result) void finishState(result);
    }
    return presented;
  }
  async function shutdown() {
    stopService();
    if (!needsFlush) {
      release();
      flushAudio();
    }
    const deadline = performance.now() + 32000;
    const tick = async () => {
      if (performance.now() > deadline) throw new Error('Play! did not stop. Reload this tab.');
      pump();
      await delay(5);
    };
    if (module && !needsFlush) {
      while (pending || (lost && module._Ps2Status())) await tick();
      module._emulation_host_shutdown();
      while (module._Ps2Status()) await tick();
      needsFlush = true;
    }
    if (needsFlush) {
      await flush();
      needsFlush = false;
    }
    disc?.close();
    disc = null;
  }
  function offerRetry(failure) {
    // A fatal shell state discards IDBFS. Keep this mount attached until
    // the stopped VM's last writes have actually reached IndexedDB.
    state = 'stopped';
    document.documentElement.dataset.emulationPersistence = 'failed';
    log(failure);
    context.showLauncher();
    context.elements.play.disabled = true;
    const message = 'Saving failed. Press F10 to retry before closing this tab. ' + failure.message;
    context.setStatus(message, true);
    return new Error(message);
  }
  function exit(error) {
    if (closing) return closing;
    const retry = needsFlush;
    if (!retry) exitError = error;
    state = 'stopped';
    closing = (async () => {
      try {
        await shutdown();
        if (retry) {
          context.elements.play.disabled = false;
          document.documentElement.dataset.emulationPersistence = 'saved';
        }
        if (exitError) throw exitError;
        if (leaving) return;
        state = 'launcher';
        context.showLauncher();
        context.setEngineState(state);
        context.setStatus('Stopped. Memory cards saved.');
      } catch (failure) {
        if (needsFlush) {
          offerRetry(failure);
          return;
        }
        state = 'crashed';
        if (exitError && exitError !== failure) log(exitError);
        log(failure);
        context.setEngineState(state, { message: failure.message });
      } finally {
        closing = null;
      }
    })();
    return closing;
  }
  function stopService() {
    ++generation;
    if (serviceTimer !== undefined) clearTimeout(serviceTimer);
    serviceTimer = undefined;
  }
  function startService() {
    stopService();
    deadline = performance.now();
    queueService();
  }
  function queueService() {
    if (leaving || pageHidden || document.hidden || lost ||
        (state !== 'gameplay' && state !== 'paused')) return;
    // Keep paused state operations responsive without a full-rate poll.
    const step = state === 'paused' ? 4 * servicePeriod : servicePeriod;
    const now = performance.now();
    deadline += step;
    // The native VM, not this timer, advances guest time. Yield after each
    // mailbox drain and discard missed slots rather than replaying a backlog.
    if (deadline <= now) deadline = now + step;
    serviceTimer = setTimeout(service, Math.max(4, Math.round(deadline - now)), generation);
  }
  function service(token) {
    if (token !== generation) return;
    serviceTimer = undefined;
    try {
      pump();
      const status = module._Ps2Status();
      if (status === 5) return void exit();
      if (status === 4 || status === 0) throw new Error('Play! stopped unexpectedly.');
      if (token === generation) queueService();
    } catch (error) {
      void exit(error);
    }
  }

  async function loadModule() {
    const scriptUrl = url(context.config.runtime.script);
    if (typeof globalThis.createPs2EmulationModule !== 'function') {
      await new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = scriptUrl;
        script.onload = resolve;
        script.onerror = () => reject(new Error('Could not load Play!'));
        document.head.appendChild(script);
      });
    }
    const native = await globalThis.createPs2EmulationModule({
      canvas: context.elements.canvas,
      mainScriptUrlOrBlob: scriptUrl,
      locateFile: name => new URL(name, scriptUrl).href,
      readDiscChunk: (start, count) => disc.read(start, count),
      writeSamples, print: log, printErr: log
    });
    await context.persistence.attach(native.FS, { root: context.persistence.root });
    module = globalThis.EmulationWasmModule = native;
  }
  async function launch() {
    if (closing || state !== 'launcher') throw new Error('Wait for Play! to stop.');
    if (context.variant !== 'ps2' || !context.config.runtimeReady) throw new Error('The PS2 preview is disabled.');
    if (!globalThis.crossOriginIsolated || !globalThis.SharedArrayBuffer) {
      throw new Error('Play! requires a cross-origin isolated page with shared memory.');
    }
    manuallyPaused = false;
    for (const key of Object.keys(sound)) sound[key] = 0;
    state = 'loading';
    context.setEngineState(state);
    try {
      if (!audio && globalThis.AudioContext) audio = new AudioContext({ latencyHint: 'interactive' });
      resumeAudio();
      context.setLoading('Checking the PS2 disc…', '', 10);
      const [{ openPs2Disc }, { validateConsoleMediaBundle }] = await Promise.all([
        import(url('/range-disc.mjs')), import(url('/data-validator.mjs'))
      ]);
      disc = await openPs2Disc(context.dataClient, validateConsoleMediaBundle);
      context.setLoading('Starting Play!…', '', 40);
      if (!module) await loadModule();
      const deadline = performance.now() + 45000;
      while (lost && !leaving && performance.now() < deadline) await delay(25);
      if (lost || leaving) throw new Error('PS2 launch interrupted.');
      graphicsPreference(context.preferences?.values() || { qualityProfile: context.config.defaultProfile });
      module._Ps2SetScale(scale);
      context.shell.resize();
      if (!module.ccall('Ps2Boot', 'number', ['number', 'string', 'string'],
          [disc.size, disc.id, context.persistence.root])) throw new Error('Play! needs WebGL 2 and a valid ISO.');
      reportScale();
      context.setLoading('Booting the PS2…', 'Waiting for a frame.', 75);
      for (;;) {
        if (leaving) throw new Error('PS2 launch interrupted.');
        const presented = pump();
        const status = module._Ps2Status();
        if (status === 2 && presented && module._Ps2Frames() >= 2) break;
        if (status === 4 || status === 5 || status === 0) throw new Error('The PS2 could not start this disc.');
        if (performance.now() > deadline) throw new Error('No PS2 video arrived in 45 seconds.');
        await delay(8);
      }
      context.setLoading('Running', '', 100);
      state = 'gameplay';
      context.showRuntime(state);
      context.shell.resize();
      if (document.hidden || pageHidden) applyPause();
      else startService();
    } catch (error) {
      try {
        await shutdown();
        state = 'launcher';
      } catch (failure) {
        if (needsFlush) {
          exitError = null;
          throw offerRetry(failure);
        }
        state = 'crashed';
        log(failure);
        context.setEngineState(state, { message: error.message });
      }
      throw error;
    }
  }

  async function start() {
    if (launching || leaving) throw new Error('A PS2 session is already starting or stopping.');
    launching = launch();
    try { await launching; } finally { launching = null; }
  }
  async function pageHide(event) {
    pageHidden = true;
    applyPause();
    // Request a copy before any await. An unloading page might never run
    // another frame. The explicit F10 path still waits for full shutdown.
    const completed = saveCompletedWrites();
    if (event.persisted || leaving) return;
    leaving = true;
    try {
      if (launching) await launching.catch(log);
      if (closing) await closing;
      else if (module && (needsFlush || module._Ps2Status())) await exit();
      await completed;
      if (!needsFlush) await context.persistence.destroy();
    } catch (error) { log(error); }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(value) {
      context = value;
      const { controllerProfileFor } = await import(url('/controller-profiles.mjs'));
      profile = controllerProfileFor('ps2');
      addEventListener('keydown', event => keyboard(event, true), true);
      addEventListener('keyup', event => keyboard(event, false), true);
      addEventListener('blur', release);
      addEventListener('wasm-game-framework-user-gesture', resumeAudio);
      document.addEventListener('visibilitychange', () => {
        applyPause();
        if (document.hidden) void saveCompletedWrites();
      });
      addEventListener('pagehide', pageHide);
      addEventListener('pageshow', () => { pageHidden = false; applyPause(); });
    },
    start,
    controllerFrame,
    preferencesChanged: graphicsPreference,
    controllerProfile: () => profile,
    controllerChanged(detail) {
      if (detail.selection === 'disabled' || detail.activeIndex == null) {
        heldAcrossRelease.clear();
        updatePad(new Map());
      }
    },
    persistenceChanged(detail) {
      if (detail.lastError) log(detail.lastError);
    },
    captureLost: release,
    resize({ cssWidth, cssHeight }) {
      if (!module) return;
      const canvas = context.elements.canvas;
      const width = Math.min(4096, cssWidth);
      const height = Math.min(3072, cssHeight);
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      module._Ps2Resize(width, height);
    },
    readEngineState: () => state,
    audioStats,
    contextLost() {
      if (lost) return;
      lost = true;
      applyPause();
      module?._Ps2ContextLost();
      void saveCompletedWrites();
      log('WebGL interrupted. Waiting for graphics to return.');
    },
    contextRestored() {
      if (!lost) return;
      if (module && !module._Ps2ContextRestored()) {
        log('WebGL is still unavailable. Waiting for a valid context.');
        return;
      }
      lost = false;
      if (module?._Ps2Status()) reportScale();
      applyPause();
      log('PS2 graphics restored.');
    }
  });
})();
