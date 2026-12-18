// Render-only interpretation of the supplied PSD0 v2 wall records.
// Keep their geometry separate from the support surface and collision index.
import {textureLevels} from './texture.mjs';

const maxPanels = 65536;
const maxImages = 320;
const maxBytes = 12 * 1024 * 1024;
const signed = n => n << 16 >> 16;
const pair = ({a,b,room}) => room * 4294967296 + Math.min(a,b) * 65536 + Math.max(a,b);

// Prefer authored heights to guessed storey counts. Two height references
// delimit a facade band. Slivers use one height and a scale reference.
// Neither the wall-map code nor the texture origin survives in psdl.cpp.
// Signed repeats follow the height order, and the top row starts at V = 0.
function panels(city, walls, stats) {
  const {heights: h, vertices: v, textures} = city;
  const rows = [], edges = new Set();
  for (const s of walls.segments) if (s.kind === 'boundary') edges.add(pair(s));
  for (const s of walls.segments) {
    const {a, b, kind, texture, parameters: p} = s;
    if (kind !== 'facade' && kind !== 'sliver') continue;
    if (!edges.has(pair(s)) || p?.length !== (kind === 'facade' ? 4 : 2)) {
      ++stats.skipped;
      continue;
    }
    const ax = v[a*3], az = v[a*3+2], bx = v[b*3], bz = v[b*3+2];
    const length = Math.hypot(bx-ax, bz-az);
    const first = h[p[0]], second = h[p[1]];
    let a0, b0, top, u, va, vb;
    if (kind === 'facade') {
      a0 = b0 = Math.min(first, second);
      top = Math.max(first, second);
      u = signed(p[2]) || 1;
      va = vb = Math.abs(signed(p[3])) || 1;
    } else {
      a0 = v[a*3+1];
      b0 = v[b*3+1];
      top = first;
      u = length * second;
      va = (top-a0) * second;
      vb = (top-b0) * second;
    }
    // A lower edge that crosses the top plane has no unambiguous extent.
    if (![a0,b0,top,length,u,va,vb].every(Number.isFinite) ||
        !length || !u || Math.abs(u)>1024 || va>1024 || vb>1024 ||
        top < Math.max(a0,b0) || top <= Math.min(a0,b0)) {
      ++stats.skipped;
      continue;
    }
    if (rows.length >= maxPanels) return null;
    const name = textures[texture];
    const key = typeof name === 'string' && /^[a-z0-9_]{1,128}$/i.test(name) ? name.toLowerCase() : null;
    const count = (top > a0 ? 3 : 0) + (top > b0 ? 3 : 0);
    rows.push({ax,az,bx,bz,a0,b0,top,u,va,vb,key,length,count});
    ++stats[kind];
  }
  return rows;
}

// The two water selectors include literal frame numbers in the supplied
// PSD0. Only those exact stems can use a hyphen in this city-image loader.
export function isWaterFrame(key) {
  return key === 's_ocean-0007' || key === 's_thames-0009';
}

// Exact local TEX stems only. One missing or damaged texture leaves only
// those surfaces shaded. Retain the supplied mipmaps and cap total RGBA size.
export async function loadCityImages(archive, names, active) {
  const loaded = new Map();
  if (!archive) return loaded;
  if (names.size > maxImages) return loaded;
  const entries = new Map();
  for (const file of archive.files) {
    const key = /^texture\/([a-z0-9_-]{1,128})\.tex$/i.exec(file.name)?.[1].toLowerCase();
    if (!key || (key.includes('-') && !isWaterFrame(key))) continue;
    if (names.has(key)) entries.set(key, entries.has(key) ? null : file);
  }
  let remaining = maxBytes;
  for (const [key,file] of entries) {
    if (!active()) return null;
    if (!file || !(file.size >= 14 && file.size <= 512*1024 && file.stored <= 512*1024)) continue;
    try {
      const bytes = await archive.read(file.name);
      if (!active()) return null;
      if (bytes.byteLength !== file.size) continue;
      const header = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      const w = header.getUint16(0,true), height = header.getUint16(2,true);
      if (w > 256 || height > 256 || 4*w*height > remaining) continue;
      const image = textureLevels(bytes);
      const bytesUsed = image.reduce((sum,level) => sum + level.rgba.byteLength,0);
      if (bytesUsed > remaining) continue;
      loaded.set(key,image);
      remaining -= bytesUsed;
    } catch {
      // A corrupt optional TEX must not prevent the selected car from starting.
    }
  }
  return loaded;
}

// Batch by dimensions, addressing and mip count. Each batch fits the
// minimum 256 array layers guaranteed by WebGL2. One slot per original TEX.
export function batchCityRows(rows,images,stats) {
  const layers = new Map(), buckets = new Map(), groups = [];
  for (const row of rows) {
    const image = images.get(row.key);
    let group, layer = 0;
    if (image) {
      ++stats.textured;
      if (!layers.has(image)) {
        const {width,height,environment} = image[0];
        const key = [width,height,image.length,environment & 0x10001].join('/');
        let packed = buckets.get(key);
        if (!packed || packed.images.length === 256) {
          packed = {first:0,count:0,images:[]};
          buckets.set(key,packed);
          groups.push(packed);
        }
        layers.set(image,{group:packed,layer:packed.images.length});
        packed.images.push(image);
      }
      ({group,layer} = layers.get(image));
    } else {
      if (!buckets.has(null)) {
        const flat = {first:0,count:0,images:[]};
        buckets.set(null,flat);
        groups.push(flat);
      }
      group = buckets.get(null);
    }
    row.group = group;
    row.layer = layer;
    group.count += row.count;
  }
  let count = 0;
  for (const group of groups) {
    group.first = group.next = count;
    count += group.count;
  }
  return {count,groups};
}

export async function loadFacades(city, walls, archive = null, active = () => true) {
  if (!city?.heights || !city?.textures || !walls?.segments?.length || !active()) return null;
  const stats = {facade:0, sliver:0, skipped:0, textures:0, textured:0};
  const rows = panels(city,walls,stats);
  if (!rows?.length) return null;
  const names = new Set(rows.map(r => r.key).filter(Boolean));
  const images = await loadCityImages(archive,names,active);
  if (!images || !active()) return null;
  stats.textures = images.size;
  const {count,groups} = batchCityRows(rows,images,stats);
  const positions = new Float32Array(rows.length * 12);
  const normals = new Float32Array(positions.length);
  const uvLayers = new Float32Array(positions.length);
  const indices = new Uint32Array(count);
  for (let i = 0; i < rows.length; ++i) {
    const {ax,az,bx,bz,a0,b0,top,u,va,vb,group,layer,length} = rows[i];
    const k = i*12, first = i*4;
    positions.set([ax,a0,az, bx,b0,bz, ax,top,az, bx,top,bz], k);
    for (let j = k; j < k+12; j+=3) {
      normals[j] = (az-bz)/length;
      normals[j+2] = (bx-ax)/length;
    }
    uvLayers.set([0,va,layer, u,vb,layer, 0,0,layer, u,0,layer], k);
    if (top>a0) {
      indices.set([first,first+1,first+2],group.next);
      group.next += 3;
    }
    if (top>b0) {
      indices.set([first+1,first+3,first+2],group.next);
      group.next += 3;
    }
  }
  for (const g of groups) delete g.next;
  return {positions,normals,uvLayers,indices,groups,stats};
}
