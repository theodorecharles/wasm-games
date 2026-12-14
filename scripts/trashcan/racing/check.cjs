'use strict';
const WebSocket = require('ws');
const { once } = require('node:events');
const assert = require('node:assert/strict');
async function check(url) {
  const socket = new WebSocket(url, {origin:'https://games.tedcharles.net', handshakeTimeout:8000});
  const timer = setTimeout(() => socket.terminate(), 12000);
  try {
    await once(socket, 'open');
    const response = once(socket, 'message');
    socket.send(JSON.stringify({op:'list',seq:1}));
    const [raw] = await response;
    const {seq, reply} = JSON.parse(raw);
    assert.equal(seq, 1);
    assert(Array.isArray(reply.rooms));
    console.log('Play Link returned a room list.');
  } finally {
    clearTimeout(timer);
    socket.close();
  }
}
check(process.argv[2]).catch(err => {console.error(err.message); process.exitCode = 1;});
