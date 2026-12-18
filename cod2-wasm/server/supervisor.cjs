#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {createHash} = require('node:crypto');
const {createRuntime, VARIANT, MAP} = require('./runtime.cjs');
const {createRelay} = require('./relay.cjs');
const ADDRESS = '127.0.0.1';
const PORT = 28266;
const STATIC_PORT = 28265;
// The public listener sits behind the desktop proxy. No game ports are
// published directly. The local preview retains its loopback-only contract.
const container = process.env.COD2_SERVICE === 'desktop';
const HOST = container ? process.env.GAME_PUBLIC_HOST : ADDRESS + ':' + PORT;
if (!HOST) throw Error('Set GAME_PUBLIC_HOST for this container');
const ORIGIN = (container ? 'https://' : 'http://') + HOST;

function respond(res, code, data) {
  if (res.destroyed) return;
  res.writeHead(code, {'content-type': 'application/json', 'cache-control': 'no-store'});
  res.end(JSON.stringify(data));
}

function proxyStatic(req, res) {
  const upstream = http.request({host: ADDRESS, port: STATIC_PORT, method: req.method,
    path: req.url, headers: {...req.headers, host: ADDRESS + ':' + STATIC_PORT}}, source => {
    res.writeHead(source.statusCode, source.headers);
    source.on('error', () => res.destroy());
    source.pipe(res);
  });
  res.once('close', () => upstream.destroy());
  upstream.on('error', () => {
    if (res.headersSent) res.destroy();
    else respond(res, 502, {error: 'The local CoD2 browser preview is unavailable.'});
  });
  upstream.end();
}

function routes(runtime, relay, serve = proxyStatic) {
  const status = () => ({...runtime.status(), peers: relay.count()});
  const local = req => (container || req.socket.remoteAddress === ADDRESS) && req.headers.host === HOST;
  const sameOrigin = req => local(req) && req.headers.origin === ORIGIN;
  async function request(req, res) {
    if (!local(req) || (req.headers.origin && !sameOrigin(req))) return respond(res, 403, {});
    if (!/^\/(?!\/)/.test(req.url)) return respond(res, 400, {});
    const pathname = req.url.split('?')[0];
    if (pathname === '/wake') {
      if (req.method !== 'POST') return respond(res, 405, {});
      if (!sameOrigin(req)) return respond(res, 403, {});
      if (req.headers['content-type']?.split(';')[0].trim() !== 'application/json') return respond(res, 415, {});
      try {
        let size = 0;
        const chunks = [];
        for await (const chunk of req) {
          size += chunk.length;
          if (size > 4096) return respond(res, 413, {});
          chunks.push(chunk);
        }
        const input = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        if (input?.variant !== VARIANT || input.map !== MAP) return respond(res, 400, {});
      } catch (_) { return respond(res, 400, {}); }
      try {
        await runtime.wake();
        return respond(res, 200, status());
      } catch (error) {
        console.error('[cod2 preview]', error.message);
        return respond(res, 503, {error: 'The private match did not become ready.'});
      }
    }
    if (!['GET', 'HEAD'].includes(req.method)) return respond(res, 405, {});
    if (pathname === '/status') return respond(res, 200, status());
    if (pathname === '/health') return respond(res, 200, {state: status().state});
    if (pathname === '/ws') return respond(res, 426, {});
    if (container) return respond(res, 404, {});
    serve(req, res);
  }
  function upgrade(req, socket, head) {
    if (!sameOrigin(req) || req.url !== '/ws') return socket.destroy();
    relay.upgrade(req, socket, head);
  }
  return {request, upgrade};
}

function prepare() {
  const frameworkRoot = process.env.WASM_GAME_FRAMEWORK_ROOT || path.resolve(__dirname, '../../../wasm-game-framework');
  const packageRoot = path.join(process.env.COD2_NATIVE_BUILD ||
    path.join(os.homedir(), '.local/state/wasm-game-recovery/cod2-preview-server'), 'package');
  const files = fs.readFileSync(path.join(packageRoot, 'SHA256SUMS'), 'utf8').trim().split('\n');
  for (const name of ['cod2_lnxded', 'libSDL2-2.0.so.0']) {
    const hash = createHash('sha256').update(fs.readFileSync(path.join(packageRoot, name))).digest('hex');
    if (!files.includes(hash + '  ' + name)) throw Error('Native file changed ' + name);
  }
  if (!container) fs.accessSync('/usr/bin/bwrap', fs.constants.X_OK);
  const {createProvisioningStore} = require(path.join(frameworkRoot, 'server/provisioning.js'));
  const site = path.resolve(__dirname, '../site');
  const manifest = require(path.join(site, 'wasm-game-data.json')).variants[VARIANT];
  const store = createProvisioningStore({manifest, validatorRoot: site,
    dataRoot: container ? '/game' : path.join(os.homedir(), 'wasm-game-data/cod2')});
  // The neighboring RTCW checkout already installs and pins ws for this workspace.
  const wsRoot = path.resolve(__dirname, '../../idtech3-wasm/games/rtcw/server');
  const {WebSocketServer} = require(require.resolve('ws', {paths: [__dirname, wsRoot]}));
  return {frameworkRoot, packageRoot, store, WebSocketServer};
}

async function main() {
  const preview = prepare();
  if (process.argv.length !== 3 || process.argv[2] !== '--serve') {
    const data = await preview.store.status();
    if (!data.ready || data.files.length !== 28) throw Error('CoD2 archive validation failed.');
    console.log('Verified the native package, relay dependency and 28 local archives. No server started.');
    return;
  }
  if (container) {
    // In production the dedicated server runs inside the same read-only
    // container as its supervisor. Use the shipped 32-bit loader and libraries.
    preview.launch = (_program, args, options) => {
      const start = args.lastIndexOf('/runtime/cod2_lnxded');
      if (start < 0) throw Error('Missing native executable');
      fs.mkdirSync('/tmp/profile', {recursive:true});
      return require('node:child_process').spawn('/opt/lib32/ld-linux.so.2', [
        '--library-path', '/opt/lib32:/opt/package', '/opt/package/cod2_lnxded', ...args.slice(start + 1)
      ], {...options, cwd:'/game', env:{...options.env, HOME:'/tmp/profile'}});
    };
  }
  const runtime = createRuntime({...preview, disconnect: () => relay.disconnect()});
  const relay = createRelay({...preview, running: () => runtime.status().state === 'running'});
  const {request, upgrade} = routes(runtime, relay);
  const server = http.createServer(request);
  server.on('upgrade', upgrade);
  server.listen(PORT, container ? '0.0.0.0' : ADDRESS, () => console.log(ORIGIN + '/?game=cod2-mp&join=managed'));
  async function shutdown() {
    server.close();
    relay.disconnect();
    await runtime.shutdown();
    server.closeAllConnections();
  }
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);
}

if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
module.exports = {routes, prepare};
