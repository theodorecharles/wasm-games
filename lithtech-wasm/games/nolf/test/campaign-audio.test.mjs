// Simulate one-shot completion and looping endpoints without a device.
import assert from 'node:assert/strict';
import {createAudio} from '../preview/audio.mjs';

const gains = [], panners = [], sources = [], finished = [], failures = [];
const filters = [], delays = [];
let released = 0, clock;
function endpoint() {
  return {connect(other) { this.to = other; }, disconnect() { this.to = null; }};
}
class AudioContext {
  constructor() { clock = this; }
  currentTime = 0;
  destination = {};
  createGain() {
    const node = {...endpoint(), gain:{value:1}};
    gains.push(node);
    return node;
  }
  createStereoPanner() {
    const node = {...endpoint(), pan:{value:0}};
    panners.push(node);
    return node;
  }
  createBiquadFilter() {
    const node = {...endpoint(), frequency:{value:0}};
    filters.push(node);
    return node;
  }
  createDelay() {
    const node = {...endpoint(), delayTime:{value:0}};
    delays.push(node);
    return node;
  }
  createBuffer(channels, length) {
    assert.ok(channels === 1 || channels === 2);
    return {getChannelData() { return new Float32Array(length); }};
  }
  createBufferSource() {
    const node = {...endpoint(), playbackRate:{value:1},
      start(time) { this.time = time; }, stop() { this.stopped = true; }};
    sources.push(node);
    return node;
  }
  async resume() {}
  async close() {}
}
const module = {
  HEAPU8:new Uint8Array(1024),
  _nolf_campaign_audio_open:() => 1,
  _nolf_campaign_audio_channels:() => 1,
  _nolf_campaign_audio_rate:() => 1000,
  _nolf_campaign_audio_read:() => 50,
  _nolf_campaign_audio_pcm:() => 8,
  _nolf_campaign_audio_close:() => { released++; }
};
const audio = createAudio({module, host:{AudioContext},
  onSoundEnd:event => finished.push(event.target), onError:error => failures.push(error)});
await audio.resume();
const fx = {kind:1, owner:'receiver', target:'receiver', position:[50,0,0], amount:100,
  innerRadius:25, volume:75, pitchShift:2, ambient:false};
assert.ok(audio.consume(fx));
assert.equal(gains.length, 2);
assert.equal(gains[1].gain.value, .5);
assert.equal(panners[0].pan.value, 1);
assert.equal(sources[0].playbackRate.value, 2);
assert.equal(sources[0].to, gains[1]);
audio.setListener([50, 0, 0], 0);
assert.equal(gains[1].gain.value, .75);
audio.setListener([200, 0, 0], 0);
assert.equal(gains[1].gain.value, 0);
assert.equal(panners[0].pan.value, -1);
sources[0].onended();
await Promise.resolve();
assert.deepEqual(finished, ['receiver']);
assert.equal(gains[1].to, null);
const oneShot = {...fx,target:'receiver#2',ambient:true};
assert.ok(audio.consume(oneShot));
assert.equal(panners.length,1);
assert.ok(audio.consume({...oneShot,kind:17}));
assert.equal(sources.at(-1).stopped,true);
assert.equal(sources.at(-1).onended,null);
assert.deepEqual(finished,['receiver']);
audio.setListener([0,0,0],0);
assert.ok(audio.consume({...fx, kind:16, innerRadius:120, ambient:true}));
assert.equal(gains.at(-1).gain.value,.75);
assert.equal(panners.length,1);
assert.equal(sources.length,5);
assert.equal(sources[4].time,.05);
audio.setListener([150,0,0],0);
assert.equal(gains.at(-1).gain.value,0);
audio.reset();
assert.equal(released,3);
assert.ok(sources.slice(2).every(source => source.stopped && !source.to));
audio.setListener([0,0,0],0);
const attached = {...fx, playAttached:true, cutoffHz:800, target:'speaker'};
assert.ok(audio.consume(attached));
const source = sources.at(-1), spatial = source.to;
assert.equal(filters.length, 1);
assert.equal(filters[0].type, 'lowpass');
assert.equal(filters[0].frequency.value, 800);
assert.equal(spatial.to, filters[0]);
assert.ok(audio.consume({...attached,kind:18,owner:'different',position:[150,0,0]}));
assert.equal(spatial.gain.value, .5);
assert.ok(audio.consume({...attached,kind:18,position:[150,0,0]}));
assert.equal(spatial.gain.value, 0);
assert.ok(audio.consume({...attached,kind:18,position:[-10,0,0]}));
assert.equal(spatial.gain.value, .75);
assert.equal(panners.at(-1).pan.value,-1);
assert.equal(sources.at(-1),source);
assert.equal(source.stopped,undefined);
assert.ok(audio.consume({...attached,kind:17}));
assert.equal(filters[0].to, null);
assert.ok(audio.consume({...fx,reverbTimeMs:200,reverbMix:.2}));
assert.equal(delays.length, 3);
assert.ok(delays.every(d => d.delayTime.value > 0 && d.delayTime.value < .2));
audio.reset();
assert.ok(delays.every(d => !d.to));

// Deliver end callbacks after a score has changed or reset. The new
// segment must never advance in response to a stale source.
let generation=1, ended=0, opens=0, offset=0, current='authored';
Object.assign(module, {
  UTF8ToString:() => current,
  _nolf_campaign_music_generation:() => generation,
  _nolf_campaign_music_segment:() => 8,
  _nolf_campaign_music_volume:() => offset,
  _nolf_campaign_music_open:g => { assert.equal(g, generation); opens++; return 17; },
  _nolf_campaign_music_skipped:() => 0,
  _nolf_campaign_music_ended:g => { assert.equal(g,generation); ended++; generation++; }
});
audio.syncScore();
assert.equal(opens,1);
offset = -2000;
audio.syncScore();
assert.equal(sources.at(-1).to.gain.value,.1);
assert.equal(opens,1);
sources.at(-1).onended();
generation++;
audio.syncScore();
await Promise.resolve();
assert.equal(ended,0);
assert.equal(opens,2);
sources.at(-1).onended();
await Promise.resolve();
assert.equal(ended,1);
assert.equal(opens,3);
sources.at(-1).onended();
audio.reset();
await Promise.resolve();
assert.equal(ended,1);
audio.syncScore();
assert.equal(opens,4);
current='';
generation++;
audio.syncScore();
assert.equal(sources.at(-1).stopped,true);
assert.equal(opens,4);
current = 'no matching instrument';
generation++;
module._nolf_campaign_music_open = () => 0;
module._nolf_campaign_music_duration = () => 12;
audio.syncScore();
clock.currentTime = 11;
audio.syncScore();
assert.equal(ended,1);
clock.currentTime = 12;
audio.syncScore();
assert.equal(ended,2);
module._nolf_campaign_music_duration = () => 0;
generation++;
audio.syncScore();
clock.currentTime = 600;
audio.syncScore();
assert.equal(ended,2);
await audio.dispose();
assert.deepEqual(failures,[]);
console.log('Spatial gain, stereo, pitch, attached motion, filtering and score generation callbacks passed.');
