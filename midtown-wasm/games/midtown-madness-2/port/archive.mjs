// Standalone browser-side reader for owner-selected MM2 archives.
// Format reference: pinned OpenMM2 src/zipfile/zipfile.cpp and zipfile.h.
// The original loader, Windows process and game executable are not involved.
const maxIndexBytes = 64 * 1024 * 1024;
const maxFileBytes = 128 * 1024 * 1024;
const legacy = new TextDecoder('windows-1252');
const utf8 = new TextDecoder('utf-8', { fatal: true });
const key = path => path.replaceAll('\\', '/').replace(/[A-Z]/g, c => c.toLowerCase());

function check(condition, message) {
  if (!condition) throw new Error(message);
}

async function view(blob, offset, length) {
  check(offset >= 0 && offset + length <= blob.size, 'Archive range is outside the file');
  return new DataView(await blob.slice(offset, offset + length).arrayBuffer());
}

const u16 = (v, offset) => v.getUint16(offset, true);
const u32 = (v, offset) => v.getUint32(offset, true);

const crcTable = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let i = 0; i < 8; ++i) n = (n >>> 1) ^ (n & 1 ? 0xedb88320 : 0);
  return n;
});

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = (crc >>> 8) ^ crcTable[(crc ^ byte) & 0xff];
  return ~crc >>> 0;
}

async function daveIndex(blob, header, add) {
  const count = u32(header, 4);
  const namesStart = 2048 + u32(header, 8);
  const namesSize = u32(header, 12);
  check(count > 0 && count <= 1000000 && count * 16 + namesSize <= maxIndexBytes, 'Invalid DAVE index size');
  check(namesStart >= 2048 + count * 16, 'DAVE names overlap entry table');
  const table = await view(blob, 2048, count * 16);
  const names = new Uint8Array((await view(blob, namesStart, namesSize)).buffer);
  for (let i = 0; i < table.byteLength; i += 16) {
    const start = u32(table, i);
    const end = names.subarray(start, start + 4096).indexOf(0);
    check(end > 0, 'Invalid or unterminated DAVE name');
    const name = legacy.decode(names.subarray(start, start + end));
    const offset = u32(table, i + 4);
    const size = u32(table, i + 8);
    const stored = u32(table, i + 12);
    check(!stored || offset >= namesStart + namesSize, 'DAVE payload overlaps index');
    check(offset + stored <= blob.size, 'DAVE payload is outside the file');
    // Retail archives include empty directory markers in the same table.
    if (!stored && !size && key(name).endsWith('/')) continue;
    add({ name, offset, size, stored, compressed: stored !== size });
  }
}

async function zipIndex(blob, add) {
  const length = Math.min(blob.size, 22 + 65535);
  const tail = await view(blob, blob.size - length, length);
  let end = length - 22;
  while (end >= 0 && (u32(tail, end) !== 0x06054b50 || end + 22 + u16(tail, end + 20) !== length)) --end;
  check(end >= 0, 'Expected a DAVE or ZIP archive');
  const count = u16(tail, end + 10);
  check(!u32(tail, end + 4) && count === u16(tail, end + 8), 'Split ZIP archives are unsupported');
  const bytes = u32(tail, end + 12);
  const directory = u32(tail, end + 16);
  check(count > 0 && count !== 65535 && bytes <= maxIndexBytes &&
    directory + bytes <= blob.size - length + end, 'Invalid or unsupported ZIP directory');
  const table = await view(blob, directory, bytes);
  let p = 0;
  for (let i = 0; i < count; ++i) {
    check(p + 46 <= bytes && u32(table, p) === 0x02014b50, 'Invalid ZIP entry header');
    const flags = u16(table, p + 8);
    const method = u16(table, p + 10);
    const stored = u32(table, p + 20);
    const size = u32(table, p + 24);
    const nameSize = u16(table, p + 28);
    const local = u32(table, p + 42);
    const next = p + 46 + nameSize + u16(table, p + 30) + u16(table, p + 32);
    check(next <= bytes && nameSize > 0 && nameSize <= 4096 && !u16(table, p + 34), 'Invalid ZIP entry length or disk');
    check(!(flags & 1), 'Encrypted ZIP entries are unsupported');
    check(method === 8 || (method === 0 && size === stored), 'Unsupported ZIP compression or size');
    check(local + 30 + nameSize + stored <= directory, 'ZIP payload is outside the archive data');
    const decoder = flags & 0x800 ? utf8 : legacy;
    const name = decoder.decode(new Uint8Array(table.buffer, p + 46, nameSize));
    if (!name.endsWith('/')) {
      add({ name, local, size, stored, compressed: method === 8, directory, flags, nameSize, crc: u32(table, p + 16) });
    }
    p = next;
  }
  check(p === bytes, 'ZIP entry count does not match directory');
}

async function payloadOffset(blob, entry) {
  if (entry.offset !== undefined) return entry.offset;
  const header = await view(blob, entry.local, 30 + entry.nameSize);
  const decoder = entry.flags & 0x800 ? utf8 : legacy;
  check(u32(header, 0) === 0x04034b50 && u16(header, 6) === entry.flags &&
    u16(header, 8) === (entry.compressed ? 8 : 0) && u16(header, 26) === entry.nameSize &&
    decoder.decode(new Uint8Array(header.buffer, 30)) === entry.name, 'ZIP local header mismatch');
  // The local extra field can differ from the central directory's extra field.
  const offset = entry.local + 30 + entry.nameSize + u16(header, 28);
  check(offset + entry.stored <= entry.directory, 'ZIP payload overlaps the directory');
  return offset;
}

export async function openArchive(blob) {
  const header = await view(blob, 0, 16);
  const entries = new Map();
  const format = u32(header, 0) === 0x45564144 ? 'DAVE' : 'ZIP';
  function add(entry) {
    const path = key(entry.name);
    check(!path.includes('\0') && !path.split('/').some(part => !part || part === '.' || part === '..'),
      'Invalid archive path');
    check(!entries.has(path), 'Duplicate archive path');
    entries.set(path, entry);
  }
  if (format === 'DAVE') await daveIndex(blob, header, add);
  else await zipIndex(blob, add);
  check(entries.size > 0, 'Archive has no files');
  return {
    format,
    files: Array.from(entries.values(), ({ name, size, stored }) => ({ name, size, stored })),
    async read(path) {
      const entry = entries.get(key(path));
      check(entry, 'Missing archive entry');
      check(entry.size <= maxFileBytes && entry.stored <= maxFileBytes, 'Entry exceeds the memory limit');
      const offset = await payloadOffset(blob, entry);
      const file = blob.slice(offset, offset + entry.stored);
      let bytes;
      if (entry.compressed) {
        const stream = file.stream().pipeThrough(new DecompressionStream('deflate-raw'));
        bytes = new Uint8Array(entry.size);
        let written = 0;
        for await (const chunk of stream) {
          check(chunk.length <= bytes.length - written, 'Expanded entry exceeds declared size');
          bytes.set(chunk, written);
          written += chunk.length;
        }
        check(written === entry.size, 'Expanded entry shorter than declared size');
      } else {
        bytes = new Uint8Array(await file.arrayBuffer());
      }
      if (entry.crc !== undefined) check(crc32(bytes) === entry.crc, 'ZIP checksum mismatch');
      return bytes;
    }
  };
}
