// Read a single installed map in place. Only the static world surface positions
// and a starting camera are used by the local development viewer.
import { openSync, closeSync, readSync } from 'node:fs';
import { join } from 'node:path';
import { installation, mapChecker, steamApps } from './inspect.mjs';

export function startView(entities) {
  const entity = entities.toString('latin1').match(/\{[^{}]*"classname"\s*"info_player_start"[^{}]*\}/i)?.[0];
  const vec = key => entity?.match(new RegExp('"' + key + '"\\s*"([^"]+)"'))?.[1].trim().split(/\s+/).map(Number);
  const pos = vec('origin');
  const ang = vec('angles');
  if (pos?.length !== 3 || !pos.every(Number.isFinite)) throw Error('Starting camera unavailable');
  return [...pos, ang?.[1] || 0, ang?.[0] || 0];
}

export function worldGeometry({ vertices, edges, surface, faces, models, materials }) {
  for (const [bytes, stride] of [[vertices,12],[edges,4],[surface,4],[faces,56],[models,48],[materials,72]]) {
    if (!bytes.length || bytes.length % stride) throw Error('Unexpected BSP element size');
  }
  const first = models.readInt32LE(40), count = models.readInt32LE(44);
  if (first < 0 || count <= 0 || first + count > faces.length/56) throw Error('Invalid world face range');
  // Each directed surface edge identifies the next vertex of a convex face.
  const point = i => {
    const side = surface.readInt32LE(i * 4);
    return edges.readUInt16LE(Math.abs(side) * 4 + (side < 0 ? 2 : 0)) * 12;
  };
  const points = [];
  for (let i=first; i<first+count; i++) {
    const offset = i*56;
    const material = faces.readInt16LE(offset + 10);
    if (material < 0 || (materials.readUInt32LE(material*72 + 64) & 0x86)) continue; // sky or nodraw
    const start = faces.readInt32LE(offset + 4), n = faces.readInt16LE(offset + 8);
    if (start < 0 || n < 0 || start+n > surface.length/4) throw Error('Invalid surface range');
    if (points.length + n*9 > 6_000_000) throw Error('World exceeds preview budget');
    for (let j = 1; j+1 < n; j++) {
      for (const v of [point(start), point(start+j), point(start+j+1)]) {
        for (let k=0; k<3; k++) {
          const value = vertices.readFloatLE(v + k*4);
          if (!Number.isFinite(value)) throw Error('Invalid vertex');
          points.push(value);
        }
      }
    }
  }
  if (!points.length) throw Error('No visible world faces');
  return new Float32Array(points);
}

export function readMap(apps, name, consume, check = mapChecker()) {
  if (!/^sp_[a-z0-9_]+\.bsp$/.test(name)) throw Error('Invalid campaign map');
  const file = join(apps,'common/Portal 2/portal2/maps',name);
  const map = check(file);
  const fd = openSync(file, 'r');
  try {
    const read = (offset, length) => {
      if (length > 32*1024*1024 || offset+length > map.bytes) throw Error('Invalid BSP bounds');
      const block = Buffer.alloc(length);
      if (readSync(fd,block,0,length,offset)!==length) throw Error('Short BSP read');
      return block;
    };
    const header = read(0,1036);
    function lump(i) {
      if (!Number.isInteger(i) || i<0 || i>=64) throw Error('Invalid BSP section');
      const offset=header.readUInt32LE(8 + i*16), length=header.readUInt32LE(12 + i*16);
      if (header.readUInt32LE(20 + i*16)) throw Error('Compressed BSP section ' + i);
      return read(offset,length);
    }
    return consume(lump);
  } finally { closeSync(fd); }
}

export function openingWorld(apps = steamApps, name='sp_a1_intro1.bsp') {
  const steam = installation(apps);
  if (steam.status !== 'installed') throw Error('Wait for Steam to finish installing Portal 2.');
  return readMap(apps,name,lump=>{
    const camera=startView(lump(0));
    const faces=lump(7);
    const positions=worldGeometry({
      vertices:lump(3),edges:lump(12),surface:lump(13),faces:faces.length?faces:lump(58),
      models:lump(14),materials:lump(6)
    });
    return { camera, positions };
  });
}
