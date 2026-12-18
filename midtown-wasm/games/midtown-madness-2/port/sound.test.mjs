import test from 'node:test';
import assert from 'node:assert/strict';
import {createSound, soundProfile, raceCue} from './sound.mjs';

const model = 'vpfixture';
const csv = 'AUD\\cardata\\player\\VPfixture.csv';
const dry = 'aud/cardata/player/default_surfacedry.csv';
const slow = 'aud/aud22/engines/Slow.22k.wav';
const fast = 'aud/aud22/engines/fast.22k.wav';
const skid = 'aud/aud22/surfaces/slide.22k.wav';
const alt = 'aud/aud11/slow.11k.wav';
const vehicle = [
  'Horn wave name,Horn volume,flags,Num Engine Samples',
  'none,0,0,2',
  'Engine wave name,min,max,,,,,,,,',
  'slow,0.5,0.8,1,850,1500,3500,0.7,1.4,1,4000',
  'FAST,0.5,0.9,1000,3000,7000,9000,0.8,2,1000,7000',
  'unused,0.5,0.9,2100,3300,7800,9000,0.8,2,1000,7000'
].join('\r\n');
const surface = [
  'Tunnel sound index', '0', 'surface wave,,,,,,,,',
  'NOSOUND,125,0,0,0,0,0.5,0.8,1',
  'skid wave,min slippage,max slippage',
  'slide,0.6,1'
].join('\n');

// Synthetic 16-bit PCM in a view with an odd-sized ancillary chunk and
// inclusive sampler end. No native audio API or actual audio output.
function wave(rate = 22050, channels = 1) {
  const bytes = new Uint8Array(9 + 44 + 10 + 8 * channels + 68).subarray(9);
  const data = new DataView(bytes.buffer, bytes.byteOffset);
  const name = (p, s) => bytes.set(new TextEncoder().encode(s), p);
  const u16 = (p, n) => data.setUint16(p, n, true);
  const u32 = (p, n) => data.setUint32(p, n, true);
  name(0, 'RIFF'); u32(4, bytes.length - 8); name(8, 'WAVEfmt ');
  u32(16, 16); u16(20, 1); u16(22, channels); u32(24, rate);
  u32(28, rate * channels * 2); u16(32, channels * 2); u16(34, 16);
  name(36, 'JUNK'); u32(40, 1);
  name(46, 'data'); u32(50, 8 * channels);
  u16(54, -32768); u16(56, 16384);
  const p = 54 + 8 * channels;
  name(p, 'smpl'); u32(p + 4, 60);
  u32(p + 8 + 28, 1); u32(p + 8 + 44, 1); u32(p + 8 + 48, 2);
  return bytes;
}

function archive(entries = {}) {
  const source = {[csv]: vehicle, [dry]: surface, [slow]: wave(), [fast]: wave(), [skid]: wave(), ...entries};
  const files = Object.entries(source).filter(([, data]) => data)
    .map(([name, data]) => ({name, size: data.length, stored: data.length}));
  const reads = [];
  return {files, reads, async read(path) {
    reads.push(path);
    const data = source[path];
    return typeof data === 'string' ? new TextEncoder().encode(data) : data;
  }};
}

function host() {
  const sources = [], gains = [];
  const param = () => ({value: 1, setTargetAtTime(value, t, tau) {
    assert.ok(Number.isFinite(value) && t === 1 && tau > 0);
    this.value = value;
  }});
  const node = () => ({
    connect(target) { this.target = target; },
    disconnect() { assert.ok(this.target); this.target = null; }
  });
  const audioContext = {
    state: 'running', currentTime: 1,
    createBuffer(n, frames, sampleRate) {
      const data = Array.from({length: n}, () => new Float32Array(frames));
      return {sampleRate, getChannelData(i) { return data[i]; }};
    },
    createBufferSource() {
      const source = {...node(), playbackRate: param(),
        start() { assert.ok(!this.playing); this.playing = true; },
        stop() { assert.ok(this.playing); this.playing = false; }};
      sources.push(source);
      return source;
    },
    createGain() {
      const gain = {...node(), gain: param()};
      gains.push(gain);
      return gain;
    }
  };
  return {audioContext, destination: {}, sources, gains};
}

test('requires selected files, caller audio context and explicit destination', async () => {
  const a = archive();
  assert.equal(await createSound([a], model), null);
  assert.equal(await createSound([a], model, null), null);
  assert.equal(await createSound([a], model, {audioContext: host().audioContext, destination: {context: {}}}), null);
  assert.equal(await createSound([a], model, {audioContext: host().audioContext}), null);
  assert.equal(await createSound([a], 'vp../other', host()), null);
  assert.equal(await createSound([a], 'vpunknown', host()), null);
  assert.equal(await createSound([], model, host()), null);
  assert.equal(a.reads.length, 0);
});

test('inventory respects declared layer count and resolves only metadata', async () => {
  const a = archive();
  const profile = await soundProfile([a], 'VPFIXTURE');
  assert.deepEqual(a.reads, [csv, dry]);
  assert.deepEqual(profile.engine.map(l => l.files[0].path), [slow, fast]);
  assert.equal(profile.skids[0].files[0].path, skid);
});

test('a held horn uses one named looping source, ducks engine levels and releases on blur',async()=>{
  const h=host();
  const a=archive({[csv]:vehicle.replace('none,0,0,2','Signal,0.9,0,2'),
    'aud/aud22/horns/SIGNAL.22k.wav':wave()});
  const sound=await createSound([a],model,h);
  assert(sound.hasSignal);
  sound.update({});
  const idle=h.gains[0].gain.value;
  sound.update({horn:true});
  assert.equal(h.sources.length,2);
  const signal=h.sources[1];
  assert(signal.playing&&signal.loop);
  assert.equal(signal.loopStart,1/22050);
  assert.equal(signal.loopEnd,3/22050);
  assert.equal(h.gains[1].gain.value,.42*.9);
  assert(h.gains[0].gain.value<idle);
  sound.update({horn:true});
  assert.equal(h.sources.length,2);
  sound.update({});
  assert(!signal.playing&&!signal.target&&!h.gains[1].target);
  assert.equal(h.gains[0].gain.value,idle);
  sound.update({horn:true});
  assert.equal(h.sources.length,3);
  sound.pause();
  assert(h.sources.every(s=>!s.playing&&!s.target));
  sound.dispose();
  sound.update({horn:true});
  assert.equal(h.sources.length,3);
});

test('missing, invalid or mismatched signal records preserve ordinary engine sound',async()=>{
  for(const name of ['Signal,2','none,0.9','../Signal,0.8','Unknown,0.1','Bad,0.7']) {
    const h=host();
    const a=archive({[csv]:vehicle.replace('none,0,0,2',name+',0,2'),
      'aud/aud22/horns/Signal.22k.wav':wave(),'aud/aud22/horns/Bad.22k.wav':new Uint8Array(5),
      'aud/aud22/sirens/Unknown.22k.wav':wave()});
    const sound=await createSound([a],model,h);
    assert(!sound.hasSignal);
    sound.update({horn:true});
    assert.equal(h.sources.length,1);
    sound.dispose();
  }
});

test('expired skid metadata is optional, expired engine metadata disables sound', async () => {
  const a = archive(), h = host();
  const read = a.read;
  a.read = async path => {
    if (path === dry) throw new Error('File changed');
    return read(path);
  };
  const sound = await createSound([a], model, h);
  sound.update({speed: 10, handBrake: 1});
  assert.equal(h.sources.length, 2);
  assert.ok(!a.reads.includes(skid));
  sound.dispose();
  a.read = async () => { throw new Error('File changed'); };
  assert.equal(await createSound([a], model, h), null);
});

test('caller controls start, gain routing, pause, restart and final disposal', async () => {
  const h = host();
  const sound = await createSound([archive()], model, h);
  assert.equal(h.sources.length, 0);
  sound.update({});
  assert.equal(h.sources.length, 1);
  const idle = h.sources[0];
  assert.equal(idle.target.target, h.destination);
  assert.equal(idle.loop, true);
  assert.equal(idle.loopStart, 1 / 22050);
  assert.equal(idle.loopEnd, 3 / 22050);
  assert.deepEqual([...idle.buffer.getChannelData(0)], [-1, 0.5, 0, 0]);
  sound.pause();
  sound.pause();
  assert.equal(idle.playing, false);
  assert.equal(idle.target, null);
  assert.equal(h.gains[0].target, null);
  sound.update({});
  assert.equal(h.sources.length, 2);
  sound.dispose();
  sound.dispose();
  sound.update({speed: 30});
  assert.equal(h.sources.length, 2);
  assert.ok(h.sources.every(s => !s.playing));
  assert.equal(h.audioContext.state, 'running');
});

test('speed and load vary pitch, moving brake engages skid, rest silences it', async () => {
  const h = host();
  const sound = await createSound([archive()], model, h);
  sound.update({speed: 0, handBrake: 1});
  const idle = h.sources[0].playbackRate.value;
  assert.equal(h.sources.length, 1);
  sound.update({speed: 6});
  const coast = h.sources[0].playbackRate.value;
  assert.ok(coast > idle);
  sound.update({speed: -6});
  assert.equal(h.sources[0].playbackRate.value, coast);
  sound.update({speed: 6, throttle: 1});
  assert.ok(h.sources[0].playbackRate.value > coast);
  assert.equal(h.sources.length, 2);
  for (const brakes of [{brakes: 1}, {handBrake: 1}]) {
    sound.update({speed: 10, ...brakes});
    assert.ok(h.gains[2].gain.value > 0);
    assert.ok(h.gains.reduce((sum, g) => sum + g.gain.value, 0) < 1);
  }
  sound.update({speed: NaN, throttle: Infinity, handBrake: 1});
  assert.equal(h.gains[2].gain.value, 0);
  assert.equal(h.sources.length, 3);
  h.audioContext.state = 'closed';
  sound.update({});
  assert.ok(h.sources.every(s => !s.playing));
});

test('bad primary WAV uses only the matching 11k alternate, including stereo', async () => {
  const a = archive({[slow]: wave().subarray(0, 59), [skid]: null});
  const b = archive({[csv]: null, [dry]: null, [fast]: null, [slow]: null, [skid]: null, [alt]: wave(11025, 2)});
  const h = host();
  assert.equal(await createSound([b], model, h), null);
  const sound = await createSound([b, a], model, h);
  sound.update({});
  const {buffer} = h.sources[0];
  assert.equal(buffer.sampleRate, 11025);
  assert.deepEqual([...buffer.getChannelData(0)], [-1, 0, 0, 0]);
  assert.deepEqual([...buffer.getChannelData(1)], [0.5, 0, 0, 0]);
  assert.deepEqual(b.reads, [alt]);
  sound.dispose();
});

test('missing, malformed and oversized sources do not create a partial engine', async () => {
  const h = host();
  const oversized = archive();
  oversized.files.find(f => f.name === fast).size = 1024 * 1024 + 1;
  const badWave = wave();
  badWave[20] = 3;
  const badChunk = wave();
  badChunk[52] = 255;
  for (const a of [oversized, archive({[fast]: null}), archive({[fast]: badWave}), archive({[fast]: badChunk}),
    archive({[csv]: vehicle.replace('FAST', '../FAST')}), archive({[csv]: vehicle.replace('0.5', 'NaN')}),
    archive({[csv]: vehicle.replace('0,0,2', '0,0,8')})]) {
    assert.equal(await createSound([a], model, h), null);
  }
  assert.ok(!oversized.reads.includes(fast));
  assert.equal(h.sources.length, 0);
});

const shifted = vehicle.replace('Num Engine Samples', 'Num Engine Samples,clutch wave name,clutch volume')
  .replace('none,0,0,2', 'none,0,0,2,Reverse,0.93');
const reverse = 'aud/aud22/reverse.22k.wav';
const backup = 'aud/aud11/Reverse.11k.wav';
const low = 'AUD/AUD22/StartRaceLow.22k.wav';
const high = 'aud/aud22/startracehigh.22k.wav';

test('clutch and race cues use the root bank, exact fallback and validated metadata', async () => {
  const h = host();
  const a = archive({[csv]: shifted, [reverse]: new Uint8Array(4), [backup]: wave(11025),
    [low]: wave(), 'aud/aud22/engines/startracehigh.22k.wav': wave()});
  const profile = await soundProfile([a], model);
  assert.equal(profile.alarm, null);
  assert.deepEqual(profile.cues.get('shift').files.map(f => f.path), [reverse, backup]);
  assert.deepEqual([...profile.cues.keys()], ['shift', 'startracelow']);
  const sound = await createSound([a], model, h);
  assert.equal(h.sources.length, 0);
  sound.cue('startracehigh');
  sound.cue('__proto__');
  sound.cue('shift');
  assert.equal(h.sources.length, 1);
  assert.equal(h.sources[0].buffer.sampleRate, 11025);
  assert.equal(h.sources[0].loop, false);
  assert.equal(h.sources[0].loopEnd, undefined);
  assert.equal(h.gains[0].gain.value, .18 * .93);
  assert.equal(h.gains[0].target, h.destination);
  sound.dispose();
  for (const pair of ['../Reverse,1', 'Reverse,1.2', 'Reverse,0', 'Reverse,', 'REV ERSE,.5']) {
    const invalid = archive({[csv]: shifted.replace('Reverse,0.93', pair), [reverse]: wave()});
    assert(!(await soundProfile([invalid], model)).cues.has('shift'));
    assert.deepEqual(invalid.reads, [csv, dry]);
  }
});

test('one event plus one clutch voice, with safe interruption, natural end and teardown', async () => {
  const h = host();
  const sound = await createSound([archive({[csv]: shifted, [reverse]: wave(), [low]: wave(),
    [high]: wave(24000)})], model, h);
  sound.cue('startracelow');
  const late = h.sources[0].onended;
  sound.cue('shift');
  sound.cue('startracehigh');
  late();
  assert.deepEqual(h.sources.map(s => s.playing), [false, true, true]);
  assert.equal(h.sources[0].target, null);
  assert.equal(h.gains[0].target, null);
  assert.equal(h.sources[2].buffer.sampleRate, 24000);
  h.sources[2].playing = false;
  h.sources[2].onended();
  assert.equal(h.sources[2].target, null);
  assert.equal(h.gains[2].target, null);
  sound.pause();
  sound.pause();
  assert(h.sources.every(s => !s.playing && !s.target));
  h.audioContext.state = 'suspended';
  sound.cue('shift');
  assert.equal(h.sources.length, 3);
  h.audioContext.state = 'running';
  sound.cue('shift');
  sound.dispose();
  sound.cue('shift');
  assert.equal(h.sources.length, 4);
  assert(h.sources.every(s => !s.playing && !s.target));
});

test('race events follow live transitions and suppress duplicate, restored, terminal and replay frames', () => {
  const wait = countdown => ({countdown, course: {passed: 0}});
  const gate = (passed, remaining) => ({countdown: null, course: {passed}, remaining});
  assert.equal(raceCue(null, wait(3)), 'startracelow');
  assert.equal(raceCue(wait(3), wait(2.01)), null);
  assert.equal(raceCue(wait(2.01), wait(2)), 'startracelow');
  assert.equal(raceCue(wait(1.1), wait(.9)), 'startracelow');
  assert.equal(raceCue(null, wait(1.25)), null);
  assert.equal(raceCue(wait(.04), gate(0, 12)), 'startracehigh');
  assert.equal(raceCue(gate(0, 10.1), gate(0, 10)), 'timerwarning');
  assert.equal(raceCue(gate(0, 10), gate(0, 9.5)), null);
  assert.equal(raceCue(gate(1, 10.1), gate(2, 10)), 'waypoint');
  assert.equal(raceCue(null, gate(2, 9)), null);
  assert.equal(raceCue(gate(2, 9), gate(2, 8)), null);
  assert.equal(raceCue(gate(2, 9), {...gate(3, 8), replay: true}), null);
  assert.equal(raceCue(gate(2, 9), {course: {passed: 3, finished: true}}), null);
  assert.equal(raceCue(gate(2, .1), {...gate(3, 0), expired: true}), null);
  assert.equal(raceCue(null, undefined), null);
});
