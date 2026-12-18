// Read owner data in memory. Emit aggregate format evidence only.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity,cityEntries} from './city.mjs';
import {buildWalls} from './walls.mjs';
import {loadFacades} from './facades.mjs';
const dir = process.argv[2] || process.env.HOME + '/wasm-game-data/midtown/midtown-madness-2';
const core = await openArchive(await openAsBlob(dir + '/MM2CORE.AR'));
const textures = await openArchive(await openAsBlob(dir + '/MM2TEX.AR'));
for (const file of cityEntries(core.files)) {
  const city = decodeCity(await core.read(file)), walls = buildWalls(city);
  const rows = [...walls.segments].filter(s => s.kind === 'facade');
  if (!rows.length) {
    assert.equal(await loadFacades(city,walls,textures),null);
    continue;
  }
  function key({a,b,room}) { return room + '/' + Math.min(a,b) + '/' + Math.max(a,b); }
  const top = new Map(walls.segments.filter(s => s.kind === 'boundary')
    .map(s => [key(s),city.heights[s.parameters[1]]]));
  const high = new Map();
  let reversed = 0;
  for (const f of rows) {
    const [a,b,,v] = f.parameters;
    if (v > 32767) { ++reversed; assert(city.heights[b]<city.heights[a]); }
    high.set(key(f),Math.max(high.get(key(f)) ?? -Infinity,city.heights[b]));
  }
  const scene = await loadFacades(city,walls,textures);
  const {stats,indices,positions,groups,normals,uvLayers} = scene;
  const shaded = await loadFacades(city,walls);
  assert.deepEqual(positions,shaded.positions);
  assert.deepEqual(normals,shaded.normals);
  assert.equal(shaded.groups.length,1);
  assert.equal(shaded.indices.length,indices.length);
  assert.equal(stats.textured,stats.facade + stats.sliver);
  assert(indices.every(i => i*3<positions.length));
  assert(normals.every(Number.isFinite) && positions.every(Number.isFinite) && uvLayers.every(Number.isFinite));
  let pixels = 0, entries = 0;
  for (const {first,count,images} of groups) {
    assert.equal(first,entries);
    entries += count;
    assert(images.length<=256);
    for (let i=first; i<first+count;i++) {
      const layer = uvLayers[indices[i]*3+2];
      assert(Number.isInteger(layer) && layer>=0 && layer<images.length);
    }
    for (const image of images) for (const mip of image) {
      pixels+=mip.rgba.byteLength;
      assert.equal(mip.rgba.length,mip.width*mip.height*4);
    }
  }
  assert.equal(entries,indices.length);
  assert(pixels<=12*1024*1024);
  console.log(JSON.stringify({file,facadePairs:high.size,topMatches:[...high].filter(([k,y])=>top.get(k)===y).length,
    reversed, ...stats,batches:groups.length,triangles:indices.length/3,mipBytes:pixels,
    geometryBytes:indices.byteLength+positions.byteLength+normals.byteLength+uvLayers.byteLength}));
}
