import createReVC from './reVC.js';
import {createSaveQueue} from './saves.mjs';

const canvas = document.querySelector('canvas');
const launch = document.querySelector('#launch');
const play = document.querySelector('#play');
const status = document.querySelector('#status');
const stats = document.querySelector('#stats');
const saveStatus = document.querySelector('#save-status');
const retrySave = document.querySelector('#save-retry');
let saves, restarting = false, audioDeferrals = 0;
const recent = [];
const pending = [];
let runtime, failed = false, verbose = false, reads = 0;
const title = 'GTA: Vice City';
const restartKey = 'revc.newGameAt';
const startNewGame = Number(sessionStorage.getItem(restartKey)) > Date.now() - 30000;
sessionStorage.removeItem(restartKey);

function canCapture() {
  return !failed && runtime && runtime._ViceGameState() === 9 && !runtime._ViceMenuActive();
}
// The click that captures the mouse must not also act on the character.
let capturing = false;
window.addEventListener('mousedown', event => {
  if (event.target !== canvas || event.button !== 0 || !canCapture() || document.pointerLockElement) return;
  capturing = true;
  event.stopImmediatePropagation();
  canvas.focus();
  canvas.requestPointerLock()?.catch(() => log('Click again to capture the mouse'));
}, true);
window.addEventListener('mouseup', event => {
  if (!capturing || event.button !== 0) return;
  capturing = false;
  event.stopImmediatePropagation();
}, true);
window.addEventListener('blur', () => { capturing = false; });
function flushOnHide() {
  if (!restarting) saves?.background();
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) flushOnHide();
});
window.addEventListener('pagehide', flushOnHide);
retrySave.onclick = () => {
  retrySave.disabled = true;
  if (restarting) finishRestart().catch(fail);
  else saves.background();
};

function log(message) {
  const line = String(message).trim().slice(0, 320);
  if (!line || line.startsWith('[DBG]: CameraSize:')) return;
  recent.push(line);
  if (recent.length > 10) recent.shift();
  if (verbose && pending.length < 96) pending.push(line);
}
function flush() {
  if (pending.length) {
    const text = pending.splice(0).join('\n').slice(-3600);
    fetch('/events', {method:'POST', body:text}).catch(() => {});
  }
}
function fail(error) {
  if (failed) return;
  failed = true;
  console.error(error);
  const message = error?.message || String(error);
  log(message);
  if (error?.stack) log(error.stack);
  flush();
  document.exitPointerLock();
  launch.hidden = false;
  status.textContent = message;
  play.textContent = 'Reload';
  play.disabled = false;
  play.onclick = () => location.reload();
  stats.hidden = !verbose;
  stats.textContent = recent.join('\n');
}
window.addEventListener('error', event => fail(event.error || event.message));
window.addEventListener('unhandledrejection', event => fail(event.reason));
canvas.oncontextmenu = e => e.preventDefault();
document.addEventListener('keydown', e => {
  if (e.code === 'F8') {
    stats.hidden = !stats.hidden;
    e.preventDefault();
    e.stopImmediatePropagation();
  }
}, true);
setInterval(() => {
  flush();
  if (failed || !runtime) return;
  if (document.title !== title) document.title = title;
  if (document.pointerLockElement === canvas && !canCapture()) document.exitPointerLock();
  const count = runtime._ViceAudioDeferrals?.() ?? 0;
  if (verbose && count !== audioDeferrals) log('Deferred stereo updates ' + count);
  audioDeferrals = count;
  if (!stats.hidden) {
    const m = runtime;
    stats.textContent = recent.join('\n') + '\nFrame ' + m._ViceLogicFrame() +
      ' · state ' + m._ViceGameState() + ' · menu ' + m._ViceMenuScreen() +
      ' · ' + m._ViceRenderWidth() + '×' + m._ViceRenderHeight() +
      ' · read ' + (reads / 1048576).toFixed(1) + ' MiB' +
      ' · audio deferrals ' + audioDeferrals;
  }
}, 500);

async function get(url) {
  const response = await fetch(url);
  if (response.status === 409) throw Error('Game files changed or unavailable. Restart the server.');
  if (!response.ok) throw Error('Unable to load ' + url + ' (' + response.status + ')');
  return response;
}

async function makeReader() {
  if (!crossOriginIsolated) throw Error('Use the local server with cross-origin isolation enabled.');
  const block = 512 * 1024;
  const cache = new Map();
  const worker = new Worker('blocks.js');
  const shared = new SharedArrayBuffer(block + 4);
  const state = new Int32Array(shared, 0, 1);
  const bytes = new Uint8Array(shared, 4);
  await new Promise((resolve, reject) => {
    worker.onmessage = resolve;
    worker.onerror = () => reject(Error('Archive worker failed to initialize'));
    worker.postMessage({shared});
  });
  function chunk(id, size, start) {
    const key = id + '/' + start;
    let data = cache.get(key);
    if (data) cache.delete(key);
    else {
      const length = Math.min(block, size - start);
      Atomics.store(state, 0, 0);
      worker.postMessage({id, size, start, length});
      // The main browser thread cannot use Atomics.wait. Only a cache miss
      // waits here, with a hard deadline for a lost local server or worker.
      const end = performance.now() + 4000;
      while (!Atomics.load(state, 0)) {
        if (performance.now() >= end) throw Error('Local archive server timed out');
      }
      const result = Atomics.load(state, 0);
      if (result === -2) throw Error('Game files changed or unavailable. Restart the server.');
      if (result < 0) throw Error('Failed to read archive ' + id + ' at ' + start);
      data = bytes.slice(0, length);
      reads += length;
      if (cache.size >= 128) cache.delete(cache.keys().next().value);
    }
    cache.set(key, data);
    return data;
  }
  return (id, size) => (stream, target, offset, length, position) => {
    const count = Math.min(length, Math.max(0, size - position));
    for (let done = 0; done < count;) {
      const at = position + done;
      const inside = at % block;
      const data = chunk(id, size, at - inside);
      const n = Math.min(count - done, data.length - inside);
      target.set(data.subarray(inside, inside + n), offset + done);
      done += n;
    }
    return count;
  };
}

async function mount(m) {
  const fs = m.FS;
  const root = '/gtavc';
  const manifest = await (await get('/manifest.json')).json();
  verbose = manifest.verbose;
  status.textContent = 'Loading game data…';
  const [reader, buffer] = await Promise.all([
    makeReader(), get('/small.bin').then(r => r.arrayBuffer())
  ]);
  let cursor = 0;
  for (const [id, {name, size}] of manifest.files.entries()) {
    const path = root + '/' + name;
    const slash = path.lastIndexOf('/');
    const dir = path.slice(0, slash);
    fs.mkdirTree(dir);
    if (size < manifest.threshold) {
      const data = new Uint8Array(buffer, cursor, size);
      fs.createDataFile(dir, path.slice(slash + 1), data, true, false, true);
      cursor += size;
    } else {
      const node = fs.create(path, 0o444);
      node.usedBytes = size;
      node.stream_ops = {...node.stream_ops, read: reader(id, size)};
    }
  }
  if (cursor !== buffer.byteLength) throw Error('Game files changed during launch. Restart the server.');
  fs.mkdirTree(root + '/userfiles');
  fs.mount(m.IDBFS, {}, root + '/userfiles');
  await new Promise((resolve, reject) => fs.syncfs(true, e => e ? reject(e) : resolve()));
  saves = createSaveQueue(fs, {
    onError(error) {
      log('Browser save failed: ' + (error?.message || error));
      document.exitPointerLock();
      retrySave.disabled = false;
      saveStatus.hidden = false;
    },
    onSaved() {
      if (!saveStatus.hidden && runtime && !restarting) canvas.focus();
      saveStatus.hidden = true;
      retrySave.disabled = false;
    }
  });
  m.onSaveChange = saves.mark;
  fs.chdir(root);
  log('Mounted ' + manifest.files.length + ' files');
}

function onNewGame() {
  if (restarting) return;
  restarting = true;
  runtime = null;
  document.exitPointerLock();
  launch.hidden = false;
  status.textContent = 'Starting a new game…';
  finishRestart().catch(fail);
}

async function finishRestart() {
  try {
    await saves.flush();
  } catch {
    status.textContent = 'Retry the save to continue.';
    return;
  }
  sessionStorage.setItem(restartKey, String(Date.now()));
  location.reload();
}

async function boot() {
  play.disabled = true;
  status.textContent = 'Starting reVC…';
  await createReVC({
    canvas,
    startNewGame,
    onNewGame,
    print: log,
    printErr: log,
    onAbort: reason => fail(reason || 'Engine stopped'),
    preRun: [m => {
      m.addRunDependency('pc-install');
      mount(m).then(() => m.removeRunDependency('pc-install')).catch(fail);
    }],
    onRuntimeInitialized() {
      runtime = this;
      launch.hidden = true;
      canvas.focus();
    }
  });
}
play.onclick = boot;
if (startNewGame) boot();
