// Render-only PKG3 geometry for verified, unrotated 0x100 INST records.
// Collision data stays in instance.mjs. Do not render a BND as if it were
// the visual model, or add the package's offset to the translation twice.
import {directory, decodeStaticMesh} from './vehiclemesh.mjs';
import {vehicleMaterials} from './materials.mjs';
import {instructions} from './surfaces.mjs';

const levels = ['H', 'M', 'L', 'VL'];
const maxBytes = 8 * 1024 * 1024;
const maxFile = 1024 * 1024;
const namePattern = /^[a-z0-9_-]{1,126}$/i;

function matches(view, origin) {
  if (!view || view.byteLength !== 12) return false;
  return origin.every((n,i) => n === view.getFloat32(4*i,true));
}

// World-space packages without a separate MTX are accepted only when
// their geometry independently agrees with two distinct perimeter XYZs.
// Round for comparison at the authored map precision, never for drawing.
function anchored(city, room, positions) {
  const key = (v,i) => [0,1,2].map(j => Math.round(v[i+j] * 1000)).join(',');
  const anchors = new Set();
  if (!room.perimeter || !city.vertices) return false;
  for (const id of room.perimeter) {
    if (!Number.isInteger(id) || id < 0 || 3*id+2 >= city.vertices.length) return false;
    anchors.add(key(city.vertices,3*id));
  }
  let hits = 0;
  for (let i=0; i<positions.length; i+=3)
    if (anchors.delete(key(positions,i)) && ++hits === 2) return true;
  return false;
}

// A few placed objects retain their model-file pivot as the PKG offset
// and optional MTX anchor. Accept the literal INST translation only if its
// visual mesh independently meets ground geometry at three distinct XYZs
// spanning an area. Never translate a model to fit nearby coordinates.
const ground = new Set(['road','sidewalk','strip','crosswalk','intersection','fan','divided']);

function corroborated(city, room, positions, origin, pivot, budget) {
  if (!room.attributes?.length || room.attributes.length>65536) return false;
  const ids = new Set();
  for (const op of instructions(city,room)) {
    if (!ground.has(op.kind)) continue;
    for (const i of op.indices) ids.add(i);
    if (ids.size > 4096) return false;
  }
  // Bound the total search cost across the entire archive, including
  // alternate interpretations tested to rule out ambiguous placements.
  const cost = ids.size * positions.length;
  if (ids.size<3 || cost>budget.left) return false;
  budget.left -= cost;
  const v=city.vertices;
  function supported([tx,ty,tz]) {
    let a,b;
    for (const id of ids) {
      const x=v[id*3], y=v[id*3+1], z=v[id*3+2];
      for (let j=0; j<positions.length; j+=3) {
        const dx=positions[j]+tx-x, dy=positions[j+1]+ty-y, dz=positions[j+2]+tz-z;
        if (!(dx*dx+dy*dy+dz*dz < 1e-6)) continue;
        if (!a) a=[x,z];
        else if (!b) {
          if (Math.hypot(x-a[0],z-a[1])>0.01) b=[x,z];
        } else {
          const ux=b[0]-a[0], uz=b[1]-a[1];
          const span=Math.max(Math.hypot(ux,uz),Math.hypot(x-a[0],z-a[1]));
          if (Math.abs(ux*(z-a[1])-uz*(x-a[0])) > 0.01*span) return true;
        }
        break;
      }
    }
    return false;
  }
  return supported(origin) && !supported(pivot) &&
    (pivot.every(n => n===0) || !supported(origin.map((n,i) => n+pivot[i])));
}

function candidate(bytes, room, origin, city, matrix, budget) {
  const members = directory(bytes);
  const off=members.get('offset');
  if (off?.byteLength!==12) return null;
  const pivot=[0,4,8].map(i=>off.getFloat32(i,true));
  if (!pivot.every(Number.isFinite)) return null;
  if (matrix ? !matches(matrix,pivot) : pivot.some(n=>n!==0)) return null;
  const direct=matches(off,origin);
  const styles = vehicleMaterials(bytes);
  if (styles.length !== 1) return null;
  const materials = styles[0];
  for (const part of levels) {
    if (!members.has(part)) continue;
    let mesh;
    try { mesh = decodeStaticMesh(bytes,part); }
    catch { continue; } // An independently valid lower level may still exist.
    if (!mesh.uvs || mesh.uvs.some(n => !Number.isFinite(n) || Math.abs(n)>65536) ||
        mesh.groups.some(g => g.material >= materials.length)) continue;
    const [x,,z] = origin;
    // Several nonempty rooms reference models on another part of the map.
    // An origin match alone cannot justify drawing those remote placements.
    if (!(x+mesh.max[0] >= room.minX && x+mesh.min[0] <= room.maxX &&
          z+mesh.max[2] >= room.minZ && z+mesh.min[2] <= room.maxZ)) return null;
    if (!direct) {
      if (!corroborated(city,room,mesh.positions,origin,pivot,budget)) return null;
    } else if (!matrix && !anchored(city,room,mesh.positions)) return null;
    return {mesh,materials};
  }
  return null;
}

export async function landmarkPlacements(core, entries, city, active = () => true) {
  if (!core?.files || !Array.isArray(entries) || entries.length>32768 ||
      !city?.rooms || !active()) return [];
  const files = new Map();
  for (const f of core.files) {
    const key = f.name.replaceAll('\\','/').toLowerCase();
    if (/^geometry\/[a-z0-9_-]{1,126}(?:\.pkg|_\(null\)\.mtx)$/.test(key))
      files.set(key,files.has(key) ? null : f);
  }
  let remaining = maxBytes, vertices = 0, indices = 0;
  async function read(file,limit) {
    if (!file || !Number.isSafeInteger(file.size) || file.size <= 0 ||
        !Number.isSafeInteger(file.stored ?? file.size) || (file.stored ?? file.size) <= 0 ||
        file.size>limit || (file.stored ?? file.size)>maxFile || file.size>remaining) return null;
    remaining -= file.size;
    const data = await core.read(file.name);
    return data instanceof Uint8Array && data.byteLength===file.size ? data : null;
  }
  const result = [], budget = {left: 4000000};
  for (const entry of entries) {
    if (!active()) return [];
    if (remaining<=0 || result.length>=512) break;
    const {name,values,flags,room,compact} = entry;
    const area = city.rooms[room];
    if (!area || !Number.isInteger(room) || room<=0 || flags!==0x100 || !compact ||
        typeof name!=='string' || !namePattern.test(name) || values?.length!==5 ||
        values[0]!==1 || values[1]!==0 || !values.every(Number.isFinite)) continue;
    const root = 'geometry/'+name.toLowerCase();
    const matrix = root+'_(null).mtx';
    const origin = values.slice(2);
    const hasMatrix = files.has(matrix);
    try {
      let anchor=null;
      if (hasMatrix) {
        const mtx = await read(files.get(matrix),48);
        if (!active()) return [];
        if (mtx?.byteLength!==48) continue;
        anchor=new DataView(mtx.buffer,mtx.byteOffset+36,12);
      }
      const bytes = await read(files.get(root+'.pkg'),maxFile);
      if (!active()) return [];
      if (!bytes) continue;
      const model = candidate(bytes,area,origin,city,anchor,budget);
      if (!model) continue;
      vertices += model.mesh.positions.length/3;
      indices += model.mesh.indices.length;
      if (vertices>131072 || indices>393216) break;
      result.push({...model,room,name,values:[1,0,0,0,1,0,0,0,1,...origin]});
    } catch {
      // Optional art must not prevent loading the rest of the selected city.
    }
  }
  return active() ? result : [];
}
