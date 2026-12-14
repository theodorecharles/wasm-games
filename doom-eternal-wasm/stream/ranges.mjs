// The game seeks across multi-gigabyte files. Keep all offsets as exact
// integers. Never coerce an archive position to a 32-bit value.
export const PAGE = 128 * 1024;
export const MAX_REPLY = 4 * 1024 * 1024;
export const CACHE_BYTES = 64 * 1024 * 1024;
const valid = n => Number.isSafeInteger(n) && n >= 0;

export async function readRange(url, size, start, end, output, get = fetch) {
  const length = end - start + 1;
  if (![start, end, size].every(valid) || end >= size || length < 1 ||
      length > MAX_REPLY || output.length < length) throw new RangeError('Invalid range');

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await get(url, {
      headers: { Range: 'bytes=' + start + '-' + end },
      cache: 'no-store', redirect: 'error', mode: 'same-origin', signal: controller.signal,
    });
    // Check headers before reading. A server ignoring Range could otherwise
    // make an innocent seek buffer the entire archive.
    const advertised = response.headers.get('content-length');
    const encoding = response.headers.get('content-encoding');
    if (response.status !== 206 ||
        response.headers.get('content-range') !== 'bytes ' + start + '-' + end + '/' + size ||
        (advertised !== null && advertised !== String(length)) ||
        (encoding && encoding !== 'identity') || !response.body) {
      throw new Error('Expected an exact partial response (HTTP ' + response.status + ')');
    }
    const reader = response.body.getReader();
    let used = 0;
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      if (used + value.length > length) throw new Error('Oversized range response');
      output.set(value, used);
      used += value.length;
    }
    if (used !== length) throw new Error('Short range response');
    return used;
  } catch (e) {
    controller.abort();
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

// read() is synchronous for the file system hosted on the runtime worker.
// pull() may return a view of a reusable, shared transfer buffer.
export function createReader(entries, pull, budget = CACHE_BYTES) {
  if (!valid(budget) || budget < PAGE || budget > CACHE_BYTES)
    throw new RangeError('Invalid cache size');
  const capacity = Math.floor(budget / PAGE);
  const pages = new Map();
  const files = entries.map(({size}) => {
    if (!valid(size)) throw new RangeError('Invalid file size');
    return {size, next: -1, window: 1, networkBytes: 0, readBytes: 0};
  });
  const counters = {hits: 0, requests: 0, networkBytes: 0, readBytes: 0,
    reads: 0, residentBytes: 0, peakBytes: 0, largestRequest: 0};
  const id = (file, offset) => file + '/' + offset;
  function getPage(file, start, demand) {
    const state = files[file];
    const key = id(file, start);
    if (pages.has(key)) {
      const page = pages.get(key);
      pages.delete(key);
      pages.set(key, page);
      counters.hits++;
      return page;
    }
    const ahead = state.next === start ? state.window * 2 : 1;
    let count = Math.min(capacity, MAX_REPLY / PAGE, Math.max(ahead, Math.ceil(demand / PAGE)));
    // Do not download an already cached suffix on a backward seek.
    for (let i = 1; i < count; ++i) {
      if (pages.has(id(file, start + i * PAGE))) { count = i; break; }
    }
    const limit = Math.min(state.size, start + count * PAGE);
    const bytes = pull(file, start, limit - 1, state.size);
    if (!(bytes instanceof Uint8Array) || bytes.length !== limit - start)
      throw new Error('Incomplete file read');
    counters.requests++;
    counters.networkBytes += bytes.length;
    counters.largestRequest = Math.max(counters.largestRequest, bytes.length);
    state.networkBytes += bytes.length;
    state.next = limit;
    state.window = count;
    for (let i = 0; i < bytes.length; i += PAGE) {
      let page;
      if (pages.size === capacity) {
        const oldest = pages.keys().next().value;
        page = pages.get(oldest);
        pages.delete(oldest);
        counters.residentBytes -= page.length;
      }
      const chunk = bytes.subarray(i, i + PAGE);
      if (!page || page.length !== chunk.length) page = new Uint8Array(chunk.length);
      page.set(chunk);
      pages.set(id(file, start + i), page);
      counters.residentBytes += page.length;
      counters.peakBytes = Math.max(counters.peakBytes, counters.residentBytes);
    }
    return pages.get(key);
  }
  function read(file, output, offset, length, position) {
    if (![file, offset, length, position].every(valid) || file >= files.length ||
        offset > output.length || length > output.length - offset)
      throw new RangeError('Invalid file read');
    const state = files[file];
    const total = Math.min(length, Math.max(0, state.size - position));
    let used = 0;
    while (used < total) {
      const next = position + used;
      const inside = next % PAGE;
      const data = getPage(file, next - inside, total - used + inside);
      const take = Math.min(data.length - inside, total - used);
      output.set(data.subarray(inside, inside + take), offset + used);
      used += take;
    }
    counters.reads++;
    counters.readBytes += used;
    state.readBytes += used;
    return used;
  }
  function stats() {
    const topReads = files.map((f, i) => [i, f.networkBytes, f.readBytes])
      .filter(([, n]) => n).sort((a, b) => b[1] - a[1]).slice(0, 6);
    return {...counters, budget: capacity * PAGE, topReads};
  }
  return {read, stats};
}
