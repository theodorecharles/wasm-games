'use strict';

let client;
let started = false;
let failed = false;
let framePending = false;
let completedFrames = 0;
let frameInterval = 1000 / 60;
let nextFrameAt = null;

function setFrameTarget(fps) {
  const interval = 1000 / (fps === 30 ? 30 : 60);
  if (frameInterval === interval) return;
  frameInterval = interval;
  nextFrameAt = null;
}

// Emscripten calls preMainLoop before the native frame, including simulation.
// Keep a fractional deadline across 60/120/144 Hz displays. Drop missed work
// after stalls instead of replaying a burst of frames.
function frameDue() {
  if (failed) return false;
  const now = performance.now();
  if (nextFrameAt !== null && now + 0.25 < nextFrameAt) return false;
  if (nextFrameAt === null || now - nextFrameAt >= frameInterval) nextFrameAt = now;
  nextFrameAt += frameInterval;
  return true;
}
let ready = false;
let messages = 0;
let managed = false;
let joining = false;
let joinPending = false;
let profileReady = false;

// State 3 requires a selected profile and the native profile dialog closed.
function frameFlags(state) {
  return { active: state === 1, cinematic: state === 2, menuReady: state === 3 };
}

function managedSocket(workerUrl) {
  const url = new URL('ws', workerUrl);
  if (!['https:', 'http:'].includes(url.protocol)) throw new Error('An HTTP game origin is required');
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return { url: url.href, subprotocol: null };
}
const send = (type, fields = {}) => self.postMessage({ type, ...fields });

const timeOrigin = performance.now();
const elapsed = () => ((performance.now() - timeOrigin) / 1000).toFixed(2) + 's';
function mark(text) {
  send('status', { text });
  send('log', { text: '[startup ' + elapsed() + '] ' + text });
}

// The engine visits each ZIP central directory twice. Keep reads synchronous
// and retain the native WORKERFS implementation for the underlying I/O, but
// coalesce the many tiny seeks into bounded, immutable read-ahead pages.
function cacheArchiveReads(fs, archives, progress) {
  const pageSize = 128 * 1024;
  const capacity = 128;
  const pages = new Map();
  const stats = { reads: 0, fills: 0, bytes: 0 };
  let indexed = 0;
  for (const { name } of archives) {
    const node = fs.lookupPath('/game/main/' + name).node;
    const original = node.stream_ops;
    let seen = false;
    node.stream_ops = {
      ...original,
      read(stream, buffer, offset, length, position) {
        if (position < 0 || offset < 0 || length < 0) throw new RangeError('Invalid archive range');
        const wanted = Math.min(length, node.size - position);
        if (wanted <= 0) return 0;
        if (!seen) {
          seen = true;
          progress(++indexed, name);
        }
        ++stats.reads;
        let copied = 0;
        while (copied < wanted) {
          const start = position - position % pageSize;
          const key = name + ':' + start;
          let page = pages.get(key);
          if (page) {
            pages.delete(key);
          } else {
            const bytes = Math.min(pageSize, node.size - start);
            if (pages.size >= capacity) {
              const oldest = pages.keys().next().value;
              page = pages.get(oldest);
              pages.delete(oldest);
            }
            if (!page || page.byteLength < bytes) page = new Uint8Array(pageSize);
            const filled = original.read(stream, page, 0, bytes, start);
            if (filled !== bytes) throw new Error('Short archive read for ' + name);
            ++stats.fills;
            stats.bytes += filled;
          }
          pages.set(key, page);
          const pageOffset = position - start;
          const count = Math.min(wanted - copied, pageSize - pageOffset);
          buffer.set(page.subarray(pageOffset, pageOffset + count), offset + copied);
          copied += count;
          position += count;
        }
        return copied;
      }
    };
  }
  return stats;
}

// Only classify the native result. Never forward its diagnostic or stack.
function licenseRequired(value) {
  return /\bEXE_ERR_INVALID_CD_KEY\b/.test(value);
}

function fatal(error) {
  if (failed) return;
  failed = true;
  const message = String(error?.message || error || 'Unknown client failure');
  if (licenseRequired(message)) return send('license-required');
  if (error?.stack) send('log', { text: String(error.stack).slice(0, 2048) });
  send('error', { message });
}

function output(value) {
  if (failed) return;
  const text = String(value);
  // The MP client unwinds a normal Leave Game through ERR_DISCONNECT.
  // Its own frame cleanup returns to the native menu and keeps the profile.
  if (text.trim() === '[cod2-stage] Left managed match') {
    joining = joinPending = profileReady = false;
    send('disconnected', {});
    return;
  }
  const engineFailure = /\[REALERROR\]|Error during initialization:|\[cod2-wasm\] engine error/.test(text);
  if (licenseRequired(text)) {
    if (engineFailure) fatal(text);
    return;
  }
  const marker = '[cod2-stage] ';
  const index = text.indexOf(marker);
  if (index !== -1) {
    if (index > 0) output(text.slice(0, index));
    mark(text.slice(index + marker.length));
    return;
  }
  if (engineFailure) {
    fatal(text);
  } else if (messages++ < 250 || /error|failed|warning|WebGL|GL_VERSION/i.test(text)) {
    send('log', { text: text.slice(0, 1024) });
  }
}

async function start(message) {
  if (started) throw new Error('The worker already owns a client');
  started = true;
  if (typeof OffscreenCanvas !== 'function' || typeof FileReaderSync !== 'function') {
    throw new Error('The browser needs worker WebGL and synchronous worker File access');
  }
  const { archives, width, height } = message;
  if (!Array.isArray(archives) || archives.length !== 28) throw new Error('Expected 28 validated IWD files');
  const names = new Set();
  for (const { name, data } of archives) {
    if (!/^[a-z0-9_]+\.iwd$/.test(name) || names.has(name) || !(data instanceof Blob) || !data.size) {
      throw new Error('Invalid or duplicate IWD archive');
    }
    names.add(name);
  }
  managed = message.managed === true;
  if (managed) mark('Managed multiplayer selected at ' + self.location.origin);
  if (![640, 800, 1024].includes(width) || height !== width * 3 / 4) {
    throw new Error('Unsupported native display mode');
  }
  setFrameTarget(message.targetFps);
  const canvas = new OffscreenCanvas(width, height);
  canvas.addEventListener('webglcontextlost', () => fatal('The worker lost its WebGL 2 context'));
  mark('Preparing WebGL 2…');
  importScripts('cod2.js');
  client = await createCod2Client({
    canvas,
    noInitialRun: true,
    preMainLoop: frameDue,
    websocket: managedSocket(self.location.href),
    locateFile: name => new URL(name, self.location.href).href,
    print: output, printErr: output,
    onAbort(reason) { fatal(new Error(String(reason || 'Native client aborted'))); },
    onEngineError(reason) { fatal(new Error(String(reason || 'Native engine failure'))); },
    onExit: code => fatal('Client exited with status ' + code),
    onVideoMode: (width, height) => send('video', { width, height }),
    onAudio(packet) {
      if (failed) return;
      self.postMessage({ type: 'audio', packet }, packet.data ? [packet.data.buffer] : []);
    },
    onGameFrame(state) {
      if (failed) return;
      ++completedFrames;
      const flags = frameFlags(state);
      if (flags.menuReady && !profileReady) mark('Native main menu ready with an active player profile');
      profileReady = flags.menuReady;
      if (joinPending && profileReady) queueMicrotask(requestManagedJoin);
      if (framePending) return;
      const bitmap = canvas.transferToImageBitmap();
      if (!ready) {
        mark('First native presentation · ' + stats.reads + ' reads from ' + stats.fills + ' pages');
      }
      framePending = true;
      ready = true;
      self.postMessage({ type: 'frame', ...flags, completedFrames, bitmap }, [bitmap]);
    }
  });
  if (failed) return;
  if (managed) {
    client.websocket.on('open', () => mark('Managed server transport opened'));
    client.websocket.on('error', () => fatal('Managed server transport failed'));
    client.websocket.on('close', () => mark('Managed server transport closed'));
  }
  mark('Mounting game archives…');
  const fs = client.FS;
  fs.mkdirTree('/game/main');
  fs.mount(fs.filesystems.WORKERFS, { blobs: archives }, '/game/main');
  for (const { name, data } of archives) {
    if (fs.stat('/game/main/' + name).size !== data.size) throw new Error('Mount failed for ' + name);
  }
  const stats = cacheArchiveReads(fs, archives, (count, name) => {
    mark('Reading archive ' + count + '/' + archives.length + ' · ' + name);
  });
  const profile = await restorePlayerFiles(fs);
  fs.chdir('/game');
  mark('Starting the native multiplayer client…');
  const args = ['+set', 'fs_homepath', profile, '+set', 'r_fullscreen', '0',
    '+set', 'r_mode', width + 'x' + height];
  try {
    client.callMain(args);
  } catch (error) {
    if (error !== 'unwind') throw error;
  }
}

async function restorePlayerFiles(fs) {
  const profile = '/profiles/cod2-mp';
  // Native preferences use HOME independently of fs_homepath. Keep them
  // out of the game's save export and restore both before Com_ReadCDKey.
  for (const dir of [profile, '/home/web_user/.cod2']) {
    fs.mkdirTree(dir);
    fs.mount(fs.filesystems.IDBFS, { autoPersist: true }, dir);
  }
  await new Promise((resolve, reject) => fs.syncfs(true, error => error ? reject(error) : resolve()));
  return profile;
}

function requestManagedJoin() {
  if (failed || !ready || !managed || !joinPending || !profileReady || joining) return;
  joining = true;
  joinPending = false;
  try {
    if (!client._cod2_join_managed()) throw new Error('The native datagram socket is unavailable');
    mark('Native managed connection requested');
  } catch (error) {
    fatal(error);
  }
}

self.addEventListener('error', event => {
  // Browser animation-frame errors happen after callMain has unwound.
  fatal(event.error || event.message);
  event.preventDefault();
});
self.addEventListener('unhandledrejection', event => fatal(event.reason));
self.onmessage = ({ data }) => {
  if (failed) return;
  if (data.type === 'start') {
    start(data).catch(fatal);
  } else if (data.type === 'join-managed') {
    if (!managed || joining) return;
    joinPending = true;
    requestManagedJoin();
  } else if (data.type === 'presented') {
    framePending = false;
  } else if (data.type === 'target-fps' && started) {
    setFrameTarget(data.targetFps);
  } else if (data.type === 'input' && ready) {
    try {
      const result = client._cod2_push_input(...data.event);
      if (result < 0) throw new Error('SDL rejected a browser input event');
    } catch (error) {
      fatal(error);
    }
  }
};
