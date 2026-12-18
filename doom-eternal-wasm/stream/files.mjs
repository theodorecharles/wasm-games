import {createReader, MAX_REPLY} from './ranges.mjs';

export class AssetReadError extends Error {}

// Call from a dedicated file-system worker. Waiting on the UI thread would
// block painting, audio and input while a game file is being read.
export async function openFiles(entries, resolve, assetCache = null) {
  if (typeof document !== 'undefined' || !self.crossOriginIsolated)
    throw new Error('Asset streaming requires an isolated worker');
  const urls = entries.map((_, file) => {
    const url = new URL(resolve(file), self.location.href);
    if (url.origin !== self.location.origin) throw new Error('Unexpected asset origin');
    return url.href;
  });
  if (assetCache && !urls.every((url, i) => url === self.location.origin + '/disk/' + i))
    throw new Error('Only immutable installation ranges can be cached');
  const cache = createReader(entries, pull);
  const request = new Float64Array(new SharedArrayBuffer(32));
  const io = new Worker(new URL('./io-worker.mjs', import.meta.url), {type: 'module'});
  const state = new Int32Array(new SharedArrayBuffer(12));
  const output = new Uint8Array(new SharedArrayBuffer(MAX_REPLY));
  let closed = false;
  let fetchMs = 0;
  function close() {
    if (!closed) io.terminate();
    closed = true;
  }
  function pull(file, start, end, size) {
    if (closed) throw new AssetReadError('Asset stream is closed');
    const before = performance.now();
    request.set([file, start, end, size]);
    Atomics.store(state, 0, -1);
    Atomics.notify(state, 0);
    // A previous reply can be observed after its store but before its notify.
    // That late notify may wake this request before the new reply is ready.
    let bytes;
    while ((bytes = Atomics.load(state, 0)) === -1) {
      const remaining = before + 35000 - performance.now();
      if (remaining <= 0 || Atomics.wait(state, 0, -1, remaining) === 'timed-out') {
        close(); // Never reuse the buffer while an old fetch may still write it.
        throw new AssetReadError('Asset read timed out');
      }
    }
    fetchMs += performance.now() - before;
    if (bytes !== end - start + 1) throw new AssetReadError('Asset read failed for file ' + file);
    const data = output.subarray(0, bytes);
    return Atomics.load(state, 1) ? {cached: true, bytes: data} : data;
  }
  // Yield until the nested worker can process requests. Waiting before it
  // has started can prevent Chrome from creating the worker.
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('Asset worker did not start')), 8000);
      io.onmessage = ({data}) => {
        clearTimeout(timeout);
        if (data === 'ready') resolve();
        else reject(new Error('Invalid asset worker response'));
      };
      io.onerror = e => {
        clearTimeout(timeout);
        reject(new Error(e.message || 'Cannot load asset worker'));
      };
      io.postMessage({urls, output, state, request, assetCache});
    });
  } catch (error) {
    close();
    throw error;
  }
  function read(file, output, offset, length, position) {
    if (closed) throw new AssetReadError('Asset stream is closed');
    return cache.read(file, output, offset, length, position);
  }
  return {read, close, stats: () => ({...cache.stats(), persistentReservedBytes: Atomics.load(state, 2), fetchMs: Math.round(fetchMs)})};
}
