// The Windows reference lists sdlPage16::PointInPerimeter and
// GetPerimeterVertexIndex, but has no portable implementation. Retain
// original room IDs and directional links, including links to room 0
// (outside). A link back from the adjacent room is not guaranteed.
const decoder = new TextDecoder('windows-1252');

export function cityEntries(files) {
  return files.map(file => file.name.replaceAll('\\', '/'))
    .filter(name => /^city\/[^/]+\.psdl$/i.test(name));
}

function check(ok, message) {
  if (!ok) throw new Error(message);
}

export function decodeCity(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let cursor = 0;
  function take(count) {
    check(count <= view.byteLength - cursor, 'Truncated PSDL section');
    const start = cursor;
    cursor += count;
    return start;
  }
  const u32 = () => view.getUint32(take(4), true);
  const u16 = () => view.getUint16(take(2), true);
  function floats(count) {
    const start = take(count * 4);
    const values = new Float32Array(count);
    for (let i = 0; i < count; ++i) {
      values[i] = view.getFloat32(start + i * 4, true);
      check(Number.isFinite(values[i]), 'Invalid PSDL coordinate');
    }
    return values;
  }
  check(u32() === 0x30445350 && u32() === 2, 'Expected a PSD0 version 2 city');
  const count = u32();
  check(count > 0 && count <= 65536, 'Invalid PSDL vertex count');
  const vertices = floats(count * 3);
  const heights = floats(u32());
  const textureCount = u32();
  check(textureCount > 0 && textureCount <= 65536, 'Invalid PSDL texture count');
  const textures = [null];
  for (let i = 1; i < textureCount; ++i) {
    const length = bytes[take(1)];
    const start = take(length);
    // Empty slots have a length of zero, without even a NUL byte.
    if (!length) { textures.push(null); continue; }
    check(!bytes[start + length - 1], 'Invalid PSDL texture name');
    textures.push(decoder.decode(bytes.subarray(start, start + length - 1)));
  }

  const roomCount = u32();
  check(roomCount > 1 && roomCount <= 65536, 'Invalid PSDL room count');
  const roomHeader = u32();
  const rooms = [null];
  for (let id = 1; id < roomCount; ++id) {
    const edges = u32(), words = u32();
    check(edges >= 3 && edges <= 65536, 'Invalid PSDL perimeter length');
    check(edges * 4 + words * 2 <= bytes.length - cursor, 'Truncated PSDL room');
    const perimeter = new Uint16Array(edges), adjacent = new Uint16Array(edges);
    let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < edges; ++i) {
      const index = u16();
      check(index < count, 'Invalid PSDL perimeter vertex');
      perimeter[i] = index;
      adjacent[i] = u16();
      check(adjacent[i] < roomCount, 'Invalid PSDL adjacent room');
      const x = vertices[3 * index], z = vertices[3 * index + 2];
      minX = Math.min(x, minX);
      maxX = Math.max(x, maxX);
      minZ = Math.min(z, minZ);
      maxZ = Math.max(z, maxZ);
    }
    // Instructions are little-endian words. Some cities have odd table
    // offsets, so constructing a Uint16Array view directly would throw.
    const attributes = new Uint16Array(words);
    for (let j = 0; j < words; ++j) attributes[j] = u16();
    rooms.push({ id, perimeter, adjacent, attributes, minX, maxX, minZ, maxZ });
  }
  const flags = take(roomCount);
  const metadata = take(roomCount);
  for (let id = 1; id < roomCount; ++id) {
    rooms[id].flags = bytes[flags + id];
    rooms[id].metadata = bytes[metadata + id];
  }
  const min = floats(3), max = floats(3), center = floats(3), radius = floats(1)[0];
  check(radius >= 0 && min.every((x, axis) => max[axis] >= x), 'Invalid PSDL bounds');

  function contains(id, x, z) {
    const room = rooms[id];
    if (!room || !Number.isFinite(x) || !Number.isFinite(z) ||
        x < room.minX || x > room.maxX || z < room.minZ || z > room.maxZ) return false;
    // Boundary points are included on both sides of a portal. The current
    // room can then stay active while the camera is exactly on its edge.
    const polygon = room.perimeter;
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      const a = 3 * polygon[j], b = 3 * polygon[i];
      const ax = vertices[a], az = vertices[a + 2], bx = vertices[b], bz = vertices[b + 2];
      const cross = (x - ax) * (bz - az) - (z - az) * (bx - ax);
      if (cross === 0 && x >= Math.min(ax, bx) && x <= Math.max(ax, bx) &&
          z >= Math.min(az, bz) && z <= Math.max(az, bz)) return true;
      if ((az > z) !== (bz > z) && (cross < 0) === (bz > az)) inside = !inside;
    }
    return inside;
  }
  // Overlapping roads and bridges can have multiple rooms at one X/Z.
  const roomsAt = (x, z) => rooms.filter(room => room && contains(room.id, x, z));
  return {
    vertices, psdlVertexCount: count, heights, textures, rooms, roomHeader, bounds: { min, max, center, radius },
    contains, roomsAt, remaining: bytes.subarray(cursor),
  };
}

export function verifyCity(bytes) {
  const city = decodeCity(bytes);
  let perimeterVertices = 0, interiorLinks = 0, attributeWords = 0;
  for (const room of city.rooms.slice(1)) {
    perimeterVertices += room.perimeter.length;
    attributeWords += room.attributes.length;
    for (const id of room.adjacent) if (id) ++interiorLinks;
    for (const vertex of room.perimeter) {
      const x = city.vertices[3 * vertex], z = city.vertices[3 * vertex + 2];
      check(city.contains(room.id, x, z), 'Room query missed a perimeter vertex');
    }
  }
  return {
    vertices: city.vertices.length / 3, textures: city.textures.length - 1,
    rooms: city.rooms.length - 1, perimeterVertices, interiorLinks, attributeWords,
    unparsedBytes: city.remaining.length,
  };
}
