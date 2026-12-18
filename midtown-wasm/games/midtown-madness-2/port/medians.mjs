// The middle two indices of a six-column divided road give the adjoining
// carriageway edges. Only their XZ footprint is known. Keep these faces out
// of buildSurfaces and all ground, wheel and collision queries.
import { instructions } from './surfaces.mjs';

function profileCode([header, parameter]) {
  // Observed pairs in the supplied maps. Keep the raw words as well.
  // Neither the parameter nor the edge Y values establish a top height.
  const code = header & 0x3f;
  if ((code === 1 && parameter === 1280) ||
      (code === 2 && parameter === 38) ||
      (code === 3 && parameter === 256)) return code;
  return null;
}

export function buildMedians(city) {
  const vertices = city.vertices;
  const triangles = [];
  const stats = {strips: 0, spans: 0, degenerate: 0, folded: 0,
    profiles: {1: 0, 2: 0, 3: 0, unknown: 0}};

  function area(a, b, c) {
    const ax = vertices[3 * a], az = vertices[3 * a + 2];
    return (vertices[3 * b] - ax) * (vertices[3 * c + 2] - az) -
      (vertices[3 * b + 2] - az) * (vertices[3 * c] - ax);
  }

  for (const room of city.rooms.slice(1)) {
    for (const op of instructions(city, room)) {
      if (op.kind !== 'divided') continue;
      const {indices, offset, parameters} = op;
      const profile = profileCode(parameters);
      ++stats.strips;
      ++stats.profiles[profile ?? 'unknown'];
      for (let row = 0; row + 1 < op.count; ++row) {
        const i = row * 6 + 2;
        const a = indices[i], b = indices[i + 1], c = indices[i + 6], d = indices[i + 7];
        const first = area(a, c, b), second = area(c, d, b);
        ++stats.spans;
        // A crossing or concave quad needs an unverified split. Leave it out.
        if (first * second < 0 || area(a, c, d) * area(a, d, b) < 0) {
          ++stats.folded;
          continue;
        }
        add(a, c, b, first);
        add(c, d, b, second);
        function add(a, b, c, area) {
          if (!area) { ++stats.degenerate; return; }
          if (triangles.length >= 1000000) throw new Error('PSDL median budget exceeded');
          triangles.push({a, b, c, area, room: room.id, offset, row, profile, parameters, surface: 'median'});
        }
      }
    }
  }

  // Drawing order is deterministic. For stacked roads the caller can
  // restrict the search to one room. No vertical ordering is inferred.
  function at(x, z, roomId) {
    if (!Number.isFinite(x) || !Number.isFinite(z)) return null;
    for (const face of triangles) {
      if (roomId !== undefined && face.room !== roomId) continue;
      const a = face.a * 3, b = face.b * 3, c = face.c * 3;
      const dx = x - vertices[a], dz = z - vertices[a + 2];
      const bx = vertices[b] - vertices[a], bz = vertices[b + 2] - vertices[a + 2];
      const cx = vertices[c] - vertices[a], cz = vertices[c + 2] - vertices[a + 2];
      const u = (dx * cz - dz * cx) / face.area, v = (bx * dz - bz * dx) / face.area;
      if (u >= -1e-9 && v >= -1e-9 && u + v <= 1 + 1e-9) return face;
    }
    return null;
  }
  return {triangles, at, stats};
}
