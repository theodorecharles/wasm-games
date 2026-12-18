// The supplied city/*.sky selects one PKG3. Its H packet uses FVF 0x102
// (XYZ and UV, no normals), with a single material and a zero local offset.
import {directory} from './vehiclemesh.mjs';
import {vehicleMaterials} from './materials.mjs';
import {loadCityImages} from './facades.mjs';

function check(ok) {
  if (!ok) throw new Error('Unsupported sky dome');
}

async function read(core, path, limit) {
  const files = core.files.filter(f => f.name.toLowerCase() === path);
  check(files.length === 1);
  const [file] = files;
  check(file.size > 0 && file.size <= limit && file.stored <= limit);
  const bytes = await core.read(file.name);
  check(bytes.length === file.size);
  return bytes;
}

function geometry(bytes) {
  const pkg = directory(bytes), view = pkg.get('H'), offset = pkg.get('offset');
  check(offset?.byteLength===12 && [0,4,8].every(i=>offset.getFloat32(i,true)===0));
  check(view?.byteLength >= 40);
  const u32 = i => view.getUint32(i,true), f32 = i => view.getFloat32(i,true);
  const vertices = u32(4), count = u32(8);
  check(u32(0)===1 && u32(12)===1 && u32(16)===0x102 && u32(20)===1 &&
    u32(24)===0 && u32(28)===3 && u32(32)===vertices);
  check(vertices>=3 && vertices<=4096 && count>0 && count%3===0 &&
    40+20*vertices+2*count===view.byteLength && u32(36+20*vertices)===count);
  const positions = new Float32Array(vertices*3), uvLayers = new Float32Array(vertices*3);
  const indices = new Uint32Array(count);
  for (let i=0; i<vertices; ++i) {
    const p = 36+i*20;
    const x = f32(p), y = f32(p+4), z = f32(p+8), u = f32(p+12), v = f32(p+16);
    check([x,y,z,u,v].every(Number.isFinite) && Math.hypot(x,y,z)>0 && y>=-0.001 &&
      Math.abs(u)<=64 && v>=-0.001 && v<=1.001);
    positions.set([x,y,z],i*3);
    uvLayers.set([u,v,0],i*3);
  }
  for (let i=0; i<count; ++i) {
    const n = view.getUint16(40+vertices*20+2*i,true);
    check(n<vertices);
    indices[i] = n;
  }
  return {positions,uvLayers,indices};
}

// Fog-table row order is morning/noon/evening/night, each with
// clear/cloudy/foggy/rainy variants. Require the selected shader reference
// itself to agree with the city and both fields. No nearest-name matching.
export async function loadSky(core, archive, event, skill, active = () => true) {
  if (!archive || !active()) return null;
  try {
    const {city} = event;
    check(city==='london' || city==='sf');
    check(skill===undefined || skill==='amateur' || skill==='pro');
    const {timeOfDay,weather} = event[skill ?? 'amateur'];
    check([timeOfDay,weather].every(n=>Number.isInteger(n) && n>=0 && n<4));
    const data = await read(core,'city/'+city+'.sky',256);
    if (!active()) return null;
    const [model,...params] = new TextDecoder().decode(data).trim().toLowerCase().split(/\s+/);
    // The three settings lack an implementation in OpenMM2 lvlSky. Keep
    // static authored XYZ and UV instead of guessing a spin or vertical bias.
    check(model===(city==='sf'?'sky_dome':'sky_dome_l') && params.length===3 &&
      params.every(s=>Number.isFinite(Number(s))));
    const bytes = await read(core,'geometry/'+model+'.pkg',256*1024);
    if (!active()) return null;
    const styles = vehicleMaterials(bytes);
    check(styles.length===16 && styles.every(row=>row.length===1));
    const key = styles[4*timeOfDay+weather][0]?.toLowerCase();
    const suffix = 'cpfr'[weather] + 'andm'[timeOfDay];
    check(key===(city==='sf'?'sky_'+suffix+'_f':'skylondon_'+suffix+'_l'));
    const mesh = geometry(bytes);
    const images = await loadCityImages(archive,new Set([key]),active);
    if (!active() || !images?.has(key)) return null;
    const image = images.get(key);
    const {width,rgba,environment} = image[0];
    check((environment & 0x10001)===0x10000);
    // V=0 is the authored horizon. Continue its mean color into the clear
    // buffer below the dome rim, without fabricating lower geometry.
    const horizon = [0,0,0];
    for (let i=0; i<width; ++i)
      for (let k=0; k<3; ++k) horizon[k] += rgba[4*i+k]/(255*width);
    return {...mesh,horizon,groups:[{first:0,count:mesh.indices.length,images:[image]}]};
  } catch {
    // A malformed optional city sky must not stop the session.
    return null;
  }
}
