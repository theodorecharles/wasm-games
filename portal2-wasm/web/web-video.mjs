// The manifest is a search path, never a URL template for game-provided input.
export function indexMovies(items) {
  const paths=new Map();
  for(const item of items) {
    const key=item.path.toLowerCase();
    paths.set(key,item);
    paths.set(item.mount+'/'+key,item);
  }
  return name=>{
    if(!name || /[\x00-\x1f]|\.\./.test(name.replaceAll('\\','/'))) return;
    let key=name.toLowerCase().replaceAll('\\','/').replace(/^\.\//,'');
    if(!key.endsWith('.bik')) key+='.bik';
    if(!key.includes('/')) key='media/'+key;
    const match=key.match(/(?:^|\/)((?:portal2(?:_dlc[12])?|update)\/media\/[\w.-]+\.bik)$/);
    return paths.get(match?.[1]||key);
  };
}

const LOOP=1, PRELOAD=2, SILENT=4;
const cacheBudget=128*1024*1024;
const clamp=(value,max)=>Math.max(0,Math.min(max,Number.isFinite(value)?value:0));

export function createVideoHost(items,url){
  const resolve=indexMovies(items);
  const active=new Map(), cached=new Map();
  let serial=0, reserved=0;
  const src=meta=>url('private/media/'+meta.id);

  function evict(id) {
    const entry=cached.get(id);
    if(!entry) return;
    cached.delete(id);
    entry.abort.abort();
    if(entry.url) URL.revokeObjectURL(entry.url);
    reserved-=entry.bytes;
  }
  function cache(path,load) {
    if(path===null && !load) {
      for(const id of cached.keys()) evict(id);
      return true;
    }
    const meta=resolve(path);
    if(!meta) return false;
    if(!load) {evict(meta.id); return true;}
    if(cached.has(meta.id)) return true;
    if(meta.bytes+reserved>cacheBudget) return false;
    const entry={abort:new AbortController(),bytes:meta.bytes};
    cached.set(meta.id,entry);
    reserved+=entry.bytes;
    fetch(src(meta),{signal:entry.abort.signal,cache:'no-store'}).then(async response=>{
      if(!response.ok) throw Error('Movie preload failed');
      const blob=await response.blob();
      if(blob.size!==entry.bytes || blob.type!=='video/webm') throw Error('Invalid movie');
      if(cached.get(meta.id)===entry) entry.url=URL.createObjectURL(blob);
    }).catch(()=>{if(cached.get(meta.id)===entry) evict(meta.id);});
    return true;
  }
  function play(clip) {
    if(!active.has(clip.id) || clip.paused) return;
    clip.video.play().catch(err=>{
      if(!active.has(clip.id) || clip.paused || err.name==='AbortError') return;
      if(err.name==='NotAllowedError') {
        if(!clip.retry) {
          clip.retry=new AbortController();
          const resume=()=>{clip.retry?.abort();clip.retry=null;play(clip);};
          for(const event of ['pointerdown','keydown'])
            window.addEventListener(event,resume,{signal:clip.retry.signal});
        }
      } else clip.error=err.message;
    });
  }
  function open(path,flags) {
    const meta=resolve(path);
    if(!meta || active.size>=256) return;
    const video=document.createElement('video');
    const canvas=document.createElement('canvas');
    canvas.width=meta.width;canvas.height=meta.height;
    const ctx=canvas.getContext('2d',{alpha:false,willReadFrequently:true});
    if(!ctx) return;
    video.playsInline=true;
    video.loop=!!(flags&LOOP);
    video.muted=!!(flags&SILENT) || !meta.audio.length;
    video.preload='auto';
    const clip={id:++serial,meta,video,ctx,paused:false,frame:0,stamp:null};
    active.set(clip.id,clip);
    video.onerror=()=>{clip.error=video.error?.message||'Decode failed';};
    const sample=(_,frame)=>{
      if(!active.has(clip.id)) return;
      clip.stamp=frame.mediaTime;
      clip.callback=video.requestVideoFrameCallback(sample);
    };
    if(video.requestVideoFrameCallback) clip.callback=video.requestVideoFrameCallback(sample);
    video.onseeked=()=>{clip.stamp=null;clip.frame=0;};
    if(flags&PRELOAD) cache(path,true);
    video.src=cached.get(meta.id)?.url||src(meta);
    play(clip);
    return clip;
  }
  function frameNumber(clip) {
    const {video,meta:{num,den,frames}}=clip;
    const seconds=clip.stamp??video.currentTime;
    return video.ended?frames:1+clamp(Math.floor(seconds*num/den+0.04),frames-1);
  }
  // End and error are actionable, too. The engine needs to call Update
  // once more to release the handle and advance to the next movie.
  function ready(id) {
    const clip=active.get(id);
    if(!clip || clip.error || clip.video.ended) return true;
    return !clip.video.seeking && clip.video.readyState>=2 && frameNumber(clip)!==clip.frame;
  }
  function read(id,dest) {
    const clip=active.get(id);
    if(!clip || clip.error) return -2;
    const {video,meta,ctx}=clip;
    if(video.seeking || video.readyState<2) return video.ended?-1:0;
    const {width,height}=meta;
    if(video.videoWidth!==width || video.videoHeight!==height || dest.length!==width*height*4) {
      clip.error='Expected '+width+'×'+height+', decoded '+video.videoWidth+'×'+video.videoHeight+', buffer '+dest.length;
      return -2;
    }
    const frame=frameNumber(clip);
    if(frame===clip.frame) return video.ended?-1:0;
    try {
      ctx.drawImage(video,0,0,width,height);
      dest.set(ctx.getImageData(0,0,width,height).data);
    } catch(error) {clip.error=error.message;return -2;}
    clip.frame=frame;
    return frame;
  }
  function pause(id,paused){
    const clip=active.get(id);
    if(!clip) return;
    clip.paused=paused;
    if(paused) clip.video.pause();
    else play(clip);
  }
  function seek(id,frame) {
    const clip=active.get(id);
    if(!clip) return;
    const {meta,video}=clip;
    clip.stamp=null;
    clip.frame=0;
    // Seek inside the frame to tolerate millisecond timestamp rounding.
    video.currentTime=(Math.floor(clamp(frame,meta.frames-1))+0.25)*meta.den/meta.num;
    if(!clip.paused && video.paused) play(clip);
  }
  function volume(id,gain) {
    const clip=active.get(id);
    if(clip) clip.video.volume=clamp(gain,1);
  }
  function resident(id) {return !!cached.get(active.get(id)?.meta.id)?.url;}
  function close(id) {
    const clip=active.get(id);
    if(!clip) return;
    active.delete(id);
    clip.retry?.abort();
    const {video,ctx,callback}=clip;
    if(callback!==undefined) video.cancelVideoFrameCallback(callback);
    video.onseeked=video.onerror=null;
    video.pause();
    video.removeAttribute('src');
    video.load();
    ctx.canvas.width=ctx.canvas.height=0;
  }
  function dispose(){
    for(const id of active.keys()) close(id);
    cache(null,false);
  }
  return {open,ready,read,seek,pause,volume,close,cache,resident,dispose,error:id=>active.get(id)?.error};
}
