import {strict as assert} from 'node:assert';
import {test} from 'node:test';
import {bundleDave, syntheticVehicle} from './fixtures.mjs';
import {decodeVehicleAssembly} from './vehiclemesh.mjs';
import {openArchive} from './archive.mjs';
import {vehicleMaterials, loadPaint} from './materials.mjs';
import {installPaint} from './paint-ui.mjs';
import {readPov,loadPov} from './pov.mjs';

test('driver views only match fixed, in-bounds same-name cameras', async () => {
  const source = 'type: a\ncamPovCS {\nOffset 0 1 0\nPitch 0\nLookAt 0\nApproachOn 0\n' +
    'POVJitterAmp 0\nCameraFOV 70\nCameraNear 0.1\nCameraFar 400\n}';
  const bounds = {min:[-1,0,-2],max:[1,2,2]};
  const original = Buffer.from(source);
  const camera = readPov(original,bounds);
  assert.deepEqual(camera, {offset:[0,1,0],fov:70,near:0.1,far:400});
  const archive = await openArchive(bundleDave({'tune/camera/car.camPovCS':original}));
  assert.deepEqual(await loadPov(archive,'CAR',bounds),camera);
  assert.equal(await loadPov(archive,'other',bounds),null);
  for (const [from,to] of [['Pitch 0','Pitch 1'],['LookAt 0','LookAt 1'],['Offset 0 1','Offset 0 9'],
    ['CameraNear 0.1','CameraNear 500'],['CameraFar 400','CameraFar 400\nCameraFar 800']])
    assert.throws(() => readPov(Buffer.from(source.replace(from,to)),bounds));
});

function pkg(packed = true) {
  const field = name => Buffer.concat([Buffer.of(name ? name.length + 1 : 0),
    Buffer.from(name ? name + '\0' : ''), Buffer.alloc(packed ? 16 : 68)]);
  const data = Buffer.concat([Buffer.of(packed ? 130 : 2,0,0,0,4,0,0,0),
    ...[null,null,'Teal','teal',null,null,null,'ruby'].map(field)]);
  const len = Buffer.alloc(4);
  len.writeUInt32LE(data.length);
  return Buffer.concat([syntheticVehicle(),Buffer.from('FILE\x08shaders\0'),len,data]);
}
const tex = Buffer.of(2,0,1,0,18,0,2,0,1,0,0,0,0,0, 1,2,3,4,5,6,7,8, 9,10,11,12);
const blob = bundleDave({'texture/teal.tex':tex, 'texture/Ruby.TEX':tex});
const core = pkg(), styles = vehicleMaterials(core), mesh = decodeVehicleAssembly(core, []);
test('compact and floating point shader tables preserve position and empty records', () => {
  const expected = [[null,null,'Teal','teal'],[null,null,null,'ruby']];
  assert.deepEqual(styles, expected);
  assert.deepEqual(vehicleMaterials(pkg(false)), expected);
  assert.throws(() => vehicleMaterials(syntheticVehicle()), /shader table/);
  for (const [i,v] of [[0,1],[4,0],[8,255],[43,47],[47,66]]) {
    const bad = pkg();
    bad[bad.indexOf(Buffer.from('shaders\0'))+12+i] = v;
    assert.throws(() => vehicleMaterials(bad));
  }
});
test('group references share one texture and preserve supplied lower-resolution pixels', async () => {
  const tx = await openArchive(blob);
  let reads = 0;
  const row = await loadPaint({...tx, read(path){reads++;return tx.read(path);}}, mesh, styles);
  assert.equal(reads,1);
  assert.equal(row[2],row[3]);
  assert.deepEqual([...row[2][1].rgba], [9,10,11,12]);
  const next = await loadPaint(tx,mesh,styles,1);
  assert.equal(next[2],null);
  assert(next[3]);
});
test('unknown paints, missing records, invalid UVs and excessive sizes fail before drawing', async () => {
  const tx = await openArchive(blob);
  await assert.rejects(loadPaint(tx,mesh,styles,9), /Unknown/);
  await assert.rejects(loadPaint(tx,{...mesh,uvs:null},styles), /UV/);
  await assert.rejects(loadPaint(tx,mesh,[[null]]), /exceeds/);
  await assert.rejects(loadPaint({...tx,files:[]},mesh,styles), /missing/);
  await assert.rejects(loadPaint({...tx,files:[...tx.files,...tx.files]},mesh,styles), /Ambiguous/);
  const bad = Buffer.from(tex);
  bad.writeUInt16LE(4096); bad.writeUInt16LE(4096,2);
  await assert.rejects(loadPaint({...tx,read:async()=>bad},mesh,styles), /budget/);
});
test('archive selector supports alternate row, removal, late loads and failure fallback', async () => {
  const controls = new Map();
  const element = () => ({value:'',children:[],replaceChildren(){this.children=[];},
    append(node){this.children.push(node);},addEventListener(name,fn){this[name]=fn;}});
  for(const key of ['textureFiles','clearPaint','paintStyle','paintInfo'])controls.set('#'+key,element());
  const doc = {querySelector:id=>controls.get(id),createElement:element};
  const paint = installPaint(doc);
  const file = controls.get('#textureFiles'), style=controls.get('#paintStyle');
  const read = async()=>core;
  paint.configure('sample',read);
  file.files = [blob];
  await file.change();
  assert.equal(style.children.length,2);
  style.value='1';
  assert.equal((await paint.load('sample',read,mesh))[2], null);
  let resolve;
  const late = paint.configure('changed',()=>new Promise(r=>{resolve=r;}));
  controls.get('#clearPaint').click();
  resolve(core);
  await late;
  assert.equal(style.children.length,0);
  assert.equal(await paint.load('changed',read,mesh),null);
  paint.configure('sample',read);
  file.files=[new Blob(['invalid'])];
  await file.change();
  assert.match(controls.get('#paintInfo').textContent,/unavailable/);
  assert.equal(await paint.load('sample',read,mesh),null);
});
