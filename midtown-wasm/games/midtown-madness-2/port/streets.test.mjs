import assert from 'node:assert/strict';
import test from 'node:test';
import {bundleDave} from './fixtures.mjs';
import {openArchive} from './archive.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {loadStreets} from './streets.mjs';
import {installPaint} from './paint-ui.mjs';

const textures = [null,'R2_Demo','SWALK_demo','rxwalk_demo','rinter_demo','swalk_demo','rxwalk_demo','s_grass'];
function scene(points,...rooms) {
  return {vertices:Float32Array.from(points.flat()),textures:textures.slice(),
    rooms:[null,...rooms.map((words,i) => ({id:i+1, attributes:Uint16Array.from(words)}))]};
}
const grid = (columns,rows=2) => Array.from({length:rows},(_,z) =>
  Array.from({length:columns},(_,x) => [x,3*z,4*z])).flat();
function tex(id,env=0) {
  const b=Buffer.alloc(34);
  b.writeUInt16LE(2,0); b.writeUInt16LE(2,2); b.writeUInt16LE(18,4);
  b.writeUInt16LE(2,6); b.writeUInt16LE(1,8); b.writeUInt32LE(env,10);
  b.fill(id,14);
  return b;
}
const library = {
  'texture/r2_demo.tex':tex(11,65536), 'texture/SWALK_DEMO.TEX':tex(22),
  'texture/RXWALK_DEMO.tex':tex(33), 'texture/rinter_demo.tex':tex(44), 'texture/s_grass.tex':tex(55),
};
const archive = () => openArchive(bundleDave(library));
const uv = (map,i) => [...map.uvLayers.slice(i*9,i*9+9)].filter((_,n)=>n%3!==2);
function pixel(map,i) {
  const n = map.indices.indexOf(i*3);
  const group = map.groups.find(g=>g.first<=n && n<g.first+g.count);
  return group.images[map.uvLayers[i*9+2]][0].rgba[0];
}

test('sloped strips follow arc length, mirror the curb side and keep all support data', async () => {
  const city=scene(grid(4,3),[0x50,1,0x83,0,1,2,3,4,5,6,7,8,9,10,11]);
  const surfaces=buildSurfaces(city), before=structuredClone(surfaces.triangles);
  const m=await loadStreets(city,surfaces,await archive());
  assert.deepEqual(surfaces.triangles,before);
  assert.equal(surfaces.below(1.5,2).y,1.5);
  assert.deepEqual(m.stats,{textures:2,textured:12});
  assert.equal(m.groups.length,2);
  assert.deepEqual(m.groups.map(g=>[g.first,g.count]),[[0,24],[24,12]]);
  assert.deepEqual(uv(m,0),[0,1, 5,1, 0,0]);
  assert.deepEqual(uv(m,4),[0,0, 5,0, 0,1]);
  assert.deepEqual(uv(m,6),[5,0, 10,0, 5,1]);
  assert.deepEqual(uv(m,8),[0,0, 5,0, 0,1]);
  assert.deepEqual([pixel(m,0),pixel(m,4),pixel(m,8)],[22,11,22]);
  for (const [i,f] of surfaces.triangles.entries()) {
    assert(m.replaced.has(f));
    const points=[f.a,f.b,f.c].flatMap(j=>[...city.vertices.subarray(j*3,j*3+3)]);
    assert.deepEqual([...m.positions.subarray(i*9,i*9+9)],points);
  }
});

test('divided roads split one lane map at its middle and preserve the median gap', async () => {
  const city=scene(grid(6),[0x50,1,0xc2,37058,38,0,1,2,3,4,5,6,7,8,9,10,11]);
  const s=buildSurfaces(city), m=await loadStreets(city,s,await archive());
  assert.equal(s.below(2.5,2),null);
  assert.equal(m.indices.length,24);
  assert.deepEqual(uv(m,2),[0,0, 2.5,0, 0,0.5]);
  assert.deepEqual(uv(m,4),[0,0.5, 2.5,0.5, 0,1]);
  assert.deepEqual([pixel(m,2),pixel(m,4)],[11,11]);
});

test('a road, intersection, sidewalk, crossing and ground retain their distinct selectors and axes',async()=>{
  const city=scene(grid(2),[0x50,1,0x92,0,1,2,3],[0x50,4,0x29,0,1,2,
    0x0a,0,1,2,3,0xa4,0,1,2,3],[0x50,7,0xb2,0,1,3,2]);
  const m=await loadStreets(city,buildSurfaces(city),await archive());
  assert.deepEqual([...m.replaced].map((_,i)=>pixel(m,i)),[11,11,44,22,22,33,33,55,55]);
  assert.deepEqual(uv(m,0),[0,0, 5,0, 0,1]);
  assert.deepEqual(uv(m,5),[0,0, 0,5, 1,0]);
  assert.deepEqual(uv(m,7),[0,0, 0.125,0, 0.125,0.5]);
  assert.deepEqual(uv(m,8),[0,0, 0.125,0.5, 0,0.5]);
});

test('remote and collapsed triangles stay absent, instances and roofs stay separate',async()=>{
  const city=scene([[-100,0,0],...grid(2)],[0x50,1,0x0a,0,0,3,4,0x92,1,1,3,4]);
  Object.assign(city.rooms[1],{minX:0,maxX:1,minZ:0,maxZ:4});
  city.instanceTriangles=[{room:1,offset:7,texture:1,instance:'demo',surface:'ground',a:1,b:2,c:3}];
  city.roofTriangles=[{room:1,offset:7,texture:1,surface:'roof',a:1,b:2,c:3}];
  const s=buildSurfaces(city),m=await loadStreets(city,s,await archive());
  assert.equal(s.stats.remoteSidewalks,1);
  assert.equal(s.stats.degenerate,1);
  assert.deepEqual([...m.replaced],[s.triangles[2]]);
  assert(m.uvLayers.every(Number.isFinite));
  assert.equal(m.indices.length,3);
});

test('missing, damaged, stale or mismatched textures leave the original faces available',async()=>{
  const city=scene(grid(4),[0x50,1,0x82,0,1,2,3,4,5,6,7]);
  const s=buildSurfaces(city);
  const partial=await openArchive(bundleDave({'texture/r2_demo.tex':Buffer.alloc(18),
    'texture/r2_demo_lo.tex':tex(44),'texture/swalk_demo.tex':tex(22)}));
  const m=await loadStreets(city,s,partial);
  assert.deepEqual([...m.replaced],s.triangles.filter(f=>f.surface==='sidewalk'));
  assert.equal(await loadStreets(city,s,null),null);
  const src=await archive();
  let current=true;
  const lost=await loadStreets(city,s,{files:src.files,read(path){current=false;return src.read(path);}},()=>current);
  assert.equal(lost,null);
  assert.equal(await loadStreets(city,s,src,()=>false),null);
  city.textures[2]='s_grass';
  city.textures[1]='window';
  assert.equal(await loadStreets(city,s,src),null);
  city.textures[1]=null;
  city.textures[2]='swalk_demo';
  assert.equal(await loadStreets(city,s,src),null);
});

test('local file picker supplies street textures without paint and releases on clear',async()=>{
  const city=scene(grid(2),[0x50,1,0x92,0,1,2,3]),s=buildSurfaces(city);
  const el=()=>({value:'',addEventListener(k,f){this[k]=f;},replaceChildren(){}});
  const controls=Object.fromEntries(['textureFiles','clearPaint','paintStyle','paintInfo'].map(k=>['#'+k,el()]));
  const ui=installPaint({querySelector:id=>controls[id]});
  ui.configure('demo',async()=>new Uint8Array(0));
  const file=controls['#textureFiles'];
  file.files=[bundleDave(library)];
  await file.change();
  assert.equal((await ui.streets(city,s,()=>true)).stats.textures,1);
  assert.equal(await ui.streets(city,s,()=>false),null);
  controls['#clearPaint'].click();
  assert.equal(await ui.streets(city,s,()=>true),null);
});

test('clamped lane textures stay off planar fans while grass verges share ground coordinates',async()=>{
  const city=scene(grid(2),[0x50,1,0xaa,0,1,3,2],[0x50,7,0x92,0,1,2,3]);
  const s=buildSurfaces(city),m=await loadStreets(city,s,await archive());
  assert.deepEqual([...m.replaced],s.triangles.slice(2));
  assert.deepEqual(uv(m,0),[0,0, 0,0.5, 0.125,0]);
  assert.deepEqual(m.stats,{textures:1,textured:2});
});

test('water fans select only their literal PSD0 frame and keep the flat fallback on ambiguity',async()=>{
  const city=scene(grid(2),[0x50,1,0xb2,0,1,3,2]);
  const s=buildSurfaces(city), before=structuredClone(s.triangles);
  for (const [key,near] of [['s_ocean-0007','s_ocean-0008'],['s_thames-0009','s_thames-0010']]) {
    const direct='texture/'+key+'.tex', other='texture/'+near+'.tex';
    const src=await openArchive(bundleDave({[direct]:tex(111),[other]:tex(99)}));
    city.textures[1]=key.toUpperCase();
    const mapped=await loadStreets(city,s,src);
    assert.deepEqual(mapped.stats,{textures:1,textured:2});
    assert.deepEqual([pixel(mapped,0),pixel(mapped,1)],[111,111]);
    assert.deepEqual(uv(mapped,0),[0,0, 0.125,0, 0.125,0.5]);
    assert.deepEqual(s.triangles,before);
    for (const bad of [{[other]:tex(99)}, {[direct]:tex(111,1)}, {[direct]:Buffer.alloc(4)}])
      assert.equal(await loadStreets(city,s,await openArchive(bundleDave(bad))),null);
    const file=src.files.find(f=>f.name===direct);
    let reads=0;
    assert.equal(await loadStreets(city,s,{files:[...src.files,{...file,name:direct.toUpperCase()}],
      read(){++reads;return tex(111);}}),null);
    assert.equal(reads,0);
    city.textures[1]=near;
    assert.equal(await loadStreets(city,s,src),null);
    city.textures[1]=key;
    const strip=scene(grid(2),[0x50,1,0x92,0,1,2,3]);
    strip.textures[1]=key;
    assert.equal(await loadStreets(strip,buildSurfaces(strip),src),null);
  }
});
