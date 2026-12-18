import { deflateRawSync } from 'node:zlib';

export function syntheticVehicle(parts = ['BODY_H'], groups = 2) {
  const data = [], put = v => data.push(v & 255, v >> 8 & 255, v >> 16 & 255, v >>> 24);
  const ascii = text => data.push(...new TextEncoder().encode(text));
  const f = new DataView(new ArrayBuffer(4));
  const float = x => { f.setFloat32(0, x); put(f.getInt32(0)); };
  ascii('PKG3');
  for (const part of parts) {
    ascii('FILE');
    data.push(part.length + 1);
    ascii(part);
    data.push(0);
    put(20 + groups * 122);
    [groups, groups * 3, groups * 3, groups, 0x112].forEach(put);
    for (let i = 0; i < groups; i++) {
      [1, i + 2, 3, 3].forEach(put);
      for (const [x, y] of [[0, 0], [1, 0], [0, 1]])
        [x, y, i, 0, 0, 1, x, y].forEach(float);
      put(3);
      data.push(0, 0, 1, 0, 2, 0);
    }
  }
  return Uint8Array.from(data);
}

// An L-shaped room and a second room in the cutout with a shared edge.
export function sample({ vertex = 0, neighbor = 2, coordinate = 0, textureEnd = 0, attributes = [321] } = {}) {
  const b = Buffer.alloc(300 + attributes.length * 2);
  let p = 0;
  const u32 = n => { p = b.writeUInt32LE(n, p); };
  const u16 = n => { p = b.writeUInt16LE(n, p); };
  const f32 = n => { p = b.writeFloatLE(n, p); };
  u32(0x30445350);
  u32(2);
  u32(7);
  for (const [x, z] of [[coordinate, 0], [2, 0], [2, 1], [1, 1], [1, 2], [0, 2], [2, 2]]) {
    f32(x); f32(0); f32(z);
  }
  u32(0);
  u32(3);
  b[p++] = 0;
  b[p++] = 3;
  b[p++] = 65;
  b[p++] = 66;
  b[p++] = textureEnd;
  u32(3);
  u32(1);
  u32(6); u32(attributes.length);
  [vertex, 0, 1, 0, 2, neighbor, 3, neighbor, 4, 0, 5, 0, ...attributes].forEach(u16);
  u32(4); u32(0);
  [3, 1, 2, 0, 6, 0, 4, 1].forEach(u16);
  for (const value of [0, 4, 8, 0, 0, 0]) b[p++] = value;
  [0, 0, 0, 2, 0, 2, 1, 0, 1, 2].forEach(f32);
  u32(0);
  return b.subarray(0, p);
}

export function createDave(name, data, compressed = false) {
  const bytes = compressed ? deflateRawSync(data) : data;
  const names = 2048 + 16;
  const file = Buffer.alloc(4096 + bytes.length);
  file.write('DAVE');
  file.writeUInt32LE(1, 4);
  file.writeUInt32LE(names - 2048, 8);
  file.writeUInt32LE(name.length + 1, 12);
  file.writeUInt32LE(4096, 2052);
  file.writeUInt32LE(data.length, 2056);
  file.writeUInt32LE(bytes.length, 2060);
  name.copy(file, names);
  bytes.copy(file, 4096);
  return file;
}

export function bundleDave(files) {
  const entries = Object.entries(files);
  const names = Buffer.from(entries.map(([name]) => name + '\0').join(''));
  const header = Buffer.alloc(2048 + 16 * entries.length);
  header.write('DAVE');
  header.writeUInt32LE(entries.length, 4);
  header.writeUInt32LE(entries.length * 16, 8);
  header.writeUInt32LE(names.length, 12);
  let offset = header.length + names.length, start = 0;
  for (const [i, [name, bytes]] of entries.entries()) {
    const p = 2048 + i * 16;
    [start, offset, bytes.length, bytes.length].forEach((n, j) => header.writeUInt32LE(n, p + 4 * j));
    start += Buffer.byteLength(name) + 1;
    offset += bytes.length;
  }
  return new Blob([header, names, ...Object.values(files)]);
}
