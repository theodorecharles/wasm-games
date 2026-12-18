// Textual BND 1.01 geometry from an owner-selected archive. This is a
// geometric query. The supplied OpenMM2 phBoundGeometry has no solver body.
export function boundsEntries(files) {
  const entries = new Map();
  for (const {name} of files) {
    const match = /^bound\/([^/]+)_bound\.bnd$/i.exec(name.replaceAll('\\', '/'));
    if (match) entries.set(match[1].toLowerCase(), name);
  }
  return entries;
}

function check(valid, reason) {
  if (!valid) throw new Error('BND · ' + reason);
}

function integer(token, limit) {
  check(/^\d+$/.test(token) && Number(token) <= limit, 'invalid count or index');
  return Number(token);
}

function scalar(token) {
  const value = Number(token);
  check(/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(token) &&
    Number.isFinite(Math.fround(value)), 'invalid numeric field');
  return value;
}

export function decodeBound(bytes) {
  check(bytes instanceof Uint8Array && bytes.length <= 2 * 1024 * 1024, 'invalid record size');
  const text = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
  check(!text.includes('\0'), 'unexpected binary data');
  let cursor = 0;
  function line(kind, width) {
    let row;
    do {
      check(cursor < text.length, 'truncated record');
      const end = text.indexOf('\n', cursor);
      row = text.slice(cursor, end < 0 ? text.length : end).trim();
      cursor = end < 0 ? text.length : end + 1;
    } while (!row);
    check(row.length <= 2048, 'line too long');
    const fields = row.split(/\s+/);
    if (kind === undefined) return fields;
    check(fields[0] === kind && fields.length === width + 1, 'expected ' + kind);
    return fields.slice(1);
  }
  check(line('version:', 1)[0] === '1.01', 'unsupported version');
  const vertexCount = integer(line('verts:', 1)[0], 16384);
  const materialCount = integer(line('materials:', 1)[0], 256);
  check(integer(line('edges:', 1)[0], 0) === 0, 'explicit edges are unsupported');
  const polygonCount = integer(line('polys:', 1)[0], 32768);
  check(vertexCount >= 3 && materialCount > 0 && polygonCount > 0, 'empty geometry');
  const vertices = Array.from({length: vertexCount}, () => line('v', 3).map(scalar));
  const materials = Array.from({length: materialCount}, () => {
    const [name, open] = line('mtl', 2);
    check(open === '{', 'expected material block');
    const elasticity = scalar(line('elasticity:', 1)[0]);
    const friction = scalar(line('friction:', 1)[0]);
    const effect = line('effect:', 1)[0], sound = line('sound:', 1)[0];
    line('}', 0);
    return {name, elasticity, friction, effect, sound};
  });
  const polygons = Array.from({length: polygonCount}, () => {
    const [kind, ...fields] = line();
    check((kind === 'tri' && fields.length === 4) || (kind === 'quad' && fields.length === 5),
      'expected triangle or quad');
    const material = integer(fields.pop(), materialCount - 1);
    const indices = fields.map(token => integer(token, vertexCount - 1));
    check(new Set(indices).size === indices.length, 'repeated vertex index');
    return {indices, material};
  });
  check(!text.slice(cursor).trim(), 'trailing data');
  return {vertices, materials, polygons};
}

const turn = (a, b, p) => (b[0] - a[0]) * (p[2] - a[2]) - (b[2] - a[2]) * (p[0] - a[0]);

// Convex XZ outline for display. Contact tests below use the original polygons
// so an empty gap in the vehicle mesh cannot create a false contact.
function footprint(points) {
  points.sort((a, b) => a[0] - b[0] || a[2] - b[2] || a[1] - b[1]);
  const unique = points.filter((p, i) => !i || p[0] !== points[i-1][0] || p[2] !== points[i-1][2]);
  if (unique.length <= 2) return unique;
  function chain(order) {
    const result = [];
    for (const point of order) {
      while (result.length > 1 && turn(result.at(-2), result.at(-1), point) <= 0) result.pop();
      result.push(point);
    }
    result.pop();
    return result;
  }
  return chain(unique).concat(chain(unique.reverse()));
}

function extent(points) {
  let minX = Infinity, minZ = Infinity, maxX = -Infinity, maxZ = -Infinity;
  for (const p of points) {
    minX = Math.min(minX, p[0]); minZ = Math.min(minZ, p[2]);
    maxX = Math.max(maxX, p[0]); maxZ = Math.max(maxZ, p[2]);
  }
  return {minX, minZ, maxX, maxZ};
}

function overlaps(a, b) {
  return a.maxX >= b.minX && b.maxX >= a.minX && a.maxZ >= b.minZ && b.maxZ >= a.minZ;
}

// Clip the chassis triangle in XYZ against a half-space. Keeping interpolated
// Y also handles vertical vehicle sides whose XZ projection is just a line.
function clip(points, signedDistance) {
  if (!points.length) return points;
  const result = [];
  let a = points.at(-1), da = signedDistance(a);
  for (const b of points) {
    const db = signedDistance(b);
    if ((da < 0) !== (db < 0)) {
      const t = da / (da - db);
      result.push([a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])]);
    }
    if (db >= 0) result.push(b);
    a = b;
    da = db;
  }
  return result;
}

function terrainFace(vertices, face) {
  const point = id => [vertices[id * 3], vertices[id * 3 + 1], vertices[id * 3 + 2]];
  const a = point(face.a), b = point(face.b), c = point(face.c);
  const area = turn(a, b, c);
  check(Number.isFinite(area) && area !== 0 && [a[1], b[1], c[1]].every(Number.isFinite),
    'invalid terrain triangle');
  const sign = Math.sign(area);
  const xSlope = ((b[1] - a[1]) * (c[2] - a[2]) - (c[1] - a[1]) * (b[2] - a[2])) / area;
  const zSlope = ((c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0])) / area;
  return {
    face, box: extent([a, b, c]),
    height: p => a[1] + (p[0] - a[0]) * xSlope + (p[2] - a[2]) * zSlope,
    edges: [p => sign * turn(a, b, p), p => sign * turn(b, c, p), p => sign * turn(c, a, p)]
  };
}

// Build once per loaded map. Group by the actual face extents, since the
// source room perimeter can omit portions of curbs and ramps.
export function createBoundsQuery(city, surfaces) {
  const groups = new Map();
  for (const face of surfaces.triangles) {
    const triangle = terrainFace(city.vertices, face);
    if (!groups.has(face.room)) groups.set(face.room, {box: {...triangle.box}, faces: []});
    const group = groups.get(face.room), box = group.box;
    group.faces.push(triangle);
    box.minX = Math.min(box.minX, triangle.box.minX);
    box.minZ = Math.min(box.minZ, triangle.box.minZ);
    box.maxX = Math.max(box.maxX, triangle.box.maxX);
    box.maxZ = Math.max(box.maxZ, triangle.box.maxZ);
  }
  return function query(frame, bound, ceiling = Infinity) {
    check(Number.isFinite(ceiling) || ceiling === Infinity, 'invalid ceiling');
    const vertices = bound.vertices.map(local => {
      const point = Array.from(frame.worldPoint(...local));
      check(point.length === 3 && point.every(Number.isFinite), 'invalid world point');
      return point;
    });
    const parts = [], used = new Set();
    for (const {indices, material} of bound.polygons) {
      for (const id of indices) used.add(id);
      // The textual format has no diagonal flag. Use the 0–2 diagonal.
      for (let i = 1; i + 1 < indices.length; ++i) {
        const points = [vertices[indices[0]], vertices[indices[i]], vertices[indices[i + 1]]];
        parts.push({points, material: bound.materials[material], box: extent(points)});
      }
    }
    const outline = footprint(Array.from(used, id => vertices[id]));
    const box = extent(outline);
    let contacts = 0, clearance = null, closest = null, comparisons = 0;
    for (const group of groups.values()) {
      if (!overlaps(box, group.box)) continue;
      for (const floor of group.faces) {
        if (!overlaps(box, floor.box)) continue;
        comparisons += parts.length;
        check(comparisons <= 2000000, 'surface query budget exceeded');
        let crossing = false;
        for (const part of parts) {
          if (!overlaps(part.box, floor.box)) continue;
          let points = part.points;
          for (const edge of floor.edges) points = clip(points, edge);
          if (ceiling !== Infinity) points = clip(points, p => ceiling - floor.height(p));
          // Height difference is affine on the intersection polygon. Its
          // extrema occur at vertices, including edge crossings with the road.
          let near = Infinity, far = -Infinity;
          for (const p of points) {
            const y = floor.height(p), gap = p[1] - y;
            near = Math.min(near, gap);
            far = Math.max(far, gap);
            if (clearance === null || gap < clearance) {
              clearance = gap;
              closest = {point: [p[0], y, p[2]], face: floor.face, material: part.material};
            }
          }
          if (near <= 1e-6 && far >= -1e-6) crossing = true;
        }
        if (crossing) ++contacts;
      }
    }
    return {vertices, footprint: outline, clearance, contacts, closest};
  };
}
