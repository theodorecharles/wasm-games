'use strict';
const {isMainThread, Worker, parentPort} = require('node:worker_threads');
const {once} = require('node:events');
const {setTimeout: delay} = require('node:timers/promises');
const assert = require('node:assert/strict');
const PlayLink = require('../web/play-link.js');

// The game makes synchronous calls, so its local test relay needs its own loop.
if (!isMainThread) {
  const server = require('./link-server.cjs').createService({port: 0});
  server.on('listening', () => parentPort.postMessage(server.address().port));
  parentPort.on('message', () => {
    for (const socket of server.clients) socket.close();
  });
} else {
  const {test} = require('node:test');
  test('two riders discover, join, exchange race updates, leave and rejoin', async t => {
    const relay = new Worker(__filename);
    const clients = [];
    t.after(async () => {
      await Promise.all(clients.map(client => client.io?.terminate()));
      await relay.terminate();
    });
    const [port] = await once(relay, 'message');

    function rider(name) {
      const link = new PlayLink('ws://127.0.0.1:' + port);
      clients.push(link);
      // A small test version of the game's little-endian DirectPlay structures.
      const heap = new Uint8Array(2048);
      const words = new Uint32Array(heap.buffer);
      const call = (op,...args) => link.invoke(op,heap,0,...args);
      words[(256+8)/4] = 320;
      heap.set(Buffer.from(name),320);
      return {
        link, call, heap, words,
        host() {
          heap.fill(0,64,192);
          words[(64+48)/4] = 320;
          assert.equal(call('open',64,2),0);
        },
        join() {
          assert.equal(call('list'),1);
          call('describe',64,0);
          assert.equal(call('open',64,1),0);
        },
        create() {
          assert.equal(call('create',400,256,0,0),0);
          return words[100];
        },
        async receive() {
          for (let i=0; i<100; i++) {
            if (call('count',404) === 0 && words[101]) {
              words[104] = 512;
              assert.equal(call('receive',408,412,0,512,416),0);
              return words[128];
            }
            await delay(10);
          }
          assert.fail('Expected a Play Link event for ' + name);
        }
      };
    }

    const host = rider('TED'), guest = rider('BOB'), visitor = rider('ANN');
    host.host();
    assert.equal(guest.call('list'),0);
    const h = host.create();
    guest.join();
    assert.equal(guest.link.room.name,'TED');
    const g = guest.create();
    assert.notEqual(h,g);
    assert.equal(await host.receive(),3); // player created
    assert.equal(host.call('players',0,0),2);
    assert.equal(visitor.call('list'),0);
    assert.ok(visitor.link.request('join',{id:host.link.room.id}).error);

    host.heap.set([1,2,3,4],512);
    assert.equal(host.call('send',0,512,4),0);
    assert.equal(await guest.receive(),0x04030201);
    assert.equal(guest.words[102],h);
    assert.equal(guest.words[103],g); // Broadcast resolves to the local rider.
    guest.heap.set([8,7,6,5],512);
    assert.equal(guest.call('send',h,512,4),0);
    assert.equal(await host.receive(),0x05060708);
    assert.equal(host.words[102],g);
    assert.equal(host.words[103],h);

    guest.call('close');
    assert.equal(await host.receive(),5); // player left
    assert.equal(host.call('players',0,0),1);
    guest.join();
    guest.create();
    assert.equal(await host.receive(),3);
    host.call('close');
    assert.equal(await guest.receive(),0x31); // session ended
    guest.call('close');
    assert.equal(visitor.call('list'),0);

    // A broken socket cannot keep an old room or poison the next lobby visit.
    guest.host();
    guest.create();
    relay.postMessage('disconnect');
    assert.equal(await guest.receive(),0x31);
    guest.call('close');
    assert.deepEqual(guest.link.request('list'),{rooms:[]});
    guest.host();
    guest.create();
    assert.equal(host.call('list'),1);
    assert.equal(host.link.rooms[0].name,'BOB');
    assert.equal(guest.call('count',404),0);
    assert.equal(guest.words[101],0);
    guest.call('close');
  });
}
