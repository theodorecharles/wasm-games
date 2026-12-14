export const size = (1n << 33n) + 65537n;
function windows(length) { return [
  [0n, 64], [(1n << 32n) - 32768n, 65536], [(1n << 33n) - 256n, 512], [length - 3n, 32768],
]; }

export function ensure(condition, text) {
  if (!condition) throw new Error(text);
}

function reference(start, count) {
  let hash = 2166136261;
  const first = Number(start % 251n);
  for (let i = 0; i < count; ++i)
    hash = Math.imul(hash ^ ((first + i) % 251), 16777619) >>> 0;
  return hash;
}

export async function openStream(base) {
  const response = await fetch(new URL('stream.wasm', base));
  const { instance } = await WebAssembly.instantiateStreaming(response);
  const api = instance.exports;
  ensure(api.memory.buffer instanceof SharedArrayBuffer, 'Shared memory unavailable');
  ensure(typeof api.buffer(0) === 'bigint', 'Expected 64-bit pointers');
  return api;
}

export async function load(api, base, i, start, requested, get = fetch, length = size, expected = null) {
  const count = api.reserve(i, start, requested, length);
  ensure(count, 'Cannot reserve read slot ' + i);
  try {
    const end = start + BigInt(count - 1);
    const range = 'bytes=' + start + '-' + end;
    const response = await get(new URL('fixture', base), { headers: { Range: range } });
    ensure(response.status === 206 &&
      response.headers.get('content-range') === 'bytes ' + start + '-' + end + '/' + length,
      'Wrong server range');
    const bytes = new Uint8Array(await response.arrayBuffer());
    ensure(bytes.length === count, 'Short read');
    const offset = Number(api.buffer(i));
    new Uint8Array(api.memory.buffer, offset, count).set(bytes);
    ensure(api.publish(i, count), 'Could not publish a completed read');
    ensure(api.matches(i, start) === count, 'Lost the 64-bit offset');
    ensure(!api.matches(i, start ^ (1n << 32n)), 'High offset aliases another page');
    ensure(api.matches(i, start) === count && !api.reserve(i, start, 1, length), 'Reused a busy slot');
    const digest = api.checksum(i) >>> 0;
    ensure(digest === (expected ?? reference(start, count)), 'Incorrect data in shared memory');
    return { offset, count, digest };
  } catch (error) {
    api.release(i);
    throw error;
  }
}

export async function sample(api, base, source = {size, checksums:null}) {
  const length = BigInt(source.size);
  const records = await Promise.all(windows(length).map(([start, count], i) =>
    load(api, base, i, start, count, fetch, length, source.checksums?.[i])));
  ensure(records.map(r => r.count).join() === '64,65536,512,3', 'Unexpected read sizes');
  return records;
}
