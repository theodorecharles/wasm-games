// Browser and Node run exactly the same native module and byte comparisons.
import {names,surfaceFiles,displayInputs} from './runtime-modules.mjs';
import {mountFiles} from './mount-files.mjs';
async function sha256(bytes) {
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
}
// The native renderer owns a framebuffer, a VAO, and its own culling
// convention. Isolate the temporary room pass and restore driver state
// before handing control back to the engine.
function roomContext(gl) {
  const caps=[gl.BLEND,gl.CULL_FACE,gl.SCISSOR_TEST,gl.STENCIL_TEST,gl.DEPTH_TEST,gl.POLYGON_OFFSET_FILL];
  const enabled=caps.filter(cap=>gl.isEnabled(cap));
  const get=name=>gl.getParameter(name);
  const state={draw:get(gl.DRAW_FRAMEBUFFER_BINDING),read:get(gl.READ_FRAMEBUFFER_BINDING),
    program:get(gl.CURRENT_PROGRAM),vao:get(gl.VERTEX_ARRAY_BINDING),buffer:get(gl.ARRAY_BUFFER_BINDING),
    viewport:get(gl.VIEWPORT),color:get(gl.COLOR_CLEAR_VALUE),mask:get(gl.COLOR_WRITEMASK),
    depth:get(gl.DEPTH_FUNC),zmask:get(gl.DEPTH_WRITEMASK),range:get(gl.DEPTH_RANGE),
    clear:get(gl.DEPTH_CLEAR_VALUE),unit:get(gl.ACTIVE_TEXTURE)};
  const textures=[gl.TEXTURE0,gl.TEXTURE1].map(unit=>{
    gl.activeTexture(unit);
    const texture=get(gl.TEXTURE_BINDING_2D),sampler=get(gl.SAMPLER_BINDING);
    gl.bindSampler(unit-gl.TEXTURE0,null);
    return {unit,texture,sampler};
  });
  const vao=gl.createVertexArray();
  gl.bindVertexArray(vao);
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);
  for(const cap of caps) gl.disable(cap);
  gl.colorMask(true,true,true,true);
  gl.depthFunc(gl.LESS);
  gl.depthMask(true);
  gl.depthRange(0,1);
  gl.clearDepth(1);
  return ()=>{
    gl.bindVertexArray(state.vao);
    gl.deleteVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER,state.buffer);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER,state.draw);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,state.read);
    gl.useProgram(state.program);
    for(const {unit,texture,sampler} of textures) {
      gl.activeTexture(unit);
      gl.bindTexture(gl.TEXTURE_2D,texture);
      gl.bindSampler(unit-gl.TEXTURE0,sampler);
    }
    gl.activeTexture(state.unit);
    gl.viewport(...state.viewport);
    gl.clearColor(...state.color);
    gl.colorMask(...state.mask);
    gl.depthFunc(state.depth);
    gl.depthMask(state.zmask);
    gl.depthRange(...state.range);
    gl.clearDepth(state.clear);
    for(const cap of caps) gl.disable(cap);
    for(const cap of enabled) gl.enable(cap);
  };
}
async function inspectLevel(wasm,{name,size:total,read},render,display,nativeRoom) {
  if(!/^sp_[a-z0-9_]+\.bsp$/.test(name) || total<1036 || total>256*1024*1024)
    throw Error('Invalid level input');
  const bytes=read(0,1036);
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  const u=i=>view.getUint32(i,true);
  if(u(0)!==0x50534256 || u(4)!==21) throw Error('Unexpected map header');
  for(let i=8;i<1032;i+=16) if(u(i+4) && (u(i)<1036 || u(i)+u(i+4)>total)) throw Error('Map range outside '+name);
  if(u(20)!==0 || u(12)<2 || u(12)>=1024*1024) throw Error('Unexpected map entities');
  const expected=read(u(8),u(12));
  const file='/portal2/maps/'+name;
  const stats=mountFiles(wasm.FS,[{path:file.slice(1),size:total,read}]);
  try {
    const ptr=wasm._input_buffer();
    wasm.HEAPU8.set(new TextEncoder().encode('maps/'+name+'\0'),ptr);
    const entityText=new TextDecoder('latin1').decode(expected);
    const spawn=entityText.match(/\{[^{}]*"classname"\s*"info_player_start"[^{}]*\}/i)?.[0];
    const origin=spawn?.match(/"origin"\s*"([^"]+)"/)?.[1].trim().split(/\s+/).map(Number);
    if(origin?.length!==3 || !origin.every(Number.isFinite)) throw Error('Bad spawn in '+name);
    const status=wasm._inspect_collision(...origin);
    if(status<=0 || status!==u(12+16*29)) throw Error('VPhysics map load failed on '+name+' ('+status+')');
    const collision=JSON.parse(wasm.UTF8ToString(ptr));
    wasm.HEAPU8.set(new TextEncoder().encode('maps/'+name+'\0'),ptr);
    const n=wasm._inspect_level(0);
    const start=wasm._entity_buffer();
    if(n!==expected.length || !expected.every((b,i)=>wasm.HEAPU8[start+i]===b))
      throw Error('Map loader disagrees with BSP in '+name+' ('+n+' bytes)');
    const size=wasm._inspect_level(1);
    if(size<=0) throw Error('Server entity parser failed on '+name+' ('+size+')');
    const rows=new TextDecoder().decode(wasm.HEAPU8.slice(ptr,ptr+size)).trimEnd().split('\n');
    const expectedClasses=Array.from(entityText.matchAll(/^"classname"\s+"([^"]+)"/gm),m=>m[1]);
    if(rows.length!==expectedClasses.length || !rows.every((r,i)=>r.slice(1)===expectedClasses[i]))
      throw Error('Server class order disagrees with BSP in '+name+' ('+rows.length+' vs '+expectedClasses.length+')');
    let room;
    if(name==='sp_a1_intro1.bsp') {
      const angles=spawn.match(/"angles"\s*"([^"]+)"/)?.[1].trim().split(/\s+/).map(Number);
      if(angles?.length!==3 || !angles.every(Number.isFinite)) throw Error('Invalid spawn angles');
      const camera=[origin[0],origin[1],origin[2]+64,angles[1],angles[0]];
      let restore=render && !nativeRoom?roomContext(wasm.GL.currentContext.GLctx):null;
      try {
        const decoded=wasm._load_room(...camera.slice(0,3),nativeRoom?3:display?2:render?1:0);
        if(decoded<=0) throw Error('Room geometry or material load failed '+decoded);
        room=JSON.parse(wasm.UTF8ToString(ptr));
        if(room.texels!==decoded || room.triangles<=0 || !room.samples || room.materials<11 || room.props<1 || !room.brushes)
          throw Error('Unexpected opening room data '+JSON.stringify(room));
        if(!wasm._start_walk(...camera.slice(0,3))) throw Error('Opening collision setup failed');
        if(!wasm._check_walk()) throw Error('No opening collision hull');
        const walk=room.walk=JSON.parse(wasm.UTF8ToString(ptr));
        if(walk.idle!==120 || Math.abs(walk.floor-28)>1 || Math.abs(walk.clip-1790)>1 ||
            Math.abs(walk.bed-1768)>1 || Math.abs(walk.wall-1664)>1 || !walk.contacts || Math.abs(walk.jump-36)>1 || Math.abs(walk.top-55)>1 || !walk.landed)
          throw Error('Opening motion failed '+JSON.stringify(walk));
        if(render) await render(camera,nativeRoom?room.triangles:room.faces);
        if(display) {
          restore();
          restore=null;
          const gl=wasm.GL.currentContext.GLctx;
          const {width:w,height:h}=display;
          const [x,y,z,yaw,pitch]=camera;
          const pixels=new Uint8Array(w*h*4);
          display.views=[];
          for(const turn of [0,115,230,0,115,230]) {
            if(display.views.length===3) await new Promise(resolve=>setTimeout(resolve,80));
            const count=wasm._render_world(x,y,z,yaw+turn,pitch);
            if(count!==room.triangles) throw Error('Native world returned '+count);
            const previous=gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
            gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
            try {gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);}
            finally {gl.bindFramebuffer(gl.READ_FRAMEBUFFER,previous);}
            const error=gl.getError();
            if(error) throw Error('Native world GL error '+error);
            let missing=0,clipped=0;
            const colors=new Set();
            for(let i=0;i<pixels.length;i+=4) {
              const c=(pixels[i]<<16)|(pixels[i+1]<<8)|pixels[i+2];
              if(c===0x090d10) missing++;
              if(c===0x00ff00 || c===0xff00ff) clipped++;
              colors.add(c);
            }
            const stride=w*4,image=new Uint8ClampedArray(pixels.length);
            for(let i=0;i<h;i++) image.set(pixels.subarray(i*stride,(i+1)*stride),(h-i-1)*stride);
            display.views.push({turn,count,missing,clipped,colors:colors.size,image});
          }
        }
      } finally {wasm._release_room();restore?.();}
    }
    const missing=rows.filter(r=>r.startsWith('-')).map(r=>r.slice(1));
    return {name,collision,room,bytes:total,engineRead:stats.bytes,entities:n,records:rows.length,starts:rows.filter(r=>r==='+info_player_start').length,
      unregistered:missing.length,missing:[...new Set(missing)].sort()};
  } finally { wasm.FS.unlink(file); }
}

export function validReplay(data,levels) {
  if(!(data instanceof Uint8Array) || data.length<=1072 || data.length>16*1024*1024) return false;
  const header=new DataView(data.buffer,data.byteOffset,1072);
  const name=offset=>{
    const bytes=data.subarray(offset,offset+260);
    const end=bytes.indexOf(0);
    return end>0?new TextDecoder().decode(bytes.subarray(0,end)):'';
  };
  const level=name(536);
  return name(0)==='HL2DEMO' && header.getInt32(8,true)===4 && header.getInt32(12,true)===2001 &&
    name(796)==='portal2' && /^sp_a[1-4]_[a-z0-9_]+$/.test(level) &&
    levels.some(row=>row.name===level+'.bsp') && header.getInt32(1060,true)>0;
}

export async function verify(wasm,base,update,levels,archives,fontData,surfaces,render,{testDisplay=false,nativeRoom=false,displayData,hostTest=false,controls,lesson=false,door=false,ride=false,chamber=false,vault=false,measure,mode=0,replay,loadSlot,loadHash,autosave,getMap,trace=false}={}) {
  if(wasm._verify_bindings()!==1) throw Error('Script method dispatch failed');
  const count=wasm._verify_factories();
  if(count!==names.length) throw Error('Interface check failed '+count);
  const classes=wasm._check_classes();
  if(classes<=0) throw Error('Client/server class registration failed '+classes);
  for(const [mount,data] of [['portal2',base],['update',update]]) {
    const dir='/'+mount+'/scripts/vscripts/transitions';
    wasm.FS.mkdirTree(dir);
    wasm.FS.writeFile(dir+'/sp_transition_list.nut',data);
  }
  surfaceFiles.forEach((name,i)=>wasm.FS.writeFile('/portal2/scripts/'+name,surfaces[i]));
  if(render) {
    for(const [i,path] of displayInputs.entries()) {
      const data=displayData?.[i];
      if(!(data instanceof Uint8Array) || !data.length) throw Error('Missing '+path);
      wasm.FS.mkdirTree('/'+path.slice(0,path.lastIndexOf('/')));
      wasm.FS.writeFile('/'+path,data);
    }
    // The launcher and engine spell this installed file differently on Linux.
    wasm.FS.symlink('gameinfo.txt','/portal2/GameInfo.txt');
  }
  const stats=mountFiles(wasm.FS,archives.files);
  wasm.FS.mkdirTree('/userdata/cfg');
  wasm.FS.mkdirTree('/platform/resource/linux_fonts');
  wasm.FS.writeFile('/platform/resource/linux_fonts/DejaVuSans.ttf',fontData);
  // Color probes must never run on the visible preview canvas.
  if(((testDisplay || nativeRoom) && !render) || (testDisplay && nativeRoom)) throw Error('Invalid display setup');
  const mounted=wasm._mount_campaign(!render?0:testDisplay?2:1,(trace?1:0)|(lesson?2:0));
  if(mounted!==1) throw Error('Native subsystem startup failed '+mounted);
  const results=[];
  const maps=[];
  let glyphs,physics,display,trapped=false;
  try {
    if(hostTest) {
      const checkpoint=hostTest==='save' || hostTest==='restore' || hostTest==='restore-chamber';
      const expected=checkpoint && hostTest!=='restore-chamber'?'sp_a1_intro2.bsp':'sp_a1_intro1.bsp';
      if(!testDisplay || levels[0]?.name!==expected) throw Error('Unexpected host inputs');
      if(hostTest==='play' && (!Number.isInteger(mode) || mode<0 || mode>2 ||
          ![2,63].includes(levels.length) || levels[1].name!=='sp_a1_intro2.bsp')) throw Error('Missing opening maps');
      mountFiles(wasm.FS,levels.map(({name,size,read})=>({path:'portal2/maps/'+name,size,read})));
      wasm.FS.mkdirTree('/userdata/save');
      if(wasm._check_physics()!==93) throw Error('Host physics failed');
      if(wasm._start_host()!==1) throw Error('Game host startup failed');
      let frames=0;
      for(let i=0;i<12 && frames<3;i++) {
        await new Promise(resolve=>setTimeout(resolve,20));
        frames=wasm._host_frame();
        if(trace) console.warn('Browser host frame '+i+' advanced to '+frames);
        if(frames<0) throw Error('Game host stopped during frame '+i);
      }
      if(frames<3) throw Error('Game host did not advance');
      const host={frames};
      if(checkpoint) {
        const {saveGame,restoreGame}=await import('./game-saves.mjs');
        const {playerView}=await import('./game-controls.mjs');
        const {mixerPump}=await import('./game-audio.mjs');
        const load=hostTest!=='save';
        if(load) host.checkpoint=await restoreGame(wasm,'test');
        if(!wasm._start_intro(load?2:1)) throw Error('Map or save unavailable');
        let pump,turned=false;
        for(let i=0;i<1100;i++) {
          await new Promise(resolve=>setTimeout(resolve,16));
          host.frames=wasm._host_frame();
          if(host.frames<0) throw Error('Server stopped in save test');
          const tick=wasm._intro_tick();
          if(tick<0) continue;
          if(!pump) {
            pump=mixerPump(wasm,()=>{});
            host.firstTick=tick;
          }
          pump(performance.now());
          const elapsed=tick-host.firstTick;
          if(!load && elapsed>240 && !turned) {
            host.before=playerView(wasm);
            if(!wasm._game_input(0,750,0)) throw Error('Mouse input not accepted');
            turned=true;
          }
          if(elapsed<(load?50:315)) continue;
          host.view=playerView(wasm);
          host.lastTick=tick;
          console.warn('Checkpoint view '+JSON.stringify(host.view)+' at '+tick);
          if(!load) {
            try {host.checkpoint=await saveGame(wasm,'test');}
            catch(error) {
              for(const dir of ['/userdata','/userdata/SAVE','/userdata/save','/portal2/save']) {
                if(wasm.FS.analyzePath(dir).exists) console.warn(dir+' '+wasm.FS.readdir(dir).join(','));
              }
              throw error;
            }
          }
          break;
        }
        if(!host.view || !host.checkpoint) throw Error('Game did not reach a saveable state');
      } else if(hostTest==='play') {
        if(!controls) throw Error('Campaign needs an input port');
        const {mixerPump}=await import('./game-audio.mjs');
        const {inputPump,playerView}=await import('./game-controls.mjs');
        const {saveGame,restoreGame,checkpointClock}=await import('./game-saves.mjs');
        if(replay!==undefined) {
          // Only a local diagnostic worker supplies these offline-prepared bytes.
          if(!lesson || mode!==0 || !validReplay(replay,levels)) throw Error('Invalid solo replay');
          wasm.FS.writeFile('/userdata/browser_replay.dem',replay);
        }
        const clock=!replay && autosave===true && getMap ? checkpointClock() : null;
        const session={paused:false,quit:false,save:false};
        const input=inputPump(wasm,controls,session);
        const send=pcm=>self.postMessage({pcm},[pcm.buffer]);
        if(mode===2) {
          if(loadSlot==='test') throw Error('Invalid campaign save');
          await restoreGame(wasm,loadSlot??'solo',loadHash);
        }
        let pump,lastReport=0,loading=performance.now(),lastTick=0,elapsed=0,nextView=0;
        if(!wasm._start_intro(replay?3:mode)) throw Error('Map unavailable');
        while(!session.quit) {
          await new Promise(resolve=>setTimeout(resolve,session.paused?50:10));
          if(session.quit) break;
          if(session.save && !replay) {
            session.save=false;
            try {
              const stored=await saveGame(wasm,'solo');
              clock?.cancel();
              self.postMessage({saved:stored.saved});
            } catch(error) {
              if(error instanceof WebAssembly.RuntimeError) throw error;
              self.postMessage({saveError:error.message});
            }
          }
          if(session.paused) {pump=null;continue;}
          input();
          host.frames=wasm._host_frame();
          if(host.frames<0) throw Error('Game host stopped');
          const now=performance.now();
          const tick=wasm._intro_tick();
          if(replay && tick===-2) {
            self.postMessage({replayEnd:{lastTick,map:getMap?.(),frames:host.frames}});
            break;
          }
          if(tick<0) {
            if(!loading) loading=now;
            if(now-loading>60000) throw Error('Map unavailable. The active game did not finish the level change.');
            pump=null;
            continue;
          }
          loading=0;
          clock?.observe(getMap(),elapsed);
          if(host.firstTick===undefined) {
            host.firstTick=lastTick=tick;
            session.paused=true;
            self.postMessage({playing:true});
            continue;
          }
          if(!pump) pump=mixerPump(wasm,send,now);
          pump(now);
          elapsed+=Math.max(0,tick-lastTick);
          lastTick=tick;
          if(clock?.ready(elapsed)) {
            try {
              const stored=await saveGame(wasm,'auto');
              self.postMessage({autoSaved:stored.saved});
            } catch(error) {
              if(error instanceof WebAssembly.RuntimeError) throw error;
              if(!error.retrySave || !clock.defer(elapsed)) self.postMessage({autoError:error.message});
            }
          }
          if(lesson && elapsed>=nextView) {
            nextView=elapsed+6;
            const pose=playerView(wasm);
            if(pose) self.postMessage({view:{elapsed,tick,pose,frames:host.frames,ms:Math.round(now),heap:wasm.HEAPU8.length}});
          }
          if(now-lastReport>500) {
            lastReport=now;
            self.postMessage({tick,frames:host.frames});
          }
        }
        controls.close();
      } else if(hostTest==='intro') {
        const gl=wasm.GL.currentContext.GLctx;
        const captures=[0,60,180,300,420,540,660,780];
        const {inputPump,playerView}=await import('./game-controls.mjs');
        const input=controls?inputPump(wasm,controls):null;
        const moves=controls && !lesson?[[810,'up'],[1110,'down'],[1410,'walk'],[1440,'stop']]:[];
        if(vault) for(let tick=900;tick<=3600;tick+=120) captures.push(tick);
        else if(lesson) captures.push(1200,1440,1680,1920,2160,2400,2640,2880,3120,3360,3600,3840,4080,4320,4440,4560,4680,4920,5160,5400,5580);
        else if(controls) captures.push(875,1020,1170,1320,1440,1510);
        if(door) for(let tick=5700;tick<=(chamber?22200:ride?19800:10800);tick+=300) captures.push(tick);
        host.views=[];
        host.images=[];
        const {mixerPump}=await import('./game-audio.mjs');
        let firstTime=0,firstFrame=0,pump,lastSave=0;
        const saves=chamber?await import('./game-saves.mjs'):null;
        if(vault) {
          const {restoreGame}=await import('./game-saves.mjs');
          host.checkpoint=await restoreGame(wasm,'test');
        }
        if(!wasm._start_intro(vault?2:0)) throw Error('Map unavailable');
        for(let i=0;i<(ride?24000:door?13500:lesson?7100:controls?1900:950);i++) {
          await new Promise(resolve=>setTimeout(resolve,16));
          input?.();
          host.frames=wasm._host_frame();
          if(host.frames<0) throw Error('Engine stopped while loading the opening map');
          const tick=wasm._intro_tick();
          if(trace && !(i%30)) console.warn('Intro frame '+i+' host '+host.frames+' client tick '+tick);
          if(tick<0) continue;
          if(host.firstTick===undefined) {
            host.firstTick=tick;
            firstTime=performance.now();
            firstFrame=host.frames;
            self.postMessage({intro:'started'});
            pump=mixerPump(wasm,pcm=>self.postMessage({pcm},[pcm.buffer]));
          }
          pump(performance.now());
          if(trace && (i<25 || i%10===0)) console.warn('Intro client active at '+i+' tick '+tick+' heap '+wasm.HEAPU8.length);
          host.lastTick=tick;
          const elapsed=tick-host.firstTick;
          if(ride && !host.rideBenchmark && elapsed>=19800) {
            host.rideBenchmark={...measure(),elapsed,frames:host.frames-firstFrame,msPlaying:Math.round(performance.now()-firstTime)};
          }
          if(elapsed>=host.views.length*15) {
            const pose=playerView(wasm);
            if(pose) {
              host.views.push({elapsed,pose});
              if(chamber && !host.checkpoint && elapsed>=20400 && elapsed-lastSave>=180 &&
                 Math.abs(pose[0]+1232)<120 && Math.abs(pose[1]-4400)<120 && pose[2]<2820 && pose[2]>2660) {
                lastSave=elapsed;
                try {
                  host.checkpoint=await saves.saveGame(wasm,'test');
                  host.savedView=pose;
                  const {bytes}=await saves.readSave('test');
                  self.postMessage({backup:{checkpoint:host.checkpoint,savedView:pose,rideBenchmark:host.rideBenchmark,elapsed},bytes},[bytes.buffer]);
                  console.warn('Chamber saved at '+elapsed+' '+JSON.stringify(pose));
                } catch(error) {
                  if(error instanceof WebAssembly.RuntimeError) throw error;
                  host.lastSaveFailure=error.message;
                  console.warn('Chamber save unavailable '+error.message);
                }
              }
              if(lesson) self.postMessage({view:{elapsed,pose}});
              if(trace && elapsed%60<2) console.warn('Player at '+elapsed+' '+JSON.stringify(pose));
            }
          }
          if(moves.length && elapsed>=moves[0][0]) self.postMessage({move:moves.shift()[1]});
          if(tick-host.firstTick>=captures[host.images.length]) {
            const error=gl.getError();
            if(error) throw Error('Intro frame GL error '+error);
            const blob=await gl.canvas.convertToBlob({type:'image/png'});
            const pixels=new Uint8Array(await blob.arrayBuffer());
            let data='';
            for(let j=0;j<pixels.length;j+=8192) data+=String.fromCharCode(...pixels.subarray(j,j+8192));
            host.images.push({tick,png:btoa(data)});
            if(host.images.length===captures.length) break;
          }
        }
        if(host.images.length!==captures.length) throw Error('Opening campaign client did not advance');
        host.intervalMs=Math.round(performance.now()-firstTime);
        host.clientFrames=host.frames-firstFrame;
      }
      host.heapBytes=wasm.HEAPU8.byteLength;
      return {count,classes,host,archives:stats};
    }
    if(testDisplay) {
      const gl=wasm.GL.currentContext.GLctx;
      const w=gl.drawingBufferWidth,h=gl.drawingBufferHeight;
      display={width:w,height:h,swaps:[]};
      for(const [pass,color] of [[0,[0,255,0,255]],[1,[255,0,255,255]]]) {
        const result=wasm._present_frame(pass,w,h);
        if(result!==1) throw Error('Material frame '+pass+' failed '+result);
        const previous=gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
        const pixel=new Uint8Array(4);
        try {
          for(const [x,y] of [[1,1],[w-2,h-2],[w>>1,h>>1]]) {
            gl.readPixels(x,y,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
            if(!color.every((v,i)=>v===pixel[i])) throw Error('Unexpected swap '+pass+' at '+x+','+y+': '+pixel);
          }
        } finally {gl.bindFramebuffer(gl.READ_FRAMEBUFFER,previous);}
        const error=gl.getError();
        if(error) throw Error('Material frame GL error '+error);
        display.swaps.push(Array.from(pixel));
      }
      const wall=wasm._present_frame(2,w,h);
      if(wall!==1) throw Error('Native wall frame failed '+wall);
      const previous=gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
      try {
        const pixels=new Uint8Array(w*h*4);
        gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
        let matched=0,bright=0;
        const colors=new Set();
        for(let i=0;i<pixels.length;i+=4) {
          const r=pixels[i],g=pixels[i+1],b=pixels[i+2];
          // In HDR, the dark trim can fall below the panel brightness.
          // Detect missing samples, the magenta clear and clipped channels independently.
          if(Math.min(r,g,b)>0 && Math.max(r,g,b)<255 && pixels[i+3]===255) matched++;
          if(r>40 && g>40 && b>20) bright++;
          colors.add((r<<16)|(g<<8)|b);
        }
        if(matched!==w*h || bright<w*h*.80 || colors.size<256)
          throw Error('Wall coverage '+matched+' lit '+bright+' colors '+colors.size);
        display.wall=matched;
        display.pixels=new Uint8ClampedArray(pixels.length);
        const stride=w*4;
        for(let row=0;row<h;row++) display.pixels.set(pixels.subarray(row*stride,(row+1)*stride),(h-row-1)*stride);
      } finally {gl.bindFramebuffer(gl.READ_FRAMEBUFFER,previous);}
    }
    const materials=wasm._check_physics();
    if(materials!==93) throw Error('VPhysics check failed '+materials);
    physics={materials,...JSON.parse(wasm.UTF8ToString(wasm._input_buffer()))};
    const advance=wasm._check_font();
    if(advance<1 || advance>384) throw Error('Menu font failed '+advance);
    const start=wasm._input_buffer();
    const alpha=wasm.HEAPU8.slice(start,start+384*64);
    const coverage=alpha.filter(value=>value>0).length;
    if(coverage<80 || coverage>advance*64*0.9) throw Error('Empty or solid font bitmap');
    glyphs={advance,coverage,sha256:await sha256(alpha),alpha};
    // Record startup before the bulk checksum sweep can warm any caches.
    wasm.FS.mkdirTree('/portal2/maps');
    for(const level of levels) {
      archives.record?.(level.name==='sp_a1_intro1.bsp');
      maps.push(await inspectLevel(wasm,level,render,display,nativeRoom));
      archives.record?.(false);
    }
    const encoder=new TextEncoder();
    archives.record?.(false);
    for(const row of archives.entries) {
      const bytes=encoder.encode(row.path+'\0');
      if(bytes.length>256 || /(^\/|\.\.|\\|\0)/.test(row.path)) throw Error('Invalid packed path');
      wasm.HEAPU8.set(bytes,wasm._input_buffer());
      const status=wasm._check_archive(row.size,row.crc);
      if(status!==1) throw Error('Archive check '+status+' on '+row.file+' / '+row.path);
    }
    if(maps.length===63) {
      const sum=field=>maps.reduce((total,m)=>total+m.collision[field],0);
      physics.totals=Object.fromEntries(['models','shapes','solids','fluids','world','hit'].map(k=>[k,sum(k)]));
      if(sum('models')!==7494 || sum('shapes')!==7693 || sum('world')!==262 ||
          sum('solids')!==7664 || sum('fluids')!==29) throw Error('Unexpected campaign collision totals');
      const shaft=maps.find(m=>m.name==='sp_a3_00.bsp')?.collision;
      if(sum('hit')!==63 || !shaft || Math.abs(shaft.floor+12288)>.1)
        throw Error('Static floor probes changed');
    }
    for(const [remove,expected] of [[0,update],[1,base]]) {
      const n=wasm._read_campaign(remove);
      const start=wasm._input_buffer();
      if(n!==expected.length) throw Error('Search path '+remove+' read '+n+' bytes, expected '+expected.length);
      const bytes=wasm.HEAPU8.slice(start,start+n);
      if(!expected.every((byte,i)=>bytes[i]===byte)) throw Error('Content differs on search path '+remove);
      const length=wasm._run_campaign(n);
      if(length<=0) throw Error('VScript startup failed '+length);
      const text=new TextDecoder();
      const maps=text.decode(wasm.HEAPU8.slice(start,start+length)).trim().split('\n');
      const list=text.decode(bytes).match(/^MapPlayOrder\s*<-\s*\[([\s\S]+?)^\]/m)?.[1]??'';
      const expectedMaps=Array.from(list.matchAll(/^\s*"(sp_\w+)"/gm),m=>m[1]);
      if(maps.length!==62 || maps[0]!=='sp_a1_intro1' || maps.at(-1)!=='sp_a4_finale4' ||
          maps.join('\n')!==expectedMaps.join('\n')) throw Error('VScript returned a different map order');
      results.push({mount:remove?'portal2':'update',bytes:n,maps:maps.length,
        sha256:await sha256(bytes)});
    }
  } catch(error) {
    trapped=error instanceof WebAssembly.RuntimeError;
    console.warn('Game verification error',String(error.stack||error).slice(0,2200));
    if(hostTest) trapped=true;
    throw error;
  } finally {
    // Do not enter the engine again after a WASM trap. The caller tears
    // down this worker and its entire instance on a failed check.
    if(!trapped) {
      const removed=wasm._unmount_campaign();
      if(removed!==4) throw Error('Archive unmount count '+removed);
      if(wasm.FS.streams.some(s=>s?.path?.endsWith('.vpk'))) throw Error('Archive file left open');
    }
  }
  if(results[0].sha256===results[1].sha256) throw Error('Identical fixtures cannot prove override order');
  return {count,classes,results,maps,glyphs,physics,display,archives:{...stats,entries:archives.entries.length}};
}
