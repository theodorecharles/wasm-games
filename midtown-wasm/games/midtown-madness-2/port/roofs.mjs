// PSD0 v2 roof vertices share the facade footprint but reference an absolute
// height in the first parameter. Keep this optional layer separate from the
// base city and do not treat roofs as roads or infer transitions to them.
import { instructions } from './surfaces.mjs';

function triangulate(vertices, indices) {
  // All supplied outlines have 24 points or fewer. Bound the quadratic
  // simplicity check and ear search for malformed extended counts.
  if (indices.length > 256) return null;
  const points = [];
  const same = (a, b) => a.x === b.x && a.z === b.z;
  for (const index of indices) {
    const p = {index, x: vertices[index * 3], z: vertices[index * 3 + 2]};
    if (points.length && same(points.at(-1), p)) continue;
    points.push(p);
  }
  if (points.length && same(points[0], points.at(-1))) points.pop();
  if (points.length < 3) return null;
  const area = (a, b, c) => (b.x - a.x) * (c.z - a.z) - (b.z - a.z) * (c.x - a.x);
  const between = (a, b, p) => p.x >= Math.min(a.x, b.x) && p.x <= Math.max(a.x, b.x) &&
    p.z >= Math.min(a.z, b.z) && p.z <= Math.max(a.z, b.z);
  function intersects(a, b, c, d) {
    const ac = area(a, b, c), ad = area(a, b, d), ca = area(c, d, a), cb = area(c, d, b);
    return (ac * ad < 0 && ca * cb < 0) || (!ac && between(a, b, c)) ||
      (!ad && between(a, b, d)) || (!ca && between(c, d, a)) || (!cb && between(c, d, b));
  }
  // Repeated nonadjacent vertices can indicate holes or stitched contours.
  // Without a documented hole convention, skip the entire primitive.
  const n = points.length;
  let signed = 0;
  for (let i = 0; i < n; ++i) {
    const a = points[i], b = points[(i + 1) % n], c = points[(i + 2) % n];
    if (!area(a, b, c) && !between(a, c, b)) return null;
    signed += area(points[0], a, b);
    for (let j = i + 2; j < n; ++j) {
      if (i === 0 && j === n - 1) continue;
      if (intersects(a, b, points[j], points[(j + 1) % n])) return null;
    }
  }
  const sign = Math.sign(signed);
  if (!sign || !Number.isFinite(signed)) return null;
  const triangles = [];
  let sum = 0;
  while (points.length >= 3) {
    let found = false;
    for (let i = 0; i < points.length; ++i) {
      const a = points.at(i - 1), b = points[i], c = points[(i + 1) % points.length];
      const turn = area(a, b, c);
      if (sign * turn <= 0) continue;
      if (points.some(p => p !== a && p !== b && p !== c &&
          sign * area(a, b, p) >= 0 && sign * area(b, c, p) >= 0 &&
          sign * area(c, a, p) >= 0)) continue;
      triangles.push({sourceIndices: [a.index, b.index, c.index], area: turn});
      sum += turn;
      points.splice(i, 1);
      found = true;
      break;
    }
    if (!found) return null;
  }
  return Math.abs(sum - signed) <= 1e-9 * Math.abs(signed) ? triangles : null;
}

export function appendRoofSurfaces(city) {
  if (city.roofTriangles && city.roofStats) return city;
  const original = city.vertices, extra = [], lookup = new Map(), roofTriangles = [];
  const roofStats = {primitives: 0, accepted: 0, ambiguous: 0, belowBase: 0, addedVertices: 0, triangles: 0};
  function raised(index, heightIndex) {
    const h = city.heights[heightIndex];
    if (original[3 * index + 1] === h) return index;
    const key = heightIndex * 65536 + index;
    if (lookup.has(key)) return lookup.get(key);
    const result = (original.length + extra.length) / 3;
    extra.push(original[3 * index], h, original[3 * index + 2]);
    lookup.set(key, result);
    return result;
  }
  for (const room of city.rooms.slice(1)) {
    for (const op of instructions(city, room)) {
      if (op.kind !== 'roof') continue;
      ++roofStats.primitives;
      const {indices, offset, texture, parameters: [heightIndex]} = op;
      const h = city.heights[heightIndex];
      if (!Number.isFinite(h)) throw new Error('Invalid PSDL roof height');
      if (indices.some(i => original[i * 3 + 1] > h)) {
        ++roofStats.belowBase;
        continue;
      }
      const faces = triangulate(original, indices);
      if (!faces) { ++roofStats.ambiguous; continue; }
      if (roofTriangles.length + faces.length > 1000000) throw new Error('PSDL roof budget exceeded');
      ++roofStats.accepted;
      for (const {sourceIndices, area} of faces) {
        const [a, b, c] = sourceIndices.map(i => raised(i, heightIndex));
        roofTriangles.push({a, b, c, area, room: room.id, offset, texture, surface: 'roof',
          heightIndex, sourceIndices});
      }
    }
  }
  const vertices = new Float32Array(original.length + extra.length);
  vertices.set(original);
  vertices.set(extra, original.length);
  roofStats.addedVertices = extra.length / 3;
  roofStats.triangles = roofTriangles.length;
  return {...city, vertices, roofTriangles, roofStats};
}
