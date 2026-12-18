import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {drivingEntries,decodeWheel} from './driving.mjs';
import {decodeVehicleAssembly,vehicleMeshEntries} from './vehiclemesh.mjs';
import {loadPaint,vehicleMaterials} from './materials.mjs';
import {loadPov} from './pov.mjs';

const path = process.argv[2] ?? process.env.HOME + '/wasm-game-data/midtown/midtown-madness-2';
const archive = name => openAsBlob(path + '/' + name + '.AR').then(openArchive);
const core = await archive('MM2CORE'), textures = await archive('MM2TEX');
const entries = vehicleMeshEntries(core.files), {wheels} = drivingEntries(core.files);
const stats = {models:entries.size,fixedCameras:0,paints:0,shaderSlots:0,meshParts:0,textured:0,untextured:0,
  maps:0,levels:0,maxBytes:0};
const keys = new Set();
for (const [model,path] of entries) {
  const data = await core.read(path);
  const records = await Promise.all(wheels.get(model).map(n => core.read(n).then(decodeWheel)));
  const mesh = decodeVehicleAssembly(data,records);
  if (await loadPov(core,model,mesh)) ++stats.fixedCameras;
  const rows = vehicleMaterials(data);
  stats.meshParts += mesh.wheels.length + 1;
  for (const [i,row] of rows.entries()) {
    stats.paints++;
    stats.shaderSlots += row.length;
    const selected = await loadPaint(textures,mesh,rows,i);
    const maps = new Set();
    let bytes = 0;
    for (const part of [mesh,...mesh.wheels]) {
      for (const {material} of part.groups) {
        const image = selected[material];
        if (row[material] === null) {
          assert.equal(image,null);
          stats.untextured++;
          continue;
        }
        assert(image?.length);
        keys.add(row[material].toLowerCase());
        stats.textured++;
        if (maps.has(image)) continue;
        maps.add(image);
        for (const [mip,{width,height,rgba}] of image.entries()) {
          assert.equal(width,Math.max(1,image[0].width >> mip));
          assert.equal(height,Math.max(1,image[0].height >> mip));
          assert.equal(rgba.length,4*width*height);
          bytes += rgba.byteLength;
          stats.levels++;
        }
      }
    }
    stats.maxBytes = Math.max(stats.maxBytes,bytes);
    stats.maps += maps.size;
  }
}
assert.deepEqual([stats.models,stats.paints,stats.shaderSlots,stats.meshParts,stats.textured,
  stats.untextured,keys.size],[22,92,1939,114,1546,365,690]);
assert.equal(stats.fixedCameras,17);
console.log(JSON.stringify({...stats,uniqueMaps:keys.size},null,2));
