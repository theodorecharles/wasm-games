// Static geometry diagnostic. Neither motion nor a game module runs here.
// Triangles are convex and their elevation is affine in XZ. This lets us
// clip both gate slabs and possible transitions without raster sampling.
const step = 1, radius = 10, halfHeight = 3;
// Guard the all-overlapping case when a user selects an unrelated archive.
const maxVertices = 131072, maxFaces = 131072;
const maxPairs = 8_000_000, maxClips = 2_000_000, maxBuckets = 500_000;
const bucket = z => Math.floor(z / 32);

// Reuse a pair of short polygon buffers. Each clip of a convex polygon
// adds at most one vertex, starting with three and applying up to five cuts.
const buffer = () => Array.from({length: 12}, () => ({x: 0, y: 0, z: 0}));

function clip(input, output, count, origin, nx, ny, nz, margin) {
  if (!count) return 0;
  let p = input[count - 1];
  let dp = nx * (p.x - origin.x) + ny * (p.y - origin.y) + nz * (p.z - origin.z) + margin;
  let n = 0;
  for (let i = 0; i < count; ++i) {
    const q = input[i];
    const dq = nx * (q.x - origin.x) + ny * (q.y - origin.y) + nz * (q.z - origin.z) + margin;
    if ((dp < 0 && dq > 0) || (dq < 0 && dp > 0)) {
      const v = output[n++], t = dp / (dp - dq);
      v.x = p.x + t * (q.x - p.x);
      v.y = p.y + t * (q.y - p.y);
      v.z = p.z + t * (q.z - p.z);
    }
    if (dq >= 0) {
      const v = output[n++];
      v.x = q.x;
      v.y = q.y;
      v.z = q.z;
    }
    p = q;
    dp = dq;
  }
  return n;
}

function plane(face, vertices) {
  const a = vertices[face.a], b = vertices[face.b], c = vertices[face.c];
  if (!a || !b || !c) throw new Error('Invalid triangle vertex');
  const bx = b.x - a.x, by = b.y - a.y, bz = b.z - a.z;
  const cx = c.x - a.x, cy = c.y - a.y, cz = c.z - a.z;
  const area = bx * cz - bz * cx;
  if (!area) return null;
  const dx = (by * cz - cy * bz) / area, dz = (cy * bx - by * cx) / area;
  // Equivalent to the motion center's upward normal component >= 0.5.
  if (dx * dx + dz * dz > 3) return null;
  return {poly: [a, b, c], dx, dz, sign: Math.sign(area),
    minX: Math.min(a.x, b.x, c.x), maxX: Math.max(a.x, b.x, c.x),
    minZ: Math.min(a.z, b.z, c.z), maxZ: Math.max(a.z, b.z, c.z),
    minY: Math.min(a.y, b.y, c.y), maxY: Math.max(a.y, b.y, c.y)};
}

function height(face, p) {
  const a = face.poly[0];
  return a.y + face.dx * (p.x - a.x) + face.dz * (p.z - a.z);
}

function side(face, i, p) {
  const a = face.poly[i], b = face.poly[(i + 1) % 3];
  return face.sign * ((b.x - a.x) * (p.z - a.z) - (b.z - a.z) * (p.x - a.x));
}

// A nontrivial common segment must be within one vertical step along its
// entire length. Merely touching corners or stacked bridges cannot link.
function joins(a, b, width, seam, first, second, connect) {
  let n = 3, poly = a.poly;
  for (let i = 0; i < 3; ++i) {
    const p = b.poly[i], q = b.poly[(i + 1) % 3];
    const nx = b.sign * (p.z - q.z), nz = b.sign * (q.x - p.x);
    const out = i === 1 ? second : first;
    n = clip(poly, out, n, p, nx, 0, nz, seam ? seam * Math.hypot(nx, nz) : 0);
    if (n < 2) return false;
    poly = out;
  }
  const p = b.poly[0];
  n = clip(first, second, n, p, -b.dx, 1, -b.dz, step);
  n = clip(second, first, n, p, b.dx, -1, b.dz, step);
  let span = 0, left, right;
  for (let i = 1; i < n; ++i) {
    for (let j = 0; j < i; ++j) {
      const dx = first[i].x - first[j].x, dz = first[i].z - first[j].z;
      const d = dx * dx + dz * dz;
      if (d < width * width) continue;
      if (!connect) return true;
      if (d > span) {
        span = d;
        left = first[i];
        right = first[j];
      }
    }
  }
  if (span) connect(a, b, left, right, Math.sqrt(span));
  return span > 0;
}

function gateIntersects(face, gate, first, second) {
  if (gate.x < face.minX - radius || gate.x > face.maxX + radius ||
      gate.z < face.minZ - radius || gate.z > face.maxZ + radius ||
      gate.y < face.minY - halfHeight || gate.y > face.maxY + halfHeight) return false;
  if (Math.abs(gate.y - height(face, gate)) <= halfHeight &&
      side(face, 0, gate) >= 0 && side(face, 1, gate) >= 0 && side(face, 2, gate) >= 0) return true;
  let n = clip(face.poly, first, 3, gate, 0, 1, 0, halfHeight);
  n = clip(first, second, n, gate, 0, -1, 0, halfHeight);
  for (let i = 0; i < n; ++i) {
    const a = second[i], b = second[(i + 1) % n];
    const dx = b.x - a.x, dz = b.z - a.z, norm = dx * dx + dz * dz;
    const t = norm ? Math.min(1, Math.max(0, ((gate.x - a.x) * dx + (gate.z - a.z) * dz) / norm)) : 0;
    if ((gate.x - a.x - dx * t) ** 2 + (gate.z - a.z - dz * t) ** 2 <= radius * radius) return true;
  }
  return false;
}

// Build once for each city. Width is the minimum shared segment, seam is
// an optional XZ edge tolerance for independently transformed model vertices.
// No coordinate is modified, including the exact start and gate positions.
export function buildReachability(city, surfaces, width = 1, seam = 0, {guide = false} = {}) {
  if (!Number.isFinite(seam) || seam < 0 || seam > 0.1) throw new Error('Invalid seam tolerance');
  if (!(Number.isFinite(width) && width > 0)) throw new Error('Invalid transition width');
  if (city.vertices.length > maxVertices * 3 || surfaces.triangles.length > maxFaces) {
    throw new Error('Reachability geometry budget exceeded');
  }
  const vertices = [], scratchA = buffer(), scratchB = buffer();
  for (let i = 0; i < city.vertices.length; i += 3) {
    const x = city.vertices[i], y = city.vertices[i + 1], z = city.vertices[i + 2];
    if (![x, y, z].every(Number.isFinite)) throw new Error('Invalid vertex');
    vertices.push({x, y, z});
  }
  const faces = [], index = new Map();
  for (const face of surfaces.triangles) {
    const data = plane(face, vertices);
    if (data) {
      data.id = faces.length;
      index.set(face, data.id);
      faces.push(data);
    }
  }
  const parent = Int32Array.from(faces, f => f.id);
  const navigation = guide ? navigatorFor(faces.slice(), index, surfaces, width) : null;
  function root(i) {
    while (parent[i] !== i) i = parent[i] = parent[parent[i]];
    return i;
  }
  // Sweep along X within each Z band. Process a pair only in its first
  // common band. Coincident seams need not share vertex numbers.
  faces.sort((a, b) => a.minX - b.minX);
  const bands = new Map();
  let memberships = 0;
  for (const face of faces) {
    face.band = bucket(face.minZ);
    const last = bucket(face.maxZ + seam);
    memberships += last - face.band + 1;
    if (!Number.isSafeInteger(last) || !Number.isSafeInteger(face.band) || memberships > maxBuckets) {
      throw new Error('Reachability spatial budget exceeded');
    }
    for (let i = face.band; i <= last; ++i) {
      if (!bands.has(i)) bands.set(i, []);
      bands.get(i).push(face);
    }
  }
  let components = faces.length, pairs = 0, clips = 0;
  for (const [band, list] of bands) {
    for (let i = 0; i < list.length; ++i) {
      const a = list[i];
      for (let j = i + 1; j < list.length && list[j].minX <= a.maxX + seam; ++j) {
        if (++pairs > maxPairs) throw new Error('Reachability pair budget exceeded');
        const b = list[j];
        if (band !== Math.max(a.band, b.band) || a.minZ > b.maxZ + seam || a.maxZ + seam < b.minZ ||
            a.minY > b.maxY + step || a.maxY + step < b.minY) continue;
        const u = root(a.id), v = root(b.id);
        const connect = navigation?.connect;
        if (u === v && !connect) continue;
        if (++clips > maxClips) throw new Error('Reachability clipping budget exceeded');
        if (joins(a, b, width, seam, scratchA, scratchB, connect) && u !== v) {
          parent[v] = u;
          --components;
        }
      }
    }
  }

  function inspect(point, start = false) {
    const {x, y, z} = point;
    if (![x, y, z].every(Number.isFinite)) throw new Error('Invalid waypoint');
    const hit = surfaces.below(x, z, y + (start ? step : halfHeight));
    const center = hit && index.has(hit.face) && y - hit.y <= halfHeight ? root(index.get(hit.face)) : null;
    const roots = new Set();
    if (center !== null) roots.add(center);
    if (!start) {
      const first = bucket(z - radius), last = bucket(z + radius);
      if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last)) throw new Error('Invalid waypoint');
      for (let band = first; band <= last; ++band) {
        for (const face of bands.get(band) ?? []) {
          if (face.minX > x + radius) break;
          if (band === Math.max(first, face.band) && gateIntersects(face, point, scratchA, scratchB)) {
            roots.add(root(face.id));
          }
        }
      }
    }
    return {center, roots};
  }

  function event({start, checkpoints, mode}) {
    if (!Array.isArray(checkpoints) || !checkpoints.length) throw new Error('Missing checkpoints');
    const origin = inspect(start, true);
    const gates = mode === 'circuit' ? [...checkpoints, start] : checkpoints;
    let previous = origin.roots, ordered = origin.center !== null;
    const legs = gates.map((point, i) => {
      const {center, roots} = inspect(point);
      const linked = [...previous].some(id => roots.has(id));
      const fromStart = roots.has(origin.center);
      // Pairwise connectivity alone can falsely switch floors at a gate
      // containing two independent components. Retain the initial component.
      ordered = ordered && fromStart;
      previous = roots;
      return {gate: i === checkpoints.length ? 'return' : i + 1, center: center !== null,
        supported: roots.size > 0, linked, fromStart, ordered};
    });
    return {start: origin.center !== null, complete: ordered, legs};
  }
  function component(face) { return index.has(face) ? root(index.get(face)) : null; }
  return {event, component, guide: navigation?.guide, connectedPath: navigation?.connectedPath,
    stats: {supportFaces: faces.length, components, pairs, clips}};
}

// This optional map aid traces connected surface triangles, not an AI
// racing line. It cannot establish turn radius, wheel or chassis clearance.
const distance = (a, b) => Math.hypot(a.x - b.x, a.z - b.z);
function center(poly, n) {
  const p = {x: 0, y: 0, z: 0};
  for (let i = 0; i < n; ++i) {
    p.x += poly[i].x / n;
    p.y += poly[i].y / n;
    p.z += poly[i].z / n;
  }
  return p;
}

// End on the selected deck within the gate, even for overhangs where
// driving directly to the recorded gate center would leave the road.
function endPoint(face, gate, a, b) {
  let n = clip(face.poly, a, 3, gate, 0, 1, 0, halfHeight);
  n = clip(a, b, n, gate, 0, -1, 0, halfHeight);
  if (!n) return null;
  let best = null, d = radius;
  if (Math.abs(height(face, gate) - gate.y) <= halfHeight &&
      [0, 1, 2].every(i => side(face, i, gate) >= 0)) {
    best = {x: gate.x, z: gate.z};
    d = 0;
  } else {
    for (let i = 0; i < n; ++i) {
      const p = b[i], q = b[(i + 1) % n];
      const dx = q.x - p.x, dz = q.z - p.z, l = dx * dx + dz * dz;
      const t = l ? Math.max(0, Math.min(1, ((gate.x - p.x) * dx + (gate.z - p.z) * dz) / l)) : 0;
      const point = {x: p.x + dx * t, z: p.z + dz * t};
      const r = distance(point, gate);
      if (r < d) {
        d = r;
        best = point;
      }
    }
  }
  if (!best) return null;
  // Inset from the triangle edge, staying strictly within the gate.
  const c = center(b, n);
  const t = Math.min(0.5, (radius - d) * 0.4 / Math.max(distance(c, best), 1e-9));
  best.x += t * (c.x - best.x);
  best.z += t * (c.z - best.z);
  best.y = height(face, best);
  return best;
}

// Accept a straight shortcut only if it crosses every intervening shared
// span in traversal order, leaving a half-width at both ends of each span.
function across(spans, i, j, width) {
  const from = spans[i].point, to = spans[j].point;
  const dx = to.x - from.x, dz = to.z - from.z;
  let last = 0;
  for (let k = i + 1; k < j; ++k) {
    const {left, right, length} = spans[k];
    const sx = right.x - left.x, sz = right.z - left.z;
    const det = dx * sz - dz * sx;
    if (Math.abs(det) < 1e-10) return false;
    const x = left.x - from.x, z = left.z - from.z;
    const t = (x * sz - z * sx) / det, u = (x * dz - z * dx) / det;
    const margin = 0.5 * width / length;
    if (t < last || t > 1 || u < margin || u > 1 - margin) return false;
    last = t;
  }
  return true;
}

// Reverse Dijkstra. Stop at the current vehicle face, continuing the same
// search if the driver leaves the suggested route. Refresh on a gate change.
function search(faces, edges, gate, width) {
  const heap = [], costs = new Float64Array(faces.length).fill(Infinity);
  const links = new Array(faces.length), settled = new Uint8Array(faces.length);
  function offer(id, cost, link) {
    if (cost >= costs[id]) return;
    costs[id] = cost;
    links[id] = link;
    let i = heap.length;
    while (i) {
      const p = (i - 1) >> 1;
      if (heap[p].cost <= cost) break;
      heap[i] = heap[p];
      i = p;
    }
    heap[i] = {id, cost};
  }
  function remove() {
    const first = heap[0], last = heap.pop();
    if (heap.length) {
      let i = 0;
      while (2 * i + 1 < heap.length) {
        let k = 2 * i + 1;
        if (k + 1 < heap.length && heap[k + 1].cost < heap[k].cost) ++k;
        if (last.cost <= heap[k].cost) break;
        heap[i] = heap[k];
        i = k;
      }
      heap[i] = last;
    }
    return first;
  }
  const a = buffer(), b = buffer();
  for (const face of faces) {
    if (!gateIntersects(face, gate, a, b)) continue;
    const point = endPoint(face, gate, a, b);
    if (point) offer(face.id, distance(face.center, point) + distance(point, gate), {point, next: -1});
  }
  return (id, origin) => {
    while (heap.length && !settled[id]) {
      const node = remove();
      if (settled[node.id]) continue;
      settled[node.id] = 1;
      for (const edge of edges[node.id]) {
        if (edge.length < width || settled[edge.next]) continue;
        offer(edge.next, node.cost + edge.cost, {...edge, next: node.id});
      }
    }
    if (!settled[id]) return null;
    const spans = [{point: origin}];
    for (let i = id; i !== -1; i = links[i].next) {
      if (spans.length === 512) return null;
      spans.push(links[i]);
    }
    const line = [origin];
    for (let i = 0; i < spans.length - 1;) {
      let j = Math.min(i + 12, spans.length - 1);
      while (j > i + 1 && !across(spans, i, j, width)) --j;
      line.push({...spans[j].point});
      i = j;
    }
    return line;
  };
}

function navigatorFor(faces, index, surfaces, minWidth) {
  for (const face of faces) face.center = center(face.poly, 3);
  let edges = faces.map(() => []), count = 0, key, trace;
  function connect(a, b, l, r, length) {
    if (++count > 200000) {
      edges = null;
      return;
    }
    const left = {...l}, right = {...r}, point = center([l, r], 2);
    point.y = (height(a, point) + height(b, point)) / 2;
    const cost = distance(a.center, point) + distance(b.center, point);
    edges[a.id].push({left, right, point, length, cost, next: b.id});
    edges[b.id].push({left, right, point, length, cost, next: a.id});
  }
  function connectedPath(pose, gate, width = minWidth) {
    const x = pose?.[9], y = pose?.[10], z = pose?.[11];
    if (!edges || ![x, y, z, gate?.x, gate?.y, gate?.z, width].every(Number.isFinite) ||
        width < minWidth) return null;
    const hit = surfaces.below(x, z, y + 0.01);
    if (!hit || Math.abs(y - hit.y) > 0.01 || !index.has(hit.face)) return null;
    const next = [gate.x, gate.y, gate.z, width].join(',');
    if (key !== next) {
      trace = search(faces, edges, gate, width);
      key = next;
    }
    return trace(index.get(hit.face), {x, y, z});
  }
  // A graph can cross under a ramp even though the motion center will
  // climb it. Sample the same uppermost support and vertical step as the
  // vehicle. Stop before a failed segment, never bridge the gap to a gate.
  const cells = new Map();
  function neighborhood(x, z) {
    if (!surfaces.near) return surfaces;
    const u = 16 * Math.floor(x / 16), v = 16 * Math.floor(z / 16);
    const key = u + ',' + v;
    if (!cells.has(key)) {
      if (cells.size >= 128) cells.delete(cells.keys().next().value);
      cells.set(key, surfaces.near(u + 8, v + 8, 8));
    }
    return cells.get(key);
  }
  function guide(pose, gate, width) {
    const path = connectedPath(pose, gate, width);
    if (!path) return null;
    const line = [path[0]];
    let y = path[0].y, left = 200, work = 500000, probes = 1024;
    for (let i = 1; i < path.length && left > 0; ++i) {
      const a = path[i - 1], b = path[i], length = distance(a, b);
      if (!length) continue;
      const span = Math.min(length, left), count = Math.ceil(span * 4);
      let point = a;
      for (let j = 1; j <= count; ++j) {
        const t = (j / count) * (span / length);
        const x = a.x + t * (b.x - a.x), z = a.z + t * (b.z - a.z);
        const local = neighborhood(x, z);
        work -= local.candidates ?? surfaces.triangles.length;
        if (--probes < 0 || work < 0) {
          if (point !== a) line.push(point);
          return line.length > 1 ? line : null;
        }
        const hit = local.below(x, z, y + step);
        if (!hit || y - hit.y > step || hit.normal[1] < 0.5) return line.length > 1 ? line : null;
        y = Math.fround(hit.y);
        point = {x, y, z};
      }
      if (i === path.length - 1 && span === length && Math.abs(gate.y - y) > halfHeight) break;
      line.push(point);
      left -= span;
    }
    return line.length > 1 ? line : null;
  }
  return {get connect() { return edges ? connect : null; }, guide, connectedPath};
}
