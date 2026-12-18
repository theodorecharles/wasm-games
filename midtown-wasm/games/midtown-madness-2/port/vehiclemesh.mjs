// Diagnostic reader for the PKG3 layout observed in the supplied MM2CORE.AR.
// OpenMM2's src/model/package.cpp has no reader body. The record framing is
// inferred from exact FILE boundaries, redundant counts and local indices.
// src/gfx/pipecom.cpp confirms the 32-byte stride for FVF 0x112.
import {drivingEntries} from './driving.mjs';

export function vehicleMeshEntries(files) {
  const {tunes, wheels} = drivingEntries(files);
  const entries = new Map();
  for (const {name} of files) {
    const match = /^geometry\/([^/]+)\.pkg$/i.exec(name);
    if (!match) continue;
    const model = match[1].toLowerCase();
    if (!tunes.has(model) || !wheels.has(model)) continue;
    if (entries.has(model)) throw new Error('Ambiguous vehicle package');
    entries.set(model, name);
  }
  return entries;
}

function check(ok, message) {
  if (!ok) throw new Error('Vehicle mesh: ' + message);
}

export function directory(bytes) {
  check(bytes instanceof Uint8Array && bytes.length >= 4 && bytes.length <= 8 * 1024 * 1024,
    'invalid package size');
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  check(view.getUint32(0) === 0x504b4733, 'expected PKG3');
  const files = new Map();
  let pos = 4;
  while (pos < bytes.length) {
    check(pos + 9 <= bytes.length && view.getUint32(pos) === 0x46494c45, 'expected FILE');
    const count = bytes[pos + 4], start = pos + 5, end = start + count;
    check(count > 1 && end + 4 <= bytes.length && bytes[end - 1] === 0, 'invalid member name');
    const name = String.fromCharCode(...bytes.subarray(start, end - 1));
    check(/^[A-Za-z0-9_]+$/.test(name) && !files.has(name) && files.size < 1024,
      'invalid or duplicate member');
    const length = view.getUint32(end, true);
    pos = end + 4;
    check(length > 0 && length <= bytes.length - pos, 'invalid member length');
    files.set(name, new DataView(bytes.buffer, bytes.byteOffset + pos, length));
    pos += length;
  }
  return files;
}

// Select one part and LOD. The other members, including shaders and offset,
// remain opaque. No coordinate transforms, textures or material lookups.
export function decodeVehicleMesh(bytes, part = 'BODY_H') {
  return decodePart(bytes, part, /_(?:H|M|L|VL)$/);
}

// City packages use standalone level names with the same framed FVF 0x112
// packets. Keep vehicle and static name selection independent.
export function decodeStaticMesh(bytes, part = 'H') {
  return decodePart(bytes, part, /^(?:H|M|L|VL)$/, true);
}

function decodePart(bytes, part, levels, allowZeroNormal = false) {
  const files = directory(bytes);
  const parts = [...files.keys()].filter(name => levels.test(name));
  check(parts.includes(part), 'missing part');
  const view = files.get(part);
  const u32 = pos => view.getUint32(pos, true);
  const f32 = pos => view.getFloat32(pos, true);
  check(view.byteLength >= 20 && u32(16) === 0x112, 'unsupported vertex format');
  const count = u32(0), vertices = u32(4), elements = u32(8);
  check(count > 0 && count <= 4096 && count === u32(12), 'unsupported packet count');
  check(20 + 20 * count + 32 * vertices + 2 * elements === view.byteLength,
    'inconsistent record size');
  const positions = new Float32Array(vertices * 3), normals = new Float32Array(vertices * 3);
  const indices = new Uint32Array(elements);
  let uvs = new Float32Array(vertices * 2);
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  const groups = [];
  let pos = 20, vertex = 0, element = 0;
  for (let i = 0; i < count; i++) {
    check(pos + 20 <= view.byteLength && u32(pos) === 1 && u32(pos + 8) === 3,
      'unsupported packet');
    const material = u32(pos + 4), n = u32(pos + 12);
    pos += 16;
    check(n > 0 && n <= 65536 && vertex + n <= vertices && pos + 32 * n + 4 <= view.byteLength,
      'invalid vertex count');
    for (let j = 0; j < n; j++, pos += 32) {
      const k = vertex + j;
      for (let axis = 0; axis < 3; axis++) {
        const value = f32(pos + axis * 4);
        check(Number.isFinite(value), 'invalid position');
        positions[k * 3 + axis] = value;
        min[axis] = Math.min(min[axis], value);
        max[axis] = Math.max(max[axis], value);
        normals[k * 3 + axis] = f32(pos + 12 + axis * 4);
      }
      // Some static models explicitly omit normals for individual vertices.
      const length = Math.hypot(normals[k * 3], normals[k * 3 + 1], normals[k * 3 + 2]);
      check((allowZeroNormal && length === 0) || Math.abs(length - 1) < 0.001, 'invalid normal');
      const u = f32(pos + 24), v = f32(pos + 28);
      // Two supplied low-detail parts have a nonfinite UV. Reject the
      // optional attribute as a whole and retain the independent geometry.
      if (!Number.isFinite(u) || !Number.isFinite(v)) uvs = null;
      if (uvs) {
        uvs[k * 2] = u;
        uvs[k * 2 + 1] = v;
      }
    }
    const indexCount = u32(pos);
    pos += 4;
    check(indexCount > 0 && indexCount % 3 === 0 && element + indexCount <= elements &&
      pos + 2 * indexCount <= view.byteLength, 'invalid triangle count');
    groups.push({firstIndex: element, indexCount, material});
    for (let j = 0; j < indexCount; j++, pos += 2) {
      const local = view.getUint16(pos, true);
      check(local < n, 'index outside packet');
      indices[element++] = vertex + local;
    }
    vertex += n;
  }
  check(pos === view.byteLength && vertex === vertices && element === elements, 'inconsistent packet totals');
  return {part, parts, positions, normals, uvs, indices, groups, min, max};
}

// Only attach a wheel when both its matching package member and its MTX
// dimensions agree. Some six-anchor records have four supplied wheel meshes.
export function decodeVehicleAssembly(bytes, records) {
  const body = decodeVehicleMesh(bytes);
  const wheels = [];
  for (const [i, record] of records.entries()) {
    const part = 'WHL' + i + '_H';
    if (!body.parts.includes(part)) continue;
    const mesh = decodeVehicleMesh(bytes, part);
    for (const end of ['min', 'max']) {
      check(mesh[end].every((value, j) => Math.abs(value - record[end][j]) < 1e-5),
        'wheel dimensions disagree with ' + part);
    }
    const radius = (mesh.max[1] - mesh.min[1]) / 2;
    check(radius > 0 && record.anchor?.length === 3 && record.anchor.every(Number.isFinite), 'invalid wheel');
    wheels.push({...mesh, anchor: record.anchor.slice(), front: i < 2, radius});
  }
  return {...body, wheels, wheelCount: records.length};
}
