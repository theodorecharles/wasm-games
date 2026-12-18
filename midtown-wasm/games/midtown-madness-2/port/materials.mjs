import {directory} from './vehiclemesh.mjs';
import {textureLevels} from './texture.mjs';

// PKG3 shader tables contain one full set of material records per paint.
// A zero length denotes an untextured slot. A nonzero length includes NUL.
// Two encodings occur in the supplied models. The colors and coefficients
// following each reference are not interpreted as paint or light values.
export function vehicleMaterials(bytes) {
  const table = directory(bytes).get('shaders');
  if (!table || table.byteLength < 8) throw new Error('Missing shader table');
  const tag = table.getUint32(0, true);
  const paints = tag & 127, count = table.getUint32(4, true);
  const size = tag & 128 ? 16 : 68;
  if (tag > 255 || !paints || !count || count > 4096 ||
      8 + paints * count * (1 + size) > table.byteLength) throw new Error('Invalid shader header');
  let pos = 8;
  const styles = [];
  for (let row = 0; row < paints; row++) {
    const refs = [];
    for (let col = 0; col < count; col++) {
      if (pos === table.byteLength) throw new Error('Missing shader record');
      const length = table.getUint8(pos++);
      if (pos + length + size > table.byteLength) throw new Error('Truncated shader record');
      let name = null;
      if (length) {
        const field = new Uint8Array(table.buffer, table.byteOffset + pos, length);
        name = String.fromCharCode(...field.subarray(0, -1));
        if (field[length - 1] || !/^[a-z0-9_]+$/i.test(name)) throw new Error('Invalid texture name');
      }
      refs.push(name);
      pos += length + size;
    }
    styles.push(refs);
  }
  if (pos !== table.byteLength) throw new Error('Shader table trailing data');
  return styles;
}

// Resolve only the selected body and wheel packets. Leave unnamed records
// untextured and never substitute by prefix, color or a different model.
export async function loadPaint(archive, mesh, styles, paint = 0) {
  const row = styles[paint];
  if (!Number.isInteger(paint) || !row) throw new Error('Unknown paint selection');
  const needed = new Set();
  for (const part of [mesh, ...(mesh.wheels || [])]) {
    if (!part.uvs || part.uvs.length !== part.positions.length / 3 * 2)
      throw new Error('Missing authored UV pairs');
    for (const {material} of part.groups) {
      if (material >= row.length) throw new Error('Packet exceeds shader table');
      if (row[material]) needed.add(row[material].toLowerCase());
    }
  }
  if (!needed.size || needed.size > 64) throw new Error('Invalid material count');
  const entries = new Map();
  for (const f of archive.files) {
    const match = /^texture\/([a-z0-9_]+)\.tex$/i.exec(f.name);
    if (!match) continue;
    const key = match[1].toLowerCase();
    if (!needed.has(key)) continue;
    if (entries.has(key)) throw new Error('Ambiguous paint');
    if (f.size > 4 * 1024 * 1024 || f.stored > 4 * 1024 * 1024)
      throw new Error('Oversized paint record');
    entries.set(key, f.name);
  }
  if (entries.size !== needed.size) throw new Error('Paint references missing textures');
  const pixels = new Map();
  let budget = 8 * 1024 * 1024;
  for (const [key, path] of entries) {
    const bytes = await archive.read(path);
    if (bytes.byteLength < 14) throw new Error('Missing texture header');
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const w = view.getUint16(0, true), h = view.getUint16(2, true), levels = view.getUint16(6, true);
    if (levels > 16) throw new Error('Invalid paint levels');
    for (let m = 0; m < levels; ++m)
      budget -= 4 * Math.max(1, w >> m) * Math.max(1, h >> m);
    if (budget < 0) throw new Error('Paint exceeds pixel budget');
    pixels.set(key, textureLevels(bytes));
  }
  return row.map(name => name && pixels.get(name.toLowerCase()) || null);
}
