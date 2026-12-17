import { playOwnerIntro } from './startup-video.js';
import { mountCampaignFiles } from './campaign-files.js';
import { offloadSaveIndex } from './save-index.js';
import { Net, Xash3D } from 'xash3d-fwgs';

import filesystemUrl from 'xash3d-fwgs/filesystem_stdio.wasm';
import xashUrl from '../native/xash-framework.wasm';
import menuUrl from '../native/menu-framework.wasm';
import webgl2Url from 'xash3d-fwgs/libref_webgl2.wasm';
import softUrl from 'xash3d-fwgs/libref_soft.wasm';
import extrasUrl from 'xash3d-fwgs/extras.pk3';
import hlClientUrl from '../native/valve/cl_dlls/client_emscripten_wasm32.wasm';
import hlServerUrl from '../native/valve/dlls/hl_emscripten_wasm32.wasm';
import bshiftClientUrl from '../native/bshift-client-framework.wasm';
import bshiftServerUrl from '../native/bshift-server-framework.wasm';
import opforClientUrl from '../native/opfor-client-framework.wasm';
import opforServerUrl from '../native/opfor-server-framework.wasm';
import csMenuUrl from '../native/cs-menu-framework.wasm';
import csClientUrl from '../native/cstrike/cl_dlls/client_emscripten_wasm32.wasm';
import csServerUrl from '../native/cstrike/dlls/cs_emscripten_wasm32.wasm';

const ROOT = '/rodir';
const VARIANTS = Object.freeze({
  'half-life': Object.freeze({ game: 'valve', multiplayer: 'optional' }),
  'blue-shift': Object.freeze({ game: 'bshift', multiplayer: false, client: bshiftClientUrl, server: bshiftServerUrl, dll: 'bshift' }),
  'opposing-force': Object.freeze({ game: 'gearbox', multiplayer: 'optional', client: opforClientUrl, server: opforServerUrl, dll: 'opfor' }),
  'counter-strike': Object.freeze({ game: 'cstrike', multiplayer: true })
});

let xash = null;
let engineState = 'launcher';
let persistentMount = null;
let releaseSaveIndex;
let lastEscapeAt = -Infinity;
let manifest = null;
let started = false;
let nativeReady = false;
let activeContext = null;
let telemetryTimer = 0;
let lastIdentityRetryAt = 0;
let shellView = 'launcher';
let loadingKind = null;
let loadProgress = 0;
let lastEngineLine = '';
let networkedHint = false;
let contextIsLost = false;
let pendingViewport = null;
let nativeViewport = '';
let nativeHudScale = 1;
let pointerLockStamp = null;
let pendingMenuKey = null;
let menuPress = null;
let menuActivation = null;
let captureControls = null;
let uncapturedSince = null;
let fatal = false;
let graphicsNotice = null;
let fpsBaseline = null;
const controllerHeld = new Set();
const controllerBlocked = new Set();
let controllerMode = null;
let previousActions = null;
let controllerLookX = 0;
let controllerLookY = 0;
let quality = null;
let qualitySettings = null;

// All three profiles retain the native WebGL 2 viewport and game lighting.
const QUALITY_PROFILES = Object.freeze({
  webgl2: { r_shadows: 1, r_detailtextures: 1, r_sprite_lighting: 1, r_decals: 512 },
  balanced: { r_shadows: 0, r_detailtextures: 0, r_sprite_lighting: 1, r_decals: 256 },
  performance: { r_shadows: 0, r_detailtextures: 0, r_sprite_lighting: 0, r_decals: 64 }
});

const CONTROLLER_ACTION = Object.freeze({
  forward: 0, backward: 1, left: 2, right: 3,
  attack: 4, altAttack: 5, jump: 6, crouch: 7, reload: 8, use: 9,
  nextWeapon: 10, previousWeapon: 11, scoreboard: 12, menu: 13,
  sprint: 14, melee: 15, enter: 16, up: 17, down: 18, menuLeft: 19, menuRight: 20
});

const NATIVE_STATES = Object.freeze(['menu', 'gameplay', 'paused', 'debrief', 'loading']);

function websocketEndpoint(context) {
  const override = new URLSearchParams(location.search).get('server');
  if (!override) {
    const url = new URL(context.framework.publicUrl('/websocket'), location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return url;
  }

  let url;
  try {
    url = override.includes('://')
      ? new URL(override)
      : new URL(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${override}`);
  } catch (_) {
    throw new Error('The ?server= override must be a WebSocket host[:port] or ws(s) URL.');
  }
  if (!['ws:', 'wss:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new Error('The ?server= override must identify a plain ws(s) WebSocket endpoint.');
  }
  if (url.pathname === '/' || !url.pathname) url.pathname = '/websocket';
  if (url.pathname !== '/websocket') {
    throw new Error('The GoldSource WebRTC bridge must be exposed at /websocket.');
  }
  return url;
}

// Opt-in, DOM-visible input diagnostics for real browser acceptance. Keep
// normal launches unchanged and never record player-name/text-field input.
function installInputProof(context) {
  if (new URLSearchParams(location.search).get('proof') !== 'input-capture') return;
  const canvas = context.elements.canvas;
  const records = [];
  const record = (type, detail = {}) => {
    records.push({ type, at: Math.round(performance.now()),
      focused: document.hasFocus(), visibility: document.visibilityState,
      activated: navigator.userActivation?.isActive === true,
      captured: document.pointerLockElement === canvas,
      connected: canvas.isConnected, runtimeHidden: context.elements.runtime?.hidden,
      ...detail });
    if (records.length > 64) records.shift();
    document.documentElement.dataset.goldsourceInputProof = JSON.stringify(records);
  };
  const original = canvas.requestPointerLock;
  if (typeof original === 'function') {
    canvas.requestPointerLock = function (...args) {
      record('capture-request');
      try {
        const pending = original.apply(this, args);
        if (pending?.then) pending.then(
          () => record('capture-resolved'),
          error => record('capture-rejected', { name: String(error?.name || ''), message: String(error?.message || '') })
        );
        return pending;
      } catch (error) {
        record('capture-threw', { name: String(error?.name || ''), message: String(error?.message || '') });
        throw error;
      }
    };
  }
  const originalExit = document.exitPointerLock;
  if (typeof originalExit === 'function') {
    document.exitPointerLock = function (...args) {
      record('capture-exit', { stack: new Error().stack?.slice(0, 1500) });
      return originalExit.apply(this, args);
    };
  }
  for (const type of ['pointerdown', 'pointerup']) {
    canvas.addEventListener(type, event => record(type, { trusted: event.isTrusted, button: event.button }), true);
  }
  for (const type of ['pointerlockchange', 'pointerlockerror', 'visibilitychange']) {
    document.addEventListener(type, event => record(type, { trusted: event.isTrusted }));
  }
  for (const type of ['focus', 'blur']) window.addEventListener(type, () => record(type));
  record('installed');
}

// Local development WebRTC bridge (runtime/counter-strike/start.sh).
// Only root-path HTTP loopback development may fall back here. Public/prefixed
// deployments must never try a service on the player's own computer.
// Port 4190 (Sieve) is blocked by the Fetch/WebSocket standard.
const BRIDGE_FALLBACK = '127.0.0.1:4192';

class WebRtcXash extends Xash3D {
  constructor(options, endpoint) {
    super(options);
    this.endpoint = endpoint;
    this.allowLocalFallback = options.localBridgeFallback === true;
    this.connectionAborted = false;
    this.cancelConnect = null;
    this.connectionGeneration = 0;
    this.channels = new Set();
    this.net = new Net(this);
    // TEMP: trace which net syscalls the engine invokes during connect.
    for (const m of ['socket', 'bind', 'connect', 'sendto', 'sendtoBatch', 'getaddrinfo', 'gethostbyname']) {
      const orig = this.net[m];
      this.net[m] = (...a) => {
        (this.diagNet = this.diagNet || {})[m] = (this.diagNet[m] || 0) + 1;
        return typeof orig === 'function' ? orig.apply(this.net, a) : 0;
      };
    }
    this.channel = null;
    this.receiveChannel = null;
    this.peer = null;
    this.socket = null;
    this.pendingCandidates = [];
    this.signalingVersion = null;
  }

  bridgeReady() {
    // A channel is assigned only on open. A close can predate its callback.
    const usable = channel => channel && channel.readyState !== 'closing' && channel.readyState !== 'closed';
    return Boolean(this.peer && !['failed', 'closed'].includes(this.peer.connectionState) &&
      usable(this.channel) && usable(this.receiveChannel));
  }

  async init() {
    try {
      await Promise.all([super.init(), this.connectWithFallback()]);
      if (!this.bridgeReady()) throw new Error('The multiplayer bridge closed during initialization.');
    } catch (error) { this.connectionAborted = true; this.disposeConnection(); throw error; }
  }

  disposeConnection() {
    this.connectionGeneration += 1;
    this.cancelConnect?.(new Error('The multiplayer connection was closed.'));
    this.cancelConnect = null;
    if (this.socket) {
      this.socket.onmessage = this.socket.onerror = this.socket.onclose = null;
      this.socket.close();
      this.socket = null;
    }
    if (this.peer) {
      this.peer.onicecandidate = this.peer.onconnectionstatechange = this.peer.ondatachannel = null;
      this.peer.close();
      this.peer = null;
    }
    for (const channel of this.channels || []) {
      channel.onopen = channel.onmessage = channel.onerror = channel.onclose = null;
      channel.close();
    }
    this.channels?.clear();
    this.channel = null;
    this.receiveChannel = null;
    this.pendingCandidates = [];
    this.signalingVersion = null;
  }

  async connectWithFallback() {
    try {
      await this.connect();
    } catch (error) {
      this.disposeConnection();
      const fallback = new URL(`ws://${BRIDGE_FALLBACK}/websocket`);
      // A selected server is authoritative: its failure must not send the
      // player to an unrelated match. Only the implicit same-origin default
      // may fall back to the local development bridge.
      if (this.connectionAborted || !this.allowLocalFallback || new URLSearchParams(location.search).get('server') || this.endpoint.host === fallback.host) throw error;
      this.endpoint = fallback;
      try { await this.connect(); }
      catch (retryError) { this.disposeConnection(); throw retryError; }
    }
  }

  createPeer(resolve, reject) {
    if (this.peer) return;
    const peer = new RTCPeerConnection();
    this.peer = peer;
    const current = () => this.peer === peer && !this.connectionAborted;
    peer.onicecandidate = event => {
      if (current() && event.candidate && this.socket?.readyState === WebSocket.OPEN) {
        this.sendSignal('candidate', event.candidate.toJSON());
      }
    };
    let established = false;
    const failed = message => {
      if (!current()) return;
      if (established) this.disposeConnection();
      else reject(new Error(message));
    };
    peer.onconnectionstatechange = () => {
      if (['failed', 'closed'].includes(peer.connectionState)) {
        failed(`The multiplayer WebRTC connection ${peer.connectionState}.`);
      }
    };
    const directions = new Set();
    peer.ondatachannel = event => {
      const channel = event.channel;
      if (!current()) { channel.close(); return; }
      this.channels.add(channel);
      channel.binaryType = 'arraybuffer';
      // The bridge reads client packets on "read" and writes replies on
      // "write". Extra or repeated labels never form a usable pair.
      if (!['read', 'write'].includes(channel.label) || directions.has(channel.label)) return;
      directions.add(channel.label);
      channel.onclose = () => failed('A multiplayer data channel closed.');
      channel.onerror = () => {
        if (!established) failed('A multiplayer data channel failed to open.');
      };
      if (channel.label === 'write') {
        channel.onmessage = message => {
          const deliver = value => {
            if (!current() || channel !== this.receiveChannel) return;
            this.diagRecv = (this.diagRecv || 0) + 1;
            this.net.incoming.enqueue({
              ip: [127, 0, 0, 1], port: 8080,
              data: value instanceof Uint8Array ? value : new Uint8Array(value)
            });
          };
          if (message.data instanceof Blob) message.data.arrayBuffer().then(deliver, reject);
          else deliver(message.data);
        };
      }
      channel.onopen = () => {
        if (!current() || established) return;
        if (channel.label === 'read') this.channel = channel;
        else this.receiveChannel = channel;
        if (this.bridgeReady()) {
          established = true;
          resolve();
        }
      };
      if (channel.readyState === 'open') channel.onopen();
      else if (['closing', 'closed'].includes(channel.readyState)) channel.onclose();
    };
  }

  async handleSignal(message, resolve, reject) {
    if (this.connectionAborted) return;
    const generation = this.connectionGeneration;
    const decoded = this.decodeSignal(message.data);
    this.signalingVersion = decoded.version;
    this.createPeer(resolve, reject);
    const peer = this.peer;
    const current = () => this.connectionGeneration === generation && this.peer === peer && !this.connectionAborted;
    if (decoded.event === 'offer') {
      const data = decoded.data;
      await peer.setRemoteDescription(data);
      if (!current()) return;
      for (const candidate of this.pendingCandidates.splice(0)) {
        await peer.addIceCandidate(candidate);
        if (!current()) return;
      }
      const answer = await peer.createAnswer();
      if (!current()) return;
      await peer.setLocalDescription(answer);
      if (!current()) return;
      this.sendSignal('answer', answer);
    } else if (decoded.event === 'candidate') {
      if (peer.remoteDescription) await peer.addIceCandidate(decoded.data);
      else this.pendingCandidates.push(decoded.data);
    }
  }

  decodeSignal(raw) {
    const signal = JSON.parse(raw);
    if (Array.isArray(signal)) {
      const wireEvent = String(signal[0] || '');
      const separator = wireEvent.indexOf(':');
      if (separator <= 0 || !wireEvent.slice(0, separator).match(/^v\d+$/)) {
        throw new Error(`Unsupported multiplayer signaling event: ${wireEvent || '(empty)'}`);
      }
      return {
        version: wireEvent.slice(0, separator),
        event: wireEvent.slice(separator + 1),
        data: signal[1]
      };
    }
    const data = typeof signal.data === 'string' ? JSON.parse(signal.data) : signal.data;
    return { version: null, event: String(signal.event || ''), data };
  }

  sendSignal(event, data) {
    if (this.socket?.readyState !== WebSocket.OPEN) return;
    const message = this.signalingVersion
      ? [`${this.signalingVersion}:${event}`, data]
      : { event, data };
    this.socket.send(JSON.stringify(message));
  }

  connect() {
    return new Promise((resolve, reject) => {
      if (this.connectionAborted) { reject(new Error('The multiplayer connection was aborted.')); return; }
      let settled = false;
      const finish = callback => value => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (this.cancelConnect === fail) this.cancelConnect = null;
        callback(value);
      };
      const done = finish(resolve);
      const fail = finish(reject);
      this.cancelConnect = fail;
      const timer = setTimeout(() => fail(new Error(
        `Timed out connecting to the GoldSource WebRTC bridge at ${this.endpoint.href}`
      )), 20000);
      const socket = new WebSocket(this.endpoint);
      this.socket = socket;
      socket.onerror = () => fail(new Error(
        `Could not reach the GoldSource WebRTC bridge at ${this.endpoint.href}`
      ));
      socket.onclose = event => {
        if (!settled) fail(new Error(`The GoldSource signaling socket closed (${event.code}).`));
      };
      socket.onmessage = event => this.handleSignal(event, done, fail).catch(fail);
    });
  }

  sendto(packet) {
    this.diagSent = (this.diagSent || 0) + 1;
    this.diagLastLen = packet.data?.length;
    if (this.channel?.readyState === 'open') this.channel.send(packet.data.slice());
  }
}

function configurationFor(variant) {
  const selected = VARIANTS[variant];
  if (!selected) throw new Error(`Unsupported GoldSource variant: ${variant}`);
  return selected;
}

function ownerPolicy(context) {
  const root = manifest;
  const selected = root?.variants?.[context.variant];
  if (!selected?.files?.length) throw new Error(`No game-data policy exists for ${context.variant}.`);
  return {
    namespace: selected.namespace || root.namespace,
    version: selected.version || root.version,
    // Keep the manifest's SHA-256 policy on warm reads as well. A valid
    // header and byte count do not rule out a damaged archive.
    files: selected.files.filter(file => file.mount !== false)
  };
}

async function loadManifest(context) {
  if (!manifest) {
    const response = await fetch(context.framework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' });
    if (!response.ok) throw new Error(`Game-data manifest failed with HTTP ${response.status}.`);
    manifest = Object.freeze(await response.json());
  }
  return manifest;
}

async function writeBlob(FS, path, blob) {
  const slash = path.lastIndexOf('/');
  if (slash > 0) FS.mkdirTree(path.slice(0, slash));
  const stream = FS.open(path, 'w');
  try {
    for (let offset = 0; offset < blob.size; offset += 4 * 1024 * 1024) {
      const bytes = new Uint8Array(await blob.slice(offset, offset + 4 * 1024 * 1024).arrayBuffer());
      FS.write(stream, bytes, 0, bytes.length, offset);
    }
  } finally {
    FS.close(stream);
  }
}

async function waitForNativeMain(instance, timeoutMs = 30000) {
  const startedAt = performance.now();
  while (!instance?.em?.Module?.calledRun) {
    if (fatal) return;
    if (performance.now() - startedAt >= timeoutMs) {
      throw new Error('Xash native startup timed out before main completed.');
    }
    await new Promise(resolve => setTimeout(resolve, 10));
  }
}

function trackPersistentWrites(FS, mount) {
  if (!mount || typeof FS.write !== 'function') return;
  const originalWrite = FS.write.bind(FS);
  const writtenSaves = new WeakSet();
  FS.write = (stream, ...args) => {
    const written = originalWrite(stream, ...args);
    const path = String(stream?.path || (stream?.node && typeof FS.getPath === 'function' ? FS.getPath(stream.node) : '') || '');
    if (path === mount.root || path.startsWith(`${mount.root}/`) ||
        path === '/rwdir' || path.startsWith('/rwdir/')) {
      mount.markDirty();
      if (/\/save\/[^/]+\.(?:sav|bmp)$/i.test(path)) writtenSaves.add(stream);
    }
    return written;
  };
  if (typeof FS.close !== 'function') return;
  // Xash writes each slot in pieces, then closes the archive and writes its
  // preview. Start syncing completed saves before the ordinary write timer,
  // even if the player quits right away. Loading a slot must not resave it.
  const originalClose = FS.close.bind(FS);
  let queued = false;
  FS.close = (stream, ...args) => {
    const result = originalClose(stream, ...args);
    if (writtenSaves.delete(stream) && !queued) {
      queued = true;
      Promise.resolve().then(() => {
        queued = false;
        if (persistentMount === mount) return mount.save();
      }).catch(error => activeContext?.log(error));
    }
    return result;
  };
}

function bindWritableRoot(FS, root) {
  try { FS.rmdir('/rwdir'); } catch (_) {}
  FS.symlink(root, '/rwdir');
}

function renderSize(detail) {
  const requestedWidth = Number(detail?.requestedWidth ?? detail?.bufferWidth);
  const requestedHeight = Number(detail?.requestedHeight ?? detail?.bufferHeight);
  if (!Number.isFinite(requestedWidth) || !Number.isFinite(requestedHeight) ||
      requestedWidth <= 0 || requestedHeight <= 0) return null;
  // Requested dimensions are CSS pixels. A buffer-only callback already
  // describes a drawable, including after a WebGL context restoration.
  const css = detail.requestedWidth != null && detail.requestedHeight != null;
  const maxDpr = Number(activeContext?.config?.maxDpr) || 1;
  const dpr = css ? Math.min(maxDpr, Number(window.devicePixelRatio) || 1) : 1;
  const density = Math.min(dpr, Math.sqrt(3840 * 2160 / (requestedWidth * requestedHeight)),
    4096 / Math.max(requestedWidth, requestedHeight));
  // Limit extra pixels to a 4K frame. Keep the aspect ratio, existing large
  // 1x windows and Xash's minimum size during live window resizing.
  const scale = Math.max(1, density, 320 / requestedWidth, 240 / requestedHeight);
  const width = Math.round(requestedWidth * scale);
  const height = Math.round(requestedHeight * scale);
  return width <= 16384 && height <= 16384 ? { bufferWidth: width, bufferHeight: height } : null;
}

function hudScale(width, height) {
  if (!(activeContext?.config?.maxDpr > 1)) return 1;
  return Math.max(1, Math.min(2, Math.round(Math.min(width / 1600, height / 900))));
}

function synchronizeNativeViewport(detail) {
  const size = renderSize(detail);
  if (!size || fatal) return;
  // Retain logical dimensions until native startup. Recomputing from a
  // scaled buffer on each resize would compound the density multiplier.
  pendingViewport = detail;
  const { bufferWidth: width, bufferHeight: height } = size;
  const canvas = activeContext?.elements.canvas;
  if (!canvas || contextIsLost) return;
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  if (!nativeReady || !xash?.running) return;
  const viewport = `${width}x${height}`;
  globalThis.__goldsourceNativeViewport = viewport;
  if (viewport === nativeViewport) return;
  nativeViewport = viewport;
  nativeCall('WasmGame_Resize', null, ['number', 'number'], [width, height]);
  const scale = hudScale(width, height);
  if (scale !== nativeHudScale && nativeReady) {
    nativeHudScale = scale;
    xash.Cmd_ExecuteString(`hud_scale ${scale}`);
  }
}

function engineOptions(context, selected, networked) {
  const publicUrl = context.framework.publicUrl;
  const isCs = context.variant === 'counter-strike';
  const preferences = context.preferences.values();
  const playerName = safePlayerName(preferences.playerName);
  const fps = Math.max(30, Math.min(120, Number(preferences.targetFps) || 120));
  synchronizeNativeViewport(pendingViewport || {
    bufferWidth: context.elements.canvas.width || 1280,
    bufferHeight: context.elements.canvas.height || 720
  });
  const { width, height } = context.elements.canvas;
  nativeHudScale = hudScale(width, height);
  const argumentsList = [
    '-windowed', '-width', String(width), '-height', String(height),
    // The framework owns device selection, deadzones and disconnects. Do not
    // let Xash poll a second controller when the player chooses Disabled.
    '-noenginejoy',
    '-rodir', ROOT,
    '-console', '+hud_scale', String(nativeHudScale),
    // Voice capture opens an Emscripten audio capture device, which surfaces
    // as a browser microphone permission prompt; voice is not wired up here.
    '+voice_enable', '0',
    '+name', playerName, '+fps_max', String(fps)
  ];
  // Do not leave the loading console sliding over the first seconds of a
  // campaign. The console key, history and fatal-error reporting stay live.
  if (!isCs) argumentsList.push('+sv_cheats', '1', '+scr_conspeed', '100000', '+con_notifytime', '0');
  if (selected.game !== 'valve') argumentsList.push('-game', selected.game);
  if (isCs) argumentsList.push('+_vgui_menus', '0');
  const filesMap = {
    '/rwdir/filesystem_stdio.wasm': publicUrl(filesystemUrl),
    [`${context.persistence.root}/filesystem_stdio.wasm`]: publicUrl(filesystemUrl),
    'dlls/cs_emscripten_wasm32.wasm': publicUrl(csServerUrl),
    'dlls/mp_emscripten_wasm32.wasm': publicUrl(csServerUrl)
  };
  const dynamicLibraries = isCs ? ['dlls/cs_emscripten_wasm32.wasm', 'dlls/mp_emscripten_wasm32.wasm'] : [];
  // Xash preloads the base server. Each expansion must additionally load its
  // own DLL under the exact name requested by that game's liblist.gam.
  if (selected.dll) {
    const dll = `dlls/${selected.dll}_emscripten_wasm32.wasm`;
    filesMap[dll] = publicUrl(selected.server);
    dynamicLibraries.push(dll);
  }
  return {
    canvas: context.elements.canvas,
    renderer: 'gles3compat',
    localBridgeFallback: location.protocol === 'http:' &&
      ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname) && publicUrl('/') === '/',
    arguments: argumentsList,
    filesMap,
    dynamicLibraries,
    libraries: {
      filesystem: publicUrl(filesystemUrl),
      xash: publicUrl(xashUrl),
      menu: publicUrl(isCs ? csMenuUrl : menuUrl),
      client: publicUrl(isCs ? csClientUrl : selected.client || hlClientUrl),
      server: publicUrl(isCs ? csServerUrl : hlServerUrl),
      render: { gles3compat: publicUrl(webgl2Url), gl4es: publicUrl(webgl2Url), soft: publicUrl(softUrl) }
    },
    module: {
      // The framework owns DOM pointer lock. SDL relative mode only follows
      // that lock, including while changing levels or reconnecting.
      goldsourcePointerCanvas: context.elements.canvas,
      print: line => engineLog(context, line),
      printErr: line => engineLog(context, line, true),
      onAbort: reason => {
        if (context === activeContext) stopAfterFailure(context, reason);
      }
    },
    networked
  };
}

function safePlayerName(value) {
  return String(value || 'Player').replace(/[\\";\r\n]/g, '').trim().slice(0, 32) || 'Player';
}

function hasSavedControls(FS, game) {
  try { return FS.stat(`/rwdir/${game}/config.cfg`).size > 0; }
  catch (_) { return false; }
}

function setInitialControls() {
  for (const command of [
    'volume 0.15',
    'bind w +forward', 'bind s +back', 'bind a +moveleft', 'bind d +moveright',
    'bind SPACE +jump', 'bind CTRL +duck', 'bind SHIFT +speed', 'bind e +use',
    'bind r +reload', 'bind q lastinv', 'bind g drop', 'bind f "impulse 100"',
    'bind b buy', 'bind m chooseteam', 'bind TAB +showscores',
    'bind 1 slot1', 'bind 2 slot2', 'bind 3 slot3', 'bind 4 slot4', 'bind 5 slot5',
    'bind 6 slot6', 'bind 7 slot7', 'bind 8 slot8', 'bind 9 slot9', 'bind 0 slot10',
    'bind MWHEELUP invprev', 'bind MWHEELDOWN invnext',
    'bind MOUSE1 +attack', 'bind MOUSE2 +attack2',
    '+mlook', 'lookstrafe 0', 'lookspring 0', 'm_filter 0'
  ]) {
    if (!nativeReady) break;
    xash.Cmd_ExecuteString(command);
  }
}

function applyProfile(profile) {
  if (!nativeReady || contextIsLost) return;
  for (const [setting, value] of Object.entries(QUALITY_PROFILES[profile])) {
    if (!nativeReady) return;
    xash.Cmd_ExecuteString(`${setting} ${value}`);
  }
  document.documentElement.dataset.goldsourceProfile = profile;
}

function resetFpsSample() {
  fpsBaseline = !document.hidden && nativeReady && engineState === 'gameplay'
    ? { at: performance.now(), frames: xash.em.Module.goldsourceFrameCount, ticks: 0 } : null;
}

function completedFrames() {
  if (!fpsBaseline || document.hidden || !nativeReady || !xash?.running ||
      contextIsLost || engineState !== 'gameplay') return null;
  // The framework reads this counter once per animation callback. Track
  // callback cadence separately so a display cap cannot masquerade as load.
  const time = performance.now();
  const count = xash.em.Module.goldsourceFrameCount;
  if (!Number.isSafeInteger(count) || count < 0) return null;
  if (!fpsBaseline.ticks || time - fpsBaseline.lastTick > 1000 ||
      time < fpsBaseline.lastTick || count < fpsBaseline.lastCount) {
    fpsBaseline.firstTick = time;
    fpsBaseline.ticks = 0;
  }
  fpsBaseline.ticks += 1;
  fpsBaseline.lastTick = time;
  fpsBaseline.lastCount = count;
  return count;
}

function configureQuality(values, targetFps) {
  const profiles = Object.keys(QUALITY_PROFILES);
  const ceiling = profiles.includes(values.qualityProfile) ? values.qualityProfile : 'webgl2';
  const enabled = Boolean(values.dynamicQuality);
  const key = [ceiling, targetFps, enabled].join('/');
  if (quality && qualitySettings === key) return;
  quality?.stop();
  qualitySettings = key;
  let lastChange = -Infinity;
  let healthySamples = 0;
  const allowed = profiles.slice(profiles.indexOf(ceiling));
  resetFpsSample();
  quality = activeContext.framework.createQualityController({
    profiles: allowed,
    targetFps, sampleCount: targetFps, enabled: false, apply: applyProfile,
    getFrameCount: completedFrames,
    onSample({ fps, index }) {
      const previous = fpsBaseline;
      resetFpsSample();
      if (!previous || !fpsBaseline || fpsBaseline.at <= previous.at) return;
      // Older pinned shells ignore getFrameCount and supply callback FPS.
      // Keep counting EGL swaps there without relabeling those callbacks.
      const nativeFps = previous.ticks ? fps :
        (fpsBaseline.frames - previous.frames) * 1000 / (fpsBaseline.at - previous.at);
      const animationFps = previous.ticks ?
        (previous.ticks - 1) * 1000 / (previous.lastTick - previous.firstTick) : fps;
      if (!Number.isFinite(nativeFps) || nativeFps < 0 || !Number.isFinite(animationFps)) return;
      const data = document.documentElement.dataset;
      data.goldsourceAnimationFps = animationFps.toFixed(1);
      data.goldsourceRenderedFps = nativeFps.toFixed(1);
      if (!enabled || fpsBaseline.at - lastChange < 5000) return;
      // The lowest offered target is 60. A steady 60 Hz screen should not
      // ratchet down just because the launcher cap is 90 or 120.
      const target = Math.min(targetFps, Math.max(60, animationFps));
      healthySamples = nativeFps >= target * 0.97 ? healthySamples + 1 : 0;
      if (nativeFps < target * 0.88 && index + 1 < allowed.length) quality.setProfile(index + 1);
      else if (healthySamples >= 3 && index > 0) quality.setProfile(index - 1);
      else return;
      healthySamples = 0;
      lastChange = fpsBaseline.at;
    }
  });
  applyProfile(ceiling);
  if (engineState === 'gameplay') quality?.start();
}

function applyPreferences(values) {
  if (!nativeReady || !xash?.running) return;
  const name = safePlayerName(values.playerName);
  const fps = Math.max(30, Math.min(120, Number(values.targetFps) || 120));
  if (activeContext?.variant !== 'counter-strike') xash.Cmd_ExecuteString('sv_cheats 1');
  if (!nativeReady) return;
  xash.Cmd_ExecuteString(`name "${name}"`);
  if (!nativeReady) return;
  xash.Cmd_ExecuteString(`fps_max ${fps}`);
  if (nativeReady) configureQuality(values, fps);
}

// The engine loads levels synchronously and never presents its own loading
// plaque to the WebGL canvas, so without intervention the user stares at a
// black canvas for the entire load. The shell's loading overlay is swapped in
// whenever the native state machine reports booting/loading, with the live
// engine console line as the detail text and a stage-anchored progress bar.
const LOAD_STAGES = [
  [/game started|spawn server/i, 10],
  [/spooling demo|execing (sp|listen)server/i, 18],
  [/setting up renderer|loading maps\//i, 32],
  [/custom resource/i, 48],
  [/precach|loading (models|sounds|sprites)|loading decs/i, 64],
  [/signon|gamestate/i, 85]
];

function noteEngineLine(context, line) {
  const text = String(line || '').trim();
  if (!text) return;
  lastEngineLine = text.length > 140 ? `${text.slice(0, 137)}…` : text;
  globalThis.__goldsourceLastEngineLine = lastEngineLine;
  const history = globalThis.__goldsourceEngineHistory || [];
  history.push(text);
  globalThis.__goldsourceEngineHistory = history.slice(-500);
  if (loadingKind === 'loading') {
    for (const [pattern, floor] of LOAD_STAGES) {
      if (pattern.test(text)) {
        loadProgress = Math.max(loadProgress, floor);
        break;
      }
    }
  }
  if (shellView === 'loading') context.setLoading(undefined, lastEngineLine, undefined);
}

// Counter-Strike's main menu is a single-purpose join screen rendered by the
// engine menu library itself (patches/cs16/main-menu.patch adds a "Join Game"
// item that issues the bridge connect command); no DOM overlay is used.
function syncShellView(context, state) {
  if (state === 'booting' || state === 'loading') {
    if (state !== loadingKind) {
      loadProgress = state === 'booting' ? 96 : 6;
      loadingKind = state;
    }
    if (shellView !== 'loading') {
      context.showLoading();
      shellView = 'loading';
    }
    loadProgress = Math.min(loadProgress + 0.35, state === 'booting' ? 99 : 95);
    const title = state === 'booting'
      ? 'Starting the engine…'
      : networkedHint ? 'Joining the match…' : 'Loading the level…';
    context.setLoading(title, lastEngineLine, loadProgress);
    return;
  }
  loadingKind = null;
  if (state !== 'crashed' && shellView !== 'runtime') {
    context.showRuntime(state);
    shellView = 'runtime';
  }
}

function publishState(context, state, options) {
  if (fatal && state !== 'crashed') return;
  const previous = engineState;
  engineState = state;
  if (previous !== state) {
    resetFpsSample();
    if (state === 'gameplay') quality?.start();
    else quality?.stop();
    if (((previous === 'paused' && state === 'gameplay') ||
         (previous === 'menu' && state === 'loading')) && nativeReady && !contextIsLost) {
      // Xash normally writes bindings on desktop shutdown. A browser tab can
      // disappear without that shutdown, so commit on start and resume.
      xash.Cmd_ExecuteString('host_writeconfig');
      if (!nativeReady) return;
      persistentMount?.save().catch(error => context.log(error));
    }
  }
  document.documentElement.dataset.goldsourceState = state;
  syncShellView(context, state);
  // The shell's state enum has no 'booting'; it lives in its loading view.
  const shellState = state === 'booting' ? 'loading' : state;
  if (context.shell.engineState() !== shellState || options?.capture === true) context.setEngineState(shellState, options);
  updateCaptureControl(context);
}

function nativeCall(name, returnType = 'number', argumentTypes = [], argumentsList = []) {
  if (!nativeReady || !xash?.running || !xash.em?.Module?.ccall) return null;
  try {
    return xash.em.Module.ccall(name, returnType, argumentTypes, argumentsList);
  } catch (error) {
    if (error instanceof WebAssembly.RuntimeError) {
      stopAfterFailure(activeContext, error);
      return null;
    }
    activeContext?.log(`GoldSource native contract ${name} failed: ${error}`);
    console.error(`[goldsource] native contract ${name} failed:`, error);
    return null;
  }
}

function nativeState() {
  const code = nativeCall('WasmGame_RuntimeState');
  return Number.isInteger(code) ? NATIVE_STATES[code] || 'crashed' : null;
}

function nativeCaptureIntent() {
  return nativeCall('WasmGame_CaptureIntent') === 1;
}

function controllerAction(action, pressed) {
  const next = Boolean(pressed);
  if (controllerHeld.has(action) === next) return;
  if (next) controllerHeld.add(action);
  else controllerHeld.delete(action);
  nativeCall('WasmGame_ControllerAction', null, ['number', 'number'], [action, next ? 1 : 0]);
}

function clearControllerKeys(keepScoreboard = false) {
  for (const action of controllerHeld) {
    if (!keepScoreboard || action !== CONTROLLER_ACTION.scoreboard) controllerAction(action, false);
  }
  controllerLookX = 0;
  controllerLookY = 0;
}

function releaseController() {
  clearControllerKeys();
  controllerBlocked.clear();
  previousActions = null;
  controllerMode = null;
}

function applyControllerFrame(detail) {
  if (!detail?.actions || fatal) return;
  const actions = detail.actions;
  if (!nativeReady || !xash?.running || contextIsLost) {
    // The shell polls during launch. Remember the last sample so the first
    // native mode blocks held controls until release, just like a level load.
    previousActions = actions;
    return;
  }
  const state = synchronizeEngineState();
  // Xash reports debrief while Tab is held. Releasing Tab on that transition
  // would make the scoreboard flicker between gameplay and debrief.
  const scoreboard = state === 'debrief' && controllerHeld.has(CONTROLLER_ACTION.scoreboard);
  const mode = scoreboard ? 'scoreboard' : state;
  if (controllerMode !== mode) {
    clearControllerKeys(scoreboard);
    // A held Start/Escape must not close the menu it just opened. A held
    // confirm button must not turn into a gameplay press after loading.
    for (const [name, value] of Object.entries(previousActions || {})) {
      if (value >= 0.4 && !(scoreboard && name === 'scoreboard')) controllerBlocked.add(name);
    }
    controllerMode = mode;
  }
  previousActions = actions;
  for (const name of controllerBlocked) if (!(actions[name] >= 0.4)) controllerBlocked.delete(name);
  const active = name => !controllerBlocked.has(name) && actions[name] >= 0.4;
  if (scoreboard) {
    controllerAction(CONTROLLER_ACTION.scoreboard, active('scoreboard'));
    return;
  }
  if (state === 'menu' || state === 'paused' || state === 'debrief') {
    controllerAction(CONTROLLER_ACTION.up, active('forward'));
    controllerAction(CONTROLLER_ACTION.down, active('backward'));
    controllerAction(CONTROLLER_ACTION.menuLeft, active('left'));
    controllerAction(CONTROLLER_ACTION.menuRight, active('right'));
    controllerAction(CONTROLLER_ACTION.enter, active('jump') || active('attack'));
    controllerAction(CONTROLLER_ACTION.menu, active('menu') || active('crouch') || active('altAttack'));
    return;
  }
  if (state !== 'gameplay') return;

  for (const [name, action] of Object.entries(CONTROLLER_ACTION)) {
    if (['enter', 'up', 'down', 'menuLeft', 'menuRight', 'use'].includes(name)) continue;
    controllerAction(action, active(name));
  }
  controllerAction(CONTROLLER_ACTION.use, active('weapon'));

  const deltaMs = Math.max(0, Math.min(100, Number(detail.deltaMs) || 0));
  controllerLookX += (Number(actions.lookX) || 0) * deltaMs * 0.5;
  controllerLookY += (Number(actions.lookY) || 0) * deltaMs * 0.5;
  const dx = Math.trunc(controllerLookX);
  const dy = Math.trunc(controllerLookY);
  controllerLookX -= dx;
  controllerLookY -= dy;
  if (dx || dy) nativeCall('WasmGame_ControllerMouse', null, ['number', 'number'], [dx, dy]);
}

function synchronizeEngineState(context = activeContext) {
  if (fatal || engineState === 'crashed') return 'crashed';
  if (contextIsLost) return 'paused';
  const state = nativeState();
  if (state === 'crashed') {
    stopAfterFailure(context, 'Unexpected native runtime state.');
    return 'crashed';
  }
  if (!state || !context) return engineState;
  // Pointer gestures, Enter and Escape belong to the shell. Only the native
  // console and scoreboard need a separate, matching key-release transition.
  const key = pendingMenuKey;
  if (key && (performance.now() > key.until || (state !== key.state && state !== 'gameplay'))) {
    pendingMenuKey = null;
  }
  const capture = state === 'gameplay' && pendingMenuKey?.released && gameSurfaceFocused();
  const gesture = capture ? pendingMenuKey.released : null;
  if (state === 'gameplay' && key?.released) pendingMenuKey = null;
  publishState(context, state, gesture ? { capture: true, event: gesture } : undefined);
  checkMenuActivation(context, state);
  return engineState;
}

function gameSurfaceFocused() {
  return !document.hidden && document.hasFocus?.() !== false && !activeContext?.elements.runtime?.hidden;
}

function clearGesture() {
  menuActivation = null;
  pendingMenuKey = null;
  menuPress = null;
}

function canRequestMouse(context) {
  const { canvas, runtime } = context.elements;
  return nativeReady && !fatal && !contextIsLost && gameSurfaceFocused() && runtime && !runtime.hidden &&
    canvas.isConnected && !canvas.hidden && canvas.ownerDocument === document && !document.pointerLockElement &&
    typeof canvas.requestPointerLock === 'function' && typeof context.shell.requestInputCapture === 'function';
}

function primaryActivation(event, target) {
  return event?.isTrusted === true && event.target === target && event.button === 0 &&
    !event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey;
}

function trackMenuPointer(detail, event) {
  const press = menuPress;
  clearGesture();
  if (!activeContext || !detail.inside || !primaryActivation(event, activeContext.elements.canvas) ||
      event.isPrimary !== true || event.pointerType !== 'mouse' || !Number.isInteger(event.pointerId) ||
      !canRequestMouse(activeContext)) return;
  if (event.type === 'pointerdown' && (detail.state === 'menu' || detail.state === 'paused')) {
    menuPress = { id: event.pointerId, state: detail.state, attempts: document.documentElement.dataset.shellCaptureAttempts };
  } else if (event.type === 'pointerup' && press?.id === event.pointerId && press.state === detail.state && !press.released) {
    menuPress = { ...press, released: true, until: performance.now() + 500 };
  }
}

// SDL can dispatch a menu action several frames after the trusted click.
// A matching primary release is necessary but never sufficient. Require
// native intent while the original activation is still usable.
function checkMenuActivation(context, state) {
  const press = menuActivation;
  if (!press) return;
  if (performance.now() > press.until || !canRequestMouse(context) ||
      press.attempts !== document.documentElement.dataset.shellCaptureAttempts ||
      globalThis.navigator?.userActivation?.isActive === false ||
      (state !== press.state && state !== 'loading' && state !== 'gameplay')) {
    menuActivation = null;
    return;
  }
  if (state === press.state || press.queued) return;
  press.queued = true;
  // Let the shell finish its pointerup/frame check before deciding if this
  // activation still needs a request. Never retry a denied or pending one.
  queueMicrotask(() => {
    if (menuActivation !== press) return;
    menuActivation = null;
    if (!canRequestMouse(context) || performance.now() > press.until ||
        press.attempts !== document.documentElement.dataset.shellCaptureAttempts ||
        globalThis.navigator?.userActivation?.isActive === false) return;
    const current = nativeState();
    if (current !== context.shell.engineState()) return;
    if (current === 'gameplay' || (current === 'loading' && nativeCaptureIntent())) {
      context.shell.requestInputCapture(press.event);
    }
  });
}
function captureAfterMouseUp(event) {
  const press = menuPress;
  menuPress = null;
  menuActivation = null;
  const context = activeContext;
  if (!press?.released || !context || performance.now() > press.until ||
      !primaryActivation(event, context.elements.canvas) || !(event.detail > 0) ||
      (event.pointerId != null && event.pointerId !== press.id) ||
      (event.pointerType && event.pointerType !== 'mouse') || !canRequestMouse(context) ||
      press.attempts !== document.documentElement.dataset.shellCaptureAttempts) return;
  const state = synchronizeEngineState(context);
  if (state === press.state && canRequestMouse(context)) {
    menuActivation = { ...press, event };
  } else if ((state === 'gameplay' || (state === 'loading' && nativeCaptureIntent())) &&
      nativeState() === state && canRequestMouse(context) &&
      press.attempts === document.documentElement.dataset.shellCaptureAttempts) {
    context.shell.requestInputCapture(event);
  }
}

function removeCaptureControl() {
  uncapturedSince = null;
  captureControls?.remove();
  captureControls = null;
}

// Longer async loads can outlast user activation. Offer a fresh gesture
// away from the canvas so the retry does not also send a native mouse click.
function updateCaptureControl(context) {
  const status = document.documentElement.dataset.shellCaptureStatus;
  if (engineState !== 'gameplay' || !canRequestMouse(context) || status === 'pending' ||
      context.shell.controller?.state().activeIndex != null) {
    removeCaptureControl();
    return;
  }
  uncapturedSince ??= performance.now();
  if (performance.now() - uncapturedSince < 350) return;
  if (!captureControls) {
    const controls = document.createElement('div');
    controls.setAttribute('data-shell-runtime-controls', '');
    const button = document.createElement('button');
    button.type = 'button';
    button.title = 'Capture the mouse for looking around. Esc releases it.';
    for (const type of ['pointerdown', 'pointerup', 'mousedown', 'mouseup']) {
      button.addEventListener(type, event => event.stopPropagation());
    }
    button.addEventListener('click', event => {
      event.stopPropagation();
      if (controls !== captureControls || !primaryActivation(event, button) || !canRequestMouse(context) ||
          synchronizeEngineState(context) !== 'gameplay' || nativeState() !== 'gameplay' ||
          controls !== captureControls) return;
      context.elements.canvas.focus({ preventScroll: true });
      context.shell.requestInputCapture(event);
      updateCaptureControl(context);
    });
    controls.append(button);
    context.elements.runtime.append(controls);
    captureControls = controls;
  }
  const label = status === 'denied' ? 'Retry mouse look' : 'Enable mouse look';
  const button = captureControls.firstElementChild;
  if (button.textContent !== label) button.textContent = label;
}

function synchronizeNativePointer(detail, event) {
  if (detail?.captured === true) {
    const canvas = activeContext?.elements.canvas;
    if (!canvas || document.pointerLockElement !== canvas || (detail.canvas && detail.canvas !== canvas) ||
        !gameSurfaceFocused() || nativeState() !== 'gameplay') return;
    // Chrome can expose the new lock while delivering a recenter event
    // queued before pointerlockchange. It can also deliver that old event
    // just after the change. Only forward motion from the current lock.
    if (pointerLockStamp === null || event?.timeStamp < pointerLockStamp) return;
    const dx = Math.round(Number(detail.movementX));
    const dy = Math.round(Number(detail.movementY));
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) return;
    globalThis.__goldsourcePointerDeltas = (globalThis.__goldsourcePointerDeltas || 0) + 1;
    globalThis.__goldsourceLastPointerDelta = [dx, dy];
    nativeCall('WasmGame_PointerDelta', null, ['number', 'number'], [dx, dy]);
    return;
  }
  // Absolute coordinates are for the native UI only, never free mouse look.
  const state = nativeState();
  if (state !== 'menu' && state !== 'paused' && state !== 'debrief') return;
  const x = Math.round(Number(detail?.x));
  const y = Math.round(Number(detail?.y));
  if (!Number.isFinite(x) || !Number.isFinite(y)) return;
  globalThis.__goldsourcePointerMoves = (globalThis.__goldsourcePointerMoves || 0) + 1;
  globalThis.__goldsourceLastPointer = [x, y];
  nativeCall('WasmGame_PointerMove', null, ['number', 'number'], [x, y]);
}

function playerNameStatus(context = activeContext) {
  if (!context || context.config.identity === false) return 2;
  const expected = safePlayerName(context.preferences.values().playerName);
  const status = nativeCall('WasmGame_PlayerNameStatus', 'number', ['string'], [expected]);
  if (!Number.isInteger(status)) return -1;
  document.documentElement.dataset.goldsourceIdentity = ['mismatch', 'pending', 'server'][status] || 'mismatch';
  if (status === 0 && performance.now() - lastIdentityRetryAt >= 500) {
    lastIdentityRetryAt = performance.now();
    applyPreferences(context.preferences.values());
  }
  return status;
}

function pollNativeContract(context) {
  if (!nativeReady || contextIsLost) return;
  synchronizeEngineState(context);
  playerNameStatus(context);
}

function resumeEngineAudio() {
  if (fatal) return;
  const contexts = xash?.em?.Module?.goldsourceAudioContexts?.() || [];
  for (const audio of new Set(contexts)) {
    if (audio?.state !== 'suspended' && audio?.state !== 'interrupted') continue;
    try {
      Promise.resolve(audio.resume()).catch(error => activeContext?.log(error));
    } catch (error) {
      activeContext?.log(error);
    }
  }
}

function finishSession(event) {
  // Let the page own any final sync on exit. An early worker shutdown
  // would restart the pending scan on the rendering thread.
  if (event?.type !== 'beforeunload') {
    releaseSaveIndex?.();
    releaseSaveIndex = null;
  }
  if (telemetryTimer) clearInterval(telemetryTimer);
  telemetryTimer = 0;
  quality?.stop();
  quality = null;
  clearGesture();
  removeCaptureControl();
  graphicsNotice?.remove();
  graphicsNotice = null;
  window.removeEventListener('wasm-game-framework-user-gesture', resumeEngineAudio);
  releaseController();
  if (xash instanceof WebRtcXash) { xash.connectionAborted = true; xash.disposeConnection(); }
}

function stopAfterFailure(context, reason) {
  if (fatal || !started) return;
  fatal = true;
  nativeReady = false;
  // An aborted runtime must not receive any more native calls. Pause the JS
  // scheduler, then let the framework release capture and offer a fresh page.
  try {
    const runtime = xash?.em?.Module;
    if (runtime) runtime.noInitialRun = true;
    runtime?.pauseMainLoop?.();
  } catch (error) { context.log(error); }
  finishSession();
  context.log(reason);
  publishState(context, 'crashed', { message: String(reason?.message || reason || 'The engine stopped.') });
}

function engineLog(context, line, stderr = false) {
  if (fatal || !started || context !== activeContext) return;
  context.log(line);
  if (/^\s*(?:(?:host_error|sys_error|fatal error)\b|aborted\()/i.test(line)) {
    stopAfterFailure(context, line);
  } else if (!stderr) noteEngineLine(context, line);
}

function preparationProgress(context, files) {
  // Download events use bytes. Cache events use file counts and can arrive
  // repeatedly for an already downloaded file. Count each byte only once.
  const sizes = new Map(files.map(file => [file.key, Number(file.size)]));
  const knownSizes = files.every(file => Number(file.size) > 0);
  const total = knownSizes ? [...sizes.values()].reduce((sum, size) => sum + size, 0) : files.length;
  const complete = new Map();
  let bytes = 0;
  return detail => {
    if (!sizes.has(detail.key)) return;
    const size = knownSizes ? sizes.get(detail.key) : 1;
    let amount;
    if (detail.phase === 'cached' || detail.phase === 'restored') amount = size;
    else if (detail.phase === 'downloading' && detail.total > 0) {
      amount = size * Math.min(1, detail.received / detail.total);
    } else return;
    const previous = complete.get(detail.key) || 0;
    if (!(amount > previous)) return;
    complete.set(detail.key, amount);
    bytes += amount - previous;
    context.setLoading('Preparing the game…', '', 5 + Math.round(bytes / total * 50));
  };
}

async function start(context) {
  if (started) return;
  started = true;
  engineState = 'loading';
  nativeReady = false;
  activeContext = context;
  const selected = configurationFor(context.variant);
  let mainScheduled = false;
  try {
    context.setLoading('Preparing the game…', '', 4);
    const policy = ownerPolicy(context);
    const dataSet = context.framework.createOwnerDataSet(policy);
    const ownerData = await context.dataClient.load(dataSet, {
      onProgress: preparationProgress(context, policy.files)
    });
    if (fatal) return;

    const playedIntro = context.elements.loading && await playOwnerIntro(context, ownerData);
    if (fatal) return;

    const override = Boolean(new URLSearchParams(location.search).get('server'));
    const networked = selected.multiplayer === true || (selected.multiplayer === 'optional' && override);
    networkedHint = networked;
    const endpoint = networked ? websocketEndpoint(context) : null;
    context.setLoading('Initializing Xash3D-FWGS…', networked ? `Connecting through ${endpoint.href}` : 'Loading WebAssembly modules.', 58);
    // The engine's SDL2 input layer resolves its event target through the
    // hardcoded `#canvas` selector, so the shell canvas must answer to it
    // before the engine registers its mouse handlers.
    context.elements.canvas.id = 'canvas';
    const options = engineOptions(context, selected, networked);
    if (playedIntro) options.arguments.push('-nointro');
    xash = networked ? new WebRtcXash(options, endpoint) : new Xash3D(options);
    window.addEventListener('wasm-game-framework-user-gesture', resumeEngineAudio);
    globalThis.__csXash = xash; // TEMP: expose for WebRTC diagnostics
    await xash.init();
    if (fatal) return;

    persistentMount = await context.persistence.attach(xash.em.FS, { root: context.persistence.root });
    if (fatal) return;
    if (!networked) releaseSaveIndex = offloadSaveIndex(xash.em.FS, persistentMount.root);
    bindWritableRoot(xash.em.FS, persistentMount.root);
    // Xash looks in the writable game directory before it enumerates the
    // read-only data. On first launch there are no saved files there yet.
    xash.em.FS.mkdirTree(`${persistentMount.root}/${selected.game}`);
    const restoredControls = hasSavedControls(xash.em.FS, selected.game);
    trackPersistentWrites(xash.em.FS, persistentMount);

    context.setLoading('Preparing the game…', '', 72);
    await context.framework.mountOwnerFiles(xash.em, ownerData, {
      root: ROOT,
      preservePaths: true,
      chunkBytes: 8 * 1024 * 1024,
      onProgress: detail => {
        const total = Number(detail.total) || 0;
        const copied = Number(detail.copied) || 0;
        const percent = total ? 72 + Math.round((copied / total) * 18) : 88;
        context.setLoading('Preparing the game…', '', percent);
      }
    });
    if (fatal) return;
    if (!networked) await mountCampaignFiles(xash.em.FS, ROOT, ownerData, selected.game);
    const extrasResponse = await fetch(context.framework.publicUrl(extrasUrl));
    if (!extrasResponse.ok) throw new Error(`Xash support data failed with HTTP ${extrasResponse.status}.`);
    await writeBlob(xash.em.FS, `${ROOT}/extras.pk3`, await extrasResponse.blob());
    if (fatal) return;
    xash.em.FS.chdir('/rwdir');
    // The owner-file mount may outlast a previously established link.
    if (networked && !xash.bridgeReady()) throw new Error('The multiplayer bridge closed before startup.');

    // Keep the shell loading overlay up through engine boot; publishState
    // swaps to the runtime view when the native state machine reaches menu.
    lastEngineLine = 'WASD + mouse; Escape releases capture.';
    publishState(context, 'booting');
    mainScheduled = true;
    xash.main();
    // Xash3D.main() only schedules native main when side modules are still
    // compiling. Module.calledRun is set in the same synchronous turn that
    // initializes the command pool and enters the engine loop, so wait for it
    // before issuing commands or invoking the browser/native contract.
    await waitForNativeMain(xash);
    if (fatal) return;
    // Native main may wait on side modules after the mount-time check.
    // A terminal bridge loss after scheduling main requires a fresh page.
    if (networked && !xash.bridgeReady()) {
      throw new Error('The multiplayer connection closed during engine startup. Reload to try again.');
    }
    nativeReady = true;
    nativeViewport = `${options.arguments[options.arguments.indexOf('-width') + 1]}x${options.arguments[options.arguments.indexOf('-height') + 1]}`;
    synchronizeNativeViewport(pendingViewport || {
      bufferWidth: context.elements.canvas.width,
      bufferHeight: context.elements.canvas.height
    });
    // Seed fresh installs once. Preference updates, identity retries and
    // pointer recapture must preserve the player's native bindings.
    await Promise.resolve();
    if (fatal) return;
    if (!restoredControls) setInitialControls();
    applyPreferences(context.preferences.values());
    pollNativeContract(context);
    if (!fatal) telemetryTimer = setInterval(() => pollNativeContract(context), 50);
  } catch (error) {
    // Reject only retryable pre-main failures. Rejecting after main lets the
    // bootstrap reopen Play even while a delayed run() may still be queued.
    if (mainScheduled || fatal) {
      stopAfterFailure(context, error);
      return;
    }
    finishSession();
    if (persistentMount) {
      try { await context.persistence.destroy(); }
      catch (cleanupError) { context.log(cleanupError); }
      persistentMount = null;
    }
    started = false;
    nativeReady = false;
    engineState = 'launcher';
    xash = null;
    activeContext = null;
    throw error;
  }
}

function gameKey(event) {
  if (!nativeReady || !event.isTrusted || event.isComposing || event.altKey ||
      event.ctrlKey || event.shiftKey || event.metaKey || !gameSurfaceFocused()) return null;
  const { canvas, runtime } = activeContext.elements;
  if (![canvas, runtime, document.body, document.documentElement].includes(event.target)) return null;
  return event.key === 'Tab' ? 'Tab' : event.code === 'Backquote' ? 'Backquote' : null;
}

window.addEventListener('keydown', event => {
  if (event.repeat) return;
  clearGesture();
  if (event.key === 'Escape' && event.isTrusted) lastEscapeAt = performance.now();
  // A long load can exhaust transient activation. The next deliberate
  // movement key can restore mouse look without consuming the native key.
  const context = activeContext;
  if (context && event.isTrusted && !event.defaultPrevented && !event.isComposing && !event.ctrlKey && !event.metaKey &&
      !event.altKey && !event.shiftKey && !event.target?.isContentEditable &&
      /^(?:Key[WASD]|Arrow(?:Up|Left|Down|Right))$/.test(event.code) &&
      [context.elements.canvas, context.elements.runtime, document.body, document.documentElement].includes(event.target) &&
      ['menu', 'paused', 'loading', 'gameplay'].includes(engineState) && canRequestMouse(context) &&
      context.shell.controller?.state().activeIndex == null &&
      !['pending','denied'].includes(document.documentElement.dataset.shellCaptureStatus) &&
      nativeState() === 'gameplay') {
    // Loading or resume can finish between polls. Publish confirmed play
    // during this keydown so the shell can use the first movement gesture.
    if (engineState !== 'gameplay') synchronizeEngineState(context);
    if (engineState === 'gameplay' && canRequestMouse(context) &&
        !['pending','denied'].includes(document.documentElement.dataset.shellCaptureStatus)) {
      context.shell.requestInputCapture(event);
    }
  }
  const key = gameKey(event);
  if (!key) return;
  const state = key === 'Tab' ? 'debrief' : 'menu';
  if ((key === 'Tab' && engineState === 'gameplay') || (key === 'Backquote' && engineState === state)) {
    pendingMenuKey = { key, state, until: Infinity };
  }
}, true);
window.addEventListener('keyup', event => {
  if (!pendingMenuKey) return;
  if (gameKey(event) !== pendingMenuKey.key || engineState !== pendingMenuKey.state) {
    clearGesture();
    return;
  }
  pendingMenuKey.released = event;
  pendingMenuKey.until = performance.now() + 500;
  queueMicrotask(() => synchronizeEngineState());
}, true);
window.addEventListener('blur', clearGesture);
window.addEventListener('pointerdown', clearGesture, true);
window.addEventListener('pointercancel', clearGesture, true);
window.addEventListener('lostpointercapture', clearGesture, true);
document.addEventListener('pointerlockchange', event => {
  const canvas = activeContext?.elements.canvas;
  pointerLockStamp = canvas && document.pointerLockElement === canvas ? event.timeStamp : null;
});
document.addEventListener('visibilitychange', () => {
  clearGesture();
  resetFpsSample();
});
window.addEventListener('beforeunload', finishSession);

globalThis.WasmGameAdapter = Object.freeze({
  async init(context) {
    installInputProof(context);
    context.elements.canvas.addEventListener('click', captureAfterMouseUp, true);
    await loadManifest(context);
    configurationFor(context.variant);
    const capabilities = context.framework.requireCapabilities({ wasm: true, webgl2: true, audio: true, indexedDb: true });
    if (!capabilities.supported) throw new Error(`This browser is missing: ${capabilities.missing.join(', ')}.`);
    // The framework normalizes absolute menu coordinates and captured
    // movementX/movementY. Suppress SDL's parallel DOM mouse path before Xash
    // installs it so a locked movement is applied exactly once.
    context.elements.canvas.addEventListener('mousemove', event => event.stopImmediatePropagation(), true);
    // On the first click after an uncaptured resume, the shell requests
    // pointer lock on pointerdown. Prevent the matching compatibility mouse
    // events from reaching SDL as an attack. Keep the pointer event itself
    // available to the shell, including when Chrome denies the request.
    context.elements.canvas.addEventListener('pointerdown', event => {
      if (event.isTrusted && event.pointerType === 'mouse' && !document.pointerLockElement &&
          typeof context.elements.canvas.requestPointerLock === 'function' && nativeState() === 'gameplay') {
        event.preventDefault();
        context.elements.canvas.focus({ preventScroll: true });
      }
    }, true);
    // SDL also synthesizes relative motion on unlocked enter and leave.
    // Preserve its menu focus handling and captured button and wheel events.
    for (const type of ['mouseenter', 'mouseleave']) {
      context.elements.canvas.addEventListener(type, event => {
        if (!document.pointerLockElement && nativeReady && nativeState() === 'gameplay') {
          event.stopImmediatePropagation();
        }
      }, true);
    }
  },
  start,
  readEngineState(context) { return synchronizeEngineState(context); },
  readCaptureIntent() { return nativeCaptureIntent(); },
  resize(detail) {
    synchronizeNativeViewport(detail);
    return detail;
  },
  pointerMove(detail, event) {
    synchronizeNativePointer(detail, event);
  },
  pointerButton(detail, event) {
    trackMenuPointer(detail, event);
    synchronizeNativePointer(detail, event);
  },
  captureLost(_detail, context) {
    if (!nativeReady || !xash?.running) return;
    const now = performance.now();
    if (synchronizeEngineState(context) === 'gameplay') {
      if (now - lastEscapeAt > 750) {
        xash.Cmd_ExecuteString('togglemenu');
      }
    }
    queueMicrotask(() => synchronizeEngineState(context));
    persistentMount?.save().catch(error => context.log(error));
  },
  inputCaptureChanged(captured, context) {
    if (!nativeReady) return;
    nativeCall('WasmGame_SetInputCaptured', null, ['number'], [captured ? 1 : 0]);
    if (captured) {
      applyPreferences(context.preferences.values());
      void context.shell.resumeAudio();
    }
    synchronizeEngineState(context);
    playerNameStatus(context);
  },
  preferencesChanged(values, context) {
    applyPreferences(values);
    playerNameStatus(context);
  },
  controllerFrame(detail) {
    applyControllerFrame(detail);
  },
  controllerChanged(detail) {
    if (!detail?.connected || detail.selection === 'disabled' || detail.activeIndex == null) releaseController();
  },
  contextLost(_event, context) {
    if (fatal || contextIsLost || !started) return;
    if (!nativeReady) {
      stopAfterFailure(context, 'Graphics were interrupted during startup. Reload to try again.');
      return;
    }
    clearGesture();
    releaseController();
    contextIsLost = true;
    try { xash.em.Module.pauseMainLoop(); }
    catch (error) { stopAfterFailure(context, error); return; }
    publishState(context, 'paused');
    graphicsNotice = document.createElement('section');
    graphicsNotice.setAttribute('data-shell-loading', '');
    graphicsNotice.setAttribute('role', 'status');
    const message = document.createElement('p');
    message.setAttribute('data-shell-card', '');
    message.textContent = 'Graphics paused. Waiting for the browser to restore the display…';
    graphicsNotice.append(message);
    document.body.append(graphicsNotice);
  },
  contextRestored(_event, context) {
    if (!contextIsLost || fatal) return;
    contextIsLost = false;
    try {
      synchronizeNativeViewport(pendingViewport);
      xash.Cmd_ExecuteString('vid_restart');
      if (fatal) return;
      if (quality) applyProfile(quality.state().profile);
      if (fatal) return;
      xash.em.Module.resumeMainLoop();
    } catch (error) {
      stopAfterFailure(context, error);
      return;
    }
    graphicsNotice?.remove();
    graphicsNotice = null;
    queueMicrotask(() => synchronizeEngineState(context));
    context.log('WebGL context restored; renderer restart requested.');
  },
  executeCommand(command) {
    if (!nativeReady || !xash?.running) return false;
    xash.Cmd_ExecuteString(String(command));
    return true;
  },
  readFile(path) {
    if (!nativeReady || !xash?.running) return null;
    try {
      const bytes = xash.em.FS.readFile(String(path));
      return new TextDecoder().decode(bytes);
    } catch (_) {
      return null;
    }
  }
});
