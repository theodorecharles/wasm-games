// Nothing in this worker accepts remote URLs or absolute host paths.
import createModule from './factories.mjs';
import {displayInputs,surfaceFiles,gameInputPattern,introScripts,laterScripts,secondMapScript,soundCache} from './runtime-modules.mjs';
import {verify} from './factory-run.mjs';
import {mountFiles,windowReader} from './mount-files.mjs';
function traceGL(gl) {
  // Keep the native caller's error checks in place, while identifying the
  // first offending WebGL command during an opt-in diagnostic run.
  const read=gl.getError.bind(gl);
  const errors=new Set(),seen=new Set(),textures=new WeakMap();
  for(const [name,d] of Object.entries(Object.getOwnPropertyDescriptors(Object.getPrototypeOf(gl)))) {
    if(name==='constructor' || name==='getError' || typeof d.value!=='function') continue;
    gl[name]=function(...args) {
      if(['clearColor','clear','blitFramebuffer'].includes(name))
        console.warn('Frame '+name+' '+args.join(',')+' target '+(gl.getParameter(gl.DRAW_FRAMEBUFFER_BINDING)?.name||0));
      if(name==='texImage2D' && args[0]===gl.TEXTURE_2D && !args[1]) {
        const texture=gl.getParameter(gl.TEXTURE_BINDING_2D);
        if(texture) textures.set(texture,args.slice(2,5));
      }
      const result=d.value.apply(gl,args);
      const error=read();
      if(error) {
        errors.add(error);
        const key=name+' '+error;
        if(seen.size<15 && !seen.has(key)) {
          seen.add(key);
          if(error===gl.INVALID_FRAMEBUFFER_OPERATION) {
            console.warn('FBO status 0x'+gl.checkFramebufferStatus(gl.DRAW_FRAMEBUFFER).toString(16));
            for(const point of [gl.COLOR_ATTACHMENT0,gl.DEPTH_ATTACHMENT,gl.STENCIL_ATTACHMENT]) {
              const item=gl.getFramebufferAttachmentParameter(gl.DRAW_FRAMEBUFFER,point,gl.FRAMEBUFFER_ATTACHMENT_OBJECT_NAME);
              console.warn('FBO '+point+' attachment '+item?.name+' info '+JSON.stringify(textures.get(item)));
            }
          }
          const values=args.map(x=>typeof x==='number'?x:typeof x).slice(0,10);
          console.warn('WebGL command '+key+' '+values.join(','));
          for(const line of new Error().stack.split('\n').filter(s=>s.includes('.wasm.')).slice(0,5))
            console.warn(line.trim().split(' (wasm://')[0]);
        }
      }
      return result;
    };
  }
  gl.getError=()=>{
    for(const code of errors) {errors.delete(code);return code;}
    return read();
  };
}

async function checkRendering(wasm,trace,run,canvas=new OffscreenCanvas(640,360)) {
  if(![360,540,720,1080].includes(canvas.height) || canvas.width*9!==canvas.height*16)
    throw Error('Unexpected game canvas size');
  const {GL}=wasm;
  const handle=GL.createContext(canvas,{majorVersion:2,minorVersion:0,stencil:true,alpha:false,antialias:false,
    enableExtensionsByDefault:true});
  if(!handle) throw Error('WebGL 2 context creation failed');
  let trapped=false;
  try {
    if(!GL.makeContextCurrent(handle)) throw Error('WebGL 2 context unavailable');
    if(trace) traceGL(canvas.getContext('webgl2'));
    const version=canvas.getContext('webgl2').getParameter(0x1F02);
    const views=[];
    const result=await run((camera,faces)=>{
      const width=640,height=360,stride=width*4;
      const [x,y,z,yaw,pitch]=camera;
      for(const turn of [0,115,230]) {
        const count=wasm._draw_room(x,y,z,yaw+turn,pitch,width,height,1);
        if(count!==faces) throw Error('Room draw failed '+count);
        const pixels=new Uint8ClampedArray(stride*height);
        const offset=wasm._input_buffer();
        for(let i=0;i<height;i++) {
          const row=offset+stride*i;
          pixels.set(wasm.HEAPU8.subarray(row,row+stride),(height-i-1)*stride);
        }
        let missing=0;
        for(let i=0;i<pixels.length;i+=4)
          if(pixels[i]===5 && pixels[i+1]===5 && pixels[i+2]===5) missing++;
        if(missing>width*height*.01) throw Error('Uncovered room pixels '+missing+' at '+turn);
        views.push({width,height,yaw:yaw+turn,pixels,missing});
      }
    });
    if(result.host) return {result,rendering:{version}};
    const status=wasm._check_rendering();
    if(status!==1) throw Error('ToGLES draw failed '+status);
    const start=wasm._input_buffer();
    const data=wasm.HEAPU8.slice(start,start+128*128*4);
    let coverage=0;
    for(let i=0;i<data.length;i+=4) {
      const r=data[i],g=data[i+1],b=data[i+2];
      const triangle=r===0 && g===255 && Math.abs(b-128)<=1;
      const clear=Math.abs(r-64)<=1 && g===0 && Math.abs(b-191)<=1;
      if(data[i+3]!==255 || (!triangle && !clear)) throw Error('Unexpected GL pixel at '+i/4);
      if(triangle) coverage++;
    }
    if(data[1]!==0 || data[(64*128+64)*4+1]!==255 || coverage!==4608)
      throw Error('Incorrect rasterization, coverage '+coverage);
    const pixels=new Uint8ClampedArray(data.length);
    for(let y=0;y<128;y++) pixels.set(data.subarray(y*512,(y+1)*512),(127-y)*512);
    return {result,rendering:{version,coverage,pixels,views}};
  } catch(error) {
    // GL.deleteContext frees WASM memory. Never re-enter a trapped
    // instance, as another fault in free would hide the original stack.
    trapped=true;
    throw error;
  } finally {
    if(!trapped) {
      GL.makeContextCurrent(0);
      GL.deleteContext(handle);
    }
  }
}

self.onmessage=async({data:{paths,entries,inputs,trace,shaders,gamePaths,hostTest,introCanvas,controls,lesson,door,ride,chamber,vault,mode,replay,loadSlot,loadHash,autosave}})=>{
  let activeMap;
  const messages=[];
  const started=performance.now();
  if(trace || lesson) Error.stackTraceLimit=48;
  try {
    const [base,update,font,...rest]=inputs;
    const surfaces=rest.splice(0,surfaceFiles.length);
    if(!surfaceFiles.every((name,i)=>surfaces[i]?.name===name)) throw Error('Missing surface data');
    const displayData=rest.splice(0,displayInputs.length).map((file,i)=>{
      if(file.name!==displayInputs[i].split('/').at(-1)) throw Error('Missing '+displayInputs[i]);
      return file;
    });
    const gameFiles=rest.splice(0,gamePaths.length);
    const shaderFiles=rest.splice(0,shaders.length);
    const archives=rest.slice(0,paths.length),maps=rest.slice(paths.length);
    if(!maps.length || maps.length>63) throw Error('Missing owner files');
    const reader=new FileReaderSync();
    const bytes=file=>new Uint8Array(reader.readAsArrayBuffer(file));
    // Measure actual local I/O in finite browser checks only. Identical file
    // names can occur in several packs. Keep only aggregate counts and keys.
    const usage=new Map(),ranges=new Set();
    const profile=hostTest==='intro'?(file,start,length,ms)=>{
      let row=usage.get(file);
      if(!row) {
        const path=paths[archives.indexOf(file)] || file.name;
        row={path,reads:0,bytes:0,repeatBytes:0,ms:0};
        usage.set(file,row);
      }
      const key=row.path+'/'+start+'/'+length;
      if(ranges.has(key)) row.repeatBytes+=length;
      else if(ranges.size<65536) ranges.add(key);
      row.reads++;
      row.bytes+=length;
      row.ms+=ms;
    }:null;
    const cache=hostTest?windowReader(bytes,65536,256,{observe:profile}):null;
    const read=cache?.read || ((file,at,n)=>bytes(file.slice(at,at+n)));
    let capture=!hostTest;
    const spans=paths.map(()=>[]);
    const files=paths.map((path,i)=>{
      const file=archives[i];
      if(file.name!==path.split('/').at(-1)) throw Error('Archive order changed');
      return {path,size:file.size,read:(at,length)=>{
        if(capture && length>0) spans[i].push([at,at+length]);
        return read(file,at,length);
      }};
    });
    const wasm=await createModule({print:line=>{
      if(/WebGL program \d+ link failure|GLSL translation error|shader compile log: ERROR/.test(line))
        console.warn(line.slice(0,600));
      if(trace && /GLSL translation error/.test(line) && !messages.some(s=>s.includes('GLSL translation error'))) {
        for(const l of new Error().stack.split('\n').slice(0,30)) console.warn(l.trim().slice(0,156));
      }
      if(hostTest==='play') {
        if(lesson && /^(?:\[source-present\]|Campaign replay|Playing demo|ERROR: demo)/.test(line))
          console.warn(line.slice(0,192));
        if(/^Campaign active map sp_[a-z0-9_]+$/.test(line)) {
          activeMap=line.split(' ').at(-1);
          self.postMessage({map:activeMap});
        }
        if(lesson && line.startsWith('Campaign audio ')) self.postMessage({sound:line.slice(15,215)});
        if(lesson && /^Selected [0-9]+x[0-9]+ mode$/.test(line)) self.postMessage({resolution:line.split(' ')[1]});
      }
      if(lesson && line.startsWith('Campaign scene ')) self.postMessage({scene:line});
      if(hostTest!=='play' || messages.length<512) messages.push(line);
      if(trace && messages.length<700) console.warn(line.slice(0,145));
    },
      locateFile:path=>new URL(path,import.meta.url).href});
    for(const [i,path] of gamePaths.entries()) {
      const file=gameFiles[i];
      if((path!==soundCache && path!==secondMapScript && !gameInputPattern.test(path) && !introScripts.includes(path) &&
          !(hostTest==='play' && laterScripts.includes(path))) ||
         file.name!==path.split('/').at(-1) || file.size>4194304)
        throw Error('Unexpected game input');
      const name=path===soundCache?'/'+path:'/portal2/'+path;
      wasm.FS.mkdirTree(name.slice(0,name.lastIndexOf('/')));
      wasm.FS.writeFile(name,bytes(file));
    }
    const shaderReads=new Map();
    const shaderStats=mountFiles(wasm.FS,shaderFiles.map((file,i)=>{
      const path=shaders[i];
      if(!/^platform\/shaders\/(fxc|psh|vsh)\/[a-z0-9_]+\.vcs$/.test(path) ||
         path.split('/').at(-1)!==file.name) throw Error('Unexpected shader input');
      return {path,size:file.size,read:(at,n)=>{
        if(!shaderReads.has(path)) shaderReads.set(path,[]);
        if(!hostTest && n>0) shaderReads.get(path).push([at,at+n]);
        return read(file,at,n);
      }};
    }));
    const levels=maps.map(file=>({name:file.name,size:file.size,read:(at,n)=>read(file,at,n)}));
    const {result,rendering}=await checkRendering(wasm,trace && hostTest!=='intro',render=>
      verify(wasm,bytes(base),bytes(update),levels,{files,entries,record:value=>{capture=value;}},bytes(font),surfaces.map(bytes),render,{testDisplay:true,hostTest,controls,lesson,door,ride,chamber,vault,mode,replay,loadSlot,loadHash,autosave,getMap:()=>activeMap,trace,measure:()=>({...cache.stats,ms:Math.round([...usage.values()].reduce((s,r)=>s+r.ms,0))}),displayData:displayData.map(bytes)}),introCanvas);
    if(result.host) {
      result.host.localReads=cache.stats;
      if(profile) {
        const rows=[...usage.values()];
        result.host.localReadMs=Math.round(rows.reduce((s,r)=>s+r.ms,0));
        result.host.repeatBytes=rows.reduce((s,r)=>s+r.repeatBytes,0);
        result.host.busiestFiles=rows.sort((a,b)=>b.bytes-a.bytes).slice(0,12)
          .map(r=>({...r,ms:Math.round(r.ms)}));
      }
      result.host.workerMs=Math.round(performance.now()-started);
      result.host.vpkReads=result.archives.reads;
      result.host.shaderReads=shaderStats.reads;
    }
    rendering.shaders={...shaderStats,used:[...shaderReads.keys()]};
    self.postMessage({result:{...result,rendering,messages,spans,shaderSpans:[...shaderReads]}});
  } catch(error) {self.postMessage({error:[...messages.slice(-5),String(error.stack||error.message||error),String(error.status??'')].join('\n')});}
};
