'use strict';
const http = require('node:http');
const path = require('node:path');
const crypto = require('node:crypto');
const {spawn} = require('node:child_process');
const {WebSocketServer} = require('ws');
const {attachManagedDatagramRelay} = require('./managed-datagram-relay.cjs');
const {createManagedRuntime} = require('./runtime.cjs');
const frameworkRoot = path.resolve(process.env.WASM_GAME_FRAMEWORK_ROOT || '/opt/wasm-game-framework');
const siteRoot = path.resolve(process.env.WASM_GAME_SITE_ROOT || '/opt/game-site');
const dataRoot = path.resolve(process.env.WASM_GAME_DATA_ROOT || '/data');
const nativeRoot = path.resolve(process.env.Q4_NATIVE_ROOT || '/opt/quake4-native');
const httpPort = Number(process.env.WASM_GAME_HTTP_PORT || 8088);
const staticPort = Number(process.env.Q4_STATIC_PORT || 8089);
const gamePort = Number(process.env.Q4_GAME_PORT || 28004);
const variant = process.env.WASM_GAME_VARIANT || 'quake4-mp';
const managedMultiplayer = variant === 'quake4-mp';
if (!managedMultiplayer) throw new Error('Use the dedicated Quake 4 MP image.');
for (const port of [httpPort, staticPort, gamePort]) {
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid Quake 4 service port.');
}
if (httpPort === staticPort) throw new Error('Quake 4 public and static ports must differ.');
if (!process.env.WASM_GAME_SESSION_SECRET) process.env.WASM_GAME_SESSION_SECRET = crypto.randomBytes(32).toString('base64url');
const {createPasswordGate} = require(path.join(frameworkRoot, 'server/password-auth.js'));
const gate = createPasswordGate();
let relay, matchApi;
const runtime = createManagedRuntime({frameworkRoot, siteRoot, dataRoot, nativeRoot, port: gamePort,
  onDisconnect: () => relay?.disconnectAll()});
function json(response, code, value) {
  if (response.destroyed || response.headersSent) return;
  response.writeHead(code, {'content-type': 'application/json', 'cache-control': 'no-store',
    'cross-origin-opener-policy': 'same-origin', 'cross-origin-embedder-policy': 'require-corp',
    'x-content-type-options': 'nosniff'});
  response.end(JSON.stringify(value));
}
const server = http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (await gate.handle(request, response, url)) return;
    if (url.pathname === '/health') return json(response, 200, {ok: true, state: runtime.status().state});
    if (url.pathname.startsWith('/api/quake4/')) {
      if (!managedMultiplayer) return json(response, 404, {error: 'Multiplayer is not enabled for this variant.'});
      if (!gate.require(request, response)) return;
      const result = await matchApi(request,url.pathname);
      return json(response,result.code,result.value);
    }
    const proxy = http.request({host: '127.0.0.1', port: staticPort,
      method: request.method, path: request.url, headers: request.headers}, upstream => {
      response.writeHead(upstream.statusCode, upstream.headers);
      upstream.pipe(response);
    });
    proxy.on('error', () => json(response, 502, {error: 'Game site unavailable.'}));
    response.once('close', () => proxy.destroy());
    request.pipe(proxy);
  } catch (error) { json(response, 500, {error: 'Managed match unavailable.'}); }
});
relay = attachManagedDatagramRelay(server, {port: gamePort, WebSocketServer,
  publicOrigin: process.env.Q4_PUBLIC_ORIGIN,
  authorize: request => managedMultiplayer && gate.authenticated(request),
  // Only an explicit Play request starts a process. A late or stale socket
  // cannot restart a match after the native roster has gone idle.
  ensureDedicated() {
    if (runtime.status().state !== 'running') throw new Error('Use Play to start the match.');
  },
  onPeers: count => runtime.observePeers(count)});
matchApi = require('./api.cjs').createMatchApi({runtime,relay,publicOrigin:process.env.Q4_PUBLIC_ORIGIN});
const staticServer = spawn(process.execPath, [path.join(frameworkRoot, 'server/q4-static.cjs')], {
  env: {...process.env, WASM_GAME_VARIANT: process.env.WASM_GAME_VARIANT || 'quake4-mp', WASM_GAME_HTTP_PORT: String(staticPort),
    WASM_GAME_SITE_ROOT: siteRoot, WASM_GAME_DATA_ROOT: dataRoot}, stdio: ['ignore', 'inherit', 'inherit']
});
let stopping = false;
async function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  server.close();
  relay.close();
  await runtime.shutdown().catch(error => process.stderr.write(error.message + '\n'));
  staticServer.kill('SIGTERM');
  process.exit(code);
}
staticServer.once('error', () => void shutdown(1));
staticServer.once('exit', () => { if (!stopping) void shutdown(1); });
process.on('SIGTERM', () => void shutdown());
process.on('SIGINT', () => void shutdown());
server.listen(httpPort, '0.0.0.0', () => console.log(`Quake 4 managed service: tcp/${httpPort}; sleeping until Play.`));
