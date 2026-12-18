import test from 'node:test';
import assert from 'node:assert/strict';
import {bundleDave, syntheticVehicle} from './fixtures.mjs';
import {openArchive} from './archive.mjs';
import {decodeStaticMesh, decodeVehicleMesh} from './vehiclemesh.mjs';
import {loadArchitecture, storefrontPlacements} from './architecture.mjs';
import {loadFacades} from './facades.mjs';

const edge={a:0,b:1,room:1,texture:1};
const walls={segments:[
  {...edge,kind:'boundary',parameters:[0,1]},
  {...edge,kind:'facade',parameters:[1,2,1,1]},
]};
const city={vertices:Float32Array.of(0,0,0,2,0,0),
  heights:Float32Array.of(0,3,5),textures:[null,'stucco']};
const front={room:1,name:'aw_shop',compact:true,flags:1,values:[2,0,0,0,0]};
const encode=({room,name,compact,flags,values})=>{
  const b=Buffer.alloc(6+name.length+4*values.length);
  b.writeUInt16LE(room,0);
  b.writeUInt16LE(flags,2);
  b[4]=(compact?128:0)+name.length+1;
  b.write(name,5);
  values.forEach((v,i)=>b.writeFloatLE(v,6+name.length+4*i));
  return b;
};
function pkg(parts=['L'], offset) {
  const field=key=>Buffer.concat([Buffer.of(key?key.length+1:0),Buffer.from(key?key+'\0':''),Buffer.alloc(16)]);
  const shaders=Buffer.concat([Buffer.of(130,0,0,0,3,0,0,0),...[null,null,'red',null,null,'blue'].map(field)]);
  const len=Buffer.alloc(4);
  len.writeUInt32LE(shaders.length,0);
  const files=[syntheticVehicle(parts,1),Buffer.from('FILE\x08shaders\0'),len,shaders];
  if (offset) {
    const member=Buffer.alloc(16);
    member.writeUInt32LE(12,0);
    member.writeFloatLE(offset,4);
    files.push(Buffer.from('FILE\x07offset\0'),member);
  }
  return Buffer.concat(files);
}
const pack=(contents=pkg(),record=front)=>openArchive(bundleDave({
  'geometry/AW_SHOP.pkg':contents,'city/london.inst':encode(record)}));
const image=n=>Buffer.of(1,0,1,0,18,0,1,0,1,0,0,0,0,0,n,20,30,255);
const texture=await openArchive(bundleDave({
  'texture/red.tex':image(17),'texture/blue.tex':image(27),'texture/stucco.tex':image(37)}));

test('static level selection accepts zero normals only for standalone city geometry',()=>{
  for (const part of ['H','M','L','VL']) {
    const bytes=syntheticVehicle([part],1);
    const where=14+part.length+36+20;
    bytes.fill(0,where,where+4);
    assert.deepEqual([...decodeStaticMesh(bytes,part).normals.slice(0,3)],[0,0,0]);
    new DataView(bytes.buffer).setFloat32(where,0.125,true);
    assert.throws(()=>decodeStaticMesh(bytes,part),/normal/);
    assert.throws(()=>decodeVehicleMesh(bytes,part),/missing/);
  }
  const car=syntheticVehicle(['BODY_H'],1);
  car.fill(0,76,80);
  assert.throws(()=>decodeVehicleMesh(car),/normal/);
  assert.throws(()=>decodeStaticMesh(car,'BODY_H'),/missing/);
});

test('compact placement uses the supplied shader row and vertices without changing the room or wall',async()=>{
  const before=structuredClone({city,walls});
  const base=await loadFacades(city,walls,texture);
  const scene=await loadArchitecture(city,walls,texture,()=>true,await pack(),'london');
  assert.deepEqual({city,walls},before);
  assert.deepEqual(scene.positions.slice(0,12),base.positions);
  assert.deepEqual([...scene.positions.slice(12)],[0,0,0,2,0,0,0,1,0]);
  assert.deepEqual([...scene.indices],[0,1,2,1,3,2,4,5,6]);
  assert.deepEqual([...scene.uvLayers.slice(-9)],[0,0,0,1,0,0,0,1,0]);
  assert.equal(scene.groups[1].images[0][0].rgba[0],27);
  assert.equal(scene.groups[1].first,6);
  assert.equal(scene.groups[1].count,3);
  assert.equal(scene.stats.storefronts,1);
});

test('full Matrix34 placement, reverse-directed edge and interior subspan retain proper normals',async()=>{
  const record={...front,compact:false,values:[0,0,1,0,3,0,-1,0,0,3,4,1]};
  const input={...city,vertices:Float32Array.of(3,0,4,3,0,0)};
  const scene=await loadArchitecture(input,walls,null,()=>true,await pack(pkg(),record),'london');
  assert.deepEqual([...scene.positions.slice(-9)],[3,4,1,3,4,2,3,7,1]);
  assert.deepEqual([...scene.normals.slice(-9)],[-1,0,0,-1,0,0,-1,0,0]);
  assert.equal(scene.groups.at(-1).images.length,0);
});

test('both endpoints must align with the same room segment and a supported placement',async()=>{
  const core=await pack();
  const invalid=[{room:4},{flags:0x100},{name:'aw_missing'},
    {values:[2.002,0,0,0,0]},{values:[2,0,0,0,0.01]},{values:[0,0,0,0,0]},
    {values:[-2,0,0,0,0]},{compact:false,values:[1,0,0,0,1,0,0,0,-1,0,0,0]}];
  assert.deepEqual(await storefrontPlacements(core,invalid.map(opts=>({...front,...opts})),city,walls),[]);
  const other={...walls,segments:[{...edge,kind:'boundary',b:2},{...edge,kind:'boundary',a:3}]};
  const fragmented={...city,vertices:Float32Array.of(0,0,0,2,0,0,.25,0,0,1.75,0,0)};
  assert.deepEqual(await storefrontPlacements(core,[front],fragmented,other),[]);
});

test('an unavailable material variant leaves the mesh shaded and preserves previous batches',async()=>{
  const scene=await loadArchitecture(city,walls,texture,()=>true,await pack(pkg(),{...front,flags:3}),'london');
  assert.equal(scene.stats.storefronts,1);
  assert.equal(scene.groups.length,2);
  assert.equal(scene.groups.at(-1).images.length,0);
  assert.equal(scene.groups[0].images[0][0].rgba[0],37);
  assert.equal(scene.indices.length,9);
});

test('duplicate, misplaced, unsupported, oversized and corrupt geometry leave earlier facades untouched',async()=>{
  const base=await loadFacades(city,walls);
  const ref=await pack();
  const model=ref.files.find(f=>/pkg$/.test(f.name));
  for (const core of [null,await pack(pkg(['L'],5)),await pack(pkg(['BODY_H'])),await pack(Buffer.of(0)),
      {...ref,files:[...ref.files,model]},{...ref,files:ref.files.map(f=>f===model?{...f,size:3<<20}:f)}]) {
    assert.deepEqual(await loadArchitecture(city,walls,null,()=>true,core,'london'),base);
  }
  assert.deepEqual(await loadArchitecture(city,walls,null,()=>true,ref,'other'),base);
});

test('shared packages decode once and a stale read cancels all batch publication',async()=>{
  const core=await pack();
  let loads=0, active=true;
  const read=async file=>{if(file.endsWith('.pkg'))++loads;return core.read(file);};
  const result=await storefrontPlacements({...core,read},[front,front,front],city,walls);
  assert.equal(loads,1);
  assert.equal(result.length,3);
  assert.equal(result[0].mesh,result[2].mesh);
  const stale={...core,read(path){if(path.endsWith('.pkg'))active=false;return read(path);}};
  assert.equal(await loadArchitecture(city,walls,null,()=>active,stale,'london'),null);
});
