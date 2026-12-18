#!/usr/bin/env node
// Opt in with the directory containing the three managed client files. Use
// the packaged worker's queue and linked engine's actual idPort functions.
// The only socket is an in-memory fake. Never start main or load a game.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

assert.equal(process.argv.length, 3, 'Usage: node scripts/test-q4-datagram-bridge.mjs <managed-client-dir>');
const read = name => readFileSync(path.join(process.argv[2], name));
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const worker = read('q4-worker.js').toString();
const glue = read('openQ4-client_wasm32.js').toString();
const binary = read('openQ4-client_wasm32.wasm');
const engine = await WebAssembly.compile(binary);

// Reject the ordinary build before engine instantiation. Its idPort uses
// conventional socket operations and must never be driven by this fixture.
const imports = WebAssembly.Module.imports(engine);
for (const suffix of ['ManagedNetwork', 'DatagramOpen', 'DatagramClose', 'DatagramSend', 'DatagramReceive']) {
  const name = 'Q4WASM_' + suffix;
  assert(imports.some(x => x.name === name && x.kind === 'function' && x.module === 'env'),
    'Expected a managed MP Wasm build with ' + name);
  assert(glue.includes('function ' + name + '('), 'Managed bridge missing from linked JS ' + name);
}
assert.match(worker, /message\.managedMultiplayer === true/);
assert.match(worker, /'\+connect', '127\.0\.0\.1:28004'/);

const sockets = [];
class MockSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.bufferedAmount = 0;
    this.outgoing = [];
    sockets.push(this);
  }
  open() { this.readyState = 1; this.onopen(); }
  send(data) { this.outgoing.push(data); }
  inject(data) { this.onmessage({data: data.buffer}); }
  close() { this.readyState = 3; }
}

// Load only top-level worker declarations. No start event, filesystem or
// network API is present. Keep typed arrays in one realm for instanceof.
const root = 'https://fixture.invalid/path/';
const workerScope = {URL, Uint8Array, ArrayBuffer, WebSocket: MockSocket};
workerScope.self = workerScope;
vm.runInNewContext(worker, workerScope, {filename: 'q4-worker.js', timeout: 5000});
const events = [];
const adapter = workerScope.createQ4ManagedNetwork({
  pageUrl: root + 'q4-worker.js',
  WebSocket: MockSocket,
  onError: message => events.push(message),
  onClose: () => events.push('closed')
});

let api;
const ready = Promise.withResolvers();
const Module = {
  noInitialRun: true,
  q4ManagedNetwork: adapter,
  onRuntimeInitialized: () => ready.resolve(),
  onAbort: ready.reject,
  instantiateWasm(imports, receive) {
    WebAssembly.instantiate(engine, imports).then(instance => {
      api = instance.exports;
      receive(instance, engine);
    }).catch(ready.reject);
    return {};
  }
};
const scope = {
  Module, WebAssembly, TypeError, WorkerGlobalScope: function() {},
  location: {href: root + 'openQ4-client_wasm32.js'}, URL, TextDecoder, TextEncoder,
  console, performance, crypto: globalThis.crypto, setTimeout, clearTimeout, setInterval, clearInterval,
  Uint8Array, ArrayBuffer, postMessage() {}, navigator: {hardwareConcurrency: 1},
  addEventListener() {}, removeEventListener() {}
};
scope.self = scope;
vm.runInNewContext(glue, scope, {filename: 'openQ4-client_wasm32.js', timeout: 10000});
await ready.promise;
assert.equal(scope.Q4WASM_ManagedNetwork(), 1);
assert.equal(sockets.length, 0);

// Allocate separate space for the port, two netadr_t values, size, C strings
// and two 16 KiB buffers. In the supplied wasm32 struct the IPv4 bytes start
// at offset 4 and the host-order port is at 28. Skip the two padding bytes.
const limit = 16384;
const port = api.malloc(40000);
assert(port > 0);
const addr = port + 112, from = addr + 48, size = from + 48;
const input = port + 1024, output = port + 20000;
const bytes = new Uint8Array(api.memory.buffer);
const view = new DataView(api.memory.buffer);
const readSize = () => view.getInt32(size, true);
const text = (pointer, value) => {
  bytes.set(Buffer.from(value + '\0'), pointer);
  return pointer;
};
const cvars = view.getUint32(api.cvarSystem.value, true);
assert(cvars > 0);
const setModule = name => api._ZN17idCVarSystemLocal13SetCVarStringEPKcS1_i(
  cvars, text(port + 320, 'com_activeGameModule'), text(port + 370, name), 0);
const init = number => api._ZN6idPort11InitForPortEi(port, number);
const parse = value => api._Z18Sys_StringToNetAdrPKcP8netadr_tb(text(port + 256, value), addr, 1);
const send = length => api._ZN6idPort10SendPacketE8netadr_tPKvi(port, addr, input, length);
const get = (capacity, timeout) => timeout === undefined
  ? api._ZN6idPort9GetPacketER8netadr_tPvRii(port, from, output, size, capacity)
  : api._ZN6idPort17GetPacketBlockingER8netadr_tPvRiii(port, from, output, size, capacity, timeout);
const close = () => api._ZN6idPort5CloseEv(port);
let checks = 0, received = 0;
function check(actual, expected) {
  assert.deepEqual(actual, expected);
  checks++;
}

api._ZN6idPortC1Ev(port);
try {
  setModule('game_sp');
  check(init(-1), 0);
  setModule('game_mp');
  check(init(28004), 0);
  check(init(-1), 1);
  check(parse('bad.invalid'), 0);
  check(parse('localhost:1234'), 0);
  check(parse('127.0.0.1:28004'), 1);
  check(view.getUint16(addr + 28, true), 28004);
  check(get(128, 10000), 0);
  check(readSize(), 0);

  const small = Uint8Array.of(0, 17, 33, 255, 0);
  bytes.set(small, input);
  for (const n of [-1, 0, limit + 1]) send(n);
  view.setUint16(addr + 28, 28005, true);
  send(small.length);
  view.setUint16(addr + 28, 28004, true);
  bytes[addr + 7] = 2;
  send(small.length);
  check(sockets.length, 0);
  check(parse('localhost:28004'), 1);
  send(small.length);
  check(sockets.length, 1);
  const [peer] = sockets;
  check(peer.url, 'wss://fixture.invalid/path/api/quake4/relay');
  check(peer.binaryType, 'arraybuffer');
  check(peer.outgoing.length, 0);
  bytes.fill(61, input, input + small.length);
  peer.open();
  check(peer.outgoing[0], small);
  peer.inject(small);
  check(get(small.length, 0), 1);
  check(readSize(), small.length);
  check(bytes.slice(output, output + small.length), small);
  check(bytes.slice(addr, addr + 30), bytes.slice(from, from + 30));
  check(get(small.length), 0);

  const large = Uint8Array.from({length: limit}, (_, i) => i * 31 + 1);
  bytes.set(large, input);
  send(limit);
  check(peer.outgoing[1], large);
  peer.inject(large);
  check(get(limit - 1), 0);
  check(readSize(), 0);
  peer.inject(large);
  bytes[output + limit] = 229;
  check(get(limit, -1), 1);
  check(readSize(), limit);
  check(bytes.slice(output, output + limit), large);
  check(bytes[output + limit], 229);

  for (let i = 0; i < 160; i++) peer.inject(Uint8Array.of(i));
  while (get(1, 0)) {
    check(bytes[output], received++);
    assert(received <= 128);
  }
  check(received, 128);
  peer.inject(small);
  const stale = peer.onmessage;
  check(init(-1), 1);
  check(peer.readyState, 3);
  check(get(small.length), 0);
  send(small.length);
  check(sockets.length, 2);
  const next = sockets[1];
  next.open();
  stale({data: small.buffer});
  check(get(small.length), 0);
  next.inject(small);
  check(get(small.length), 1);
  check(readSize(), small.length);
  next.bufferedAmount = 1024 * 1024;
  send(small.length);
  check(next.outgoing.length, 1);
  close();
  close();
  check(next.readyState, 3);
  check(events, []);
} finally {
  api._ZN6idPortD1Ev(port);
  api.free(port);
  adapter.closeAll();
}
console.log(JSON.stringify({
  scope: 'Managed MP client idPort and packaged worker queue with an in-memory socket. No server handshake or game startup.',
  checks, highWaterPackets: received, largestPayload: limit, peers: sockets.length,
  worker: hash(worker), js: hash(glue), wasm: hash(binary)
}, null, 2));
