'use strict';
// Connect the shipped adapter and proposed relay in memory. Only simulated
// endpoints exist in both VM contexts.
const {EventEmitter}=require('node:events');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');
const assert=require('node:assert/strict');
const {setImmediate:flush}=require('node:timers/promises');
const {publicPathRuntime}=require('./public-path-runtime.mjs');
const work=process.env.IDTECH4_WORK_ROOT || path.join(__dirname,'../.work');
const rawWorker=fs.readFileSync(path.join(work,'openq4/build/web/q4-worker.js'),'utf8');
const worker=publicPathRuntime('q4-worker.js',rawWorker,{managedQuake4:true});
const adapterText=worker.slice(worker.indexOf('function createQ4ManagedNetwork('),worker.indexOf('\nfunction post('));
const adapter=vm.runInNewContext('('+adapterText.trim()+')',{Uint8Array,URL,ArrayBuffer});
const relayText=fs.readFileSync(path.join(__dirname,'../server/quake4/managed-datagram-relay.cjs'),'utf8');

function connect() {
  const udp=[],app=new EventEmitter(),counts=[],opens=[],delivery=[],errors=[];
  let running=false;
  class Loopback extends EventEmitter {
    bind(port,addr,cb){assert.equal(port,0);this.identity=addr;queueMicrotask(cb);}
    connect(port,addr,cb){assert.equal(port,28004);assert.equal(addr,'127.0.0.1');queueMicrotask(cb);}
    send(bytes,done){delivery.push([this.identity,[...bytes]]);done();}
    close(){this.closed=true;}
  }
  class WS extends EventEmitter {
    constructor(window){super();this.window=window;this.readyState=1;this.bufferedAmount=0;}
    send(bytes,args){
      assert.equal(args.binary,true);
      this.window.onmessage({data:Uint8Array.from(bytes).buffer});
    }
    close(){
      if(this.readyState===3)return;
      this.readyState=this.window.readyState=3;
      this.emit('close');
      this.window.onclose?.();
    }
    terminate(){this.close();}
  }
  class WSS extends EventEmitter {
    constructor(opts){super();assert(opts.noServer);assert.equal(opts.maxPayload,16384);}
    handleUpgrade(request,window,head,done){
      assert.equal(request.url,'/api/quake4/relay');
      const peer=new WS(window);
      window.peer=peer;
      done(peer);
      window.readyState=1;window.onopen?.();
    }
    close(){}
  }
  class Socket {
    constructor(url){
      assert.equal(url,'wss://fixture.invalid/api/quake4/relay');
      opens.push(this);
      this.readyState=0;this.bufferedAmount=0;
      queueMicrotask(()=>app.emit('upgrade',{url:new URL(url).pathname,
        headers:{host:'fixture.invalid',origin:'https://fixture.invalid'},socket:{encrypted:true}},this,Buffer.alloc(0)));
    }
    send(bytes){this.peer.emit('message',Buffer.from(bytes),true);}
    close(){this.peer?.close();}
    end(){assert.fail('mocked requests should pass');}
  }
  const mod={exports:{}};
  vm.runInNewContext(relayText,{URL,module:mod,Buffer,
    require(name){
      assert.equal(name,'node:dgram');
      return {createSocket(type){
        assert.equal(type,'udp4');
        const socket=new Loopback();
        udp.push(socket);
        return socket;
      }};
    }});
  const relay=mod.exports.attachManagedDatagramRelay(app,{
    WebSocketServer:WSS,authorize:()=>true,port:28004,onPeers:n=>counts.push(n),
    ensureDedicated(){if(!running)throw new Error('sleeping');}
  });
  const browser=()=>adapter({pageUrl:'https://fixture.invalid/q4-worker.js',WebSocket:Socket,
      onError:()=>errors.push('failed'),onClose:()=>errors.push('closed')});
  return {relay,browser,udp,delivery,errors,counts,opens,online(){running=true;}};
}

test('two synthetic browsers keep queues separate end-to-end and release all sockets',async()=>{
  const m=connect(),first=m.browser(),second=m.browser();
  const a=first.open(),b=second.open();
  assert.equal(m.opens.length,0);
  m.online();
  const initial=Uint8Array.of(22,0,255);
  assert(first.send(a,initial));initial.fill(0);
  assert(second.send(b,Uint8Array.of(41)));
  assert(first.send(a,Uint8Array.of(99)));
  await flush();
  assert.equal(m.udp.length,2);
  assert.deepEqual(m.delivery.filter(row=>row[0]==='127.0.0.2'),[['127.0.0.2',[22,0,255]],['127.0.0.2',[99]]]);
  assert.deepEqual(m.delivery.filter(row=>row[0]==='127.0.0.3'),[['127.0.0.3',[41]]]);
  m.udp[0].emit('message',Buffer.from([11,22]));
  m.udp[1].emit('message',Buffer.from([33]));
  const x=new Uint8Array(2),y=new Uint8Array(2);
  assert.equal(first.receive(a,x),2);assert.deepEqual([...x],[11,22]);
  assert.equal(second.receive(b,y),1);assert.deepEqual([...y],[33,0]);
  assert.equal(m.relay.stats().serverPackets,2);
  assert.equal(m.relay.stats().clientPackets,3);
  first.close(a);
  assert.equal(m.relay.stats().peers,1);
  assert(m.udp[0].closed);
  assert.deepEqual(m.errors,[]);
  second.closeAll();m.relay.close();
  assert.deepEqual(m.counts,[1,2,1,0]);
  assert(m.udp.every(peer=>peer.closed));
});

test('stale client cannot wake a sleeping match or send a queued packet',async()=>{
  const m=connect(),browser=m.browser();
  const handle=browser.open();
  browser.send(handle,Uint8Array.of(1,2));
  await flush();
  assert.equal(m.relay.stats().peers,0);
  assert.equal(m.delivery.length,0);
  assert.deepEqual(m.errors,['closed']);
  assert.equal(browser.send(handle,Uint8Array.of(3)),false);
  m.relay.close();
});
