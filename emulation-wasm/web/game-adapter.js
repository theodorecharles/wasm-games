(function () {
  'use strict';

  const runtime = {
    state: 'launcher',
    stateBeforeContextLoss: 'launcher',
    videoError: '',
    module: null,
    context: null,
    dataManifest: null,
    controllerProfile: null,
    keys: new Map(),
    pad: new Map(),
    session: null,
    exit: null,
    saveGeneration: 0,
    lastOperation: 0,
    nativeLog: [],
    loadedScripts: new Map(),
    telemetryTimer: 0,
    startupVideo: null,
    audioOutput: null,
    pageHideInstalled: false
  };

  function logNative(context, ...values) {
    const line = values.map(value => String(value)).join(' ');
    if (line.startsWith('registerOrRemoveHandler: the target element for event handler registration does not exist')) return;
    runtime.nativeLog.push(line);
    if (runtime.nativeLog.length > 80) runtime.nativeLog.shift();
    context.log(line);
    console.debug(line);
  }

  const nativeButtons = Object.freeze({
    'nes.up': 0, 'snes.up': 0,
    'nes.down': 1, 'snes.down': 1,
    'nes.left': 2, 'snes.left': 2,
    'nes.right': 3, 'snes.right': 3,
    'nes.b': 4, 'snes.b': 4,
    'nes.a': 5, 'snes.a': 5,
    'snes.y': 6, 'snes.x': 7,
    'snes.l': 8, 'snes.r': 9,
    'nes.select': 12, 'snes.select': 12,
    'nes.start': 13, 'snes.start': 13,
    'ps1.up': 0, 'ps1.down': 1, 'ps1.left': 2, 'ps1.right': 3,
    'ps1.cross': 4, 'ps1.circle': 5, 'ps1.square': 6, 'ps1.triangle': 7,
    'ps1.l1': 8, 'ps1.r1': 9, 'ps1.l2': 10, 'ps1.r2': 11,
    'ps1.select': 12, 'ps1.start': 13, 'ps1.l3': 14, 'ps1.r3': 15, 'ps1.analog': 16
  });

  const nativeAxes = Object.freeze({
    'ps1.left.x': 0, 'ps1.left.y': 1,
    'ps1.right.x': 2, 'ps1.right.y': 3
  });

  function unavailable(context, reason) {
    const variant = context.variant || context.config.id;
    return new Error(reason || `${variant} native runtime has not reached its WebAssembly milestone.`);
  }

  function siteUrl(context, resource) {
    // Older root-mounted releases predate the public URL helper.
    return context.framework.publicUrl?.(resource) ?? resource;
  }

  async function loadControllerProfile(context) {
    const module = await import(siteUrl(context, '/controller-profiles.mjs'));
    return module.controllerProfileFor(context.variant);
  }

  async function loadDataManifest(context) {
    if (runtime.dataManifest) return runtime.dataManifest;
    const response = await fetch(siteUrl(context, '/wasm-game-data.json'), { cache: 'no-store' });
    if (!response.ok) throw new Error(`Console-data manifest failed with HTTP ${response.status}.`);
    const root = await response.json();
    const selected = root.variants?.[context.variant];
    if (!selected || !Array.isArray(selected.files)) {
      throw new Error(`Console-data manifest has no ${context.variant} policy.`);
    }
    runtime.dataManifest = Object.freeze({
      namespace: String(selected.namespace || `${root.namespace}-${context.variant}`),
      version: String(selected.version || root.version),
      files: Object.freeze(selected.files.map(file => Object.freeze({ ...file })))
    });
    return runtime.dataManifest;
  }

  async function loadFixedData(context) {
    const policy = await loadDataManifest(context);
    if (!policy.files.length) return null;
    const dataSet = context.framework.createOwnerDataSet(policy);
    return context.dataClient.load(dataSet, {
      onProgress(detail) {
        const count = Math.max(1, Number(detail.total) || 1);
        const index = Math.max(0, Number(detail.index) || 0);
        context.setLoading('Loading console firmware…', detail.name || '', 8 + Math.round((index / count) * 12));
      }
    });
  }

  async function mountPs1Firmware(context, fixedData) {
    if (context.variant !== 'ps1') return null;
    if (!fixedData || fixedData.entries.length !== 1) {
      throw new Error('PlayStation requires one validated 512 KiB firmware image.');
    }
    const source = fixedData.entries[0];
    const aliases = ['scph5500.bin', 'scph5501.bin', 'scph5502.bin'].map(mountName => ({
      ...source, mountName
    }));
    return context.framework.mountOwnerFiles(runtime.module, aliases, {
      root: '/firmware', preservePaths: false, mode: 'memfs'
    });
  }

  function publishAction(action) {
    const value = runtime.pad.get(action) || 0;
    const axis = nativeAxes[action];
    if (axis !== undefined) {
      runtime.module?._Emulation_BrowserSetAxis?.(0, axis, value);
      return;
    }
    const button = nativeButtons[action];
    if (button === undefined || (button === 16 && !(runtime.module?._Emulation_BrowserHostVersion?.() >= 2))) return;
    // Multiple keyboard aliases and the selected gamepad share one virtual pad.
    const held = Array.from(runtime.keys.values()).includes(action);
    runtime.module?._Emulation_BrowserSetButton?.(0, button, held ? 1 : value);
  }

  function releaseControllerActions() {
    runtime.keys.clear();
    runtime.pad.clear();
    runtime.module?._Emulation_BrowserReleaseAll?.();
  }

  function updatePad(next) {
    const previous = runtime.pad;
    runtime.pad = next;
    for (const action of new Set([...previous.keys(), ...next.keys()])) {
      if (previous.get(action) !== next.get(action)) publishAction(action);
    }
  }

  function mapControllerFrame(detail) {
    if (runtime.state !== 'gameplay' || document.hidden || document.hasFocus?.() === false) return;
    const profile = runtime.controllerProfile;
    const gamepad = detail?.gamepad;
    if (!profile || !gamepad) return;
    const next = new Map();
    for (const [index, control] of Object.entries(profile.gamepad.axes)) {
      const value = Math.max(-1, Math.min(1, Number(gamepad.axes?.[index]) || 0));
      const action = profile.actions[control];
      if (action) {
        const deadzone = 0.15;
        if (Math.abs(value) > deadzone) {
          next.set(action, Math.sign(value) * (Math.abs(value) - deadzone) / (1 - deadzone));
        }
      } else if (Math.abs(value) >= 0.5 && (control === 'left.x' || control === 'left.y')) {
        // A modern left stick can also drive a digital NES or SNES pad.
        const direction = control === 'left.x' ? (value < 0 ? 'left' : 'right') : (value < 0 ? 'up' : 'down');
        next.set(profile.actions['dpad.' + direction], 1);
      }
    }
    for (const [index, control] of Object.entries(profile.gamepad.buttons)) {
      const action = profile.actions[control];
      const button = gamepad.buttons?.[index];
      if (!action || !button) continue;
      const value = profile.preserveAnalogButtonValues ? Number(button.value) || 0 : (button.pressed ? 1 : 0);
      if (value > 0) next.set(action, Math.min(1, value));
    }
    updatePad(next);
  }

  function keyboardInput(event, pressed) {
    if (event.code === 'F10' && (runtime.state === 'gameplay' || runtime.exit) &&
        !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (pressed && !event.repeat) void exitToLibrary();
      return;
    }
    if (!['paused', 'gameplay'].includes(runtime.state)) return;
    // IME composition can begin between a game's keydown and its keyup.
    // Ignore text input but always release a key captured before composition.
    if (event.isComposing && (pressed || !runtime.keys.has(event.code))) return;
    if ((event.ctrlKey || event.metaKey || event.altKey) && !runtime.keys.has(event.code)) return;
    const profile = runtime.controllerProfile;
    const control = profile.keyboard[event.code];
    const action = profile.actions[control] || control;
    const stateKey = event.code === 'F5' || event.code === 'F9';
    if (!action && !stateKey) return;
    // Intercept mapped keys before SDL's parallel listener can release a
    // button still held by a second key or the physical gamepad.
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.repeat || runtime.state !== 'gameplay') return;
    if (pressed) void resumeNativeAudio(runtime.module);
    if (stateKey) {
      if (pressed) stateOperation(event.code === 'F5');
      return;
    }
    if (pressed) runtime.keys.set(event.code, action);
    else runtime.keys.delete(event.code);
    publishAction(action);
  }

  function loadScript(source) {
    const url = new URL(String(source), location.href).href;
    if (!runtime.loadedScripts.has(url)) {
      runtime.loadedScripts.set(url, new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = url;
        script.onload = resolve;
        script.onerror = () => reject(new Error(`Could not load native runtime ${source}.`));
        document.head.appendChild(script);
      }));
      runtime.loadedScripts.get(url).catch(() => runtime.loadedScripts.delete(url));
    }
    return runtime.loadedScripts.get(url);
  }

  function ensureDirectory(FS, directory) {
    if (typeof FS.mkdirTree === 'function') return FS.mkdirTree(directory);
    if (typeof FS.createPath !== 'function') throw new Error(`Native filesystem cannot create ${directory}.`);
    let parent = '/';
    for (const segment of directory.split('/').filter(Boolean)) {
      try { FS.createPath(parent, segment, true, true); } catch (error) {
        try { FS.stat(`${parent === '/' ? '' : parent}/${segment}`); } catch (_) { throw error; }
      }
      parent = `${parent === '/' ? '' : parent}/${segment}` || '/';
    }
  }

  function cartridgeSaves(FS, root, mediaId, primary) {
    const folder = root + '/' + mediaId;
    if (FS.analyzePath(folder).exists) return folder;
    // Match media_stem() byte for byte, including non-ASCII UTF-8 filenames.
    const basename = primary.split(/[/\\]/).pop();
    const stem = Array.from(new TextEncoder().encode(basename.replace(/\.[^.]*$/, '')),
      byte => String.fromCharCode(byte).replace(/[^a-zA-Z0-9_-]/, '_')).join('') || 'cartridge';
    const extensions = runtime.context.variant === 'nes' ? ['sav', 'ups'] : ['srm', 'rtc', 'psr'];
    const existing = extensions.map(ext => stem + '.' + ext)
      .filter(name => FS.analyzePath(root + '/' + name).exists);
    if (existing.length && globalThis.confirm(
      'Copy the older battery data (' + existing.join(', ') + ') into ' + primary + '? ' +
      'Only continue if these files belong to this cartridge. The original files will be kept.')) {
      const staging = folder + '.import';
      ensureDirectory(FS, staging);
      for (const name of existing) FS.writeFile(staging + '/' + name, FS.readFile(root + '/' + name));
      FS.rename(staging, folder);
      runtime.context.persistence.markDirty();
    } else {
      ensureDirectory(FS, folder);
    }
    return folder;
  }

  function prepareSession(module, persistentRoot, mediaId, primary) {
    if (!/^[0-9a-f]{32}$/.test(mediaId)) throw new Error('Missing selected media identity.');
    const FS = module.FS;
    const states = persistentRoot + '/states/' + mediaId;
    const legacy = persistentRoot + '/states/slot0.state';
    const names = ['config', 'saves', 'states', 'screenshots'];
    for (const name of names) ensureDirectory(FS, persistentRoot + '/' + name);
    ensureDirectory(FS, states);
    const cartridge = ['nes', 'snes'].includes(runtime.context.variant);
    if (!cartridge && module._Emulation_BrowserHostVersion?.() >= 2) {
      // PS1 memory cards are shared by design. Only its snapshots are per disc.
      return { root: persistentRoot, states, legacy };
    }
    const saves = cartridge ? cartridgeSaves(FS, persistentRoot + '/saves', mediaId, primary)
      : persistentRoot + '/saves';
    // The native ABI accepts one base directory. Place links in volatile MEMFS,
    // keeping every real writable file on the matching IDBFS mount.
    const root = '/console-session';
    ensureDirectory(FS, root);
    for (const name of names) {
      const target = name === 'states' ? states : name === 'saves' ? saves : persistentRoot + '/' + name;
      FS.symlink(target, root + '/' + name);
    }
    return { root, states, legacy };
  }

  function operationStatus(module) {
    const status = module._Emulation_BrowserStateOperationStatus?.() || 0;
    const html = document.documentElement;
    html.dataset.emulationStateOperation = String(status);
    if (status < 0 && status !== runtime.lastOperation) {
      const message = status === -1 ? 'Quicksave failed. Press F5 to retry.' :
        'Could not load this quicksave. Check the selected game and save slot.';
      html.dataset.emulationPersistence = 'failed';
      runtime.context.log(message);
      runtime.context.setStatus(message, true);
    }
    runtime.lastOperation = status;
    return status;
  }

  function stateOperation(save) {
    const module = runtime.module;
    if (!module || !runtime.session || runtime.exit) return;
    if (save) {
      if (module._Emulation_BrowserSaveState(0)) {
        runtime.saveGeneration++;
        runtime.lastOperation = 1;
        document.documentElement.dataset.emulationStateOperation = '1';
        document.documentElement.dataset.emulationPersistence = 'pending';
      }
      return;
    }
    const { states, legacy } = runtime.session;
    const slot = `${states}/slot0.state`;
    const FS = module.FS;
    try {
      if (!FS.analyzePath(slot).exists && FS.analyzePath(legacy).exists) {
        // Old state files have no media identity. Never silently load one
        // title's state into another title or overwrite the legacy file.
        if (!globalThis.confirm('This game has no quicksave. Import the older shared quicksave? Only continue if it belongs to this game.')) return;
        FS.writeFile(slot + '.tmp', FS.readFile(legacy));
        FS.rename(slot + '.tmp', slot);
        runtime.context.persistence.markDirty();
      }
      if (module._Emulation_BrowserLoadState(0)) {
        runtime.lastOperation = 1;
        document.documentElement.dataset.emulationStateOperation = '1';
      }
    } catch (error) {
      runtime.context.log(`Could not restore quicksave: ${error.message || error}`);
    }
  }

  // SDL can successfully present black frames while a cartridge or disc
  // starts up. Keep F9, F10 and gameplay available while reporting this
  // separately. Sample only a fresh presentation before WebGL clears it.
  function startupVideo(context) {
    const data = document.documentElement.dataset;
    data.emulationVideoState = 'pending';
    delete data.emulationMediaId;
    delete data.emulationHostVersion;
    delete data.emulationVisibleSampleFrame;
    delete data.emulationVisibleSampleMs;
    let active = true, lastFrame = 0, next = 450, sample, notice, deadline;
    const clock = () => globalThis.performance?.now() ?? Date.now();
    let start;
    function finish(state) {
      if (!active) return;
      active = false;
      clearTimeout(deadline);
      notice?.remove?.();
      sample = notice = null;
      data.emulationVideoState = state;
    }
    return {
      presented() {
        if (!active || start !== undefined) return;
        start = clock();
        deadline = setTimeout(() => finish('unverified'), 6000);
      },
      stop() { finish('unverified'); },
      postMainLoop() {
        if (!active || start === undefined) return;
        try {
          const frame = runtime.module?._Emulation_BrowserFrameCount?.();
          if (!frame || frame === lastFrame) return;
          lastFrame = frame;
          const elapsed = clock() - start;
          if (elapsed >= 6000) return finish('unverified');
          if (elapsed < next || document.hidden) return;
          next = elapsed + 300;
          const { canvas, runtime: screen } = context.elements;
          if (!canvas?.width || !canvas.height || !screen?.appendChild) return finish('unverified');
          if (!sample) {
            const probe = document.createElement('canvas');
            probe.width = 64;
            probe.height = 48;
            sample = probe.getContext('2d', { willReadFrequently: true });
            if (!sample) return finish('unverified');
          }
          sample.clearRect(0, 0, 64, 48);
          sample.drawImage(canvas, 0, 0, 64, 48);
          const pixels = sample.getImageData(0, 0, 64, 48).data;
          for (let i = 0; i < pixels.length; i += 4) {
            if (pixels[i] || pixels[i + 1] || pixels[i + 2]) {
              data.emulationVisibleSampleFrame = String(frame);
              data.emulationVisibleSampleMs = String(Math.round(elapsed));
              return finish('visible');
            }
          }
          if (!notice) {
            data.emulationVideoState = 'blank';
            notice = document.createElement('div');
            notice.setAttribute('role', 'status');
            notice.textContent = 'Waiting for console video…';
            Object.assign(notice.style, {
              position: 'absolute', bottom: '6%', left: '50%', transform: 'translateX(-50%)',
              padding: '8px 14px', borderRadius: '6px', font: '14px system-ui, sans-serif',
              color: '#fff', background: '#17202ee6', pointerEvents: 'none', zIndex: '1'
            });
            screen.appendChild(notice);
          }
        } catch {
          // A restricted canvas must not prevent launch or take away input.
          finish('unverified');
        }
      }
    };
  }

  function publishTelemetry() {
    const module = runtime.module;
    if (!module) return;
    const html = document.documentElement;
    html.dataset.emulationState = runtime.state;
    html.dataset.emulationVideoWidth = String(module._Emulation_BrowserVideoWidth?.() || 0);
    html.dataset.emulationVideoHeight = String(module._Emulation_BrowserVideoHeight?.() || 0);
    html.dataset.emulationFrameCount = String(Math.floor(module._Emulation_BrowserFrameCount?.() || 0));
    if (module._Emulation_BrowserCoreFrameCount) {
      html.dataset.emulationCoreFrameCount = String(module._Emulation_BrowserCoreFrameCount());
      html.dataset.emulationCoreTimeMs = String(Math.round(module._Emulation_BrowserCoreTimeMs()));
      html.dataset.emulationTargetFps = String(module._Emulation_BrowserTargetFps());
      const missing = module._Emulation_BrowserAudioMissingFrames();
      html.dataset.emulationAudioMissingFrames = String(missing);
      if (module._Emulation_BrowserAudioPrimingFrames) {
        const priming = module._Emulation_BrowserAudioPrimingFrames();
        html.dataset.emulationAudioPrimingFrames = String(priming);
        html.dataset.emulationAudioStarvedFrames = String(missing - priming);
      }
    }
    html.dataset.emulationAudioFrameCount = String(Math.floor(module._Emulation_BrowserAudioFrameCount?.() || 0));
    html.dataset.emulationAudioQueued = String(module._Emulation_BrowserAudioQueued?.() || 0);
    operationStatus(module);
    if (!runtime.exit && runtime.state === 'gameplay' && module._Emulation_BrowserRuntimeState?.() !== 2) {
      void exitToLibrary(true);
      return;
    }
    if (module._Emulation_BrowserScaleMode) {
      html.dataset.emulationScaleMode = String(module._Emulation_BrowserScaleMode());
    }
    if (runtime.audioOutput) {
      const { submitted, gapFrames, fallbacks } = runtime.audioOutput.stats;
      html.dataset.emulationAudioScheduledBlocks = String(submitted);
      html.dataset.emulationAudioCooperativeBlocks = String(runtime.audioOutput.stats.cooperativeBlocks);
      html.dataset.emulationAudioScheduleGapFrames = String(gapFrames);
      const { preReadGapFrames, loads, lastLoad } = runtime.audioOutput.stats;
      html.dataset.emulationAudioPreReadGapFrames = String(preReadGapFrames);
      const { firstRead, activeGapFrames } = runtime.audioOutput.stats;
      html.dataset.emulationAudioFirstRead = JSON.stringify(firstRead);
      html.dataset.emulationAudioActiveGapFrames = String(activeGapFrames ?? '');
      html.dataset.emulationAudioLoadCount = String(loads);
      html.dataset.emulationAudioLastLoad = JSON.stringify(lastLoad);
      html.dataset.emulationAudioScheduleFallbacks = String(fallbacks);
    }
    const audioContext = module.SDL2?.audioContext;
    if (audioContext) html.dataset.audioState = audioContext.state;
  }

  function startTelemetry() {
    clearInterval(runtime.telemetryTimer);
    publishTelemetry();
    runtime.telemetryTimer = setInterval(publishTelemetry, 500);
  }

  async function resumeNativeAudio(module) {
    const context = module?.SDL2?.audioContext;
    if (!context || typeof context.resume !== 'function' || context.state === 'running') return;
    await new Promise(resolve => {
      let timer = 0;
      const finish = () => {
        if (timer) clearTimeout(timer);
        timer = 0;
        resolve();
      };
      timer = setTimeout(finish, 250);
      try { Promise.resolve(context.resume()).then(finish, finish); } catch (_) { finish(); }
    });
  }

  // SDL's ScriptProcessor recycles two mutable blocks. A slow animation frame
  // can let the audio thread repeat a stale block even when the native ring
  // has data. Reuse SDL's mixer with one immutable Web Audio buffer per slice.
  function scheduleSnesAudio(module) {
    const sdl = module.SDL2;
    const context = sdl?.audioContext;
    const device = sdl?.audio;
    const node = device?.scriptProcessorNode;
    const mix = node?.onaudioprocess;
    const frames = node?.bufferSize;
    const rate = context?.sampleRate;
    if (typeof mix !== 'function' || !frames || !rate || !context.createBufferSource ||
        !context.createBuffer || !context.createGain || !context.addEventListener) return null;

    const guard = 256;
    const depth = Math.min(8, Math.max(3, Math.ceil(0.055 * rate / frames)));
    // Only the 48 kHz, 1024-frame SDL path has a verified 1:1 correspondence
    // between a Web Audio block and a native ring read. Leave conversion paths
    // and runtimes without queue telemetry on the original refill cadence.
    const queuedFrames = rate === 48000 && frames === 1024 &&
      typeof module._Emulation_BrowserAudioQueued === 'function'
      ? () => module._Emulation_BrowserAudioQueued() : null;
    const capacity = queuedFrames ? depth + 3 : depth;
    let primed = false;
    const output = context.createGain();
    const pending = new Set();
    const stats = { submitted: 0, gapFrames: 0, fallbacks: 0, cooperativeBlocks: 0,
      preReadGapFrames: 0, loads: 0, lastLoad: null, firstRead: null,
      get activeGapFrames() { return queuedFrames ? this.gapFrames - this.preReadGapFrames : null; }
    };
    let filling = false;
    const frame = () => Math.round(context.currentTime * rate);
    let originFrame = queuedFrames ? frame() : null;
    let next = null;
    let timer;
    let paused = false;
    let closed = false;

    function clear(resetGate = true) {
      clearTimeout(timer);
      next = null;
      // A graphics pause cancels pending Web Audio buffers, but the
      // native gate stays open until the next successful state load.
      if (resetGate) primed = false;
      for (const source of pending) {
        source.onended = null;
        source.stop();
        source.disconnect();
      }
      pending.clear();
    }

    function wake() {
      clearTimeout(timer);
      if (!closed && !paused && context.state === 'running') timer = setTimeout(fill, 0);
    }

    function stop() {
      if (closed) return;
      closed = true;
      clear();
      context.removeEventListener('statechange', wake);
      output.disconnect();
      module.emulationAudioReset = undefined;
      module.emulationAudioRefill = undefined;
    }

    function fill(cooperative = false) {
      if (closed || paused || filling) return;
      if (sdl.audio !== device || context.state === 'closed') return stop();
      if (context.state !== 'running') return;
      try {
        filling = true;
        const target = frame() + guard + (depth - 1) * frames;
        let queued = queuedFrames?.();
        for (let i = 0; i < capacity; i++) {
          // Between guest ticks only transfer complete, already-produced
          // blocks. Leave priming and actual shortages to the timer.
          if (cooperative && (next === null || !primed || queued < frames)) break;
          // A core tick may still publish enough for a full block. Delay a
          // short read until the lead falls to half a block plus the guard.
          if (primed && queued < frames && next > frame() + guard + frames / 2) break;
          // Keep the normal deadline. Move up to three already-produced blocks
          // into the audio thread's queue while leaving a full block in SDL.
          if (next !== null && next > target &&
              (!primed || !(queued >= 2 * frames) || next > target + (capacity - depth) * frames)) break;
          const beforeFirstRead = queuedFrames && !primed;
          const available = queued;
          const buffer = context.createBuffer(2, frames, rate);
          try {
            mix.call(node, { outputBuffer: buffer });
          } finally {
            device.currentOutputBuffer = undefined;
          }
          if (queuedFrames) {
            const remaining = queuedFrames();
            // During startup and load priming SDL returns silence without
            // consuming any native samples. Never schedule that silence ahead.
            // Once started, a short read drains the ring but does not
            // close the native gate. Wait for the next full block if possible.
            primed = queued - remaining === frames ||
              (primed && queued < frames && remaining === 0);
            queued = remaining;
          }
          const now = frame();
          if (next === null) next = now + guard;
          if (next < now) {
            const gap = now + guard - next;
            stats.gapFrames += gap;
            // This subset distinguishes pre-roll from broken continuity.
            // Retain the full gap count, including before the first block.
            if (beforeFirstRead) stats.preReadGapFrames += gap;
            next = now + guard;
          }
          const source = context.createBufferSource();
          source.buffer = buffer;
          source.connect(output);
          source.onended = () => {
            pending.delete(source);
            source.disconnect();
          };
          source.start(next / rate);
          if (beforeFirstRead && primed && !stats.firstRead) {
            // AudioContext frames identify the first consumed native block.
            // Its samples can themselves be silent. No amplitude inference.
            stats.firstRead = {
              load: stats.loads, originFrame, readFrame: now, startFrame: next,
              available, cooperative, gapFrames: stats.gapFrames,
              preReadGapFrames: stats.preReadGapFrames
            };
          }
          pending.add(source);
          next += frames;
          stats.submitted++;
          if (cooperative) stats.cooperativeBlocks++;
        }
        // An existing timer still owns the next deadline.
        if (cooperative) return;
        // A larger lead should survive late callbacks, not delay the next one.
        const delay = Math.min(frames, next - frame() - guard - (depth - 1) * frames);
        timer = setTimeout(fill, Math.max(2, Math.ceil(1000 * delay / rate)));
      } catch (error) {
        stop();
        stats.fallbacks++;
        node.onaudioprocess = mix;
        node.connect(context.destination);
        runtime.context.log('Restored SDL audio after scheduling failed: ' + error);
      } finally {
        filling = false;
      }
    }

    output.connect(context.destination);
    node.disconnect();
    node.onaudioprocess = null;
    clearInterval(device.silenceTimer);
    device.silenceTimer = undefined;
    device.silenceBuffer = undefined;
    // A successful quickload starts a different timeline. Cancel any audio
    // already scheduled for the old one before asking SDL for fresh data.
    module.emulationAudioReset = () => {
      // Capture counters at the native reload boundary. The ordinary
      // half-second telemetry interval can span both boot and F9.
      stats.loads++;
      stats.lastLoad = {
        gapFrames: stats.gapFrames, preReadGapFrames: stats.preReadGapFrames,
        firstRead: stats.firstRead, activeGapFrames: stats.activeGapFrames,
        missingFrames: module._Emulation_BrowserAudioMissingFrames?.() ?? null,
        primingFrames: module._Emulation_BrowserAudioPrimingFrames?.() ?? null
      };
      clear();
      stats.firstRead = null;
      originFrame = queuedFrames ? frame() : null;
      wake();
    };
    // Native catch-up can run multiple guest ticks before JS timers resume.
    // Service the existing queue between ticks, within the same lead limit.
    if (queuedFrames) module.emulationAudioRefill = () => fill(true);
    context.addEventListener('statechange', wake);
    wake();
    return {
      stats, stop,
      pause() { paused = true; clear(false); },
      resume() { paused = false; wake(); }
    };
  }

  function stopNative() {
    runtime.startupVideo?.stop();
    runtime.startupVideo = null;
    clearInterval(runtime.telemetryTimer);
    runtime.telemetryTimer = 0;
    try {
      releaseControllerActions();
      runtime.audioOutput?.stop();
      runtime.audioOutput = null;
      runtime.module?._Emulation_BrowserShutdown?.();
    } catch (error) {
      runtime.context.log(`Native shutdown failed: ${error.message || error}`);
    } finally {
      runtime.module = null;
      runtime.session = null;
      globalThis.EmulationWasmModule = undefined;
    }
  }

  async function exitToLibrary(unexpectedStop = false) {
    if (unexpectedStop && runtime.exit === 'draining') runtime.exit = null;
    if (runtime.exit && runtime.exit !== 'retry') return;
    const context = runtime.context;
    if (!runtime.exit) {
      if (!unexpectedStop) {
        const module = runtime.module;
        const failed = operationStatus(module) === -1;
        if (!globalThis.confirm(failed
          ? 'The last quicksave failed. Exit without it? Cancel to retry with F5.'
          : 'Return to the game library? Save in the game or use F5 first to keep your progress.')) return;
        // Save/load requests run on the next native frame. Canceling that loop
        // before it consumes the request would silently drop the last F5.
        runtime.exit = 'draining';
        let status = operationStatus(module);
        for (let n = 0; status === 1 && n < 300; n++) {
          await new Promise(resolve => setTimeout(resolve, 16));
          if (module !== runtime.module) return;
          status = operationStatus(module);
        }
        if (status === 1 || (status === -1 && !failed)) {
          runtime.exit = null;
          const message = status === 1 ? 'Waiting for the console. Try F10 again shortly.' :
            'Quicksave failed. Your game is still open. Press F5 to retry.';
          context.setStatus(message, true);
          globalThis.alert?.(message);
          return;
        }
      }
      runtime.state = 'stopped';
      stopNative();
    }
    // Nestopia and bsnes write battery saves on unload. A tab close alone
    // may not give the pending IndexedDB transaction time to commit.
    runtime.exit = 'saving';
    context.showLoading();
    context.setLoading('Saving console data…', '', 95);
    try {
      await context.persistence.save();
      await context.persistence.destroy();
      if (unexpectedStop) {
        runtime.exit = null;
        runtime.state = 'crashed';
        context.setEngineState('crashed', { message: runtime.videoError || 'The console stopped unexpectedly. Reload to restart.' });
        return;
      }
      // Recreate the page to release the native worker pool and SDL listeners.
      location.reload();
    } catch (error) {
      runtime.exit = 'retry';
      context.showLauncher();
      context.elements.play.disabled = true;
      context.setStatus(`Saving failed. Press F10 to retry before closing this tab. ${error.message || error}`, true);
    }
  }

  function applyProfile(context, value) {
    const smooth = value === 'smooth';
    runtime.module?._Emulation_BrowserSetScaleMode?.(smooth ? 1 : 0);
    context.shell.setDisplay?.({ pixelated: !smooth });
  }

  function controlledShutdown(event) {
    if (!runtime.module) return;
    if (event.persisted) {
      // Back/forward-cache restores resume the same page and native loop.
      releaseControllerActions();
      return;
    }
    runtime.state = 'stopped';
    stopNative();
    document.documentElement.dataset.emulationState = runtime.state;
    void runtime.context.persistence.destroy().catch(error => runtime.context.log(error.message));
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      runtime.context = context;
      await loadDataManifest(context);
      runtime.controllerProfile = await loadControllerProfile(context);
      context.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      globalThis.addEventListener('keydown', event => keyboardInput(event, true), true);
      globalThis.addEventListener('keyup', event => keyboardInput(event, false), true);
      globalThis.addEventListener('blur', releaseControllerActions);
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) releaseControllerActions();
        else void resumeNativeAudio(runtime.module);
      });
      globalThis.addEventListener('wasm-game-framework-user-gesture', () => void resumeNativeAudio(runtime.module));
      if (!runtime.pageHideInstalled) {
        globalThis.addEventListener('pagehide', controlledShutdown);
        runtime.pageHideInstalled = true;
      }
    },

    controllerProfile() {
      return runtime.controllerProfile;
    },

    controllerFrame(detail) {
      mapControllerFrame(detail);
    },

    controllerChanged(detail, context) {
      if (detail?.selection === 'disabled' || detail?.activeIndex == null) updatePad(new Map());
      const active = detail?.controllers?.find(controller => controller.index === detail.activeIndex);
      context.log(active ? `[emulation-wasm] controller active: ${active.id}` : '[emulation-wasm] controller inactive');
    },

    persistenceChanged(detail, context) {
      const failed = detail?.lastError ? detail : detail?.mounts?.find(mount => mount.lastError);
      if (failed) context.log(`[emulation-wasm] persistence error: ${failed.lastError}`);
    },

    async start(context) {
      if (runtime.exit) throw new Error('Press F10 to finish saving console data.');
      if (runtime.module || runtime.state === 'loading') throw new Error('The console is already running.');
      runtime.state = 'loading';
      runtime.videoError = '';
      runtime.lastOperation = 0;
      runtime.nativeLog.length = 0;
      context.setEngineState('loading');
      context.setLoading('Preparing console runtime…', 'Checking native runtime and selected media.', 5);
      try {
        await context.shell.resumeAudio();
        if (context.config.runtimeReady !== true) throw unavailable(context);
        if (context.config.runtime?.requiresRandomAccessMedia) {
          throw unavailable(context,
            `${context.variant} requires the range-backed random-access media contract before it can start.`);
        }

        const fixedData = await loadFixedData(context);
        const media = await context.dataClient.media.load(undefined, {
          onProgress(detail) {
            const count = Math.max(1, Number(detail.total) || 1);
            const index = Math.max(0, Number(detail.index) || 0);
            context.setLoading('Loading selected media…', detail.name || '', 10 + Math.round((index / count) * 35));
          }
        });
        const native = context.config.runtime;
        const script = new URL(siteUrl(context, native.script), location.href).href;
        await loadScript(script);
        const factory = globalThis[native.factory];
        if (typeof factory !== 'function') throw new Error(`${native.script} did not register ${native.factory}().`);
        let presentFirstFrame;
        const firstFrame = new Promise(resolve => { presentFirstFrame = resolve; });
        const video = runtime.startupVideo = startupVideo(context);
        runtime.module = await factory({
          postMainLoop: video.postMainLoop,
          noInitialRun: true,
          canvas: context.elements.canvas,
          locateFile: name => name.endsWith('.wasm') ? siteUrl(context, native.wasm) : new URL(name, script).href,
          print: (...values) => logNative(context, ...values),
          printErr: (...values) => logNative(context, ...values),
          emulationFramePresented(detail) {
            document.documentElement.dataset.emulationCoreWidth = String(detail.width);
            document.documentElement.dataset.emulationCoreHeight = String(detail.height);
            document.documentElement.dataset.emulationCoreAspect = String(detail.aspect);
            video.presented();
            presentFirstFrame(detail);
          },
          emulationVideoError() {
            // Do not destroy SDL while its frame callback is on the stack.
            // Wake startup immediately, or let telemetry drain a running game.
            runtime.videoError = 'The console could not present video. Reload this tab to restart.';
            presentFirstFrame();
          },
          emulationRumble(port, strength, duration) {
            if (port !== 0 || runtime.state !== 'gameplay' || document.hidden || document.hasFocus?.() === false) return;
            if (strength > 0 && duration > 0 && context.shell.controller?.rumble) {
              void context.shell.controller.rumble({ magnitude: strength, duration }).catch(() => undefined);
            }
          },
          emulationPersistenceChanged(immediate) {
            context.persistence.markDirty();
            if (immediate || runtime.state === 'gameplay') {
              const html = document.documentElement;
              const generation = ++runtime.saveGeneration;
              html.dataset.emulationPersistence = 'saving';
              void context.persistence.save().then(() => {
                if (generation === runtime.saveGeneration) html.dataset.emulationPersistence = 'saved';
              }, error => {
                if (generation === runtime.saveGeneration) html.dataset.emulationPersistence = 'failed';
                context.log(error.message);
              });
            }
          }
        });
        if (!runtime.module?.FS || typeof runtime.module.callMain !== 'function') {
          throw new Error('Native runtime does not expose the required FS and callMain seams.');
        }
        globalThis.EmulationWasmModule = runtime.module;

        const persistent = await context.persistence.attach(runtime.module.FS, { root: context.persistence.root });
        runtime.session = prepareSession(runtime.module, persistent.root, media.entry.id, media.primary);
        document.documentElement.dataset.emulationMediaId = media.entry.id;
        document.documentElement.dataset.emulationHostVersion = String(runtime.module._Emulation_BrowserHostVersion?.() ?? '');
        await mountPs1Firmware(context, fixedData);
        let entries = media.entries;
        if (context.variant === 'ps1' && media.validation?.metadata?.normalizeCue) {
          const { normalizeMountedCue } = await import(siteUrl(context, '/data-validator.mjs'));
          entries = await normalizeMountedCue(entries, media.primary);
        }
        const mounted = await context.framework.mountOwnerFiles(runtime.module, entries, {
          root: '/media', preservePaths: true, mode: 'memfs',
          onProgress: detail => context.setLoading('Mounting selected media…', detail.path || '', 55)
        });
        const primary = `${mounted.root}/${media.primary}`;
        context.setLoading('Starting emulator core…', context.config.engine || context.variant, 80);
        context.showRuntime('loading');
        applyProfile(context, context.preferences?.values().qualityProfile);
        context.shell.resize?.();
        runtime.module.callMain([
          '--system', context.variant,
          '--media', primary,
          ...(context.variant === 'ps1' ? ['--firmware-root', '/firmware'] : []),
          '--persistent-root', runtime.session.root,
          '--state-root', runtime.session.states
        ]);
        if (runtime.module._Emulation_BrowserRuntimeState?.() !== 2) {
          const diagnostic = runtime.nativeLog.slice(-8).join('\n');
          throw new Error(diagnostic || 'Native core stopped before entering its frame loop.');
        }
        if (context.variant === 'snes') runtime.audioOutput = scheduleSnesAudio(runtime.module);
        await resumeNativeAudio(runtime.module);
        context.shell.resize?.();
        let timer;
        try {
          await Promise.race([
            firstFrame,
            new Promise((_, reject) => {
              timer = setTimeout(() => reject(new Error('Native core produced no video frame.')), 15000);
            })
          ]);
        } finally {
          clearTimeout(timer);
        }
        if (runtime.videoError) throw new Error(runtime.videoError);
        runtime.state = 'gameplay';
        context.showRuntime('gameplay');
        requestAnimationFrame(() => context.shell.resize?.());
        startTelemetry();
        context.setLoading('Running', '', 100);
      } catch (error) {
        runtime.state = 'crashed';
        context.setEngineState('crashed');
        stopNative();
        await context.persistence.destroy().catch(failure => context.log(failure.message));
        throw error;
      }
    },

    resize(detail) {
      if (!runtime.module) return;
      // The framework owns the 4:3 layout decision; this native-managed SDL
      // adapter applies that exact logical rectangle to the backing store.
      runtime.module.setCanvasSize?.(detail.cssWidth, detail.cssHeight, false);
      runtime.module._Emulation_BrowserResize?.(detail.cssWidth, detail.cssHeight);
      publishTelemetry();
    },

    readEngineState() {
      return runtime.state;
    },

    captureLost() { releaseControllerActions(); },
    inputCaptureChanged() {},
    preferencesChanged(values, context) { applyProfile(context, values.qualityProfile); },
    contextLost(_event, context) {
      if (runtime.state !== 'gameplay') return;
      runtime.startupVideo?.stop();
      runtime.stateBeforeContextLoss = runtime.state;
      releaseControllerActions();
      runtime.audioOutput?.pause();
      runtime.module?._Emulation_BrowserContextLost?.();
      runtime.state = 'paused';
      context.setEngineState(runtime.state);
    },
    contextRestored(_event, context) {
      if (!runtime.module || runtime.state !== 'paused' || runtime.stateBeforeContextLoss !== 'gameplay') return;
      if (runtime.module._Emulation_BrowserContextRestored?.() === 0) {
        // Reporting a fatal error causes the framework to discard IDBFS.
        // First unload the core and await any final card writes. The usual
        // F10 retry remains available if the storage transaction fails.
        runtime.videoError = 'The console display could not recover. Reload this tab to restart.';
        context.elements.play.disabled = true;
        return exitToLibrary(true);
      }
      runtime.audioOutput?.resume();
      runtime.state = 'gameplay';
      context.shell.resize();
      context.setEngineState(runtime.state);
    }
  });
})();
