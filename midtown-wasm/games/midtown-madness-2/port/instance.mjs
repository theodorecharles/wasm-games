// PSD0 rooms can have separately placed landmark collision meshes.
// Only place explicit owner-supplied BND faces with a verified transform.
import { decodeBound } from './bounds.mjs';
import { instructions } from './surfaces.mjs';

const maxVertices = 65536; // shared camera limit, including original city
const maxFile = 2 * 1024 * 1024;
const namePattern = /^[a-z0-9_-]+$/i;
const tolerance = 0.001; // precision of the authored perimeter coordinates
const grid = point => Array.from(point, n => Math.round(n / tolerance));
const groundKinds = new Set(['road', 'sidewalk', 'strip', 'crosswalk', 'intersection', 'fan', 'divided']);

function check(ok, reason) {
  if (!ok) throw new Error('INST · ' + reason);
}

// Records have no leading count. The high bit of the name size selects a
// compact five-float placement. Consume full matrices to stay synchronized
// without assigning any inferred orientation to those records.
export function decodeInstances(bytes) {
  check(bytes instanceof Uint8Array && bytes.length <= maxFile, 'invalid file size');
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const entries = [];
  for (let cursor = 0; cursor < bytes.length;) {
    check(entries.length < 32768 && cursor + 5 <= bytes.length, 'invalid record header');
    const room = view.getUint16(cursor, true), flags = view.getUint16(cursor + 2, true);
    const tag = bytes[cursor + 4], compact = !!(tag & 128), length = tag & 127;
    cursor += 5;
    const count = compact ? 5 : 12;
    check(length > 1 && cursor + length + count * 4 <= bytes.length, 'truncated record');
    const name = String.fromCharCode(...bytes.subarray(cursor, cursor + length - 1));
    check(namePattern.test(name) && !bytes[cursor + length - 1], 'invalid model name');
    cursor += length;
    const values = Array.from({length: count}, (_, i) => view.getFloat32(cursor + i * 4, true));
    check(values.every(Number.isFinite), 'invalid transform');
    cursor += count * 4;
    entries.push({room, flags, name, compact, values});
  }
  return entries;
}

// The final XYZ stored in the landmark MTX must agree with the placement.
// Alternate map revisions can reuse a name with a different model origin.
function agreesWithOrigin(bytes, origin) {
  check(bytes.length === 48, 'invalid landmark MTX');
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  return origin.every((value, i) => view.getFloat32(36 + i * 4, true) === value);
}

// A few identity placements have no MTX. Their bounds already use world
// coordinates. Require two distinct original perimeter positions to
// coincide at map precision, without shifting or fitting the mesh.
function agreesWithRoom(points, city, room) {
  const key = point => grid(point).join(',');
  const positions = new Set(points.map(key));
  let matches = 0;
  for (const index of room.perimeter) {
    const p = city.vertices.subarray(3 * index, 3 * index + 3);
    if (positions.delete(key(p)) && ++matches === 2) return true;
  }
  return false;
}

const turn = (a, b, c) => (b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0]);

// For a rotated landmark in a populated room the model origin alone
// cannot establish orientation. Check the transform against literal PSD0
// ground positions in this room, excluding walls and inferred roof heights.
function groundPositions(city, room) {
  const positions = new Map();
  for (const op of instructions(city, room)) {
    if (!groundKinds.has(op.kind)) continue;
    for (const i of op.indices) {
      const xyz = grid(city.vertices.subarray(i * 3, i * 3 + 3));
      positions.set(xyz.join(','), xyz);
    }
  }
  return positions;
}

function matchingAnchors(points, ground) {
  const anchors = new Set();
  for (const p of points) {
    const xyz = ground.get(grid(p).join(','));
    if (xyz) anchors.add(xyz);
  }
  // Three noncollinear anchors prevent repeated vertices, vertical columns
  // and a single shared edge from being taken as orientation evidence.
  const [a, ...others] = anchors;
  const b = others.find(p => p[0] !== a[0] || p[2] !== a[2]);
  return b && others.some(p => turn(a, b, p)) ? anchors.size : 0;
}

function placeBound(shape, [c, s, x, y, z], sign = 1) {
  const points = shape.vertices.map(([u, h, v]) => [
    Math.fround(x + c * u - sign * s * v), Math.fround(y + h), Math.fround(z + sign * s * u + c * v)
  ]);
  check(points.every(point => point.every(Number.isFinite)), 'invalid world position');
  return points;
}

// An upward face has negative signed area on XZ. A convex quad can be
// triangulated without inventing an elevation only if the two diagonals
// cross at the same height within the export precision. Their separation
// is the largest difference between the two possible linear interpolants.
function groundQuad(a, b, c, d) {
  const abc = turn(a, b, c), bcd = turn(b, c, d);
  const cda = turn(c, d, a), dab = turn(d, a, b);
  if (Math.max(abc, bcd, cda, dab) >= 0) return false;
  const ac = (a[1] * bcd + c[1] * dab) / (bcd + dab);
  const bd = (b[1] * cda + d[1] * abc) / (abc + cda);
  return Math.abs(ac - bd) <= tolerance;
}

// Independent BND and PSD0 exports can round the same boundary differently.
// Require a complete matching perimeter edge in XYZ, or a flat T-junction
// whose entire short edge matches. Keep the original PSD0 table intact.
export function joinInstanceEdges(vertices, faces, perimeter) {
  const unchanged = {faces, matched:0, splits:0};
  if (!faces.length || faces.length > 4096 || !perimeter?.length) return unchanged;
  const eps = tolerance / 10;
  const point = i => vertices.subarray(i*3, i*3+3);
  const distance = (i,j) => Math.hypot(vertices[i*3]-vertices[j*3],
    vertices[i*3+1]-vertices[j*3+1], vertices[i*3+2]-vertices[j*3+2]);
  const key = (i,j) => Math.min(i,j)*65536+Math.max(i,j);
  const sides = new Map();
  for (const face of faces) {
    const {a,b,c} = face;
    for (const [i,j,k] of [[a,b,c],[b,c,a],[c,a,b]]) {
      const id = key(i,j);
      sides.set(id,sides.has(id) ? null : {i,j,k,face});
    }
  }
  const boundary = [...sides.values()].filter(edge => edge && distance(edge.i,edge.j) >= 1);
  if (boundary.length * (perimeter.length + boundary.length) > 500000) return unchanged;
  const matches = new Map(), changes = new Map();
  for (const {i,j} of boundary) {
    let pair;
    for (let n=0; n<perimeter.length; n++) {
      const a = perimeter[n], b = perimeter[(n+1)%perimeter.length];
      const near = distance(i,a) <= eps && distance(j,b) <= eps ? [a,b] :
        distance(i,b) <= eps && distance(j,a) <= eps ? [b,a] : null;
      if (!near) continue;
      if (pair) return unchanged;
      pair = near;
    }
    if (!pair) continue;
    for (const [from,to] of [[i,pair[0]],[j,pair[1]]]) {
      if (matches.has(from) && matches.get(from) !== to) return unchanged;
      matches.set(from,to);
      if (distance(from,to)) changes.set(from,point(to));
    }
  }
  // An aligned corner can also anchor a shorter edge along a long,
  // axis-aligned perimeter. Match the free end against that entire XYZ
  // segment, keeping its measured height and along-edge position.
  for (const {i,j} of boundary) {
    if (matches.has(i) === matches.has(j)) continue;
    const corner = matches.has(i) ? matches.get(i) : matches.get(j);
    const free = matches.has(i) ? j : i;
    const a = point(corner), p = point(free);
    for (let n=0; n<perimeter.length; ++n) {
      const u=perimeter[n], v=perimeter[(n+1)%perimeter.length];
      if (u!==corner && v!==corner) continue;
      const b=point(u===corner ? v : u);
      const axis=a[0]===b[0] ? 0 : a[2]===b[2] ? 2 : -1;
      if (axis < 0 || a[axis]===p[axis]) continue;
      const span=b[2-axis]-a[2-axis];
      if (Math.abs(span) < 2) continue;
      const t=(p[2-axis]-a[2-axis])/span;
      if (t<=0 || t>=1 || Math.hypot(a[axis]-p[axis],a[1]+t*(b[1]-a[1])-p[1])>eps) continue;
      const q=p.slice();
      q[axis]=a[axis];
      if (changes.has(free) && changes.get(free).some((x,k)=>x!==q[k])) return unchanged;
      changes.set(free,q);
    }
  }
  const at = i => changes.get(i) ?? point(i);
  const joined = new Map();
  for (const long of boundary) {
    const {i,j,k,face} = long;
    if (matches.has(i) || matches.has(j)) continue;
    const a=at(i), b=at(j), c=at(k);
    const x=b[0]-a[0], z=b[2]-a[2], length=Math.hypot(x,z);
    if (length < 2 || Math.max(Math.abs(a[1]-b[1]), Math.abs(c[1]-a[1])) > eps) continue;
    const tips = new Map();
    function along(id) {
      const p=at(id), cross=turn(a,b,p);
      if (cross < 0 || cross > eps*length || Math.abs(p[1]-a[1]) > eps) return NaN;
      const d=((p[0]-a[0])*x+(p[2]-a[2])*z)/length;
      return d >= 1 && length-d >= 1 ? d : NaN;
    }
    for (const small of boundary) {
      if (small.face === face || small.face.material !== face.material ||
          matches.has(small.i) || matches.has(small.j)) continue;
      const start = small.j===i ? 0 : along(small.j);
      const end = small.i===j ? length : along(small.i);
      if (!(end-start >= 1)) continue;
      const opposite = at(small.k);
      if (Math.abs(opposite[1]-a[1]) > eps || turn(a,b,opposite) <= 0) continue;
      if (start) tips.set(small.j,start);
      if (end < length) tips.set(small.i,end);
    }
    if (!tips.size) continue;
    if (joined.has(face)) return unchanged;
    const ids = [i,...[...tips.keys()].sort((u,v)=>tips.get(u)-tips.get(v)),j];
    if (ids.slice(1).some((u,n)=>distance(u,ids[n]) < 1)) return unchanged;
    joined.set(face,ids.slice(1).map((u,n)=>[ids[n],u,k]));
  }
  if (!changes.size && !joined.size) return unchanged;
  const revised = [];
  for (const face of faces) {
    let total = 0;
    for (const [a,b,c] of joined.get(face) ?? [[face.a,face.b,face.c]]) {
      const area = turn(at(a),at(b),at(c));
      if (!(area < 0)) return unchanged;
      total += area;
      revised.push({...face,a,b,c,area});
    }
    if (Math.abs(total/face.area - 1) > .001) return unchanged;
  }
  for (const [from,to] of changes) vertices.set(to,from*3);
  return {faces:revised,matched:changes.size,splits:joined.size};
}

export async function appendInstanceSurfaces(core, name, city) {
  check(typeof name === 'string' && namePattern.test(name), 'invalid city name');
  if (city.instanceTriangles) return city;
  const psdlVertexCount = city.vertices.length / 3;
  check(Number.isInteger(psdlVertexCount) && psdlVertexCount <= maxVertices, 'invalid city vertex count');
  const instanceTriangles = [];
  const empty = city.rooms.slice(1).filter(room => !room.attributes.length);
  const stats = {records: 0, emptyRooms: empty.length, placed: 0, unmatched: 0,
    rotated: 0, rotatedTriangles: 0, rotationRejected: 0,
    unsupported: 0, unconfirmed: 0, polygons: 0, skippedPolygons: 0, vertices: 0, triangles: 0,
    alignedVertices: 0, splitEdges: 0};
  const entries = new Map();
  for (const file of core.files) {
    const path = file.name.replaceAll('\\', '/').toLowerCase();
    if (/^(city\/[^/]+\.inst|bound\/[^/]+_bound\.bnd|geometry\/[^/]+_\(null\)\.mtx)$/.test(path)) {
      entries.set(path, file);
    }
  }
  let budget = 16 * 1024 * 1024;
  async function read(file) {
    check(Number.isSafeInteger(file.size) && file.size >= 0 && file.size <= maxFile &&
      (file.stored ?? file.size) <= maxFile && file.size <= budget, 'record budget exceeded');
    budget -= file.size;
    return core.read(file.name);
  }
  const file = entries.get('city/' + name.toLowerCase() + '.inst');
  if (!file || !file.size) {
    stats.unmatched = empty.length;
    return {...city, psdlVertexCount, instanceTriangles, instanceStats: stats};
  }
  const placements = new Map();
  for (const entry of decodeInstances(await read(file))) {
    ++stats.records;
    if (entry.flags !== 0x100 || !city.rooms[entry.room]) continue;
    if (!placements.has(entry.room)) placements.set(entry.room, []);
    placements.get(entry.room).push(entry);
  }
  const vertices = new Float32Array(maxVertices * 3);
  vertices.set(city.vertices);
  let count = psdlVertexCount;
  function append(entry, shape, points, rotationAnchors = 0) {
    check(count + points.length <= maxVertices, 'camera vertex limit exceeded');
    const base = count;
    for (const point of points) vertices.set(point, 3 * count++);
    ++stats.placed;
    stats.polygons += shape.polygons.length;
    for (const [offset, {indices, material}] of shape.polygons.entries()) {
      const [a, b, c, d] = indices;
      const valid = d === undefined ? turn(points[a], points[b], points[c]) < 0 :
        groundQuad(points[a], points[b], points[c], points[d]);
      if (!valid) { ++stats.skippedPolygons; continue; }
      function add(i, j, k) {
        check(instanceTriangles.length < 131072, 'surface budget exceeded');
        instanceTriangles.push({a: base + i, b: base + j, c: base + k,
          area: turn(points[i], points[j], points[k]), room: entry.room, rotationAnchors,
          surface: 'ground', texture: 0, offset, instance: entry.name, material});
        if (rotationAnchors) ++stats.rotatedTriangles;
      }
      add(a, b, c);
      if (d !== undefined) add(a, c, d);
    }
  }
  for (const room of city.rooms.slice(1)) {
    const records = placements.get(room.id) ?? [];
    if (!room.attributes.length) {
      // Empty rooms lack geometry to disambiguate several placements.
      if (records.length !== 1) { ++stats.unmatched; continue; }
      const [entry] = records, key = entry.name.toLowerCase();
      const bnd = entries.get('bound/' + key + '_bound.bnd');
      if (!bnd || !entry.compact || entry.values[0] !== 1 || entry.values[1] !== 0) {
        ++stats.unsupported;
        continue;
      }
      const origin = entry.values.slice(2);
      const mtx = entries.get('geometry/' + key + '_(null).mtx');
      if (mtx ? !agreesWithOrigin(await read(mtx), origin) : origin.some(v => v !== 0)) {
        ++stats.unconfirmed;
        continue;
      }
      const shape = decodeBound(await read(bnd));
      const points = placeBound(shape, entry.values);
      if (!mtx && !agreesWithRoom(points, city, room)) { ++stats.unconfirmed; continue; }
      const start = instanceTriangles.length;
      append(entry, shape, points);
      const joined = joinInstanceEdges(vertices, instanceTriangles.slice(start), room.perimeter);
      if (joined.splits || joined.matched) {
        instanceTriangles.length = start;
        check(start + joined.faces.length <= 131072, 'joined face budget exceeded');
        instanceTriangles.push(...joined.faces);
        stats.alignedVertices += joined.matched;
        stats.splitEdges += joined.splits;
      }
      continue;
    }
    let ground;
    for (const entry of records) {
      const [c, s] = entry.values;
      if (!entry.compact || !s) continue;
      const bnd = entries.get('bound/' + entry.name.toLowerCase() + '_bound.bnd');
      if (!bnd || Math.abs(Math.hypot(c, s) - 1) > 1e-6) { ++stats.rotationRejected; continue; }
      ground ??= groundPositions(city, room);
      const shape = decodeBound(await read(bnd));
      const points = placeBound(shape, entry.values);
      const anchors = matchingAnchors(points, ground);
      // Always use the authored sign. Reject an ambiguous sign or an
      // unsupported placement rather than fitting a pose to nearby ground.
      if (!anchors || matchingAnchors(placeBound(shape, entry.values, -1), ground)) {
        ++stats.rotationRejected;
        continue;
      }
      ++stats.rotated;
      append(entry, shape, points, anchors);
    }
  }
  stats.vertices = count - psdlVertexCount;
  stats.triangles = instanceTriangles.length;
  return {...city, psdlVertexCount, vertices: vertices.slice(0, count * 3), instanceTriangles, instanceStats: stats};
}
