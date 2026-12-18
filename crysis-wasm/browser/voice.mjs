// The game data stores normalized parameters. Translate the ranges from
// its bundled DSP headers to Web Audio units. These nodes approximate the
// original DSP algorithms. Always release LFOs when their voice stops.
export function parameter(entry,lo,hi,fallback){
  if(!entry || !Number.isFinite(entry[0]))return fallback
  const [v,method]=entry,x=Math.min(1,Math.max(0,v))
  return method===1 && lo>0 ? lo*(hi/lo)**x : lo+(hi-lo)*x
}
// The Web Audio compressor adds automatic makeup. Approximate its
// full-scale gain at this threshold before adding the game's own makeup.
export function voiceMakeup(threshold,ratio,makeup){
  const automatic=-threshold*(1-1/ratio)*.6
  return 10**((makeup-automatic)/20)
}
// Protect the master and recorded streams from overlapping dialogue
// transients. Keep the mix linear below the knee and leave codec headroom.
export function peakCurve(){
  const curve=new Float32Array(4097)
  for(let i=0;i<curve.length;++i){
    const x=i/2048-1,t=Math.abs(x)
    curve[i]=t<=.70?x:Math.sign(x)*(.70+.15*Math.tanh((t-.70)/.15))
  }
  return curve
}
export function routeVoice(ctx,source,target,effects){
  const nodes=[],oscillators=[],updates=[]
  let output=source
  function connect(node){
    output.connect(node)
    nodes.push(node)
    output=node
    return node
  }
  const set=(param,v,initial)=>{
    if(!Number.isFinite(v))return
    if(initial)param.value=v
    else param.setTargetAtTime(v,ctx.currentTime,.02)
  }
  for(const name of Object.keys(effects||{})){
    const update=fn=>updates.push((values,initial)=>fn(values[name]||[],initial))
    if(['Lowpass','Lowpass Simple','Highpass','ParamEQ'].includes(name)){
      const filter=connect(ctx.createBiquadFilter())
      const equalizer=name==='ParamEQ'
      const high=name==='Highpass'
      filter.type=equalizer?'peaking':high?'highpass':'lowpass'
      update((v,initial)=>{
        const hz=parameter(v[0],equalizer?20:high?1:10,22000,5000)
        set(filter.frequency,Math.min(ctx.sampleRate*.49,hz),initial)
        if(equalizer){
          set(filter.Q,1/(2*Math.sinh(Math.LN2*parameter(v[1],.2,5,1)/2)),initial)
          set(filter.gain,20*Math.log10(parameter(v[2],.05,3,1)),initial)
        }else{
          const q=parameter(v[1],1,10,Math.SQRT1_2)
          set(filter.Q,20*Math.log10(q),initial)
        }
      })
    }else if(name==='Compressor'){
      const compressor=connect(ctx.createDynamicsCompressor())
      const makeup=connect(ctx.createGain())
      compressor.ratio.value=12
      compressor.knee.value=3
      update((v,initial)=>{
        const threshold=parameter(v[0],-60,0,0)
        set(compressor.threshold,threshold,initial)
        set(compressor.attack,parameter(v[1],10,200,50)/1000,initial)
        set(compressor.release,parameter(v[2],20,1000,50)/1000,initial)
        set(makeup.gain,voiceMakeup(threshold,compressor.ratio.value,parameter(v[3],0,30,0)),initial)
      })
    }else if(name==='Flange'){
      const input=output,dry=connect(ctx.createGain()),sum=connect(ctx.createGain())
      const wet=ctx.createGain(),delay=ctx.createDelay(.02)
      const lfo=ctx.createOscillator(),amount=ctx.createGain()
      input.connect(delay).connect(wet).connect(sum)
      lfo.connect(amount).connect(delay.delayTime)
      delay.delayTime.value=.0025
      nodes.push(wet,delay,lfo,amount)
      oscillators.push(lfo)
      update((v,initial)=>{
        set(dry.gain,parameter(v[0],0,1,.45),initial)
        set(wet.gain,parameter(v[1],0,1,.55),initial)
        set(amount.gain,.0024*parameter(v[2],.01,1,1),initial)
        set(lfo.frequency,parameter(v[3],0,20,.1),initial)
      })
    }else if(name==='Distortion'){
      const shaper=connect(ctx.createWaveShaper())
      const curve=new Float32Array(1025)
      const drive=1+7*parameter(effects[name][0],0,1,0)
      for(let i=0;i<curve.length;++i)curve[i]=Math.tanh(drive*(i/512-1))/Math.tanh(drive)
      shaper.curve=curve
    }
  }
  const configure=(values,initial=false)=>{for(const fn of updates)fn(values,initial)}
  configure(effects,true)
  for(const lfo of oscillators)lfo.start()
  output.connect(target)
  return {configure,dispose(){
    for(const lfo of oscillators)lfo.stop()
    for(const node of nodes)node.disconnect()
  }}
}

// Shared room for CrySoundSystem's spatial voices. The engine supplies one
// interpolated listener environment, and each event has its own send level.
// The early reflection and diffuse tail approximate the desktop EAX mix.
const bounded=(v,lo,hi)=>Number.isFinite(v)?Math.min(hi,Math.max(lo,v)):lo
const amplitude=mb=>mb<=-10000?0:10**(bounded(mb,-10000,1000)/2000)
export function spatialMixer(ctx,mix){
  const world=ctx.createBiquadFilter()
  world.type='highshelf'
  world.frequency.value=850
  world.gain.value=0
  world.connect(mix)
  const input=ctx.createGain()
  input.channelCountMode='explicit'
  input.channelCount=1
  let room=null,settings
  function smooth(param,value,initial=false){
    if(initial)param.value=value
    else param.setTargetAtTime(value,ctx.currentTime,.025)
  }
  function build(){
    const nodes=[]
    const keep=node=>{nodes.push(node);return node}
    const shelf=type=>{
      const n=keep(ctx.createBiquadFilter())
      n.type=type
      return n
    }
    const color=shelf('highshelf')
    const reflection=keep(ctx.createDelay(.31)),early=keep(ctx.createGain())
    const predelay=keep(ctx.createDelay(.11)),late=keep(ctx.createGain())
    input.connect(color).connect(reflection)
    reflection.connect(early).connect(mix)
    reflection.connect(predelay)
    late.connect(mix)
    // Staggered feedback paths share the same decay time. Every cycle
    // contains a DelayNode and both damping filters only attenuate.
    const paths=[.0297,.0371,.0411,.0437].map((seconds,i)=>{
      const delay=keep(ctx.createDelay(.05))
      const feedback=keep(ctx.createGain()),pan=keep(ctx.createStereoPanner())
      const low=shelf('lowshelf'),high=shelf('highshelf')
      delay.delayTime.value=seconds
      feedback.gain.value=0
      predelay.connect(delay).connect(pan).connect(late)
      delay.connect(low).connect(high).connect(feedback).connect(delay)
      return {seconds,feedback,pan,low,high,side:[-.85,.85,.36,-.36][i]}
    })
    return {
      configure(p,initial){
        const set=(param,v)=>smooth(param,v,initial)
        const hz=bounded(p.reference,200,Math.min(16000,ctx.sampleRate*.45))
        const decay=bounded(p.decay,.1,20)
        const treble=decay*bounded(p.hfRatio,.1,2)
        const diffusion=bounded(p.diffusion,0,1)
        set(color.frequency,hz)
        set(color.gain,bounded(p.hf/100,-80,0))
        set(reflection.delayTime,bounded(p.earlyDelay,0,.3))
        set(predelay.delayTime,bounded(p.lateDelay,0,.1))
        set(early.gain,amplitude(p.room+p.early))
        set(late.gain,amplitude(p.room+p.late)/paths.length)
        for(const {seconds,feedback,pan,low,high,side} of paths){
          // DecayTime is RT60. Attenuation in dB scales with each pass's
          // duration. Cap feedback even for unusually long custom presets.
          const bassDb=-60*seconds/decay,trebleDb=-60*seconds/treble
          const db=Math.max(bassDb,trebleDb)
          set(feedback.gain,Math.min(.98,10**(db/20)))
          set(low.frequency,hz)
          set(high.frequency,hz)
          set(low.gain,Math.max(-80,bassDb-db))
          set(high.gain,Math.max(-80,trebleDb-db))
          set(pan.pan,side*diffusion)
        }
      },
      dispose(){
        input.disconnect()
        for(const node of nodes)node.disconnect()
      }
    }
  }
  function clear(){
    room?.dispose()
    room=null
  }
  function environment(p){
    settings=p
    smooth(world.gain,p.underwater?bounded(p.hf/100,-30,0):0)
    if(p.room<=-10000){clear();return}
    const initial=!room
    room??=build()
    room.configure(p,initial)
  }
  function route(source,send,obstruction){
    if(!room && settings && settings.room>-10000)environment(settings)
    const dry=ctx.createGain(),tone=ctx.createBiquadFilter()
    tone.type='highshelf'
    tone.frequency.value=1600
    source.connect(tone).connect(dry).connect(world)
    const level=bounded(send,0,1)
    const wet=level>0?ctx.createGain():null
    if(wet)source.connect(wet).connect(input)
    function update([direct,reflected],initial=false){
      const amount=bounded(direct,0,1)
      smooth(tone.gain,-30*amount,initial)
      smooth(dry.gain,1-.65*amount,initial)
      if(wet)smooth(wet.gain,level*(1-bounded(reflected,0,1)),initial)
    }
    update(obstruction,true)
    return {update,dispose(){tone.disconnect();dry.disconnect();wet?.disconnect()}}
  }
  function reset(){
    // Active voices keep their connection to input. Replace just the delay
    // buffers on a level change or quick load, even in the same room.
    if(!room)return
    clear()
    environment(settings)
  }
  return {route,environment,clear,reset,dispose(){clear();world.disconnect()}}
}
