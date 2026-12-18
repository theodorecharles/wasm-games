import assert from 'node:assert/strict'
import {gameMixer} from '../browser/mixer.mjs'

// Test only the scheduling boundary. No audio device, worker, or game data.
const sources=[]
const param=(value=0)=>({value,setTargetAtTime(v){this.value=v}})
class Node {
  gain=param(1)
  frequency=param(0)
  Q=param(0)
  delayTime=param(0)
  pan=param(0)
  connect(other){return other}
  disconnect(){this.detached=true}
}
class Context {
  currentTime=8
  sampleRate=48000
  destination=new Node()
  createBiquadFilter(){return new Node()}
  createDelay(){return new Node()}
  createDynamicsCompressor(){return new Node()}
  createGain(){return new Node()}
  createStereoPanner(){return new Node()}
  createWaveShaper(){return new Node()}
  createBuffer(channels,frames,rate){
    return {duration:frames/rate,getChannelData:()=>new Float32Array(frames)}
  }
  createBufferSource(){
    const node=new Node()
    node.start=t=>node.time=t
    node.stop=()=>node.stopped=true
    sources.push(node)
    return node
  }
  close(){}
}
globalThis.AudioContext=Context
const mixer=gameMixer(()=>{})
let ended=0
const play=()=>mixer.music({pcm:new Int16Array(4410),gain:.4},()=>++ended)
for(let i=0;i<24;++i)play()
assert(sources.at(-1).time>9)
sources[0].onended()
assert.equal(ended,1)
mixer.resetMusic()
assert(sources.every(s=>s.detached))
assert(sources.slice(1).every(s=>s.stopped && !s.onended))
play()
assert.equal(sources.at(-1).time,sources[0].time)
mixer.dispose()
assert(sources.at(-1).stopped)
assert.equal(ended,1)
console.log('PASS score queue cancellation and restart after loading a save')
