import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import regression from './adapter-regressions.js';

const source = fs.readFileSync(new URL('../web/game-adapter.js',import.meta.url),'utf8');
const recipe = {hl2:'steam-legacy-loose-v1', portal:'steam-portal-legacy-shaders-v1',
  lostcoast:'steam-lostcoast-legacy-base-v1', episodic:'steam-episodes-legacy-base-v1', ep2:'steam-episodes-legacy-base-v1'};

function element() {
  return {style:{},children:[],listeners:{},setAttribute(){},
    append(...children) { children.forEach(child=>this.appendChild(child)); },
    appendChild(child) { child.parent=this; this.children.push(child); },
    remove() { this.parent.children = this.parent.children.filter(c=>c!==this); },
    addEventListener(type,listener) { this.listeners[type]=listener; },
    removeEventListener(type) { delete this.listeners[type]; },
    click(isTrusted=true) { this.listeners.click({isTrusted}); }};
}

async function setup(game='ep2', clock=true) {
  const canvas = {width:1280,height:720}, runtime=element(), dataset={}, events=new EventTarget();
  const doc = Object.assign(new EventTarget(),{activeElement:canvas,documentElement:{dataset},
    createElement:element,querySelector:()=>canvas,getElementById:id=>id==='runtime' ? runtime : null});
  const heap = new Int32Array(new SharedArrayBuffer(16384));
  const frames = new Int32Array(new SharedArrayBuffer(4));
  const stat = {terminated:0, writes:0, dirty:false};
  const app = regression.fixture(source,{variants:{[game]:{version:recipe[game]}}},{
    events, document:doc, recipe:recipe[game], owner:{[game+'/gameinfo.txt']:'ok'},
    native:{sourceWasmRuntime:'pthread-side-module-v1',HEAP32:heap,HEAPU8:new Uint8Array(heap.buffer),
      PThread:{terminateAllThreads(){stat.terminated++;}}},
    onMain(mod) {
      heap.set([0x53574231,1,16,512,0,0,0,0],16);
      assert.ok(mod.sourceWasmBridgeReady(64,8224,1));
    }
  });
  const root='/save/'+game, path=root+'/save/slot.sav';
  app.context.variant=game;
  app.context.framework.createQualityController=()=>({
    start(){}, stop(){}, setEnabled(){}, setProfile(){}, setTargetFps(){}
  });
  app.context.persistence={root,async attach(FS) {
    FS.mkdirTree(root+'/save');
    FS.writeFile(path,'committed');
  },status:()=>({attached:1,mounts:[{initialized:true,supported:true,dirty:stat.dirty}]}),
  discard(){}, async save(){stat.writes++;return [true];}};
  await app.init();
  await app.start();
  const mod=app.modules[0];
  let sequence=0, time=0;
  function state(value) {assert.ok(mod.sourceWasmState(++sequence,value,value===3?1:0));}
  function tick(ms) {time+=ms;app.tick(ms);}
  function seconds(n) {for(let i=0;i<n;i++) tick(1000);}
  function accept(stamp=time) {mod.sourceWasmMenuTarget({kind:'loadAccepted',stamp});}
  function restore() {accept();state(1);}
  const prompt=()=>runtime.children.find(c=>c.id==='source-restore-help');
  const stop=()=>prompt().children[2];
  const attachClock=()=>assert.ok(mod.sourceWasmFrameClock(frames.buffer));
  if (clock) attachClock();
  state(2);
  return { ...app, mod, stat, doc, canvas, frames, events, dataset, attachClock, tick, seconds, accept,
    restore, state, prompt, stop, saved:()=>mod.FS.persisted(root)[path] };
}

for(const game of Object.keys(recipe)) test(game+' a delayed restore never triggers a reset or a write',async()=>{
  const h=await setup(game);
  h.restore();
  h.seconds(59);
  assert.equal(h.prompt(),undefined);
  h.seconds(1);
  assert.equal(h.dataset.sourceRestoreState,'delayed');
  const old=h.stop();
  h.seconds(180);
  assert.equal(h.stop(),old);
  assert.equal(h.stat.terminated,0);
  assert.equal(h.adapter.readEngineState(),'loading');
  assert.equal(h.logs.filter(line=>line.includes('without a completed frame')).length,1);
  old.click(false);
  assert.equal(h.stat.terminated,0);
  h.prompt().children[1].click();
  h.seconds(60);
  assert.equal(h.prompt(),undefined);
  h.seconds(1);
  old.click();
  assert.equal(h.stat.terminated,0);
  const button=h.stop();
  button.click(); button.click();
  assert.equal(h.stat.terminated,1);
  assert.equal(h.adapter.readEngineState(),'crashed');
  assert.equal(h.stat.writes,0);
  assert.equal(h.saved(),'committed');
  assert.equal(h.timers.length,0);
  assert.equal(h.prompt(),undefined);
  assert.equal(h.dataset.sourceRestoreIdleMs,undefined);
});

test('startup, fresh maps, expired approvals and active gameplay never display a stop control',async()=>{
  const h=await setup();
  for(const stamp of [null,10000,NaN,-900000]) {
    if (stamp!==null) h.accept(stamp);
    h.state(1); h.seconds(180);
    assert.equal(h.dataset.sourceRestoreState,undefined);
    h.state(2);
  }
  h.accept();h.state(3);h.state(1);h.seconds(120);
  assert.equal(h.prompt(),undefined);
  h.state(4);h.restore();h.seconds(60);
  const stale=h.stop();
  h.state(3);stale.click();h.seconds(180);
  assert.equal(h.stat.terminated,0);
  assert.equal(h.adapter.readEngineState(),'gameplay');
  assert.equal(h.prompt(),undefined);
  assert.equal(h.timers.length,0);
});

test('a missing clock, real progress, counter wrap or a resumed worker cancels the warning',async()=>{
  const h=await setup('ep2',false);
  h.restore(); h.seconds(120);
  assert.equal(h.dataset.sourceRestoreState,'no-clock');
  assert.equal(h.prompt(),undefined);
  h.attachClock();
  h.frames[0]=-1;
  h.seconds(60);
  assert.equal(h.prompt(),undefined);
  h.seconds(1);
  const stale=h.stop();
  Atomics.add(h.frames,0,1);
  stale.click();
  assert.equal(h.stat.terminated,0);
  assert.equal(h.prompt(),undefined);
  for(let i=0;i<12;i++){
    h.seconds(40);
    Atomics.add(h.frames,0,1);
    h.tick(1000);
    assert.equal(h.prompt(),undefined);
  }
  h.seconds(60);
  assert.ok(h.prompt());
  Atomics.add(h.frames,0,1);
  h.tick(1000);
  assert.equal(h.prompt(),undefined);
  h.state(3);
  assert.equal(h.timers.length,0);
});

test('hidden, unfocused and suspended tabs start a new visible observation interval',async()=>{
  const h=await setup();
  h.restore();h.seconds(50);h.tick(120000);h.seconds(12);
  assert.equal(h.prompt(),undefined);
  h.doc.hidden=true;
  h.doc.dispatchEvent(new Event('visibilitychange'));
  h.seconds(150);
  assert.equal(h.dataset.sourceRestoreState,'background');
  h.doc.hidden=false; h.doc.hasFocus=()=>false;
  h.seconds(100);
  h.doc.hasFocus=()=>true;
  h.seconds(60);
  assert.equal(h.prompt(),undefined);
  h.seconds(1);
  const stale=h.stop();
  h.events.dispatchEvent(new Event('blur'));
  stale.click();
  assert.equal(h.stat.terminated,0);
  h.seconds(61);assert.ok(h.prompt());
  h.state(6);assert.equal(h.prompt(),undefined);
  assert.equal(h.timers.length,0);
});

test('capture, incomplete writes, stale callbacks and unconfirmed storage block stopping',async()=>{
  const h=await setup();
  h.restore();h.seconds(60);
  const button=h.stop();
  h.doc.pointerLockElement=h.canvas;
  button.click();h.tick(1000);assert.equal(button.disabled,true);
  h.doc.pointerLockElement=null;h.tick(1000);
  assert.equal(button.disabled,false);
  h.stat.dirty=true;
  button.click();h.tick(1000);assert.equal(button.disabled,true);
  h.stat.dirty=false;h.tick(1000);
  assert.equal(button.disabled,false);
  assert.ok(h.mod.sourceWasmSaveEvent(3,0,1,'save/slot.sav'));
  button.click();h.tick(1000);
  assert.equal(button.disabled,true);
  assert.equal(h.stat.terminated,0);
  assert.equal(h.stat.writes,0);
  assert.equal(h.saved(),'committed');
  h.state(2);h.restore();h.seconds(60);
  button.click();assert.equal(h.stat.terminated,0);
  assert.equal(h.stop().disabled,true);
});

test('out-of-order completion and active writes do not expose stop before commit',async()=>{
  const h=await setup();
  let finish;
  h.context.persistence.save=()=>new Promise(resolve=>{finish=resolve;});
  h.restore();h.seconds(60);
  const button=h.stop();
  assert.ok(h.mod.sourceWasmSaveEvent(9,1));
  assert.equal(h.adapter.persistenceStatus().state,'idle');
  button.click(); h.tick(1000);
  assert.equal(button.disabled,true);
  assert.ok(h.mod.sourceWasmSaveEvent(9,0,0,'save/slot.sav'));
  await new Promise(resolve=>setImmediate(resolve));
  button.click();
  assert.equal(h.stat.terminated,0);
  finish([true]);
  await new Promise(resolve=>setImmediate(resolve));
  h.tick(1000);
  assert.equal(button.disabled,false);
  assert.equal(h.adapter.persistenceStatus().committedGeneration,9);
  button.click();
  assert.equal(h.stat.terminated,1);
});
