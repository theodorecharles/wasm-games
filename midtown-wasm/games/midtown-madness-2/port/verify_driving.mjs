import assert from 'node:assert/strict';
import { openAsBlob } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { decodeCity } from './city.mjs';
import { appendInstanceSurfaces } from './instance.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { drivingEntries, decodeRoute, decodeTune, decodeWheel, inspectPose } from './driving.mjs';

const [archive, frameFile] = process.argv.slice(2);
if (!archive || !frameFile) throw new Error('Expected MM2CORE.AR and built dist/frame.mjs');
const { createFrame } = await import(pathToFileURL(frameFile));
const core = await openArchive(await openAsBlob(archive));
const {tunes, wheels, routes} = drivingEntries(core.files);
assert(tunes.size && wheels.size && routes.size, 'Expected vehicle and race data');
for (const file of tunes.values()) decodeTune(await core.read(file));
const models = new Map();
let wheelCount = 0;
for (const [model, files] of wheels) {
  const records = [];
  for (const file of files) records.push(decodeWheel(await core.read(file)));
  wheelCount += records.length;
  if (tunes.has(model)) models.set(model, records);
}
const matched = [...models.values()];
assert(matched.length, 'No direct matches between vehicle tunes and wheel records');
let pose, surfaces, route, sample, anchors;
const frame = await createFrame({update() {
  pose = inspectPose(frame, surfaces, route, sample, anchors);
}});
const report = {tunes: tunes.size, wheelCount, matchedModels: matched.length, cities: {}};
let samples = 0;
for (const [city, paths] of routes) {
  surfaces = buildSurfaces(await appendInstanceSurfaces(core, city, decodeCity(await core.read('city/' + city + '.psdl'))));
  const counts = {routes: paths.length, samples: 0, originsWithSurface: 0,
    originsWithinOneUnit: 0, aboveCeilingOnly: 0, withoutGeometry: 0,
    wheelProbes: 0, wheelsWithSurface: 0};
  for (const file of paths) {
    route = decodeRoute(await core.read(file));
    for (sample = 0; sample < route.length; ++sample) {
      // Rotate matched models to exercise all anchors across the supplied
      // paths. This does not assign any model to a particular race.
      anchors = matched[samples % matched.length];
      assert(frame.step(samples++, {draw: false}));
      ++counts.samples;
      const {x, y, z} = route[sample];
      const {point, surface} = pose.origin;
      assert.deepEqual([...point], [x, y, z].map(Math.fround));
      if (surface) {
        ++counts.originsWithSurface;
        if (Math.abs(surface.y - y) <= 1) ++counts.originsWithinOneUnit;
      } else if (surfaces.below(point[0], point[2])) ++counts.aboveCeilingOnly;
      else ++counts.withoutGeometry;
      for (const [i, wheel] of pose.wheels.entries()) {
        const radius = Math.hypot(...wheel.point.map((v, j) => v - point[j]));
        assert(Math.abs(radius - Math.hypot(...anchors[i].anchor)) < 0.001, 'Wheel distance changed');
        ++counts.wheelProbes;
        if (wheel.surface) ++counts.wheelsWithSurface;
      }
    }
  }
  report.cities[city] = counts;
}
console.log(JSON.stringify(report, null, 2));
