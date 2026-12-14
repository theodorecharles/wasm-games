'use strict';

// SDL's Emscripten startup asks for display dimensions and URL hints even
// with only its event subsystem enabled. There is no DOM in this worker.
self.screen = {width: 640, height: 480};
self.window = {location: {search: ''}, screen, innerWidth: 640, innerHeight: 480};
importScripts('play-link.js','motoracer.js');

const send = (type, data = {}) => postMessage({type, ...data});

async function install(app, saved) {
  const fs = app.FS;
  fs.mkdirTree('/game/data');
  fs.mkdir('/user');
  fs.mkdir('/music');
  const response = await fetch('/manifest.json');
  if (!response.ok) throw Error('Game data manifest unavailable');
  const entries = await response.json();
  const total = entries.reduce((n, file) => n + file.size, 0);
  let loaded = 0;
  const blobs = [];
  async function copy() {
    while (entries.length) {
      const {name, size, url} = entries.shift();
      const response = await fetch(url);
      if (!response.ok) throw Error('Missing game file ' + name);
      if (name.endsWith('.wav')) {
        const data = await response.blob();
        if (data.size !== size) throw Error('Incomplete music track ' + name);
        blobs.push({name, data});
      } else {
        const data = new Uint8Array(await response.arrayBuffer());
        if (data.length !== size) throw Error('Incomplete game file ' + name);
        const path = '/game/' + name;
        fs.mkdirTree(path.slice(0, path.lastIndexOf('/')));
        fs.writeFile(path, data, {canOwn: true});
      }
      loaded += size;
      send('progress', {loaded, total});
    }
  }
  await Promise.all(Array.from({length: 4}, copy));
  // Keep the CD tracks as file-backed blobs, outside the Wasm heap.
  fs.mount(app.WORKERFS, {blobs}, '/music');
  for (const {name} of blobs) fs.symlink('/music/' + name, '/game/' + name);
  for (const [path, data] of Object.entries(saved)) {
    if (isSave(path) && data instanceof Uint8Array) fs.writeFile(path, data);
  }
}

function isSave(path) {
  return /^\/game\/(motoracer\.ini|recomp_state\.txt|data\/((config|list(01)?)\.bpt|[a-z0-9_-]+\.(sav|dat)))$/i.test(path);
}

function saveWatcher(fs) {
  const known = new Map();
  let next = 0;
  function check(first = false) {
    const paths = [...fs.readdir('/game').map(n => '/game/' + n),
                   ...fs.readdir('/game/data').map(n => '/game/data/' + n)];
    const changes = {};
    for (const path of paths.filter(isSave)) {
      const stamp = fs.stat(path).mtime.getTime();
      if (!first && known.get(path) !== stamp) changes[path] = fs.readFile(path);
      known.set(path, stamp);
    }
    if (Object.keys(changes).length) send('save', {changes});
  }
  check(true);
  return (now, force = false) => {
    if (!force && now < next) return;
    next = now + 1500;
    check();
  };
}

// Keep WebGL on the display thread, which yields between frames. A synchronous
// Wasm loop must never retain a succession of full-size GPU back buffers.
function display(control, readback, save) {
  const pixels = new Uint16Array(readback, 16);
  const ready = new Int32Array(readback, 0, 4);
  let w=0, h=0;
  return {
    texture(id,width,height,rgba) {
      const bytes=rgba.slice();
      postMessage({type:'texture',id,width,height,bytes},[bytes.buffer]);
    },
    remove(id) { send('remove',{id}); },
    render(width,height,vertices,indices,commands,present) {
      w=width; h=height;
      save(performance.now());
      const busy=Atomics.load(control,2);
      if (busy) Atomics.wait(control,2,1,1000);
      if (present && Atomics.exchange(control,2,1)) return;
      const v=vertices.slice(), i=indices.slice(), batches=commands.slice();
      postMessage({type:'render',w,h,v,i,batches,present,busy},[v.buffer,i.buffer,batches.buffer]);
    },
    readback(heap,ptr,pitch) {
      if (w*h>pixels.length) throw Error('Readback surface too large');
      Atomics.store(ready,0,0);
      send('readback');
      if (Atomics.wait(ready,0,0,5000)==='timed-out') throw Error('Display did not respond');
      for (let y=0;y<h;y++) heap.set(pixels.subarray(y*w,(y+1)*w),ptr+y*pitch);
    }
  };
}

async function start({shared, saved, testing, readback, linkPort}) {
  const control = new Int32Array(shared);
  const recent = [];
  const log = value => {
    recent.push(String(value).slice(0, 180));
    if (recent.length > 5) recent.shift();
  };
  let save = () => {};
  const graphics = readback ? display(control,readback,(time)=>save(time)) : null;
  const playLink = new PlayLink('ws://' + location.hostname + ':' + (Number(location.port) + 1),
    message => send('link', {message}),linkPort);
  const app = await createMotoRacer({
    noInitialRun: true, print: log, printErr: log,
    graphics, playLink,
    onPixels(heap, ptr, width, height) {
      save(performance.now());
      // Keep at most one frame in transit if painting falls behind.
      if (Atomics.exchange(control, 2, 1)) return;
      const pixels = heap.slice(ptr, ptr + width * height * 4).buffer;
      postMessage({type: 'frame', pixels, width, height}, [pixels]);
    },
    onSamples(heap, ptr, count) {
      if (Atomics.load(control, 4)) return;
      const samples = heap.slice(ptr, ptr + count).buffer;
      postMessage({type: 'audio', samples}, [samples]);
    },
    nextEvent() {
      const read = Atomics.load(control, 1);
      if (read !== Atomics.load(control, 0)) {
        const event = control[8 + read];
        Atomics.store(control, 1, (read + 1) & 255);
        return event;
      }
      // A synchronous guest cannot receive JS messages while its loop runs.
      if (Atomics.exchange(control, 5, 0)) return 6 << 24;
      // The other rider still needs game updates if a Link window loses visibility.
      if (!playLink.local && Atomics.load(control, 3)) {
        save(performance.now(), true);
        while (Atomics.load(control, 3)) Atomics.wait(control, 3, 1);
      }
      return 0;
    }
  });
  await install(app, saved);
  if (!testing) save = saveWatcher(app.FS);
  try {
    const status = app.callMain(['--game-dir', '/game']);
    if (status) throw Error('Game exited with code ' + status);
  } catch (error) {
    console.warn('Last game messages', recent);
    throw error;
  } finally {
    save(performance.now(), true);
  }
  send('exit');
}

self.onmessage = ({data}) => {
  self.onmessage = null;
  start(data).catch(error => send('error', {message: String(error).slice(0, 210)}));
};
