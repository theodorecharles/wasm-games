'use strict';

/**
 * Emscripten SOCKFS datagram <-> native UDP proxy.
 *
 * Browser/WASM clients open ws://host:port and send binary datagrams.
 * The first packet may be the SOCKFS port announcement:
 *   FF FF FF FF 'p' 'o' 'r' 't' hi lo
 * which is not forwarded. Each WebSocket gets its own UDP socket so
 * etlded sees distinct clients.
 */

const dgram = require('dgram');
const http = require('http');
const { WebSocketServer } = require('ws');

const PORT_MAGIC = Buffer.from([0xff, 0xff, 0xff, 0xff, 0x70, 0x6f, 0x72, 0x74]);

function isPortAnnouncement(buf) {
  return buf.length === 10 && buf.slice(0, 8).equals(PORT_MAGIC);
}

function attachWsProxy(server, opts) {
  const destHost = (opts && opts.destHost) || '127.0.0.1';
  const destPort = (opts && opts.destPort) || 27961;
  const path = (opts && opts.path) || '/ws';

  const wss = new WebSocketServer({ noServer: true, maxPayload: 65507, perMessageDeflate: false });

  const registry = opts && opts.registry;
  const banStore = opts && opts.banStore;
  const clientAddress = opts && opts.clientAddress;
  const canRelay = opts && opts.canRelay;
  if (typeof canRelay !== 'function') throw new TypeError('ET relay requires a running-state check.');
  const peers = new Set();
  const authorizeUpgrade = opts && opts.authorizeUpgrade;

  server.on('upgrade', (request, socket, head) => {
    let pathname = '';
    try { pathname = new URL(request.url, 'http://localhost').pathname; } catch (error) {
      socket.destroy();
      return;
    }
    if (pathname !== path) {
      socket.destroy();
      return;
    }
    if (authorizeUpgrade && !authorizeUpgrade(request)) {
      socket.end('HTTP/1.1 401 Unauthorized\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
      return;
    }
    wss.handleUpgrade(request, socket, head, (webSocket) => {
      wss.emit('connection', webSocket, request);
    });
  });

  wss.on('connection', (ws, req) => {
    const address = clientAddress ? clientAddress(req) : String(req.socket.remoteAddress || '');
    if (banStore && banStore.isBanned(address)) {
      ws.close(1008, 'banned by server administrator');
      return;
    }
    // Only explicit Play and Join may wake a managed match. A sleeping
    // server has no destination for this connection, even after a later wake.
    if (!canRelay()) {
      ws.close(1013, 'game server unavailable');
      return;
    }
    const udp = dgram.createSocket('udp4');
    let proxyPort = 0;
    let closed = false;

    function cleanup() {
      if (closed) return;
      closed = true;
      peers.delete(retire);
      if (registry && proxyPort) registry.delete(proxyPort);
      try { udp.close(); } catch (e) { /* already closed */ }
    }
    function retire(code, reason) {
      if (closed) return;
      cleanup();
      try { ws.close(code, reason); } catch (e) { /* already closed */ }
    }
    function active() {
      if (closed || ws.readyState !== ws.OPEN) return false;
      if (canRelay()) return true;
      retire(1012, 'game server sleeping');
      return false;
    }
    peers.add(retire);
    ws.on('close', cleanup);
    ws.on('error', cleanup);
    udp.on('listening', () => {
      if (closed) {
        // A close can race UDP bind. Release the late socket without registering it.
        try { udp.close(); } catch (e) { /* already closed */ }
        return;
      }
      if (!active()) return;
      proxyPort = udp.address().port;
      if (registry) {
        registry.set(proxyPort, { ws: ws, address: address });
      }
    });

    udp.on('message', (msg) => {
      if (active()) ws.send(msg, { binary: true });
    });
    udp.on('error', () => retire(1011, 'game transport unavailable'));

    ws.on('message', (data, isBinary) => {
      if (!active()) return;
      if (!isBinary) { retire(1003, 'binary game datagrams required'); return; }
      const buf = Buffer.isBuffer(data) ? data : Buffer.from(data);
      if (isPortAnnouncement(buf)) return;
      udp.send(buf, destPort, destHost, error => {
        if (error) retire(1011, 'game transport unavailable');
      });
    });
    udp.bind(0, '127.0.0.1');
  });

  wss.closeAll = () => {
    for (const retire of peers) retire(1012, 'game server sleeping');
  };
  return wss;
}

function listenProxy(port, opts) {
  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'content-type': 'text/plain' });
    res.end('etjs websocket game proxy\n');
  });
  // The standalone proxy has no managed process.
  attachWsProxy(server, Object.assign({ canRelay: () => true }, opts));
  return new Promise((resolve) => {
    server.listen(port, '0.0.0.0', () => resolve(server));
  });
}

module.exports = {
  isPortAnnouncement: isPortAnnouncement,
  attachWsProxy: attachWsProxy,
  listenProxy: listenProxy
};
