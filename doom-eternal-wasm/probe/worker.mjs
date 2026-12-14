import { openStream, sample } from './reads.mjs';

self.onmessage = async ({data}) => {
  try {
    const api = await openStream(self.location.href);
    self.postMessage({step:'runtime', detail:'64-bit pointers, 1 MiB of shared memory'});
    if (data.recording) await new Promise(resolve => setTimeout(resolve, 1200));
    const reads = await sample(api, self.location.href, data.source);
    self.postMessage({step:'archive', detail:'4 reads, including both sides of 4 and 8 GiB',
      shared:api.memory.buffer, reads});
  } catch (error) {
    self.postMessage({error:String(error.message || error)});
  }
};
