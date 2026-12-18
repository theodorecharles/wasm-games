import {routeVoice,peakCurve,spatialMixer} from './voice.mjs'
const clamp=(x,a,b)=>Number.isFinite(x)?Math.min(b,Math.max(a,x)):a

export function gameMixer(finished){
  const ctx=new AudioContext({latencyHint:'interactive'})
  const mix=ctx.createGain(),limiter=ctx.createDynamicsCompressor(),output=ctx.createGain()
  const ceiling=ctx.createWaveShaper()
  ceiling.curve=peakCurve()
  mix.connect(limiter).connect(ceiling).connect(output).connect(ctx.destination)
  const spatial=spatialMixer(ctx,mix)
  const cache=new Map(),voices=new Map(),pending=new Map()
  let bytes=0,paused=false,worker,recorder,capture
  const stats={presets:{},played:0,errors:0,samples:0,voices:0,score:0,blocks:0,late:0,last:''}
  let nextMusic=0
  const scheduledMusic=new Set()
  function resetMusic(){
    for(const s of scheduledMusic){s.onended=null;s.stop();s.disconnect()}
    scheduledMusic.clear()
    nextMusic=0
  }
  function music({pcm,gain},ended){
    const b=ctx.createBuffer(2,pcm.length/2,44100)
    let peak=0
    for(let ch=0;ch<2;ch++){
      const dst=b.getChannelData(ch)
      for(let i=0;i<dst.length;i++){
        dst[i]=pcm[i*2+ch]*gain/32768
        peak=Math.max(peak,Math.abs(dst[i]))
      }
    }
    if(peak>.0001){
      if(++stats.score===1)console.log('CE2 music output',peak,gain)
    }
    ++stats.blocks
    const s=ctx.createBufferSource()
    s.buffer=b
    s.connect(mix)
    scheduledMusic.add(s)
    s.onended=()=>{scheduledMusic.delete(s);s.disconnect();ended()}
    if(nextMusic<ctx.currentTime){
      if(nextMusic>0 && peak>.0001)stats.late++
      nextMusic=ctx.currentTime+.025
    }
    s.start(nextMusic)
    nextMusic+=b.duration
  }
  let frozen=false
  const movieTracks=new Map()
  let frozenAt=0
  function endCinema(seq){
    // A menu change must never stop the monitor in a loaded scene.
    for(const [key,track] of movieTracks){
      if(seq!==undefined && key!==seq)continue
      for(const node of track.nodes){node.onended=null;node.stop();node.disconnect()}
      track.nodes.clear()
      movieTracks.delete(key)
    }
  }
  function cinemaAudio({seq,data,rate,at,gain=1}){
    if(ctx.state==='closed' || !data.length)return
    const b=ctx.createBuffer(2,data.length/2,rate)
    const left=b.getChannelData(0),right=b.getChannelData(1)
    const amplitude=clamp(gain,0,1)/32768
    for(let i=0;i<left.length;i++){
      left[i]=data[2*i]*amplitude
      right[i]=data[2*i+1]*amplitude
    }
    // Each SFD has a separate sample clock. An in-flight block delivered
    // during suspend belongs on the frozen audio timeline after resume.
    let track=movieTracks.get(seq)
    if(!track)movieTracks.set(seq,track={nodes:new Set(),next:0})
    const wall=frozen?frozenAt:performance.timeOrigin+performance.now()
    const now=ctx.currentTime,target=now+(at-wall)/1000
    const start=track.next && Math.abs(target-track.next)<.035?track.next:target
    track.next=start+b.duration
    if(track.next<=now)return
    const node=ctx.createBufferSource()
    node.buffer=b
    node.connect(mix)
    track.nodes.add(node)
    node.onended=()=>{track.nodes.delete(node);node.disconnect()}
    node.start(Math.max(now,start),Math.max(0,now-start))
  }
  const unlock=()=>{if(!frozen && ctx.state==='suspended')void ctx.resume()}
  function freeze(value){
    if(value && !frozen)frozenAt=performance.timeOrigin+performance.now()
    frozen=!!value
    if(frozen)void ctx.suspend()
    else unlock()
  }
  const setVolume=value=>{output.gain.value=clamp(value,0,1)}
  const volume=(param,v)=>param.setTargetAtTime(v,ctx.currentTime,.008)
  const errors=new Set()
  function warn(message){
    stats.errors++
    if(errors.has(message)||errors.size>=10)return
    errors.add(message)
    console.warn('Audio',message)
  }
  function init(files){
    worker=new Worker('./sound-worker.mjs',{type:'module',name:'CrySoundSystem'})
    worker.onerror=e=>{
      warn(e.message)
      for(const {reject} of pending.values())reject(Error('Audio decoder unavailable'))
      pending.clear()
    }
    worker.onmessage=({data:{n,error,pcm}})=>{
      const row=pending.get(n)
      if(!row)return
      pending.delete(n)
      if(error){row.reject(Error(error));return}
      try{
        const frames=pcm.length/row.channels, b=ctx.createBuffer(row.channels,frames,Math.max(row.rate,8000))
        for(let c=0;c<row.channels;c++){
          const dst=b.getChannelData(c)
          for(let i=0;i<frames;i++)dst[i]=pcm[i*row.channels+c]/32768
        }
        stats.samples++
        bytes+=pcm.byteLength*2
        cache.set(n,b)
        while(bytes>96*1024*1024 && cache.size>1){
          const [old,sample]=cache.entries().next().value
          bytes-=sample.numberOfChannels*sample.length*4
          cache.delete(old)
        }
        row.resolve(b)
      }catch(e){row.reject(e)}
    }
    worker.postMessage({files})
  }
  function get(n,entry){
    const b=cache.get(n)
    if(b){cache.delete(n);cache.set(n,b);return b}
    if(pending.has(n))return pending.get(n).promise
    const wait=Promise.withResolvers()
    pending.set(n,{...wait,rate:entry[4],channels:entry[5]})
    worker.postMessage({n,entry})
    return wait.promise
  }
  function halt(v){
    if(!v.sources.length)return
    v.offset+=(ctx.currentTime-v.began)*v.speed
    for(const s of v.sources){s.onended=null;s.stop();s.disconnect()}
    for(const weight of v.weights)weight.disconnect()
    v.weights=[]
    v.sources.length=0
  }
  function close(v){
    halt(v)
    v.effectsRoute?.dispose()
    v.spatialRoute?.dispose()
    v.gain.disconnect()
    v.panNode.disconnect()
    voices.delete(v.id)
    stats.voices=voices.size
    finished(v.id)
  }
  function begin(v){
    if(v.paused || paused || !v.buffers || v.sources.length || !voices.has(v.id))return
    v.began=ctx.currentTime
    v.weights=[]
    for(const [b,weight,rate] of v.buffers){
      const s=ctx.createBufferSource(),weightNode=ctx.createGain()
      v.weights.push(weightNode)
      weightNode.gain.value=weight
      s.buffer=b
      s.loop=!!v.loop
      s.playbackRate.value=v.speed*rate/b.sampleRate
      s.connect(weightNode).connect(v.gain)
      s.onended=()=>{
        const i=v.sources.indexOf(s)
        if(i<0)return
        v.sources.splice(i,1)
        s.disconnect()
        weightNode.disconnect()
        if(!v.sources.length)close(v)
      }
      v.sources.push(s)
      const t=Math.max(0,v.offset*rate/b.sampleRate)
      s.start(0,v.loop?t%b.duration:Math.min(t,b.duration))
    }
    if(v.preset){
      stats.presets[v.preset]=(stats.presets[v.preset]||0)+1
      console.log('CE2 voice',v.preset,v.key,Object.keys(v.effects||{}).join(','))
    }
    ++stats.played
    stats.last=v.key
    if(stats.played<32 || stats.played%100===0 || /dialog\/island|cutscenes:00_island/.test(v.key))
      console.log('Sound playing',v.key,'volume',v.gain.gain.value,'master',mix.gain.value,ctx.state)
  }
  function apply(v,op,value){
    switch(op){
      case 0:close(v);break
      case 1:volume(v.gain.gain,clamp(value,0,2));break
      case 2:v.paused=!!value;if(value)halt(v);else begin(v);break
      case 3:{
        if(v.sources.length){
          v.offset+=(ctx.currentTime-v.began)*v.speed
          v.began=ctx.currentTime
        }
        const s=clamp(value,.125,4)
        for(const source of v.sources)source.playbackRate.value*=s/v.speed
        v.speed=s
        break
      }
      case 4:volume(v.panNode.pan,clamp(value,-1,1));break
      case 5:v.loop=!!value;for(const source of v.sources)source.loop=v.loop;break
      case 6:halt(v);v.offset=value;begin(v);break
      case 8:v.effectsRoute?.configure(value);break
      case 9:v.spatialRoute?.update(value);break
      case 7:
        for(const [i,w] of value.entries()){
          v.entries[i][2]=w
          if(v.buffers)v.buffers[i][1]=w
          if(v.weights?.[i])volume(v.weights[i].gain,w)
        }
        break
    }
  }
  async function handle(msg){
    const {id,op,value,entries}=msg
    if(!id){
      if(op===1)volume(mix.gain,clamp(value,0,1))
      if(op===2){paused=!!value;for(const v of voices.values())paused?halt(v):begin(v)}
      if(op===10)spatial.environment(value)
      if(op===0){
        for(const v of voices.values())close(v)
        spatial.clear()
      }
      return
    }
    if(!entries){
      const v=voices.get(id)
      if(v)apply(v,op,value)
      return
    }
    const v={...msg,gain:ctx.createGain(),panNode:ctx.createStereoPanner(),sources:[],speed:clamp(msg.speed,.125,4)}
    v.gain.gain.value=clamp(msg.volume,0,2)
    v.panNode.pan.value=clamp(msg.pan,-1,1)
    if(v.effects && Object.keys(v.effects).length)v.effectsRoute=routeVoice(ctx,v.gain,v.panNode,v.effects)
    else v.gain.connect(v.panNode)
    if(v.spatial)v.spatialRoute=spatial.route(v.panNode,v.roomSend,v.obstruction)
    else v.panNode.connect(mix)
    voices.set(id,v)
    stats.voices=voices.size
    try{
      const buffers=await Promise.all(entries.map(([n,entry])=>get(n,entry)))
      v.buffers=buffers.map((b,i)=>[b,entries[i][2],entries[i][1][4]])
      begin(v)
    }catch(e){warn(String(e));if(voices.has(id))close(v)}
  }
  function record(){
    if(recorder)throw Error('Already capturing sound')
    capture=ctx.createMediaStreamDestination()
    output.connect(capture)
    const r=recorder=new MediaRecorder(capture.stream,{mimeType:'audio/webm;codecs=opus',audioBitsPerSecond:160000})
    const chunks=[]
    r.ondataavailable=e=>chunks.push(e.data)
    r.done=new Promise((resolve,reject)=>{
      r.onerror=e=>reject(e.error)
      r.onstop=async()=>{
        output.disconnect(capture)
        for(const track of capture.stream.getTracks())track.stop()
        recorder=capture=null
        const bytes=new Uint8Array(await new Blob(chunks).arrayBuffer())
        let text=''
        for(let i=0;i<bytes.length;i+=16384)text+=String.fromCharCode(...bytes.subarray(i,i+16384))
        resolve(btoa(text))
      }
    })
    r.start()
  }
  function stopRecording(){const r=recorder;r.stop();return r.done}
  function dispose(){
    endCinema()
    resetMusic()
    worker?.terminate()
    for(const v of voices.values())close(v)
    spatial.dispose()
    cache.clear()
    void ctx.close()
  }
  const resetScene=()=>{resetMusic();spatial.reset()}
  return {init,unlock,freeze,cinemaAudio,endCinema,setVolume,handle,music,resetMusic,resetScene,record,stopRecording,dispose,inspect:()=>({...stats,state:ctx.state,paused,master:mix.gain.value,output:output.gain.value})}
}
