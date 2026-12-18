import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import vm from 'node:vm';
import { createQ4ManagedNetwork } from './q4-managed-network.mjs';
import { publicPathRuntime, withQ4ManagedManifest } from './public-path-runtime.mjs';

const read = file => readFileSync(file, 'utf8');
const script = name => new URL('../site/' + name, import.meta.url);
const options = {managedQuake4:true};
const rawAdapter = read(script('game-adapter.js'));
const rawWorker = read(process.env.IDTECH4_WORK_ROOT
  ? join(process.env.IDTECH4_WORK_ROOT, 'openq4/build/web/q4-worker.js')
  : new URL('../.work/openq4/build/web/q4-worker.js', import.meta.url));
const adapter = publicPathRuntime('game-adapter.js', rawAdapter, options);
const worker = publicPathRuntime('q4-worker.js', rawWorker, options);
const match = {state: 'running', protocol: '2.41', gameType: 'DM', map: 'fixture', connect: '127.0.0.1:28004'};

function sockets() {
  const all = [];
  class Socket {
    readyState = 0;
    bufferedAmount = 0;
    sent = [];
    constructor(url) { this.url = url; all.push(this); }
    ready() { this.readyState = 1; this.onopen(); }
    send(bytes) { assert.equal(this.readyState, 1); this.sent.push(bytes); }
    emit(bytes) { this.onmessage({data: bytes.buffer}); }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  return {Socket, all};
}

function fixture() {
  const {Socket, all} = sockets();
  const events = [];
  const bridge = createQ4ManagedNetwork({
    pageUrl: 'https://fixture.invalid/alias/q4-worker.js?relay=ignored', WebSocket: Socket,
    onClose() { events.push('closed'); }, onError() { events.push('error'); }
  });
  return {bridge, events, all};
}

test('One lazy native port copies packets and drops stale callbacks after a deliberate reopen', () => {
  const {bridge, events, all} = fixture();
  const h = bridge.open();
  assert.ok(h > 0 && h <= 0x7fffffff);
  assert.equal(bridge.open(), 0);
  const heap = new Uint8Array([9,1,2,3,8]);
  for (const bad of [new Uint8Array(0), new Uint8Array(16385), [42]]) assert.equal(bridge.send(h,bad), false);
  assert.equal(all.length, 0);
  assert.ok(bridge.send(h, heap.subarray(1,4)));
  const socket = all[0];
  assert.equal(socket.url, 'wss://fixture.invalid/alias/api/quake4/relay');
  assert.equal(socket.binaryType, 'arraybuffer');
  heap.fill(8);
  assert.ok(bridge.send(h, heap.subarray(4)));
  assert.equal(socket.sent.length, 0);
  socket.ready();
  assert.ok(bridge.send(h, heap.subarray(0,2)));
  heap.fill(0);
  assert.deepEqual(socket.sent.map(b=>Array.from(b)), [[1,2,3],[8],[8,8]]);
  socket.onmessage({data: 'text'});
  socket.emit(new Uint8Array(16385));
  socket.emit(new Uint8Array(20));
  socket.emit(new Uint8Array([1,2,3]));
  assert.equal(bridge.receive(h,heap.subarray(1,4)), 3);
  assert.deepEqual(Array.from(heap), [0,1,2,3,0]);
  const stale = [socket.onclose, socket.onerror, socket.onmessage];
  bridge.close(h);
  assert.equal(socket.readyState, 3);
  const other = bridge.open();
  assert.notEqual(other,h);
  assert.equal(bridge.send(h, heap), false);
  assert.ok(bridge.send(other,heap));
  for (const event of stale) event({data: heap.buffer});
  assert.equal(bridge.receive(other,heap), 0);
  assert.deepEqual(events, []);
  bridge.closeAll();
  assert.equal(all[1].readyState, 3);
  assert.equal(bridge.open(), 0);
});

test('Queues are bounded by bytes, packets and WebSocket backpressure', () => {
  for (const size of [1,16384]) {
    const {bridge, all} = fixture();
    const h = bridge.open();
    const packet = new Uint8Array(size);
    const max = Math.min(128,1048576 / size);
    for (let i=0; i<max; ++i) assert.ok(bridge.send(h,packet));
    assert.equal(bridge.send(h,packet),false);
    const socket = all[0];
    socket.ready();
    assert.equal(socket.sent.length,max);
    socket.bufferedAmount=1048576;
    assert.equal(bridge.send(h,packet),false);
    for (let i=0;i<=max;++i) socket.emit(packet);
    for (let i=0;i<max;++i) assert.equal(bridge.receive(h,packet),size);
    assert.equal(bridge.receive(h,packet),0);
    bridge.closeAll();
  }
});

test('Unexpected socket errors are surfaced once and stale handles cannot send', () => {
  for (const mode of ['error','closed']) {
    const {bridge,events,all} = fixture();
    const h=bridge.open();
    assert.ok(bridge.send(h,Uint8Array.of(1)));
    const {onerror,onclose}=all[0];
    if(mode==='error') onerror();
    onclose();
    assert.deepEqual(events,[mode]);
    assert.equal(bridge.send(h,Uint8Array.of(1)),false);
  }
  assert.throws(()=>createQ4ManagedNetwork({pageUrl:'file:///q4-worker.js', WebSocket:class {}}));
});

async function launcher({variant='quake4-mp', enabled=true, playerName='Test Name', reply=match, status=200, prefix='/nested/game/'}={}) {
  const events=[], messages=[], requests=[];
  let submit, transfers=0, instanceWorker, now=100, focused=true;
  const listeners=new Map(), captures=[];
  const publicUrl = path => prefix + path.slice(1);
  const document = {
    location:{search:'?managedMultiplayer=true'}, documentElement:{dataset:{}},
    hasFocus:()=>focused, visibilityState:'visible', addEventListener(type,fn){listeners.set(type,fn);}
  };
  const sandbox = {
    URLSearchParams, document, AbortSignal, performance:{now:()=>now},
    Worker: class {
      constructor(url){ events.push('worker'); this.url=url; instanceWorker=this; }
      postMessage(message){ messages.push(message); }
      terminate(){}
    },
    async fetch(path, options) {
      if (path === publicUrl('/wasm-game-data.json')) return {
        ok:true,json:async()=>({variants:{[variant]:{files:[]}}})
      };
      events.push('wake');
      requests.push({path,options});
      assert.equal(transfers,0);
      assert.equal(messages.length,0);
      if (reply instanceof Error) throw reply;
      return {ok:status===200,status,json:async()=>reply};
    }
  };
  vm.runInNewContext(adapter,sandbox);
  const context={
    variant,config:{managedMultiplayer:enabled,persistence:{}},
    framework:{publicUrl,createQualityController:()=>({setEnabled(){},setTargetFps(){},stop(){},start(){},setProfile(){}}),
      createOwnerDataSet:policy=>({...policy,policies:policy.files})},
    persistence:{namespace:variant,root:'/save/'+variant},
    dataClient:{async load(){events.push('data');return {entries:[]};}},
    elements:{
      canvas:{addEventListener(){},transferControlToOffscreen(){transfers++;return {};}},
      form:{addEventListener(type,fn){if(type==='submit')submit=fn;}},play:{}
    },
    preferences:{values:()=>({playerName,qualityProfile:'balanced'})},
    setEngineState(state,options){ if(options?.capture) captures.push({state,event:options.event}); },
    showRuntime(){}, setLoading(){}, showLoading(){}, shell:{resumeAudio(){}}
  };
  const instance=sandbox.WasmGameAdapter;
  await instance.init(context);
  submit?.({isTrusted:true});
  return {events,requests,messages,captures,
    emit:data=>instanceWorker.onmessage({data}), advance:ms=>{now+=ms;},
    focus:value=>{focused=value;}, dispatch:(type,event)=>listeners.get(type)(event),
    hasSubmit:!!submit,get transfers(){return transfers;},
    start:()=>instance.start(context),instance};
}

test('Wake failure prevents transfer and worker startup',async()=>{
  for(const reply of [null,{}, {...match,state:'sleeping'}, {...match,map:''},
      {...match,connect:'127.0.0.1:28005'}, {...match,protocol:'2.40'},
      {...match,gameType:'CTF'},new Error('offline')]){
    const launch=await launcher({reply});
    await assert.rejects(launch.start(),/not ready|offline/);
    assert.equal(launch.transfers,0);
    assert.deepEqual(launch.events,['data','wake']);
    assert.equal(launch.instance.readCaptureIntent(),false);
  }
  for(const status of [401,503]) {
    const launch=await launcher({status});
    await assert.rejects(launch.start(),new RegExp('HTTP '+status));
    assert.equal(launch.transfers,0);
  }
});

async function boot(message, origin='https://fixture.invalid', prefix='/nested/game/') {
  const {Socket,all}=sockets();
  const events=[], posts=[];
  const root=origin+prefix;
  let args;
  const sandbox={
    URL,Uint8Array,ArrayBuffer,WebSocket:Socket,performance:{now:()=>0},
    MainLoop:{requestAnimationFrame(){}}, location:{href:root+'q4-worker.js?relay=ignored'},
    postMessage:message=>posts.push(message),
    async fetch(url){
      assert.ok(url.startsWith(root+'baseoq4/'));
      return {ok:true,blob:async()=>({})};
    },
    importScripts(url){
      if(new URL(url,root).href===root+'shared-shell/wasm-game-framework.js'){
        sandbox.WasmGameFramework={version:'0.9.6',createPersistenceManager:()=>({
          async attach(){events.push('restore');},async save(){events.push('save');}
        })};
        return;
      }
      assert.equal(url,root+'openQ4-client_wasm32.js');
      const mod=sandbox.Module;
      mod._ID4WASM_BrowserPreferences=()=>1;
      mod.callMain=argv=>{events.push('main');args=Array.from(argv);};
      mod.onRuntimeInitialized();
    }
  };
  sandbox.self=sandbox;
  vm.runInNewContext(worker,sandbox);
  sandbox.onmessage({data:message});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(events,['restore','main'],JSON.stringify(posts));
  assert.equal(all.length,0);
  return {args, bridge:sandbox.Module.q4ManagedNetwork, mod:sandbox.Module, sandbox, all, posts};
}

test('Managed startup waits for wake and restore, connects only to the fixed relay, cleans up on loss',async()=>{
  for(const [origin,prefix] of [['https://fixture.invalid','/nested/game/'],['http://fixture.invalid','/']]){
    const l=await launcher({prefix});
    assert.ok(l.hasSubmit);
    await l.start();
    assert.deepEqual(l.events,['data','wake','worker']);
    const [{path,options}]=l.requests;
    assert.equal(path,prefix+'api/quake4/wake');
    assert.equal(options.method,'POST');
    assert.equal(options.mode,'same-origin');
    assert.equal(options.cache,'no-store');
    assert.equal(options.redirect,'error');
    assert.equal(options.headers['Content-Type'],'application/json');
    assert.equal(options.body,'{}');
    assert.equal(l.messages[0].managedMultiplayer,true);
    const {args,bridge,all,sandbox,posts}=await boot(l.messages[0],origin,prefix);
    assert.equal(args[args.indexOf('com_nextGameModule')+1],'game_mp');
    assert.equal(args[args.indexOf('ui_name')+1],'Test Name');
    assert.deepEqual(args.slice(-8),['+set','si_gameType','DM','+set','net_serverDedicated','0','+connect','127.0.0.1:28004']);
    assert.equal(args.filter(arg=>arg==='+connect').length,1);
    const h=bridge.open();
    assert.ok(bridge.send(h,Uint8Array.of(1)));
    assert.equal(all[0].url,origin.replace(/^http/,'ws')+prefix+'api/quake4/relay');
    sandbox.onmessage({data:{type:'renderer-lost'}});
    assert.equal(all[0].readyState,3);
    assert.equal(posts.filter(p=>p.type==='error').length,0);
  }
});

test('Ordinary MP and SP stay offline even with a query toggle. Doom 3 keeps its own managed wake',async()=>{
  for (const [variant,enabled] of [['quake4-mp',false],['quake4-mp','true'],['quake4',true]]) {
    const l=await launcher({variant,enabled});
    assert.equal(l.hasSubmit,false);
    await l.start();
    assert.deepEqual(l.events,['data','worker']);
    assert.equal(l.messages[0].managedMultiplayer,undefined);
    const {bridge,args}=await boot({...l.messages[0],...(variant==='quake4'?{managedMultiplayer:true}:{})});
    assert.equal(bridge,undefined);
    assert.equal(args.includes('+connect'),false);
    assert.equal(args[args.indexOf('com_nextGameModule')+1],variant==='quake4'?'game_sp':'game_mp');
  }
  const d=await launcher({variant:'doom3-mp',enabled:true,reply:{state:'running',connect:'127.0.0.1:27666'}});
  await d.start();
  assert.equal(d.requests[0].path,'/nested/game/api/doom3/wake');
  assert.equal(d.messages[0].managedMultiplayer,true);
});

test('Pending datagrams survive WebAssembly heap growth, and a failed opening flush closes the port once',()=>{
  const {bridge,all,events}=fixture();
  const h=bridge.open();
  const memory=new WebAssembly.Memory({initial:1,maximum:2});
  const packet=new Uint8Array(memory.buffer,10,3);
  packet.set([4,5,6]);
  assert.ok(bridge.send(h,packet));
  memory.grow(1);
  assert.equal(packet.byteLength,0);
  all[0].ready();
  assert.deepEqual(Array.from(all[0].sent[0]),[4,5,6]);
  bridge.close(h);
  const next=bridge.open();
  assert.ok(bridge.send(next,Uint8Array.of(5)));
  all[1].send=()=>{throw new Error('mock closed during flush');};
  all[1].ready();
  assert.equal(all[1].readyState,3);
  assert.deepEqual(events,['error']);
});

test('Worker cleanup distinguishes native shutdown and explicit reconnect from unexpected disconnection',async()=>{
  for(const end of ['exit','abort','close','error']){
    const l=await launcher();
    await l.start();
    const {bridge,all,mod,posts}=await boot(l.messages[0]);
    let h=bridge.open();
    assert.ok(bridge.send(h,Uint8Array.of(1)));
    bridge.close(h);
    h=bridge.open();
    assert.ok(bridge.send(h,Uint8Array.of(2)));
    assert.equal(posts.filter(p=>p.type==='error').length,0);
    if(end==='exit')mod.onExit(0);
    if(end==='abort')mod.onAbort('mock abort');
    if(end==='close')all[1].onclose();
    if(end==='error')all[1].onerror();
    assert.equal(all[1].readyState,3);
    assert.equal(bridge.open(),0);
    assert.equal(posts.filter(p=>p.type==='error').length,end==='exit'?0:1);
  }
});

test('Managed launch is opt-in at build time. Only the dedicated manifest variant changes',()=>{
  const raw = read(script('wasm-game.json'));
  const expected = JSON.parse(raw);
  assert.equal(expected.variants['quake4-mp'].managedMultiplayer, undefined);
  expected.variants['quake4-mp'].managedMultiplayer = true;
  const output = withQ4ManagedManifest(raw);
  assert.deepEqual(JSON.parse(output), expected);
  assert.throws(()=>withQ4ManagedManifest(output), /manifest input/);
  assert.throws(()=>withQ4ManagedManifest(raw.replace('"quake4-mp"', '"other"')), /manifest input/);
  for (const [name,source] of [['game-adapter.js',rawAdapter],['q4-worker.js',rawWorker]]) {
    const ordinary = publicPathRuntime(name,source);
    assert.doesNotMatch(ordinary,/q4ManagedNetwork|api\/quake4\/wake|api\/quake4\/relay/);
    for (const opt of [false,'true',0,1,null]) {
      assert.equal(publicPathRuntime(name,source,{managedQuake4:opt}), ordinary);
    }
    const managed = publicPathRuntime(name,source,options);
    assert.notEqual(managed,ordinary);
    assert.throws(()=>publicPathRuntime(name,managed,options));
  }
  assert.throws(()=>publicPathRuntime('q4-worker.js',rawWorker.replace('com_nextGameModule','other'),options),
    /module selector/);
  assert.throws(()=>publicPathRuntime('game-adapter.js',rawAdapter.replace('selectedPolicy(', 'other('),options),
    /integration point/);
});

async function arena(options) {
  const l=await launcher(options);
  await l.start();
  l.instance.inputCaptureChanged(true);
  const state=(value,inputMode,resumeAvailable=false)=>{
    l.emit({type:'engine-state',state:value,inputMode,resumeAvailable});
  };
  state('loading','connecting');
  state('menu','menu');
  l.instance.inputCaptureChanged(false);
  state('gameplay','gameplay');
  state('paused','menu');
  l.captures.length=0;
  const pointer=(pressed, props={})=>{
    const event={type:pressed?'pointerdown':'pointerup',isTrusted:true,pointerId:17,...props};
    l.instance.pointerButton({button:props.button||0,pressed,x:253,y:157},event);
    return event;
  };
  return {...l,state,pointer};
}

test('Managed Join and Ready restore capture only upon confirmed gameplay after button release',async()=>{
  for(const resume of [false,true]){
    const l=await arena();
    l.state('paused','menu',resume);
    l.pointer(true);
    l.advance(85);
    if(resume)l.state('paused','menu',false);
    l.advance(55);
    const event=l.pointer(false);
    assert.equal(l.captures.length,0);
    l.state('paused','menu',false);
    assert.equal(l.captures.length,0);
    l.advance(120);
    l.state('gameplay','gameplay');
    assert.equal(l.captures.length,1);
    assert.equal(l.captures[0].state,'gameplay');
    assert.equal(l.captures[0].event,event);
    l.state('gameplay','gameplay');
    assert.equal(l.captures.length,1);
  }
});

test('Early gameplay preserves pointer-up capture intent. Native resume confirmation consumes only one request',async()=>{
  const l=await arena();
  l.pointer(true);
  l.advance(85);
  l.state('gameplay','gameplay');
  l.advance(55);
  l.pointer(false);
  assert.equal(l.instance.readCaptureIntent(),true);
  assert.equal(l.captures.length,0);
  const a=await arena();
  a.pointer(true);
  const event=a.pointer(false);
  a.state('paused','menu',false);
  a.emit({type:'capture-intent',action:'resume'});
  assert.equal(a.captures.length,1);
  assert.equal(a.captures[0].event,event);
  a.state('gameplay','gameplay');
  assert.equal(a.captures.length,1);
});

test('Ordinary Quake 4 and SP do not use the managed menu fallback',async()=>{
  for(const variant of ['quake4','quake4-mp']){
    const l=await arena({variant,enabled:false});
    l.pointer(true);
    l.pointer(false);
    l.state('gameplay','gameplay');
    assert.equal(l.captures.length,0);
  }
});

test('Failed, stale or unmatched gestures do not recapture from a managed pause menu',async()=>{
  for(const mode of ['untrustedDown','untrustedUp','differentPointer','rightButton','cancel','expired','blur','submenu']){
    const l=await arena();
    l.state('paused','menu',true);
    const button=mode==='rightButton'?2:0;
    l.pointer(true,{isTrusted:mode!=='untrustedDown',button});
    if(mode==='cancel') l.dispatch('pointercancel',{});
    l.pointer(false,{isTrusted:mode!=='untrustedUp',pointerId:mode==='differentPointer'?21:17,button});
    if(mode==='blur')l.focus(false);
    if(mode==='expired')l.advance(1001);
    if(mode==='submenu')l.state('menu','menu');
    l.state('gameplay','gameplay');
    assert.equal(l.captures.length,0,mode);
  }
});

test('Managed gameplay forwards the F3 down/up pair and blocks browser Find only on the focused play surface',async()=>{
  for (const mode of ['match','menu','unfocused','ordinary','single','modified','text']){
    const l=await arena({variant:mode==='single'?'quake4':'quake4-mp',enabled:mode!=='ordinary'});
    if(mode!=='menu')l.state('gameplay','gameplay');
    if(mode==='unfocused')l.focus(false);
    let prevented=false;
    const event={code:'F3',key:'F3',isTrusted:true,target:{tagName:mode==='text'?'INPUT':'CANVAS'},
      shiftKey:mode==='modified',preventDefault(){prevented=true;}};
    l.dispatch('keydown',event);
    l.dispatch('keyup',event);
    assert.equal(prevented,mode==='match',mode);
    if(mode==='match') assert.deepEqual(l.messages.filter(m=>m.type==='key'&&m.scan===60).map(m=>m.down),[true,false]);
  }
});

test('Selected identity reaches native +set ui_name and the preferences handoff without replacing a chosen default',async()=>{
  for (const playerName of ['Kane','Fixture Pilot']) {
    const l=await launcher({playerName});
    await l.start();
    const {args,mod}=await boot(l.messages[0]);
    assert.equal(l.messages[0].playerName,playerName);
    assert.equal(args[args.indexOf('ui_name')+1],playerName);
    assert.equal(mod.idtech4PlayerName,playerName);
  }
});
