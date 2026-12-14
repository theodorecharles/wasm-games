'use strict';

async function addresses() {
  const { instance } = await WebAssembly.instantiateStreaming(fetch('/memory.wasm'));
  const { memory, write, read } = instance.exports;
  // Only a few pages of this virtual range are touched.
  const image = 0x140000000n;
  const script = 0x160000000n;
  const video = 0x162000000n;
  const required = (video >> 16n) + 2n;
  memory.grow(required - 1n);
  const locations = [0n, image & 0xffffffffn, image, image + 65534n, script, video];
  locations.forEach((p, i) => write(p, i + 1));
  if (!locations.every((p, i) => read(p) === i + 1)) throw Error('Guest addresses aliased');
  return {pages: Number(required), probes: locations.length};
}

async function ranges() {
  const edge = 2 ** 32;
  const size = edge + 65537;
  let total = 0;
  const cases = [[0,0], [edge - 32, edge + 31], [edge + 256, edge + 767], [size - 1, size - 1]];
  for (const [from, to] of cases) {
    const response = await fetch('/fixture', {headers: {Range: 'bytes=' + from + '-' + to}});
    if (response.status !== 206 || response.headers.get('Content-Range') !==
        'bytes ' + from + '-' + to + '/' + size) throw Error('Incorrect range response');
    const data = new Uint8Array(await response.arrayBuffer());
    if (data.length !== to - from + 1 || data.some((b, i) => b !== (from + i) % 251))
      throw Error('Range data mismatch');
    total += data.length;
  }
  const out = await fetch('/fixture', {headers: {Range: 'bytes=' + size + '-' + (size + 10)}});
  if (out.status !== 416 || out.headers.get('Content-Range') !== 'bytes */' + size)
    throw Error('Invalid range accepted');
  return {windows: cases.length, bytes: total, invalid: out.status};
}

onmessage = async ({data}) => {
  try {
    if (data.task === 'shared') {
      const words = new Int32Array(data.memory.buffer);
      Atomics.store(words, 1, 123);
      postMessage({waiting:true});
      const result = Atomics.wait(words, 0, 0, 3000);
      if (result !== 'ok' || Atomics.load(words, 2) !== 234) throw Error('Wake failed ' + result);
      postMessage({result});
    } else {
      postMessage({result:await (data.task === 'addresses' ? addresses() : ranges())});
    }
  } catch (e) { postMessage({error:String(e)}); }
};
