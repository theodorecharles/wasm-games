// OpenQ4 keeps PK4 directories near EOF. Only coalesce small archive-tail
// reads. The SDK still owns the stream, seek, file length and bulk reads.
export function installQ4ArchiveReadCache(workerFs) {
  const pageSize = 64 * 1024;
  const maxPages = 128;
  const pages = new Map();
  const files = new WeakMap();
  const read = workerFs.stream_ops.read;
  let fileCount = 0, fills = 0, hits = 0;
  workerFs.stream_ops.read = function(stream, buffer, offset, length, position) {
    const node = stream.node;
    const direct = () => read.call(this, stream, buffer, offset, length, position);
    if (!Number.isSafeInteger(length) || length <= 0 || length > 4096 ||
        !Number.isSafeInteger(position) || position < 0 || position >= node.size ||
        !Number.isSafeInteger(node.size) || node.size - position > 1024 * 1024 ||
        !Number.isSafeInteger(offset) || offset < 0 || offset + length > buffer.length ||
        !/\.pk4$/i.test(node.name) || !node.contents || node.contents.size !== node.size) {
      return direct();
    }
    // Stream objects can reopen the same immutable Blob at any position.
    const blob = node.contents;
    if (!files.has(blob)) files.set(blob, ++fileCount);
    const file = files.get(blob);
    const pageFor = start => {
      const key = file + ':' + start;
      let page = pages.get(key);
      if (page) {
        hits++;
        pages.delete(key);
      } else {
        if (pages.size >= maxPages) {
          const first = pages.keys().next().value;
          page = pages.get(first);
          pages.delete(first);
        } else {
          page = new Uint8Array(pageSize);
        }
        const bytes = Math.min(pageSize, node.size - start);
        // Do not publish a failed/short fill or any previous contents.
        const n = read.call(this, stream, page, 0, bytes, start);
        if (n !== bytes) return null;
        fills++;
      }
      pages.set(key, page);
      return page;
    };
    const start = Math.floor(position / pageSize) * pageSize;
    const count = Math.min(length, node.size - position);
    const within = position - start;
    const first = pageFor(start);
    if (!first) return direct();
    const take = Math.min(count, pageSize - within);
    // Resolve both pages before writing, as the SDK does for one Blob read.
    const next = count > take ? pageFor(start + pageSize) : null;
    if (count > take && !next) return direct();
    buffer.set(first.subarray(within, within + take), offset);
    if (next) buffer.set(next.subarray(0, count - take), offset + take);
    return count;
  };
  return () => ({fills, hits, bytes: pages.size * pageSize});
}

export function withQ4ArchiveCache(source) {
  const anchor = "        FS.mkdir('/owner-data');";
  const start = "'use strict';";
  if (source.includes('installQ4ArchiveReadCache') || source.split(anchor).length !== 2 ||
      !source.startsWith(start) || source.split('FS.mount(WORKERFS,').length !== 3) {
    throw new Error('Unexpected Quake 4 worker');
  }
  return source.replace(start, start + '\n\n' + installQ4ArchiveReadCache.toString())
    .replace(anchor, '        installQ4ArchiveReadCache(WORKERFS);\n' + anchor);
}
