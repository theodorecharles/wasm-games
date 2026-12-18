// Read the supplied archives in memory. Publish aggregate coverage only.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity} from './city.mjs';
import {buildWalls} from './walls.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {appendRoofSurfaces} from './roofs.mjs';
import {appendInstanceSurfaces,decodeInstances} from './instance.mjs';
import {landmarkPlacements} from './landmarks.mjs';
import {loadArchitecture,storefrontPlacements} from './architecture.mjs';
import {loadFacades} from './facades.mjs';
const root=process.argv[2] || process.env.HOME+'/wasm-game-data/midtown/midtown-madness-2';
const [core,tex]=await Promise.all(['MM2CORE','MM2TEX'].map(async name=>
  openArchive(await openAsBlob(root+'/'+name+'.AR'))));
for (const name of ['london','sf']) {
  const city=appendRoofSurfaces(await appendInstanceSurfaces(core,name,decodeCity(await core.read('city/'+name+'.psdl'))));
  const walls=buildWalls(city),records=decodeInstances(await core.read('city/'+name+'.inst'));
  const earlier=buildSurfaces(city), vertices=city.vertices.slice();
  const front=await storefrontPlacements(core,records,city,walls);
  const placed=await landmarkPlacements(core,records,city);
  const landmarks=new Map(placed.map(p=>[p.room,p]));
  const empty=city.rooms.slice(1).filter(r=>!r.attributes.length);
  assert(empty.every(r=>landmarks.has(r.id)));
  if (name==='london') {
    assert.equal(landmarks.get(57).name.toLowerCase(),'wl_westabbey_l');
    assert.equal(landmarks.get(62).name.toLowerCase(),'wl_parliment_l');
    assert.equal(front.filter(p=>p.entry.room===153 && p.entry.name==='cw_storefront01_b4_20_l').length,5);
  }
  const base=await loadFacades(city,walls,tex);
  const scene=await loadArchitecture(city,walls,tex,()=>true,core,name);
  const solid=await loadArchitecture(city,walls,null,()=>true,core,name);
  assert.deepEqual(scene.positions,solid.positions);
  assert.deepEqual(scene.normals,solid.normals);
  assert.equal(scene.indices.length,solid.indices.length);
  assert.equal(scene.stats.landmarks,placed.length);
  assert.equal(scene.stats.storefronts,front.length);
  assert.deepEqual(scene.positions.subarray(0,base.positions.length),base.positions);
  assert.deepEqual(scene.indices.subarray(0,base.indices.length),base.indices);
  const added=[...front,...placed];
  assert.equal(scene.indices.length-base.indices.length,added.reduce((n,p)=>n+p.mesh.indices.length,0));
  assert.equal(scene.positions.length-base.positions.length,added.reduce((n,p)=>n+p.mesh.positions.length,0));
  assert(scene.positions.every(Number.isFinite) && scene.normals.every(Number.isFinite) && scene.uvLayers.every(Number.isFinite));
  assert(scene.indices.every(i=>3*i<scene.positions.length));
  let next=0, bytes=0, textured=0;
  for (const {first,count,images} of scene.groups) {
    assert.equal(first,next);
    assert.equal(count%3,0);
    assert(images.length<=256);
    next+=count;
    for (const levels of images) for (const m of levels) bytes+=m.rgba.length;
    if (!images.length) continue;
    textured+=count/3;
    for (let i=first;i<next;i+=3) {
      const layer=j=>scene.uvLayers[3*scene.indices[i+j]+2];
      assert(Number.isInteger(layer(0)) && layer(0)>=0 && layer(0)<images.length);
      assert.equal(layer(0),layer(1));
      assert.equal(layer(1),layer(2));
    }
  }
  assert.equal(next,scene.indices.length);
  assert(bytes<=3*12*1024*1024);
  assert.deepEqual(vertices,city.vertices);
  assert.deepEqual(earlier.triangles,buildSurfaces(city).triangles);
  for (const key of scene.hiddenBounds) assert(placed.some(p=>key===p.room+'/'+p.name));
  const hidden=city.instanceTriangles.filter(f=>scene.hiddenBounds.has(f.room+'/'+f.instance)).length;
  console.log(JSON.stringify({name,storefronts:front.length,landmarks:placed.length,emptyRooms:empty.length,
    hiddenBoundTriangles:hidden,retainedPhysics:earlier.triangles.length,groups:scene.groups.length,textureBytes:bytes,
    triangles:next/3,textured,vertices:scene.positions.length/3}));
}
