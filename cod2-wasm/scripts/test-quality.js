'use strict';
// Production framework preferences, transfer and controller plus worker, with
// an isolated copy of Emscripten's scheduler object. No game or native module.
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const assert = require('node:assert/strict');
const digest = bytes => require('node:crypto').createHash('sha256').update(bytes).digest('hex');
const text = file => fs.readFileSync(file,'utf8');
const root = path.resolve(process.argv[2]);
const fwRoot = path.resolve(process.argv[3] || process.env.COD2_WASM_FRAMEWORK_DIR || path.join(require('node:os').homedir(), 'Development/wasm-game-framework'));
const framework = text(fwRoot+'/dist/wasm-game-framework.js');
const packaged = name => text(root+'/'+name);
const config = JSON.parse(packaged('wasm-game.json'));
const dataPolicy = JSON.parse(packaged('wasm-game-data.json'));
const variant = 'cod2-mp';
const workerCode = packaged('cod2-worker.js');
const metadata=JSON.parse(packaged('wasm-game-framework.json'));
assert.equal(digest(framework),metadata.javascriptSha256);
assert.equal(config.runtimeReady,false);
assert.ok(config.graphics && config.advanced && config.fps && !config.dynamicQuality);
assert.deepEqual(config.fpsTargets,[30,60]);
assert.deepEqual(config.profiles.map(p=>p.value),['performance','balanced','high']);
assert.equal(config.pointerWidth,640);assert.equal(config.pointerHeight,480);
const glue=packaged('cod2.js');
assert.ok(glue.includes('MainLoop.init();'), 'Missing Emscripten scheduler initialization');
const mainLoop=glue.slice(glue.indexOf('var MainLoop = {'),glue.indexOf('var _emscripten_set_main_loop_timing ='));
assert.ok(mainLoop.startsWith('var MainLoop = {') && mainLoop.trimEnd().endsWith('};'));
assert.match(mainLoop,/pre\(\) === false/);
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const docs=Object.assign(new EventTarget(),{hidden:false,querySelector(){return null;}});
const win=Object.assign(new EventTarget(),{document:docs});
const canvas=Object.assign(new EventTarget(),{width:1024,height:768,dataset:{},
  getContext:()=>({transferFromImageBitmap(bitmap){assert.equal(canvas.width,bitmap.width);assert.equal(canvas.height,bitmap.height);}})});
const callbacks=new Map(),store=new Map(),output=[],workers=[];
let clock=0,id=0,fixtureMode=1;
const rawData=Array.from({length:28},(_,i)=>({
  file:new Blob(['x']),policy:{size:1,name:'sample_'+i+'.iwd',path:'main/sample_'+i+'.iwd'}
}));
class SimWorker{
  constructor(url) {
    assert.match(url,/cod2-worker\.js$/);
    workers.push(this);
    this.calls=[];this.sent=[];this.frames=0;this.issued=0;this.live=true;
    const parent=this;
    const self={location:new URL('https://fixture.invalid/cod2-worker.js'),addEventListener(){},
      postMessage(message){
        if(message.type==='frame'){++parent.frames;parent.last=message.completedFrames;}
        if(message.type==='error')throw new Error(message.message);
        parent.onmessage({data:message});
      }};
    const FS={filesystems:{WORKERFS:{},IDBFS:{}},mkdirTree(){},mount(){},stat(){return{size:1};},
      lookupPath(){return{node:{stream_ops:{}}};},syncfs(load,done){assert.equal(load,true);done();},chdir(){}};
    const workerScope=this.context=vm.createContext({
      self,Blob,URL,performance:{now:()=>clock},FileReaderSync:class{},
      OffscreenCanvas:class{
        constructor(width,height){this.width=width;this.height=height;parent.native=[width,height];}
        addEventListener(){} transferToImageBitmap(){return {width:this.width,height:this.height};}
      },
      queueMicrotask,importScripts(name){assert.equal(name,'cod2.js');},
      async createCod2Client(options){
        parent.options=options;
        return {FS,callMain(args){parent.calls.push(Array.from(args));}};
      }
    });
    vm.runInContext(workerCode,workerScope,{filename:'cod2-worker.js'});
  }
  terminate(){assert.ok(this.live);this.live=false;}
  postMessage(message){
    assert.ok(this.live);
    if(message.type==='presented' && this.blocked)return;
    if(message.type!=='presented')this.sent.push(message);
    this.context.self.onmessage({data:message});
  }
  prepare(){
    assert.equal(this.calls.length,1);
    assert.equal(typeof this.options.preMainLoop,'function');
    const scheduler=vm.createContext({ABORT:false,Module:this.options,
      callUserCallback(fn){fn();},checkStackCookie(){}});
    vm.runInContext(mainLoop+'\nMainLoop.init();',scheduler);
    this.loop=scheduler.MainLoop;
  }
  turn(){
    this.loop.runIter(()=>{++this.issued;this.options.onGameFrame(fixtureMode);});
    const paint=[...callbacks.entries()]; callbacks.clear();
    for(const [,callback] of paint)callback(clock);
    assert.ok(callbacks.size<=1);
  }
}
const scope=vm.createContext({
  window:win,document:docs,URL,URLSearchParams,location:new URL('https://fixture.invalid/?game=cod2-mp'),
  performance:{now:()=>clock},localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},
  setTimeout,clearTimeout,AbortController,OffscreenCanvas:class{},Worker:SimWorker,
  requestAnimationFrame(fn){callbacks.set(++id,fn);return id;},cancelAnimationFrame(i){callbacks.delete(i);},
  async fetch(url){assert.equal(url,'/wasm-game-data.json');return{ok:true,json:async()=>dataPolicy};}
});
vm.runInContext(framework,scope);
vm.runInContext(packaged('game-adapter.js'),scope);
const fw=scope.WasmGameFramework, adapter=scope.WasmGameAdapter;
const context={variant,framework:fw,elements:{canvas},dataClient:{load:async()=>({entries:rawData})},
  setEngineState(){},showLauncher(){},setLoading(){},setStatus(){},showRuntime(){},log(v){output.push(v);}};
function prefs(q){
  const fields = {};
  for(const [name,options] of [['qualityProfile',config.profiles.map(p=>p.value)],['targetFps',['30','60']]])
    fields[name]=Object.assign(new EventTarget(),{options:options.map(value=>({value}))});
  const params=fw.readLaunchPreferences(config,q,variant);
  assert.ok(!('dynamicQuality' in params));
  context.preferences=fw.createPreferences({...fields,namespace:'synthetic.cod2-mp',overrides:params,
    defaults:{qualityProfile:config.defaultProfile,targetFps:config.defaultFps},
    onChange:values=>adapter.preferencesChanged(values,context)});
  context.preferences.save();
  return fields;
}
function assertSize(worker,width,cap){
  assert.deepEqual(worker.native,[width,width*3/4]);
  assert.equal(worker.sent[0].targetFps,cap);
  const args=worker.calls[0];
  assert.equal(args[args.indexOf('r_mode')+1],width+'x'+(width*3/4));
  assert.equal(args.length,9);assert.ok(!args.some(v=>String(v).includes('invalid')));
}
async function start(width,cap){
  fixtureMode=1;
  const boot=adapter.start(context);
  await turn();
  const worker=workers.at(-1);
  worker.prepare();assertSize(worker,width,cap);
  worker.turn();await boot;
  assert.equal(adapter.readEngineState(),'gameplay');
  assert.equal(canvas.width,width);assert.equal(canvas.height,width*3/4);
  return worker;
}
function end(worker){
  worker.onmessage({data:{type:'error',message:'Synthetic end'}});
  assert.equal(callbacks.size,0);assert.ok(!worker.live);
  assert.equal(canvas.dataset.cod2NativeFps,undefined);
}
function ticks(worker,hz,count){
  const base=clock;
  for(let i=1;i<=count;++i){clock=base+1000*i/hz;worker.turn();}
}
function checkSample(expected){
  // The framework samples elapsed windows of at least 500 ms. A window can
  // end between two completions, so allow one frame per half-second.
  const measured=Number(canvas.dataset.cod2NativeFps);
  assert.ok(Math.abs(measured-expected)<=2, 'measured '+measured+' expected '+expected);
}
(async()=>{
  await adapter.init(context);
  const fields=prefs('?wgGame=cod2-mp&wgProfile=performance&wgFps=30&wgDynamicQuality=1');
  const worker=await start(640,30);
  ticks(worker,120,120);
  assert.equal(worker.issued,31);
  assert.equal(canvas.dataset.cod2NativeFps,'30.0');
  assert.ok(output.some(t=>t.includes('640x480')&&t.includes('30.0 FPS')));
  fields.targetFps.value='60';fields.targetFps.dispatchEvent(new Event('change'));
  assert.equal(canvas.dataset.cod2NativeFps,undefined);
  assert.equal(worker.sent.at(-1).targetFps,60);
  ticks(worker,120,120);checkSample(60);assert.equal(worker.issued,91);
  fields.qualityProfile.value='balanced';fields.qualityProfile.dispatchEvent(new Event('change'));
  assert.ok(output.some(t=>t.includes('800 × 600')&&t.includes('next launch')));
  assert.equal(worker.sent.length,2);
  assertSize(worker,640,30);
  worker.blocked=true;
  const prior=worker.frames;
  ticks(worker,120,120);
  assert.equal(worker.frames,prior+1);
  worker.blocked=false;
  worker.postMessage({type:'presented'});ticks(worker,120,4);
  assert.equal(worker.last,worker.issued);
  assert.ok(worker.last>worker.frames);
  fixtureMode=0;ticks(worker,120,120);assert.equal(canvas.dataset.cod2NativeFps,undefined);
  fixtureMode=1;ticks(worker,120,240);checkSample(60);
  const stagnantCount=worker.issued;
  // Controller must report native stalling even when the panel still paints.
  for(let i=0;i<4;i++){
    clock+=500;
    const paint=[...callbacks.values()];callbacks.clear();
    for(const callback of paint)callback(clock);
  }
  assert.equal(worker.issued,stagnantCount);assert.equal(canvas.dataset.cod2NativeFps,'0.0');
  docs.hidden=true;docs.dispatchEvent(new Event('visibilitychange'));
  assert.equal(canvas.dataset.cod2NativeFps,undefined);
  assert.equal(callbacks.size,0);
  docs.hidden=false;docs.dispatchEvent(new Event('visibilitychange'));
  ticks(worker,120,120);checkSample(60);
  const priorIssued=worker.issued;
  clock+=5000;worker.turn();worker.turn();assert.equal(worker.issued,priorIssued+1);
  end(worker);
  // Previously saved settings survive a fresh instance and wrong-game overrides.
  prefs('?wgGame=another&wgProfile=high&wgFps=30');end(await start(800,60));
  prefs('?wgGame=cod2-mp&wgProfile=high&wgFps=60');end(await start(1024,60));
  store.clear();prefs('?wgGame=cod2-mp&wgProfile=invalid%20extra&wgFps=99999');
  end(await start(1024,60));
  console.log('PASS all native sizes, transfer allowlist, persisted retry, live FPS, measured active frames, menu, visibility and backpressure');
  for(const cap of [30,60])for(const hz of [30,60,75,90,120,144,165,240]){
    prefs('?wgGame=cod2-mp&wgProfile=high&wgFps='+cap);
    const w=await start(1024,cap);
    ticks(w,hz,3*hz);
    assert.equal(w.issued-1,Math.min(hz,cap)*3,'target '+cap+', display '+hz);
    checkSample(Math.min(hz,cap));
    end(w);
  }
  console.log('PASS two caps on eight synthetic displays, 30 through 240 Hz. Framework',digest(framework));
})().catch(error=>{console.error(error);process.exitCode=1;});
