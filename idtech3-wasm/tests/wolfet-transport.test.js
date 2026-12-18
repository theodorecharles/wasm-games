'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { once } = require('node:events');
const http = require('node:http');
const dgram = require('node:dgram');
const { WebSocket } = (() => {
  try { return require('ws'); } catch { return require('../games/wolfet/node_modules/ws'); }
})();
const { attachWsProxy } = require('../games/wolfet/server/ws-proxy');

test('WolfET WebSocket transport requires running state, bounds frames and retires on sleep', async t => {
  const udp = dgram.createSocket('udp4');
  const received = [];
  udp.on('message', (data, peer) => { received.push(data); udp.send(data, peer.port, peer.address); });
  await new Promise(resolve => udp.bind(0, '127.0.0.1', resolve));
  t.after(() => udp.close());
  const server = http.createServer();
  const registry = new Map();
  assert.throws(
    () => attachWsProxy(http.createServer(), { path: '/wolfet/ws', destPort: udp.address().port, registry }),
    /ET relay requires a running-state check/
  );
  let running = false;
  const wss = attachWsProxy(server, {
    path: '/wolfet/ws',
    destPort: udp.address().port,
    registry,
    canRelay: () => running
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(async () => {
    for (const client of wss.clients) client.terminate();
    await new Promise(resolve => wss.close(resolve));
    await new Promise(resolve => server.close(resolve));
  });
  async function connect() {
    const ws = new WebSocket(`ws://127.0.0.1:${server.address().port}/wolfet/ws`);
    await once(ws, 'open');
    t.after(() => ws.terminate());
    return ws;
  }
  async function settle(condition) {
    for (let i = 0; i < 100 && !condition(); i++) await new Promise(resolve => setTimeout(resolve, 5));
    assert.ok(condition(), 'transport did not settle');
  }

  // Sleeping match rejects relay connections without waking or allocating UDP state.
  let ws = new WebSocket(`ws://127.0.0.1:${server.address().port}/wolfet/ws`);
  t.after(() => ws.terminate());
  let closed = once(ws, 'close');
  assert.equal((await closed)[0], 1013);
  await settle(() => registry.size === 0);
  assert.equal(received.length, 0);

  // Running match ignores SOCKFS port announcement, rejects text/oversized frames and echoes binary datagrams.
  running = true;
  ws = await connect();
  await settle(() => registry.size === 1);
  ws.send(Buffer.from([255, 255, 255, 255, 112, 111, 114, 116, 1, 2]));
  await new Promise(resolve => setTimeout(resolve, 15));
  assert.equal(received.length, 0, 'SOCKFS metadata is not forwarded to UDP');
  closed = once(ws, 'close');
  ws.send('not a binary datagram');
  assert.equal((await closed)[0], 1003);
  await settle(() => registry.size === 0);

  ws = await connect();
  closed = once(ws, 'close');
  ws.send(Buffer.alloc(65508));
  assert.equal((await closed)[0], 1009);
  await settle(() => registry.size === 0);

  ws = await connect();
  await settle(() => registry.size === 1);
  const response = once(ws, 'message');
  const packet = Buffer.from([255, 255, 255, 255, 103, 101, 116, 115, 116, 97, 116, 117, 115, 10]);
  ws.send(packet);
  assert.deepEqual((await response)[0], packet);
  assert.deepEqual(received, [packet]);

  // Transitioning back to sleep retires active sockets on next activity or explicit closeAll.
  running = false;
  closed = once(ws, 'close');
  ws.send(packet);
  assert.equal((await closed)[0], 1012);
  await settle(() => registry.size === 0);
  assert.equal(received.length, 1, 'sleeping relay must not forward further datagrams');

  running = true;
  ws = await connect();
  await settle(() => registry.size === 1);
  closed = once(ws, 'close');
  wss.closeAll();
  assert.equal((await closed)[0], 1012);
  await settle(() => registry.size === 0);
});
