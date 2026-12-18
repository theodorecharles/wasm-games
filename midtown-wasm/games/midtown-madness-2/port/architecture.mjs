// Render-only static props. The supplied INST placement and PKG mesh are
// authoritative. Never extend a facade, cap the street, or add collision.
import {landmarkPlacements} from './landmarks.mjs';
import {decodeInstances} from './instance.mjs';
import {decodeStaticMesh, directory} from './vehiclemesh.mjs';
import {vehicleMaterials} from './materials.mjs';
import {batchCityRows, loadCityImages, loadFacades} from './facades.mjs';

const maxFile = 2 * 1024 * 1024;
const maxVertices = 160000, maxIndices = 460800;
const limit = 0.001; // same precision as the supplied room coordinates
const usable = f => f && f.size > 0 && f.size <= maxFile && (f.stored ?? f.size) <= maxFile;

// Both compact (two horizontal coefficients) and complete Matrix34
// records occur. A storefront's positive local X follows a room edge.
// Test both ends of the mesh width on a single segment. Multiple narrow
// storefronts may cover different parts of a longer edge.
function placement(entry, mesh, segments, v) {
  let m = entry.values;
  if (entry.compact) {
    const [c,s,x,y,z] = m;
    m = [c,0,s, 0,1,0, -s,0,c, x,y,z];
  }
  const [a,b,c,d,e,f,g,h,i,x,y,z] = m;
  if (b || d || f || h || !(e > 0 && e <= 8 && a*i > c*g) ||
      Math.hypot(a,c)>8 || Math.hypot(g,i)>8 || Math.abs(y)>10000) return null;
  const width = mesh.max[0]-mesh.min[0];
  if (!(width>0 && width<=256)) return null;
  for (const edge of segments) {
    const ax=v[edge.a*3], az=v[edge.a*3+2];
    const dx=v[edge.b*3]-ax, dz=v[edge.b*3+2]-az;
    const length2=dx*dx+dz*dz;
    function onLine(px,pz) {
      const offsetX=px-ax, offsetZ=pz-az;
      const t=Math.max(0,Math.min(1,(offsetX*dx+offsetZ*dz)/length2));
      return Math.hypot(offsetX-dx*t,offsetZ-dz*t)<=limit;
    }
    if (onLine(x,z) && onLine(x+a*width,z+c*width)) return m;
  }
  return null;
}

function model(bytes) {
  const files=directory(bytes), offset=files.get('offset');
  if (offset && (offset.byteLength!==12 ||
      [0,4,8].some(pos=>offset.getFloat32(pos,true)!==0))) return null;
  const rows=vehicleMaterials(bytes);
  for (const part of ['H','M','L','VL']) {
    if (!files.has(part)) continue;
    try {
      const mesh=decodeStaticMesh(bytes,part);
      if (mesh.groups.some(group=>group.material>=rows[0].length)) continue;
      if (!mesh.uvs?.every(v=>Math.abs(v)<=1024) || !mesh.positions.every(v=>Math.abs(v)<=512)) continue;
      return {mesh,rows};
    } catch {
      // A few SF parts contain invalid normals. Try the next supplied LOD.
    }
  }
  return null;
}

export async function storefrontPlacements(core, entries, city, walls, active = () => true) {
  const edges=new Map(), files=new Map();
  for (const s of walls.segments) {
    if (s.kind!=='boundary') continue;
    if (!edges.has(s.room)) edges.set(s.room,[]);
    edges.get(s.room).push(s);
  }
  for (const file of core.files) {
    const key=/^geometry\/([a-z]w_[a-z0-9_]+)\.pkg$/i.exec(file.name)?.[1].toLowerCase();
    if (key) files.set(key,files.has(key)?null:file);
  }
  const placed=[], models=new Map();
  let remaining=8*1024*1024, checks=1000000, vertices=0, indices=0;
  for (const entry of entries) {
    if (!active()) return null;
    const segments=edges.get(entry.room);
    if (!segments || entry.flags>=128) continue;
    const key=entry.name.toLowerCase(), file=files.get(key);
    if (!usable(file)) continue;
    if (!models.has(key)) {
      if (models.size>=256 || file.size>remaining) continue;
      remaining-=file.size;
      models.set(key,null);
      try {
        const bytes=await core.read(file.name);
        if (!active()) return null;
        if (bytes.length===file.size) models.set(key,model(bytes));
      } catch {
        // Missing or unsupported optional packages leave the original PSDL.
      }
    }
    const source=models.get(key);
    if (!source) continue;
    const {mesh,rows}=source;
    if ((checks-=segments.length)<0) break;
    const values=placement(entry,mesh,segments,city.vertices);
    if (!values) continue;
    vertices+=mesh.positions.length/3;
    indices+=mesh.indices.length;
    if (vertices>maxVertices || indices>maxIndices) break;
    // Preserve the actual geometry if no matching material row exists.
    placed.push({mesh,materials:rows[entry.flags] ?? [],values,entry});
  }
  return placed;
}

// Per-packet vertex ranges in FVF 0x112 are disjoint. Transform one vertex
// block per occurrence and move only index ranges when grouping textures.
// Inverse transpose normals retain the local shape on nonuniform scales.
function transform({mesh,values:m}, positions,normals,uvLayers,base) {
  const [a,b,c,d,e,f,g,h,i,x,y,z]=m;
  const ax=e*i-f*h, ay=f*g-d*i, az=d*h-e*g;
  const bx=h*c-i*b, by=i*a-g*c, bz=g*b-h*a;
  const cx=b*f-c*e, cy=c*d-a*f, cz=a*e-b*d;
  if (!(a*ax+b*ay+c*az>0)) throw Error('Invalid building transform');
  for (let k=0;k<mesh.positions.length;k+=3) {
    const p=base*3+k;
    const u=mesh.positions[k], v=mesh.positions[k+1], w=mesh.positions[k+2];
    positions[p]=x+a*u+d*v+g*w;
    positions[p+1]=y+b*u+e*v+h*w;
    positions[p+2]=z+c*u+f*v+i*w;
    const r=mesh.normals[k], s=mesh.normals[k+1], t=mesh.normals[k+2];
    const nx=ax*r+bx*s+cx*t, ny=ay*r+by*s+cy*t,nz=az*r+bz*s+cz*t;
    const length=Math.hypot(nx,ny,nz) || 1;
    normals[p]=nx/length;
    normals[p+1]=ny/length;
    normals[p+2]=nz/length;
    uvLayers[p]=mesh.uvs[2*k/3];
    uvLayers[p+1]=mesh.uvs[2*k/3+1];
  }
}

async function addMeshes(scene,placed,archive,active,category) {
  if (!placed?.length) return scene;
  const rows=[],stats={...scene.stats,[category]:placed.length, textured:0};
  let vertices=0,elements=0;
  for (const item of placed) {
    const {mesh,materials}=item;
    vertices+=mesh.positions.length/3;
    elements+=mesh.indices.length;
    if (vertices>maxVertices || elements>maxIndices) return scene;
    for (const {firstIndex,indexCount,material} of mesh.groups) {
      const key=materials[material]?.toLowerCase() ?? null;
      rows.push({key,item,firstIndex,count:indexCount});
    }
  }
  const images=await loadCityImages(archive,new Set(rows.map(row=>row.key).filter(Boolean)),active);
  if (!images || !active()) return null;
  const {count,groups}=batchCityRows(rows,images,stats);
  const start=scene.positions.length;
  const positions=new Float32Array(start+3*vertices), normals=new Float32Array(positions.length);
  const uvLayers=new Float32Array(positions.length), indices=new Uint32Array(scene.indices.length+count);
  positions.set(scene.positions);
  normals.set(scene.normals);
  uvLayers.set(scene.uvLayers);
  indices.set(scene.indices);
  let base=start/3,previous;
  for (const {item,group,layer,firstIndex,count} of rows) {
    if (item!==previous) {
      if (previous) base+=previous.mesh.positions.length/3;
      transform(item,positions,normals,uvLayers,base);
      previous=item;
    }
    for (let j=firstIndex;j<firstIndex+count;j++) {
      const vertex=base+item.mesh.indices[j];
      uvLayers[3*vertex+2]=layer;
      indices[scene.indices.length+group.next++]=vertex;
    }
  }
  for (const group of groups) {
    group.first+=scene.indices.length;
    delete group.next;
  }
  if (!positions.every(Number.isFinite) || !normals.every(Number.isFinite) || !uvLayers.every(Number.isFinite)) return scene;
  stats.textures+=images.size;
  stats.textured+=scene.stats.textured;
  return {positions,normals,uvLayers,indices,groups:scene.groups.concat(groups),stats};
}

export async function loadArchitecture(city,walls,archive=null,active=()=>true,core=null,name='') {
  let scene=await loadFacades(city,walls,archive,active);
  if (!active()) return null;
  if (!scene || !core || !['london','sf'].includes(name)) return scene;
  const files=core.files.filter(file=>file.name.toLowerCase()==='city/'+name+'.inst');
  if (files.length!==1 || !usable(files[0])) return scene;
  try {
    const records=decodeInstances(await core.read(files[0].name));
    if (!active()) return null;
    const facings=await storefrontPlacements(core,records,city,walls,active);
    if (!active()) return null;
    scene=await addMeshes(scene,facings,archive,active,'storefronts');
    if (!scene || !active()) return null;
    const landmarks=await landmarkPlacements(core,records,city,active);
    if (!active()) return null;
    scene=await addMeshes(scene,landmarks,archive,active,'landmarks');
    // Hide only the flat visualisation of a bound with its own placed
    // package, in this room. Never mutate city or its support geometry.
    if (scene?.stats.landmarks) {
      const covered=new Set(landmarks.map(item=>item.room+'/'+item.name.toLowerCase()));
      scene.hiddenBounds=new Set((city.instanceTriangles ?? [])
        .filter(face=>covered.has(face.room+'/'+face.instance.toLowerCase()))
        .map(face=>face.room+'/'+face.instance));
    }
  } catch {
    // Preserve existing PSDL panels on unsupported optional INST records.
  }
  return active()?scene:null;
}
