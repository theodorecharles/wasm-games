// Deterministic host. No audio devices, assets, exported media or browser.
import assert from 'node:assert/strict';
import {createAudio} from '../preview/audio.mjs';
const sources = [], gains = [], panners = [], opened = [], failed = [], ended = [], finished = [];
const live = new Map();
let context, serial = 0;
const node = () => ({
  connect(target) { this.output = target; },
  disconnect() { this.output = null; }
});
class Context {
  currentTime = 0;
  destination = {};
  constructor() { context = this; }
  createGain() {
    const gain = {...node(), gain:{value:1}};
    gains.push(gain);
    return gain;
  }
  createStereoPanner() {
    const pan = {...node(), pan:{value:0}};
    panners.push(pan);
    return pan;
  }
  createBuffer(channels, frames) {
    return {getChannelData() { return new Float32Array(frames); }};
  }
  createBufferSource() {
    const source = {...node(), start(t) { this.when = t; }, stop() { this.stopped = true; }};
    sources.push(source);
    return source;
  }
  async resume() {}
  async suspend() {}
  async close() {}
}
const module = {
  HEAPU8:new Uint8Array(1024),
  _nolf_campaign_audio_open(index) {
    opened.push(index);
    live.set(++serial, 0);
    return serial;
  },
  _nolf_campaign_audio_rate() { return 1000; },
  _nolf_campaign_audio_channels() { return 1; },
  _nolf_campaign_audio_read(handle, frames) {
    assert(live.has(handle));
    const i=live.get(handle);
    live.set(handle,i+1);
    return i===0 ? frames/2 : 0;
  },
  _nolf_campaign_audio_pcm() { return 4; },
  _nolf_campaign_audio_rewind(handle) { live.set(handle,0); return true; },
  _nolf_campaign_audio_close(handle) { assert(live.delete(handle)); }
};
const audio = createAudio({module, host:{AudioContext:Context}, onSoundEnd:e=>finished.push(e),
  onDialogueEnd:e=>ended.push(e), onError:e=>failed.push(e)});
await audio.resume();
const motion = {kind:16, owner:'Lift', target:'#mover/50', index:1, payload:'up',
  playAttached:true, amount:1200, innerRadius:600, position:[900,0,0], volume:100, pitchShift:1};
const move = {...motion, kind:18, position:[750,0,0]};
const stop = {...motion, kind:17};
assert(audio.consume(motion));
assert.equal(sources.length,3);
assert.equal(live.size,1);
const voice = sources[0].output;
assert.equal(voice.gain.value,.5);
for(let i=0;i<10;i++) assert(audio.consume(move));
assert.equal(voice.gain.value,.75);
assert.equal(sources.length,3);
assert.deepEqual(opened,[1]);
await audio.pause();
assert.equal(live.size,1);
assert(sources.every(node=>!node.stopped));
await audio.resume();
assert.equal(sources.length,3);
context.currentTime = .05;
sources[0].onended();
assert.equal(sources.length,4);
assert.equal(sources.at(-1).output,voice);
assert.deepEqual(opened,[1]);
assert(audio.consume(stop));
assert.equal(live.size,0);
assert(sources.slice(1).every(node=>node.stopped));
assert.equal(voice.output,null);
const down={...move, kind:16, index:2, payload:'down'};
assert(audio.consume(down));
assert.equal(live.size,1);
const prior = sources.slice(-3);
await audio.pause();
audio.reset();
assert.equal(live.size,0);
assert(prior.every(node=>node.stopped));
assert(audio.consume({...down,index:3}));
assert.equal(live.size,1);
assert.equal(sources.length,7);
await audio.resume();
assert.equal(sources.length,10);
assert.equal(sources.at(-1).output.gain.value,.75);
assert.deepEqual(opened,[1,2,3]);
assert(audio.consume({...down, kind:17}));
assert.equal(live.size,0);
await audio.dispose();
assert.deepEqual(failed,[]);
assert.deepEqual(finished,[]);
assert.deepEqual(ended,[]);
console.log('Pause/resume retains the active loop. Reversal and restore use one new handle each. Repeated MoveSound never reopened a stream.');
