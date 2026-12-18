'use strict';
// All process, HTTP, and UDP behavior is synthetic. No live server is started.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {EventEmitter}=require('node:events');
const crypto=require('node:crypto');
const {setImmediate:flush}=require('node:timers/promises');
const deny=()=>{throw new Error('unexpected live operation')};
require('node:dgram').createSocket=deny;
require('node:child_process').spawn=deny;
require('node:http').createServer=deny;
const {createManagedRuntime,matchArgs,rotation}=require('../server/quake4/runtime.cjs');
const {createMatchApi}=require('../server/quake4/api.cjs');
const {attachManagedDatagramRelay}=require('../server/quake4/managed-datagram-relay.cjs');
const frameworkRoot=path.resolve(process.env.WASM_GAME_FRAMEWORK_DIR || path.join(__dirname,'../../../wasm-game-framework'));
const base={map:'mp/q4dm1',protocol:'2.41',gameType:'DM',capacity:8,humans:0,bots:2};
const deadline=async(promise,turns=10)=>{
  let completed=false;
  promise.then(()=>completed=true,()=>completed=true);
  for(let i=0;i<turns && !completed;i++)await flush();
  assert(completed,'expected operation to finish');
  return promise;
};

function fixture(t,options={}) {
  t.mock.timers.enable({apis:['setTimeout','Date'],now:80000});
  const child=new EventEmitter(),signals=[],started=[],removed=[];
  let status=base,disconnects=0,work=0;
  child.pid=1;
  child.kill=signal=>{
    signals.push(signal);
    if(!options.failTerm || signal==='SIGKILL')child.emit('exit');
  };
  const runtime=createManagedRuntime({frameworkRoot,port:28004,nativeRoot:'/fixture/bin',
    environment:{IDLE_TIMEOUT:'60ms',Q4_START_TIMEOUT_MS:'1000',...options.env},onDisconnect(){disconnects++;}},
    {store:{},random:()=>options.random || 0,graceMs:5,pollMs:5,
      delay:ms=>new Promise(resolve=>setTimeout(resolve,ms)),
      async prepare(){return '/fixture/session'+(++work);},async cleanup(dir){removed.push(dir);},
      spawn(...args){started.push(args);return child;},
      queryStatus:async()=>{
        if(status instanceof Error)throw status;
        return status;
      },...options.override});
  return {runtime,child,started,signals,removed,disconnects:()=>disconnects,set(value){status=value;},
    async tick(ms=5){t.mock.timers.tick(ms);await flush();}};
}

test('pinned lifecycle and source-backed match selection',()=>{
  const bytes=fs.readFileSync(path.join(frameworkRoot,'server/lifecycle.js'));
  assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'),
    '1a4dd5ab6bea84062df6f860de9eb9db53dbdfd3fd9e83278bf45fc2ce6b5c21');
  assert.throws(()=>matchArgs('/tmp',28004,'mp/custom'));
  for(const port of [0,-1,65536,NaN,28004.1])assert.throws(()=>matchArgs('/tmp',port,'mp/q4dm1'));
  assert.deepEqual(rotation,['mp/q4dm1','mp/q4dm2']);
  for(const m of rotation){
    const args=matchArgs('/tmp/example',28004,m);
    assert.deepEqual(args.slice(-2),['+spawnServer',m]);
    const settings=new Map();
    for(let i=0;i<args.length-2;i+=3){
      assert.equal(args[i],'+set');
      assert(!settings.has(args[i+1]),'duplicate match setting '+args[i+1]);
      settings.set(args[i+1],args[i+2]);
    }
    // Check both policies. The SDK's default.cfg disables the time limit
    // while leaving the native 120-second overtime default intact.
    for(const [k,v] of Object.entries({si_map:m,si_gameType:'DM',g_matchProfile:'casual',si_minPlayers:'1',
      si_warmup:'0',si_useReady:'0',si_warmupReadyPercentage:'0',
      si_timeLimit:'0',si_fragLimit:'10',si_overtime:'0',bot_enable:'1',bot_characters:'1',bot_minPlayers:'2',
      net_LANServer:'1',net_ip:'127.0.0.1',net_port:'28004',net_enableIPv6:'0',com_nextGameModule:'game_mp'}))
      assert.equal(settings.get(k),v,k);
  }
});
test('wake coalesces and loading remains until matching native readiness',async t=>{
  const f=fixture(t,{env:{Q4_START_TIMEOUT_MS:'2000'}}),r=f.runtime;
  assert.equal(r.status().state,'sleeping');
  r.observePeers(8);
  assert.equal(r.status().humans,0);
  f.set({...base,map:'mp/q4dm2'});
  const first=r.wake(), second=r.wake();
  assert.equal(first,second);
  await flush();
  assert.equal(r.status().state,'starting');
  assert.equal(r.status().connect,null);
  assert.equal(f.started.length,1);
  assert.equal(f.started[0][0],'/fixture/bin/openQ4-ded_x64');
  assert.deepEqual(Object.keys(f.started[0][2].env).sort(),['HOME','LANG','PATH']);
  for(const bad of [{protocol:'1.42'},{gameType:'CTF'},{humans:8,bots:1},{capacity:32}]){
    f.set({...base,...bad});
    await f.tick(200);
    assert.equal(r.status().state,'starting');
  }
  f.set(base);await f.tick(200);await deadline(first);
  assert.equal(r.status().state,'running');
  assert.equal(r.status().connect,'127.0.0.1:28004');
  assert.equal(r.status().bots,2);
  await r.shutdown();
  assert.deepEqual(f.signals,['SIGTERM']);
  assert.deepEqual(f.removed,['/fixture/session1']);
  await assert.rejects(r.wake(),/shutting down/);
});
test('bots and sockets alone expire, native admissions cancel the idle deadline',async t=>{
  const f=fixture(t),r=f.runtime;
  await r.wake();
  const started=r.status().idleSince;
  r.observePeers(4);
  await f.tick(5);
  assert.equal(r.status().humans,0);
  assert.equal(r.status().idleSince,started);
  f.set({...base,humans:1,bots:1});await f.tick(5);
  assert.equal(r.status().idleSince,null);
  assert.equal(r.status().botTarget,1);
  assert.equal(r.status().bots,1);
  r.observePeers(0);
  await f.tick(180);
  assert.equal(r.status().state,'running');
  assert.equal(r.status().humans,1);
  f.set({...base,humans:2,bots:0});await f.tick(5);
  assert.equal(r.status().botTarget,0);
  f.set(base);await f.tick(5);
  const empty=r.status().idleSince;
  assert(empty>started);
  r.observePeers(2);
  await f.tick(35);
  assert.equal(r.status().idleSince,empty);
  await f.tick(26);
  assert.equal(r.status().state,'sleeping');
  assert.equal(f.disconnects(),1);
  assert.equal(r.status().map,null);
});
test('KEEP_ALIVE bypasses idle and process death cleans up before retry',async t=>{
  const f=fixture(t,{env:{KEEP_ALIVE:'true'},random:.99}),r=f.runtime;
  f.set({...base,map:'mp/q4dm2'});
  await r.wake();
  await f.tick(120);
  assert.equal(r.status().map,'mp/q4dm2');
  f.child.emit('exit',1,null);
  await flush();
  assert.equal(r.status().state,'sleeping');
  assert.deepEqual(f.removed,['/fixture/session1']);
  await r.wake();await r.shutdown();
  assert.deepEqual(f.removed,['/fixture/session1','/fixture/session2']);
});
test('missing native status fails the first wake and permits a deliberate retry',async t=>{
  const f=fixture(t),r=f.runtime;
  f.set(new Error('private diagnostic'));
  const failed=assert.rejects(r.wake(),/did not become ready/);
  await flush();await f.tick(1001);await deadline(failed);
  assert.equal(r.status().state,'failed');
  assert.equal(r.status().error,'Dedicated server failed to start.');
  assert.deepEqual(f.removed,['/fixture/session1']);
  f.set(base);await r.wake();
  assert.equal(r.status().state,'running');
  await r.shutdown();
});
test('three consecutive stale polls retire the process',async t=>{
  const f=fixture(t),r=f.runtime;
  await r.wake();f.set(new Error('no reply'));
  await f.tick();await f.tick();
  assert.equal(r.status().state,'running');
  await f.tick();
  assert.equal(r.status().state,'sleeping');
  assert.equal(f.removed.length,1);
});
test('shutdown cancels preparation and keeps a late poll from modifying the next match',async t=>{
  const f=fixture(t),r=f.runtime;
  const late=Promise.withResolvers();
  f.set(late.promise);
  const rejected=assert.rejects(r.wake());
  await flush();await r.sleep('cancel');await rejected;
  f.set(base);await r.wake();
  late.resolve({...base,humans:2,bots:0});await flush();
  assert.equal(r.status().humans,0);
  assert.equal(r.status().bots,2);
  await r.shutdown();
  assert.equal(f.removed.length,2);
});
test('stopping then waking waits for bounded forced exit',async t=>{
  const f=fixture(t,{failTerm:true}),r=f.runtime;
  await r.wake();
  const stopping=r.sleep(),retry=r.wake();
  await flush();
  assert.equal(f.started.length,1);
  await f.tick(6);
  await deadline(stopping);await deadline(retry);
  assert.deepEqual(f.signals,['SIGTERM','SIGKILL']);
  assert.equal(f.started.length,2);
  f.child.emit('exit');await flush();
});
test('spawn failure releases temporary resources',async t=>{
  const f=fixture(t,{override:{spawn(){throw new Error('fixture failure');}}});
  await assert.rejects(f.runtime.wake());
  assert.equal(f.runtime.status().state,'failed');
  assert.deepEqual(f.removed,['/fixture/session1']);
});
test('a private loader affects only the dedicated executable',async t=>{
  const f=fixture(t);
  const previous=fs.existsSync;
  t.mock.method(fs,'existsSync',file=>file==='/fixture/bin/ld-linux-x86-64.so.2'||previous(file));
  await f.runtime.wake();
  const [binary,args,options]=f.started[0];
  assert.equal(binary,'/fixture/bin/ld-linux-x86-64.so.2');
  assert.deepEqual(args.slice(0,4),['--inhibit-cache','--library-path','/fixture/bin/lib','/fixture/bin/openQ4-ded_x64']);
  assert.equal(options.env.LD_LIBRARY_PATH,undefined);
  await f.runtime.shutdown();
});
test('API requires intentional same-origin Play and never returns internal errors',async()=>{
  let count=0,clock=50000,fail=true;
  const runtime={async wake(){count++;if(fail)throw new Error('/private/local/trace');},
                 status:()=>({state:'running',...base})};
  const api=createMatchApi({runtime,clock:()=>clock,relay:{stats:()=>({peers:0})}});
  const send=(body='{}',method='POST',headers={},route='wake')=>api({
    method,headers:{'content-type':'application/json',host:'fixture.test',origin:'http://fixture.test',...headers},
    socket:{encrypted:false},async *[Symbol.asyncIterator](){yield Buffer.from(body);}
  },'/api/quake4/'+route);
  assert.equal((await send('','GET',{},'status')).code,200);
  assert.equal((await send('','GET')).code,405);
  assert.equal((await send('{}','POST',{origin:'https://fixture.test'})).code,403);
  assert.equal((await send('{}','POST',{'content-type':'text/plain'})).code,415);
  assert.equal((await send('x'.repeat(4097))).code,413);
  for(const body of ['abc','{"map":"mp/q4dm2"}','[]','null'])assert.equal((await send(body)).code,400);
  assert.equal(count,0);
  const error=await send();assert.equal(error.code,503);assert(!JSON.stringify(error).includes('private'));
  assert.equal((await send()).code,429);
  clock+=1501;fail=false;
  assert.equal((await send()).code,200);assert.equal(count,2);
});
test('relay can be attached without waking or allocating a UDP socket',()=>{
  const app=new EventEmitter();let wakes=0;
  class Mock extends EventEmitter {close(){}}
  const relay=attachManagedDatagramRelay(app,{WebSocketServer:Mock,port:28004,authorize:()=>false,
    ensureDedicated(){wakes++;}});
  assert.equal(app.listenerCount('upgrade'),1);
  assert.deepEqual(relay.stats(),{peers:0,clientPackets:0,serverPackets:0});
  relay.close();
  assert.equal(app.listenerCount('upgrade'),0);
  assert.equal(wakes,0);
});

test('match diagnostics are scoped to the current running process', async t => {
  const f=fixture(t), r=f.runtime;
  assert.equal(r.status().match,null);
  const match={phase:'gameon',rulesValid:true,activeParticipants:2};
  f.set({...base,match});
  const pending=r.wake();
  assert.equal(r.status().match,null);
  await deadline(pending);
  assert.deepEqual(r.status().match,match);
  f.set(base);
  await f.tick(6);
  assert.equal(r.status().match,null);
  await deadline(r.shutdown());
  assert.equal(r.status().match,null);
});

test('native phase summaries are bounded and reject unknown formats', () => {
  const {parseMatch}=require('../server/quake4/status.cjs');
  const values=[1,3,3,1,1,0,0,1,2,0,0,1,1,0,0,0,0,1,0];
  const live=parseMatch(values.join(' '));
  assert.deepEqual([live.phase, live.sessionPhase, live.activeHumans, live.joinedBots, live.rulesValid],
    ['gameon','gameon',1,1,true]);
  const waiting=parseMatch('1 1 1 1 0 19 1 0 1 0 0 0 1 0 0 0 0 1 0');
  assert.equal(waiting.ruleFailure,19);
  assert.equal(waiting.rulesValid,false);
  for (const input of ['',null,'1 2',values.join(' ')+' 0',values.join(' ')+' untrusted', '9'.repeat(256)]) {
    assert.equal(parseMatch(input), null);
  }
  for (const [index,value] of [[0,2],[1,7],[2,-1],[4,2],[5,1024],[6,2048],[7,3],[8,33],[18,10001]]) {
    const fields=[...values];
    fields[index]=value;
    assert.equal(parseMatch(fields.join(' ')),null);
  }
});
