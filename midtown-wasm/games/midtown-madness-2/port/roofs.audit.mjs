// Aggregate diagnostics on the local archive only. This never writes assets.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity} from './city.mjs';
import {appendInstanceSurfaces, decodeInstances} from './instance.mjs';
import {loadRace, raceEntries} from './races.mjs';
import {appendRoofSurfaces} from './roofs.mjs';
import {buildSurfaces, instructions} from './surfaces.mjs';

if (!process.argv[2]) throw new Error('Expected path to MM2CORE.AR');
const core = await openArchive(await openAsBlob(process.argv[2]));
const key = (a, b) => Math.min(a, b) * 65536 + Math.max(a, b);
for (const {name} of core.files) {
  const id = /^city\/([^/]+)\.psdl$/i.exec(name)?.[1];
  if (!id) continue;
  const original = decodeCity(await core.read(name));
  const ops = original.rooms.slice(1).flatMap(r => [...instructions(original, r)]);
  const walls = new Map();
  for (const op of ops) {
    if (!['boundary', 'facade', 'sliver'].includes(op.kind)) continue;
    const pair = key(...op.indices);
    if (!walls.has(pair)) walls.set(pair, new Set());
    walls.get(pair).add(op.parameters[0]);
    if (op.kind !== 'sliver') walls.get(pair).add(op.parameters[1]);
  }
  let commonEdges = 0, sharedHeight = 0;
  for (const {kind, indices, parameters} of ops) {
    if (kind !== 'roof') continue;
    for (let i = 0; i < indices.length; ++i) {
      const heights = walls.get(key(indices[i], indices[(i + 1) % indices.length]));
      if (!heights) continue;
      ++commonEdges;
      if (heights.has(parameters[0])) ++sharedHeight;
    }
  }
  const city = appendRoofSurfaces(await appendInstanceSurfaces(core, id, original));
  const merged = buildSurfaces(city);
  const summary = {city: id, ...city.roofStats, commonEdges, sharedHeight, vertices: city.vertices.length / 3};
  assert.equal(merged.triangles.filter(f => f.surface === 'roof').length, summary.triangles);
  for (const f of city.roofTriangles) {
    for (const [i, n] of [f.a, f.b, f.c].entries()) {
      assert.equal(city.vertices[n * 3], original.vertices[f.sourceIndices[i] * 3]);
      assert.equal(city.vertices[n * 3 + 2], original.vertices[f.sourceIndices[i] * 3 + 2]);
      assert.equal(city.vertices[n * 3 + 1], original.heights[f.heightIndex]);
    }
  }
  if (id === 'london') {
    const race = await loadRace(core, (await raceEntries(core, id)).find(e => e.id === 'blitz2'));
    summary.roofGates = race.checkpoints.slice(2, 5).map((p, i) => {
      const hit = merged.below(p.x, p.z, p.y + 1);
      assert.equal(hit?.face.surface, 'roof');
      assert.equal(hit.y, 13);
      return {gate: i + 3, room: hit.face.room, offset: hit.face.offset, delta: hit.y - p.y};
    });
    const base = buildSurfaces(original).triangles.filter(f => f.room === 333);
    summary.towerBaseTop = Math.max(...base.flatMap(t => [t.a,t.b,t.c].map(n => original.vertices[3*n+1])));
    const instances = decodeInstances(await core.read('city/london.inst')).filter(i => i.room === 333);
    summary.towerInstances = instances.length;
    summary.towerRamps = instances.filter(i => /ramp/i.test(i.name)).length;
  }
  console.log(JSON.stringify(summary));
}
