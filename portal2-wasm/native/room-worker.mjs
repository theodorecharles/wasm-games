import createModule from './factories.mjs';
import {verify} from './factory-run.mjs';
import {surfaceFiles,displayInputs} from './runtime-modules.mjs';

export function unpackRoom(buffer) {
  const header=new DataView(buffer).getUint32(0,true);
  if(header>1024*1024 || header+4>buffer.byteLength) throw Error('Invalid room header');
  const entries=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,header)));
  const loose=[],files=[],maps=[];
  for(const {path,size,spans,loose:single} of entries) {
    const read=(at,length)=>{
      const match=spans.find(([start,end])=>at>=start && at+length<=end);
      if(!match) throw Error('Missing opening data in '+path+' at '+at);
      return new Uint8Array(buffer,4+header+match[2]+at-match[0],length);
    };
    if(single) loose.push(read(0,size));
    else if(path==='portal2/maps/sp_a1_intro1.bsp') maps.push({name:'sp_a1_intro1.bsp',size,read});
    else files.push({path,size,read});
  }
  if(maps.length!==1 || loose.length!==3+surfaceFiles.length+displayInputs.length || !files.length) throw Error('Incomplete opening data');
  return {maps,files,loose};
}

let keys=0,jumpPending=false,dx=0,dy=0,reset=false,quitting=false,started=false;
function walk(wasm,canvas,camera,expected) {
  return new Promise((resolve,reject)=>{
    let yaw=camera[3],pitch=camera[4],last=performance.now(),remaining=0,frames=0;
    function step(now) {
      if(quitting) return resolve();
      try {
        const dt=Math.min(.1,Math.max(0,(now-last)/1000));
        last=now;
        remaining+=dt*120;
        const ticks=Math.floor(remaining);
        remaining-=ticks;
        yaw+=dt*95*(!!(keys&128)-!!(keys&256))-dx*.16;
        pitch=Math.max(-85,Math.min(85,pitch+dt*75*(!!(keys&1024)-!!(keys&512))+dy*.16));
        dx=dy=0;
        if(reset) {yaw=camera[3];pitch=camera[4];}
        const count=wasm._walk_frame(ticks,keys|(jumpPending?32:0)|(reset?64:0),yaw,pitch,canvas.width,canvas.height);
        if(ticks || reset) jumpPending=false;
        reset=false;
        if(count!==expected) throw Error('Room render failed '+count);
        const error=wasm.GL.currentContext.GLctx.getError();
        if(error) throw Error('Room GL error '+error);
        const pose=JSON.parse(wasm.UTF8ToString(wasm._input_buffer()));
        self.postMessage({pose:{...pose,yaw,pitch,frames:++frames,triangles:count}});
        self.requestAnimationFrame(step);
      } catch(error) {reject(error);}
    }
    self.requestAnimationFrame(step);
  });
}

async function run(canvas) {
  const url=path=>new URL(path,import.meta.url).href;
  const [wasm,response]=await Promise.all([
    createModule({locateFile:url,print:()=>{}}),
    fetch(url('../room-data'),{headers:{'X-Lab-Client':'portal2'},cache:'no-store'})
  ]);
  if(!response.ok) throw Error('Opening data unavailable '+response.status);
  const {maps,files,loose:[base,update,font,...surfaces]}=unpackRoom(await response.arrayBuffer());
  const displayData=surfaces.splice(surfaceFiles.length);
  if(!files.some(f=>f.path.endsWith('.vcs'))) throw Error('Missing compiled room shaders');
  const {GL}=wasm;
  const handle=GL.createContext(canvas,{majorVersion:2,minorVersion:0,depth:true,stencil:true,alpha:false,
    antialias:false,enableExtensionsByDefault:true});
  if(!handle || !GL.makeContextCurrent(handle)) throw Error('WebGL 2 unavailable');
  try {
    await verify(wasm,base,update,maps,{files,entries:[]},font,surfaces,
      (camera,expected)=>walk(wasm,canvas,camera,expected),{nativeRoom:true,displayData});
  } finally {
    GL.makeContextCurrent(0);
    GL.deleteContext(handle);
  }
  self.postMessage({closed:true});
}

self.onmessage=({data})=>{
  if(data.canvas && !started) {
    started=true;
    run(data.canvas).catch(error=>self.postMessage({error:error.message,detail:String(error.stack)}));
  } else if(data.quit) quitting=true;
  else {
    if((data.keys&32) && !(keys&32)) jumpPending=true;
    keys=data.keys|0;
    dx+=data.dx||0;
    dy+=data.dy||0;
    reset||=!!data.reset;
  }
};
