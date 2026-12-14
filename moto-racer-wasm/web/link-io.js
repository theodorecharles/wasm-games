'use strict';
// Socket events arrive on this separate worker while the guest is in its synchronous game loop.
const listen = typeof self === 'undefined'
  ? fn => require('node:worker_threads').parentPort.on('message',fn)
  : fn => { self.onmessage = ({data}) => { data.port.onmessage = e => fn(e.data); }; };
let state, response, socket, address;
let inbox = [], unsent = [], waiting = 0;
const encoder = new TextEncoder();

function offer(event) {
  if (inbox.length >= 512) {
    socket.close();
    inbox = [{event:'lost'}];
  } else inbox.push(event);
  Atomics.store(state, 2, inbox.length);
}

function reply(seq, value) {
  const encoded = encoder.encode(JSON.stringify(value));
  if (encoded.length > response.length) return reply(seq,{error:'Race update too large'});
  response.set(encoded);
  Atomics.store(state, 1, encoded.length);
  Atomics.store(state, 0, seq);
  Atomics.notify(state, 0);
  waiting = 0;
}

function open() {
  socket = new WebSocket(address);
  socket.onopen = () => {
    for (const msg of unsent) socket.send(msg);
    unsent = [];
  };
  socket.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (msg.event) offer(msg);
    else if (msg.seq === waiting) reply(msg.seq,msg.reply);
  };
  socket.onclose = () => {
    if (waiting) reply(waiting,{error:'Race service disconnected'});
    unsent = [];
    offer({event:'lost'});
  };
}

listen(msg => {
  if (msg.shared) {
    state = new Int32Array(msg.shared, 0, 4);
    response = new Uint8Array(msg.shared,16);
    address = msg.url;
    if (socket) {
      socket.onmessage = socket.onopen = socket.onclose = null;
      socket.close();
      inbox = []; unsent = []; waiting = 0;
    }
    open();
    return;
  }
  if (msg.op === 'poll') {
    const event = inbox.shift();
    Atomics.store(state, 2, inbox.length);
    return reply(msg.seq,event || {});
  }
  if (msg.op === 'leave' || msg.op === 'host' || msg.op === 'join') {
    inbox = [];
    Atomics.store(state, 2, 0);
  }
  // A restarted local relay should be available on the next lobby visit.
  if (socket.readyState === WebSocket.CLOSED && ['list','host','join'].includes(msg.op)) open();
  if (msg.seq) waiting = msg.seq;
  if (socket.readyState === 1) socket.send(JSON.stringify(msg));
  else if (socket.readyState === 0) unsent.push(JSON.stringify(msg));
  else if (msg.seq) reply(msg.seq,{error:'Race service unavailable'});
});
