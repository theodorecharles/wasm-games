// Footprint diagnostic only. PSD0 supplies pairs of vertex IDs but the
// meaning of the extra words, top/bottom elevations and solidity is unknown.
// Neither room boundaries nor the order of a pair imply a blocking direction.
import {instructions} from './surfaces.mjs';

function indexPairs(pairs) {
  if (!pairs.length) return null;
  const node = {minX: Infinity, maxX: -Infinity, minZ: Infinity, maxZ: -Infinity};
  for (const pair of pairs) {
    node.minX = Math.min(node.minX, pair.minX);
    node.maxX = Math.max(node.maxX, pair.maxX);
    node.minZ = Math.min(node.minZ, pair.minZ);
    node.maxZ = Math.max(node.maxZ, pair.maxZ);
  }
  if (pairs.length <= 12) {
    node.pairs = pairs;
  } else {
    const splitX = node.maxX - node.minX >= node.maxZ - node.minZ;
    pairs.sort(splitX
      ? (a, b) => (a.minX + a.maxX) - (b.minX + b.maxX)
      : (a, b) => (a.minZ + a.maxZ) - (b.minZ + b.maxZ));
    const mid = pairs.length >> 1;
    node.left = indexPairs(pairs.slice(0, mid));
    node.right = indexPairs(pairs.slice(mid));
  }
  return node;
}

// Intersect the center path with the radius-expanded segment. Its footprint
// is a finite strip with a circular cap at each endpoint. All distances are
// in world units and the returned time is a fraction of this single sweep.
function intersect(pair, motion) {
  const {ax, az, bx, bz, tx, tz, length} = pair;
  const {x, z, vx, vz, speed, radius} = motion;
  const nx = -tz, nz = tx;
  const s = (x - ax) * tx + (z - az) * tz;
  // Take the cross product before normalizing. A center exactly halfway
  // along a diagonal must still count as a zero-radius stationary touch.
  const h = ((z - az) * (bx - ax) - (x - ax) * (bz - az)) / length;
  const dh = (vz * (bx - ax) - vx * (bz - az)) / length;
  const side = dh > 0 ? -1 : 1;
  const dx = s <= 0 ? x - ax : s >= length ? x - bx : h * nx;
  const dz = s <= 0 ? z - az : s >= length ? z - bz : h * nz;
  const initial = s > 0 && s < length ? Math.abs(h) : Math.hypot(dx, dz);
  if (initial <= radius) {
    // If the center lies exactly on the line there is no unique normal.
    const normal = initial ? [dx / initial, 0, dz / initial] : [side * nx, 0, side * nz];
    return {t: 0, normal};
  }
  if (!speed) return null;

  let first = null;
  if (dh) {
    const t = (side * radius - h) / dh;
    const along = s + t * (vx * tx + vz * tz);
    if (t >= 0 && t <= 1 && along >= 0 && along <= length) {
      first = {t, normal: [side * nx, 0, side * nz]};
    }
  }
  const ux = vx / speed, uz = vz / speed;
  function cap(ex, ez) {
    const px = ex - x, pz = ez - z;
    const forward = px * ux + pz * uz;
    if (forward < 0) return;
    const perpendicular = Math.abs(px * uz - pz * ux);
    const tolerance = 8 * Number.EPSILON * (Math.abs(px) + Math.abs(pz) + radius);
    if (perpendicular > radius + tolerance) return;
    const inward = Math.sqrt(Math.max(0, (radius - perpendicular) * (radius + perpendicular)));
    const distance = forward - inward;
    if (distance < -tolerance || distance > speed + tolerance) return;
    const t = Math.min(1, Math.max(0, distance / speed));
    if (first && first.t <= t) return;
    const cx = t * vx - px, cz = t * vz - pz;
    const norm = Math.hypot(cx, cz);
    first = {t, normal: radius && norm ? [cx / norm, 0, cz / norm] : [-ux, 0, -uz]};
  }
  cap(ax, az);
  cap(bx, bz);
  return first;
}

export function buildWalls(city) {
  const segments = [], pairs = new Map();
  const counts = {facade: 0, boundary: 0, sliver: 0};
  const v = city.vertices;
  let degenerate = 0;
  for (const room of city.rooms.slice(1)) {
    for (const {kind, indices, texture, offset, parameters} of instructions(city, room)) {
      if (!Object.hasOwn(counts, kind)) continue;
      ++counts[kind];
      const [a, b] = indices;
      const ax = v[3 * a], az = v[3 * a + 2], bx = v[3 * b], bz = v[3 * b + 2];
      const length = Math.hypot(bx - ax, bz - az);
      if (!Number.isFinite(length)) throw new Error('Invalid PSDL wall coordinates in room ' + room.id);
      if (!length) { ++degenerate; continue; }
      if (segments.length >= 1000000) throw new Error('PSDL wall budget exceeded');
      // Keep every record, but test coincident 16-bit ID pairs only once.
      // Many facade and sliver commands reuse a boundary's endpoints.
      const key = Math.min(a, b) * 65536 + Math.max(a, b);
      let pair = pairs.get(key);
      if (!pair) {
        pair = {ax, az, bx, bz, length, tx: (bx - ax) / length, tz: (bz - az) / length,
          minX: Math.min(ax, bx), maxX: Math.max(ax, bx),
          minZ: Math.min(az, bz), maxZ: Math.max(az, bz), records: []};
        pairs.set(key, pair);
      }
      pair.records.push(segments.length);
      segments.push({a, b, room: room.id, offset, kind, texture, parameters});
    }
  }
  const root = indexPairs([...pairs.values()]);
  const stats = {counts, degenerate, uniquePairs: pairs.size, duplicates: segments.length - pairs.size};

  // A closed disk swept from/to [x,y,z]. A stationary touch or initial
  // overlap returns t=0. point is the disk center, with Y interpolated for
  // display only. accept(segment, {t, normal}) can exclude records or
  // initial touches without masking another intersection later on the path.
  function sweep(from, to, radius = 0, accept) {
    if (!root || !from || !to || !Number.isFinite(radius) || radius < 0) return null;
    const x = from[0], y = from[1], z = from[2];
    const vx = to[0] - x, vy = to[1] - y, vz = to[2] - z;
    const speed = Math.hypot(vx, vz);
    if (![x, y, z, to[0], to[1], to[2], vy, speed].every(Number.isFinite)) return null;
    const motion = {x, z, vx, vz, speed, radius};
    const minX = Math.min(x, to[0]) - radius, maxX = Math.max(x, to[0]) + radius;
    const minZ = Math.min(z, to[2]) - radius, maxZ = Math.max(z, to[2]) + radius;
    let best = null, index = Infinity;
    function overlaps(box) {
      return minX <= box.maxX && maxX >= box.minX && minZ <= box.maxZ && maxZ >= box.minZ;
    }
    function visit(node) {
      if (!overlaps(node)) return;
      if (!node.pairs) { visit(node.left); visit(node.right); return; }
      for (const pair of node.pairs) {
        if (!overlaps(pair)) continue;
        const hit = intersect(pair, motion);
        if (!hit || (best && hit.t > best.t)) continue;
        for (const i of pair.records) {
          if (best && hit.t === best.t && i >= index) break;
          if (accept && !accept(segments[i], hit)) continue;
          index = i;
          best = hit;
          break;
        }
      }
    }
    visit(root);
    if (!best) return null;
    const {t, normal} = best;
    return {t, point: [x + t * vx, y + t * vy, z + t * vz], normal, segment: segments[index]};
  }
  return {segments, stats, sweep};
}
