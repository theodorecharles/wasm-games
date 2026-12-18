// The front end and the two campaign monitor materials share one FFmpeg
// module. Each stream owns a decoder, file position and audio timeline.
const sources=new Map([
  ['localized/video/bg.sfd',0],
  ['localized/video/intro.sfd',0],
  ['localized/video/cinefleet_cdcalien_monitor.sfd',1],
  ['localized/video/cinerescue_researchdome_monitor.sfd',2]
])
const status={error:0,preparing:1,playing:2,finished:3,paused:4,unfocused:5,stopped:6}
const now=()=>performance.timeOrigin+performance.now()
export async function createCinema(canvas,blobs,send){
  if(!canvas)return null
  const files=new Map()
  for(const {name,data} of blobs){
    const key=name.toLowerCase()
    if(sources.has(key))files.set(key,data)
  }
  const reader=new FileReaderSync(),screen=canvas.getContext('2d',{alpha:false})
  if(!screen)return null
  const players=new Map(),streams=[]
  let codec,serial=0,focused=true,direct=typeof globalThis.VideoFrame==='function'
  function picture(item,t){
    const offset=codec._sfd_yuv(item.slot)
    const planes=codec.HEAPU8.subarray(offset,offset+item.w*item.h*3/2)
    if(direct){
      try{
        return new VideoFrame(planes,{
          format:'I420',codedWidth:item.w,codedHeight:item.h,timestamp:Math.round(t*1e6)
        })
      }catch{direct=false}
    }
    // Store only the packed planes. Convert a frame when it is selected
    // for presentation, never while skipping late frames.
    return {i420:planes.slice(),close(){this.i420=null}}
  }
  function paint(item,ctx,...view){
    const {image,w,h}=item
    if(!image.i420){
      ctx.drawImage(image,...view)
      return
    }
    if(!item.rgb){
      item.rgb=new OffscreenCanvas(w,h)
      item.rgbCtx=item.rgb.getContext('2d',{alpha:false})
      item.pixels=item.rgbCtx.createImageData(w,h)
    }
    if(item.converted!==image){
      const src=image.i420,out=item.pixels.data
      const u=w*h,v=u+u/4
      // Limited-range BT.601 for the installed SD MPEG-1 files. The
      // ImageData buffer clamps out-of-gamut values during assignment.
      for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i++){
        const j=(y>>1)*(w>>1)+(x>>1)
        const l=298*(src[i]-16)+128,cb=src[u+j]-128,cr=src[v+j]-128
        out[4*i]=(l+409*cr)>>8
        out[4*i+1]=(l-100*cb-208*cr)>>8
        out[4*i+2]=(l+516*cb)>>8
        out[4*i+3]=255
      }
      item.rgbCtx.putImageData(item.pixels,0,0)
      item.converted=image
    }
    ctx.drawImage(item.rgb,...view)
  }
  function pcm(slot,data,rate){
    const item=streams[slot]
    if(!item?.sound || !item.origin)return
    const at=item.origin+1000*item.audioTime
    item.audioTime+=data.length/(2*rate)
    // A delayed render must not queue a backlog of obsolete audio.
    if(at+1000*data.length/(2*rate)<now())return
    const audio={seq:item.seq,monitor:slot!==0,at,data,rate,gain:item.gain}
    self.postMessage({cinemaAudio:audio},[data.buffer])
  }
  try{
    const {default:create}=await import('./sfd.mjs')
    codec=await create({slice(slot,pos,n){
      return new Uint8Array(reader.readAsArrayBuffer(streams[slot].file.slice(pos,pos+n)))
    },pcm})
  }catch(error){
    console.warn('Movie decoder unavailable',error)
    return null
  }
  function discard(item){
    for(const {frame} of item.queue)frame.close()
    item.queue.length=0
    item.image?.close()
    item.image=null
    item.painted=item.converted=null
  }
  function stopAudio(item){
    if(item.sound)send({cinemaSilence:item.seq})
  }
  function close(item){
    if(!item || streams[item.slot]!==item)return
    for(const [id,p] of players)if(p.item===item)players.delete(id)
    discard(item)
    stopAudio(item)
    if(!item.slot && item.visible)send({cinemaEnd:item.seq})
    streams[item.slot]=null
    codec._sfd_close(item.slot)
  }
  function release(id){
    const p=players.get(id)
    if(!p)return
    players.delete(id)
    if(--p.item.refs===0)close(p.item)
  }
  function prepare(item){
    discard(item)
    const size=codec._sfd_open(item.slot,item.file.size,+item.sound)
    if(!size)throw Error('Cannot open the local SFD stream')
    item.w=size&65535
    item.h=size>>>16
    item.size=size
    item.state=status.preparing
    item.audioTime=item.origin=item.last=0
    item.clock=null
    item.eof=false
    return size
  }
  function open(id,path,options,sound){
    const key=path.replaceAll('\\','/').toLowerCase().replace(/^(?:\/crysis\/)?(?:game\/)?/,'')
    const slot=sources.get(key)
    if(slot===undefined)return 0
    const file=files.get(key)
    const intro=key.endsWith('/intro.sfd')
    release(id)
    if(!file || file.size<32 || file.size>256*1024*1024){
      if(intro)send({introUnavailable:true})
      return 0
    }
    // CDynTextureSource requests delayed playback. Do not start a monitor or
    // its soundtrack until the renderer actually asks to draw the material.
    if(slot && !(options&2))return 0
    if(!slot)close(streams[0])
    let item=streams[slot]
    try{
      if(!item){
        item=streams[slot]={slot,file,seq:++serial,refs:0,loop:!!(options&1),intro,
          sound:!!sound && (intro || slot===1),gain:1,queue:[],visible:false}
        prepare(item)
      }
      players.set(id,{item,view:[0,0,canvas.width,canvas.height]})
      item.refs++
      return item.size
    }catch(error){
      close(item)
      if(intro)send({introUnavailable:true})
      console.warn('Movie unavailable',key,error)
      return 0
    }
  }
  function play(item,clock,gain){
    const wall=now()
    item.gain=Number.isFinite(gain)?Math.max(0,Math.min(1,gain)):1
    if(!focused)return false
    if(item.state===status.preparing){
      item.state=status.playing
      item.origin=wall+(item.sound?110:0)
      item.elapsed=(wall-item.origin)/1000
      item.clock=clock
      if(!item.slot && !item.visible){
        screen.fillStyle='black'
        screen.fillRect(0,0,canvas.width,canvas.height)
        send({cinemaStart:item.seq,intro:item.intro})
        item.visible=true
      }
    }
    if(item.state!==status.playing)return false
    if(item.slot){
      // Use simulation time for the world. An off-camera or paused monitor
      // resumes at its last visible frame without decoding minutes in one go.
      const step=clock-item.clock
      item.clock=clock
      if(step>=0 && step<=.5)item.elapsed+=step
      else stopAudio(item)
      item.origin=wall-1000*item.elapsed
    }else item.elapsed=(wall-item.origin)/1000
    let budget=24
    const until=item.elapsed+(item.sound ? .22 : .04)
    while(!item.eof && budget-- && item.queue.length<18 && (!item.queue.length || item.last<until)){
      const t=codec._sfd_next(item.slot)
      if(t===-1){item.eof=true;break}
      if(!Number.isFinite(t) || t<0)throw Error('Invalid SFD frame')
      const frame=picture(item,t)
      item.queue.push({t,frame})
      item.last=t
      if(item.queue.length>1 && item.queue[1].t<=item.elapsed)item.queue.shift().frame.close()
    }
    while(item.queue.length && item.queue[0].t<=item.elapsed){
      item.image?.close()
      item.image=item.queue.shift().frame
    }
    if(item.eof && !item.queue.length && item.elapsed>=Math.max(item.last+.04,item.audioTime)){
      if(item.loop){
        stopAudio(item)
        prepare(item)
        return play(item,clock,gain)
      }
      item.state=status.finished
    }
    return true
  }
  function failure(item,error){
    if(item.state===status.error)return
    item.state=status.error
    stopAudio(item)
    discard(item)
    if(item.intro)send({introUnavailable:true})
    console.warn('Movie playback stopped',error)
  }
  function texture(id,gl,target,x,y,w,h,clock,gain){
    const item=players.get(id)?.item
    if(!item?.slot || !target || !Number.isFinite(clock))return false
    try{
      if(!play(item,clock,gain))return false
      // A texture can be resized or moved in the atlas between two decoded
      // frames. Retain the current image until the next one is due.
      if(!item.tile){
        item.tile=new OffscreenCanvas(w,h)
        item.ctx=item.tile.getContext('2d',{alpha:false})
      }
      if(item.tile.width!==w || item.tile.height!==h){
        item.tile.width=w
        item.tile.height=h
        item.painted=null
      }
      if(item.image && item.painted!==item.image){
        paint(item,item.ctx,0,0,w,h)
        item.painted=item.image
      }
      const previous=gl.getParameter(gl.TEXTURE_BINDING_2D)
      try{
        gl.bindTexture(gl.TEXTURE_2D,target)
        gl.texSubImage2D(gl.TEXTURE_2D,0,x,y,gl.RGBA,gl.UNSIGNED_BYTE,item.tile)
      }finally{gl.bindTexture(gl.TEXTURE_2D,previous)}
      return true
    }catch(error){failure(item,error);return false}
  }
  function pause(item,reason){
    if(reason && item.state===status.playing){
      item.pausedAt=now()
      item.state=reason
    }else if(!reason && (item.state===status.paused || item.state===status.unfocused)){
      item.origin+=now()-item.pausedAt
      item.state=status.playing
    }
  }
  return {
    open,texture,
    close(){for(const item of streams)close(item)},
    view(id,...view){const p=players.get(id);if(p)p.view=view},
    focus(value){
      focused=value
      for(const item of streams)if(item && item.state!==status.paused)
        pause(item,value?0:status.unfocused)
    },
    operate(id,op,arg,gain){
      const p=players.get(id)
      if(!p)return 0
      const item=p.item
      try{
        if(op===0){release(id);return 1}
        if(op===1)return item.state
        if(op===2){
          if(item.state===status.stopped || item.state===status.finished)prepare(item)
          else pause(item,0)
        }
        if(op===3){stopAudio(item);item.state=status.stopped}
        if(op===4)pause(item,arg?status.paused:0)
        if(op===5){
          if(item.slot || !play(item,0,gain))return 0
          if(item.image && item.painted!==item.image){
            paint(item,screen,...p.view)
            item.painted=item.image
          }
        }
        return 1
      }catch(error){failure(item,error);return 0}
    }
  }
}
