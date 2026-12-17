// Local conversion of the bundled E3 recording. All model and area mappings
// depend on this particular pair of map revisions.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { prepareDemo } from '../hl2-demo.mjs';
import { openVpk } from '../vpk-reader.mjs';

const demoHash = '270c6e98f45b43d336c8c114636195d82e6c8079ad62a0835145509e8bc10d17';
const mapHash = 'e738ed257775362ca6a7500926a8cbd93345eeaebe97e93b3422acc1812cc02f';
const tablesHash = '5817a678eb00aeb669be45ecd942cf52adc86ecbfde7e866d80a3f805cb5a6d1';
const header = 1072;
const hash = data => createHash('sha256').update(data).digest('hex');

function tableFrame(bytes) {
  // Both pinned recordings begin with one signon packet and datatables.
  const size = header + 5 + 84;
  if (bytes.length < size + 4 || bytes[header] !== 1) throw Error('Expected initial signon');
  const start = size + 4 + bytes.readUInt32LE(size);
  if (start + 9 > bytes.length || bytes[start] !== 6) throw Error('Missing data tables');
  const end = start + 9 + bytes.readUInt32LE(start + 5);
  if (end > bytes.length) throw Error('Truncated data tables');
  return { start, end, data: bytes.subarray(start + 9, end) };
}

// Demo format 2 serializes the table metadata a byte or word at a time.
// Repack just that frame in format 3. Preserve protocol 7 until the native
// converter translates its entity, audio and message encodings together.
export function normalizeCoast(bytes) {
  if (hash(bytes) !== demoHash) throw Error('Expected the bundled E3 recording');
  const { start, end, data } = tableFrame(bytes);
  const packed = Buffer.alloc(data.length);
  let readAt = 0, bit = 0;
  const read = (size = 4) => {
    const value = data.readUIntLE(readAt, size);
    readAt += size;
    return value;
  };
  function write(value, width) {
    if (value >= 2 ** width || bit + width > 8 * packed.length) throw Error('Invalid table field');
    for (let i = 0; i < width; i++, bit++) packed[bit >> 3] |= ((value >>> i) & 1) << (bit & 7);
  }
  function name() {
    const stop = data.indexOf(0, readAt);
    if (stop < readAt || stop - readAt > 210) throw Error('Invalid table name');
    const label = data.toString('ascii', readAt, stop);
    while (readAt <= stop) write(read(1), 8);
    return label;
  }
  const tables = new Set();
  while (read(1)) {
    write(1, 1);
    write(read(1), 1);
    tables.add(name());
    const fields = read();
    write(fields, 9);
    for (let j = 0; j < fields; ++j) {
      const kind = read();
      if (kind > 5) throw Error('Unrecognized E3 field type');
      write(kind, 5);
      name();
      const flags = read();
      write(flags, 13);
      if (kind === 5 || (flags & 64)) name(); // nested or excluded table
      else if (kind === 4) write(read(), 10); // array size
      else {
        write(read(), 32);
        write(read(), 32);
        write(read(), 6);
      }
    }
  }
  write(0, 1);
  const classes = read(2);
  write(classes, 16);
  for (let i = 0; i < classes; ++i) {
    if (read(2) !== i) throw Error('Unexpected E3 class ID');
    write(i, 16);
    name();
    if (!tables.has(name())) throw Error('Unknown E3 class table');
  }
  if (readAt !== data.length || classes !== 183 || tables.size !== 220) throw Error('Unexpected E3 table count');
  const frame = packed.subarray(0, Math.ceil(bit / 8));
  const out = Buffer.concat([bytes.subarray(0, start + 9), frame, bytes.subarray(end)]);
  out.writeUInt32LE(3, 8);
  out.writeUInt32LE(out.readUInt32LE(1068) + frame.length - data.length, 1068);
  out.writeUInt32LE(frame.length, start + 5);
  return out;
}

// Copy only the verified schema. No player name, address, commands, messages
// or recorded play from the reference enters the converter.
export function coastReference(bytes) {
  const demo = prepareDemo(bytes);
  if (demo.variant !== 'lostcoast' || demo.protocol !== 25) throw Error('Record a short local Lost Coast demo');
  const { data } = tableFrame(bytes);
  if (hash(data) !== tablesHash) throw Error('Expected the current Lost Coast build with the fisherman scene');
  const out = Buffer.alloc(header + 9 + data.length + 5);
  bytes.copy(out, 0, 0, 16);
  out.write('d2_lostcoast', 536);
  out.write('lostcoast', 796);
  out[header] = 6;
  out.writeUInt32LE(data.length, header + 5);
  data.copy(out, header + 9);
  out[out.length - 5] = 7;
  return out;
}

function extract(folder, capture, output) {
  if (hash(fs.readFileSync(path.join(folder, 'maps/d2_lostcoast.bsp'))) !== mapHash)
    throw Error('Unexpected Lost Coast BSP revision');
  if (fs.statSync(capture).size > 32 << 20) throw Error('Record a shorter local reference');
  const ref = coastReference(fs.readFileSync(capture));
  const vpk = openVpk(path.join(folder, 'lostcoast_pak_dir.vpk'));
  try {
    const entry = vpk.entries.find(e => e.path === 'e3_lc_2005_smooth.dem');
    if (!entry) throw Error('Missing E3 recording');
    const normalized = normalizeCoast(vpk.read(entry));
    const options = { flag: 'wx', mode: 0o600 };
    fs.writeFileSync(path.join(output, 'source.dem'), normalized, options);
    fs.writeFileSync(path.join(output, 'tables.dem'), ref, options);
  } finally { vpk.close(); }
}

export function verifyCoast(bytes) {
  const demo = prepareDemo(bytes);
  if (demo.variant !== 'lostcoast' || demo.protocol !== 24 || demo.ticks !== 38993 ||
      demo.packets !== 24950 || demo.playerCamera || demo.skipped !== 0)
    throw Error('Unexpected Lost Coast replay timeline');
  return { map: demo.map, ticks: demo.ticks, packets: demo.packets, sha256: hash(bytes) };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , mode, ...args] = process.argv;
  if (mode === 'extract' && args.length === 3) extract(...args);
  else if (mode === 'verify' && args.length === 1) console.log(verifyCoast(fs.readFileSync(args[0])));
  else throw Error('Use import.py --lostcoast');
}
