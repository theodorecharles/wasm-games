// Portable readers for the formats in Open1560 agiworld/meshload.cpp,
// agiworld/meshrend.cpp and mmcity/renderweb.cpp. All data stays in memory.
const decoder = new TextDecoder('windows-1252');

function check(ok, message) {
  if (!ok) throw new Error(message);
}

export function decodeMesh(bytes) {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u32 = i => v.getUint32(i, true);
  const u16 = i => v.getUint16(i, true);
  const f32 = i => v.getFloat32(i, true);
  check(bytes.length >= 52 && u32(0) === 0x4d534833, 'Expected an MSH3 mesh');
  const vertices = u32(16), adjuncts = u32(20), surfaces = u32(24);
  const textureCount = bytes[44], flags = bytes[45];
  check(u32(28) === surfaces * 4, 'Invalid mesh surface count');
  const pointStart = 52 + textureCount * 48;
  const normalStart = pointStart + vertices * 12 + (vertices >= 16 ? 96 : 0);
  const uvStart = normalStart + (flags & 2 ? adjuncts : 0);
  const colorStart = uvStart + (flags & 1 ? adjuncts * 8 : 0);
  const pointIndex = colorStart + (flags & 4 ? adjuncts * 4 : 0);
  const textureIndex = pointIndex + adjuncts * 2 + (flags & 16 ? surfaces * 16 : 0);
  const faceStart = textureIndex + surfaces;
  check(faceStart + surfaces * 8 === bytes.length, 'Inconsistent mesh section sizes');

  // The engine allows one position to have several UVs or colors. Expand
  // one vertex per adjunct to retain seams in a single-index draw buffer.
  const positions = new Float32Array(adjuncts * 3);
  const uv = flags & 1 ? new Float32Array(adjuncts * 2) : null;
  const colors = flags & 4 ? new Uint32Array(adjuncts) : null;
  const normals = flags & 2 ? bytes.slice(normalStart, uvStart) : null;
  const textures = [null];
  for (let i = 0; i < textureCount; ++i) {
    const start = 52 + i * 48;
    const name = decoder.decode(bytes.subarray(start, start + 32)).split('\0', 1)[0];
    textures.push({ name, flags: bytes[start + 32], color: u32(start + 44) });
  }
  for (let i = 0; i < adjuncts; ++i) {
    const pos = u16(pointIndex + i * 2);
    check(pos < vertices, 'Mesh vertex index out of range');
    for (let axis = 0; axis < 3; ++axis) {
      const value = f32(pointStart + pos * 12 + axis * 4);
      check(Number.isFinite(value), 'Invalid vertex coordinate');
      positions[i * 3 + axis] = value;
    }
    if (uv) {
      uv[i * 2] = f32(uvStart + i * 8);
      uv[i * 2 + 1] = f32(uvStart + i * 8 + 4);
      check(Number.isFinite(uv[i * 2]) && Number.isFinite(uv[i * 2 + 1]), 'Invalid texture coordinate');
    }
    if (colors) colors[i] = u32(colorStart + i * 4);
  }
  const indices = new Uint16Array(surfaces * 6);
  const materials = new Uint8Array(surfaces * 2);
  let triangles = 0;
  function triangle(a, b, c, texture) {
    indices[triangles * 3] = a;
    indices[triangles * 3 + 1] = b;
    indices[triangles * 3 + 2] = c;
    materials[triangles++] = texture;
  }
  for (let i = 0; i < surfaces; ++i) {
    const face = faceStart + i * 8;
    const a = u16(face), b = u16(face + 2), c = u16(face + 4), d = u16(face + 6);
    const texture = bytes[textureIndex + i];
    check(Math.max(a, b, c, d) < adjuncts, 'Mesh adjunct index out of range');
    check(texture <= textureCount, 'Mesh texture index out of range');
    if (d) {
      triangle(b, c, d, texture);
      triangle(b, d, a, texture);
    } else {
      triangle(a, b, c, texture);
    }
  }
  return { positions, uv, colors, normals, textures, flags,
    indices: indices.subarray(0, triangles * 3), materials: materials.subarray(0, triangles) };
}

export async function loadChicago(core, companion = null) {
  const rows = decoder.decode(await core.read('city/chicago.cells')).trim().split(/\r?\n/);
  const count = Number(rows.shift());
  const max = Number(rows.shift());
  check(rows.length === count && Number.isInteger(max) && max > 0, 'Invalid Chicago cell header');
  const cells = new Map();
  for (const row of rows) {
    const fields = row.trim().split(/[,\s]+/).map(Number);
    const [id, cullFlags, roomFlags = 0, tagCount = 0, ...tags] = fields;
    check(fields.length >= 2 && fields.every(Number.isInteger) && id >= 1 && id <= max &&
      !cells.has(id) && tagCount < 100 && tagCount === tags.length, 'Invalid Chicago cell record');
    cells.set(id, { id, cullFlags, roomFlags, tags, meshes: [], portals: [] });
  }
  for (const file of core.files) {
    const match = /^BMS\/CHICAGO(CITY|LM)\/CULL(\d+)_([A-Z0-9]+)\.BMS$/i.exec(file.name);
    if (match && cells.has(Number(match[2]))) {
      cells.get(Number(match[2])).meshes.push({
        name: file.name, group: match[1], variant: match[3],
        load: async () => decodeMesh(await core.read(file.name)),
      });
    }
  }
  const path = 'city/chicago.ptl';
  const archive = companion?.has(path) ? companion : core;
  const data = await archive.read(path);
  const v = new DataView(data.buffer, data.byteOffset, data.byteLength);
  check(v.byteLength >= 8 && v.getInt32(0, true) === 0, 'Invalid portal header');
  const records = v.getUint32(4, true);
  const portals = [];
  let skipped = 0;
  let offset = 8;
  const point = start => {
    const xyz = [0, 4, 8].map(delta => v.getFloat32(start + delta, true));
    check(xyz.every(Number.isFinite), 'Invalid portal position');
    return xyz;
  };
  for (let i = 0; i < records; ++i) {
    const start = offset;
    const edges = data[start + 1];
    check(edges === 2 || edges === 3, 'Invalid portal edge count');
    offset += 12 + edges * 12;
    check(offset <= v.byteLength, 'Truncated portal geometry');
    const cell1 = v.getInt16(start + 4, true), cell2 = v.getInt16(start + 6, true);
    const height = v.getFloat32(start + 8, true);
    check(Number.isFinite(height), 'Invalid portal height');
    // The original disc PTL references some absent open areas. As in
    // LoadPortals, skip those edges and expose the count to the caller.
    if (!cells.has(cell1) || !cells.has(cell2)) { ++skipped; continue; }
    const low = point(start + 12), high = point(start + 24);
    const raised = ([x, y, z]) => [x, y + height, z];
    const polygon = [raised(low), raised(high), high];
    if (edges === 3) polygon.push(point(start + 36));
    polygon.push(low);
    const portal = { cell1, cell2, flags: data[start], polygon };
    cells.get(cell1).portals.push(portal);
    cells.get(cell2).portals.push(portal);
    portals.push(portal);
  }
  check(offset === v.byteLength, 'Unexpected portal data');
  return { cells, portals, skipped };
}
