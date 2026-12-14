import {readRange} from './ranges.mjs';

// One transfer at a time. Only completed requests are visible to the cache.
self.onmessage = async ({data: {url, start, end, size, output, state}}) => {
  let result;
  try {
    result = await readRange(url, size, start, end, output);
  } catch (error) {
    result = -1;
    console.error('Asset stream', error.message);
  }
  Atomics.store(state, 0, result);
  Atomics.notify(state, 0);
};
self.postMessage('ready');
