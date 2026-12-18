'use strict';
// Exercise browser adapters with synthetic native calls, transport and storage. No engine is launched.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const fixture=fs.existsSync(path.join(__dirname,'candidate/quake3/site/game-adapter.js'));
const root=process.env.TEST_SOURCES || path.join(__dirname,fixture?'candidate':'../games');
const shellPath=process.env.ID3_SHELL || (fixture?
  path.join(__dirname,'candidate/wolfet/.generated/shared-shell'):
  path.join(process.env.WASM_GAME_FRAMEWORK_DIR || path.join(__dirname,'../../../wasm-game-framework'),'dist'));
const core=require(path.join(shellPath,'wasm-game-framework.js'));
const bootstrap=fs.readFileSync(path.join(shellPath,'wasm-game-bootstrap.js'),'utf8');
const read=file=>fs.readFileSync(path.join(root,file),'utf8');
// Execute only the three generated lines that choose the browser module.
const glue=fs.readFileSync(process.env.QUAKE3_CLIENT_GLUE ||
  path.join(__dirname,fixture?'../../stage-q3rc2/files/ioquake3.js':'../.sources/quakejs/build/ioquake3.js'),'utf8');
const preamble=glue.match(/^var Module;\nif \(!Module\).*$/m)[0]+'\n'+
  glue.match(/^    this\['ioq3'\] = Module;$/m)[0];
const settle=()=>new Promise(done=>setImmediate(done));

async function client(id, faults={}) {
  const q3=id==='quake3', wolf=id==='wolfet';
  const frames=new Map(), timers=new Map(), intervals=new Set(), events=[], modules=[], listeners={};
  const data={};
  const shell={
    state:'launcher', setDisplay(){}, resize(){}, resumeAudio(){},
    engineState(){return this.state;},
    setEngineState(state,options){this.state=state;events.push({state,message:options?.message});},
    showRuntime(){}, showLoading(){this.state='loading';}
  };
  const preferences={values:()=>({playerName:'Sample',targetFps:60,qualityProfile:wolf?'3':'balanced',dynamicQuality:false})};
  const canvas={addEventListener(){}, width:960, height:540, style:{}, focus(){}};
  const controls={'game-canvas':canvas, 'runtime':{appendChild(){}},'player-name':{value:'Sample',focus(){},addEventListener(){}}};
  const FS={stat:()=>({size:1})};
  let loadCount=0, calls=0;
  function appendChild(script){
    if(q3 && faults.preamble) vm.runInNewContext(preamble,env);
    const mod=q3?env.ioq3:env.Module;
    modules.push(mod);
    if (faults.script) {script.onerror();return;}
    if (wolf) {script.onload();return;}
    Object.assign(mod,{
      FS,
      callMain(){
        ++calls;
        if (faults.nativeExit) {
          if (q3) mod.exitHandler('exit'); else mod.onAbort('exit');
          if (faults.throwAfterExit) throw Error('native termination');
        }
      },
      _malloc:()=>4,_free(){},_Cvar_VariableString:()=>0,_Cvar_Set(){},
      _RTCW_BrowserApplyPreferences(){},_RTCW_BrowserRuntimeState:()=>1,
      _RTCW_BrowserControllerKey(){}, _RTCW_BrowserControllerReleaseAll(){events.push('release');},
      _RTCW_BrowserWriteConfiguration(){events.push('write');},pauseMainLoop(){events.push('pause');}
    });
    if (q3) script.onload(); else mod.onRuntimeInitialized();
  }
  const context={
    variant:id, elements:{canvas}, preferences,shell, log(){},setLoading(){},
    setEngineState:(...args)=>shell.setEngineState(...args),
    showRuntime:state=>shell.setEngineState(state),
    framework:{
      publicUrl:route=>route, createOwnerDataSet:()=>({}), createWakeClient:()=>({}),
      createQualityController:()=>({start(){},stop(){}}), mountOwnerFiles:async()=>{}
    },
    dataClient:{load:async()=>{loadCount++; return {entries:[]};}},
    persistence:{root:'/persistent/'+id,
      async attach() {
        if(faults.abortRestore) modules.at(-1).onAbort('during restore');
        if(faults.attach) throw Error('restore failed');
      },
      markDirty(){}, destroy:async()=>{}, async save(){events.push('sync');return faults.result??[true];}
    }
  };
  const env={
    document:{documentElement:{dataset:data},activeElement:canvas,visibilityState:'visible',
      addEventListener(){},createElement:()=>({style:{},setAttribute(){}}),getElementById:k=>controls[k]||null,
      head:{appendChild},body:{appendChild}},
    addEventListener(k,fn){(listeners[k]??=[]).push(fn);},
    setInterval(fn){intervals.add(fn);return fn;},clearInterval(fn){intervals.delete(fn);},
    setTimeout(fn,delay){timers.set(delay,fn);return delay;},clearTimeout(id){timers.delete(id);},
    requestAnimationFrame(fn){frames.set(fn.name,fn);if(!fn.name)queueMicrotask(fn);return fn.name;},
    cancelAnimationFrame(id){frames.delete(id);},
    WebAssembly:undefined,HTMLCanvasElement:class {}, WebGLRenderingContext:class {}, __etjsPreserveGL:true,
    ETJSName:{normalizeName:()=> 'Sample',nameToGameArgs:()=>[],sanitizeName:()=> 'Sample',sanitizePlayerName:()=> 'Sample'},
    console:{log(){},warn(){},error(){},info(){}}, performance:{now:()=>1000},
    File, URL, Blob, AbortController, TextEncoder, TextDecoder,queueMicrotask,
    location:{protocol:'http:',hostname:'localhost',host:'localhost',href:'http://localhost/'},
    Pointer_stringify:()=>'', HEAPU8:new Uint8Array(4096), FS, SYS:{}, SYSC:{},
    MainLoop:{preMainLoop:[],postMainLoop:[],pause(){events.push('pause');}},
    async fetch(url){
      return {ok:true,blob:async()=>new Blob(),arrayBuffer:async()=>Uint8Array.from([0x45,0x14,0x72,0x12]).buffer,
        json:async()=>({ok:true,state:'running',namespace:id,version:'v1',variants:{[id]:{files:[]}}})};
    }
  };
  env.window=env;
  if(wolf){
    const wolfSource=read('wolfet/web/js/client.js').replace(/\}\)\(\);\s*$/,`
        window.probe={showError,flushFrameworkPersistence,onEngineLine,startEngine,
          game(){playReady=true;loadHidden=true;frameworkEngineState='gameplay';
            wasmShell=window.testShell;canonicalContext=window.testContext;
            bindQuakejsInput();installFramePacing();}};
      })();`);
    env.testContext=context;env.testShell=shell;
    vm.runInNewContext(wolfSource,env);
    if (faults.startup) env.ETJSGameAdapter.init(context);
    else env.probe.game();
  } else {
    vm.runInNewContext(read((q3?'quake3':'rtcw')+'/site/game-adapter.js'),env);
    await env.WasmGameAdapter.init(context);
  }
  return {adapter:wolf?env.ETJSGameAdapter:env.WasmGameAdapter,env,events,modules,shell,data,
    monitor(){for(const f of intervals) f();},frames,timers,listeners,context,calls:()=>calls,loads:()=>loadCount};
}

for(const game of ['rtcw-sp','rtcw-mp']){
  test(game+' releases held inputs and writes config before the final sync',async()=>{
    const h=await client(game);await h.adapter.start();
    h.adapter.controllerFrame({actions:{forward:1}});
    h.monitor();h.events.length=0;
    h.adapter.contextLost();
    await h.adapter.contextRestored();
    assert.deepEqual(h.events.filter(s=>typeof s==='string'),['pause','release','write','sync']);
    assert.equal(h.data.rtcwNativeState,'crashed');
    assert.equal(h.shell.state,'crashed');
  });

  test(game+' ignores aborts from a discarded script after retry',async()=>{
    const faults={attach:true};
    const h=await client(game,faults);
    await assert.rejects(h.adapter.start(),/restore failed/);
    faults.attach=false;
    await h.adapter.start();
    h.modules[0].onAbort('old module');
    assert.notEqual(h.adapter.readEngineState(),'crashed');
    h.modules[1].onAbort('current module');
    assert.equal(h.adapter.readEngineState(),'crashed');
  });

  test(game+' rejects abort during persistence restore before starting native code',async()=>{
    const faults={abortRestore:true};
    const h=await client(game,faults);
    await assert.rejects(h.adapter.start(),/aborted/);
    assert.equal(h.calls(),0);
    faults.abortRestore=false;
    await h.adapter.start();
    assert.equal(h.calls(),1);
  });

  test(game+' reports failed storage until a restore succeeds',async()=>{
    const faults={attach:true};
    const h=await client(game,faults);
    await assert.rejects(h.adapter.start(),/restore failed/);
    assert.equal(h.data.rtcwPersistence,'failed');
    faults.attach=false;
    await h.adapter.start();
    assert.equal(h.data.rtcwPersistence,'ready');
  });

  test(game+' maps real core10 storage status, including unsupported storage',async()=>{
    const h=await client(game);
    const storage=core.createPersistentFs({FS:{},namespace:game,intervalMs:0});
    await storage.initialize();
    assert.equal(storage.status().supported,false);
    h.adapter.persistenceChanged(storage.status());
    assert.equal(h.data.rtcwPersistence,'unavailable');
    h.adapter.persistenceChanged({...storage.status(),lastError:'quota exceeded'});
    assert.equal(h.data.rtcwPersistence,'failed');
    h.adapter.persistenceChanged({...storage.status(),supported:true,initialized:true});
    assert.equal(h.data.rtcwPersistence,'ready');
  });
}

for (const game of ['quake3','rtcw-sp','rtcw-mp']){
  test(game+' treats a fatal native entry as terminal and cannot launch another engine',async()=>{
    const h=await client(game,{nativeExit:true,throwAfterExit:true});
    await h.adapter.start();
    assert.equal(h.shell.state,'crashed');
    assert.equal(h.adapter.readEngineState(),'crashed');
    assert.equal(h.adapter.readCaptureIntent(),false);
    await h.adapter.start();
    assert.equal(h.calls(),1);
  });
}

test('Quake III tolerates unavailable viewport data before a loss event',async()=>{
  const h=await client('quake3');await h.adapter.start();
  h.env.GLctx={getParameter:()=>new Int32Array([0,0,1024,768])};
  h.monitor();assert.equal(h.data.q3NativeViewport,'0x0x1024x768');
  h.env.GLctx.getParameter=()=>null;
  h.monitor();assert.equal(h.data.q3NativeViewport,undefined);
});

test('Quake III clears active telemetry and ignores late frame callbacks',async()=>{
  const h=await client('quake3');await h.adapter.start();
  h.data.q3MeasuredFps='60';h.data.q3NativeActive='1';h.data.q3CaptureIntent='1';
  h.adapter.contextLost();await h.adapter.contextRestored();
  h.env.ioq3.postMainLoop();
  assert.equal(h.data.q3MeasuredFps,undefined);
  assert.equal(h.data.q3NativeActive,'0');
  assert.equal(h.data.q3CaptureIntent,'0');
  assert.equal(h.shell.state,'crashed');
});

test('Quake III ignores callbacks belonging to an unsuccessful earlier script',async()=>{
  const faults={attach:true};
  const h=await client('quake3',faults);
  await assert.rejects(h.adapter.start(),/restore failed/);
  faults.attach=false;await h.adapter.start();
  h.modules[0].exitHandler('old');
  assert.notEqual(h.adapter.readEngineState(),'crashed');
  h.modules[1].exitHandler('current');
  assert.equal(h.adapter.readEngineState(),'crashed');
});

for (const game of ['quake3','wolfet']){
  test(game+' never counts an empty or discarded core10 save as completed',async()=>{
    const manager=core.createPersistenceManager({namespace:game});
    const faults={result:await manager.save()};
    const h=await client(game,faults);
    const prefix=game==='quake3'?'q3':'etjs';
    if(game==='quake3') await h.adapter.start();
    async function save(){
      if(game==='quake3') h.env.ioq3.onFileWritten('/persistent/quake3/q3config.cfg');
      else await h.env.probe.flushFrameworkPersistence();
      await settle();
    }
    for(const result of [[],[false],[true,false]]){
      faults.result=result;await save();
      assert.equal(h.data[prefix+'PersistenceSaves'],undefined);
      assert.equal(h.data[prefix+'Persistence'],'unavailable');
    }
    faults.result=[true];await save();
    assert.equal(h.data[prefix+'PersistenceSaves'],'1');
    assert.equal(h.data[prefix+'Persistence'],'ready');
  });
}

test('WolfET fatal callback remains terminal despite pending input, a late engine log, and a second error',async()=>{
  const h=await client('wolfet');
  h.env.__etjsQuality={fps:60};
  h.env.probe.showError('Engine aborted');
  h.frames.get('pumpMove')();
  h.env.probe.onEngineLine('ETJS CGameRendering vm');
  h.env.probe.showError('late error');
  await h.env.probe.flushFrameworkPersistence();
  assert.equal(h.adapter.readEngineState(),'crashed');
  assert.equal(h.env.MainLoop.preMainLoop[0](),false);
  assert.equal(h.env.__etjsQuality.fps,null);
  assert.deepEqual(h.events.filter(s=>typeof s==='string'),['pause']);
  const terminals=h.events.filter(s=>s.state==='crashed');
  assert.equal(terminals.length,1);
  assert.match(terminals[0].message,/Engine aborted/);
});

test('WolfET script download failure can retry without a second input bridge',async()=>{
  const faults={startup:true,script:true};
  const h=await client('wolfet',faults);
  await assert.rejects(h.adapter.start(),/engine is not built/);
  assert.equal(h.adapter.readEngineState(),'launcher');
  faults.script=false;
  await h.adapter.start();
  assert.equal(h.listeners.resize.length,1);
  assert.equal(h.listeners.keydown?.length||0,1);
  h.frames.get('pumpMove')();
  assert.equal(h.adapter.readEngineState(),'loading');
});

test('QuakeJS browser prologue selects the fresh module on retry after failed restore',async()=>{
  const faults={preamble:true,attach:true};
  const h=await client('quake3',faults);
  await assert.rejects(h.adapter.start(),/restore failed/);
  faults.attach=false;
  await h.adapter.start();
  assert.notEqual(h.modules[0],h.modules[1]);
  h.modules[1].exitHandler('current');
  assert.equal(h.adapter.readEngineState(),'crashed');
});

test('QuakeJS ABORT without exitHandler terminates polling before more native reads',async()=>{
  const h=await client('quake3');
  await h.adapter.start();
  h.env.ABORT=true;
  h.env.ioq3._Cvar_VariableString=()=>assert.fail('read after generated ABORT');
  h.adapter.readCaptureIntent();
  h.monitor();
  assert.equal(h.shell.state,'crashed');
  assert.equal(h.adapter.readCaptureIntent(),false);
});

test('WolfET unsuccessful script fetch installs no input loops on the launcher',async()=>{
  const h=await client('wolfet',{startup:true,script:true});
  await assert.rejects(h.adapter.start(),/engine is not built/);
  assert.equal(h.frames.has('pumpMove'),false);
  assert.equal(h.listeners.keydown?.length||0,0);
});

test('WolfET ignores a discarded loader abort after a successful script retry',async()=>{
  const faults={startup:true,script:true};
  const h=await client('wolfet',faults);
  await assert.rejects(h.adapter.start(),/engine is not built/);
  faults.script=false;
  await h.adapter.start();
  h.modules[0].onAbort('retired');
  assert.equal(h.adapter.readEngineState(),'loading');
  h.modules[1].onAbort('current');
  assert.equal(h.adapter.readEngineState(),'crashed');
});

// Exercise the saved bootstrap's actual launch catch and recovery UI state
// transitions. The DOM and all callbacks, including reload, are inert doubles.
async function bootstrapLaunch(h){
  const begin=bootstrap.indexOf('  let starting = false;');
  const end=bootstrap.indexOf('  initialize().catch(',begin);
  assert.ok(begin>0 && end>begin);
  let submit,button,discards=0;
  const element=()=>({hidden:false,setAttribute(){},removeAttribute(){},focus(){},addEventListener(){},
    remove(){button=null;}});
  const elements={
    launcher:element(),runtime:element(),loading:element(),play:element(),loadingTitle:element(),
    loadingStatus:element(),loadingProgress:element(),loadingDetail:element(),console:{before(node){button=node;}},
    form:{addEventListener(type,fn){assert.equal(type,'submit');submit=fn;}}
  };
  const env={
    document:{createElement:element},adapter:h.adapter,initialized:true,variant:h.context.variant,config:{},elements,
    persistence:{discard(){++discards;}},shell:h.shell,context:()=>h.context,
    log(){},setStatus(){},setLoading(){}
  };
  vm.runInNewContext(bootstrap.slice(begin,end),env);
  h.shell.showLauncher=()=>{elements.launcher.hidden=false;h.shell.state='launcher';};
  h.shell.showLoading=()=>{elements.launcher.hidden=true;h.shell.state='loading';};
  const state=h.shell.setEngineState.bind(h.shell);
  h.shell.setEngineState=(name,options)=>{state(name,options);env.onEngineStateChange({state:name,...options});};
  const play=()=>submit({preventDefault(){}});
  await play();
  return {button:()=>button,play,discards:()=>discards,elements};
}

for(const game of ['quake3','rtcw-sp','rtcw-mp']){
  test(game+' core10 keeps Reload visible after fatal native entry and exception',async()=>{
    const h=await client(game,{nativeExit:true,throwAfterExit:true});
    const ui=await bootstrapLaunch(h);
    assert.equal(ui.button()?.id,'reload-game');
    assert.equal(ui.elements.play.disabled,true);
    assert.equal(ui.discards(),1);
    await ui.play();
    assert.equal(h.calls(),1);
  });
}

// Capture a first syncfs snapshot, then publish a second native write while
// the first copy is in flight. Use the real framework manager and in-memory FS.
async function graphicsLossClient(game, hooks={}) {
  const h=await client(game);
  if (game!=='wolfet') await h.adapter.start();
  const snapshots=[];
  let content='first', saved=null, finish;
  const storage=core.createPersistenceManager({
    namespace:game, autoSave:false, requestDurability:false, debounceMs:60000
  });
  await storage.attach({
    filesystems:{IDBFS:{}},mount(){},mkdirTree(){},
    syncfs(populate,done) {
      if(populate) {done();return;}
      const value=content;
      snapshots.push(value);
      const commit=()=>{
        const error=hooks.error?.(snapshots.length);
        if(!error) saved=value;
        done(error);
      };
      if(snapshots.length===1 && hooks.defer) finish=commit;
      else commit();
    }
  });
  h.context.persistence=storage;
  const prefix=game==='quake3'?'q3':game==='wolfet'?'etjs':'rtcw';
  return {...h,snapshots,storage,
    result:()=>h.data[prefix+'RecoverySave'],
    stored:()=>saved,
    dirty:()=>storage.status().mounts[0].dirty,
    write:(notify=()=>storage.markDirty())=>{content='later';notify();},
    complete:()=>finish()};
}

for (const game of ['quake3','rtcw-sp','rtcw-mp','wolfet']) {
  test(game+' keeps the newer dirty revision before Reload',async t=>{
    const h=await graphicsLossClient(game,{defer:true});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    const completion=h.adapter.contextRestored();
    await settle();
    assert.deepEqual(h.snapshots,['first']);
    h.write();
    h.complete();
    await completion;
    assert.deepEqual(h.snapshots,['first','later']);
    assert.equal(h.stored(),'later');
    assert.equal(h.dirty(),false);
    assert.equal(h.result(),'saved');
    assert.equal(h.shell.state,'crashed');
  });

  test(game+' retries a rejected final sync once before Reload',async t=>{
    const h=await graphicsLossClient(game,{error:n=>n===1?Error('retryable'):null});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    await Promise.all([h.adapter.contextRestored(),h.adapter.contextRestored()]);
    assert.deepEqual(h.snapshots,['first','first']);
    assert.equal(h.stored(),'first');
    assert.equal(h.result(),'saved');
    assert.equal(h.shell.state,'crashed');
  });

  test(game+' caps failing syncs and reports an incomplete write',async t=>{
    const h=await graphicsLossClient(game,{error:()=>Error('persistent')});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    await h.adapter.contextRestored();
    assert.equal(h.snapshots.length,2);
    assert.equal(h.stored(),null);
    assert.equal(h.result(),'failed');
    assert.match(h.events.find(e=>e.state==='crashed').message,/could not confirm/i);
  });

  test(game+' never starts a second sync after the loss deadline',async t=>{
    const h=await graphicsLossClient(game,{defer:true});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    const complete=h.adapter.contextRestored();
    await settle();
    h.write();
    h.timers.get(5000)();
    assert.equal(h.shell.state,'crashed');
    h.complete();
    await complete;
    assert.deepEqual(h.snapshots,['first']);
    assert.equal(h.result(),'timeout');
    assert.equal(h.events.filter(e=>e.state==='crashed').length,1);
  });

  test(game+' cannot report success for missing or discarded mounts',async t=>{
    for(const failed of [false,[],[false],[true,false],undefined,null,[undefined],[1]]) {
      const h=await graphicsLossClient(game);
      t.after(()=>h.storage.discard());
      let attempts=0;
      h.context.persistence={markDirty(){},async save(){attempts++;return failed;}};
      h.adapter.contextLost();
      await h.adapter.contextRestored();
      assert.equal(h.result(),'unavailable');
      assert.equal(attempts,1);
      assert.match(h.events.find(e=>e.state==='crashed').message,/could not confirm/i);
    }
  });
}

function recoveryDelay() {
  let finish;
  const wait=new Promise(resolve=>{finish=resolve;});
  return {wait,finish};
}

for (const game of ['quake3','rtcw-sp','rtcw-mp','wolfet']) {
  async function beforeEngine() {
    const h=await client(game,{startup:true});
    const gate=recoveryDelay();
    if(game==='wolfet') {
      const fetch=h.env.fetch;
      h.env.fetch=async route=>{
        if (route==='/config.json') await gate.wait;
        return fetch(route);
      };
    } else {
      h.context.dataClient.load=async()=>{await gate.wait;return {entries:[]};};
    }
    const start=h.adapter.start();
    await settle();
    assert.equal(h.modules.length,0);
    h.adapter.contextLost();
    h.adapter.contextLost();
    gate.finish();
    await settle();
    return {...h,start};
  }

  test(game+' defers first script until a preflight loss clears',async()=>{
    const h=await beforeEngine();
    assert.equal(h.modules.length,0);
    assert.equal(h.shell.state,'paused');
    await h.adapter.contextRestored();
    await h.start;
    assert.equal(h.modules.length,1);
    assert.equal(h.events.filter(e=>e.state==='crashed').length,0);
    assert.equal(h.timers.has(5000),false);
  });

  test(game+' stops a deferred launch if preflight graphics never recover',async()=>{
    const h=await beforeEngine();
    assert.equal(h.modules.length,0);
    h.timers.get(5000)();
    await h.start;
    await h.adapter.contextRestored();
    await h.adapter.start();
    assert.equal(h.modules.length,0);
    assert.equal(h.shell.state,'crashed');
    assert.equal(h.events.filter(e=>e.state==='crashed').length,1);
  });
}

for(const game of ['quake3','rtcw-sp','rtcw-mp']) {
  test(game+' refuses native entry after a loss during IDBFS restore',async()=>{
    const h=await client(game);
    const gate=recoveryDelay();
    h.context.persistence.attach=()=>gate.wait;
    const launch=h.adapter.start();
    await settle();
    assert.equal(h.modules.length,1);
    assert.equal(h.calls(),0);
    h.adapter.contextLost();
    await h.adapter.contextRestored();
    gate.finish();
    await launch;
    assert.equal(h.shell.state,'crashed');
    assert.equal(h.calls(),0);
    assert.equal(h.events.filter(v=>v==='sync').length,0);
    await h.adapter.start();
    assert.equal(h.calls(),0);
  });
}

for (const game of ['rtcw-sp','rtcw-mp']) {
  test(game+' warns when native config fails even if older files sync',async t=>{
    const h=await graphicsLossClient(game);
    t.after(()=>h.storage.discard());
    let writes=0;
    h.modules[0]._RTCW_BrowserWriteConfiguration=()=>{
      ++writes;
      throw Error('file write failed');
    };
    h.adapter.contextLost();
    await h.adapter.contextRestored();
    assert.equal(writes,1);
    assert.deepEqual(h.snapshots,['first']);
    assert.equal(h.result(),'failed');
    assert.match(h.events.find(e=>e.state==='crashed').message,/could not confirm/i);
  });
}

test('WolfET ignores late preRun and native entry after loss during script loading',async()=>{
  const h=await client('wolfet',{startup:true});
  let script,restores=0,calls=0;
  h.context.persistence.attach=async()=>{restores++;};
  h.env.document.body.appendChild=entry=>{script=entry;};
  const starting=h.adapter.start();
  await settle();
  const runtime=h.env.Module;
  runtime.callMain=()=>{calls++;};
  h.adapter.contextLost();
  await h.adapter.contextRestored();
  script.onload();
  assert.equal(h.shell.state,'crashed');
  runtime.preRun[0]();
  runtime.onRuntimeInitialized();
  await starting;
  await settle();
  assert.equal(restores,0);
  assert.equal(calls,0);
  assert.equal(h.shell.state,'crashed');
  assert.equal(h.listeners.resize?.length||0,0);
});

for (const game of ['quake3','rtcw-sp','rtcw-mp','wolfet']) {
  test(game+' drains writes made after sync but before delayed restoration',async t=>{
    const h=await graphicsLossClient(game);
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    await settle();
    assert.deepEqual(h.snapshots,['first']);
    for(const onHide of h.listeners.pagehide||[]) onHide({type:'pagehide'});
    await settle();
    assert.deepEqual(h.snapshots,['first']);
    h.write();
    await Promise.all([h.adapter.contextRestored(),h.adapter.contextRestored()]);
    assert.deepEqual(h.snapshots,['first','later']);
    assert.equal(h.stored(),'later');
    assert.equal(h.result(),'saved');
    assert.equal(h.events.filter(event=>event.state==='crashed').length,1);
  });

  test(game+' warns instead of attempting an unbounded third sync',async t=>{
    const h=await graphicsLossClient(game,{error:n=>n===1?Error('retry'):null});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    await settle();
    h.write();
    await h.adapter.contextRestored();
    assert.deepEqual(h.snapshots,['first','first']);
    assert.equal(h.result(),'dirty');
    assert.match(h.events.find(e=>e.state==='crashed').message,/could not confirm/i);
  });
}

// Use the title's actual native notification, not a direct markDirty() call.
// A late close can land between graphics loss and the restore or timeout.
function notifyClose(h, game) {
  if (game === 'quake3') h.env.ioq3.onFileWritten(h.storage.root + '/baseq3/q3config.cfg');
  else h.env.Module.rtcwPersistenceChanged(true);
}

for (const game of ['quake3','rtcw-sp','rtcw-mp']) {
  for (const defer of [true, false]) {
    test(game+' preserves a native close '+(defer?'during sync':'before delayed restore'),async t=>{
      const h=await graphicsLossClient(game,{defer});
      t.after(()=>h.storage.discard());
      h.adapter.contextLost();
      await settle();
      assert.deepEqual(h.snapshots,['first']);
      h.write(()=>notifyClose(h,game));
      notifyClose(h,game);
      await settle();
      assert.deepEqual(h.snapshots,['first'],'notifications must not start their own sync');
      if (defer) h.complete();
      await Promise.all([h.adapter.contextRestored(),h.adapter.contextRestored()]);
      assert.deepEqual(h.snapshots,['first','later']);
      assert.equal(h.stored(),'later');
      assert.equal(h.result(),'saved');
      assert.equal(h.shell.state,'crashed');
      notifyClose(h,game);
      await settle();
      assert.equal(h.snapshots.length,2);
      assert.equal(h.dirty(),false);
    });
  }

  test(game+' warns on a native close after the retry budget',async t=>{
    const h=await graphicsLossClient(game,{error:n=>n===1?Error('retry'):null});
    t.after(()=>h.storage.discard());
    h.adapter.contextLost();
    await settle();
    assert.equal(h.result(),'saved');
    h.write(()=>notifyClose(h,game));
    await h.adapter.contextRestored();
    assert.deepEqual(h.snapshots,['first','first']);
    assert.equal(h.result(),'dirty');
    assert.match(h.events.find(e=>e.state==='crashed').message,/could not confirm/i);
  });
}

test('Quake III excludes nonpersistent writes from the recovery retry',async t=>{
  const h=await graphicsLossClient('quake3');
  t.after(()=>h.storage.discard());
  h.adapter.contextLost();
  await settle();
  h.env.ioq3.onFileWritten('/base/baseq3/ui.cfg');
  h.env.ioq3.onFileWritten(h.storage.root+'-other/cfg.cfg');
  await h.adapter.contextRestored();
  assert.deepEqual(h.snapshots,['first']);
  assert.equal(h.result(),'saved');
});

for (const game of ['quake3','rtcw-sp','rtcw-mp','wolfet']) {
  test(game+' keeps the bounded save and Reload when the native pause hook throws',async t=>{
    const h=await graphicsLossClient(game);
    t.after(()=>h.storage.discard());
    let pauses=0;
    const fail=()=>{++pauses;throw Error('native loop already stopped');};
    const wolf=game==='wolfet';
    if (wolf) h.env.MainLoop.pause=fail;
    else h.modules[0].pauseMainLoop=fail;
    const before=wolf?h.env.MainLoop.preMainLoop[0]:h.modules[0].preMainLoop;
    assert.doesNotThrow(()=>h.adapter.contextLost());
    h.adapter.contextLost();
    assert.equal(h.shell.state,'paused');
    assert.ok(h.timers.has(5000));
    assert.equal(before(),false);
    await h.adapter.contextRestored();
    assert.equal(h.shell.state,'crashed');
    assert.equal(pauses,1);
    assert.equal(before(),false);
    assert.equal(h.result(),'saved');
    assert.equal(h.snapshots.length,1);
  });
}

test('WolfET reports a fatal error even with an unavailable loop pause hook',async()=>{
  const h=await client('wolfet');
  h.env.MainLoop.pause=()=>{throw Error('loop unavailable');};
  h.env.probe.showError('native stopped');
  assert.equal(h.shell.state,'crashed');
  assert.equal(h.env.MainLoop.preMainLoop[0](),false);
});

for (const rejected of [true,false]) {
  test('Quake III retires pending mount '+(rejected?'rejection':'success')+' on graphics loss',async()=>{
    const h=await client('quake3');
    let finish, mounts=0, callbacks=0, loads=0;
    h.context.framework.mountOwnerFiles=()=>{
      mounts++;
      return new Promise((ok,fail)=>{finish=()=>rejected?fail(Error('aborted mount')):ok();});
    };
    await h.adapter.start();
    h.context.setLoading=()=>{loads++;};
    h.env.SYSC.FS_Startup(()=>{callbacks++;});
    h.adapter.contextLost();
    finish();
    await settle();
    await h.adapter.contextRestored();
    h.env.SYSC.FS_Startup(()=>{callbacks++;});
    h.env.SYS.LoadingDescription();
    h.env.SYS.LoadingProgress(.5);
    await settle();
    assert.equal(h.shell.state,'crashed');
    assert.equal(callbacks,0);
    assert.equal(mounts,1);
    assert.equal(loads,0);
  });
}

test('Quake III still mounts once and notifies the active engine on a normal restart',async()=>{
  const h=await client('quake3');
  let mounts=0, callbacks=0;
  h.context.framework.mountOwnerFiles=async()=>{mounts++;};
  await h.adapter.start();
  for (let i=0;i<2;i++) {
    h.env.SYSC.FS_Startup(error=>{assert.equal(error,null);callbacks++;});
    await settle();
  }
  assert.equal(mounts,1);
  assert.equal(callbacks,2);
});

test('Quake III ignores writable closes from an old script after a startup retry',async()=>{
  const faults={attach:true};
  const h=await client('quake3',faults);
  await assert.rejects(h.adapter.start(),/restore failed/);
  faults.attach=false;
  await h.adapter.start();
  h.events.length=0;
  h.modules[0].onFileWritten(h.context.persistence.root+'/baseq3/q3config.cfg');
  await settle();
  assert.equal(h.events.filter(s=>s==='sync').length,0);
  h.modules[1].onFileWritten(h.context.persistence.root+'/baseq3/q3config.cfg');
  await settle();
  assert.equal(h.events.filter(s=>s==='sync').length,1);
});
