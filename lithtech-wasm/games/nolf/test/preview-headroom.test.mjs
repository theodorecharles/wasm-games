import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createAudio} from '../preview/audio.mjs';
for(const shaping of [true,false]) test('shared output volume and bounded summing, waveshaper='+shaping,async()=>{
  let context,n=0;
  const nodes=[],errors=[],src=[];
  const node=fields=>{ const x={connect(other){this.next=other},disconnect(){this.next=null},...fields};nodes.push(x);return x };
  class AudioContext {
    currentTime=1;destination={};
    constructor(){context=this;if(!shaping)this.createWaveShaper=null}
    createGain(){return node({gain:{value:1,setTargetAtTime(v,t,d){assert.equal(t,1);assert.equal(d,.01);this.value=v}}})}
    createWaveShaper(){return node({})}
    createBufferSource(){const x=node({start(){},stop(){}});src.push(x);return x}
    createBuffer(channels,frames){return {getChannelData:()=>new Float32Array(frames)}}
    async resume(){}
    async suspend(){}
    async close(){this.closed=true}
  }
  const module={HEAPU8:new Uint8Array(512),
    _nolf_campaign_audio_open:()=>++n,_nolf_campaign_audio_channels:()=>2,
    _nolf_campaign_audio_rate:()=>1000,_nolf_campaign_audio_read:()=>50,
    _nolf_campaign_audio_pcm:()=>4,_nolf_campaign_audio_close(){}};
  const a=createAudio({host:{AudioContext},module,onError:e=>errors.push(e)});
  a.setVolume(.25);
  assert.ok(await a.resume());
  assert.ok(a.consume({kind:1}));
  assert.ok(a.consume({kind:6}));
  assert.equal(src.length,2);assert.equal(src[0].next,src[1].next);
  const input=src[0].next, limiter=shaping&&input.next, master=shaping?limiter.next:input;
  assert.equal(master.next,context.destination);
  assert.equal(master.gain.value,shaping?.25:.125);
  a.setVolume(2);a.setVolume(NaN);
  function sample(x){
    if(!shaping)return x*master.gain.value;
    const c=limiter.curve;
    const z=(Math.max(-1,Math.min(1,x*input.gain.value))+1)*.5*(c.length-1);
    const i=Math.floor(z);
    return (c[i]+(c[Math.ceil(z)]-c[i])*(z-i))*master.gain.value;
  }
  if(shaping){
    let prev=-1;
    for(let i=-32768;i<=32768;++i){
      const x=i/4096,y=sample(x);
      assert.ok(y>=prev && Math.abs(y)<=.95);
      assert.equal(y+sample(-x),0);
      if(Math.abs(x)<=.625)assert.equal(y,x);
      prev=y;
    }
    assert.equal(sample(0),0);assert.equal(sample(.5),.5);
  }
  for(const reported of [1.8781,1.6639]){
    assert.ok(sample(reported)>.8);assert.ok(sample(reported)<.951);
  }
  const full=sample(1.8781);a.setVolume(.25);
  assert.equal(sample(1.8781),full*.25);a.setVolume(-1);assert.equal(sample(1),0);
  await a.pause();await a.resume();assert.equal(nodes.filter(n=>n.next===context.destination).length,1);
  await a.dispose();
  assert.ok(context.closed);assert.ok(nodes.every(n=>!n.next));assert.deepEqual(errors,[]);
});
