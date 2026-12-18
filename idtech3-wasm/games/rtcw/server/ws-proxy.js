'use strict';

const dgram = require('node:dgram');

const PORT_MAGIC = Buffer.from([0xff, 0xff, 0xff, 0xff, 0x70, 0x6f, 0x72, 0x74]);

function isPortAnnouncement(packet) {
  return packet.length === 10 && packet.subarray(0, PORT_MAGIC.length).equals(PORT_MAGIC);
}

function attachWebSocketUdpProxy(server, options) {
  const config = options || {};
  if (typeof config.canRelay !== 'function') throw new TypeError('RTCW relay needs a running-state check.');
  const WebSocketServer = config.WebSocketServer || require('ws').WebSocketServer;
  const destinationHost = config.destinationHost || '127.0.0.1';
  const destinationPort = Number(config.destinationPort || 27960);
  const pathname = config.path || '/ws';
  const webSockets = new WebSocketServer({ noServer: true, perMessageDeflate: false });
  const peers = new Set();

  server.on('upgrade', (request, socket, head) => {
    let requestedPath;
    try { requestedPath = new URL(request.url, 'http://localhost').pathname; } catch (_) {
      socket.destroy();
      return;
    }
    if (requestedPath !== pathname) {
      socket.destroy();
      return;
    }
    if (config.authorize && !config.authorize(request)) {
      if (config.reject) config.reject(socket); else socket.destroy();
      return;
    }
    // Join waits for /wake before native networking starts. A background
    // socket must never start a match or queue traffic for a later one.
    if (!config.canRelay()) {
      socket.destroy();
      return;
    }
    webSockets.handleUpgrade(request, socket, head, webSocket => {
      process.stdout.write('websocket proxy upgrade path=/ws\n');
      webSockets.emit('connection', webSocket, request);
    });
  });

  webSockets.on('connection', webSocket => {
    if (!config.canRelay()) {
      webSocket.close(1013, 'game server unavailable');
      return;
    }
    const udp = dgram.createSocket('udp4');
    const peer = { close };
    peers.add(peer);

    function cleanup() {
      if (!peers.delete(peer)) return false;
      try { udp.close(); } catch (_) { /* already closed */ }
      return true;
    }

    function close(code, reason) {
      if (!cleanup()) return;
      try { webSocket.close(code, reason); } catch (_) { /* already closed */ }
    }

    function active() {
      if (!peers.has(peer) || webSocket.readyState !== webSocket.OPEN) return false;
      if (config.canRelay()) return true;
      close(1012, 'game server sleeping');
      return false;
    }

    webSocket.once('close', cleanup);
    webSocket.once('error', cleanup);
    udp.on('error', () => close(1011, 'UDP proxy failed'));
    udp.on('message', packet => {
      if (active()) webSocket.send(packet, { binary: true });
    });
    webSocket.on('message', value => {
      if (!active()) return;
      const packet = Buffer.isBuffer(value) ? value : Buffer.from(value);
      if (!isPortAnnouncement(packet)) udp.send(packet, destinationPort, destinationHost);
    });
    udp.bind(0, '127.0.0.1');
  });

  function closeAll(code, reason) {
    for (const peer of peers) peer.close(code || 1012, reason || 'game server sleeping');
  }

  return Object.freeze({ webSockets, closeAll, peerCount: () => peers.size });
}

module.exports = Object.freeze({ isPortAnnouncement, attachWebSocketUdpProxy });
