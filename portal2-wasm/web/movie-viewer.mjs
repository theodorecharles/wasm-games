import {createVideoHost} from './web-video.mjs';

// Exercise the C++ buffer used by Source. Only pixels coming back from WASM
// are displayed, the decoder element stays offscreen.
export async function installViewer({panel,controls,runtime,url,items,node,action}) {
  if (!items.length) return;
  const {default:load}=await import(url('private/movie-check.mjs'));
  const host=createVideoHost(items,url);
  const wasm=await load({portal2Video:host,locateFile:name=>url('private/'+name)});
  const select=node('select','',controls);
  select.setAttribute('aria-label','Movie');
  for (const item of items) node('option',item.id,select).value=item.id;
  if(items.some(i=>i.id==='portal2/aperture_logo.webm')) select.value='portal2/aperture_logo.webm';
  const button=action(controls,'Check movie',()=>{
    const meta=items[select.selectedIndex];
    const path=meta.mount+'/'+meta.path;
    const id=wasm.ccall('start_movie','number',['string','number'],[path,0]);
    if(!id) {message.textContent='Movie unavailable';return;}
    const box=node('div','',runtime);
    Object.assign(box.style,{position:'absolute',inset:'0',display:'grid',background:'#050707',
      gridTemplateRows:'minmax(0,1fr) auto',zIndex:'3'});
    box.setAttribute('aria-label','Movie inspection');
    const canvas=node('canvas','',box);
    canvas.width=meta.width;
    canvas.height=meta.height;
    Object.assign(canvas.style,{width:'100%',height:'100%',objectFit:'contain'});
    const ctx=canvas.getContext('2d',{alpha:false,willReadFrequently:true});
    const row=node('div','',box);
    Object.assign(row.style,{display:'flex',gap:'1rem',alignItems:'center',padding:'1rem',color:'white',flexWrap:'wrap'});
    const status=node('span','Decoding…',row);
    const seek=node('input','',row);
    seek.type='range';seek.min='0';seek.max=String(meta.frames-1);seek.value='0';
    seek.style.flex='1';
    seek.setAttribute('aria-label','Movie frame');
    seek.oninput=()=>{wasm._seek_movie(Number(seek.value));};
    let animation,paused=false,ended=false;
    const toggle=action(row,'Pause',()=>{
      if(ended){
        ended=false;
        wasm._seek_movie(0);
        paused=true;
        animation=requestAnimationFrame(draw);
      }
      paused=!paused;
      wasm._pause_movie(Number(paused));
      toggle.textContent=paused?'Resume':'Pause';
    });
    const gain=node('input','',row);
    gain.type='range';gain.min='0';gain.max='1';gain.step='0.01';gain.value='1';
    gain.disabled=!meta.audio.length;
    gain.setAttribute('aria-label','Movie volume');
    gain.oninput=()=>wasm._volume_movie(Number(gain.value));
    const close=()=>{
      window.removeEventListener('keydown',escape,true);
      window.removeEventListener('pagehide',close);
      cancelAnimationFrame(animation);
      wasm._end_movie();
      host.dispose();
      box.remove();
      panel.hidden=false;
      button.focus();
    };
    const escape=event=>{
      if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();}
    };
    action(row,'Back to inspection',close);
    window.addEventListener('keydown',escape,true);
    window.addEventListener('pagehide',close,{once:true});
    panel.hidden=true;
    message.textContent='';
    toggle.focus();
    function draw(){
      const frame=wasm._tick_movie();
      if(frame<0){
        ended=true;
        if(frame===-2) status.textContent='Movie decode failed. '+(host.error(id)||'Invalid buffer');
        toggle.textContent='Replay';
        seek.disabled=true;
        return;
      }
      if(frame>0){
        const ptr=wasm._pixels();
        const pixels=new Uint8ClampedArray(wasm.HEAPU8.buffer,ptr,meta.width*meta.height*4);
        ctx.putImageData(new ImageData(pixels,meta.width,meta.height),0,0);
        seek.disabled=false;
        seek.value=String(frame-1);
        status.textContent='WASM · '+frame+' / '+meta.frames+' · '+(meta.audio[0]||0)+' ch';
      }
      animation=requestAnimationFrame(draw);
    }
    draw();
  });
  const message=node('span','',controls);
  message.setAttribute('role','status');
}
