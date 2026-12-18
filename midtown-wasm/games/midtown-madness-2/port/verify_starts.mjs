// Offline metadata consistency only. No frame loop or engine launch.
import assert from 'node:assert/strict';
import { openAsBlob } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { decodeCity } from './city.mjs';
import { appendInstanceSurfaces } from './instance.mjs';
import { appendRoofSurfaces } from './roofs.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { drivingEntries, decodeTune, decodeWheel } from './driving.mjs';
import { raceEntries, loadRace, racePose } from './races.mjs';
import { vehicleMeshEntries, decodeVehicleAssembly } from './vehiclemesh.mjs';
import { boundsEntries, decodeBound } from './bounds.mjs';
const [archive, motionFile] = process.argv.slice(2);
const {createMotion} = await import(pathToFileURL(motionFile));
const core = await openArchive(await openAsBlob(archive));
const entries = drivingEntries(core.files);
const bounds = boundsEntries(core.files);
const meshes = vehicleMeshEntries(core.files);
const models = [];
let anchors = 0, wheelMeshes = 0;
for (const [name, path] of entries.tunes) {
  if (!entries.wheels.has(name)) continue;
  const tune = decodeTune(await core.read(path));
  const wheels = [];
  for (const wheel of entries.wheels.get(name)) wheels.push(decodeWheel(await core.read(wheel)));
  const mesh = decodeVehicleAssembly(await core.read(meshes.get(name)), wheels);
  anchors += mesh.wheelCount;
  wheelMeshes += mesh.wheels.length;
  const bound = decodeBound(await core.read(bounds.get(name)));
  assert(mesh.positions.length && bound.vertices.length);
  models.push({tune, wheels});
}
assert(models.length);
const report = {models: models.length, anchors, wheelMeshes, cities: {}};
for (const city of ['sf', 'london']) {
  const geometry = appendRoofSurfaces(await appendInstanceSurfaces(core, city,
    decodeCity(await core.read('city/' + city + '.psdl'))));
  const surfaces = buildSurfaces(geometry);
  const entries = await raceEntries(core, city);
  assert(entries.length);
  const counts = {starts: entries.length, supported: 0, unsupported: 0, partialWheelSupport: 0,
    instanceSupported: 0, instances: geometry.instanceStats};
  for (const entry of entries) {
    const race = await loadRace(core, entry);
    const pose = racePose(race.start);
    for (const model of models) {
      try {
        const motion = await createMotion({...model, surfaces, pose});
        const state = motion.snapshot();
        assert(state.pose.every(Number.isFinite));
        assert(Math.abs(state.pose[9] - pose[9]) < 0.001 && Math.abs(state.pose[11] - pose[11]) < 0.001);
        if (state.support < model.wheels.length) ++counts.partialWheelSupport;
        const hit = surfaces.below(state.pose[9], state.pose[11], state.pose[10] + 0.001);
        assert(hit && Math.abs(hit.y - state.pose[10]) < 0.001);
        if (hit.face.instance) ++counts.instanceSupported;
        ++counts.supported;
      } catch (error) {
        if (!/Insufficient indexed ground/.test(error.message)) throw error;
        ++counts.unsupported;
      }
    }
  }
  report.cities[city] = counts;
}
console.log(JSON.stringify(report, null, 2));
assert(Object.values(report.cities).every(city => !city.unsupported && !city.partialWheelSupport),
  'One or more recorded starts lack wheel support');
