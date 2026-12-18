// FCD records are packed, so they cannot be read as aligned structs.
// Flags and part names follow mmcity/inst.h and mmCullCity::LoadFacades.
const decoder = new TextDecoder('windows-1252');

export function decodeFacades(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.length < 4) throw new Error('Missing facade count');
  const count = view.getUint32(0, true);
  const records = [];
  let start = 4;
  for (let i = 0; i < count; ++i) {
    if (start + 44 >= bytes.length) throw new Error('Truncated facade record');
    const cell = view.getUint16(start, true), flags = view.getUint16(start + 2, true);
    const values = Array.from({ length: 10 }, (_, j) => view.getFloat32(start + 4 + j * 4, true));
    const end = bytes.indexOf(0, start + 44);
    if (end <= start + 44 || end > start + 76) throw new Error('Invalid facade name');
    const name = decoder.decode(bytes.subarray(start + 44, end)).toUpperCase();
    const [x, y, z, x1, y1, z1, x2, y2, z2, width] = values;
    const dx = x1 - x, dy = y1 - y, dz = z1 - z;
    const length = Math.hypot(dx, dy, dz);
    const shear = Boolean(flags & 2), building = !shear && Boolean(flags & 4);
    if (!(flags & 1) || !values.every(Number.isFinite) || !length || (!building && !width)) {
      throw new Error('Invalid facade transform');
    }
    const origin = [x, building || shear ? y : Math.min(y, y1), z];
    const right = building ? [dx, dy, dz] : [dx / width, dy / width, dz / width];
    const back = building ? [x2 - x, y2 - y, z2 - z] : [-dz / length, 0, dx / length];
    records.push({ name, cell, flags, origin, right, back, shear, building, parameters: [x2, y2, z2] });
    start = end + 1;
  }
  if (start !== bytes.length) throw new Error('Unexpected facade data');
  return records;
}

export function positionMesh(mesh, { origin, right, back }) {
  const positions = new Float32Array(mesh.positions.length);
  for (let i = 0; i < positions.length; i += 3) {
    const x = mesh.positions[i], y = mesh.positions[i + 1], z = mesh.positions[i + 2];
    for (let axis = 0; axis < 3; ++axis) {
      positions[i + axis] = origin[axis] + x * right[axis] + z * back[axis] + (axis === 1 ? y : 0);
      if (!Number.isFinite(positions[i + axis])) throw new Error('Invalid transformed position');
    }
  }
  return { ...mesh, positions };
}

export function facadeParts(record, archive) {
  const root = 'BMS/' + record.name + '/';
  // Use the best available static mesh. Some models ship with only L/VL.
  const part = name => {
    for (const level of ['H', 'M', 'L', 'VL', '']) {
      const path = root + [name, level].filter(Boolean).join('_') + '.BMS';
      if (archive.has(path)) return path;
    }
  };
  if (record.shear) return [part('') ?? part('FACADE') ?? part('BLDG')].filter(Boolean);
  const parts = [part('FACADE') ?? part('BLDG'), part('GRND')];
  if (record.building) {
    if (record.flags & 0x200) parts.push(part('UPPER'));
  } else {
    if (record.flags & 8) parts.push(part('LEFT'));
    if (record.flags & 16) parts.push(part('RIGHT'));
    if (record.flags & 32) parts.push(part('TOP'));
    if (record.flags & 0x400) parts.push(part('BACK'));
  }
  return parts.filter(Boolean);
}
