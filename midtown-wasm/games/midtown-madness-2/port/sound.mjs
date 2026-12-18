// Audio for the independent challenge. Only read player profiles and named PCM
// samples from the selected archives. The caller owns consent, context and gain.
const player = 'aud/cardata/player/';
const text = new TextDecoder('windows-1252');
const validName = s => /^[a-z0-9_-]{1,64}$/i.test(s);
const validCount = n => Number.isInteger(n) && n >= 1 && n <= 4;
const mix = (a, b, t) => a + (b - a) * t;
const unit = n => Number.isFinite(n) ? Math.max(0, Math.min(n, 1)) : 0;
const ramp = (n, a, b) => a === b ? Number(n >= b) : unit((n - a) / (b - a));
let registry;

// The upstream file contains 125 ASCII bytes. The native adapter checks
// each individual row and marker before invoking the registration methods.
export async function registerType(bytes, model) {
  if (!(bytes instanceof Uint8Array) || !bytes.length || bytes.length>12288 ||
      bytes.some(n=>n!==10&&n!==13&&(n<32||n>126)) ||
      typeof model!=='string' || !/^vp[a-z0-9_-]{1,48}$/i.test(model)) return null;
  registry ??= import('./mm2-types.mjs').then(({default:create})=>create())
    .catch(error=>{registry=null;throw error;});
  const native=await registry;
  const flags=native.ccall('mm2_register','number',['string','string'],[text.decode(bytes),model.toLowerCase()]);
  if (flags<0) return null;
  return {heavy:!!(flags&1),emergency:!!(flags&2),alwaysNitro:!!(flags&4)};
}

function fileIndex(archives) {
  const index = new Map();
  for (const archive of archives) {
    for (const file of archive.files) {
      const key = file.name.replaceAll('\\', '/').toLowerCase();
      if (!key.startsWith('aud/')) continue;
      const limit = key.endsWith('.csv') ? 32768 : 1024 * 1024;
      if (file.size > 0 && file.size <= limit && file.stored <= limit && !index.has(key))
        index.set(key, {archive, path: file.name});
    }
  }
  return index;
}

async function rows(entry) {
  if (!entry) return [];
  // These specific parameter files use unquoted, comma-separated ASCII fields.
  let bytes;
  try {
    bytes = await entry.archive.read(entry.path);
  } catch {
    // The file handle may have expired. An unavailable dry table is optional.
    return [];
  }
  return text.decode(bytes).trim().split(/\r?\n/).map(s => s.split(',').map(x => x.trim().toLowerCase()));
}

function numbers(fields, offset, length) {
  const values = fields?.slice(offset, offset + length).map(s => s ? Number(s) : NaN);
  return values?.length === length && values.every(n => n >= 0 && n <= 100000) ? values : [];
}

// Metadata-only path, also used by the offline inventory check. MM2AUDEX has
// alternate-rate samples but no vehicle CSVs. Prefer the vehicle's 22 kHz bank.
export async function soundProfile(archives, model) {
  if (!Array.isArray(archives) || typeof model !== 'string' || !/^vp[a-z0-9_-]{1,48}$/i.test(model)) return null;
  const index = fileIndex(archives);
  const samples = (bank, name) => [
    index.get('aud/aud22/' + (bank ? bank + '/' : '') + name + '.22k.wav'),
    index.get('aud/aud11/' + name + '.11k.wav')
  ].filter(Boolean);
  const params = await rows(index.get(player + model.toLowerCase() + '.csv'));
  const count = Number(params[1]?.[3]);
  if (params[0]?.[3] !== 'num engine samples' || params[2]?.[0] !== 'engine wave name' ||
      !validCount(count) || params.length < 3 + count) return null;
  const engine = [];
  // Some models have extra, inactive rows beyond Num Engine Samples.
  for (const row of params.slice(3, 3 + count)) {
    const [quiet, loud, rise, full, fall, end, low, high, from, to] = numbers(row, 1, 10);
    if (!validName(row[0]) || !(quiet <= loud && loud <= 1 && rise <= full && full <= fall &&
        fall <= end && low > 0 && low <= high && high <= 5 && from < to)) return null;
    const files = samples('engines', row[0]);
    if (!files.length) return null;
    engine.push({files, quiet, loud, rise, full, fall, end, low, high, from, to});
  }

  // The first dry surface in the player table has no rolling sound. Its next
  // rows select skid WAVs by slippage. No material or weather is assumed beyond it.
  const skids = [];
  const dry = await rows(index.get(player + 'default_surfacedry.csv'));
  const [quiet, loud, bands] = numbers(dry[3], 6, 3);
  if (dry[2]?.[0] === 'surface wave' && dry[4]?.[0] === 'skid wave' &&
      quiet <= loud && loud <= 1 && validCount(bands)) {
    for (const row of dry.slice(5, 5 + bands)) {
      const [start, end] = numbers(row, 1, 2);
      if (!validName(row[0]) || !(start < end && end <= 1)) continue;
      const files = samples('surfaces', row[0]);
      if (files.length) skids.push({files, quiet, loud, start, end});
    }
  }
  let type=null, signal=null;
  const list=index.get('aud/cardata/shared/vehtypes.csv');
  if (list) {
    try { type=await registerType(await list.archive.read(list.path),model); }
    catch { /* The horn registration is independent of engine and skid audio. */ }
  }
  const [name]=params[1], [volume]=numbers(params[1],1,1);
  if (params[0][0]==='horn wave name' && params[0][1]==='horn volume' &&
      validName(name) && volume>0 && volume<=1) {
    const files=samples('horns',name);
    // The emergency roster includes a vehicle whose named horn lives in
    // Sirens. Resolve the exact name only, with the same 11 kHz fallback.
    if (type?.emergency && !files.some(f=>f.path.toLowerCase().endsWith('.22k.wav'))) {
      const siren=index.get('aud/aud22/sirens/'+name+'.22k.wav');
      if(siren)files.unshift(siren);
    }
    if(files.length)signal={files,volume};
  }
  // Clutch sounds sit in the root bank, not under Engines. The shared
  // reverse alarm belongs only to models registered as a bus or semi.
  function rootSample(name, volume) {
    if (typeof name !== 'string' || !validName(name) || !(volume > 0 && volume <= 1)) return null;
    const files = samples('', name);
    return files.length ? {files, volume} : null;
  }
  const cues = new Map();
  if (params[0][4] === 'clutch wave name' && params[0][5] === 'clutch volume') {
    const clutch = rootSample(params[1][4], numbers(params[1], 5, 1)[0]);
    if (clutch) cues.set('shift', clutch);
  }
  let alarm = null;
  if (type?.heavy) {
    const [labels, values] = await rows(index.get('aud/cardata/shared/semidata.csv'));
    if (labels?.[0] === 'reverse sample' && labels[2] === 'reverse volume' && values)
      alarm = rootSample(values[0], numbers(values, 2, 1)[0]);
  }
  for (const name of ['startracelow', 'startracehigh', 'waypoint', 'lastwaypoint', 'timerwarning', 'youlose']) {
    const sample = rootSample(name, 1);
    if (sample) cues.set(name, sample);
  }
  return {engine, skids, type, signal, alarm, cues};
}

// The supplied engine and tire banks use little-endian signed 16-bit PCM.
// Preserve forward sampler loops, whose end frame is inclusive in RIFF smpl.
function readWave(bytes, context) {
  const data = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u16 = offset => data.getUint16(offset, true);
  const u32 = offset => data.getUint32(offset, true);
  const id = offset => text.decode(bytes.subarray(offset, offset + 4));
  if (bytes.length < 44 || id(0) !== 'RIFF' || id(8) !== 'WAVE') return null;
  const limit = u32(4) + 8;
  if (limit > bytes.length) return null;
  let rate, channels, pcm, length, loop;
  for (let p = 12; p + 8 <= limit;) {
    const tag = id(p), size = u32(p + 4);
    p += 8;
    if (p + size > limit) return null;
    if (tag === 'fmt ') {
      if (size < 16 || u16(p) !== 1 || u16(p + 14) !== 16) return null;
      channels = u16(p + 2);
      rate = u32(p + 4);
      if (![1, 2].includes(channels) || u16(p + 12) !== channels * 2 || rate < 8000 || rate > 48000) return null;
    } else if (tag === 'data') {
      pcm = p;
      length = size;
    } else if (tag === 'smpl' && size >= 60 && u32(p + 28) && u32(p + 40) === 0) {
      loop = [u32(p + 44), u32(p + 48) + 1];
    }
    p += size + (size & 1);
  }
  const frames = length / (channels * 2);
  if (!rate || !Number.isInteger(frames) || frames <= 0 || frames > rate * 15) return null;
  const buffer = context.createBuffer(channels, frames, rate);
  for (let c = 0; c < channels; c++) {
    const out = buffer.getChannelData(c);
    for (let i = 0; i < frames; i++) out[i] = data.getInt16(pcm + (i * channels + c) * 2, true) / 32768;
  }
  if (loop && loop[0] < loop[1] && loop[1] <= frames)
    return {buffer, loopStart: loop[0] / rate, loopEnd: loop[1] / rate};
  return {buffer};
}

async function loadLayer({files, ...curve}, context) {
  for (const {archive, path} of files) {
    try {
      const wave = readWave(await archive.read(path), context);
      if (wave) return {wave, ...curve};
    } catch {
      // A failed read of the main bank can still use its named alternate.
    }
  }
  return null;
}

function apply(layer, level, rate, context, destination) {
  if (!layer.source) {
    if (!level) return;
    const source = context.createBufferSource();
    const gain = context.createGain();
    Object.assign(source, layer.wave, {loop: true});
    source.playbackRate.value = rate;
    gain.gain.value = 0;
    source.connect(gain);
    gain.connect(destination);
    source.start();
    Object.assign(layer, {source, gain, rate});
  }
  if (layer.rate !== rate) layer.source.playbackRate.setTargetAtTime(rate, context.currentTime, 0.05);
  if (layer.level !== level) layer.gain.gain.setTargetAtTime(level, context.currentTime, 0.025);
  Object.assign(layer, {rate, level});
}

// Event timing is local to the challenge. Use the displayed count and the
// ten-second warning transition. Never announce previous splits on restore.
export function raceCue(before, run) {
  if (!run || run.replay || run.course.finished || run.expired) return null;
  if (run.countdown > 0) {
    if (!before) return run.countdown === 3 ? 'startracelow' : null;
    return Math.ceil(run.countdown) < Math.ceil(before.countdown) ? 'startracelow' : null;
  }
  if (!before) return null;
  if (before.countdown > 0) return 'startracehigh';
  if (run.course.passed > before.course.passed) return 'waypoint';
  if (before.remaining > 10 && run.remaining > 0 && run.remaining <= 10) return 'timerwarning';
  return null;
}

export async function createSound(archives, model, context) {
  const {audioContext, destination} = context ?? {};
  if (!audioContext || !destination || audioContext.state === 'closed' ||
      (destination.context && destination.context !== audioContext)) return null;
  const profile = await soundProfile(archives, model);
  if (!profile) return null;
  const engine = [], skids = [];
  for (const spec of profile.engine) {
    const layer = await loadLayer(spec, audioContext);
    if (!layer) return null;
    engine.push(layer);
  }
  for (const spec of profile.skids) {
    const layer = await loadLayer(spec, audioContext);
    if (layer) skids.push(layer);
  }
  const signal=profile.signal ? await loadLayer(profile.signal,audioContext) : null;
  const alarm = profile.alarm && await loadLayer(profile.alarm, audioContext);
  const cues = new Map(), voices = new Map();
  for (const [name, spec] of profile.cues) {
    const layer = await loadLayer(spec, audioContext);
    if (layer) cues.set(name, layer);
  }
  const layers = [...engine, ...skids];
  const idle = engine[0].full;
  const ceiling = Math.min(9200, Math.max(...engine.map(layer => layer.end)) * 0.85);
  let disposed = false;

  function stop(layer) {
    if (!layer?.source) return;
    layer.source.stop();
    layer.source.disconnect();
    layer.gain.disconnect();
    layer.source = layer.gain = layer.level = null;
  }
  // One event and one clutch at most. A late ended event from a replaced
  // source must not disconnect the new voice. Ignore WAV loops on one-shots.
  function release(channel, voice, natural = false) {
    if (!voice || voice !== voices.get(channel)) return;
    voices.delete(channel);
    voice.source.onended = null;
    if (!natural) voice.source.stop();
    voice.source.disconnect();
    voice.gain.disconnect();
  }

  function cue(name) {
    const sample = cues.get(name);
    if (!sample || disposed || audioContext.state !== 'running') return;
    const channel = name === 'shift' ? 'shift' : 'event';
    release(channel, voices.get(channel));
    const source = audioContext.createBufferSource(), gain = audioContext.createGain();
    source.buffer = sample.wave.buffer;
    source.loop = false;
    gain.gain.value = sample.volume * (channel === 'shift' ? .18 : .34);
    const voice = {source, gain};
    voices.set(channel, voice);
    source.onended = () => release(channel, voice, true);
    try {
      source.connect(gain);
      gain.connect(destination);
      source.start();
    } catch (error) {
      release(channel, voice, true);
      throw error;
    }
  }

  function pause() {
    for (const [channel, voice] of voices) release(channel, voice);
    stop(alarm);
    stop(signal);
    for (const layer of layers) stop(layer);
  }

  function update({speed = 0, throttle = 0, brakes = 0, handBrake = 0, horn = false, reverse = false} = {}) {
    if (disposed) return;
    if (audioContext.state === 'closed') return pause();
    // The challenge's bicycle model has no gears, tachometer or tire slip.
    // Estimate RPM and slip from m/s and normalized controls for this mix only.
    const velocity = Number.isFinite(speed) ? Math.abs(speed) : 0;
    const load = unit(throttle) * (1 - Math.max(unit(brakes), unit(handBrake)));
    const rpm = Math.min(ceiling, idle + velocity * 135 + load * 650);
    let sum = 0;
    const reserve = (voices.has('event') ? .34 : 0) + (voices.has('shift') ? .18 : 0);
    const backing = 1 - reserve - (reverse && alarm ? .16 : 0);
    if (reverse && alarm) apply(alarm, .16 * alarm.volume, 1, audioContext, destination);
    else stop(alarm);
    if (horn && signal) apply(signal, backing * .42 * signal.volume, 1, audioContext, destination);
    else stop(signal);
    const headroom = backing * (horn && signal ? .58 : 1);
    for (const l of engine) {
      l.weight = mix(l.quiet, l.loud, load) * ramp(rpm, l.rise, l.full) * (1 - ramp(rpm, l.fall, l.end));
      sum += l.weight;
    }
    for (const l of engine) {
      const pitch = mix(l.low, l.high, ramp(rpm, l.from, l.to));
      apply(l, headroom * 0.62 * l.weight / Math.max(1, sum), pitch, audioContext, destination);
    }
    const slip = Math.max(unit(handBrake), 0.74 * unit(brakes)) * ramp(velocity, 2, 8);
    for (const l of skids) {
      const active = slip >= l.start && (slip < l.end || (slip === 1 && l.end === 1));
      const level = active ? 0.33 * mix(l.quiet, l.loud, ramp(slip, skids[0].start, 1)) : 0;
      apply(l, headroom * level, 1, audioContext, destination);
    }
  }

  return {update, pause, cue, hasSignal:!!signal, type:profile.type, dispose() {
    disposed = true;
    pause();
    cues.clear();
    for (const l of [...layers, signal, alarm]) if (l) l.wave = null;
  }};
}
