import test from 'node:test';
import assert from 'node:assert/strict';
import {loadFacades} from './facades.mjs';
import {decodeCity} from './city.mjs';
import {buildWalls} from './walls.mjs';
import {sample,bundleDave} from './fixtures.mjs';
import {openArchive} from './archive.mjs';
import {installPaint} from './paint-ui.mjs';

function scene() {
  const city = decodeCity(sample({attributes:[0x50, 2, 0x3c, 63, 2, 0, 1,
    0x1c,1,3,0,1, 0xde,1,2,2,3,0,1]}));
  city.heights = Float32Array.of(0,3,12,0.5);
  return {city,walls:buildWalls(city)};
}
function tex(value,env=0,width=2) {
  const bytes = Buffer.alloc(14+4*(width+(width>1?1:0)));
  bytes.writeUInt16LE(width,0);
  bytes.writeUInt16LE(1,2);
  bytes.writeUInt16LE(18,4);
  bytes.writeUInt16LE(width>1?2:1,6);
  bytes.writeUInt16LE(1,8);
  bytes.writeUInt32LE(env,10);
  bytes.fill(value,14);
  return bytes;
}

test('decoded PSD0 facade and sloped skirt preserve input and authored heights', async () => {
  const {city,walls} = scene();
  city.vertices[4]=1;
  const before=structuredClone({city:city.vertices,walls:walls.segments});
  const scene3d = await loadFacades(city,walls);
  assert.deepEqual({city:city.vertices,walls:walls.segments},before);
  assert.deepEqual(scene3d.stats,{sliver:1,facade:1,skipped:0,textured:0,textures:0});
  assert.deepEqual([...scene3d.positions],[0,0,0, 2,1,0, 0,3,0, 2,3,0, 0,3,0, 2,3,0, 0,12,0, 2,12,0]);
  assert.deepEqual([...scene3d.uvLayers],[0,1.5,0, 1,1,0, 0,0,0, 1,0,0, 0,3,0, 2,3,0, 0,0,0, 2,0,0]);
  assert.equal(scene3d.indices.length,12);
  for(let n=0;n<scene3d.normals.length;n+=3) assert.equal(Math.hypot(...scene3d.normals.slice(n,n+3)),1);
  assert.deepEqual(scene3d.groups,[{first:0,count:12,images:[]}]);
});

test('negative heights and signed vertical repeats retain ascending geometry and top row', async () => {
  const {city,walls} = scene();
  city.heights[1]=-3;
  const s=walls.segments.pop();
  s.parameters=Uint16Array.of(2,1,0,65533);
  walls.segments.splice(1,1,s);
  const m=await loadFacades(city,walls);
  assert.deepEqual([...m.uvLayers],[0,3,0, 1,3,0, 0,0,0, 1,0,0]);
  assert.deepEqual([...m.positions],[0,-3,0, 2,-3,0, 0,12,0, 2,12,0]);
});

test('missing local edge, unknown references and ambiguous lower extents stay out', async () => {
  const {city,walls} = scene();
  const [boundary,lower,band]=walls.segments;
  const skip=[{...lower,room:2},{...band,parameters:[1,9,2,1]},
    {...band,parameters:[1,1,2,1]}, {...band,parameters:[0,1,6553,1]}];
  assert.equal(await loadFacades(city,{segments:[boundary,...skip]}),null);
  city.vertices[4]=4;
  const m=await loadFacades(city,{segments:[...walls.segments,...skip]});
  assert.equal(m.stats.skipped,5);
  city.vertices[4]=3;
  const edge=await loadFacades(city,walls);
  assert.equal(edge.indices.length,9);
  assert.equal(await loadFacades(city,null),null);
  assert.equal(await loadFacades({},walls),null);
});

test('only exact stem matches load, shared mip chains group by dimensions and wrapping',async ()=>{
  const {city,walls}=scene();
  const base=walls.segments[2];
  city.textures.push('pane','tile','window','wall','tile2','bad','stair');
  for(let texture=3;texture<=9;texture++)walls.segments.push({...base,texture});
  const files={'texture/AB.TEX':tex(12),'texture/pane.tex':tex(23),'texture/tile.tex':tex(34,1),
    'texture/window.tex':tex(45,0,1),'texture/wall_detail.tex':tex(29),
    'texture/tile2.tex':tex(56,1),'texture/bad.tex':Buffer.alloc(20)};
  const source=await openArchive(bundleDave(files)), names=[];
  const m=await loadFacades(city,walls,{files:source.files,async read(p){names.push(p);return source.read(p);}});
  assert.equal(names.length,6);
  assert(!names.includes('texture/wall_detail.tex'));
  assert.equal(m.stats.textures,5);
  assert.equal(m.stats.textured,6);
  assert.deepEqual(m.groups.map(x=>x.images.length),[2,2,1,0]);
  assert.deepEqual(m.groups[0].images.map(i=>i[0].rgba[0]),[12,23]);
  assert.equal(m.groups[0].images[1][1].rgba[0],23);
  assert.equal(m.uvLayers[2],0);
  assert.equal(m.uvLayers[14],0);
  assert.equal(m.uvLayers[26],1);
  assert.equal(m.groups.at(-1).count,18);
  assert.equal(m.groups.at(-1).first + m.groups.at(-1).count,m.indices.length);
});

test('oversized, duplicate, unavailable and stale reads leave safe geometry', async ()=>{
  const {city,walls}=scene();
  const entry={name:'texture/ab.tex',size:26,stored:26};
  let attempts=0;
  const read=async()=>{ ++attempts; throw Error('fixture read'); };
  for(const files of [[{...entry,size:1<<20}], [{...entry,stored:1<<20}], [entry,entry],[]]){
    const m=await loadFacades(city,walls,{files,read});
    assert.equal(m.stats.textures,0);
  }
  assert.equal(attempts,0);
  assert.equal((await loadFacades(city,walls,{files:[entry],read})).stats.textures,0);
  assert.equal(attempts,1);
  let live=true;
  const stale=await loadFacades(city,walls,{files:[entry],async read(){live=false;return tex(22);}},()=>live);
  assert.equal(stale,null);
  assert.equal(await loadFacades(city,walls,null,()=>false),null);
});

test('texture batches split at WebGL2 layer limit and decoded bytes stay bounded',async ()=>{
  const {city,walls}=scene();
  const s=walls.segments[2], entries={};
  for(let i=0;i<257;i++){
    const texture=city.textures.push('w'+i)-1;
    walls.segments.push({...s,texture});
    entries['texture/w'+i+'.tex']=tex(i%255);
  }
  const source=await openArchive(bundleDave(entries));
  const r=await loadFacades(city,walls,source);
  assert.deepEqual(r.groups.map(g=>g.images.length),[0,256,1]);
  assert.equal(r.stats.textured,257);
  const wide = Buffer.alloc(14+4*256*256);
  wide.writeUInt16LE(256);wide.writeUInt16LE(256,2);wide.writeUInt16LE(18,4);
  wide.writeUInt16LE(1,6);wide.writeUInt16LE(1,8);
  const bounded=await loadFacades(city,walls,{files:Object.keys(entries).map(name=>({name,size:wide.length,stored:wide.length})),async read(){return wide;}});
  assert.equal(bounded.stats.textures,48);
  assert.equal(bounded.stats.textured,48);
  assert.equal(bounded.groups[0].count,(259-48)*6);
});

test('the same archive picker supplies and releases building textures independently of paint',async ()=>{
  const {city,walls}=scene();
  const el=()=>({value:'',addEventListener(k,f){this[k]=f;},replaceChildren(){}});
  const controls=Object.fromEntries(['textureFiles','clearPaint','paintStyle','paintInfo'].map(k=>['#'+k,el()]));
  const ui=installPaint({querySelector:id=>controls[id]});
  ui.configure('fixture',async()=>new Uint8Array(0));
  const file=controls['#textureFiles'];
  file.files=[bundleDave({'texture/ab.tex':tex(55)})];
  await file.change();
  const m=await ui.buildings(city,walls,()=>true);
  assert.equal(m.stats.textures,1);
  controls['#clearPaint'].click();
  assert.equal((await ui.buildings(city,walls,()=>true)).stats.textures,0);
});
