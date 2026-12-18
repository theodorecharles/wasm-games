// Read only aggregate coverage and geometry statistics from local archives.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {raceEntries} from './races.mjs';
import {directory} from './vehiclemesh.mjs';
import {vehicleMaterials} from './materials.mjs';
import {loadSky} from './sky.mjs';

const dir = process.argv[2] || process.env.HOME + '/wasm-game-data/midtown/midtown-madness-2';
const core = await openArchive(await openAsBlob(dir + '/MM2CORE.AR'));
const archive = await openArchive(await openAsBlob(dir + '/MM2TEX.AR'));
for (const city of ['london','sf']) {
  const text = async file => new TextDecoder().decode(await core.read('city/'+city+file)).trim();
  const model = (await text('.sky')).split(/\s+/)[0];
  const bytes = await core.read('geometry/'+model+'.pkg');
  const h = directory(bytes).get('H');
  const names = vehicleMaterials(bytes);
  const fog = (await text('_fog.csv')).split(/\r?\n/).slice(1).map(r=>r.split(',').at(-1));
  assert.equal(fog.length,16);
  assert.equal(names.length,16);
  const images = new Set(), variants = new Set();
  let reads = 0, selected;
  const source = {files:archive.files, read(path) {
    ++reads;
    selected = path.toLowerCase();
    images.add(selected);
    return archive.read(path);
  }};
  const check = async (event,skill) => {
    const {timeOfDay,weather} = event[skill ?? 'amateur'];
    const row = 4*timeOfDay+weather;
    const label = ['clear','cloudy','foggy','rainy'][weather]+'-'+['morning','noon','evening','night'][timeOfDay];
    assert.equal(fog[row],label);
    const before=reads, sky=await loadSky(core,source,event,skill);
    assert(sky);
    assert.equal(reads,before+1);
    assert.equal(selected,'texture/'+names[row][0].toLowerCase()+'.tex');
    const {indices,positions,uvLayers,groups,horizon} = sky;
    assert.equal(indices.length,1440);
    assert.equal(positions.length,265*3);
    assert(positions.every(Number.isFinite) && uvLayers.every(Number.isFinite));
    assert(horizon.every(n=>n>=0 && n<=1));
    for (let i=0; i<265; ++i) {
      for (let axis=0;axis<3;++axis) assert.equal(positions[i*3+axis],h.getFloat32(36+i*20+axis*4,true));
      for (let axis=0;axis<2;++axis) assert.equal(uvLayers[i*3+axis],h.getFloat32(48+i*20+axis*4,true));
      assert.equal(uvLayers[i*3+2],0);
    }
    for (let i=0;i<indices.length;++i) {
      assert(indices[i]<265);
      assert.equal(indices[i],h.getUint16(40+265*20+2*i,true));
    }
    assert.equal(groups.length,1);
    const [map] = groups[0].images[0];
    assert.equal(map.width,256);
    assert.equal(map.height,256);
    assert.equal(map.environment & 0x10001,65536);
    assert(map.rgba.every((n,i)=>i%4!==3 || n===255));
    variants.add(row);
  };
  for(let i=0;i<16;++i) await check({city,amateur:{timeOfDay:i>>2,weather:i&3}});
  assert.equal(images.size,16);
  assert.equal(variants.size,16);
  variants.clear();
  const events=await raceEntries(core,city);
  for(const entry of events) {
    await check(entry,'amateur');
    await check(entry,'pro');
  }
  console.log(JSON.stringify({city,variants:images.size,events:events.length,presetsChecked:events.length*2,
    variantsInUse:variants.size,vertices:265,triangles:480,reads}));
}
