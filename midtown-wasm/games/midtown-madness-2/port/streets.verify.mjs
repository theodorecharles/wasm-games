// Read-only coverage report for local PSD0 and TEX. No pixels, geometry
// or archive entries leave memory. No game or graphics context required.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity,cityEntries} from './city.mjs';
import {appendInstanceSurfaces} from './instance.mjs';
import {appendRoofSurfaces} from './roofs.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {loadStreets} from './streets.mjs';
import {raceEntries,loadRace} from './races.mjs';

const dir = process.argv[2] || process.env.HOME + '/wasm-game-data/midtown/midtown-madness-2';
const core = await openArchive(await openAsBlob(dir + '/MM2CORE.AR'));
const archive = await openArchive(await openAsBlob(dir + '/MM2TEX.AR'));
for (const file of cityEntries(core.files)) {
  const name = file.slice(5,-5).toLowerCase();
  const city = appendRoofSurfaces(await appendInstanceSurfaces(core,name,decodeCity(await core.read(file))));
  const s = buildSurfaces(city);
  const before = structuredClone(s.triangles);
  const scene = await loadStreets(city,s,archive);
  assert.deepEqual(before,s.triangles);
  assert.equal(await loadStreets(city,s,null),null);
  const {groups,indices,positions,uvLayers,replaced,stats} = scene;
  assert.equal(replaced.size,stats.textured);
  assert.equal(replaced.size*3,indices.length);
  assert.equal(replaced.size*9,positions.length);
  assert.equal(positions.length,uvLayers.length);
  assert(positions.every(Number.isFinite) && uvLayers.every(Number.isFinite));
  const coverage = {}, sources = [];
  let ignored = 0, unresolved = 0;
  for (const face of s.triangles) {
    if (face.surface === 'roof' || face.instance) {
      assert(!replaced.has(face));
      ++ignored;
      continue;
    }
    const row = coverage[face.surface] ??= {total:0,mapped:0};
    ++row.total;
    if (!replaced.has(face)) {
      if (!city.textures[face.texture]) ++unresolved;
      else if (face.surface!=='ground') {
        assert(['sfai','variant'].includes(name) && face.surface==='intersection');
        assert.equal(city.textures[face.texture],'r1_f');
      }
      continue;
    }
    ++row.mapped;
    const n = sources.length*9;
    for (const [k,id] of [face.a,face.b,face.c].entries())
      for (let t=0;t<3;++t) assert.equal(positions[n+k*3+t],city.vertices[id*3+t]);
    sources.push(face);
  }
  const seen = new Set();
  let total = 0, mipBytes = 0, maps = 0;
  for (const {images,first,count} of groups) {
    assert.equal(first,total);
    assert.equal(count%3,0);
    assert(images.length>0 && images.length<=256);
    maps+=images.length;
    for (const image of images) {
      assert(image.every(mip=>mip.rgba.every((n,i)=>i%4!==3 || n>=128)));
      for (const mip of image) mipBytes+=mip.rgba.length;
    }
    for (let i=first;i<first+count;i+=3) {
      const p = indices[i];
      assert(p%3===0 && p+2<indices.length && !seen.has(p));
      seen.add(p);
      const layer = uvLayers[p*3+2];
      assert(Number.isInteger(layer) && layer>=0 && layer<images.length);
      for (let j=0;j<3;++j) {
        assert.equal(indices[i+j],p+j);
        assert.equal(uvLayers[(p+j)*3+2],layer);
      }
      for (let axis=0;axis<2;++axis) {
        if (!(images[layer][0].environment & (axis===0?1:0x10000))) continue;
        for (let j=0;j<3;++j) {
          const u = uvLayers[(p+j)*3+axis];
          assert(u>=0 && u<=1);
        }
      }
      // Clamped T on lane textures cannot tile along the road axis.
      if (images[layer][0].environment & 0x10000 && sources[p/3].surface==='road') {
        for(let j=0;j<3;j++) assert([0,.5,1].includes(uvLayers[(p+j)*3+1]));
      }
    }
    total+=count;
  }
  assert.equal(total,indices.length);
  assert.equal(seen.size,replaced.size);
  assert.equal(maps,stats.textures);
  assert(mipBytes<=12*1024*1024);
  const gates = {supported:0,mapped:0};
  if (name==='london' || name==='sf') {
    for(const entry of await raceEntries(core,name)) {
      const {points} = await loadRace(core,entry);
      for(const [i,{x,y,z}] of points.entries()) {
        const face = s.below(x,z,y+2)?.face;
        if(face) ++gates.supported;
        if(replaced.has(face)) ++gates.mapped;
        if (/London.s Calling/i.test(entry.name) || (/Coit Nightmare/i.test(entry.name) && i===5))
          assert(replaced.has(face));
      }
    }
  }
  console.log(JSON.stringify({name,total:s.triangles.length-ignored,ignored,unresolved,
    ...stats,coverage,gates,batches:groups.length,mipBytes,
    geometryBytes:positions.byteLength+indices.byteLength+uvLayers.byteLength}));
}
