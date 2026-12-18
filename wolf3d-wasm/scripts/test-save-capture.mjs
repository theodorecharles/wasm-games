#!/usr/bin/env node
// Real adapter and shell policy. The DOM, main, native transitions, clock,
// activation flag, database latency and lock completion are synthetic.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';
const web=process.env.WOLF4SDL_TEST_SITE || fileURLToPath(new URL('../web/',import.meta.url));
const framework=process.env.WASM_FRAMEWORK_DIR || fileURLToPath(new URL('../../../wasm-game-framework/',import.meta.url));
const read=file=>fs.readFileSync(file,'utf8');
const adapter=new vm.Script(read(process.env.WOLF4SDL_ADAPTER_FILE||path.join(web,'game-adapter.js')));
const config=JSON.parse(read(path.join(web,'wasm-game.json')));
const media=JSON.parse(read(path.join(web,'wasm-game-data.json')));
const core=new vm.Script(read(path.join(framework,'dist/wasm-game-framework.js')));
function node(){
  const listeners=new Map();
  return {hidden:false,isConnected:true,dataset:{},style:{setProperty(){}},classList:{add(){},remove(){}},
    setAttribute(){},focus(){},appendChild(){},
    addEventListener(type,f){if(!listeners.has(type))listeners.set(type,[]);listeners.get(type).push(f);},
    removeEventListener(type,f){listeners.set(type,(listeners.get(type)||[]).filter(cb=>cb!==f));},
    dispatch(type,e={}){e.type=type;for(const f of listeners.get(type)||[])f(e);}
  };
}
async function exercise(variant,delay,name,expect) {
  let now=10,native=4,poll,focused=true,resolveSave;
  const canvas=node(),runtime=node(),requests=[];
  const active={isActive:true};
  const doc=Object.assign(node(),{
    documentElement:node(),body:node(),activeElement:canvas,visibilityState:'visible',pointerLockElement:null,
    querySelector(){return null;},querySelectorAll(){return [];},createElement:node,hasFocus:()=>focused,
    exitPointerLock(){doc.pointerLockElement=null;doc.dispatch('pointerlockchange');}
  });
  canvas.ownerDocument=doc;
  canvas.getBoundingClientRect=()=>({left:0,top:0,width:960,height:720});
  canvas.requestPointerLock=()=>{
    if(name==='denied')throw new Error('denied');
    doc.pointerLockElement=canvas;
    doc.dispatch('pointerlockchange');
  };
  const env=Object.assign(node(),{
    document:doc,innerWidth:960,innerHeight:720,navigator:{userActivation:active},URL,URLSearchParams,
    location:{search:''},performance:{now:()=>now},fetch:async()=>({ok:true,json:()=>media}),
    CustomEvent:class {constructor(type,opts){this.type=type;this.detail=opts?.detail;}},
    dispatchEvent(){},requestAnimationFrame:()=>1,cancelAnimationFrame(){},
    clearInterval(){},setInterval(fn){poll=fn;return 1;}
  });
  env.window=env;
  vm.createContext(env);
  core.runInContext(env);
  adapter.runInContext(env);
  const engine={
    callMain(){},FS:{analyzePath(){return {exists:false};},rename(){},utime(){},unlink(){}},
    _WolfWasm_BrowserRuntimeState:()=>native,_WolfWasm_BrowserCaptureIntent:()=>native===5,
    _WolfWasm_BrowserControllerFrame(){},_WolfWasm_BrowserControllerKey(){},_WolfWasm_BrowserContinue:()=>0,
    _WolfWasm_BrowserFrameRate:n=>n,_WolfWasm_BrowserPresentedFrames:()=>1,
    _WolfWasm_BrowserMenuPointer(x,y,button,down){if(button===0 && !down && name==='click')native=5;}
  };
  doc.head={appendChild(script){Object.assign(env.Module,engine);script.onload();env.Module.onRuntimeInitialized();}};
  const game=env.WasmGameAdapter;
  const shell=env.WasmGameFramework.configure({
    canvas,runtime,launcher:node(),card:node(),loading:node(),pointerLock:true,desktopNotice:false,
    menuCursor:'browser',engineState:'menu',readEngineState:()=>game.readEngineState(),
    readCaptureIntent:()=>game.readCaptureIntent(),
    shouldCapture:event=>{requests.push(event);return true;},
    onPointerButton:(d,e)=>game.pointerButton(d,e),onInputCaptureChange:c=>game.inputCaptureChanged(c)
  });
  const root='/persistent/wolf4sdl/'+variant;
  const mount={root,markDirty(){},save:()=>new Promise(resolve=>{resolveSave=resolve;})};
  const ctx={
    config,variant,shell,elements:{canvas,runtime},preferences:{values:()=>({qualityProfile:'classic',targetFps:70})},
    framework:{...env.WasmGameFramework,publicUrl:x=>x,requireCapabilities:()=>({supported:true}),
      createOwnerDataSet:x=>x,mountOwnerFiles:async()=>{}},
    dataClient:{load:async()=>({entries:[]})},persistence:{root,attach:async()=>mount},
    log(){},setLoading(){},showRuntime(s){runtime.hidden=false;shell.setEngineState(s);},
    setEngineState:(s,opts)=>shell.setEngineState(s,opts)
  };
  await game.init(ctx); await game.start(ctx);
  assert.equal(shell.engineState(),'paused');
  const key=(code,opts={})=>{
    const event={isTrusted:true,key:code,target:canvas,...opts};
    env.dispatch('keydown',event);doc.dispatch('keydown',event);
    return event;
  };
  let gesture;
  if(name==='click'){
    for(const type of ['pointerdown','pointerup']){
      gesture={pointerId:1,clientX:420,clientY:440,button:0,isTrusted:true,target:canvas};
      env.dispatch(type,gesture);canvas.dispatch(type,gesture);
    }
  }else{
    const opts={
      untrusted:{isTrusted:false},repeat:{repeat:true},ctrl:{ctrlKey:true},alt:{altKey:true},
      meta:{metaKey:true},shift:{shiftKey:true},composing:{isComposing:true},editor:{target:node()},
      prevented:{defaultPrevented:true}
    };
    if(name==='inactive')active.isActive=false;
    gesture=key(name==='escape'?'Escape':'Enter',opts[name]);
    active.isActive=true;
    env.dispatch('keyup',{key:'Enter',isTrusted:true,target:canvas});
    if(name!=='no-commit'){
      const extension=variant==='spear'?'sod':'wl6';
      const suffix=name==='config'?'config.'+extension:name==='wrong-variant'?'savegam0.'+(variant==='spear'?'wl6':'sod'):'savegam0.'+extension;
      const slot=root+'/'+suffix;
      assert.equal(env.Module.wolfCommit(slot+'.pending',slot),0);
      assert.equal(requests.length,0,'no early capture during the operation');
      if(name==='blur')env.dispatch('blur');
      if(name==='hidden')doc.dispatch('visibilitychange');
      if(name==='pointer')env.dispatch('pointerdown',{isTrusted:true,target:canvas});
      if(name==='focus-away-back'){
        doc.activeElement=node();doc.dispatch('focusin');
        doc.activeElement=canvas;doc.dispatch('focusin');
      }
      if(name==='runtime-hidden-then-restored'){
        runtime.hidden=true;poll();runtime.hidden=false;
      }
      if(name==='activation-cycled'){
        active.isActive=false;poll();active.isActive=true;
      }
      if(name==='moved')key('ArrowDown');
      if(name==='gamepad')game.controllerFrame({actions:{forward:1},deltaMs:16});
      if(name==='subpanel'){native=3;poll();native=4;poll();}
      if(name==='early-return'){native=2;game.readEngineState();native=4;}
      now+=delay-100;poll();
      assert.equal(requests.length,0,'no capture while paused');
      resolveSave(name!=='failed');
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(env.Module.wolfCommitResult,name==='failed'?-1:1);
      assert.equal(requests.length,0,'storage completion alone cannot capture');
      // Shell and pointer callbacks may see a native transition entirely
      // between two 100 ms state polls.
      if(name.startsWith('brief-')){
        native=Number(name.slice(6));
        assert.equal(game.readEngineState(),['loading','menu','gameplay','debrief','paused','loading',
          'loading','crashed','paused','debrief'][native]);
        native=4;
      }
      if(name==='intent-only'){native=5;assert.equal(game.readCaptureIntent(),true);native=4;}
      if(name==='reentered-panel'){
        native=2;game.readEngineState();native=4;game.readEngineState();
      }
      if(name==='restart')await game.start(ctx);
      if(name==='direct-read'){native=2;assert.equal(game.readEngineState(),'gameplay');}
      if(name==='same-panel')assert.equal(game.readEngineState(),'paused');
    }
    if(name==='expired')active.isActive=false;
    if(name==='lost-focus')focused=false;
    if(name==='foreign')doc.pointerLockElement=node();
    if(name==='editor-focus')doc.activeElement=node();
    if(name==='disconnected')canvas.isConnected=false;
    if(name==='lost-after')env.dispatch('blur');
  }
  now=10+delay;
  native=2;poll();poll();
  assert.equal(requests.length,expect,variant+' '+name+' '+delay+' ms');
  if(expect)assert.equal(requests[0],gesture,'the same trusted gesture must reach the shell');
  if(expect && name==='denied')assert.equal(doc.documentElement.dataset.shellCaptureStatus,'denied');
  native=4;poll();native=2;poll();
  assert.equal(requests.length,expect,'no second use of a trusted key');
  shell.destroy();
}
const control=process.argv.includes('--baseline');
for(const variant of ['wolf3d','spear']){
  let cases=0;
  for(const ms of [100,499,500,501,1000,1500,3500,4000,4001,9000]){
    await exercise(variant,ms,'save',Number(ms<=(control?500:4000)));
    cases++;
  }
  for(const name of ['untrusted','repeat','ctrl','alt','meta','shift','composing','editor','prevented',
    'inactive','escape','no-commit','config','wrong-variant','blur','hidden','pointer','moved','gamepad',
    'subpanel','failed','expired','lost-focus','foreign','editor-focus','disconnected','lost-after',
    'focus-away-back','runtime-hidden-then-restored','activation-cycled','brief-5','brief-6','brief-0',
    'brief-1','brief-3','brief-7','brief-8','brief-9','intent-only','early-return','restart','reentered-panel']){
    await exercise(variant,1500,name,0);cases++;
  }
  for(const name of ['same-panel','direct-read']){
    await exercise(variant,1500,name,control?0:1);cases++;
  }
  await exercise(variant,1500,'denied',control?0:1);
  await exercise(variant,1500,'click',1);
  console.log(variant,cases+2,'cases passed. Enter through',control?500:4000,'ms, pointer return, expiry, cancellation and one-shot dispatch.');
}
