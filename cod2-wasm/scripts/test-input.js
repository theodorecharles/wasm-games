'use strict';
// Offline synthetic input through the actual framework, no engine or browser.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const sha = bytes => require('node:crypto').createHash('sha256').update(bytes).digest('hex');
const read = p => fs.readFileSync(p,'utf8');
const home = require('node:os').homedir();
const frameworkRoot = path.resolve(process.argv[2] || process.env.COD2_WASM_FRAMEWORK_DIR || path.join(home, 'Development/wasm-game-framework'));
const adapterPath = path.resolve(process.argv[3] || path.join(__dirname, '../downstream/worker/game-adapter.js'));
const framework = require(frameworkRoot + '/dist/wasm-game-framework.js');
const workers = [], messages = [], transitions = [], status = [];
const win = new EventTarget(), doc = new EventTarget(), canvas = new EventTarget();
Object.assign(win,{document: doc});
Object.assign(doc,{hidden:false,hasFocus:()=>true});
Object.assign(canvas,{width:1024,height:768,getContext:()=>({transferFromImageBitmap() {}})});
let closed = 0, running = 0;
class Worker {
  constructor() { this.live=true; workers.push(this); assert.equal(++running,1); }
  postMessage({type,event}) {
    assert.ok(this.live);
    if(type==='input') messages.push(Array.from(event));
    else assert.ok(['presented','start'].includes(type));
  }
  frame(active) { this.onmessage({data:{type:'frame', active, bitmap:{width:1024,height:768}}}); }
  terminate() { assert.ok(this.live); --running; this.live=false; }
}
const variant='cod2-mp', shell = {
  framework, variant, elements:{canvas}, log(){}, setLoading(){},
  setStatus(...args){status.push(args);}, setEngineState(...args){transitions.push(args);},
  showLauncher(){transitions.push(['launcher']);}, showRuntime(s){transitions.push([s]);},
  dataClient:{async load(){return {entries:Array.from({length:28},(_,i)=>({
    policy:{name:i+'.iwd',path:'main/'+i+'.iwd',size:1},file:{size:1}}))};}}
};
// Only the size and path contract is needed here. The existing worker tests
// exercise full manifests with the framework's own load and SHA implementation.
const sandbox=vm.createContext({window:win,document:doc,Worker,OffscreenCanvas:class{},
  URL,location:new URL('https://fixture.invalid/?game=cod2-mp'),
  AbortController,setTimeout,clearTimeout,createCod2Audio:()=>({resume(){},close(){++closed;}})});
vm.runInContext(read(adapterPath),sandbox,{filename:'game-adapter.js'});
const adapter=sandbox.WasmGameAdapter;
const key=(down,code,key,repeat=false)=>win.dispatchEvent(Object.assign(
  new Event(down?'keydown':'keyup',{cancelable:true}),{code,key,repeat}));
const button=(i,v)=>pad.buttons[i]=v;
const take=()=>messages.splice(0);
const keyState=()=>take().map(e=>{assert.equal(e[0],0);return [e[1],e[2]]});
const pad={id:'synthetic',mapping:'standard',index:0,axes:[0,0,0,0],buttons:Array(16).fill(0)};
let pads=[pad], poll, now=0;
const manager=framework.createControllerManager({mode:'wasdMouse',navigatorTarget:{getGamepads:()=>pads},
  eventTarget:win,documentTarget:doc,now:()=>now,
  requestAnimationFrame(fn){poll=fn;return 1;},cancelAnimationFrame(){poll=null;},
  onFrame:f=>adapter.controllerFrame(f),onChange:d=>adapter.controllerChanged(d)});
function tick(ms=1000/60){now+=ms;poll(now)}
const turn=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  const first=adapter.start(shell);
  assert.equal(adapter.start(shell),first);
  await turn();
  workers[0].onerror({message:''});
  await assert.rejects(first,/worker stopped/);
  assert.equal(adapter.readEngineState(),'crashed');
  assert.match(transitions.at(-1)[1].message,/worker stopped/);
  assert.equal(closed,1);assert.equal(running,0);
  const retry=adapter.start(shell);
  assert.equal(adapter.start(shell),retry);await turn();
  assert.deepEqual(status.at(-1),['',false]);
  const w=workers[1];
  let discarded=0;
  workers[0].onerror({message:'stale'});
  workers[0].onmessage({data:{type:'frame',bitmap:{close(){++discarded;}}}});
  assert.equal(discarded,1);assert.equal(running,1);
  w.frame(false);await retry;
  button(0,1);manager.start();tick();assert.deepEqual(take(),[]);
  button(0,0);tick();button(0,1);tick();tick();assert.deepEqual(keyState(),[[1,13]]);
  w.frame(true);tick();assert.deepEqual(keyState(),[[0,13]]);
  button(8,1);tick();button(8,0);tick();assert.deepEqual(keyState(),[[1,9],[0,9]]);
  button(0,0);tick();button(0,1);tick();button(0,0);tick();assert.deepEqual(keyState(),[[1,32],[0,32]]);
  const click = { x:550, y:218, targetWidth:640, targetHeight:480, captured:false, inside:true, button:0 };
  adapter.pointerMove(click);
  adapter.pointerButton({...click,pressed:true});
  adapter.pointerButton({...click,pressed:false});
  assert.deepEqual(take(),[], 'capture must not turn the camera or click in game');
  adapter.pointerMove({captured:true,movementX:14,movementY:-7});
  assert.deepEqual(take(),[[1,0,0,14,-7]]);
  const strafe = Object.assign(new Event('keydown',{cancelable:true}), {code:'KeyA',key:'a',ctrlKey:true});
  win.dispatchEvent(strafe);
  assert.ok(strafe.defaultPrevented);
  assert.deepEqual(keyState(),[[1,97]]);
  w.frame(false);
  assert.deepEqual(keyState(),[[0,97]], 'release held movement on menu entry');
  key(false,'KeyA','a');
  adapter.pointerMove({captured:true,movementX:44,movementY:0});
  assert.deepEqual(take(),[]);
  w.frame(true);tick();take();
  // One down and one up even when both input sources own the same symbol.
  button(12,1);tick();key(true,'KeyW','w');
  assert.deepEqual(take().filter(e=>e[0]===0),[[0,1,119,0,0]]);
  button(12,0);tick();key(false,'KeyW','w');assert.deepEqual(keyState(),[[0,119]]);
  key(true,'KeyW','w');button(12,1);tick();key(false,'KeyW','w');
  assert.deepEqual(take().filter(e=>e[0]===0),[[0,1,119,0,0]]);
  // An unrelated controller joining cannot release the active pad.
  pads.push({...pad,id:'other',index:1,buttons:[]});tick();assert.deepEqual(take(),[]);
  pads=[];tick();assert.deepEqual(keyState(),[[0,119]]);
  pads=[pad];tick();assert.deepEqual(take(),[]);
  button(12,0);tick();button(12,1);tick();assert.deepEqual(keyState(),[[1,119]]);
  manager.select('disabled');tick();assert.deepEqual(keyState(),[[0,119]]);
  manager.select('auto');tick();assert.deepEqual(take(),[]);
  button(12,0);tick();button(12,1);tick();key(true,'KeyW','w');take();
  win.dispatchEvent(new Event('blur'));tick();assert.deepEqual(keyState(),[[0,119]]);
  win.dispatchEvent(new Event('focus'));tick();key(true,'KeyW','w',true);
  assert.deepEqual(take(),[]);
  button(12,0);tick();button(12,1);tick();
  doc.hidden=true;doc.dispatchEvent(new Event('visibilitychange'));tick();
  assert.deepEqual(keyState(),[[1,119],[0,119]]);
  doc.hidden=false;doc.dispatchEvent(new Event('visibilitychange'));tick();assert.deepEqual(take(),[]);
  button(12,0);tick();
  // Release blocked directions independently of unrelated fresh input.
  w.frame(false);button(1,1);tick();button(12,1);tick();button(12,0);tick();
  assert.deepEqual(keyState(),[[1,0x40000052],[0,0x40000052]]);
  button(1,0);tick();button(1,1);tick();button(9,1);tick();button(1,0);tick();button(9,0);tick();
  assert.deepEqual(keyState(),[[1,27],[0,27]]);
  pad.axes[2]=1;tick();w.frame(true);tick();tick();assert.deepEqual(take(),[]);
  pad.axes[2]=0;tick();
  for(const hz of [30,60,120,144]){
    pad.axes[2]=1;pad.axes[3]=-1;
    for(let i=0;i<hz;++i)tick(1000/hz);
    const movement=take();
    assert.ok(movement.every(e=>e[0]===1));
    assert.equal(movement.reduce((n,e)=>n+e[3],0),540);
    assert.equal(movement.reduce((n,e)=>n+e[4],0),-540);
  }
  tick(500);assert.deepEqual(take(),[[1,0,0,27,-27]]);
  pad.axes[2]=0.15;pad.axes[3]=0;
  for(let i=0;i<120;i++)tick(1000/120);
  const small=take().reduce((n,e)=>n+e[3],0);assert.equal(small,6);
  manager.stop();
  w.onmessage({data:{type:'error',message:'Fixture renderer stopped'}});
  assert.equal(running,0);assert.equal(closed,2);
  assert.equal(transitions.at(-2)[0],'crashed');
  assert.equal(transitions.at(-2)[1].message,'Fixture renderer stopped');
  key(true,'KeyW','w');assert.deepEqual(take(),[]);
  console.log('PASS controller, key ownership, input release, menu, focus, retry and crash details');
  console.log('PASS 540 units/s at 30/60/120/144 Hz, residual 6, capped at 27 units');
  console.log('framework',sha(read(frameworkRoot+'/dist/wasm-game-framework.js')),'adapter',sha(read(adapterPath)));
})().catch(error=>{console.error(error);process.exitCode=1;});
