import {readRange} from './ranges.mjs';

// The runtime performs synchronous file-system calls. Keep the request and
// result in shared memory so neither side needs a message from a blocked
// parent worker. Only the two initialization messages use the event loop.
self.onmessage = async ({data: {urls, output, state, request}}) => {
  self.onmessage = null;
  self.postMessage('ready');
  for (;;) {
    const previous = Atomics.load(state, 0);
    if (previous !== -1) {
      const sleep = Atomics.waitAsync(state, 0, previous);
      if (sleep.async) await sleep.value;
      continue;
    }
    const [file, start, end, size] = request;
    let result;
    try {
      result = await readRange(urls[file], size, start, end, output);
    } catch (error) {
      result = -2;
      console.error('Asset stream', error.message);
    }
    Atomics.store(state, 0, result);
    Atomics.notify(state, 0);
  }
};
