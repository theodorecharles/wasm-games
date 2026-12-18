#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const dgram = require('node:dgram');
const { randomUUID } = require('node:crypto');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { attachDatagramWebSocketProxy } = require('./datagram-ws-proxy');

const FRAMEWORK_ROOT = path.resolve(process.env.WASM_GAME_FRAMEWORK_ROOT || '/opt/wasm-game-framework');
const { IdleServiceSupervisor, environmentOptions } = require(path.join(FRAMEWORK_ROOT, 'server/lifecycle.js'));
const PUBLIC_PORT = Number(process.env.WASM_GAME_HTTP_PORT || 8088);
const STATIC_PORT = Number(process.env.IDTECH2_STATIC_PORT || 8089);
const SITE_ROOT = path.resolve(process.env.WASM_GAME_SITE_ROOT || '/opt/game-site');
const DATA_ROOT = path.resolve(process.env.WASM_GAME_DATA_ROOT || '/data');
const Q1_PORT = Number(process.env.IDTECH2_Q1_PORT || 26000);
const Q2_PORT = Number(process.env.IDTECH2_Q2_PORT || 27910);
const Q1_SERVER = path.resolve(process.env.IDTECH2_Q1_SERVER || '/opt/frikbot/bin/nqserver');
const Q1_PROGS = path.resolve(process.env.IDTECH2_Q1_PROGS || '/opt/frikbot/progs.dat');
const Q2_SERVER = path.resolve(process.env.IDTECH2_Q2_SERVER || '/usr/lib/yamagi-quake2/q2ded');
const Q2_GAME = path.resolve(process.env.IDTECH2_Q2_GAME || '/opt/3zb2/game.so');
const Q2_ASSETS = path.resolve(process.env.IDTECH2_Q2_ASSETS || '/opt/3zb2/assets');
const Q2_XATRIX_GAME = path.resolve(process.env.IDTECH2_Q2_XATRIX_GAME || '/usr/lib/yamagi-quake2/xatrix/game.so');
const Q2_ROGUE_GAME = path.resolve(process.env.IDTECH2_Q2_ROGUE_GAME || '/usr/lib/yamagi-quake2/rogue/game.so');

const DEPLOYMENT_VARIANT = process.env.WASM_GAME_VARIANT || 'suite';
if (!['suite', 'quake', 'quake2', 'quake2-xatrix', 'quake2-rogue'].includes(DEPLOYMENT_VARIANT)) {
  throw new Error('Unsupported id Tech 2 deployment variant.');
}
const LOCKED_ENGINE = DEPLOYMENT_VARIANT === 'suite' ? null : DEPLOYMENT_VARIANT === 'quake' ? 'quake' : 'quake2';
const LOCKED_EXPANSION = DEPLOYMENT_VARIANT === 'quake2-xatrix' ? 'xatrix' : DEPLOYMENT_VARIANT === 'quake2-rogue' ? 'rogue' : '';
let activeEngine = LOCKED_ENGINE || 'quake';
let activeMap = LOCKED_EXPANSION === 'xatrix' ? 'xdm1' : LOCKED_EXPANSION === 'rogue' ? 'rdm1' : activeEngine === 'quake2' ? 'q2dm1' : 'dm2';
let activeExpansion = LOCKED_EXPANSION;
let activeMode = 'deathmatch';
// Only choose a different map for a fresh deathmatch. Keep the stock
// default and both authored co-op entry maps. Accept only known levels
// for the requested game. A concrete map takes precedence over rotation.
const campaignStart = { xatrix: 'xswamp', rogue: 'rmine1' };
const deathmatchMaps = {
  quake: ['dm2', 'dm3', 'dm4', 'dm5', 'dm6', 'dm1'],
  quake2: ['q2dm1', 'q2dm2', 'q2dm3', 'q2dm4', 'q2dm5', 'q2dm6', 'q2dm7', 'q2dm8'],
  xatrix: ['xdm1', 'xdm2', 'xdm3', 'xdm4', 'xdm5', 'xdm6', 'xdm7'],
  rogue: ['rdm1', 'rdm2', 'rdm3', 'rdm4', 'rdm5', 'rdm6', 'rdm7',
    'rdm8', 'rdm9', 'rdm10', 'rdm11', 'rdm12', 'rdm13', 'rdm14']
};
const nextMap = new Map();

function selectMap(engine, expansion, mode, map, rotate) {
  if (mode === 'campaign') return campaignStart[expansion];
  if (activeEngine === engine && activeExpansion === expansion && activeMode === mode &&
      lifecycle.status().state === 'running') return activeMap;
  const pool = expansion || engine;
  const levels = deathmatchMaps[pool];
  if (levels.includes(map)) return map;
  return levels[rotate ? (nextMap.get(pool) || 0) : 0];
}

let quakeProxy = null;
let quake2Proxy = null;
let activeHandle = null;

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

function existingFile(candidates, label) {
  const selected = candidates.find(candidate => fs.existsSync(candidate));
  if (!selected) throw new Error(`${label} was not found (${candidates.join(', ')}).`);
  return selected;
}

function linkOrCopy(source, destination) {
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  try { fs.symlinkSync(source, destination); } catch (_) { fs.copyFileSync(source, destination); }
}

function nativeProcessOptions(workdir) {
  return {
    cwd: workdir,
    env: { ...process.env, IDTECH2_ROSTER_FD: '3' },
    stdio: ['pipe', 'pipe', 'pipe', 'pipe']
  };
}

function quake2ProcessOptions(workdir) {
  const options = nativeProcessOptions(workdir);
  // q2ded rejects root. Only the disposable session belongs to nobody;
  // never follow the links into owner-supplied PAKs or installed modules.
  if (process.getuid?.() === 0) {
    options.uid = 65534;
    options.gid = 65534;
    const ownSession = directory => {
      for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
        const filename = path.join(directory, entry.name);
        if (entry.isDirectory()) ownSession(filename);
        else if (!entry.isSymbolicLink()) fs.chownSync(filename, options.uid, options.gid);
      }
      fs.chownSync(directory, options.uid, options.gid);
    };
    ownSession(workdir);
  }
  return options;
}

function botCount(value) {
  if (typeof value === 'string' && /^\d+$/.test(value)) value = Number(value);
  return Number.isSafeInteger(value) ? Math.max(0, Math.min(8, value)) : 2;
}

// The private fd carries complete native slot snapshots, independent of
// WebSocket peers and console output. See native-roster.h for the wire format.
function monitorRoster(handle, stream) {
  const slotBytes = 32;
  const frameBytes = 16 * slotBytes;
  let pending = Buffer.alloc(0);
  const current = () => activeHandle === handle && !handle.stopping && !hasExited(handle);
  const lost = () => {
    if (!current() || handle.rosterError) return;
    handle.rosterError = new Error('Dedicated server stopped reporting native slots.');
    if (lifecycle.status().state === 'running') {
      lifecycle.sleep('lost native slots').catch(error => process.stderr.write(`${error.message || error}\n`));
    }
  };
  stream.once('error', lost);
  stream.once('end', lost);
  stream.on('data', chunk => {
    if (!current() || handle.rosterError) return;
    pending = Buffer.concat([pending, chunk]);
    while (pending.length >= frameBytes) {
      const players = [];
      let bots = 0;
      for (let i = 0; i < frameBytes; i += slotBytes) {
        if (pending[i] === 0) continue;
        if (pending[i] === 66) { bots += 1; continue; } // B
        if (pending[i] !== 72) return lost(); // H
        const name = pending.toString('latin1', i + 1, i + slotBytes)
          .split('\0')[0].replace(/[^ -~]/g, '?').trim();
        players.push(name || 'Player');
      }
      pending = pending.subarray(frameBytes);
      handle.roster = { players: players.sort(), bots };
      if (players.length && handle.admission) clearAdmission(handle);
      if (players.length !== lifecycle.status().humans) lifecycle.observeHumans(players.length);
    }
  });
}

function captureProcess(child, prefix, metadata) {
  // One public identifier per native lifetime. A level change keeps it,
  // while a restart, mode change or new supervisor invalidates old joins.
  const handle = { child, stopping: false, roster: null, ...metadata, room: randomUUID() };
  activeHandle = handle;
  if (child.stdio?.[3]) monitorRoster(handle, child.stdio[3]);
  child.stdout.on('data', chunk => process.stdout.write(`[${prefix}] ${chunk}`));
  child.stderr.on('data', chunk => process.stdout.write(`[${prefix}] ${chunk}`));
  child.on('error', error => {
    // Spawn failure emits error and close, without an exit event.
    if (!child.pid) handle.spawnError = error;
    process.stderr.write(`${prefix} process error: ${error.message}\n`);
  });
  child.once('exit', (code, signal) => {
    process.stdout.write(`${prefix} exited code=${code} signal=${signal || 'none'}\n`);
    if (!handle.stopping) {
      if (activeHandle === handle && lifecycle.status().state === 'running') {
        lifecycle.sleep(`${prefix} exited`).catch(error => process.stderr.write(`${error.message || error}\n`));
      } else {
        // The supervisor may discard a failed startup before invoking stop.
        if (activeHandle === handle) activeHandle = null;
        fs.rmSync(handle.workdir, { recursive: true, force: true });
      }
    }
  });
  return handle;
}

function startQuake(context, workdir) {
  activeExpansion = '';
  activeMode = 'deathmatch';
  const id1 = path.join(workdir, 'id1');
  const frikbot = path.join(workdir, 'frikbot');
  fs.mkdirSync(id1, { recursive: true });
  fs.mkdirSync(frikbot, { recursive: true });
  const q1Root = fs.existsSync(path.join(DATA_ROOT, 'quake1')) ? path.join(DATA_ROOT, 'quake1') : DATA_ROOT;
  linkOrCopy(existingFile([path.join(q1Root, 'id1/pak0.pak'), path.join(q1Root, 'pak0.pak')], 'Quake pak0.pak'), path.join(id1, 'pak0.pak'));
  linkOrCopy(existingFile([path.join(q1Root, 'id1/pak1.pak'), path.join(q1Root, 'pak1.pak')], 'Quake pak1.pak'), path.join(id1, 'pak1.pak'));
  linkOrCopy(Q1_PROGS, path.join(frikbot, 'progs.dat'));
  activeMap = context.selectedMap;
  const configuredBots = botCount(context.bots);
  const args = ['-basedir', workdir, '-game', 'frikbot', '-dedicated', '16',
    '-port', String(Q1_PORT), '+skill', '2', '+deathmatch', '1', '+map', activeMap];
  // FrikBotNex accepts a native profile before the skill. Unknown names
  // are parsed as a numeric skill and would silently select zero.
  const profiles = ['Vincent', 'Bishop', 'Nomad', 'Hudson', 'Lore', 'Servo', 'Gort', 'Kryten'];
  for (let index = 0; index < configuredBots; index += 1) args.push('+addbot', profiles[index], '2');
  const child = spawn(Q1_SERVER, args, nativeProcessOptions(workdir));
  return captureProcess(child, 'quake-frikbot', { engine: 'quake', workdir });
}

function startQuake2(context, workdir) {
  // Portable mode writes beside the executable. Use a real copy so the
  // engine resolves that directory to this session, not /usr/lib or /root.
  const sessionServer = path.join(workdir, 'q2ded');
  fs.copyFileSync(Q2_SERVER, sessionServer);
  const q2Root = fs.existsSync(path.join(DATA_ROOT, 'quake2')) ? path.join(DATA_ROOT, 'quake2') : DATA_ROOT;
  for (const pak of ['pak0.pak', 'pak1.pak', 'pak2.pak']) {
    linkOrCopy(existingFile([path.join(q2Root, 'baseq2', pak), path.join(q2Root, pak)], `Quake II ${pak}`), path.join(workdir, 'baseq2', pak));
  }
  activeExpansion = ['xatrix', 'rogue'].includes(context.expansion) ? context.expansion : '';
  activeMode = context.mode === 'campaign' ? 'campaign' : 'deathmatch';
  const gameDirectory = activeExpansion || '3zb2';
  fs.mkdirSync(path.join(workdir, gameDirectory), { recursive: true });
  if (activeExpansion) {
    const expansionPak = existingFile([
      path.join(q2Root, activeExpansion, 'pak0.pak')
    ], `Quake II ${activeExpansion} pak0.pak`);
    linkOrCopy(expansionPak, path.join(workdir, activeExpansion, 'pak0.pak'));
    linkOrCopy(activeExpansion === 'xatrix' ? Q2_XATRIX_GAME : Q2_ROGUE_GAME,
      path.join(workdir, activeExpansion, 'game.so'));
  } else {
    linkOrCopy(Q2_GAME, path.join(workdir, '3zb2', 'game.so'));
    if (fs.existsSync(Q2_ASSETS)) {
      fs.cpSync(Q2_ASSETS, path.join(workdir, '3zb2'), { recursive: true });
      const archive = path.join(Q2_ASSETS, 'assets.zip');
      if (fs.existsSync(archive)) {
        const extracted = spawnSync('unzip', ['-oq', archive, '-d', workdir], { encoding: 'utf8' });
        if (extracted.status !== 0) throw new Error(`Could not extract 3ZB2 assets: ${extracted.stderr || extracted.error || 'unzip failed'}`);
      }
    }
  }
  activeMap = context.selectedMap;
  const configuredBots = activeExpansion ? 0 : botCount(context.bots);
  const args = ['-portable', '-datadir', workdir, '+set', 'dedicated', '1',
    '+set', 'deathmatch', activeMode === 'deathmatch' ? '1' : '0',
    '+set', 'coop', activeMode === 'campaign' ? '1' : '0',
    '+set', 'game', gameDirectory, '+set', 'maxclients', activeMode === 'campaign' ? '4' : '16',
    '+set', 'port', String(Q2_PORT), '+map', activeMap];
  if (configuredBots) args.push('+sv', 'spb', String(configuredBots));
  const child = spawn('stdbuf', ['-oL', '-eL', sessionServer, ...args], quake2ProcessOptions(workdir));
  return captureProcess(child, 'quake2-3zb2', { engine: 'quake2', workdir });
}

async function startGame(context) {
  activeEngine = context.engine === 'quake2' ? 'quake2' : 'quake';
  const workdir = fs.mkdtempSync(path.join(os.tmpdir(), `idtech2-${activeEngine}-`));
  try {
    return activeEngine === 'quake2' ? startQuake2(context, workdir) : startQuake(context, workdir);
  } catch (error) {
    fs.rmSync(workdir, { recursive: true, force: true });
    throw error;
  }
}

function hasExited(handle) {
  return handle.child.exitCode != null || handle.child.signalCode != null || Boolean(handle.spawnError);
}

async function waitUntilReady(handle, signal) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    signal?.throwIfAborted();
    if (hasExited(handle)) throw handle.spawnError || new Error(`${handle.engine} exited before loading the map.`);
    if (handle.rosterError) throw handle.rosterError;
    if (handle !== activeHandle || handle.stopping) throw new Error('Native startup superseded.');
    if (handle.roster && await probeNativeMap(handle.engine, activeMap)) {
      signal?.throwIfAborted();
      if (handle === activeHandle && !handle.stopping && !hasExited(handle) && !handle.rosterError) return;
    }
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  await stopGame(handle);
  throw new Error(handle.roster ? `${handle.engine} did not load ${activeMap}.` :
    `${handle.engine} did not report native slots.`);
}

// Native output can be buffered for tens of seconds after a map is playable.
// Query the loopback server using each engine's own status protocol.
const quakeInfo = Buffer.from('\x80\0\0\x0c\x02QUAKE\0\x03', 'latin1');
const quake2Info = Buffer.from('\xff\xff\xff\xffstatus\n', 'latin1');

async function probeNativeMap(engine, map) {
  return (await readNativeMap(engine)) === map;
}

function readNativeMap(engine) {
  const quake = engine === 'quake';
  return new Promise(resolve => {
    const socket = dgram.createSocket('udp4');
    const timer = setTimeout(() => { socket.close(); resolve(null); }, 250);
    socket.once('message', packet => {
      clearTimeout(timer);
      socket.close();
      let name;
      if (quake) {
        // CCREP_SERVER_INFO carries address, server name, map, then counters.
        if (packet.length > 8 && packet.readUInt32BE(0) === 0x80000000 + packet.length && packet[4] === 0x83) {
          const fields = packet.toString('latin1', 5).split('\0');
          if (fields.length >= 4) name = fields[2];
        }
      } else if (packet.length > 5 && packet.readInt32LE(0) === -1) {
        const info = packet.toString('latin1').split('\n')[1] || '';
        name = info.split('\\mapname\\')[1]?.split('\\')[0];
      }
      resolve(name && /^[a-z0-9_-]{1,63}$/i.test(name) ? name : null);
    });
    socket.once('error', () => {
      clearTimeout(timer);
      socket.close();
      resolve(null);
    });
    socket.send(quake ? quakeInfo : quake2Info, quake ? Q1_PORT : Q2_PORT, '127.0.0.1');
  });
}

async function stopGame(handle) {
  handle.stopping = true;
  clearAdmission(handle);
  if (activeHandle === handle) {
    activeHandle = null;
    (handle.engine === 'quake2' ? quake2Proxy : quakeProxy)?.closeAll(1012, 'game server sleeping');
  }
  if (!hasExited(handle)) {
    await new Promise(resolve => {
      const timer = setTimeout(() => handle.child.kill('SIGKILL'), 3000);
      handle.child.once('exit', () => { clearTimeout(timer); resolve(); });
      handle.child.kill('SIGTERM');
    });
  }
  fs.rmSync(handle.workdir, { recursive: true, force: true });
}

// A Play in the last two seconds of an empty room can race its idle stop.
// Admit at most one fixed grace interval per empty period. Neither status
// probes nor relay connections renew the deadline or count as humans.
function admissionDeadline(status) {
  if (status.state !== 'running' || status.keepAlive || status.humans ||
      status.idleSince == null || !(status.idleTimeoutMs > 0)) return 0;
  const idleDeadline = status.idleSince + status.idleTimeoutMs;
  const grace = Math.min(2000, status.idleTimeoutMs / 4);
  return idleDeadline - Date.now() <= grace ? idleDeadline + grace : 0;
}

function clearAdmission(handle) {
  if (handle.admission?.timer) clearTimeout(handle.admission.timer);
  handle.admission = null;
}

class RoomLifecycle extends IdleServiceSupervisor {
  sleep(reason) {
    const handle = activeHandle;
    const grant = handle?.admission;
    const status = this.status();
    const left = grant ? grant.until - Date.now() : 0;
    if (reason !== 'idle' || !grant || left <= 0 || status.state !== 'running' ||
        status.humans || status.idleSince !== grant.since) return super.sleep(reason);
    if (!grant.timer) {
      grant.timer = setTimeout(() => {
        if (activeHandle !== handle || handle.admission !== grant || handle.stopping) return;
        grant.timer = null;
        this.sleep('idle').catch(error => process.stderr.write(String(error.message || error)));
      }, Math.ceil(left));
      grant.timer.unref?.();
    }
    return Promise.resolve(status);
  }
}

const lifecycle = new RoomLifecycle({
  ...environmentOptions(process.env), maps: [], start: startGame,
  waitUntilReady, stop: stopGame,
  onStatus: status => process.stdout.write(`idtech2 ${activeEngine} state=${status.state} humans=${status.humans}\n`)
});

let joiningRoom = null;
let shuttingDown = false;

function checkAcceptingGames() {
  if (shuttingDown) throw Object.assign(new Error('Game server is shutting down.'), { statusCode: 503 });
}

async function ensureEngine(engine, context) {
  checkAcceptingGames();
  const requested = engine === 'quake2' ? 'quake2' : 'quake';
  const requestedExpansion = requested === 'quake2' && ['xatrix', 'rogue'].includes(context?.expansion)
    ? context.expansion
    : '';
  // Lock both HTTP wake and native WebSocket wake to this game/expansion.
  // Reject before sleeping an existing session or spawning a native process.
  if (LOCKED_ENGINE && (requested !== LOCKED_ENGINE || requestedExpansion !== LOCKED_EXPANSION ||
      context?.variant && context.variant !== DEPLOYMENT_VARIANT)) {
    throw Object.assign(new Error('This container is locked to another game variant.'), { statusCode: 409 });
  }
  const requestedMode = requestedExpansion && context?.mode === 'campaign' ? 'campaign' : 'deathmatch';
  // The framework owns context.map and sets it to null with no rotation.
  // Pass our independently selected, game-specific launch map separately.
  const rotateMaps = requestedMode === 'deathmatch' && context?.rotateMaps === true && context?.map === undefined;
  const requestedMap = selectMap(requested, requestedExpansion, requestedMode, context?.map, rotateMaps);
  // activeMode can still describe the last room during startup. The shared
  // lifecycle coalesces wakes without checking which game mode was requested.
  const identity = [requested, requestedExpansion, requestedMode, requestedMap].join('/');
  if (joiningRoom) {
    if (joiningRoom.identity !== identity) {
      throw Object.assign(new Error('A different game mode is starting.'), { statusCode: 409 });
    }
    return joiningRoom.promise;
  }
  const promise = joinRoom({ ...(context || {}), engine: requested, selectedMap: requestedMap, rotateMaps,
    mode: requestedMode, expansion: requestedExpansion });
  joiningRoom = { identity, promise };
  try {
    return await promise;
  } finally {
    joiningRoom = null;
  }
}

async function joinRoom(request) {
  const configurationChanged = activeEngine !== request.engine || activeExpansion !== request.expansion ||
    activeMode !== request.mode || activeMap !== request.selectedMap;
  if (lifecycle.status().state !== 'sleeping' && configurationChanged) {
    if (activeHandle?.admission?.until > Date.now()) {
      throw Object.assign(new Error('A player is joining the other game mode.'), { statusCode: 409 });
    }
    if (lifecycle.status().humans > 0) {
      throw Object.assign(new Error('Players are still in the other game mode.'), { statusCode: 409 });
    }
    await lifecycle.sleep('switching game modes');
    checkAcceptingGames();
  }
  if (!request.rotateMaps || lifecycle.status().state === 'running') return lifecycle.wake(request);
  const pool = request.expansion || request.engine;
  const maps = deathmatchMaps[pool];
  try {
    const result = await lifecycle.wake(request);
    // Advance only after an explicitly rotating cold start.
    // Readiness requires both native slots and a matching live map probe.
    if (result.state === 'running') {
      nextMap.set(pool, (maps.indexOf(request.selectedMap) + 1) % maps.length);
    }
    return result;
  } catch (error) {
    // Recover on the stock opening map if the next level fails to start.
    nextMap.delete(pool);
    throw error;
  }
}

// The launch map defines room identity. A level transition must not turn
// a subsequent Play into a request to replace the room.
async function roomStatus() {
  const handle = activeHandle;
  const current = () => handle && handle === activeHandle && !handle.stopping &&
    !hasExited(handle) && !handle.rosterError && handle.roster && lifecycle.status().state === 'running';
  if (current()) {
    // Share a bounded query across polls and never carry it to a new child.
    if (!handle.mapQuery && Date.now() >= (handle.nextMapCheck || 0)) {
      handle.mapQuery = readNativeMap(handle.engine).catch(() => null).then(name => {
        if (current()) {
          handle.observedMap = name;
          handle.nextMapCheck = Date.now() + 1000;
        }
      }).finally(() => { handle.mapQuery = null; });
    }
    if (handle.mapQuery) await handle.mapQuery;
  }
  const status = publicStatus();
  const admissionWake = current() && !handle.admission && admissionDeadline(status) > 0;
  return { ...status, ...(admissionWake ? { admissionWake: true } : {}),
    launchMap: status.map, map: current() ? handle.observedMap ?? null : null };
}

function publicStatus() {
  const status = lifecycle.status();
  const roster = status.state === 'running' && activeHandle && !hasExited(activeHandle) ?
    activeHandle.roster : null;
  const quake2 = activeEngine === 'quake2';
  const relay = quake2 ? quake2Proxy?.stats() : quakeProxy?.stats();
  return Object.freeze({
    ...status, variant: DEPLOYMENT_VARIANT, engine: activeEngine, map: activeMap,
    humans: roster?.players.length || 0, bots: roster?.bots || 0,
    expansion: activeExpansion || null, mode: activeMode,
    connect: quake2 ? `127.0.0.1:${Q2_PORT}` : `127.0.0.1:${Q1_PORT}`,
    wsPath: '/ws/' + activeEngine + (roster ? '?room=' + activeHandle.room : ''),
    players: roster?.players.slice() || [],
    peers: quake2 ? (quake2Proxy?.peerCount() || 0) : (quakeProxy?.peerCount() || 0),
    relay: relay || { clientPackets: 0, serverPackets: 0 }
  });
}

const staticServer = spawn(process.execPath, [path.join(FRAMEWORK_ROOT, 'server/static-server.js')], {
  env: { ...process.env, WASM_GAME_VARIANT: process.env.WASM_GAME_VARIANT || 'suite',
    WASM_GAME_HTTP_PORT: String(STATIC_PORT), WASM_GAME_SITE_ROOT: SITE_ROOT,
    WASM_GAME_SHELL_ROOT: process.env.WASM_GAME_SHELL_ROOT || path.join(FRAMEWORK_ROOT, 'dist') },
  stdio: ['ignore', 'inherit', 'inherit']
});

function proxyHttp(request, response) {
  const proxy = http.request({ host: '127.0.0.1', port: STATIC_PORT, method: request.method,
    path: request.url, headers: request.headers }, upstream => {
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
    if (bytes > 4096) throw Object.assign(new Error('Wake metadata is too large.'), { statusCode: 413 });
    chunks.push(chunk);
  }
  if (!bytes) return {};
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch (_) {
    throw Object.assign(new Error('Wake metadata must be JSON.'), { statusCode: 400 });
  }
}

const server = http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (url.pathname === '/health' && request.method === 'GET') return json(response, 200, { ok: true, state: lifecycle.status().state });
    if ((url.pathname === '/status' || url.pathname === '/config.json') && request.method === 'GET') return json(response, 200, await roomStatus());
    if (url.pathname === '/wake' && request.method === 'POST') {
      const metadata = await readJson(request);
      if (metadata.engine && !['quake', 'quake2'].includes(metadata.engine)) throw Object.assign(new Error('Unsupported id Tech 2 engine.'), { statusCode: 409 });
      await ensureEngine(metadata.engine || 'quake', { ...metadata, reason: 'browser launch' });
      const joined = activeHandle;
      const ready = lifecycle.status();
      const until = admissionDeadline(ready);
      if (joined && !joined.admission && until > Date.now()) {
        joined.admission = { since: ready.idleSince, until, timer: null };
      }
      const status = await roomStatus();
      // The child can exit while the map probe is in flight.
      if (!joined || joined !== activeHandle || status.state !== 'running') {
        throw Object.assign(new Error('Game room changed. Use Play to rejoin.'), { statusCode: 409 });
      }
      return json(response, 200, status);
    }
    if (url.pathname === '/wake') return json(response, 405, { error: 'Method not allowed.' });
    proxyHttp(request, response);
  } catch (error) {
    json(response, error.statusCode || 500, { error: error.message || String(error) });
  }
});

// Both browser adapters explicitly ensureRunning() before opening the relay.
// A stale socket cannot start a new match or switch a live room's variant.
function runningEngine(engine) {
  return !shuttingDown && lifecycle.status().state === 'running' && activeEngine === engine &&
    Boolean(activeHandle?.roster) && !activeHandle.rosterError && !activeHandle.stopping && !hasExited(activeHandle);
}

// The browser can finish loading *after* another Play has replaced an
// empty room. Check the address it received before allocating a new peer.
function matchesRoom(engine, request) {
  if (!runningEngine(engine) || !request?.url) return false;
  const rooms = new URL(request.url, 'http://localhost').searchParams.getAll('room');
  return rooms.length === 1 && rooms[0] === activeHandle.room;
}

async function requireRunningEngine(engine) {
  if (!runningEngine(engine)) {
    throw new Error('Use Play to wake this game before connecting.');
  }
}

quakeProxy = attachDatagramWebSocketProxy(server, {
  path: '/ws/quake', protocol: 'netquake', destinationPort: Q1_PORT,
  canConnect: request => matchesRoom('quake', request),
  ensureDedicated: () => requireRunningEngine('quake')
});
quake2Proxy = attachDatagramWebSocketProxy(server, {
  path: '/ws/quake2', protocol: 'quake2', destinationPort: Q2_PORT,
  canConnect: request => matchesRoom('quake2', request),
  ensureDedicated: () => requireRunningEngine('quake2')
});

async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  quakeProxy.closeAll(1012, 'server shutdown');
  quake2Proxy.closeAll(1012, 'server shutdown');
  server.close();
  staticServer.kill('SIGTERM');
  await lifecycle.sleep('shutdown').catch(() => undefined);
  process.exit(0);
}
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
server.listen(PUBLIC_PORT, '0.0.0.0', () => process.stdout.write(`id Tech 2 supervisor listening on ${PUBLIC_PORT}\n`));
