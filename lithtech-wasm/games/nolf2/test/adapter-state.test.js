const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {pathToFileURL} = require('node:url');

(async () => {
  const web = path.resolve(__dirname, '../web');
  const manifest = JSON.parse(fs.readFileSync(path.join(web,'wasm-game.json')));
  const source = fs.readFileSync(path.join(web,path.basename(manifest.adapter)), 'utf8');
  const archives = JSON.parse(fs.readFileSync(path.join(web,'wasm-game-data.json'))).files;
  const files = archives.map(policy => ({key:policy.key,name:policy.name.toLowerCase(),sizes:[policy.size],valid:true}));
  const nodes = new Map();
  const roots = [], states = [], clicks = [], qualities = [], rates = [];
  let intent = false, ready = false, halts = 0, launches = 0, reloads = 0;
  let resets = 0, discards = 0, saves = 0;
  let finishSave;
  let state = 7;
  let pauseCount = 0;
  let stop = 0;
  let nextFrame;
  let blur;
  let status;
  const controller = [];
  const menu = [];
  const engine = {
    HEAPU8:new Uint8Array(16), IDBFS:{}, callMain(){return 0;},
    _nolf2_browser_capture_intent(){return state===1 || intent;},
    _nolf2_browser_quality(index){qualities.push(index);return ready;},
    _nolf2_browser_fps(value){rates.push(value);},
    _nolf2_browser_halt(){halts++;},
    _nolf2_browser_menu_click(...args){clicks.push(args);intent=!args[0];},
    _nolf2_browser_controller(...inputs){controller.push(inputs);},
    _nolf2_browser_controller_reset(){resets++;},
    _nolf2_browser_menu_keys(keys){menu.push(keys);},
    _nolf2_browser_stop_code(){return stop;},
    _nolf2_browser_state:()=>state, _nolf2_browser_pause:()=>{pauseCount++;},
    FS:{
      mkdirTree(){},createDataFile(root,name){nodes.set(root+'/'+name,{stream_ops:{}});},
      lookupPath(path){return {node:nodes.get(path)};},writeFile(){},mount(){},
      analyzePath(){return {exists:false};},symlink(){},syncfs(populate,cb){assert.equal(populate,true);cb(null);}
    }
  };
  const streamResponse = 'bytes 0-3/4';
  class RangeRequest {
    open(method,url,async){assert.equal(method,'GET');assert.equal(async,false);assert.equal(url.pathname,'/game-data/files/engine');}
    setRequestHeader(name,value){assert.equal(name,'Range');assert.equal(value,'bytes=0-3');}
    overrideMimeType(){} send(){this.status=206;this.responseText='\x00\x7f\uF780\uF7ff';}
    getResponseHeader(){return streamResponse;}
  }
  const env = {
    window:{addEventListener(name,callback){if (name === 'blur') blur=callback;}},
    URL, Uint8Array,location:{href:'http://localhost/',reload(){reloads++;}}, XMLHttpRequest:RangeRequest,
    WasmGameFramework:{publicUrl:p=>p==='/lith-browser.mjs' ? pathToFileURL(path.join(__dirname,'../../../shared/lith-browser.mjs')).href : p},createNolf2Engine:async()=>engine,requestAnimationFrame(cb){nextFrame=cb;},
    fetch:async()=>({ok:true,arrayBuffer:async()=>new ArrayBuffer(8)})
  };
  vm.runInNewContext(source,env,{importModuleDynamically:vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER});
  const adapter = env.WasmGameAdapter;
  const aspect=[];
  assert.equal(manifest.defaultProfile,'fullhd');
  const ctx = {shell:{setDisplayMode(mode){aspect.push(mode);}},dataClient:{status:async()=>({ready:true,files})},showLoading(){},showRuntime(){},
    setLoading(){},setEngineState(state,options){states.push({state,message:options?.message});},
    preferences:{values:()=>({qualityProfile:'medium',targetFps:30})},
    persistence:{
      async attach(local,{root,intervalMs}){assert.equal(intervalMs,0);roots.push(root);return {};},
      save(){saves++; return new Promise((resolve,reject)=>{finishSave={resolve,reject};});},
      discard(){discards++;}
    },
    log(){},elements:{canvas:{focus(){},width:800,height:600},play:{}},
    showLauncher(){launches++;},setStatus(message,failed){status={message,failed};}};
  assert.deepEqual(manifest.fpsTargets,[30,60,120]);
  assert.equal(manifest.dynamicQuality,false);
  const pad = actions => adapter.controllerFrame({actions, deltaMs:20});
  adapter.init(ctx);
  assert.equal(manifest.controller.mode, 'wasdMouse');
  pad({jump:1});
  assert.equal(menu.length,0);
  files.find(f=>f.key==='engine').sizes=[4];
  await adapter.start(ctx);
  assert.deepEqual(roots,['/game/Save','/game/Profiles','/game/Preferences']);
  assert.deepEqual(rates,[30]);
  assert.deepEqual(qualities,[1]);
  ready=true;
  nextFrame();
  nextFrame();
  assert.deepEqual(qualities,[1,1]);
  adapter.preferencesChanged({targetFps:120,qualityProfile:'high'});
  nextFrame();
  assert.deepEqual(qualities,[1,1,2]);
  assert.deepEqual(rates,[30,120]);
  adapter.preferencesChanged({targetFps:'120',qualityProfile:'high',controller:'disabled'});
  adapter.preferencesChanged({targetFps:120,qualityProfile:'low'});
  nextFrame();
  assert.deepEqual(qualities,[1,1,2,0]);
  assert.deepEqual(rates,[30,120],'other preferences must preserve the next frame deadline');
  ready=false;
  adapter.preferencesChanged({targetFps:60,qualityProfile:'medium'});
  nextFrame();
  adapter.preferencesChanged({targetFps:60,qualityProfile:'native'});
  ready=true;
  nextFrame();
  assert.deepEqual(qualities,[1,1,2,0,1],'native cancels an outstanding preset');
  assert.deepEqual(rates,[30,120,60]);
  for (const [qualityProfile,width,height] of [['hd',1280,720],['fullhd',1920,1080],['high',1024,768]]) {
    adapter.preferencesChanged({targetFps:60,qualityProfile});
    Object.assign(ctx.elements.canvas,{width,height});
    nextFrame();
  }
  assert.deepEqual(qualities.slice(-3),[3,4,2]);
  assert.deepEqual(aspect,['4:3','16:9','4:3']);
  const click = (pressed,isTrusted=true) => adapter.pointerButton({button:0,inside:true,x:310.4,y:129.7,pressed},{isTrusted});
  click(true,false);
  assert.equal(clicks.length,0);
  click(true);
  assert.equal(adapter.readCaptureIntent(),false);
  click(false);
  assert.deepEqual(clicks,[[1,310,130],[0,310,130]]);
  assert.equal(adapter.readCaptureIntent(),true,'intent must be available before next RAF');
  assert.equal(adapter.readEngineState(),'loading');
  nextFrame(); nextFrame(); nextFrame();
  assert.equal(adapter.readCaptureIntent(),true);
  intent=false;
  assert.equal(adapter.readCaptureIntent(),false);
  assert.deepEqual(Array.from(nodes.keys()).sort(),archives.map(f=>'/game/'+f.name).sort());
  const ops=nodes.get('/game/Engine.REZ').stream_ops;
  assert.equal(ops.read({},engine.HEAPU8,4,3,1),3);
  assert.deepEqual(Array.from(engine.HEAPU8.slice(4,7)),[127,128,255]);
  assert.equal(ops.read({},engine.HEAPU8,0,4,4),0);
  state=4;
  assert.equal(adapter.readEngineState(),'menu');
  pad({jump:1});
  assert.equal(menu.at(-1),16,'controller accepts the startup splash');
  state=7;
  pad({jump:1});
  assert.equal(menu.at(-1),0,'held splash skip cannot also accept the first row');
  pad({});
  assert.equal(adapter.readEngineState(),'menu');
  pad({jump:1,forward:1});
  assert.equal(menu.at(-1),17);
  assert.deepEqual(controller.at(-1),[0,0,0]);
  state=1;assert.equal(adapter.readEngineState(),'gameplay');
  pad({jump:1,forward:1});
  assert.deepEqual(controller.at(-1),[0,0,0]);
  assert.equal(menu.at(-1),0);
  pad({});
  pad({forward:1,attack:1,lookX:0.5,lookY:-0.25});
  assert.deepEqual(controller.at(-1),[2049,6.5,-3.25]);
  pad({});
  assert.deepEqual(controller.at(-1),[0,0,0]);
  assert.equal(resets,0,'a neutral poll must leave short taps pending');
  adapter.controllerChanged({activeIndex:null});
  assert.equal(resets,1,'unplug cancels pending input');
  pad({menu:1});
  assert.equal(menu.at(-1),32);
  adapter.captureLost();assert.equal(pauseCount,1);
  assert.equal(resets,2,'capture loss clears pending gameplay input');
  state=8;adapter.captureLost();assert.equal(pauseCount,1);
  assert.equal(adapter.readEngineState(),'paused');
  pad({menu:1});
  assert.equal(resets,3,'leaving gameplay also clears pending input');
  assert.equal(menu.at(-1),0);
  pad({crouch:1});
  assert.equal(menu.at(-1),32);
  adapter.controllerChanged({activeIndex:0,selection:'disabled'});
  assert.equal(menu.at(-1),0);
  state=1;
  pad({forward:1,lookX:0.5});
  const beforeBlur=resets;
  blur();
  assert.equal(resets,beforeBlur+1,'blur cancels pending controller input');
  blur();
  assert.equal(resets,beforeBlur+1,'duplicate release is harmless');
  state=8;
  const staleFrame=nextFrame;
  files[0].valid=false;
  await assert.rejects(adapter.start(ctx),/five retail/);
  assert.equal(adapter.readEngineState(),'crashed');
  files[0].valid=true;
  await adapter.start(ctx);
  assert.equal(adapter.readEngineState(),'paused');
  stop=6;
  staleFrame();
  assert.equal(status,undefined);
  nextFrame();
  assert.equal(launches,0);
  assert.equal(states.at(-1).state,'crashed');
  assert.match(states.at(-1).message,/LithTech stopped \(6\)/);
  assert.equal(halts,1);
  assert.equal(adapter.readEngineState(),'crashed');
  assert.equal(adapter.readCaptureIntent(),false);
  stop=0;
  const previousStarts=rates.length;
  await adapter.start(ctx);
  assert.equal(rates.length,previousStarts+1,'new sessions must initialize the frame target');
  assert.equal(rates.at(-1),30);
  let prevented=false;
  adapter.contextLost({preventDefault(){prevented=true;}});
  adapter.contextRestored();
  assert.ok(prevented);
  assert.equal(states.at(-1).state,'crashed');
  assert.match(states.at(-1).message,/graphics context/);
  assert.equal(halts,2);
  await adapter.start(ctx);
  stop=-1;
  const quit=nextFrame();
  nextFrame();
  assert.equal(launches,1);
  assert.equal(saves,1);
  assert.equal(ctx.elements.play.disabled,true);
  assert.equal(reloads,0);
  finishSave.reject(new Error('quota'));
  await quit;
  assert.equal(status.failed,true);
  assert.match(status.message,/could not be saved/);
  assert.equal(ctx.elements.play.disabled,false);
  assert.match(ctx.elements.play.textContent,/Retry save/);
  assert.equal(discards,0);
  assert.equal(adapter.readEngineState(),'launcher');
  const retry=adapter.start(ctx);
  assert.equal(saves,2);
  assert.equal(reloads,0);
  assert.equal(ctx.elements.play.disabled,true);
  finishSave.resolve();
  await retry;
  assert.equal(status.failed,false);
  assert.equal(discards,1);
  assert.match(ctx.elements.play.textContent,/Restart/);
  assert.equal(reloads,1);
  console.log('NOLF2 input, capture, state, profiles, frame targets, archive reads, recovery and exit passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
