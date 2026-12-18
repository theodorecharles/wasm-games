'use strict';

const dgram = require('node:dgram');
const {GAME_PORT} = require('./runtime.cjs');
const ADDRESS = '127.0.0.1';
const PORT_HEADER = Buffer.from([255, 255, 255, 255, 112, 111, 114, 116]);

function createRelay({WebSocketServer, running, createSocket = dgram.createSocket}) {
  const sockets = new WebSocketServer({noServer: true, maxPayload: 65507, perMessageDeflate: false});
  const peers = new Set();

  function attach(ws) {
    if (!running()) return ws.terminate();
    const udp = createSocket('udp4');
    const queued = [];
    let connected = false;
    let first = true;
    function close() {
      if (!peers.delete(close)) return;
      queued.length = 0;
      try { udp.close(); } catch (_) { /* closing before bind */ }
      ws.terminate();
    }
    peers.add(close);
    ws.once('error', close);
    ws.once('close', close);
    udp.on('error', close);
    udp.on('message', bytes => {
      if (!peers.has(close) || !running() || ws.readyState !== 1 || ws.bufferedAmount > 1024 * 1024) return close();
      ws.send(bytes, {binary: true}, error => { if (error) close(); });
    });
    ws.on('message', (bytes, binary) => {
      if (!peers.has(close) || !running() || !binary || !Buffer.isBuffer(bytes) ||
          !bytes.length || bytes.length > 65507) return close();
      // SOCKFS advertises its virtual source port on a bound datagram socket.
      // The relay owns a unique ephemeral port and keeps the destination fixed.
      const hello = first && bytes.length === 10 && bytes.subarray(0, 8).equals(PORT_HEADER);
      first = false;
      if (hello) return;
      if (connected) udp.send(bytes);
      else if (queued.length < 16) queued.push(bytes);
      else close();
    });
    udp.bind(0, ADDRESS, () => {
      if (!peers.has(close)) return;
      udp.connect(GAME_PORT, ADDRESS, () => {
        if (!peers.has(close) || !running()) return close();
        connected = true;
        for (const packet of queued) udp.send(packet);
        queued.length = 0;
      });
    });
  }

  return {
    count: () => peers.size,
    disconnect() { for (const close of peers) close(); },
    upgrade(req, socket, head) {
      if (peers.size >= 8) return socket.end('HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n');
      if (!running()) return socket.end('HTTP/1.1 409 Conflict\r\nConnection: close\r\n\r\n');
      sockets.handleUpgrade(req, socket, head, attach);
    }
  };
}

module.exports = {createRelay};
