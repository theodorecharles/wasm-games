import assert from 'node:assert/strict';
import test from 'node:test';
import {openArchive} from './archive.mjs';
import {bundleDave} from './fixtures.mjs';
import {loadSky} from './sky.mjs';
import {installPaint} from './paint-ui.mjs';

function word(value) {
  const bytes=Buffer.alloc(4);
  bytes.writeUInt32LE(value);
  return bytes;
}
function field(s) { return Buffer.concat([Buffer.from([s.length+1]),Buffer.from(s+'\0')]); }
function member(name,bytes) {
  return Buffer.concat([Buffer.from('FILE'),field(name),word(bytes.length),bytes]);
}
function demo(city='sf', change=()=>{}) {
  const event={city,amateur:{timeOfDay:0,weather:0},pro:{timeOfDay:3,weather:2}};
  const model=city==='sf'?'sky_dome':'sky_dome_l';
  const h=Buffer.alloc(106);
  [1,3,3,1,0x102,1,0,3,3].forEach((n,i)=>h.writeUInt32LE(n,4*i));
  [-1,0,-1,0,0, 1,0,-1,7,0, 0,1,0,3.5,1].forEach((n,i)=>h.writeFloatLE(n,36+4*i));
  h.writeUInt32LE(3,96);
  h.writeUInt16LE(1,102);
  h.writeUInt16LE(2,104);
  const rows=[word(144),word(1)],textures={};
  for(const t of 'andm') for(const w of 'cpfr') {
    const key=city==='sf'?'sky_'+w+t+'_f':'skylondon_'+w+t+'_l';
    const b=Buffer.alloc(26);
    b.writeUInt16LE(2); b.writeUInt16LE(2,2); b.writeUInt16LE(17,4);
    b.writeUInt16LE(1,6); b.writeUInt16LE(1,8); b.writeUInt32LE(65536,10);
    b.fill(rows.length/2,14);
    b[14]=b[17]=20;
    textures['texture/'+key+'.tex']=b;
    rows.push(field(key),Buffer.alloc(16));
  }
  const shaders=Buffer.concat(rows),offset=Buffer.alloc(12);
  change({h,shaders,textures,offset});
  const pkg=Buffer.concat([Buffer.from('PKG3'),member('H',h),member('shaders',shaders),member('offset',offset)]);
  const core={['city/'+city+'.sky']:Buffer.from(model+'\n0 0.95 0.005\n'), ['geometry/'+model+'.pkg']:pkg};
  return {event,core,textures};
}
async function load({event,core,textures},skill,active) {
  return loadSky(await openArchive(bundleDave(core)),await openArchive(bundleDave(textures)),event,skill,active);
}

test('both city selectors use the complete static XYZ/UV stream and exact event row', async()=>{
  for (const city of ['sf','london']) {
    const input=demo(city);
    for(let i=0;i<16;++i) {
      input.event.amateur={timeOfDay:Math.floor(i/4),weather:i%4};
      const m=await load(input);
      assert.deepEqual([...m.positions],[-1,0,-1, 1,0,-1, 0,1,0]);
      assert.deepEqual([...m.indices],[0,1,2]);
      assert.deepEqual([...m.uvLayers],[0,0,0, 7,0,0, 3.5,1,0]);
      assert.equal(m.groups[0].images[0][0].rgba[1],i+1);
      assert.deepEqual(m.horizon,[i+1,i+1,20].map(n=>n/255));
    }
    assert.equal((await load(input,'pro')).groups[0].images[0][0].rgba[1],15);
  }
});

test('unsupported settings, city mismatches, ambiguous data and cancelled selections fall back',async()=>{
  assert.equal(await load(demo(),'unknown'),null);
  const input=demo();
  assert.equal(await load(input,undefined,()=>false),null);
  assert.equal(await loadSky(null,null,input.event),null);
  for (const pair of [{timeOfDay:4,weather:0},{timeOfDay:0,weather:-1},{timeOfDay:.5,weather:1}]) {
    input.event.amateur=pair;
    assert.equal(await load(input),null);
  }
  const wrong=demo();
  wrong.core['city/sf.sky']=Buffer.from('sky_dome_l 0 1 2');
  assert.equal(await load(wrong),null);
  const missing=demo();
  delete missing.textures['texture/sky_ca_f.tex'];
  assert.equal(await load(missing),null);
  const ambiguous=demo();
  ambiguous.core['CITY/SF.SKY']=ambiguous.core['city/sf.sky'];
  await assert.rejects(load(ambiguous),/Duplicate archive path/);
  const {event,core,textures}=demo();
  const a=await openArchive(bundleDave(core)),b=await openArchive(bundleDave(textures));
  let live=true,calls=0;
  assert.equal(await loadSky({files:a.files,read(key){++calls;live=false;return a.read(key);}},b,
    event,'pro',()=>live),null);
  assert.equal(calls,1);
});

test('invalid packet lengths, FVF, offsets, numbers, materials, wrapping and indices reject safely',async()=>{
  for(const damage of [
    ({h})=>h.writeUInt32LE(9000,4), ({h})=>h.writeUInt32LE(0x112,16),
    ({h})=>h.writeUInt32LE(1,24), ({h})=>h.writeUInt16LE(3,104),
    ({h})=>h.writeFloatLE(NaN,36), ({h})=>h.writeFloatLE(Infinity,48),
    ({h})=>h.writeFloatLE(3,52), ({offset})=>offset.writeFloatLE(1,4),
    ({shaders})=>shaders.writeUInt32LE(143,0), ({shaders})=>shaders[13]=112,
    ({textures})=>textures['texture/sky_ca_f.tex'].writeUInt32LE(1,10),
  ]) assert.equal(await load(demo('sf',damage)),null);
});

test('the same optional archive controls sky availability independently of car paint',async()=>{
  const {core,textures,event}=demo();
  const source=await openArchive(bundleDave(core));
  const el=()=>({value:'',addEventListener(k,f){this[k]=f;},replaceChildren(){}});
  const controls=Object.fromEntries(['textureFiles','clearPaint','paintStyle','paintInfo'].map(k=>['#'+k,el()]));
  const ui=installPaint({querySelector:id=>controls[id]});
  ui.configure('demo',async()=>new Uint8Array(0));
  const file=controls['#textureFiles'];
  file.files=[bundleDave(textures)];
  await file.change();
  assert((await ui.sky(source,event,'pro',()=>true)).indices.length===3);
  assert.equal(await ui.sky(source,event,'pro',()=>false),null);
  controls['#clearPaint'].click();
  assert.equal(await ui.sky(source,event,'amateur',()=>true),null);
});
