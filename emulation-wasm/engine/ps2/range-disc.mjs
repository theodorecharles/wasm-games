// One validated deployment entry, read in short bounded ranges. The VM keeps
// its own block cache. Never turn the whole ISO into a Blob or a MEMFS file.
const MAX_READ = 256 * 1024;
const MAX_DISC = 16 * 1024 ** 3;

export async function openPs2Disc(client, validate, request = fetch) {
  const library = await client.media.status();
  const selection = client.media.selection(library);
  const id = selection.id;
  if (client.variant !== 'ps2' || !/^[0-9a-f]{32}$/.test(id) ||
      !library.entries.some(entry => entry.id === id)) {
    throw new Error(selection.error || 'Select a PlayStation 2 disc.');
  }
  const entry = await client.media.detail(id);
  const file = entry.files?.[0];
  if (entry.id !== id || entry.files?.length !== 1 || !file || file.name !== entry.primary ||
      !/^[a-z0-9._-]+$/.test(file.id) || ['.', '..'].includes(file.id) ||
      !Number.isSafeInteger(file.size) || file.size < 17 * 2048 || file.size > MAX_DISC ||
      file.size % 2048 || entry.totalSize !== file.size) {
    throw new Error('Invalid PlayStation 2 disc metadata.');
  }
  const url = `${client.baseUrl}/media/entries/${id}/files/${file.id}?variant=ps2`;
  let closed = false;
  let active;
  let reads = 0;
  let received = 0;

  async function read(start, count) {
    if (closed) throw new Error('The disc is no longer mounted.');
    if (active) throw new Error('A disc read is already pending.');
    if (!Number.isSafeInteger(start) || start < 0 || !Number.isSafeInteger(count) ||
        count <= 0 || count > MAX_READ || start + count > file.size) {
      throw new RangeError('Disc read is outside the mounted image or its per-request limit.');
    }
    const end = start + count - 1;
    const controller = active = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await request(url, {
        credentials: 'same-origin', cache: 'no-store', redirect: 'error',
        headers: { Range: `bytes=${start}-${end}` }, signal: controller.signal
      });
      if (response.status !== 206 || response.headers.get('content-range') !==
          `bytes ${start}-${end}/${file.size}` ||
          Number(response.headers.get('content-length')) !== count || !response.body) {
        throw new Error('This server did not return the requested PlayStation 2 disc range.');
      }
      const bytes = new Uint8Array(count);
      const reader = response.body.getReader();
      let offset = 0;
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (offset + value.byteLength > count) throw new Error('Disc response exceeded its range.');
          bytes.set(value, offset);
          offset += value.byteLength;
        }
      } finally {
        reader.releaseLock();
      }
      if (offset !== count) throw new Error('Truncated disc response.');
      if (closed) throw new Error('Disc was removed during a read.');
      reads++;
      received += count;
      return bytes;
    } finally {
      clearTimeout(timeout);
      controller.abort();
      active = undefined;
    }
  }

  const result = await validate({ files: [{ name: file.name, size: file.size, read }], policy: {system: 'ps2'} });
  if (!result?.accepted || result.primary !== entry.primary) {
    throw new Error(result?.error || 'Invalid PlayStation 2 disc.');
  }
  return Object.freeze({
    id, size: file.size, read,
    status: () => ({ reads, received, closed }),
    close() { closed = true; active?.abort(); }
  });
}
