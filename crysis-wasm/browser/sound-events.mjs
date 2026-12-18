// The game worker resolves CrySoundSystem names. Playback completion is
// reported by the browser mixer, so game scripts can wait on real audio.
export function soundEvents(index,send){
  const definitions=[null],names=new Map(),active=new Map(),missed=new Set()
  const {events,samples,dialogue,voices={}}=index
  const controls=new Map()
  let lastRoom
  function environment(value){
    if(lastRoom && Object.keys(value).every(k=>value[k]===lastRoom[k]))return
    lastRoom=value
    send({audio:{id:0,op:10,value}})
  }
  function curve(points,x){
    if(x<=points[0][0])return points[0][1]
    for(let i=1;i<points.length;i++){
      const [a,y]=points[i-1],[b,z]=points[i]
      if(x<=b)return y+(z-y)*(x-a)/Math.max(b-a,.00001)
    }
    return points.at(-1)[1]
  }
  function fraction(d,params,name){
    const [lo,hi]=d.ranges[name]||[0,1]
    return Math.min(1,Math.max(0,((params[name]??lo)-lo)/Math.max(hi-lo,.00001)))
  }
  function weights(d,params){
    return d.layers.map(([layer,control,curves])=>{
      const x=fraction(d,params,control)
      const choice=layer.find(([, ,start,width])=>start<=x && x<=start+width)
      if(!choice)return 0
      let gain=choice[1]*d.gain
      for(const [name,points] of Object.entries(curves)){
        if(name in params || name==='distance')gain*=curve(points,fraction(d,params,name))
      }
      return gain
    })
  }
  function filters(d,params){
    if(!d.effects?.length)return
    const result=Object.create(null)
    for(const [effect,slot,control,method,points] of d.effects){
      if(effect==='Volume')continue
      const value=curve(points,fraction(d,params,control))
      ;(result[effect]??=[])[slot]=[value,method]
    }
    return result
  }
  function parameter(owner,id,ref,name,idx,value){
    if(!ref){controls.delete(owner);return -1}
    const d=definitions[ref]
    if(!d)return -1
    const key=name?name.toLowerCase():d.params[idx]
    const pos=d.params.indexOf(key)
    if(pos<0)return -1
    if(!controls.has(owner))controls.set(owner,Object.create(null))
    const params=controls.get(owner)
    if(value===undefined)return [pos,params[key]??d.ranges[key][0]]
    if(!Number.isFinite(value) || Math.abs((params[key]??Infinity)-value)<.0005)return pos
    params[key]=value
    if(id && active.has(id)){
      send({audio:{id,op:7,value:weights(d,params)}})
      if(d.effects?.some(([name,,control])=>name!=='Volume' && control===key))
        send({audio:{id,op:8,value:filters(d,params)}})
    }
    return pos
  }
  const normal=s=>s.toLowerCase().replaceAll('\\','/').replace(/^game\//,'')
  const time=id=>{
    const s=active.get(id)
    if(!s)return 0
    const t=s.offset+(s.paused?0:performance.now()-s.began)*s.speed
    return Math.round(s.loop && s.duration?t%s.duration:t)
  }
  function resolve(path,event,voice=''){
    const key=normal(path)+(event?':'+normal(event):'')
    const infoOnly=key.startsWith('sounds/dialog:dialog:')
    const preset=infoOnly?key.slice(key.lastIndexOf(':')+1):normal(voice)
    const settings=Object.hasOwn(voices,preset)?voices[preset]:null
    const cacheKey=settings?key+'#'+preset:key
    if(names.has(cacheKey))return names.get(cacheKey)
    // CrySoundSystem queries the event before supplying the .mp2 buffer.
    // A preset has no independent speech or loop. Return only its metadata.
    if(infoOnly && settings){
      const {spatial,radius,ranges}=settings
      const record={key,id:definitions.length,preset,layers:[],ranges,params:Object.keys(ranges),
        fields:[0,44100,1,0,+spatial,...radius,0,32]}
      definitions.push(record)
      names.set(cacheKey,record)
      return record
    }
    let def=events[key]
    if(!def){
      const k=key.replace(/^.*?dialog\//,'dialog/').replace(/\.(?:mp[23]|wav)$/,'')
      const n=dialogue[k]??dialogue['dialog/'+k]
      if(n!==undefined){
        const curves=Object.create(null)
        for(const [name,,param,,points] of settings?.filters||[])
          if(name==='Volume')curves[param]=points
        def=[[[[[[n],1,0,1,false]],'',curves]],settings?.gain??1,settings?.spatial??false,
          ...(settings?.radius||[1,100]),false,8,settings?.ranges||{},32]
      }
    }
    if(!def){
      if(missed.size<30 && !missed.has(key)){
        missed.add(key)
        console.warn('Sound unmapped',key)
      }
      return null
    }
    const [layers,gain,spatial,min,max,loop,limit,ranges,priority,wet=0]=def
    const [,,,frames,hz,channels]=samples[layers[0][0][0][0][0]]
    const record={key,id:definitions.length,layers,gain,limit,ranges,wet:settings?.wet??wet,params:Object.keys(ranges),
      fields:[frames,hz,channels,frames*channels*2,+spatial,min,max,+(loop || layers[0][0][0][4]),priority]}
    definitions.push(record)
    if(settings)Object.assign(record,{preset,effects:settings.filters})
    names.set(cacheKey,record)
    return record
  }
  function start(id,ref,offset,loop,paused,volume,speed,pan,owner,spatial,direct=0,wet=0){
    const d=definitions[ref]
    if(!d?.layers.length)return
    const params=controls.get(owner)||{}
    const gains=weights(d,params)
    const entries=d.layers.map(([layer,control],i)=>{
      const p=fraction(d,params,control)
      const [variants]=layer.find(([, ,x,w])=>x<=p && p<=x+w)||layer[0]
      const sample=variants[Math.floor(Math.random()*variants.length)]
      return [sample,samples[sample],gains[i]]
    })
    const similar=Array.from(active.values()).filter(s=>s.ref===ref)
    if(!loop && d.limit>0 && similar.length>=d.limit)set(similar[0].id,0,0)
    if(active.size>=64)set(active.keys().next().value,0,0)
    const duration=Math.max(...entries.map(([,s])=>1000*s[3]/s[4]))
    active.set(id,{id,ref,offset:offset*1000,loop,paused,speed,duration,began:performance.now()})
    send({audio:{id,entries,key:d.key,offset,loop,paused,volume,speed,pan,preset:d.preset,effects:filters(d,params),
      spatial:spatial??!!d.fields[4],roomSend:d.wet,obstruction:[direct,wet]}})
  }
  function set(id,op,value){
    const s=active.get(id)
    if(id && !s)return
    if(!op){
      if(id)active.delete(id)
      else active.clear()
    }else if(s && (op===2 || op===3 || op===5 || op===6)){
      // Changes to filtering, pan or volume must not repeatedly round the
      // playhead to milliseconds as the listener moves.
      s.offset=time(id)
      s.began=performance.now()
      if(op===2)s.paused=value
      if(op===3)s.speed=value
      if(op===5)s.loop=value
      if(op===6)s.offset=value*1000
    }
    send({audio:{id,op,value}})
  }
  return {resolve,start,set,time,parameter,environment,status:id=>id?+active.has(id):active.size,finished:id=>active.delete(id)}
}
