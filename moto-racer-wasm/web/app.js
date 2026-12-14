const get = selector => document.querySelector(selector);
const canvas = get('canvas');
const ctx = canvas.getContext('2d', {alpha: false, desynchronized: true});
const cover = get('#cover');
const play = get('#play');
const status = get('#status');
const progress = get('progress');
const sound = get('#sound');
const full = get('#full');
const notice = get('#notice');
const params = new URL(location.href).searchParams;
const rider = params.get('rider');
const testing = params.get('ride') === '1' || !!rider;
const stats = get('#stats');
const software = params.has('software');
let logicalWidth = 640, logicalHeight = 480, drawn = 0, lastStats = 0;
function viewport() {
  if (!control) return;
  Atomics.store(control,6,Math.round(innerWidth * devicePixelRatio));
  Atomics.store(control,7,Math.round(innerHeight * devicePixelRatio));
}
window.addEventListener('resize', viewport);
let worker, control, audio, gain, queued = 0, muted = false, playing = false;
let db, timer, drive, graphics, readback, linkWorker;

function notify(message, duration = 4000) {
  notice.textContent = message;
  notice.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { notice.hidden = true; }, duration);
}

async function readProgress() {
  if (testing) return {};
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('moto-racer', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('profile');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      db = open.result;
      const files = {};
      const scan = db.transaction('profile').objectStore('profile').openCursor();
      scan.onsuccess = () => {
        const entry = scan.result;
        if (!entry) {
          if (Object.keys(files).length) notify('Local settings loaded.');
          return resolve(files);
        }
        files[entry.key] = entry.value;
        entry.continue();
      };
      scan.onerror = () => reject(scan.error);
    };
  });
}

function save(changes) {
  if (!db || testing) return;
  const tx = db.transaction('profile', 'readwrite');
  for (const [path, bytes] of Object.entries(changes)) tx.objectStore('profile').put(bytes, path);
  tx.onabort = () => notify('Could not save progress on this device.');
}

function setSound() {
  sound.textContent = muted ? 'Sound off' : 'Sound on';
  sound.setAttribute('aria-pressed', String(!muted));
  if (control) Atomics.store(control, 4, Number(muted));
  if (gain) gain.gain.value = muted || document.hidden ? 0 : 0.78;
}

function playAudio(bytes) {
  if (!audio || audio.state !== 'running' || muted || document.hidden) return;
  const now = audio.currentTime;
  if (queued > now + .2) return;
  if (queued < now + .006) queued = now + .055;
  const pcm = new Int16Array(bytes);
  const buffer = audio.createBuffer(2, pcm.length / 2, 44100);
  for (let c = 0; c < 2; c++) {
    const samples = buffer.getChannelData(c);
    for (let i = 0; i < samples.length; i++) samples[i] = pcm[2 * i + c] / 32768;
  }
  const source = audio.createBufferSource();
  source.buffer = buffer;
  source.connect(gain);
  source.start(queued);
  queued += buffer.duration;
}

const keys = {
  Enter: 40, Escape: 41, Backspace: 42, Tab: 43, Space: 44, Minus: 45, Equal: 46,
  Comma: 54, Period: 55, Slash: 56, Insert: 73, Home: 74, PageUp: 75, Delete: 76,
  End: 77, PageDown: 78, ArrowRight: 79, ArrowLeft: 80, ArrowDown: 81, ArrowUp: 82,
  NumpadEnter: 88, ControlLeft: 224, ShiftLeft: 225, AltLeft: 226,
  ControlRight: 228, ShiftRight: 229, AltRight: 230
};
for (let i = 0; i < 26; i++) keys['Key' + String.fromCharCode(i + 65)] = i + 4;
for (let i = 0; i < 10; i++) keys['Digit' + ((i + 1) % 10)] = i + 30;
for (let i = 1; i <= 10; i++) keys['F' + i] = i + 57;

function enqueue(value) {
  if (!playing) return;
  const write = Atomics.load(control, 0);
  const next = (write + 1) & 255;
  if (next === Atomics.load(control, 1)) {
    Atomics.store(control, 5, 1); // Release held keys after an overrun.
    return;
  }
  control[8 + write] = value;
  Atomics.store(control, 0, next);
}

async function fullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { notify('Fullscreen unavailable. Use F11 in Chrome.'); }
}
full.onclick = fullscreen;
document.addEventListener('fullscreenchange', () => {
  full.textContent = document.fullscreenElement ? 'Windowed' : 'Fullscreen';
});
sound.onclick = () => {
  muted = !muted;
  if (!muted) audio?.resume();
  setSound();
  if (playing) canvas.focus();
};
function key(e) {
  if (!playing || e.metaKey || !keys[e.code] || (e.ctrlKey && /^Key/.test(e.code))) return;
  if (e.code === 'Enter' && e.altKey) {
    e.preventDefault();
    if (e.type === 'keydown' && !e.repeat) fullscreen();
    return;
  }
  if (e.target instanceof HTMLButtonElement && ['Enter', 'Space'].includes(e.code)) return;
  if (e.code === 'Tab') return;
  e.preventDefault();
  if (e.repeat) return;
  enqueue(((e.type === 'keydown' ? 1 : 2) << 24) | keys[e.code]);
}
window.addEventListener('keydown', key);
window.addEventListener('keyup', key);
for (const [name, code] of [['pointermove', 3], ['pointerdown', 4], ['pointerup', 5]]) {
  canvas.addEventListener(name, e => {
    if (!playing || (code !== 3 && e.button !== 0)) return;
    if (code === 4) {
      if (e.isTrusted) canvas.setPointerCapture(e.pointerId);
      canvas.focus();
    }
    const r = canvas.getBoundingClientRect();
    const x = Math.max(0, Math.min(logicalWidth - 1, Math.floor((e.clientX - r.left) * logicalWidth / r.width)));
    const y = Math.max(0, Math.min(logicalHeight - 1, Math.floor((e.clientY - r.top) * logicalHeight / r.height)));
    enqueue(code << 24 | x << 12 | y);
  });
}
window.addEventListener('blur', () => enqueue(6 << 24));
document.addEventListener('visibilitychange', () => {
  if (!control) return;
  if (document.hidden) enqueue(6 << 24);
  Atomics.store(control, 3, Number(document.hidden));
  Atomics.notify(control, 3);
  setSound();
});
function finish(message) {
  playing = false;
  worker?.terminate();
  linkWorker?.terminate();
  worker = control = null;
  if (graphics) graphics.gl.getExtension('WEBGL_lose_context')?.loseContext();
  graphics = readback = null;
  audio?.close();
  audio = gain = null;
  queued = 0;
  document.body.classList.remove('playing');
  stats.hidden = true;
  get('#tips').hidden = true;
  cover.hidden = play.hidden = false;
  progress.hidden = true;
  status.textContent = message;
  play.textContent = 'Restart';
  play.focus();
}

function receive({data}) {
  try { handle(data); } catch (error) { finish(error.message); }
}

function handle(data) {
  switch (data.type) {
    case 'texture': graphics.texture(data.id,data.width,data.height,data.bytes); break;
    case 'remove': graphics.remove(data.id); break;
    case 'render':
      graphics.render(data.w,data.h,data.v,data.i,data.batches,data.present,data.busy);
      break;
    case 'readback': {
      const ready=new Int32Array(readback,0,4);
      graphics.readback(new Uint16Array(readback,16),0,graphics.width);
      Atomics.store(ready,0,1);
      Atomics.notify(ready,0);
      break;
    }
    case 'progress':
      progress.value = data.loaded / data.total;
      status.textContent = 'Loading game · ' + Math.floor(progress.value * 100) + '%';
      break;
    case 'frame':
      logicalWidth = data.logicalWidth || data.width;
      logicalHeight = data.logicalHeight || data.height;
      if (canvas.width !== data.width || canvas.height !== data.height) {
        canvas.width = data.width;
        canvas.height = data.height;
        canvas.style.width = 'min(100vw, ' + (100 * data.width / data.height) + 'dvh)';
        document.body.classList.toggle('wide', logicalWidth / logicalHeight > 1.5);
      }
      if (data.surface) {
        ctx.drawImage(data.surface,0,0);
      } else {
        ctx.putImageData(new ImageData(new Uint8ClampedArray(data.pixels), data.width, data.height), 0, 0);
      }
      Atomics.store(control, 2, 0);
      Atomics.notify(control, 2);
      if (params.has('stats')) {
        drawn++;
        const now = performance.now();
        if (now - lastStats >= 600) {
          stats.hidden = false;
          stats.textContent = [data.width + ' × ' + data.height,
            Math.round(1000 * drawn / (now-lastStats)) + ' FPS'].join(' · ');
          drawn=0;
          lastStats=now;
        }
      }
      if (!playing) {
        playing = true;
        document.body.classList.add('playing');
        cover.hidden = true;
        get('#tips').hidden = false;
        canvas.focus();
        lastStats = performance.now();
        drawn = 0;
        if (testing) drive({canvas, audio, gain, notify});
      }
      break;
    case 'audio': playAudio(data.samples); break;
    case 'save': save(data.changes); break;
    case 'link': notify(data.message); break;
    case 'exit': finish('Game closed'); break;
    case 'error': finish(data.message); break;
  }
}

play.onclick = async () => {
  if (worker || play.hidden) return;
  play.hidden = true;
  status.textContent = 'Starting engine…';
  progress.value = 0;
  progress.hidden = false;
  try {
    if (!crossOriginIsolated) throw Error('Open the game with the local Moto Racer server.');
    control = new Int32Array(new SharedArrayBuffer(264 * 4));
    viewport();
    audio = new AudioContext({latencyHint: 'interactive'});
    gain = audio.createGain();
    gain.connect(audio.destination);
    setSound();
    await audio.resume();
    if (rider) drive = state => parent.riderReady(rider,state);
    else if (testing) drive = (await import('/test-drive.js')).drive;
    const saved = await readProgress().catch(() => {
      notify('Browser storage unavailable. Progress will be temporary.');
      return {};
    });
    worker = new Worker('/game-worker.js');
    worker.onmessage = receive;
    worker.onerror = event => finish(event.message || 'Could not load the game worker');
    if (!software) {
      try {
        graphics = new RaceGraphics(control,frame => handle({type:'frame',...frame}));
        readback = new SharedArrayBuffer(16 + 3840 * 2880 * 2);
      } catch (error) { notify('Software rendering · ' + error.message.slice(0,100)); }
    }
    const {port1,port2}=new MessageChannel();
    linkWorker=new Worker('/link-io.js');
    linkWorker.postMessage({port:port1},[port1]);
    linkWorker.onerror=()=>notify('Play Link is unavailable.');
    worker.postMessage({shared: control.buffer, saved, testing, readback, linkPort:port2},[port2]);
  } catch (error) { finish(error.message); }
};
if (params.has('pair')) {
  play.disabled = true;
  import('/test-pair.js').then(({prepare}) => prepare(play, status)).catch(() => {
    status.textContent = 'Paired test unavailable. Choose Play Link in the game to race.';
    play.disabled = false;
  });
}
