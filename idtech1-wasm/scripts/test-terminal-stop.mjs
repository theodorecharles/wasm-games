// Isolated generated control flow, no loader evaluation, game code, network,
// browser, storage, audio device or WebAssembly execution.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { runInContext, createContext } from 'node:vm';
import { checkLoader, linkLoader, packageLoader } from '../wasm/stop-runtime/link.mjs';

const repo = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const framework = process.env.WASM_FRAMEWORK_DIR || resolve(repo, '../../wasm-game-framework');
const dist = process.env.IDTECH1_STOP_DIR || join(repo, 'web/dist');
const read = path => readFileSync(path, 'utf8');
const shellSource = read(join(framework, 'dist/wasm-game-framework.js'));
const adapter = read(join(repo, 'web/game-adapter.js'));
const next = () => new Promise(resolve => setImmediate(resolve));
function part(text, begin, end, inclusive = false) {
  const a = text.indexOf(begin);
  const b = text.indexOf(end, a + begin.length);
  assert.ok(a >= 0 && b > a, begin);
  return text.slice(a, inclusive ? b + end.length : b);
}

// Use the real generated Emscripten control flow without loading a game.
function exits(source) {
  const delivered = [], messages = [];
  const sandbox = createContext({
    Module:{onExit:code=>delivered.push(code)}, keepRuntimeAlive:()=>true,
    ABORT:false, EXITSTATUS:0, runtimeKeepaliveCounter:0, checkUnflushedContent(){}, err:msg=>messages.push(msg),
    ExitStatus:class { constructor(code){this.status=code;} },
    quit_(code,error){throw error;}
  });
  runInContext(part(source,'var _proc_exit=code=>','var maybeExit='),sandbox,{timeout:1000});
  const exit=(status,implicit)=>{
    assert.throws(()=>sandbox.exitJS(status,implicit),e=>e.status===status);
    assert.equal(sandbox.EXITSTATUS,status);
  };
  exit(0,true); // normal return from callMain, still running
  assert.deepEqual(delivered,[]);
  exit(0);
  exit(7);
  assert.deepEqual(delivered,[0,7]);
  assert.deepEqual(messages,[]);
  assert.equal(sandbox.ABORT,false);
  sandbox.Module.onExit=()=>{throw Error('listener failure');};
  exit(1); // still propagates native ExitStatus
  delete sandbox.Module.onExit;
  exit(0);
  assert.equal(messages.length,Number(source.includes('program exited (with status:')));
  sandbox.Module.onExit=code=>delivered.push(code);
  sandbox.keepRuntimeAlive=()=>false;
  exit(2);
  assert.deepEqual(delivered,[0,7,2]);
  assert.equal(sandbox.ABORT,true);
}

async function check(name, source, mode) {
  const sdl1 = name === 'zandronum';
  const asyncify = name !== 'dsda-doom';
  const legacy = mode === 'pause-only';
  const fault = mode === 'cleanup-error';
  const graphics = mode !== 'trap';
  const module = {};
  const syncs = [], warnings = [], timers = [], states = [];
  const actions = new Set();
  const stats = {audio:0, input:0, closes:0, frames:0, resumed:0, rewound:0, removed:0};
  const sockets = [undefined, ...[0,1,2,3].map(readyState=>({
    readyState, closed:0, onopen(){}, onclose(){}, onmessage(){}, onerror(){},
    close() {
      assert.equal(this.onclose, null);
      this.closed++;
      if (fault && !this.readyState) throw Error('socket close');
    }
  }))];
  const sandbox = createContext({
    ABORT:false, Module:module, webSockets:{allocated:sockets}, assert,
    window:{setTimeout:()=>42, clearTimeout(){}, clearInterval(){}},
    document:{documentElement:{dataset:{}},createElement:()=>({
      addEventListener(type,cb){this[type]=cb;}, remove(){actions.delete(this);}
    })},
    runtime:{module, ready:true, state:'gameplay', engineScript:name, launchMode:'single'},
    stats, err(){}, maybeExit(){}, handleException(e){throw e;}, checkStackCookie(){},
    clearTimeout:id=>timers.push(id), safeSetTimeout(){return 1;},
    runAndAbortIfError:fn=>fn(), _asyncify_start_rewind(){}, _asyncify_start_unwind(){},
    SDL:{
      audio:{timer:123,numAudioTimersPending:1,nextPlayTime:0,bufferDurationSecs:1,
        numSimultaneouslyQueuedBuffers:0,queueNewAudioData(){stats.audio++;}},
      audioContext:{currentTime:0, state:'running',close(){
        stats.closes++;
        return fault ? Promise.reject(Error('audio close')) : Promise.resolve();
      }},
      events:[],flushEventsToHandler(){stats.input++;}
    }
  });
  const run = text=>runInContext(text,sandbox,{timeout:1000});
  run(shellSource);
  run(part(adapter,'function cancelMenuGesture()', '\n  function pointerButton(')
    + part(adapter,'function stopQuality()', '\n  function updateQuality(')
    + part(adapter,'function reportTrap(', '\n  async function start('));
  run([
    part(source,'var callUserCallback=', 'finally{maybeExit()}};',true),
    'var MainLoop={func:1, scheduler:1, currentlyRunningMainloop:0, preMainLoop:[],postMainLoop:[],'
      + part(source,'pause(){MainLoop.scheduler=null;', ',resume(){') + ',resume(){stats.resumed++;},'
      + part(source,'runIter(func){',',nextRAF:') + '};',
    'var FS={syncFSRequests:0,' + part(source,'syncfs(populate,callback){',',mount(type,opts,mountpoint)') + '};',
    'var IDBFS={' + part(source,'syncfs:(mount,populate,callback)',',quit:()=>') + '};',
    sdl1 ? '' : 'var JSEvents={eventHandlers:[1,2],deferredCalls:[1],_removeHandler(){stats.removed++;JSEvents.eventHandlers.pop();},'
      + part(source,'removeAllEventListeners(){while(JSEvents.',',inEventHandler:') + '};',
    asyncify ? 'var Asyncify={state:0, State:{Normal:0,Rewinding:1,Unwinding:2},exportCallStack:[],sleepCallbacks:[],'
      + 'allocateData(){return 1;},doRewind(){stats.rewound++;Asyncify.currData=null;},'
      + part(source,'handleSleep(startAsync){',',handleAsync:') + '};' : '',
    sdl1 ? part(source,'var sleepCallback=()=>{SDL.audio?.queueNewAudioData?.()', 'SDL.audio.audioOutput=new Audio;')
      + 'SDL.receiveEvent=({' + part(source,'receiveEvent(event){',',lookupKeyCodeForEvent(') + '}).receiveEvent;' : '',
    legacy ? 'Module.pauseMainLoop=MainLoop.pause;' :
      part(source,'Module["pauseMainLoop"]=MainLoop.pause;', 'MainLoop.init();')
  ].join('\n'));
  const native = sandbox.MainLoop;
  const caller = sandbox.SDL.audio.caller;
  native.runIter(()=>stats.frames++);
  assert.equal(stats.frames,1);
  if (sdl1) {
    caller();
    sandbox.SDL.receiveEvent({type:'resize'});
    assert.equal(stats.audio,1);
    assert.equal(stats.input,1);
  }
  let wake;
  if (asyncify) sandbox.Asyncify.handleSleep(fn=>{wake=fn;});
  if (fault) native.pause=()=>{throw Error('native pause');};
  const fs=sandbox.FS;
  Object.assign(fs,{
    root:{mount:{type:sandbox.IDBFS}}, filesystems:{IDBFS:sandbox.IDBFS},
    getMounts:m=>[m], mkdirTree(){},mount(){}
  });
  Object.assign(sandbox.IDBFS,{
    getLocalSet(m,cb){cb(null,'local');},
    getRemoteSet(m,cb){cb(null,'remote');},
    reconcile(src,dst,cb){
      if(src==='remote') return cb(null);
      assert.equal(dst,'remote');
      syncs.push({aborted:sandbox.ABORT,cb});
    }
  });
  const persistence=sandbox.WasmGameFramework.createPersistenceManager({
    autoSave:false,intervalMs:0,requestDurability:false
  });
  sandbox.runtime.persistence=await persistence.attach(fs);
  const context={
    elements:{console:{before(el){actions.add(el);}},loadingStatus:{setAttribute(){}}},
    setEngineState(state){states.push(state);if(state==='crashed') persistence.discard();},
    showLoading(){states.push('loading');},setLoading(){},log(e){warnings.push(String(e));}
  };
  sandbox.failRuntime(context,'interruption',graphics);
  sandbox.failRuntime(context,'late duplicate',graphics);
  if(!legacy) module.idTech1StopRuntime(assert.fail);
  assert.equal(sandbox.runtime.module,null);
  assert.equal(sandbox.ABORT,!legacy);
  if(!fault) assert.equal(native.scheduler,null);
  if(asyncify) {
    wake();
    assert.equal(stats.rewound,Number(legacy));
    assert.equal(stats.resumed,Number(legacy));
    for(const socket of sockets.slice(1)) {
      assert.equal(socket.closed,Number(!legacy && socket.readyState < 2));
      if(!legacy) for(const key of ['onopen','onmessage','onclose','onerror']) assert.equal(socket[key],null);
    }
  }
  native.runIter(()=>stats.frames++);
  sandbox.callUserCallback(()=>stats.frames++);
  assert.equal(stats.frames,legacy?3:1);
  if(sdl1) {
    caller();
    sandbox.SDL.receiveEvent({type:'resize'});
    for(const fn of sandbox.Asyncify.sleepCallbacks) fn();
    assert.equal(stats.audio,legacy?3:1);
    assert.equal(stats.input,legacy?2:1);
    assert.equal(stats.closes,Number(!legacy));
    assert.deepEqual(timers,legacy?[]:[123]);
  } else {
    assert.equal(stats.removed,legacy?0:2);
    assert.equal(sandbox.JSEvents.deferredCalls.length,Number(legacy));
  }
  await next();
  assert.equal(syncs.length,1);
  assert.equal(syncs[0].aborted,!legacy);
  if(fault) {
    assert.ok(warnings.includes('Error: native pause'));
    if (sdl1) assert.ok(warnings.includes('Error: audio close'));
    if (asyncify) assert.ok(warnings.includes('Error: socket close'));
  }
  if(mode==='retry') {
    syncs.shift().cb(new Error('storage interrupted'));
    await next();
    assert.equal(persistence.status().attached,1);
    Array.from(actions).find(b=>b.textContent==='Retry save').click();
    await next();
    assert.equal(syncs.length,1);
    assert.equal(syncs[0].aborted,true);
  }
  syncs.shift().cb(null);
  await next();
  assert.equal(fs.syncFSRequests,0);
  if(graphics) {
    assert.deepEqual(states,['loading','paused']);
    assert.equal(persistence.status().attached,1);
    assert.ok(Array.from(actions).some(b=>b.textContent==='Return to launcher'));
  } else {
    assert.deepEqual(states,['loading','crashed']);
    assert.equal(persistence.status().attached,0);
  }
}

for(const name of ['crispy-doom','crispy-heretic','crispy-hexen','dsda-doom','zandronum']){
  const file=name+'.js';
  const input=read(join(dist,file));
  // Packaging also supports a prior browser build. Run its transformation
  // in memory if the source is still the original generated loader.
  const source=packageLoader(input,file);
  assert.equal(source,packageLoader(source,file));
  exits(source);
  assert.throws(()=>checkLoader(source.replace('if(!implicit&&keepRuntimeAlive())','if(true)'),file),/Review changed/);
  assert.throws(()=>checkLoader(source.replace('exitJS(ret,true)','exitJS(ret)'),file),/Review changed/);
  checkLoader(source,file);
  assert.throws(()=>linkLoader(source,file),/Already linked|Unexpected/);
  assert.throws(()=>checkLoader(source.replace('var ABORT=false;','var exited=false;'),file),/Review changed/);
  for(const mode of ['pause-only','loss','trap','retry','cleanup-error']) await check(name,source,mode);
  console.log(file,'passed explicit and implicit exit, pause-only comparison, graphics loss, trap, save retry and cleanup exception.');
}
console.log('25 isolated loader checks passed. Pending Asyncify rewind reproduced on four legacy controls and blocked on their replacements.');
