// Render-only UVs for existing PSD0 surface triangles. ArcMap is declared
// in OpenMM2 src/city/psdl.h but its implementation is absent.
import {instructions} from './surfaces.mjs';
import {batchCityRows, isWaterFrame, loadCityImages} from './facades.mjs';

function material(textures, face) {
  const {texture, surface} = face;
  if (!texture || !textures[texture] || face.instance || surface === 'roof' || surface === 'median') return null;
  // The selectors are triplets. Require the matching pavement or crossing
  // stem before using a neighbouring slot. A road's third slot can be an LOD.
  const shift = surface === 'sidewalk' ? 1 : surface === 'crosswalk' ? 2 : 0;
  const key = textures[texture + shift]?.toLowerCase();
  // Use the exact referenced frame on ground fans. No animation timing
  // survives here, so never search for a nearby frame or infer a sequence.
  if (surface === 'ground' && isWaterFrame(key)) return key;
  if (!key || !/^[a-z0-9_]{1,128}$/.test(key)) return null;
  if (shift === 1) return key.startsWith('swalk_') ? key : null;
  if (shift === 2) return key.startsWith('rxwalk') ? key : null;
  // Some fans retain the preceding window or door selector. Never stretch
  // a facade across the floor. Skip unresolved selectors.
  return /^(?:r[0-9_]|rinter_|rfwy_|s_|nl_coitrock_|sw_roof_)/.test(key) ? key : null;
}

// Traverse faces in buildSurfaces order. Match room, record and all three
// vertex IDs so collapsed triangles and omitted remote anchors stay omitted.
function mapRows(city, faces, images) {
  const v = city.vertices, rows = [];
  let cursor = 0;
  for (const room of city.rooms.slice(1)) {
    for (const op of instructions(city,room)) {
      const {kind,indices:id,texture,offset} = op;
      const first = cursor;
      while (faces[cursor]?.room === room.id && faces[cursor].offset === offset) ++cursor;
      if (first === cursor) continue;
      let next = first;
      const planar = kind === 'fan' || kind === 'intersection' ||
        (kind === 'strip' && city.textures[texture]?.toLowerCase().startsWith('s_'));
      function add(face, uv) {
        const key = material(city.textures,face);
        const image = images.get(key);
        if (!image || !uv.every(n => Number.isFinite(n) && Math.abs(n) <= 65536)) return;
        // A clamped lane TEX cannot cover an arbitrary planar fan. Nor can
        // a clamped S axis repeat down a road (T on a crossing).
        const clamp = image[0].environment;
        const repeat = planar ? 0x10001 : kind === 'crosswalk' ? 0x10000 : 1;
        if (clamp & repeat) return;
        rows.push({face,key,uv,count:3});
      }
      if (planar) {
        for (let i = first; i < cursor; ++i) {
          const face = faces[i];
          if (face.texture !== texture) continue;
          // Project adjacent fans and verges in the same world coordinates. The eight
          // metre tile size is approximate, including on sloping terrain.
          const {a,b,c} = face;
          add(face,[v[a*3]/8,v[a*3+2]/8, v[b*3]/8,v[b*3+2]/8, v[c*3]/8,v[c*3+2]/8]);
        }
        continue;
      }

      function strip(stride, col, surface, start=0, end=1) {
        function triangle(a,b,c,uv) {
          const face = faces[next];
          if (next >= cursor || face.texture !== texture || face.surface !== surface ||
              face.a !== id[a] || face.b !== id[b] || face.c !== id[c]) return;
          ++next;
          add(face,uv);
        }
        // Road TEX is periodic along S and its lane markings run across
        // successive T rows. Use the paired edge arc lengths on bends.
        const split = stride === 6 && surface === 'road';
        const distance = (a,b) => {
          const i = id[a]*3, j = id[b]*3;
          return Math.hypot(v[j]-v[i], v[j+1]-v[i+1], v[j+2]-v[i+2]);
        };
        const width = i => split ? distance(i+1,i+2)+distance(i+3,i+4) : distance(i+col,i+col+1);
        const edge = i => distance(i,i+stride);
        let u = 0;
        for (let i=0; i+stride < id.length; i+=stride) {
          const a = i+col, b = a+stride;
          const length = split ? (edge(i+1)+edge(i+2)+edge(i+3)+edge(i+4))/4 : (edge(a)+edge(a+1))/2;
          const span = (width(i)+width(i+stride))/2;
          const u1 = u + (span > 0 ? length/span : 0);
          // Crossing stripes run between pavements. Their paired vertices
          // bound the short side along the traffic direction (TEX S).
          if (kind === 'crosswalk') {
            triangle(a,b,a+1,[0,u, 0,u1, 1,u]);
            triangle(b,b+1,a+1,[0,u1, 1,u1, 1,u]);
          } else {
            triangle(a,b,a+1,[u,start, u1,start, u,end]);
            triangle(b,b+1,a+1,[u1,start, u1,end, u,end]);
          }
          u = u1;
        }
      }
      if (kind === 'road' || kind === 'divided') {
        const stride = kind === 'road' ? 4 : 6;
        strip(stride,0,'sidewalk',1,0);
        if (stride === 4) strip(4,1,'road');
        else {
          // Both carriageways address the same full-width lane texture.
          strip(6,1,'road',0,0.5);
          strip(6,3,'road',0.5,1);
        }
        strip(stride,stride-2,'sidewalk');
      } else if (kind === 'sidewalk' || kind === 'strip' || kind === 'crosswalk') {
        strip(2,0,kind === 'strip' ? 'road' : kind);
      }
    }
  }
  return rows;
}

export async function loadStreets(city, surfaces, archive, active = () => true) {
  if (!archive || !city?.textures || !surfaces?.triangles?.length ||
      surfaces.triangles.length > 131072 || !active()) return null;
  const faces = surfaces.triangles.filter(f => !f.instance && f.surface !== 'roof' && f.surface !== 'median');
  const names = new Set(faces.map(f => material(city.textures,f)).filter(Boolean));
  if (!names.size) return null;
  const images = await loadCityImages(archive,names,active);
  if (!images?.size || !active()) return null;
  const rows = mapRows(city,faces,images);
  if (!rows.length) return null;
  const stats = {textured:0,textures:0};
  const {count,groups} = batchCityRows(rows,images,stats);
  const positions = new Float32Array(count*3), uvLayers = new Float32Array(count*3);
  const indices = new Uint32Array(count), replaced = new Set();
  // Split UV seams only in the render buffers. Retain the source winding
  // and exact face objects for the renderer's flat-color exclusion list.
  for (let i=0; i<rows.length; ++i) {
    const {face,uv,layer,group} = rows[i];
    replaced.add(face);
    const ids = [face.a,face.b,face.c];
    for (let j=0; j<3; ++j) {
      const n = i*3+j, p = ids[j]*3;
      positions.set(city.vertices.subarray(p,p+3),n*3);
      uvLayers.set([uv[j*2],uv[j*2+1],layer],n*3);
      indices[group.next++] = n;
    }
  }
  for (const group of groups) {
    stats.textures += group.images.length;
    delete group.next;
  }
  return {positions,uvLayers,indices,replaced,groups,stats};
}
