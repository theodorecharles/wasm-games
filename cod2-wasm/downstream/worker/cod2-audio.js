'use strict';

// Prepended to the site adapter. Only the document owns a playback context.
// The worker names numeric AIL channels and transfers their original audio.
// A stopped or reused channel invalidates even an unfinished MP3 decode.
function createCod2Audio({ log = () => {} } = {}) {
  const Audio = globalThis.AudioContext || globalThis.webkitAudioContext;
  const doc = globalThis.document;
  const page = globalThis.window;
  const tracks = new Map();
  const listeners = [];
  const maxLiveBytes = 192 * 1024 * 1024;
  const maxInputBytes = 16 * 1024 * 1024;
  let audio, output, limiter;
  let closed = false;
  let liveBytes = 0;
  let warned = false;

  function warn(error) {
    if (warned || closed) return;
    warned = true;
    log('CoD2 audio: ' + (error?.message || String(error)));
  }

  function listen(target, name, callback) {
    if (!target?.addEventListener) return;
    target.addEventListener(name, callback, true);
    listeners.push(() => target.removeEventListener(name, callback, true));
  }

  function audible() {
    return !doc?.hidden && doc?.hasFocus?.() !== false;
  }

  function setFocus(on) {
    if (!audio || closed) return;
    // Leave the playback clock running when muted. A loop or a one-shot must
    // not return at a stale point after the user switches tabs.
    output.gain.setTargetAtTime(on ? 1 : 0, audio.currentTime, 0.008);
  }

  function resume() {
    if (closed || !Audio || doc?.hidden) return;
    try {
      if (!audio) {
        audio = new Audio({ latencyHint: 'interactive' });
        output = audio.createGain();
        output.gain.value = audible() ? 1 : 0;
        limiter = audio.createDynamicsCompressor();
        limiter.threshold.value = -3;
        limiter.knee.value = 3;
        limiter.ratio.value = 16;
        limiter.attack.value = 0.003;
        limiter.release.value = 0.1;
        output.connect(limiter);
        limiter.connect(audio.destination);
      }
      if (audio.state !== 'running') audio.resume().catch(warn);
    } catch (error) { warn(error); }
  }

  function onGesture(event) {
    if (event.isTrusted && !event.repeat) resume();
  }
  if (Audio) {
    listen(page, 'pointerdown', onGesture);
    listen(page, 'keydown', onGesture);
    listen(page, 'blur', () => setFocus(false));
    listen(page, 'focus', () => setFocus(audible()));
    listen(doc, 'visibilitychange', () => setFocus(audible()));
  }

  function release(track) {
    if (!track.bytes) return;
    liveBytes -= track.bytes;
    track.bytes = 0;
  }

  function dispose(track) {
    if (!track.active) return;
    track.active = false;
    const group = tracks.get(track.id);
    group?.delete(track);
    if (!group?.size) tracks.delete(track.id);
    if (track.source) {
      track.source.onended = null;
      try { track.source.stop(); } catch (_) {}
      for (const node of track.nodes) node.disconnect();
    }
    // decodeAudioData cannot be cancelled. Retain its budget until it settles.
    if (!track.decoding) release(track);
  }

  function stop(id) {
    const group = tracks.get(id);
    if (group) for (const track of group) dispose(track);
  }

  function reset() {
    for (const id of tracks.keys()) stop(id);
  }

  function setLevels(track, packet, initial = false) {
    const bounded = (v, high) => Number.isFinite(v) ? Math.min(high, Math.max(0, v)) : 0;
    const values = [bounded(packet.left, 4), bounded(packet.right, 4),
      Math.max(0.01, bounded(packet.speed, 16))];
    track.values = values;
    if (!track.source) return;
    const params = [track.left.gain, track.right.gain, track.source.playbackRate];
    params.forEach((param, i) => {
      if (initial) param.value = values[i];
      else param.setTargetAtTime(values[i], audio.currentTime, 0.005);
    });
  }

  function start(track, packet, buffer) {
    if (!track.active || closed) return;
    const decodedSize = buffer.length * buffer.numberOfChannels * 4;
    if (!buffer.length || buffer.numberOfChannels > 2 ||
        liveBytes - track.bytes + decodedSize > maxLiveBytes) {
      throw new Error('Decoded channel exceeds playback budget');
    }
    liveBytes += decodedSize - track.bytes;
    track.bytes = decodedSize;
    const source = track.source = audio.createBufferSource();
    const split = audio.createChannelSplitter(2);
    const merge = audio.createChannelMerger(2);
    const left = track.left = audio.createGain();
    const right = track.right = audio.createGain();
    track.nodes = [source, split, merge, left, right];
    source.buffer = buffer;
    source.loop = Boolean(packet.loop);
    source.connect(split);
    split.connect(left, 0);
    split.connect(right, buffer.numberOfChannels === 2 ? 1 : 0);
    left.connect(merge, 0, 0);
    right.connect(merge, 0, 1);
    merge.connect(output);
    const [l, r, speed] = track.values;
    setLevels(track, {left:l, right:r, speed}, true);
    source.onended = () => dispose(track);
    const now = audio.currentTime;
    const raw = packet.op === 'raw';
    const when = raw ? Math.max(now, track.when) : now;
    const elapsed = raw ? 0 : Math.max(0, now - track.when) * speed;
    let offset = packet.offset + elapsed;
    if (source.loop) offset %= buffer.duration;
    else if (offset >= buffer.duration) { dispose(track); return; }
    track.end = when + (buffer.duration - offset) / speed;
    source.start(when, offset);
  }

  function pcm(packet) {
    const { data, bits, channels, frames, rate } = packet;
    const buffer = audio.createBuffer(channels, frames, rate);
    const bytes = new DataView(data.buffer, data.byteOffset, data.byteLength);
    for (let ch = 0; ch < channels; ++ch) {
      const out = buffer.getChannelData(ch);
      for (let n = 0, index = ch; n < frames; ++n, index += channels) {
        out[n] = bits === 16 ? bytes.getInt16(index * 2, true) / 32768 :
          (bytes.getUint8(index) - 128) / 128;
      }
    }
    return buffer;
  }

  function handle(packet) {
    if (closed || !audio || !output || !packet) return;
    const { op, id, data, frames, channels, bits, rate, offset } = packet;
    if (op === 'reset') return reset();
    if (!Number.isInteger(id) || id < 0 || id >= 54) return;
    if (op === 'stop') return stop(id);
    if (op === 'change') {
      for (const track of tracks.get(id) || []) setLevels(track, packet);
      return;
    }
    if (op !== 'play' && op !== 'raw') return;
    if (op === 'play') stop(id);
    if (!(data instanceof Uint8Array) || !data.byteLength || data.byteLength > maxInputBytes ||
        !Number.isInteger(frames) || frames < 1 || ![1, 2].includes(channels) ||
        !Number.isInteger(rate) || rate < 8000 || rate > 96000 ||
        !Number.isFinite(offset) || offset < 0 || ![0, 8, 16].includes(bits) ||
        (bits && frames * channels * (bits / 8) !== data.byteLength)) {
      return warn('Invalid source audio packet');
    }
    const group = tracks.get(id) || new Set();
    let when = audio.currentTime;
    if (op === 'raw') {
      for (const item of group) when = Math.max(when, item.end || 0);
      if (!bits || group.size >= 8 || when > audio.currentTime + 0.5) return;
    }
    const bytes = Math.ceil(frames * channels * 4 * (bits ? 1 : audio.sampleRate / rate));
    if (liveBytes + bytes > maxLiveBytes) return warn('Playback budget exhausted');
    const track = { id, active: true, bytes, when, nodes: [] };
    tracks.set(id, group);
    group.add(track);
    liveBytes += bytes;
    setLevels(track, packet);
    try {
      if (bits) return start(track, packet, pcm(packet));
      const encoded = data.byteOffset || data.byteLength !== data.buffer.byteLength ?
        data.slice().buffer : data.buffer;
      track.decoding = true;
      audio.decodeAudioData(encoded).then(buffer => {
        if (track.active) start(track, packet, buffer);
      }).catch(error => {
        if (track.active) { dispose(track); warn(error); }
      }).finally(() => {
        track.decoding = false;
        if (!track.active) release(track);
      });
    } catch (error) {
      track.decoding = false;
      dispose(track);
      warn(error);
    }
  }

  function close() {
    if (closed) return;
    closed = true;
    for (const remove of listeners) remove();
    reset();
    output?.disconnect();
    limiter?.disconnect();
    if (audio && audio.state !== 'closed') audio.close().catch(() => {});
  }
  return Object.freeze({ resume, handle, close });
}
