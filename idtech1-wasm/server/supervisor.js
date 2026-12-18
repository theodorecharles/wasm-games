#!/usr/bin/env node
'use strict';

const http = require('node:http');
const path = require('node:path');
const { execFileSync, spawn } = require('node:child_process');
const { randomUUID } = require('node:crypto');
const { attachClassicWebSocketProxy } = require('./classic-ws-proxy');
const { attachZandronumWebSocketProxy } = require('./zandronum-ws-proxy');
const { admissionOptions, watchAdmission } = require('./admission');
const { GAMES, matchGame, classicClosed, startClassicMatch,
  waitUntilClassicReady: waitForClassicBots, stopClassicMatch, classicMatchStatus, stopNativeClient } = require('./classic-match');

const FRAMEWORK_ROOT = path.resolve(process.env.WASM_GAME_FRAMEWORK_ROOT || '/opt/wasm-game-framework');
const { IdleServiceSupervisor, environmentOptions } = require(path.join(FRAMEWORK_ROOT, 'server/lifecycle.js'));

const PUBLIC_PORT = Number(process.env.WASM_GAME_HTTP_PORT || 8088);
const STATIC_PORT = Number(process.env.IDTECH1_STATIC_PORT || 8089);
const CLASSIC_PORT = Number(process.env.IDTECH1_CLASSIC_PORT || 2342);
const ZANDRONUM_PORT = Number(process.env.IDTECH1_ZANDRONUM_PORT || 10666);
const SITE_ROOT = path.resolve(process.env.WASM_GAME_SITE_ROOT || '/opt/game-site');
const CLASSIC_SERVER = String(process.env.IDTECH1_CLASSIC_SERVER || '/usr/games/chocolate-server');
const CLASSIC_BOT_ROOT = path.resolve(process.env.IDTECH1_CLASSIC_BOT_ROOT || '/opt/classic-bots');
const ZANDRONUM_SERVER = String(process.env.IDTECH1_ZANDRONUM_SERVER || '/opt/zandronum/zandronum-server');
const ZANDRONUM_ROOT = path.resolve(process.env.IDTECH1_ZANDRONUM_ROOT || path.dirname(ZANDRONUM_SERVER));
const DATA_ROOT = path.resolve(process.env.WASM_GAME_DATA_ROOT || '/data');
const DEPLOYMENT_VARIANT = String(process.env.WASM_GAME_VARIANT || 'suite');

function classicEngineVersion() {
  try {
    const value = execFileSync(CLASSIC_SERVER, ['--version'], {
      encoding: 'utf8', timeout: 3000, stdio: ['ignore', 'pipe', 'ignore']
    }).trim();
    return value || path.basename(CLASSIC_SERVER);
  } catch (_) {
    return path.basename(CLASSIC_SERVER);
  }
}

const CLASSIC_ENGINE = classicEngineVersion();

let classicProxy = null;
let activeHandle = null;
let zandronumProxy = null;
let activeEngine = 'classic';
let activeVariant = DEPLOYMENT_VARIANT === 'suite' ? 'doom2' : DEPLOYMENT_VARIANT;
let rotation = GAMES[activeVariant]?.maps;
// Keep two opponents for the first admitted player, then make room for
// additional players. The local relay puts every client on one host address.
const STARTING_BOTS = ['Chubbs', 'Crash', 'Deimos'];
const MODERN_SLOTS = 8;
let activeMatchId = '';
let selectionPending = Promise.resolve();
let launchLeaseUntil = 0;
const LAUNCH_LEASE_MS = Math.max(1000, Number(process.env.IDTECH1_LAUNCH_LEASE_MS) || 45000);

function json(response, statusCode, value) {
  const body = Buffer.from(JSON.stringify(value));
  response.writeHead(statusCode, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': body.length,
    'cache-control': 'no-store',
    'cross-origin-opener-policy': 'same-origin',
    'cross-origin-embedder-policy': 'require-corp',
    'x-content-type-options': 'nosniff'
  });
  response.end(body);
}

function publishPopulation(handle) {
  if (handle !== activeHandle || handle.stopping || handle.failure || !handle.population) return;
  const { humans } = handle.population;
  if (humans > 0) launchLeaseUntil = 0;
  if (lifecycle.status().humans !== humans) lifecycle.observeHumans(humans);
  if (handle.engine === 'zandronum') balanceBots(handle);
}

function cancelAdjustment(handle) {
  if (!handle.adjustment) return;
  clearTimeout(handle.adjustment.timer);
  handle.adjustment = null;
}

// Zandronum reads stdin one buffer at a time. Keep only one fixed command
// outstanding, wait for its native bot count change and re-evaluate the
// latest human count. Console output and browser text never select a command.
function balanceBots(handle) {
  if (handle !== activeHandle || !handle.ready || handle.stopping || handle.failure ||
      handle.child.exitCode !== null || handle.child.signalCode !== null) return;
  if (handle.controlFailed) {
    // Intermission can temporarily reject addbot. Only a fresh native
    // population sample can start another bounded attempt. Pipe errors
    // permanently disable adjustments for this particular child.
    if (!handle.retryAfter || handle.retryAfter === handle.population) return;
    handle.controlFailed = false;
    handle.retryAfter = null;
    handle.attempts = 0;
  }
  const { humans, bots } = handle.population;
  if (handle.adjustment?.before === bots) return;
  if (handle.adjustment) {
    cancelAdjustment(handle);
    handle.attempts = 0;
  }
  const desired = Math.max(0, STARTING_BOTS.length - humans);
  if (desired === bots) {
    handle.attempts = 0;
    return;
  }
  if (++handle.attempts > 3) {
    failControl(handle, true);
    return;
  }
  const pending = { before: bots };
  handle.adjustment = pending;
  pending.timer = setTimeout(() => {
    if (handle.adjustment !== pending) return;
    handle.adjustment = null;
    balanceBots(handle);
  }, 2000);
  pending.timer.unref?.();
  try {
    handle.child.stdin.write(desired < bots ? 'removebot\n' : 'addbot\n');
  } catch {
    failControl(handle);
  }
}

function failControl(handle, retry = false) {
  cancelAdjustment(handle);
  handle.retryAfter = retry ? handle.population : null;
  if (handle.stopping || handle.controlFailed) return;
  handle.controlFailed = true;
  process.stderr.write('Zandronum bot adjustment unavailable. Keeping the active match.\n');
}

function nativeFailure(error, handle) {
  if (handle !== activeHandle || handle.stopping) return;
  process.stderr.write(`${activeEngine} match failed: ${error.message}\n`);
  if (lifecycle.status().state === 'running') lifecycle.sleep('native process failed')
    .catch(failure => process.stderr.write(`Match cleanup failed: ${failure.message}\n`));
}

async function startClassic(context) {
  return startClassicMatch({
    variant: context.variant, map: context.map, server: CLASSIC_SERVER, port: CLASSIC_PORT,
    botRoot: CLASSIC_BOT_ROOT, dataRoot: DATA_ROOT, siteRoot: SITE_ROOT,
    graceMs: Number(process.env.IDTECH1_CLASSIC_LOBBY_GRACE_MS || 8000),
    netlog: /^(1|true|yes|on)$/i.test(String(process.env.IDTECH1_CLASSIC_NETLOG || '')),
    log: message => process.stdout.write(message),
    onPopulation: publishPopulation,
    onFailure: nativeFailure
  });
}

async function stopClassic(handle) {
  classicProxy?.closeAll(1012, 'classic server sleeping');
  await stopClassicMatch(handle);
}

async function startZandronum(context) {
  const variant = String(context.variant || 'doom2');
  const game = matchGame(variant, context.map);
  const args = [
    '-iwad', path.join(DATA_ROOT, game.iwad), '-port', String(ZANDRONUM_PORT),
    '-skill', '3', '+sv_updatemaster', 'false', '+deathmatch', '1',
    '+sv_maxclients', String(MODERN_SLOTS), '+sv_maxplayers', String(MODERN_SLOTS),
    '+sv_maxclientsperip', String(MODERN_SLOTS), '+map', game.map,
    ...STARTING_BOTS.flatMap(name => ['+addbot', name])
  ];
  const options = admissionOptions();
  options.stdio[0] = 'pipe';
  const child = spawn(ZANDRONUM_SERVER, args, {
    cwd: ZANDRONUM_ROOT,
    ...options
  });
  const handle = { child, output: '', stopping: false, engine: 'zandronum', variant,
    map: game.map, attempts: 0, ready: false };
  child.stdin?.on('error', () => failControl(handle));
  const capture = chunk => {
    handle.output = `${handle.output}${String(chunk)}`.slice(-32000);
    if (!handle.ready) {
      // The native banner can arrive in pieces or before bot creation.
      // Keep the last map even when the bounded log rolls past it.
      for (const banner of handle.output.matchAll(/\*\*\*\s+(MAP\d\d|E\dM\d):/gi))
        handle.loadedMap = banner[1].toUpperCase();
    }
    process.stdout.write(`[zandronum-server] ${chunk}`);
  };
  child.stdout.on('data', capture);
  child.stderr.on('data', capture);
  watchAdmission(handle, child, publishPopulation, nativeFailure);
  // Failed spawns emit error with neither a PID nor an exit event.
  child.once('error', error => { handle.failure = error; nativeFailure(error, handle); });
  child.once('exit', (code, signal) => {
    process.stdout.write(`zandronum-server exited code=${code} signal=${signal || 'none'}\n`);
    nativeFailure(new Error('Zandronum server exited'), handle);
  });
  return handle;
}

async function waitUntilZandronumReady(handle) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (handle.stopping) throw new Error('Zandronum stopped during startup');
    if (handle.failure) throw handle.failure;
    if (handle.child.exitCode !== null || handle.child.signalCode !== null) {
      throw new Error(`zandronum-server exited (${handle.child.signalCode || handle.child.exitCode}): ${handle.output}`);
    }
    if (handle.population?.bots === STARTING_BOTS.length && handle.loadedMap === handle.map) {
      handle.ready = true;
      balanceBots(handle);
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  if (!handle.population) throw new Error('Zandronum did not report native admission');
  throw new Error(`zandronum-server did not load ${handle.map} and its native bots: ${handle.output}`);
}

async function stopZandronum(handle) {
  zandronumProxy?.closeAll(1012, 'Zandronum server sleeping');
  handle.stopping = true;
  cancelAdjustment(handle);
  await stopNativeClient(handle);
}

async function startGame(context) {
  activeEngine = context.engine === 'zandronum' ? 'zandronum' : 'classic';
  activeVariant = String(context.variant || 'doom2');
  activeMatchId = randomUUID();
  launchLeaseUntil = 0;
  const handle = activeEngine === 'zandronum'
    ? await startZandronum(context)
    : await startClassic(context);
  handle.engine = activeEngine;
  activeHandle = handle;
  publishPopulation(handle);
  return handle;
}

async function waitUntilGameReady(handle) {
  return handle.engine === 'zandronum'
    ? waitUntilZandronumReady(handle)
    : waitForClassicBots(handle);
}

async function stopGame(handle) {
  if (activeHandle === handle) activeHandle = null;
  return handle.engine === 'zandronum' ? stopZandronum(handle) : stopClassic(handle);
}

const lifecycle = new IdleServiceSupervisor({
  ...environmentOptions(process.env),
  get maps() { return rotation; },
  start: startGame,
  waitUntilReady: waitUntilGameReady,
  stop: stopGame,
  onStatus: status => process.stdout.write(
    `idtech1 ${activeEngine} state=${status.state} humans=${status.humans}\n`)
});

function ensureEngine(engine, context) {
  const requested = engine === 'zandronum' ? 'zandronum' : 'classic';
  const variant = String(context?.variant || activeVariant);
  const operation = selectionPending.then(async () => {
    if (DEPLOYMENT_VARIANT !== 'suite' && variant !== DEPLOYMENT_VARIANT) {
      const error = new Error('This endpoint is locked to a different game variant.');
      error.statusCode = 409;
      throw error;
    }
    if (!Object.hasOwn(GAMES, variant)) {
      const error = new Error(`Unsupported deathmatch game: ${variant}`);
      error.statusCode = 409;
      throw error;
    }
    const status = lifecycle.status();
    const incompatible = activeEngine !== requested || activeVariant !== variant;
    if (status.state !== 'sleeping' && incompatible) {
      if (status.humans > 0 || Date.now() < launchLeaseUntil) {
        const error = new Error(`Deathmatch is busy with ${activeVariant} (${activeEngine}). Close that match and try again after its launch finishes.`);
        error.statusCode = 409;
        throw error;
      }
      await lifecycle.sleep(`switching to ${variant} (${requested})`);
    }
    if (!incompatible && requested === 'classic' && classicClosed(activeHandle)) {
      if (status.humans > 0 || activeHandle.phase !== 'playing') {
        const error = new Error('This Classic roster is full or closed. Join before the countdown ends, or wait for the next match.');
        error.statusCode = 409;
        throw error;
      }
      await lifecycle.sleep('new Classic match after all humans left');
    }
    if (!incompatible && requested === 'zandronum' && status.state === 'running' && status.humans >= MODERN_SLOTS) {
      const error = new Error('This deathmatch is full. Wait for a player to leave.');
      error.statusCode = 409;
      throw error;
    }
    // All selections go through this queue. The lifecycle samples the
    // allowlist only on a cold wake and overrides any browser map metadata.
    rotation = GAMES[variant].maps;
    await lifecycle.wake({ ...(context || {}), variant, engine: requested });
    if (context?.reason === 'browser launch' && lifecycle.status().humans === 0)
      launchLeaseUntil = Date.now() + LAUNCH_LEASE_MS;
    return publicStatus();
  });
  selectionPending = operation.catch(() => undefined);
  return operation;
}

function publicStatus() {
  const modern = activeEngine === 'zandronum';
  return Object.freeze({
    ...lifecycle.status(),
    mode: modern ? 'modernized' : 'classic',
    engine: modern ? 'Zandronum 3.3-alpha' : CLASSIC_ENGINE,
    variant: activeVariant,
    connect: modern ? `127.0.0.1:${ZANDRONUM_PORT}` : '1',
    wsPath: `${modern ? '/ws/zandronum' : '/ws/classic'}?match=${encodeURIComponent(activeMatchId)}`,
    peers: modern ? (zandronumProxy?.peerCount() || 0) : (classicProxy?.peerCount() || 0),
    ...(modern ? { bots: activeHandle?.population?.bots || 0, playerTarget: STARTING_BOTS.length,
      playerCapacity: MODERN_SLOTS, botControlFailed: Boolean(activeHandle?.controlFailed)
    } : classicMatchStatus(activeHandle))
  });
}

const staticServer = spawn(process.execPath, [path.join(FRAMEWORK_ROOT, 'server/static-server.js')], {
  env: {
    ...process.env,
    WASM_GAME_VARIANT: process.env.WASM_GAME_VARIANT || 'suite',
    WASM_GAME_HTTP_PORT: String(STATIC_PORT),
    WASM_GAME_SITE_ROOT: SITE_ROOT,
    WASM_GAME_SHELL_ROOT: process.env.WASM_GAME_SHELL_ROOT || path.join(FRAMEWORK_ROOT, 'dist')
  },
  stdio: ['ignore', 'inherit', 'inherit']
});

function proxyHttp(request, response) {
  const proxy = http.request({
    host: '127.0.0.1', port: STATIC_PORT, method: request.method,
    path: request.url, headers: request.headers
  }, upstream => {
    response.writeHead(upstream.statusCode, upstream.headers);
    upstream.pipe(response);
  });
  proxy.on('error', error => json(response, 502, { error: error.message || String(error) }));
  request.pipe(proxy);
}

async function readJson(request) {
  const chunks = [];
  let bytes = 0;
  for await (const chunk of request) {
    bytes += chunk.length;
    if (bytes > 4096) {
      const error = new Error('Wake metadata is too large.');
      error.statusCode = 413;
      throw error;
    }
    chunks.push(chunk);
  }
  if (!bytes) return {};
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch (_) {
    const error = new Error('Wake metadata must be JSON.');
    error.statusCode = 400;
    throw error;
  }
}

const server = http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (url.pathname === '/health' && request.method === 'GET') {
      return json(response, 200, { ok: true, state: lifecycle.status().state });
    }
    if (url.pathname === '/status' && request.method === 'GET') return json(response, 200, publicStatus());
    if (url.pathname === '/config.json' && request.method === 'GET') return json(response, 200, publicStatus());
    if (url.pathname === '/wake' && request.method === 'POST') {
      const metadata = await readJson(request);
      if (metadata.engine && !['classic', 'zandronum'].includes(metadata.engine)) {
        const error = new Error(`Unsupported id Tech 1 multiplayer engine: ${metadata.engine}`);
        error.statusCode = 409;
        throw error;
      }
      const selected = await ensureEngine(metadata.engine || 'classic', { ...metadata, reason: 'browser launch' });
      return json(response, 200, selected);
    }
    if (url.pathname === '/wake') return json(response, 405, { error: 'Method not allowed.' });
    proxyHttp(request, response);
  } catch (error) {
    json(response, error.statusCode || 500, { error: error.message || String(error) });
  }
});

function authorizeMatch(request, engine) {
  const url = new URL(request.url, 'http://localhost');
  return lifecycle.status().state === 'running' && activeEngine === engine &&
    (engine !== 'classic' || !classicClosed(activeHandle)) &&
    Boolean(activeMatchId) && url.searchParams.get('match') === activeMatchId;
}

function rejectMatch(socket) {
  socket.end('HTTP/1.1 409 Match changed\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
}

classicProxy = attachClassicWebSocketProxy(server, {
  path: '/ws/classic',
  destinationHost: '127.0.0.1',
  destinationPort: CLASSIC_PORT,
  authorize: request => authorizeMatch(request, 'classic'),
  reject: rejectMatch
});

zandronumProxy = attachZandronumWebSocketProxy(server, {
  path: '/ws/zandronum',
  destinationHost: '127.0.0.1',
  destinationPort: ZANDRONUM_PORT,
  authorize: request => authorizeMatch(request, 'zandronum'),
  reject: rejectMatch
});

let shuttingDown = false;
async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  classicProxy.closeAll(1012, 'server shutdown');
  zandronumProxy.closeAll(1012, 'server shutdown');
  server.close();
  staticServer.kill('SIGTERM');
  await lifecycle.sleep('shutdown').catch(() => undefined);
  process.exit(0);
}
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
staticServer.once('exit', code => {
  if (!shuttingDown && code) process.stderr.write(`Static server exited with code ${code}\n`);
});
server.listen(PUBLIC_PORT, '0.0.0.0', () => {
  process.stdout.write(`id Tech 1 supervisor listening on ${PUBLIC_PORT}\n`);
});
