(() => {
  'use strict';

  // Browser WebGL contexts cannot negotiate a new sample count in place.
  // Use renderer controls shared by every engine and reset every owned cvar.
  function nativePreferences(values) {
    const level = values.qualityProfile === 'performance' ? 1 : values.qualityProfile === 'ultra' ? 3 : 2;
    // The engines split arguments beginning with '+' into console commands.
    // Keep names single-token on replay and within the native UTF-8 buffer.
    const clean = String(values.playerName || '').normalize('NFKC')
      .replace(/[^\p{L}\p{M}\p{N} ._'-]/gu, '').replace(/ +/g, ' ').trim();
    let playerName = '', used = 0;
    for (const char of clean) {
      const cp = char.codePointAt(0);
      used += cp < 128 ? 1 : cp < 2048 ? 2 : cp < 65536 ? 3 : 4;
      if (used > 31) break;
      playerName += char;
    }
    return { playerName: playerName.trim() || 'Player', engineArguments: [
      '+set', 'com_machineSpec', String(level),
      '+set', 'r_skipBump', level === 1 ? '1' : '0',
      '+set', 'image_anisotropy', level === 1 ? '1' : level === 2 ? '4' : '8'
    ] };
  }
  const scancodes = Object.freeze({
    Escape: 41, Enter: 40, NumpadEnter: 88, Backspace: 42, Tab: 43, Space: 44,
    Minus: 45, Equal: 46, BracketLeft: 47, BracketRight: 48, Backslash: 49,
    Semicolon: 51, Quote: 52, Backquote: 53, Comma: 54, Period: 55, Slash: 56,
    CapsLock: 57, F1: 58, F2: 59, F3: 60, F4: 61, F5: 62, F6: 63,
    F7: 64, F8: 65, F9: 66, F10: 67, F11: 68, F12: 69,
    PrintScreen: 70, ScrollLock: 71, Pause: 72,
    Insert: 73, Home: 74, PageUp: 75, Delete: 76, End: 77, PageDown: 78,
    ArrowRight: 79, ArrowLeft: 80, ArrowDown: 81, ArrowUp: 82,
    NumLock: 83, NumpadDivide: 84, NumpadMultiply: 85, NumpadSubtract: 86,
    NumpadAdd: 87, Numpad1: 89, Numpad2: 90, Numpad3: 91, Numpad4: 92,
    Numpad5: 93, Numpad6: 94, Numpad7: 95, Numpad8: 96, Numpad9: 97,
    Numpad0: 98, NumpadDecimal: 99,
    ShiftLeft: 225, ShiftRight: 229, ControlLeft: 224, ControlRight: 228,
    AltLeft: 226, AltRight: 230
  });
  const engines = Object.freeze({
    doom3: { worker: '/d3-worker.js', label: 'Doom 3' },
    'doom3-mp': { worker: '/d3-worker.js', label: 'Doom 3 multiplayer' },
    roe: { worker: '/d3-worker.js', label: 'Resurrection of Evil' },
    quake4: { worker: '/q4-worker.js', label: 'Quake 4' },
    'quake4-mp': { worker: '/q4-worker.js', label: 'Quake 4 multiplayer' },
    prey: { worker: '/prey-worker.js', label: 'Prey' }
  });
  const controllerGameplayKeys = Object.freeze({
    forward: 26,
    backward: 22,
    left: 4,
    right: 7,
    jump: 44,
    crouch: 6,
    reload: 21,
    weapon: 20,
    previousWeapon: 47,
    nextWeapon: 48,
    scoreboard: 43,
    sprint: 225,
    melee: 9,
    menu: 41
  });
  const controllerMenuKeys = Object.freeze({
    forward: 82,
    backward: 81,
    left: 80,
    right: 79,
    accept: 40,
    back: 41
  });
  // Prey's native Shift crouches, and its E binding replaces reload. Quake
  // 4's native selector is E. Never issue a second crouch for pressing LS.
  const preyControllerKeys = Object.freeze({ ...controllerGameplayKeys, sprint: 0, reload: 8, weapon: 39 });
  const q4ControllerKeys = Object.freeze({ ...controllerGameplayKeys, weapon: 8 });

  let worker = null;
  let ownerData = null;
  let started = false;
  let state = 'menu';
  let inputMode = 'menu';
  let resumeAvailable = false;
  let pendingResumeGesture = null;
  let launchGesture = null;
  let managedPlay = null;
  let loadingCapture = false;
  let lastEscape = -Infinity;
  let syntheticEscape = -Infinity;
  let captured = false;
  let lastResize = null;
  let nativeSize = null;
  let nativeReady = false;
  let rendererInterrupted = false;
  let rendererSavePending = false;
  let restartingRenderer = false;
  let targetFps = 60;
  let dynamicQuality = false;
  let renderScale = 1;
  let slowSamples = 0;
  let quality = null;
  let frameCounter = null;
  let completedFrames = 0;
  let workerBusy = null;
  let lifecycleBound = false;
  let forwardsBrowserFocus = false;
  let prey = false;
  let controllerMap = controllerGameplayKeys;
  const heldAcrossMenus = new Set();
  let lastControllerActions = null;
  const keyboardHeldKeys = new Map();
  const controllerHeldKeys = new Set();
  const controllerHeldButtons = new Set();
  const forwardedPointerButtons = new Set();
  // All three engines draw and hit-test the menu in 640 by 480 coordinates.
  // Use the last physical pointer location when switching to the right stick.
  let menuX = 320;
  let menuY = 240;
  let controllerLookX = 0;
  let controllerLookY = 0;
  let audioBridge = null;
  const proofMatch = String(document.location?.search || '')
    .match(/(?:^|[?&])proof(?:=([^&]*))?(?:&|$)/);
  const proofId = proofMatch
    ? decodeURIComponent(String(proofMatch[1] || 'enabled').replace(/\+/g, ' '))
    : null;
  const proof = proofMatch ? {
    schemaVersion: 1,
    proofId,
    variant: null,
    startedAt: new Date().toISOString(),
    lifecycle: [],
    states: [],
    capture: [],
    logs: [],
    input: {
      keyDown: 0, keyUp: 0, text: 0,
      pointerRelative: 0, pointerDx: 0, pointerDy: 0,
      pointerAbsolute: 0, pointerDown: 0, pointerUp: 0,
      captureChanges: 0, events: []
    },
    workerMessages: {},
    audio: { state: 'not-created', buffers: 0, sources: 0, starts: 0, messages: 0 },
    persistence: { ready: false, root: null, requests: 0 },
    errors: []
  } : null;
  if (proof) globalThis.__idtech4Proof = proof;
  let proofPublishTimer = null;

  function publishProof(immediate = false) {
    if (!proof) return;
    const publish = () => {
      proofPublishTimer = null;
      document.documentElement.dataset.idtech4Proof = JSON.stringify(proof);
    };
    if (immediate || typeof globalThis.setTimeout !== 'function') {
      publish();
    } else if (!proofPublishTimer) {
      proofPublishTimer = globalThis.setTimeout(publish, 250);
    }
  }
  publishProof(true);

  function proofNow() {
    const value = globalThis.performance?.now?.() ?? Date.now();
    return Math.round(Number(value) * 10) / 10;
  }

  function appendProof(collection, value, limit) {
    if (!proof) return;
    collection.push(value);
    if (collection.length > limit) collection.splice(0, collection.length - limit);
    publishProof();
  }

  function noteLifecycle(name, detail = {}) {
    if (proof) appendProof(proof.lifecycle, { at: proofNow(), name, ...detail }, 200);
  }

  function noteInput(message) {
    if (!proof || !message?.type) return;
    const event = { at: proofNow(), type: message.type };
    if (message.type === 'key') {
      if (message.down) proof.input.keyDown++; else proof.input.keyUp++;
      Object.assign(event, { scan: message.scan, key: message.key, down: Boolean(message.down), repeat: Boolean(message.repeat) });
    } else if (message.type === 'text') {
      proof.input.text++;
      event.codepoint = message.codepoint;
    } else if (message.type === 'pointer-relative') {
      proof.input.pointerRelative++;
      proof.input.pointerDx += Number(message.dx) || 0;
      proof.input.pointerDy += Number(message.dy) || 0;
      Object.assign(event, { dx: Number(message.dx) || 0, dy: Number(message.dy) || 0 });
    } else if (message.type === 'pointer-absolute') {
      proof.input.pointerAbsolute++;
      Object.assign(event, { x: message.x, y: message.y });
    } else if (message.type === 'pointer-button') {
      if (message.down) proof.input.pointerDown++; else proof.input.pointerUp++;
      Object.assign(event, { button: Number(message.button) || 0, down: Boolean(message.down) });
    } else if (message.type === 'capture') {
      proof.input.captureChanges++;
      event.captured = Boolean(message.captured);
    } else {
      return;
    }
    appendProof(proof.input.events, event, 400);
  }

  function noteOutbound(message) {
    if (!proof || !message?.type) return;
    noteInput(message);
    if (message.type === 'persist') proof.persistence.requests++;
    proof.workerMessages[`out:${message.type}`] = (proof.workerMessages[`out:${message.type}`] || 0) + 1;
    publishProof();
  }

  function noteInbound(message) {
    if (!proof || !message?.type) return;
    proof.workerMessages[`in:${message.type}`] = (proof.workerMessages[`in:${message.type}`] || 0) + 1;
    if (message.type === 'log') {
      const lines = String(message.text || '').split(/\r?\n/).filter(Boolean);
      for (const line of lines) appendProof(proof.logs, { at: proofNow(), text: line }, 4000);
    }
    if (message.type === 'persistence-ready') {
      proof.persistence.ready = true;
      proof.persistence.root = message.root || null;
    }
    if (message.type === 'engine-state' || message.type === 'ready') {
      appendProof(proof.states, {
        at: proofNow(), type: message.type, state: message.state || 'menu',
        inputMode: message.inputMode || null, resumeAvailable: message.resumeAvailable === true
      }, 500);
    }
    if (message.type === 'error') appendProof(proof.errors, { at: proofNow(), text: String(message.text || '') }, 100);
    publishProof();
  }

  function createAudioBridge() {
    const AudioContextClass = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!AudioContextClass) {
      document.documentElement.dataset.d3wasmAudioState = 'unavailable';
      if (proof) proof.audio.state = 'unavailable';
      publishProof();
      return null;
    }

    const context = new AudioContextClass({ latencyHint: 'interactive' });
    const master = context.createGain();
    const buffers = new Map();
    const sources = new Map();
    let starts = 0;
    master.connect(context.destination);

    const setAudioState = () => {
      document.documentElement.dataset.d3wasmAudioState = context.state;
      document.documentElement.dataset.d3wasmAudioBuffers = String(buffers.size);
      document.documentElement.dataset.d3wasmAudioStarts = String(starts);
      if (proof) Object.assign(proof.audio, {
        state: context.state,
        buffers: buffers.size,
        sources: sources.size,
        starts
      });
      publishProof();
    };
    context.addEventListener?.('statechange', setAudioState);
    setAudioState();

    function sourceRecord(id) {
      let source = sources.get(id);
      if (!source) {
        source = {
          buffer: 0, queue: [], scheduled: 0, nextStart: 0, nodes: new Set(),
          playing: false, looping: false, relative: false,
          gain: 1, pitch: 1, position: [0, 0, 0],
          referenceDistance: 1, maxDistance: 10000, rolloffFactor: 1
        };
        sources.set(id, source);
      }
      return source;
    }

    function decodeBuffer(record) {
      if (!record || record.audioBuffer) return record?.audioBuffer || null;
      const stereo = record.format === 0x1102 || record.format === 0x1103;
      const sixteenBit = record.format === 0x1101 || record.format === 0x1103;
      const channels = stereo ? 2 : 1;
      const bytesPerSample = sixteenBit ? 2 : 1;
      const frames = Math.floor(record.data.byteLength / (channels * bytesPerSample));
      if (!frames || !record.frequency) return null;
      const audioBuffer = context.createBuffer(channels, frames, record.frequency);
      const bytes = new Uint8Array(record.data);
      const view = new DataView(record.data);
      for (let channel = 0; channel < channels; channel++) {
        const output = audioBuffer.getChannelData(channel);
        for (let frame = 0; frame < frames; frame++) {
          const sample = frame * channels + channel;
          output[frame] = sixteenBit
            ? Math.max(-1, view.getInt16(sample * 2, true) / 32768)
            : (bytes[sample] - 128) / 128;
        }
      }
      record.audioBuffer = audioBuffer;
      return audioBuffer;
    }

    function setParam(param, value) {
      if (param && typeof param.setValueAtTime === 'function') {
        param.setValueAtTime(value, context.currentTime);
      } else if (param) {
        param.value = value;
      }
    }

    function updateNode(source, node) {
      setParam(node.gain.gain, Math.max(0, source.gain));
      setParam(node.audio.playbackRate, Math.max(0.01, source.pitch));
      if (!node.panner) return;
      node.panner.refDistance = Math.max(0.001, source.referenceDistance);
      node.panner.maxDistance = Math.max(node.panner.refDistance, source.maxDistance);
      node.panner.rolloffFactor = Math.max(0, source.rolloffFactor);
      if ('positionX' in node.panner) {
        setParam(node.panner.positionX, source.position[0]);
        setParam(node.panner.positionY, source.position[1]);
        setParam(node.panner.positionZ, source.position[2]);
      } else {
        node.panner.setPosition(...source.position);
      }
    }

    function stopSource(source) {
      for (const node of source.nodes) {
        try { node.audio.stop(); } catch (_) {}
        try { node.audio.disconnect(); } catch (_) {}
        try { node.gain.disconnect(); } catch (_) {}
        try { node.panner?.disconnect(); } catch (_) {}
      }
      source.nodes.clear();
      source.scheduled = 0;
      source.nextStart = 0;
      source.playing = false;
    }

    function scheduleBuffer(source, bufferId, when, loop) {
      const audioBuffer = decodeBuffer(buffers.get(bufferId));
      if (!audioBuffer) return when;
      const audio = context.createBufferSource();
      const gain = context.createGain();
      const panner = source.relative ? null : context.createPanner();
      const node = { audio, gain, panner };
      audio.buffer = audioBuffer;
      audio.loop = loop;
      audio.connect(gain);
      if (panner) {
        panner.panningModel = 'equalpower';
        panner.distanceModel = 'inverse';
        gain.connect(panner);
        panner.connect(master);
      } else {
        gain.connect(master);
      }
      updateNode(source, node);
      source.nodes.add(node);
      audio.addEventListener('ended', () => {
        source.nodes.delete(node);
        try { audio.disconnect(); } catch (_) {}
        try { gain.disconnect(); } catch (_) {}
        try { panner?.disconnect(); } catch (_) {}
      }, { once: true });
      audio.start(when);
      starts++;
      setAudioState();
      return loop ? when : when + audioBuffer.duration / Math.max(0.01, source.pitch);
    }

    function scheduleSource(source) {
      if (!source.playing) return;
      let when = Math.max(context.currentTime + 0.01, source.nextStart || 0);
      if (source.queue.length) {
        while (source.scheduled < source.queue.length) {
          when = scheduleBuffer(source, source.queue[source.scheduled], when, false);
          source.scheduled++;
        }
      } else if (source.buffer && !source.nodes.size) {
        when = scheduleBuffer(source, source.buffer, when, source.looping);
      }
      source.nextStart = when;
    }

    function updateListener(param, values) {
      const listener = context.listener;
      if (param === 0x1004 && values.length >= 3) {
        if ('positionX' in listener) {
          setParam(listener.positionX, values[0]);
          setParam(listener.positionY, values[1]);
          setParam(listener.positionZ, values[2]);
        } else {
          listener.setPosition(values[0], values[1], values[2]);
        }
      }
      if (param === 0x100f && values.length >= 6) {
        if ('forwardX' in listener) {
          setParam(listener.forwardX, values[0]);
          setParam(listener.forwardY, values[1]);
          setParam(listener.forwardZ, values[2]);
          setParam(listener.upX, values[3]);
          setParam(listener.upY, values[4]);
          setParam(listener.upZ, values[5]);
        } else {
          listener.setOrientation(...values.slice(0, 6));
        }
      }
    }

    return {
      close() {
        for (const source of sources.values()) stopSource(source);
        sources.clear();
        buffers.clear();
        master.disconnect();
        void context.close?.().catch(() => {});
      },
      resume() {
        const result = context.state === 'suspended' ? context.resume() : Promise.resolve();
        void result.then(setAudioState).catch(() => setAudioState());
      },
      handle(message) {
        if (proof) proof.audio.messages++;
        publishProof();
        switch (message.type) {
          case 'audio-init':
            this.resume();
            break;
          case 'audio-buffer':
            buffers.set(message.id, {
              format: message.format, frequency: message.frequency,
              data: message.data, audioBuffer: null
            });
            setAudioState();
            break;
          case 'audio-delete-buffer':
            buffers.delete(message.id);
            setAudioState();
            break;
          case 'audio-create-source':
            sourceRecord(message.id);
            break;
          case 'audio-delete-source': {
            const source = sources.get(message.id);
            if (source) stopSource(source);
            sources.delete(message.id);
            break;
          }
          case 'audio-source-int': {
            const source = sourceRecord(message.id);
            if (message.param === 0x1009) {
              stopSource(source);
              source.buffer = message.value;
              source.queue = [];
            } else if (message.param === 0x1007) {
              source.looping = Boolean(message.value);
            } else if (message.param === 0x202) {
              source.relative = Boolean(message.value);
            }
            break;
          }
          case 'audio-source-float': {
            const source = sourceRecord(message.id);
            if (message.param === 0x1003) source.pitch = message.value;
            if (message.param === 0x100a) source.gain = message.value;
            if (message.param === 0x1020) source.referenceDistance = message.value;
            if (message.param === 0x1023) source.maxDistance = message.value;
            if (message.param === 0x1021) source.rolloffFactor = message.value;
            for (const node of source.nodes) updateNode(source, node);
            break;
          }
          case 'audio-source-position': {
            const source = sourceRecord(message.id);
            source.position = [message.x, message.y, message.z];
            for (const node of source.nodes) updateNode(source, node);
            break;
          }
          case 'audio-source-queue': {
            const source = sourceRecord(message.id);
            source.queue.push(...message.buffers);
            scheduleSource(source);
            break;
          }
          case 'audio-source-unqueue': {
            const source = sourceRecord(message.id);
            const count = Math.min(message.count, source.queue.length);
            source.queue.splice(0, count);
            source.scheduled = Math.max(0, source.scheduled - count);
            break;
          }
          case 'audio-source-action': {
            const source = sourceRecord(message.id);
            if (message.action === 1) {
              if (!source.playing) {
                stopSource(source);
                source.playing = true;
              }
              scheduleSource(source);
            } else {
              stopSource(source);
            }
            break;
          }
          case 'audio-listener-float':
            if (message.param === 0x100a) setParam(master.gain, Math.max(0, message.value));
            break;
          case 'audio-listener-vector':
            updateListener(message.param, message.values || []);
            break;
        }
      }
    };
  }

  function resumeAudioBridge() {
    audioBridge?.resume();
  }


  function keyScan(code) {
    if (scancodes[code]) return scancodes[code];
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3) - 61;
    if (/^Digit[1-9]$/.test(code)) return 30 + Number(code.slice(5)) - 1;
    if (code === 'Digit0') return 39;
    return 0;
  }

  function selectedPolicy(manifest, variant) {
    const selected = manifest.variants?.[variant];
    if (!selected) throw new Error(`idtech4 data policy has no ${variant} variant.`);
    return {
      namespace: selected.namespace || manifest.namespace,
      version: selected.version || manifest.version,
      files: selected.files
    };
  }

  function recoverOwnerRead(ctx, progress) {
    // Use the framework's original per-file cache, persistence and validation.
    // Limit each Play request to one repeat of a failed fresh Blob read.
    const {cache, policies} = ownerData;
    delete document.documentElement.dataset.idtech4DataReadFailure;
    if (typeof cache?.getOrLoad !== 'function') return ownerData;
    let retried = false;
    async function getOrLoad(request) {
      const index = policies.findIndex(item => item.cacheKey === request.key);
      const policy = policies[index];
      if (!policy || policy.validator || policy.validate || typeof request.validate !== 'function' ||
          typeof policy.sha256 !== 'string' || !/^[0-9a-f]{64}$/i.test(policy.sha256)) {
        return cache.getOrLoad(request);
      }
      let failed;
      const attempt = {
        ...request,
        async validate(file) {
          try {
            return await request.validate(file);
          } catch (error) {
            if (error?.name === 'NotReadableError' && file instanceof Blob && file.size === policy.size) {
              failed = error;
            }
            throw error;
          }
        }
      };
      for (;;) {
        failed = null;
        try {
          return await cache.getOrLoad(attempt);
        } catch (cause) {
          if (!failed || failed !== cause || request.signal?.aborted) throw cause;
          const detail = {file: index + 1, count: policies.length, expectedBytes: policy.size};
          if (retried) {
            document.documentElement.dataset.idtech4DataReadFailure = JSON.stringify(detail);
            noteLifecycle('data-read-failed', detail);
            const error = new Error(
              'The browser could not read game file ' + detail.file + ' of ' + detail.count +
              '. A recovery attempt was already used. Close other game tabs and press Play to retry. If you’re using a private window, try a regular window. Keep site data to preserve saves.',
              {cause}
            );
            error.name = cause.name;
            throw error;
          }
          retried = true;
          // Even an entry that appeared during recovery must pass full validation.
          attempt.validateCached = request.validate;
          noteLifecycle('data-read-retry', detail);
          progress({key: policy.key, phase: 'read-retry'});
        }
      }
    }
    return ctx.framework.createOwnerDataSet({files: policies, cache: {...cache, getOrLoad}});
  }

  function preparationProgress(ctx, label) {
    // Each download reports its own byte count, but cache events report a
    // policy index and total file count. Weight both on one continuous scale.
    const ranges = new Map();
    let bytes = 0, lastPercent = 5, lastIndex = -1;
    ownerData.policies.forEach(({ key, size }, index) => {
      const weight = Number(size) || 1;
      ranges.set(key.toLowerCase(), { index, offset: bytes, weight });
      bytes += weight;
    });
    return detail => {
      const range = ranges.get(String(detail.key).toLowerCase());
      if (!range || range.index < lastIndex) return;
      if (detail.phase === 'read-retry') {
        ctx.setLoading(`Retrying ${label}…`, `${range.index + 1} of ${ranges.size} · ${lastPercent}%`, lastPercent);
        return;
      }
      let fraction;
      if (detail.phase === 'checking-cache') fraction = 0;
      else if (detail.phase === 'downloading') {
        fraction = Math.min(1, Math.max(0, detail.received / (detail.total || range.weight)));
      } else if (detail.phase === 'cached' || detail.phase === 'restored') fraction = 1;
      else return;
      // Leave 20% for multiplayer wake, worker startup and native initialization.
      const completed = range.offset + fraction * range.weight;
      const percent = Math.max(lastPercent, 5 + Math.floor(75 * completed / bytes));
      if (percent === lastPercent && range.index === lastIndex) return;
      lastPercent = percent;
      lastIndex = range.index;
      ctx.setLoading(`Preparing ${label}…`, `${range.index + 1} of ${ranges.size} · ${percent}%`, percent);
    };
  }

  function post(message) {
    if (!worker) return;
    noteOutbound(message);
    worker.postMessage(message);
  }

  function resizeNative() {
    if (!started || !nativeReady || !lastResize) return;
    const { requestedWidth: w, requestedHeight: h } = lastResize;
    if (!(w > 0 && h > 0)) return;
    const factor = Math.max(renderScale, 320 / w, 200 / h);
    const width = Math.round(w * factor);
    const height = Math.round(h * factor);
    if (nativeSize?.width === width && nativeSize.height === height) return;
    nativeSize = { width, height };
    document.documentElement.dataset.idtech4RenderSize = `${width}x${height}`;
    post({ type: 'resize', width, height });
  }

  function setRenderScale(next) {
    slowSamples = 0;
    renderScale = Math.max(0.625, Math.min(1, next));
    document.documentElement.dataset.idtech4RenderScale = String(renderScale);
    resizeNative();
  }

  function presentationPreferences(values) {
    targetFps = [30, 60, 120].includes(values.targetFps) ? values.targetFps : 60;
    dynamicQuality = values.dynamicQuality === true;
    document.documentElement.dataset.idtech4TargetFps = String(targetFps);
    document.documentElement.dataset.idtech4DynamicQuality = String(dynamicQuality);
    document.documentElement.dataset.idtech4Fps = '';
    quality.setTargetFps(targetFps);
    quality.setEnabled(false);
    workerBusy = null;
    slowSamples = 0;
  }

  function readNativeFrames() {
    if (!nativeReady || !started || state !== 'gameplay' || !pageHasFocus()) return null;
    return frameCounter ? Atomics.load(frameCounter, 0) : completedFrames;
  }

  function createPresentationController(ctx) {
    // Share only a four-byte completion counter. A worker on an origin
    // without cross-origin isolation sends bounded cumulative reports.
    if (globalThis.crossOriginIsolated && typeof SharedArrayBuffer === 'function') {
      frameCounter = new Uint32Array(new SharedArrayBuffer(4));
    }
    document.documentElement.dataset.idtech4FrameSource = frameCounter ? 'shared' : 'worker';
    return ctx.framework.createQualityController({
      profiles: [1, 0.875, 0.75, 0.625],
      sampleCount: 30,
      cooldown: 2000,
      targetFps,
      enabled: false,
      getFrameCount: readNativeFrames,
      onSample({fps}) {
        const count = readNativeFrames();
        if (count === null) return;
        document.documentElement.dataset.idtech4Frames = String(count);
        document.documentElement.dataset.idtech4Fps = fps.toFixed(1);
        // A 60 Hz display can limit a 120 FPS request even with a largely
        // idle renderer. Require two slow, busy windows before downscaling.
        const slow = fps < targetFps * 0.88;
        // Utilization arrives about once a second. At 60 or 120 FPS the
        // shell samples twice as often. A report may inform one window only.
        const busy = workerBusy;
        workerBusy = null;
        if (!slow || fps === 0) slowSamples = 0;
        else if (busy !== null) slowSamples = busy > 0.65 ? slowSamples + 1 : 0;
        const enabled = dynamicQuality && (!slow || (busy !== null && slowSamples >= 2));
        if (quality.state().enabled !== enabled) quality.setEnabled(enabled);
      },
      apply: setRenderScale
    });
  }

  function suspendPresentation() {
    quality?.stop();
    workerBusy = null;
    slowSamples = 0;
    document.documentElement.dataset.idtech4Fps = '';
  }

  function restartRenderer() {
    if (rendererSavePending || restartingRenderer) return;
    restartingRenderer = true;
    document.location.reload();
  }

  function updatePresentation(sample) {
    if (!frameCounter && Number.isSafeInteger(sample.completed) && sample.completed >= 0) {
      completedFrames = sample.completed;
    }
    if (sample.type !== 'frame-stats' || sample.targetFps !== targetFps || !(sample.elapsedMs > 0) ||
        !(sample.frames > 0) || readNativeFrames() === null) return;
    workerBusy = sample.busyMs / sample.elapsedMs;
  }

  function acceptsUncapturedPointer() {
    return inputMode === 'menu' || inputMode === 'console' || inputMode === 'continue';
  }

  function nativeMenuIntent(ctx, action) {
    if (!nativeReady || !['map', 'join', 'resume'].includes(action)) return;
    // Only the engine's command dispatcher can arm an actual map transition.
    // If the worker runs between down and up, the framework sees a rising
    // readCaptureIntent edge while still on the trusted pointerup stack.
    // Prey and Quake 4 can dispatch "close" before reporting the first
    // resumed frame. That command confirms the deferred Escape. Consume the
    // original key once, before clearing the pending gesture for loading.
    const escape = action === 'resume' && pendingResumeGesture?.event?.code === 'Escape' &&
      pendingResumeGesture.event.isTrusted ? pendingResumeGesture : null;
    const candidate = launchGesture || escape;
    const gesture = candidate && proofNow() <= candidate.expires && pageHasFocus() ? candidate : null;
    launchGesture = null;
    pendingResumeGesture = null;
    controllerModeChanged();
    state = 'loading';
    inputMode = 'loading';
    suspendPresentation();
    resumeAvailable = false;
    // The native difficulty timeline and its delayed map command are the
    // same action. A second confirmation must not discard a pending request.
    loadingCapture = Boolean(gesture || captured || loadingCapture);
    document.documentElement.dataset.idtech4InputMode = inputMode;
    document.documentElement.dataset.idtech4MenuAction = action;
    noteLifecycle('native-menu-intent', { action, phase: gesture?.event ? 'released' : gesture ? 'pressed' : 'none' });
    ctx.showRuntime('loading');
    if (gesture?.event && !captured) {
      // Fast taps can complete before the native event queue is pumped.
      // Ask once while that activation is still usable, without faking play.
      noteCaptureEvent('launch-request', gesture.event);
      ctx.setEngineState('loading', { capture: true, event: gesture.event });
    }
  }

  function cancelLoadingCapture() {
    managedPlay = null;
    pendingResumeGesture = null;
    launchGesture = null;
    loadingCapture = false;
  }

  function releaseForwardedPointerButtons() {
    for (const button of forwardedPointerButtons) {
      if (!controllerHeldButtons.has(button)) post({ type: 'pointer-button', button, down: false });
    }
    forwardedPointerButtons.clear();
  }

  function forwardPointerButton(button, down, x, y) {
    if (down) forwardedPointerButtons.add(button); else forwardedPointerButtons.delete(button);
    if (controllerHeldButtons.has(button)) return;
    post({ type: 'pointer-button', button, down, x, y });
  }

  function releasePhysicalInput() {
    for (const [scan, key] of keyboardHeldKeys) {
      if (!controllerHeldKeys.has(scan)) post({ type: 'key', scan, key, down: false });
    }
    keyboardHeldKeys.clear();
    releaseForwardedPointerButtons();
  }

  function honorKeyboardResumeGesture(ctx, event) {
    // A submenu Escape is ambiguous until native code confirms the change.
    const preyPause = prey && state === 'paused' && inputMode === 'menu';
    if (!resumeAvailable && !preyPause) {
      if (forwardsBrowserFocus && state === 'paused' && inputMode === 'menu' &&
          event.isTrusted && event.code === 'Escape') {
        // During Quake 4's menu animation the reported availability can be
        // stale. Only an actual native close command may consume this key.
        pendingResumeGesture = { event, expires: proofNow() + 1000, requiresResume: true };
      }
      return;
    }
    const exitsMenu = inputMode === 'menu' && event.code === 'Escape';
    const exitsConsole = inputMode === 'console' &&
      (event.code === 'Backquote' || event.code === 'Escape');
    const continues = forwardsBrowserFocus && inputMode === 'continue' &&
      !['CapsLock', 'ScrollLock', 'PrintScreen', 'AltRight'].includes(event.code);
    if (!exitsMenu && !exitsConsole && !continues) return;
    if (forwardsBrowserFocus || preyPause) {
      // Quake 4's menu has an exit animation. Wait for its actual gameplay
      // report before capturing; an intermediate paused report must not undo
      // an optimistic request. The browser owns activation/re-lock permission.
      pendingResumeGesture = { event, expires: proofNow() + 1000 };
      return;
    }
    state = 'gameplay';
    inputMode = 'gameplay';
    resumeAvailable = false;
    ctx.setEngineState('gameplay', { capture: true, event });
  }

  function noteCaptureEvent(kind, event) {
    if (!proof) return;
    appendProof(proof.capture, {
      at: proofNow(), kind, trusted: event?.isTrusted === true,
      locked: Boolean(document.pointerLockElement),
      focused: pageHasFocus(), active: globalThis.navigator?.userActivation?.isActive ?? null,
      state, inputMode, message: String(event?.message || '')
    }, 100);
  }

  function setControllerKey(scan, down) {
    if (!scan || controllerHeldKeys.has(scan) === down) return;
    if (down) controllerHeldKeys.add(scan); else controllerHeldKeys.delete(scan);
    if (keyboardHeldKeys.has(scan)) return;
    post({ type: 'key', scan, key: 0, down, repeat: false });
  }

  function setControllerButton(button, down) {
    if (controllerHeldButtons.has(button) === down) return;
    if (down) controllerHeldButtons.add(button); else controllerHeldButtons.delete(button);
    if (forwardedPointerButtons.has(button)) return;
    post({ type: 'pointer-button', button, down });
  }

  function releaseController() {
    for (const scan of Array.from(controllerHeldKeys)) setControllerKey(scan, false);
    for (const button of Array.from(controllerHeldButtons)) setControllerButton(button, false);
    controllerLookX = 0;
    controllerLookY = 0;
  }

  function controllerModeChanged() {
    // A held Start, Enter or trigger must not immediately select an item in
    // the new menu or be interpreted as an in-game action on the next frame.
    for (const [name, value] of Object.entries(lastControllerActions || {})) {
      if (Math.abs(Number(value)) >= 0.5) heldAcrossMenus.add(name);
    }
    releaseController();
  }

  function applyControllerKeys(actions, mapping) {
    const wanted = new Set();
    for (const [action, scan] of Object.entries(mapping)) {
      if (Number(actions[action]) >= 0.5) wanted.add(scan);
    }
    for (const scan of Array.from(controllerHeldKeys)) {
      if (!wanted.has(scan)) setControllerKey(scan, false);
    }
    for (const scan of wanted) setControllerKey(scan, true);
  }

  function bindPersistenceLifecycle() {
    if (lifecycleBound) return;
    lifecycleBound = true;
    const flush = () => { if (started) post({ type: 'persist' }); };
    const focus = focused => {
      if (!focused) {
        suspendPresentation();
        cancelLoadingCapture();
        releasePhysicalInput();
        releaseController();
      } else if (nativeReady && started && state === 'gameplay') quality.start();
      if (started && forwardsBrowserFocus) post({ type: 'focus', focused });
    };
    document.addEventListener('visibilitychange', () => {
      focus(pageHasFocus());
      if (document.visibilityState === 'hidden') flush();
    });
    globalThis.addEventListener?.('focus', () => focus(pageHasFocus()));
    globalThis.addEventListener?.('blur', () => focus(false));
    globalThis.addEventListener?.('pagehide', () => { focus(false); flush(); });
    globalThis.addEventListener?.('beforeunload', flush);
  }

  function pageHasFocus() {
    return document.visibilityState !== 'hidden' && document.hasFocus();
  }

  function isPhysicalModifier(code) {
    return ['ControlLeft', 'ControlRight', 'AltLeft', 'AltRight'].includes(code);
  }

  function heldArrow(event, canvas) {
    // Scope modified movement to the focused, locked game. Preserve Alt+Left
    // and Alt+Right (browser history), shortcut letters, AltGraph and Meta.
    if (!nativeReady || !captured || state !== 'gameplay' || inputMode !== 'gameplay' ||
        document.pointerLockElement !== canvas || !pageHasFocus() || event.shiftKey ||
        event.metaKey || event.getModifierState?.('AltGraph')) return false;
    const vertical = event.code === 'ArrowUp' || event.code === 'ArrowDown';
    if (event.ctrlKey && !event.altKey && (keyboardHeldKeys.has(224) || keyboardHeldKeys.has(228))) {
      return vertical || event.code === 'ArrowLeft' || event.code === 'ArrowRight';
    }
    return vertical && event.altKey && !event.ctrlKey && (keyboardHeldKeys.has(226) || keyboardHeldKeys.has(230));
  }

  function bindInput(ctx) {
    if (proof) {
      document.addEventListener('pointerlockchange', event => noteCaptureEvent('change', event));
      document.addEventListener('pointerlockerror', event => noteCaptureEvent('error', event));
    }
    document.addEventListener('keydown', event => {
      resumeAudioBridge();
      if (!event.repeat) {
        pendingResumeGesture = null;
        launchGesture = null;
      }
      // Physical Ctrl/Alt presses already carry their own modifier flags.
      const physicalModifier = isPhysicalModifier(event.code);
      const gameArrow = (event.ctrlKey || event.altKey) && heldArrow(event, ctx.elements.canvas);
      if (!started || event.metaKey || ((event.ctrlKey || event.altKey) && !physicalModifier && !gameArrow)) return;
      const scan = keyScan(event.code);
      // A shortcut that began outside the game cannot become a held action
      // on auto-repeat after the modifier is released or focus returns.
      if (!scan || (event.repeat && !keyboardHeldKeys.has(scan))) return;
      if (event.code === 'Escape') {
        lastEscape = proofNow();
        loadingCapture = false;
        if (lastEscape - syntheticEscape < 120) return;
      }
      if (!event.repeat && event.isTrusted && event.code === 'Enter' && inputMode === 'menu') {
        launchGesture = { event, expires: proofNow() + 1000 };
      }
      const key = event.key.length === 1 ? event.key.charCodeAt(0) : 0;
      keyboardHeldKeys.set(scan, key);
      if (!controllerHeldKeys.has(scan)) post({ type: 'key', scan, key, down: true, repeat: event.repeat });
      if (!event.repeat) honorKeyboardResumeGesture(ctx, event);
      // The physical scan code toggles the console.  Sending the printable
      // backquote as text as well inserts a stray character into commands.
      if (!controllerHeldKeys.has(scan) && event.code !== 'Backquote' && event.key.length === 1 && !event.repeat) {
        post({ type: 'text', codepoint: event.key.charCodeAt(0) });
      }
      // F5 must reach native quicksave without refreshing the entire game.
      if (['Escape', 'Enter', 'Tab', 'Backspace', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', ' ', 'F5', 'F6', 'F7', 'F9'].includes(event.key)) event.preventDefault();
    }, true);
    document.addEventListener('keyup', event => {
      if (!started) return;
      const scan = keyScan(event.code);
      if (!scan) return;
      if (!keyboardHeldKeys.has(scan) && !isPhysicalModifier(event.code)) return;
      const key = keyboardHeldKeys.get(scan) ?? (event.key.length === 1 ? event.key.charCodeAt(0) : 0);
      keyboardHeldKeys.delete(scan);
      if (!controllerHeldKeys.has(scan)) post({ type: 'key', scan, key, down: false });
    }, true);
    ctx.elements.canvas.addEventListener('pointermove', event => {
      if (captured && document.pointerLockElement === ctx.elements.canvas) {
        post({ type: 'pointer-relative', dx: event.movementX, dy: event.movementY });
      }
    });
    const forwardCapturedPointerButton = event => {
      resumeAudioBridge();
      if (!started || !captured || document.pointerLockElement !== ctx.elements.canvas) return;
      const button = Number(event.button) || 0;
      forwardPointerButton(button, event.type === 'pointerdown');
      event.preventDefault();
    };
    document.addEventListener('pointerdown', forwardCapturedPointerButton, true);
    document.addEventListener('pointerup', forwardCapturedPointerButton, true);
    document.addEventListener('pointercancel', () => {
      cancelLoadingCapture();
      releaseForwardedPointerButtons();
    }, true);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(ctx) {
      const descriptor = engines[ctx.variant];
      if (!descriptor) throw new Error(`Unsupported id Tech 4 variant: ${ctx.variant}`);
      forwardsBrowserFocus = descriptor.worker === '/q4-worker.js';
      prey = ctx.variant === 'prey';
      controllerMap = prey ? preyControllerKeys : forwardsBrowserFocus ? q4ControllerKeys : controllerGameplayKeys;
      quality = createPresentationController(ctx);
      if (proof) proof.variant = ctx.variant;
      publishProof();
      noteLifecycle('init', { variant: ctx.variant });
      const manifest = await fetch('/wasm-game-data.json', { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`id Tech 4 data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      const policy = selectedPolicy(manifest, ctx.variant);
      // Most archives are hundreds of MB. Keep signature and size checks
      // for routine restores and let a repair run rehash just one archive.
      // A newly fetched file always goes through full digest validation.
      const verifyKey = new URLSearchParams(document.location.search).get('idtech4VerifyCache')?.toLowerCase();
      ownerData = ctx.framework.createOwnerDataSet({
        namespace: policy.namespace,
        version: policy.version,
        files: policy.files.map(spec => ({
          ...spec, mountName: spec.mountName || spec.path, validateCached: verifyKey === spec.key.toLowerCase()
        }))
      });
      ctx.elements.canvas.id = 'canvas';
      ctx.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      if (ctx.variant === 'doom3-mp') {
        // The managed launcher is a direct +connect action. Unlike the other
        // titles it has no intermediate in-engine JOIN button.
        ctx.elements.form.addEventListener('submit', event => {
          if (!event.isTrusted || !pageHasFocus() || globalThis.navigator?.userActivation?.isActive === false) return;
          managedPlay = event;
          // Native submit listeners can be separated by a microtask checkpoint.
          // Retain the activation until the framework's submit handler runs.
          globalThis.setTimeout?.(() => { if (managedPlay === event) managedPlay = null; }, 0);
        }, true);
      }
      bindInput(ctx);
      bindPersistenceLifecycle();
      noteLifecycle('initialized', { files: policy.files.length });
    },

    async start(ctx) {
      if (rendererInterrupted) return restartRenderer();
      if (state === 'crashed') {
        document.location.reload();
        return;
      }
      if (started) return;
      const descriptor = engines[ctx.variant];
      noteLifecycle('start-requested');
      if (descriptor.worker === '/d3-worker.js' || descriptor.worker === '/q4-worker.js' || descriptor.worker === '/prey-worker.js') {
        audioBridge ||= createAudioBridge();
      }
      resumeAudioBridge();
      void ctx.shell.resumeAudio();
      let data, width, height, preferences, offscreen;
      try {
        if (managedPlay) {
          const event = managedPlay;
          managedPlay = null;
          state = 'loading';
          inputMode = 'connecting';
          loadingCapture = true;
          document.documentElement.dataset.idtech4InputMode = inputMode;
          document.documentElement.dataset.idtech4MenuAction = 'join';
          // Re-evaluate the loading overlay with active capture intent so the
          // shell keeps the canvas visible during data and match startup.
          ctx.showLoading();
          ctx.setEngineState('loading', { capture: true, event });
        }
        ctx.setLoading(`Preparing ${descriptor.label}…`, '', 5);
        const onProgress = preparationProgress(ctx, descriptor.label);
        data = await ctx.dataClient.load(recoverOwnerRead(ctx, onProgress), {onProgress});
        document.documentElement.dataset.wasmDataSource = data.entries.every(entry => entry.cached) ? 'cache' : 'container';
        noteLifecycle('data-ready', {
          source: document.documentElement.dataset.wasmDataSource,
          entries: data.entries.length
        });
        if (ctx.variant === 'doom3-mp') {
          ctx.setLoading('Starting Doom 3 multiplayer…', '', 85);
          const response = await fetch('/api/doom3/wake', {
            method: 'POST', credentials: 'same-origin', cache: 'no-store',
            signal: AbortSignal.timeout(60000)
          });
          if (!response.ok) throw new Error(`Doom 3 match startup failed with HTTP ${response.status}.`);
          const match = await response.json();
          if (match.state !== 'running' || match.connect !== '127.0.0.1:27666') {
            throw new Error('Doom 3 managed match is not ready.');
          }
          noteLifecycle('managed-match-ready', {map: match.map});
        }
        ctx.setLoading(`Starting ${descriptor.label}…`, '', 90);
        const canvas = ctx.elements.canvas;
        preferences = ctx.preferences.values();
        presentationPreferences(preferences);
        width = Math.max(640, Number(lastResize?.requestedWidth || canvas.width || 1280));
        height = Math.max(480, Number(lastResize?.requestedHeight || canvas.height || 720));
        nativeSize = { width, height };
        document.documentElement.dataset.idtech4RenderSize = `${width}x${height}`;
        worker = new Worker(descriptor.worker);
        offscreen = canvas.transferControlToOffscreen();
      } catch (error) {
        worker?.terminate();
        worker = null;
        cancelLoadingCapture();
        state = inputMode = 'menu';
        document.documentElement.dataset.idtech4InputMode = inputMode;
        throw error;
      }
      let startupTimer;
      let rendererTimer, deferredRendererFailure;
      const finishRendererSave = text => {
        if (rendererTimer !== undefined) globalThis.clearTimeout?.(rendererTimer);
        rendererTimer = undefined;
        rendererSavePending = false;
        ctx.elements.play.disabled = false;
        if (deferredRendererFailure) {
          const reason = deferredRendererFailure;
          deferredRendererFailure = null;
          fail(reason + (text ? ' ' + text : ''));
          return;
        }
        ctx.setStatus(text, true);
      };
      const cancelStartupTimer = () => {
        if (startupTimer !== undefined) globalThis.clearTimeout?.(startupTimer);
        startupTimer = undefined;
      };
      const fail = reason => {
        if (state === 'crashed') return;
        cancelStartupTimer();
        const text = String(reason || `${descriptor.label} worker failed.`);
        // A worker error need not stop its pending IDBFS transaction. Wait
        // for the existing flush or its deadline before terminating it.
        if (rendererInterrupted && rendererSavePending) {
          deferredRendererFailure ||= text;
          ctx.setStatus(deferredRendererFailure + ' Waiting for a pending save before reload.', true);
          return;
        }
        cancelLoadingCapture();
        state = 'crashed';
        started = false;
        suspendPresentation();
        worker.terminate();
        worker = null;
        releasePhysicalInput();
        releaseController();
        audioBridge?.close();
        audioBridge = null;
        ctx.log(`ERROR: ${text}`);
        // A transferred canvas cannot be transferred again. Make the failure
        // visible and offer a fresh document instead of an invalid retry.
        ctx.showLauncher();
        ctx.setEngineState('crashed', { message: text });
        ctx.setStatus(text, true);
        ctx.elements.play.textContent = 'Reload game';
      };
      worker.onmessage = event => {
        if (state === 'crashed') return;
        const message = event.data || {};
        if (message.type === 'renderer-lost' && !rendererInterrupted) {
          cancelStartupTimer();
          cancelLoadingCapture();
          rendererInterrupted = true;
          started = nativeReady = false;
          state = 'paused';
          inputMode = 'menu';
          document.documentElement.dataset.idtech4InputMode = inputMode;
          suspendPresentation();
          releasePhysicalInput();
          releaseController();
          audioBridge?.close();
          audioBridge = null;
          ctx.showLauncher();
          ctx.setEngineState('paused');
          ctx.setStatus('Graphics context lost. Saving files before restarting the renderer.', true);
          ctx.elements.play.textContent = 'Restart game';
          rendererSavePending = true;
          ctx.elements.play.disabled = true;
          rendererTimer = globalThis.setTimeout?.(() => {
            if (state !== 'crashed') finishRendererSave('Graphics context lost. Saving is taking longer than expected. Restarting now may lose recent changes.');
          }, 15000);
          return;
        }
        if (rendererInterrupted) {
          // A restored WebGL context has no engine textures or buffers. A
          // fresh document provides a transferable canvas for a clean boot.
          if (message.type === 'error') return fail(message.text);
          if (message.type === 'renderer-restored') restartRenderer();
          if (message.type === 'renderer-saved') {
            finishRendererSave(deferredRendererFailure ? '' : 'Graphics context lost. Waiting for graphics to return, or restart now.');
          }
          if (message.type === 'renderer-save-failed') {
            ctx.log('Save failed after graphics loss: ' + message.text);
            finishRendererSave('Graphics context lost. Recent changes could not be saved. Restart to try again.');
          }
          return;
        }
        noteInbound(message);
        if (message.type === 'capture-intent') return nativeMenuIntent(ctx, message.action);
        if (message.type === 'native-preferences') {
          const {level, skipBump, anisotropy, nameApplied} = message;
          document.documentElement.dataset.idtech4NativePreferences =
            JSON.stringify({level, skipBump, anisotropy, nameApplied});
          if (!nameApplied && ctx.config.identity) ctx.log('The engine changed the requested player name.');
          return;
        }
        if (message.type === 'frame-stats' || message.type === 'frame-count') return updatePresentation(message);
        if (message.type?.startsWith('audio-')) {
          audioBridge?.handle(message);
          return;
        }
        if (message.type === 'log') ctx.log(message.text);
        if (message.type === 'persistence-ready') {
          ctx.log(`Save/config persistence restored at ${message.root}.`);
          if (!nativeReady) ctx.setLoading(`Starting ${descriptor.label}…`, '', 95);
        }
        if (message.type === 'engine-state' || message.type === 'ready') {
          if (state !== message.state || (message.inputMode && message.inputMode !== inputMode)) controllerModeChanged();
          state = message.state || 'menu';
          if (!nativeReady) {
            cancelStartupTimer();
            ctx.setLoading('', '', 100);
            if (captured) post({ type: 'capture', captured: true });
          }
          nativeReady = true;
          if (state !== 'gameplay') {
            suspendPresentation();
            quality.setProfile(0);
          } else {
            resizeNative();
            if (pageHasFocus()) quality.start();
          }
          inputMode = message.inputMode || (state === 'gameplay' ? 'gameplay' : 'menu');
          resumeAvailable = message.resumeAvailable === true;
          document.documentElement.dataset.idtech4InputMode = inputMode;
          document.documentElement.dataset.idtech4Cinematic = message.cinematicKind || '';
          const cinematic = state === 'loading' && inputMode === 'cinematic';
          const connecting = state === 'loading' && (inputMode === 'connecting' || inputMode === 'loading');
          loadingCapture = (cinematic || connecting) && (loadingCapture || captured ||
            Boolean(pendingResumeGesture && !pendingResumeGesture.requiresResume &&
              proofNow() <= pendingResumeGesture.expires && pageHasFocus()));
          if (state !== 'loading') launchGesture = null;
          ctx.showRuntime(state);
          if ((state === 'gameplay' || cinematic) && pendingResumeGesture) {
            const { event: gesture, expires, requiresResume } = pendingResumeGesture;
            pendingResumeGesture = null;
            if (requiresResume || proofNow() > expires || !pageHasFocus()) return;
            noteCaptureEvent('resume-request', gesture);
            // Inactive transient activation does not by itself prohibit a
            // re-lock after an API release. Let the browser decide permission.
            ctx.setEngineState(state, { capture: true, event: gesture });
          } else if (state === 'menu') {
            pendingResumeGesture = null;
          }
        }
        if (message.type === 'error') fail(message.text);
      };
      worker.onmessageerror = () => fail(`${descriptor.label} could not read the game worker's response.`);
      worker.onerror = event => {
        if (proof) appendProof(proof.errors, { at: proofNow(), text: String(event.message || 'Worker error') }, 100);
        fail(`${descriptor.label} worker failed: ${event.message || 'Unknown error'}`);
      };
      started = true;
      if (proof) {
        proof.workerMessages['out:start'] = (proof.workerMessages['out:start'] || 0) + 1;
        publishProof();
      }
      noteLifecycle('worker-started', { worker: descriptor.worker, width, height });
      const launch = {
        type: 'start', canvas: offscreen, variant: ctx.variant,
        ...(ctx.variant === 'doom3-mp' ? {managedMultiplayer: true} : {}),
        ...(forwardsBrowserFocus ? { focused: pageHasFocus() } : {}),
        entries: data.entries.map(entry => ({ path: entry.policy.mountName || entry.policy.path, file: entry.file })),
        width, height, targetFps, frameCounter, ...nativePreferences(preferences),
        persistence: {
          namespace: ctx.persistence.namespace,
          root: ctx.persistence.root,
          debounceMs: Number(ctx.config.persistence.debounceMs ?? 750),
          intervalMs: Number(ctx.config.persistence.intervalMs ?? 5000),
          requestDurability: ctx.config.persistence.requestDurability !== false,
          frameworkScript: '/shared-shell/wasm-game-framework.js',
          frameworkVersion: '0.9.6'
        }
      };
      // Asset transfer and any dedicated server wake finished earlier. Detect
      // a worker that never reaches its first native state, including a silent
      // failure during WebAssembly startup. Hidden tabs may suspend workers.
      const checkStartup = () => {
        if (nativeReady || state === 'crashed') return;
        if (document.visibilityState === 'hidden') {
          startupTimer = globalThis.setTimeout(checkStartup, 180000);
          return;
        }
        fail(`${descriptor.label} timed out while starting. Reload to try again.`);
      };
      startupTimer = globalThis.setTimeout?.(checkStartup, 180000);
      try { worker.postMessage(launch, [offscreen]); } catch (error) { fail(error.message); }
    },

    readEngineState() { return state; },
    readCaptureIntent() { return state === 'gameplay' || (state === 'loading' && loadingCapture); },
    resize(detail) {
      lastResize = detail;
      resizeNative();
    },
    pointerMove(detail) {
      if (started && !captured && acceptsUncapturedPointer()) {
        menuX = detail.x;
        menuY = detail.y;
        post({ type: 'pointer-absolute', x: detail.x, y: detail.y });
      }
    },
    pointerButton(detail, event) {
      if (!started) return;
      resumeAudioBridge();
      const button = Number(detail.button) || 0;
      const down = Boolean(detail.pressed);
      if (down) {
        pendingResumeGesture = null;
        launchGesture = null;
      }
      const wasForwarded = forwardedPointerButtons.has(button);
      if (!captured && !acceptsUncapturedPointer() && !(wasForwarded && !down)) return;
      if (down && button === 0 && event?.isTrusted && inputMode === 'menu') {
        launchGesture = { pointerId: event.pointerId, expires: proofNow() + 1000 };
      } else if (!down && launchGesture) {
        if (button === 0 && wasForwarded && event?.isTrusted && event.pointerId === launchGesture.pointerId) {
          launchGesture.event = event;
          launchGesture.expires = proofNow() + 1000;
        } else launchGesture = null;
      }
      if (down && !captured && Number.isFinite(detail.x) && Number.isFinite(detail.y)) {
        // A tap can arrive without pointermove. The native button entry points
        // only take button/down, so position the native cursor first.
        menuX = detail.x;
        menuY = detail.y;
        post({ type: 'pointer-absolute', x: menuX, y: menuY });
      }
      forwardPointerButton(button, down, detail.x, detail.y);
      if (!down && wasForwarded && button === 0 && event && (resumeAvailable ||
          (prey && state === 'paused'))) {
        // A root-menu click may resume or enter a submenu. Only a following
        // native gameplay transition authorizes the pending capture request.
        pendingResumeGesture = { event, expires: proofNow() + 1000 };
      }
    },
    controllerFrame(detail) {
      if (!started || !nativeReady || state === 'loading' || !detail.actions || !pageHasFocus()) return;
      lastControllerActions = detail.actions;
      const actions = heldAcrossMenus.size ? { ...detail.actions } : detail.actions;
      for (const name of heldAcrossMenus) {
        if (Math.abs(Number(actions[name]) || 0) < 0.5) heldAcrossMenus.delete(name);
        else actions[name] = 0;
      }
      if (state === 'gameplay') {
        applyControllerKeys(actions, controllerMap);
        setControllerButton(0, Number(actions.attack) >= 0.5);
        setControllerButton(2, Number(actions.altAttack) >= 0.5);
        const scale = Math.max(1, Number(detail.deltaMs) || 16.667) * 0.45;
        controllerLookX += Number(actions.lookX || 0) * scale;
        controllerLookY += Number(actions.lookY || 0) * scale;
        const dx = Math.trunc(controllerLookX);
        const dy = Math.trunc(controllerLookY);
        controllerLookX -= dx;
        controllerLookY -= dy;
        if (dx || dy) post({ type: 'pointer-relative', dx, dy });
        return;
      }
      // Native GUIs include mouse-only controls. Deliver real native pointer
      // events without drawing a second cursor or capturing the browser.
      const pointMenu = inputMode === 'menu' && !captured;
      if (pointMenu && (actions.lookX || actions.lookY)) {
        const scale = Math.min(50, Math.max(1, Number(detail.deltaMs) || 16.667)) * 0.45;
        menuX = Math.max(0, Math.min(639, menuX + Number(actions.lookX || 0) * scale));
        menuY = Math.max(0, Math.min(479, menuY + Number(actions.lookY || 0) * scale));
        post({ type: 'pointer-absolute', x: menuX, y: menuY });
      }
      setControllerButton(0, pointMenu && Number(actions.attack) >= 0.5);
      setControllerButton(2, false);
      applyControllerKeys({
        forward: actions.forward,
        backward: actions.backward,
        left: actions.left,
        right: actions.right,
        accept: Math.max(Number(actions.jump) || 0, pointMenu ? 0 : Number(actions.attack) || 0),
        back: Math.max(Number(actions.crouch) || 0, Number(actions.menu) || 0)
      }, controllerMenuKeys);
    },
    controllerChanged() {
      lastControllerActions = null;
      heldAcrossMenus.clear();
      releaseController();
    },
    inputCaptureChanged(nextCaptured) {
      const next = Boolean(nextCaptured);
      if (captured && !next && state === 'loading') {
        cancelLoadingCapture();
        // Chrome can consume Escape to release pointer lock. During a movie
        // the framework intentionally does not open the gameplay pause menu.
        // Send the native key pair once so the GUI/game decides how to skip.
        if (inputMode === 'cinematic' && pageHasFocus() && proofNow() - lastEscape >= 120) {
          syntheticEscape = proofNow();
          post({ type: 'key', scan: 41, key: 0, down: true, repeat: false });
          post({ type: 'key', scan: 41, key: 0, down: false, repeat: false });
        }
      }
      if (captured && !next) releaseForwardedPointerButtons();
      captured = next;
      if (started) post({ type: 'capture', captured });
    },
    captureLost() { if (started) post({ type: 'open-menu' }); },
    contextLost(event) {
      event?.preventDefault?.();
      if (started) post({ type: 'renderer-lost' });
    },
    contextRestored() {
      if (worker) post({ type: 'renderer-restored' });
    },
    preferencesChanged(values) {
      if (!started) return;
      presentationPreferences(values);
      post({ type: 'preferences', targetFps, ...nativePreferences(values) });
      quality.setProfile(0);
    }
  });
})();
