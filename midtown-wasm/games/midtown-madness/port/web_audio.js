// Emscripten --pre-js. Each modularized engine gets its own context and handles.
var MM1WebAudio = (() => {
  'use strict';

  const voices = new Map();
  const gestures = ['pointerdown', 'pointerup', 'touchend', 'keydown', 'click'];
  let nextHandle = 1;
  let ctx = null, master = null, listening = false;

  function context() { return ctx && ctx.state !== 'closed' ? ctx : null; }
  function ready() { return !!(context() && master); }
  function voice(handle) { return ready() ? voices.get(handle) || null : null; }

  function syncGestures() {
    const needed = ready() && ctx.state !== 'running';
    if (needed === listening || typeof window === 'undefined') return;
    listening = needed;
    for (const event of gestures) {
      if (needed) window.addEventListener(event, unlock, true);
      else window.removeEventListener(event, unlock, true);
    }
  }

  // Sources can be scheduled against a suspended clock. Only request a
  // resume inside an actual user event, and leave the hooks armed on refusal.
  function unlock(event) {
    if (!event.isTrusted || !ready() || ctx.state === 'running') return;
    try {
      ctx.resume().then(syncGestures, syncGestures);
    } catch {
      syncGestures();
    }
  }

  function disconnect(node) {
    if (node) node.disconnect();
  }

  function disposeGraph(graph) {
    for (const node of [graph.gain, graph.spatial, graph.upmix, graph.pan, graph.left, graph.right, graph.output])
      disconnect(node);
  }

  // DirectSound attenuates the opposite channel independently. An equal-power
  // StereoPannerNode would mix stereo channels together. Explicit stereo input
  // duplicates mono at unity and keeps the original channels of stereo PCM.
  function stereoGain() {
    const gain = ctx.createGain();
    gain.channelCount = 2;
    gain.channelCountMode = 'explicit';
    gain.channelInterpretation = 'speakers';
    return gain;
  }

  function graph(destination, isMaster = false) {
    const bus = {};
    try {
      bus.gain = stereoGain();
      bus.pan = ctx.createChannelSplitter(2);
      bus.left = ctx.createGain();
      bus.right = ctx.createGain();
      bus.output = ctx.createChannelMerger(2);
      if (isMaster) {
        // In mono mode the master downmixes both inputs. Duplicate the
        // resulting signal into both discrete channels before balance.
        bus.upmix = stereoGain();
        bus.gain.connect(bus.upmix);
        bus.upmix.connect(bus.pan);
      } else bus.gain.connect(bus.pan);
      bus.pan.connect(bus.left, 0);
      bus.pan.connect(bus.right, 1);
      bus.left.connect(bus.output, 0, 0);
      bus.right.connect(bus.output, 0, 1);
      bus.output.connect(destination);
      return bus;
    } catch (error) {
      disposeGraph(bus);
      throw error;
    }
  }

  function open() {
    if (ready()) return true;
    if (ctx) close();
    try {
      const Audio = window.AudioContext || window.webkitAudioContext;
      if (!Audio) return false;
      ctx = new Audio();
      if (!context()) { close(); return false; }
      master = graph(ctx.destination, true);
      ctx.addEventListener('statechange', syncGestures);
      syncGestures();
      return true;
    } catch {
      close();
      return false;
    }
  }

  function setStereo(stereo) {
    if (!ready()) return false;
    try {
      master.gain.channelCount = stereo ? 2 : 1;
      return true;
    } catch {
      return false;
    }
  }

  function close() {
    if (!ctx) return;
    const previous = ctx;
    previous.removeEventListener('statechange', syncGestures);
    for (const v of voices.values()) disposeVoice(v);
    voices.clear();
    if (master) disposeGraph(master);
    ctx = master = null;
    syncGestures();
    if (previous.state !== 'closed') previous.close().catch(() => {});
  }

  function amplitude(value) {
    return value <= -10000 ? 0 : Math.pow(10, Math.min(value, 0) / 2000);
  }

  function volume(bus, value) {
    if (!bus || !Number.isFinite(value)) return false;
    bus.gain.gain.value = amplitude(value);
    return true;
  }

  function pan(bus, value) {
    if (!bus || !Number.isFinite(value)) return false;
    bus.left.gain.value = amplitude(-value);
    bus.right.gain.value = amplitude(value);
    return true;
  }

  function bytesOf(pcm) {
    return ArrayBuffer.isView(pcm) && Object.prototype.toString.call(pcm) === '[object Uint8Array]'
      ? pcm.byteLength : 0;
  }

  // The caller's heap view can be invalidated by memory growth immediately
  // after this call. The AudioBuffer owns all deinterleaved samples.
  function decode(pcm, channels, bits, rate) {
    const frames = pcm.byteLength / (channels * bits / 8);
    const view = new DataView(pcm.buffer, pcm.byteOffset, pcm.byteLength);
    const buffer = ctx.createBuffer(channels, frames, rate);
    for (let ch = 0; ch < channels; ++ch) {
      const out = buffer.getChannelData(ch);
      if (bits === 8) {
        for (let i = 0, j = ch; i < frames; ++i, j += channels)
          out[i] = (pcm[j] - 128) / 128;
      } else {
        for (let i = 0, j = 2 * ch; i < frames; ++i, j += 2 * channels)
          out[i] = view.getInt16(j, true) / 32768;
      }
    }
    return buffer;
  }

  function allocate(clip, original) {
    const v = graph(master.gain);
    v.clip = clip;
    v.source = v.spatial = null;
    v.frame = v.when = 0;
    v.frequency = original ? original.frequency : clip.rate;
    v.doppler = 1;
    if (original) {
      v.gain.gain.value = original.gain.gain.value;
      v.left.gain.value = original.left.gain.value;
      v.right.gain.value = original.right.gain.value;
    }
    // Keep stale handles invalid across release, close and reopen.
    const handle = nextHandle;
    do {
      nextHandle = nextHandle === 0x7fffffff ? 1 : nextHandle + 1;
    } while (voices.has(nextHandle));
    voices.set(handle, v);
    return handle;
  }

  function create(pcm, channels, bits, rate) {
    const bytes = bytesOf(pcm);
    if (!ready() || !bytes || bytes > 0x7fffffff || (channels !== 1 && channels !== 2) ||
        (bits !== 8 && bits !== 16) || !Number.isInteger(rate) || rate < 8000 || rate > 96000)
      return 0;
    const stride = channels * bits / 8;
    if (bytes % stride) return 0;
    try {
      const buffer = decode(pcm, channels, bits, rate);
      return allocate({buffer, channels, bits, rate, bytes, stride}, null);
    } catch {
      return 0;
    }
  }

  function duplicate(handle) {
    const original = voice(handle);
    if (!original) return 0;
    try {
      return allocate(original.clip, original);
    } catch {
      return 0;
    }
  }

  function retire(source) {
    if (!source) return;
    source.onended = null;
    source.stop();
    source.disconnect();
  }

  function disposeVoice(v) {
    retire(v.source);
    v.source = null;
    disposeGraph(v);
    v.clip = null;
  }

  function release(handle) {
    const v = voices.get(handle);
    if (!v) return false;
    disposeVoice(v);
    voices.delete(handle);
    return true;
  }

  // Anchor each running interval to audio time. A suspended context freezes
  // that clock, and changing the rate only affects the next interval.
  function frameAt(v, now) {
    if (!v.source) return v.frame;
    const position = v.frame + (now - v.when) * v.clip.rate * v.source.playbackRate.value;
    const length = v.clip.buffer.length;
    if (v.source.loop) return position % length;
    if (position < length) return position;
    retire(v.source);
    v.source = null;
    v.frame = 0;
    return 0;
  }

  function startSource(v, buffer, frame, loop, now) {
    const node = ctx.createBufferSource();
    try {
      node.buffer = buffer;
      node.loop = loop;
      node.playbackRate.value = v.frequency / v.clip.rate * v.doppler;
      node.connect(v.gain);
      node.onended = () => {
        if (v.source !== node) return;
        node.disconnect();
        v.source = null;
        v.frame = 0;
      };
      node.start(now, frame / v.clip.rate);
      return node;
    } catch (error) {
      node.disconnect();
      throw error;
    }
  }

  function replace(v, node, frame, now) {
    retire(v.source);
    v.source = node;
    v.frame = frame;
    v.when = now;
  }

  // A running source acquires a snapshot of its AudioBuffer on start.
  // Replace all active duplicates together, preserving individual cursors.
  function fill(handle, pcm) {
    const owner = voice(handle);
    if (!owner || bytesOf(pcm) !== owner.clip.bytes) return false;
    const clip = owner.clip;
    const replacements = [];
    let buffer, now;
    try {
      buffer = decode(pcm, clip.channels, clip.bits, clip.rate);
      now = ctx.currentTime;
      for (const v of voices.values()) {
        if (v.clip !== clip || !v.source) continue;
        const frame = frameAt(v, now);
        if (v.source)
          replacements.push([v, startSource(v, buffer, frame, v.source.loop, now), frame]);
      }
    } catch {
      for (const [, source] of replacements) retire(source);
      return false;
    }
    clip.buffer = buffer;
    for (const [v, node, frame] of replacements) replace(v, node, frame, now);
    return true;
  }

  function play(handle, loop) {
    const v = voice(handle);
    if (!v) return false;
    const now = ctx.currentTime;
    const frame = frameAt(v, now);
    if (v.source) {
      if (v.source.loop !== !!loop) {
        v.frame = frame;
        v.when = now;
        v.source.loop = !!loop;
      }
      return true;
    }
    try {
      replace(v, startSource(v, v.clip.buffer, frame, !!loop, now), frame, now);
      return true;
    } catch {
      return false;
    }
  }

  function stop(handle) {
    const v = voice(handle);
    if (!v) return false;
    const now = ctx.currentTime;
    replace(v, null, frameAt(v, now), now);
    return true;
  }

  function seek(handle, bytes) {
    const v = voice(handle);
    if (!v || !Number.isInteger(bytes) || bytes < 0 || bytes >= v.clip.bytes) return false;
    const now = ctx.currentTime;
    const frame = Math.floor(bytes / v.clip.stride);
    frameAt(v, now);
    try {
      const node = v.source && startSource(v, v.clip.buffer, frame, v.source.loop, now);
      replace(v, node, frame, now);
      return true;
    } catch {
      return false;
    }
  }

  function setRate(v, frequency, doppler) {
    const ratio = Math.fround(frequency / v.clip.rate * doppler);
    if (!Number.isFinite(ratio) || ratio <= 0) return false;
    const now = ctx.currentTime;
    if (v.source && v.source.playbackRate.value !== ratio) {
      v.frame = frameAt(v, now);
      v.when = now;
      if (v.source) v.source.playbackRate.value = ratio;
    }
    v.frequency = frequency;
    v.doppler = doppler;
    return true;
  }

  function setFrequency(handle, rate) {
    const v = voice(handle);
    if (!v || !Number.isInteger(rate) || rate < 0) return false;
    return setRate(v, rate || v.clip.rate, v.doppler);
  }

  function setDoppler(handle, ratio) {
    const v = voice(handle);
    return !!v && Number.isFinite(ratio) && setRate(v, v.frequency, ratio);
  }

  function cursor(handle) {
    const v = voice(handle);
    return v ? Math.floor(frameAt(v, ctx.currentTime)) * v.clip.stride : -1;
  }

  function status(handle) {
    const v = voice(handle);
    if (!v) return -1;
    frameAt(v, ctx.currentTime);
    return v.source ? (v.source.loop ? 5 : 1) : 0;
  }

  return {
    open, ready, close, setStereo, create, duplicate, fill, release, play, stop, seek, cursor, status, setFrequency,
    setVolume: (handle, value) => volume(voice(handle), value),
    setPan: (handle, value) => pan(voice(handle), value),
    setMasterVolume: value => volume(ready() && master, value),
    setMasterPan: value => pan(ready() && master, value),
    context, voice, setDoppler,
  };
})();

