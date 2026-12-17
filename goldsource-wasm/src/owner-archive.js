// Read selected members from the already verified PK3 Blob. A campaign only
// needs a handful of small files. Keep the maps, WADs and other files on disk.
const directories = new WeakMap();
const decoder = new TextDecoder();

async function range(file, offset, size) {
  if (offset < 0 || size < 0 || offset + size > file.size) throw new Error('Invalid PK3 range');
  return new DataView(await file.slice(offset, offset + size).arrayBuffer());
}

async function index(file) {
  // The owner packager emits ordinary single-volume ZIPs without a comment.
  const end = await range(file, file.size - 22, 22);
  if (end.getUint32(0, true) !== 0x06054b50 || end.getUint32(4, true) !== 0) {
    throw new Error('Unsupported PK3 directory');
  }
  const count = end.getUint16(10, true);
  const size = end.getUint32(12, true);
  if (size > 8 * 1024 * 1024) throw new Error('Unexpected PK3 directory size');
  const view = await range(file, end.getUint32(16, true), size);
  const entries = new Map();
  let pos = 0;
  for (let i = 0; i < count; i++) {
    if (view.getUint32(pos, true) !== 0x02014b50) throw new Error('Invalid PK3 entry');
    const length = view.getUint16(pos + 28, true);
    const name = decoder.decode(new Uint8Array(view.buffer, pos + 46, length));
    entries.set(name.toLowerCase(), {
      method: view.getUint16(pos + 10, true),
      packed: view.getUint32(pos + 20, true),
      bytes: view.getUint32(pos + 24, true),
      offset: view.getUint32(pos + 42, true)
    });
    pos += 46 + length + view.getUint16(pos + 30, true) + view.getUint16(pos + 32, true);
  }
  if (pos !== size) throw new Error('Incomplete PK3 directory');
  return entries;
}

async function extract(file, entry) {
  const { method, offset, packed, bytes } = entry;
  if (Math.max(packed, bytes) > 4 * 1024 * 1024) throw new Error('PK3 member too large');
  const header = await range(file, offset, 30);
  if (header.getUint32(0, true) !== 0x04034b50) throw new Error('Invalid PK3 header');
  const start = offset + 30 + header.getUint16(26, true) + header.getUint16(28, true);
  if (method === 0 && packed === bytes) return new Uint8Array((await range(file, start, bytes)).buffer);
  if (method !== 8 || start + packed > file.size) throw new Error('Unsupported PK3 member');
  const reader = file.slice(start, start + packed).stream()
    .pipeThrough(new DecompressionStream('deflate-raw')).getReader();
  const output = new Uint8Array(bytes);
  let cursor = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      output.set(value, cursor);
      cursor += value.length;
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  if (cursor !== bytes) throw new Error('Incomplete PK3 member');
  return output;
}

export async function openGameArchive(ownerData, game) {
  const name = `${game}/owner-${game}.pk3`;
  const file = ownerData.entries?.find(entry => entry.mountName === name)?.file;
  if (!file) return null;
  if (!directories.has(file)) directories.set(file, index(file));
  const entries = await directories.get(file);
  return {
    names: () => entries.keys(),
    has: path => entries.has(path.toLowerCase()),
    read: async path => {
      const entry = entries.get(path.toLowerCase());
      return entry ? extract(file, entry) : null;
    }
  };
}
