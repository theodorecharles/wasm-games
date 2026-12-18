// Decode the PSD0 v2 instruction stream independently of the Windows process.
// OpenMM2's src/city/psdl.h describes indexed polygons, heights and materials,
// but the implementation is absent. The layouts below cover the five local maps.
const names = ['road', 'sidewalk', 'strip', 'sliver', 'crosswalk', 'intersection',
  'fan', 'boundary', 'divided', 'tunnel', 'texture', 'facade', 'roof'];

export function* instructions(city, room) {
  const words = room.attributes;
  let cursor = 0, ended = false, texture = 0;
  while (cursor < words.length) {
    const offset = cursor;
    function check(ok, what) {
      if (!ok) throw new Error('PSDL room ' + room.id + ', word ' + offset + ' · ' + what);
    }
    const header = words[cursor++];
    const opcode = header >> 3 & 15, kind = names[opcode], last = !!(header & 128);
    check(header <= 255 && kind, 'unknown instruction');
    // Some intersections end with extra material selectors. They do not add
    // geometry and are still part of the room's declared word count.
    check(!ended || kind === 'texture', 'geometry after final primitive');
    let count = header & 7;
    if (kind === 'texture') {
      check(!last && words[cursor] <= 255, 'invalid texture selector');
      texture = count * 256 + words[cursor++];
      check(texture < city.textures.length, 'invalid texture slot');
      yield {kind, offset, texture, trailing: ended};
      continue;
    }
    if (!count) {
      check(cursor < words.length, 'missing extended count');
      count = words[cursor++];
    }
    let prefix = 0, length = 0;
    switch (kind) {
      case 'road':
      case 'divided':
      case 'strip':
      case 'sidewalk':
        check(count >= 2, 'invalid strip row count');
        prefix = kind === 'divided' ? 2 : 0;
        length = count * (kind === 'road' ? 4 : kind === 'divided' ? 6 : 2);
        break;
      case 'intersection':
      case 'fan':
        check(count >= 1, 'empty fan');
        length = count + 2;
        break;
      case 'crosswalk':
        check(count === 4, 'invalid crosswalk size');
        length = 4;
        break;
      case 'facade':
      case 'boundary':
      case 'sliver':
        check(count === (kind === 'facade' ? 6 : 4), 'invalid wall size');
        prefix = count - 2;
        length = 2;
        break;
      case 'tunnel':
        check(count >= 3, 'invalid tunnel record');
        prefix = count;
        break;
      case 'roof':
        check(count >= 2, 'invalid roof size');
        prefix = 1;
        length = count + 1;
        break;
    }
    check(cursor + prefix + length <= words.length, 'truncated ' + kind);
    const parameters = words.subarray(cursor, cursor + prefix);
    cursor += prefix;
    if (kind === 'facade' || kind === 'sliver' || kind === 'roof') {
      check(parameters[0] < city.heights.length, 'invalid first height');
    }
    if (kind === 'facade' || kind === 'boundary') {
      check(parameters[1] < city.heights.length, 'invalid second height');
    }
    const indices = words.subarray(cursor, cursor + length);
    cursor += length;
    for (const index of indices) check(index < (city.psdlVertexCount ?? city.vertices.length / 3), 'invalid vertex index');
    yield {kind, offset, count, last, texture, parameters, indices};
    ended = last;
  }
  if (words.length && !ended) throw new Error('PSDL room ' + room.id + ' has no final primitive');
}

// Some two-row sidewalk records start with 0,0 or 1,1. Treat this as an
// unresolved marker only when the last pair is local and the repeated
// anchor falls more than half a room diagonal beyond the perimeter box.
// Using that remote vertex as a corner creates a triangle across unrelated
// streets. Keep the raw instruction, including legitimate local 0/1 IDs.
function remoteSidewalkAnchor(vertices, room, op) {
  if (op.count !== 2) return false;
  const [a, b, c, d] = op.indices;
  if (a !== b || a > 1 || c === d) return false;
  const {minX, maxX, minZ, maxZ} = room;
  const diagonal = Math.hypot(maxX - minX, maxZ - minZ);
  if (!(diagonal > 0 && Number.isFinite(diagonal))) return false;
  function outside(i) {
    const x = vertices[i * 3], z = vertices[i * 3 + 2];
    return Math.hypot(Math.max(minX - x, 0, x - maxX), Math.max(minZ - z, 0, z - maxZ));
  }
  return outside(a) > diagonal / 2 && outside(c) === 0 && outside(d) === 0;
}

// Build just the surfaces that carry explicit XYZ vertices. Wall elevations,
// tunnel decoration and roof planes are separate from the driving surface.
export function buildSurfaces(city, {legacySidewalks = false} = {}) {
  const vertices = city.vertices;
  const triangles = [], groups = [];
  const counts = Object.fromEntries(names.map(name => [name, 0]));
  let words = 0, empty = 0, trailing = 0, degenerate = 0, remoteSidewalks = 0;
  const instances = new Map();
  for (const face of [...city.instanceTriangles ?? [], ...city.roofTriangles ?? []]) {
    if (!city.rooms[face.room] || ![face.a, face.b, face.c].every(i =>
      Number.isInteger(i) && i >= 0 && i < vertices.length / 3)) throw new Error('Invalid instance triangle');
    if (!instances.has(face.room)) instances.set(face.room, []);
    instances.get(face.room).push(face);
  }
  for (const room of city.rooms.slice(1)) {
    if (!room.attributes.length) ++empty;
    words += room.attributes.length;
    const group = {first: triangles.length, minX: Infinity, minZ: Infinity, maxX: -Infinity, maxZ: -Infinity};
    function append(face) {
      const {a, b, c} = face;
      const ax = vertices[a * 3], az = vertices[a * 3 + 2];
      const bx = vertices[b * 3], bz = vertices[b * 3 + 2];
      const cx = vertices[c * 3], cz = vertices[c * 3 + 2];
      const area = (bx - ax) * (cz - az) - (bz - az) * (cx - ax);
      // Repeated vertices and vertical curb faces have no XZ footprint.
      if (!area) { ++degenerate; return; }
      if (triangles.length >= 1000000) throw new Error('PSDL surface budget exceeded');
      group.minX = Math.min(group.minX, ax, bx, cx);
      group.minZ = Math.min(group.minZ, az, bz, cz);
      group.maxX = Math.max(group.maxX, ax, bx, cx);
      group.maxZ = Math.max(group.maxZ, az, bz, cz);
      triangles.push({...face, area});
    }
    for (const face of instances.get(room.id) ?? []) append(face);
    for (const op of instructions(city, room)) {
      ++counts[op.kind];
      if (op.trailing) ++trailing;
      const {kind, indices, count, texture} = op;
      function tri(i, j, k, surface) {
        append({a: indices[i], b: indices[j], c: indices[k], room: room.id, surface, texture, offset: op.offset});
      }
      function strip(width, column, surface) {
        for (let row = 0; row < count - 1; ++row) {
          const start = row * width + column, next = start + width;
          tri(start, next, start + 1, surface);
          tri(next, next + 1, start + 1, surface);
        }
      }
      switch (kind) {
        case 'road':
          strip(4, 0, 'sidewalk');
          strip(4, 1, 'road');
          strip(4, 2, 'sidewalk');
          break;
        case 'divided':
          strip(6, 0, 'sidewalk');
          strip(6, 1, 'road');
          // The median between columns 2 and 3 has its own encoded profile.
          strip(6, 3, 'road');
          strip(6, 4, 'sidewalk');
          break;
        case 'sidewalk':
          if (!legacySidewalks && remoteSidewalkAnchor(vertices, room, op)) {
            ++remoteSidewalks;
            break;
          }
          strip(2, 0, kind);
          break;
        case 'strip':
          strip(2, 0, 'road');
          break;
        case 'crosswalk':
          tri(0, 2, 1, kind);
          tri(2, 3, 1, kind);
          break;
        case 'fan':
        case 'intersection':
          for (let i = 1; i < indices.length - 1; ++i) tri(0, i, i + 1, kind === 'fan' ? 'ground' : kind);
          break;
      }
    }
    group.end = triangles.length;
    if (group.end > group.first) groups.push(group);
  }

  // A vertical segment can lie in multiple stacked rooms. Use the actual
  // triangle bounds, since a curb or a ramp can extend past its room perimeter.
  function below(x, z, ceiling = Infinity, roadsOnly = false, candidates = groups) {
    if (!Number.isFinite(x) || !Number.isFinite(z) || !(Number.isFinite(ceiling) || ceiling === Infinity)) return null;
    let best = null;
    for (const group of candidates) {
      if (x < group.minX || x > group.maxX || z < group.minZ || z > group.maxZ) continue;
      for (let index = group.first; index < group.end; ++index) {
        const face = triangles[index];
        if (roadsOnly && (face.surface === 'ground' || face.surface === 'sidewalk' || face.surface === 'roof')) continue;
        const a = face.a * 3, b = face.b * 3, c = face.c * 3;
        const dx = x - vertices[a], dz = z - vertices[a + 2];
        const bx = vertices[b] - vertices[a], bz = vertices[b + 2] - vertices[a + 2];
        const cx = vertices[c] - vertices[a], cz = vertices[c + 2] - vertices[a + 2];
        const u = (dx * cz - dz * cx) / face.area, v = (bx * dz - bz * dx) / face.area;
        if (u < -1e-9 || v < -1e-9 || u + v > 1 + 1e-9) continue;
        const by = vertices[b + 1] - vertices[a + 1], cy = vertices[c + 1] - vertices[a + 1];
        const y = vertices[a + 1] + u * by + v * cy;
        if (y > ceiling || (best && y <= best.y)) continue;
        const nx = by * cz - bz * cy, ny = -face.area, nz = bx * cy - by * cx;
        const scale = Math.sign(ny) / Math.hypot(nx, ny, nz);
        best = {face, y, normal: [nx * scale, ny * scale, nz * scale]};
      }
    }
    return best;
  }
  // Practice placement performs many probes near a single marker. Cull
  // whole groups only, preserving the exact intersection order and ties.
  function near(x, z, radius) {
    const local = groups.filter(g => g.maxX >= x-radius && g.minX <= x+radius &&
      g.maxZ >= z-radius && g.minZ <= z+radius);
    const candidates = local.reduce((n, group) => n + group.end - group.first, 0);
    return {candidates, below(u, v, ceiling, roadsOnly) {
      return below(u,v,ceiling,roadsOnly,
        Math.abs(u-x) <= radius && Math.abs(v-z) <= radius ? local : groups);
    }};
  }
  return {triangles, below, near, stats: {counts, words, empty, trailing, degenerate, remoteSidewalks}};
}
