// Event::Kind values from native/campaign/runtime.h.
const Sound = 1, Transmission = 6, Dialogue = 13, StopDialogue = 14,
      StartSound = 16, StopSound = 17, MoveSound = 18;
const audible = new Set([Sound, Transmission, Dialogue, StartSound]);
const Score = Symbol('DirectMusic');
const key = name => (name || '').toLowerCase();

export function createAudio({module, host = globalThis, onDialogueEnd, onSoundEnd, onScoreInfo, onError}) {
  const voices = new Set();
  const timers = host.setTimeout && host.clearTimeout ? host : globalThis;
  let context, gain, output, limiter, volume = 1;
  let scoreGeneration, score, unvoicedUntil, pendingScoreDuration;
  let preparingFrame = false;
  let ear = [0,0,0], yaw = 0;
  let playing = false, disposed = false, silent = false, transition = 0;
  // Without Web Audio, time dialogue from the same native frames. The clock
  // only advances between resume and pause, as with a suspended AudioContext.
  let elapsed = 0, started = 0;
  const clock = () => (host.performance?.now() ?? Date.now()) / 1000;
  const now = () => context ? context.currentTime : elapsed + (playing ? clock() - started : 0);

  function release(voice) {
    if (!voice.handle) return;
    const handle = voice.handle;
    voice.handle = 0;
    module._nolf_campaign_audio_close(handle);
  }

  function cancel(voice) {
    voices.delete(voice);
    release(voice);
    for (const block of voice.blocks) {
      if (block.node) {
        block.node.onended = null;
        block.node.stop();
        block.node.disconnect();
      } else timers.clearTimeout(block.timer);
    }
    voice.blocks.clear();
    disconnect(voice);
  }

  function disconnect(voice) {
    voice.level?.disconnect();
    voice.pan?.disconnect();
    for (const node of voice.effects || []) node.disconnect();
    voice.effects = null;
    voice.level = voice.pan = null;
  }
  function connectEffects(voice) {
    const {cutoffHz, reverbTimeMs, reverbMix} = voice.event;
    const output = voice.pan || gain;
    let input = voice.level;
    const effects = voice.effects = [];
    if (cutoffHz > 0 && context.createBiquadFilter) {
      const lowpass = context.createBiquadFilter();
      effects.push(lowpass);
      lowpass.type = 'lowpass';
      lowpass.frequency.value = Math.min(cutoffHz, (context.sampleRate || 44100) / 2);
      input.connect(lowpass);
      input = lowpass;
    }
    if (!(reverbTimeMs > 0 && reverbMix > 0 && context.createDelay)) {
      input.connect(output);
      return;
    }
    // Approximate the named LT2 reverb with parallel delay lines. Set
    // each feedback coefficient for the authored time to decay by 60 dB.
    const seconds = Math.min(5, reverbTimeMs / 1000);
    const mix = Math.min(1, reverbMix);
    const dry = context.createGain(), wet = context.createGain();
    const taps = [.0297, .0371, .0411];
    effects.push(dry, wet);
    dry.gain.value = 1 - mix;
    wet.gain.value = mix / taps.length;
    input.connect(dry);
    dry.connect(output);
    wet.connect(output);
    for (const duration of taps) {
      const delay = context.createDelay(.1), feedback = context.createGain();
      effects.push(delay, feedback);
      delay.delayTime.value = duration;
      feedback.gain.value = Math.pow(.001, duration / seconds);
      input.connect(delay);
      delay.connect(feedback);
      feedback.connect(delay);
      delay.connect(wet);
    }
  }
  function spatialize(voice) {
    if (!voice.level) return;
    if (voice.event.kind === Score) {
      // The LT2 music manager receives hundredths of a decibel. Avoid
      // amplifying already full-scale samples when an offset is positive.
      const offset = module._nolf_campaign_music_volume();
      voice.level.gain.value = offset <= -10000 ? 0 : Math.pow(10, Math.min(0, offset) / 2000);
      return;
    }
    const {position, amount:outer, innerRadius, volume} = voice.event;
    const x = position[0] - ear[0], y = position[1] - ear[1], z = position[2] - ear[2];
    const distance = Math.hypot(x, y, z);
    // Both ambient and 3D sounds have authored radii. Where inner >=
    // outer, the falloff range collapses to a hard boundary.
    const inner = Math.max(0, innerRadius);
    const attenuation = distance >= outer ? 0 : distance <= inner ? 1 :
      (outer - distance) / (outer - inner);
    voice.level.gain.value = Math.max(0, Math.min(100, volume)) * .01 * attenuation;
    if (voice.pan) {
      const right = x * Math.cos(yaw) - z * Math.sin(yaw);
      voice.pan.pan.value = Math.max(-1, Math.min(1, right / (distance || 1)));
    }
  }
  function setListener(position, facing) {
    ear = position;
    yaw = facing;
    for (const voice of voices) spatialize(voice);
  }
  function finish(voice) {
    if (voice.handle || voice.blocks.size || !voices.has(voice)) return;
    disconnect(voice);
    if (voice.event.kind === Score) {
      // Wait for the last queued sample. A freshly restored world may have
      // the same generation number, so require the original voice as well.
      queueMicrotask(() => {
        if (!playing || disposed || score !== voice || !voices.delete(voice)) return;
        score = null;
        if (!silent && !voice.failed) {
          module._nolf_campaign_music_ended(voice.event.generation);
          syncScore();
        }
      });
      return;
    }
    const namedEffect = voice.event.kind === Sound && voice.event.owner;
    if (voice.event.kind !== Dialogue && !namedEffect) {
      voices.delete(voice);
      return;
    }
    // Never mutate the native event batch within consume(). A matching stop,
    // pause or restore in this turn must still be able to suppress completion.
    queueMicrotask(() => {
      if (!playing || !voices.delete(voice)) return;
      if (namedEffect) onSoundEnd?.(voice.event);
      else onDialogueEnd?.(voice.event);
    });
  }

  function failure(voice, error) {
    voice.failed = true;
    release(voice);
    finish(voice);
    onError?.(error, voice.event);
  }

  function ended(voice, block) {
    if (!voice.blocks.delete(block)) return;
    block.node?.disconnect();
    pump(voice);
  }

  function arm(voice, block) {
    block.timer = timers.setTimeout(() => {
      if (playing) ended(voice, block);
    }, Math.max(0, (block.end - now()) * 1000));
  }

  function schedule(voice, frames) {
    const {channels, rate} = voice;
    let node;
    if (context) {
      // Every stream shares one native scratch buffer. Reacquire HEAPU8
      // after each read (memory may have grown), and copy before reading again.
      const ptr = module._nolf_campaign_audio_pcm();
      const heap = module.HEAPU8;
      const size = frames * channels * 2;
      if (!Number.isInteger(ptr) || ptr <= 0 || ptr + size > heap.byteLength)
        throw new Error('Invalid native PCM range');
      const pcm = new DataView(heap.buffer, heap.byteOffset + ptr, size);
      const buffer = context.createBuffer(channels, frames, rate);
      for (let c = 0; c < channels; ++c) {
        const out = buffer.getChannelData(c);
        for (let i = 0; i < frames; ++i)
          out[i] = pcm.getInt16(2 * (i * channels + c), true) / 32768;
      }
      node = context.createBufferSource();
      node.buffer = buffer;
      const event = voice.event;
      if (event.kind === Score && !voice.level) {
        voice.level = context.createGain();
        voice.level.connect(gain);
        spatialize(voice);
      }
      // Ownership pairs a SoundFX voice with its stop/completion event.
      // Doors, actors, triggers and keyframers carry a radius without an
      // owner. The player's local PlaySound has neither and stays centered.
      if (!voice.level && (event.kind === Sound || event.kind === StartSound) &&
          (event.owner || event.amount > 0) && event.position && Number.isFinite(event.innerRadius)) {
        voice.level = context.createGain();
        if (!event.ambient && context.createStereoPanner) {
          voice.pan = context.createStereoPanner();
          voice.pan.connect(gain);
        }
        connectEffects(voice);
        spatialize(voice);
      }
      if (node.playbackRate) node.playbackRate.value = voice.rateScale;
      node.connect(voice.level || gain);
    }
    const start = Math.max(now(), voice.until);
    const block = {node, end: start + frames / (rate * voice.rateScale)};
    if (node) {
      node.onended = () => ended(voice, block);
      try { node.start(start); }
      catch (error) { node.disconnect(); throw error; }
    } else arm(voice, block);
    voice.until = block.end;
    voice.blocks.add(block);
  }

  function pump(voice) {
    if (!playing || !voices.has(voice)) return;
    if (silent && voice.event.kind !== Dialogue) {
      release(voice);
      return finish(voice);
    }
    // The first draw can synchronously load textures for longer than our
    // three queued blocks last. Keep event-bound opens synchronous, then
    // start Web Audio after that draw. Silent fallback uses its own clock.
    if (preparingFrame && context && voice.handle) return;
    const {handle, event, chunk} = voice;
    try {
      // Keep roughly 300 ms queued. Read at most 4096 frames to stay
      // within the ABI's shared 8192-sample buffer even for stereo.
      while (voice.handle && voice.blocks.size < 3) {
        let frames = module._nolf_campaign_audio_read(handle, chunk);
        if (!frames && event.kind === StartSound && voice.started &&
            module._nolf_campaign_audio_rewind(handle))
          frames = module._nolf_campaign_audio_read(handle, chunk);
        if (!Number.isInteger(frames) || frames < 0 || frames > chunk ||
            (!frames && (!voice.started || event.kind === StartSound)))
          throw new Error('Could not decode campaign audio ' + event.payload);
        if (frames) {
          schedule(voice, frames);
          voice.started = true;
        }
        if (frames < chunk && event.kind !== StartSound) release(voice);
      }
    } catch (error) { return failure(voice, error); }
    finish(voice);
  }

  function syncScore() {
    if (disposed || silent || !module._nolf_campaign_music_generation) return;
    let generation = module._nolf_campaign_music_generation();
    if (generation === scoreGeneration && playing && unvoicedUntil && now() >= unvoicedUntil) {
      unvoicedUntil = undefined;
      module._nolf_campaign_music_ended(generation);
      generation = module._nolf_campaign_music_generation();
    }
    if (generation === scoreGeneration) {
      if (score) spatialize(score);
      return;
    }
    if (score) cancel(score);
    score = null;
    unvoicedUntil = pendingScoreDuration = undefined;
    scoreGeneration = generation;
    const ptr = module._nolf_campaign_music_segment();
    if (!ptr) return;
    const segment = module.UTF8ToString(ptr);
    if (!segment) return;
    const handle = module._nolf_campaign_music_open(generation);
    if (!handle) {
      // A segment whose harmony cannot be resolved still occupies its
      // authored time. Leave the unsupported music silent and proceed
      // only when its exact duration is available.
      const seconds = module._nolf_campaign_music_duration(generation);
      if (Number.isFinite(seconds) && seconds > 0) {
        if (preparingFrame) pendingScoreDuration = seconds;
        else unvoicedUntil = now() + seconds;
      }
      onScoreInfo?.('No playable score mapping for ' + segment);
      return;
    }
    const choices = module._nolf_campaign_music_choices?.();
    if (choices) onScoreInfo?.(segment + ' used the first matching pattern in ' + choices + ' ambiguous selections.');
    const skipped = module._nolf_campaign_music_skipped();
    if (skipped) onScoreInfo?.(segment + ' omitted ' + skipped + ' unresolved notes.');
    const rate = module._nolf_campaign_audio_rate(handle);
    score = {event:{kind:Score, generation, payload:segment}, handle, rate,
      channels:2, blocks:new Set(), until:0, rateScale:1, chunk:Math.min(4096, Math.ceil(rate / 10))};
    voices.add(score);
    pump(score);
  }

  function consume(event) {
    if (disposed) return false;
    const {kind} = event;
    if (kind === MoveSound) {
      for (const voice of voices) {
        const source = voice.event;
        if (!source.playAttached || key(source.target) !== key(event.target) ||
            key(source.owner) !== key(event.owner)) continue;
        voice.event = {...source, position:event.position};
        spatialize(voice);
      }
      return true;
    }
    if (kind === Dialogue || kind === StopDialogue || kind === StartSound || kind === StopSound ||
        (kind === Sound && event.owner)) {
      // The timeline owns one line per cinematic. A keyframer owns one loop.
      const dialogue = kind === Dialogue || kind === StopDialogue;
      const match = e => key(dialogue ? e.owner || e.target : e.target || e.owner);
      for (const voice of voices) {
        const eligible = dialogue ? voice.event.kind === Dialogue :
          voice.event.kind === StartSound || (voice.event.kind === Sound && voice.event.owner);
        if (!eligible || match(voice.event) !== match(event))
          continue;
        if (voice.event === event) return true;
        cancel(voice);
      }
      if (kind === StopDialogue || kind === StopSound) return true;
    }
    if (!audible.has(kind)) return false;
    const rateScale = Number.isFinite(event.pitchShift) && event.pitchShift > 0 ? event.pitchShift : 1;
    const voice = {event, handle: 0, blocks: new Set(), until: 0, rateScale};
    voices.add(voice);
    if (kind === Dialogue && event.textOnly) {
      // No samples for text-only SDK prompts. Use the same cancellable
      // completion path as a voice that has reached its final frame.
      pump(voice);
      return true;
    }
    try {
      // Only the open call depends on this event batch. Do it even when
      // paused or awaiting the first explicit user gesture.
      voice.handle = module._nolf_campaign_audio_open(event.index);
      if (!voice.handle) throw new Error('Could not open campaign audio ' + event.payload);
      voice.channels = module._nolf_campaign_audio_channels(voice.handle);
      voice.rate = module._nolf_campaign_audio_rate(voice.handle);
      if (![1, 2].includes(voice.channels) || !Number.isInteger(voice.rate) || voice.rate <= 0)
        throw new Error('Invalid campaign audio format');
      voice.chunk = Math.min(4096, Math.ceil(voice.rate / 10));
    } catch (error) {
      failure(voice, error);
      return false;
    }
    pump(voice);
    return true;
  }

  // Simultaneous full-scale speech and effects can exceed unity at the
  // output. Sum before the curve, keep its quiet region at unity gain and
  // leave the user's volume control linear after the curve. No lookahead.
  function connectOutput() {
    output = context.createGain();
    if (context.createWaveShaper) {
      const curve = new Float32Array(16385);
      const knee = .625, span = .95 - knee;
      for (let i = 0; i < curve.length; ++i) {
        const x = 8 * (i / (curve.length - 1) - .5);
        curve[i] = Math.abs(x) <= knee ? x :
          Math.sign(x) * (knee + span * Math.tanh((Math.abs(x) - knee) / span));
      }
      limiter = context.createWaveShaper();
      limiter.curve = curve;
      gain = context.createGain();
      gain.gain.value = .25;
      gain.connect(limiter);
      limiter.connect(output);
    } else gain = output;
    output.gain.value = volume * (limiter ? 1 : .5);
    output.connect(context.destination);
  }

  function disconnectOutput() {
    if (gain !== output) gain?.disconnect();
    limiter?.disconnect();
    output?.disconnect();
    output = gain = limiter = context = null;
  }

  async function resume() {
    if (disposed) return false;
    const request = ++transition;
    if (!silent) {
      try {
        if (!context) {
          const Audio = host.AudioContext || host.webkitAudioContext;
          if (!Audio) throw new Error('Web Audio unavailable. Dialogue will advance silently.');
          context = new Audio();
          connectOutput();
        }
        await context.resume();
      } catch (error) {
        if (request !== transition) return false;
        onError?.(error);
        // Preserve existing queued audio on a failed resume so a later
        // user gesture can retry it without dropping a line.
        if (context && [...voices].some(v => v.blocks.size)) return false;
        const unavailable = context;
        disconnectOutput();
        silent = true;
        try { await unavailable?.close(); }
        catch (closeError) { onError?.(closeError); }
      }
    }
    if (request !== transition) return false;
    if (!playing) {
      started = clock();
      playing = true;
      for (const voice of voices) {
        if (silent) for (const block of voice.blocks) arm(voice, block);
        pump(voice);
      }
    }
    return true;
  }

  async function pause() {
    if (disposed) return;
    ++transition;
    elapsed = now();
    playing = false;
    if (context) {
      try { await context.suspend(); }
      catch (error) { onError?.(error); }
    } else {
      for (const voice of voices)
        for (const block of voice.blocks) timers.clearTimeout(block.timer);
    }
  }

  function prepareScene() {
    if (!disposed) preparingFrame = true;
  }

  function frameReady() {
    if (!preparingFrame) return;
    preparingFrame = false;
    if (pendingScoreDuration !== undefined) {
      unvoicedUntil = now() + pendingScoreDuration;
      pendingScoreDuration = undefined;
    }
    if (context && playing) for (const voice of voices) pump(voice);
  }

  function reset() {
    for (const voice of voices) cancel(voice);
    preparingFrame = false;
    score = scoreGeneration = unvoicedUntil = pendingScoreDuration = undefined;
  }

  async function dispose() {
    if (disposed) return;
    disposed = true;
    ++transition;
    playing = false;
    reset();
    const closing = context;
    disconnectOutput();
    try { await closing?.close(); }
    catch (error) { onError?.(error); }
  }

  function setVolume(value) {
    if (disposed || !Number.isFinite(value)) return;
    volume = Math.max(0, Math.min(1, value));
    const level = volume * (limiter ? 1 : .5);
    if (output?.gain.setTargetAtTime) output.gain.setTargetAtTime(level, context.currentTime, 0.01);
    else if (output) output.gain.value = level;
  }

  return {consume, resume, pause, reset, dispose, setVolume, setListener, syncScore, prepareScene, frameReady};
}
