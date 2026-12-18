// Replaces only Emscripten's SDL2 playback scheduler. The linked SDL callback
// still mixes and deinterleaves exactly one native slice into currentOutputBuffer.
function startCrispyOutput(sdl, channels, frames, mix, aborted) {
  const device = sdl.audio;
  const context = sdl.audioContext;
  const rate = context.sampleRate;
  // At 48 kHz with 1,024-frame slices, schedule three independent buffers.
  // The output thread never sees a mutable, alternating pair of PCM buffers.
  const depth = Math.max(2, Math.min(12, Math.ceil(0.05 * rate / frames)));
  const guard = 128;
  const pending = new Set();
  // Keep one stable destination connection for the shell mixer and meter.
  const bus = context.createGain();
  bus.connect(context.destination);
  const stats = device.queueStats = {
    rate, channels, slice: frames, depth, submitted: 0, underruns: 0, gapFrames: 0,
    peakLeadFrames: 0, primingCallbacks: 0
  };
  let next = null;
  let timer = null;
  let closed = false;
  let priming = null;
  let resuming = false;
  const frame = () => Math.round(context.currentTime * rate);
  const active = () => !closed && !aborted() && sdl.audio === device &&
    sdl.audioContext === context && context.state !== 'closed';

  function stop() {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    context.removeEventListener('statechange', wake);
    for (const source of pending) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    pending.clear();
    bus.disconnect();
    priming = null;
  }

  // Never reenter SDL synchronously while it is opening its audio device.
  function wake() {
    if (closed) return;
    clearTimeout(timer);
    timer = setTimeout(fill, 0);
  }

  function render(buffer) {
    device.currentOutputBuffer = buffer;
    try {
      mix();
    } finally {
      device.currentOutputBuffer = undefined;
    }
  }

  function fill() {
    timer = null;
    if (!active()) return stop();
    if (context.state !== 'running') {
      // Preserve SDL's pre-activation clock and user-activation resume path.
      // A later deliberate suspend must freeze the existing queue.
      if (next !== null || context.state !== 'suspended') return;
      if (!resuming && typeof navigator !== 'undefined' && navigator.userActivation?.hasBeenActive) {
        resuming = true;
        const settled = () => { resuming = false; };
        context.resume().then(settled, settled);
      }
      if (!priming) priming = context.createBuffer(channels, frames, rate);
      render(priming);
      stats.primingCallbacks++;
      if (active()) timer = setTimeout(fill, frames * 1000 / rate);
      return;
    }

    priming = null;
    // Keep absolute starts on the sample grid. A late wake resynchronizes
    // once, with a measured gap, instead of replaying or chasing old slices.
    const target = frame() + guard + (depth - 1) * frames;
    for (let i = 0; i < depth && (next === null || next <= target); i++) {
      const block = context.createBuffer(channels, frames, rate);
      render(block);
      if (!active()) return stop();
      const now = frame();
      if (next === null) next = now + guard;
      if (next < now) {
        stats.underruns++;
        stats.gapFrames += now + guard - next;
        next = now + guard;
      }
      const source = context.createBufferSource();
      source.buffer = block;
      source.connect(bus);
      source.onended = () => {
        pending.delete(source);
        source.disconnect();
      };
      source.start(next / rate);
      pending.add(source);
      next += frames;
      stats.submitted++;
      stats.peakLeadFrames = Math.max(stats.peakLeadFrames, next - now);
    }

    const delay = next - frame() - guard - (depth - 1) * frames;
    timer = setTimeout(fill, Math.max(2, Math.ceil(1000 * delay / rate)));
  }

  device.stopOutput = stop;
  context.addEventListener('statechange', wake);
  wake();
}
