// Keep owner files in their original Blobs. Only the ARES index needs to
// cross into the WebAssembly heap during startup.
const key = name => name.replaceAll('\\', '/').replace(/^\/VFS\//, '').replace(/^\/+/, '').toUpperCase();

export async function openArchive(blob, module) {
  if (blob.size < 16 || blob.size > 0xffffffff) throw new Error('Invalid AngelRes archive size');
  const header = new DataView(await blob.slice(0, 16).arrayBuffer());
  if (header.getUint32(0, true) !== 0x53455241) throw new Error('Magic is not ARES');
  const tableSize = 16 + header.getUint32(4, true) * 12 + header.getUint32(12, true);
  if (tableSize > blob.size || tableSize > 16 * 1024 * 1024) throw new Error('Invalid archive index size');
  const bytes = new Uint8Array(await blob.slice(0, tableSize).arrayBuffer());
  const ptr = module._malloc(bytes.length);
  if (!ptr) throw new Error('Not enough WebAssembly memory for the index');
  let result;
  try {
    module.HEAPU8.set(bytes, ptr);
    result = JSON.parse(module.UTF8ToString(module._mm1_index_archive(ptr, bytes.length, blob.size)));
  } finally {
    module._free(ptr);
  }
  if (!result.valid) throw new Error(result.error);
  const entries = new Map(result.files.map(item => [key(item.name), Object.freeze(item)]));
  return {
    format: 'AngelRes',
    files: result.files,
    has(path) { return entries.has(key(path)); },
    async read(path) {
      const file = entries.get(key(path));
      if (!file) throw new Error('Missing archive entry');
      return new Uint8Array(await blob.slice(file.offset, file.offset + file.size).arrayBuffer());
    },
  };
}
