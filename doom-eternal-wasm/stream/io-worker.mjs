import {readRange} from './ranges.mjs';

// The runtime performs synchronous file-system calls. Keep the request and
// result in shared memory so neither side needs a message from a blocked
// parent worker. Only the two initialization messages use the event loop.
self.onmessage = async ({data: {urls, output, state, request, assetCache}}) => {
  self.onmessage = null;
  let cache = null, first = true;
  const archives = Array.isArray(assetCache?.archives) ? new Set(assetCache.archives) : null;
  if (archives?.size) import('./asset-cache.mjs').then(m => m.openRangeCache(assetCache))
    .then(value => cache = value).catch(err => console.warn('Asset cache disabled', err.name));
  self.postMessage('ready');
  for (;;) {
    const previous = Atomics.load(state, 0);
    if (previous !== -1) {
      const sleep = Atomics.waitAsync(state, 0, previous);
      if (sleep.async) await sleep.value;
      continue;
    }
    const [file, start, end, size] = request;
    // The first transfer verifies the live installation across 4 GiB.
    const store = !first && cache && archives.has(file) ? cache : null;
    first = false;
    let result, hit = 0;
    try {
      const key = store && [file, size, start, end - start + 1];
      const bytes = store && await store.read(key);
      if (bytes) {
        output.set(bytes);
        result = bytes.length;
        hit = 1;
      } else {
        result = await readRange(urls[file], size, start, end, output);
        store?.remember(key, output);
      }
    } catch (error) {
      result = -2;
      console.error('Asset stream', error.message);
    }
    Atomics.store(state, 1, hit);
    Atomics.store(state, 2, cache?.reservedBytes || 0);
    Atomics.store(state, 0, result);
    Atomics.notify(state, 0);
  }
};
