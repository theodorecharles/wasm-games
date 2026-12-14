import {createReader, MAX_REPLY} from './ranges.mjs';

// Call from a dedicated file-system worker. Waiting on the UI thread would
// block painting, audio and input while a game file is being read.
export async function openFiles(entries, resolve) {
  if (typeof document !== 'undefined' || !self.crossOriginIsolated)
    throw new Error('Asset streaming requires an isolated worker');
  const io = new Worker(new URL('./io-worker.mjs', import.meta.url), {type: 'module'});
  const state = new Int32Array(new SharedArrayBuffer(4));
  const output = new Uint8Array(new SharedArrayBuffer(MAX_REPLY));
  let closed = false;
  let fetchMs = 0;
  function close() {
    if (!closed) io.terminate();
    closed = true;
  }
  function pull(file, start, end, size) {
    if (closed) throw new Error('Asset stream is closed');
    const url = new URL(resolve(file), self.location.href);
    if (url.origin !== self.location.origin) throw new Error('Unexpected asset origin');
    const before = performance.now();
    Atomics.store(state, 0, 0);
    io.postMessage({url: url.href, start, end, size, output, state});
    if (Atomics.wait(state, 0, 0, 35000) === 'timed-out') {
      close(); // Never reuse the buffer while an old fetch may still write it.
      throw new Error('Asset read timed out');
    }
    const bytes = Atomics.load(state, 0);
    fetchMs += performance.now() - before;
    if (bytes !== end - start + 1) throw new Error('Asset read failed for file ' + file);
    return output.subarray(0, bytes);
  }
  // Yield until the nested worker can process requests. Waiting before it
  // has started can prevent Chrome from creating the worker.
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('Asset worker did not start')), 8000);
      io.onmessage = ({data}) => {
        clearTimeout(timeout);
        if (data === 'ready') setTimeout(resolve, 0);
        else reject(new Error('Invalid asset worker response'));
      };
      io.onerror = e => {
        clearTimeout(timeout);
        reject(new Error(e.message || 'Cannot load asset worker'));
      };
    });
  } catch (error) {
    close();
    throw error;
  }
  const cache = createReader(entries, pull);
  return {read: cache.read, close, stats: () => ({...cache.stats(), fetchMs: Math.round(fetchMs)})};
}
