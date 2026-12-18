// Metadata-only owner check using the existing native Matrix34 frame adapter.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {openArchive} from './archive.mjs';
import {decodeCity} from './city.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {boundsEntries, decodeBound, createBoundsQuery} from './bounds.mjs';
import {drivingEntries, decodeRoute, inspectPose} from './driving.mjs';

const [source, module] = process.argv.slice(2);
if (!source || !module) throw new Error('Expected MM2CORE.AR and compiled dist/frame.mjs');
const archive = await openArchive(await openAsBlob(source));
const files = boundsEntries(archive.files);
const {tunes, wheels, routes} = drivingEntries(archive.files);
const {createFrame} = await import(pathToFileURL(module));
const report = {bounds: 0, named: files.size, vertices: 0, materials: 0, triangles: 0, quads: 0,
  tuneMatches: 0, models: 0, cities: {}};
for (const {name} of archive.files) {
  if (!/\.bnd$/i.test(name)) continue;
  const data = decodeBound(await archive.read(name));
  ++report.bounds;
  report.vertices += data.vertices.length;
  report.materials += data.materials.length;
  for (const polygon of data.polygons) {
    if (polygon.indices.length === 3) ++report.triangles;
    else ++report.quads;
  }
}

const models = [];
for (const model of tunes.keys()) {
  if (files.has(model)) ++report.tuneMatches;
  if (!wheels.has(model)) continue;
  assert(files.has(model), 'No direct vehicle bound for a tune with wheel anchors');
  const bound = decodeBound(await archive.read(files.get(model)));
  const used = new Set(bound.polygons.flatMap(p => p.indices));
  models.push({bound, used});
}
report.models = models.length;
assert(models.length && routes.size);

let route, sample, surfaces, probe, model, result, ceiling;
const frame = await createFrame({update() {
  const pose = inspectPose(frame, surfaces, route, sample);
  ceiling = pose.origin.point[1] + 1;
  result = probe(frame, model.bound, ceiling);
}});
let step = 0;
for (const [cityName, paths] of routes) {
  const city = decodeCity(await archive.read('city/' + cityName + '.psdl'));
  surfaces = buildSurfaces(city);
  probe = createBoundsQuery(city, surfaces);
  const stats = {routes: paths.length, samples: 0, overlaps: 0, noSurface: 0, contacts: 0,
    intersectingSamples: 0, vertexComparisons: 0, smallerThanVertexEstimate: 0, overlapWithoutVertex: 0};
  for (const file of paths) {
    route = decodeRoute(await archive.read(file));
    for (sample = 0; sample < route.length; sample++) {
      // Probe each pose independently. Cycling available bounds tests load
      // coverage without guessing which vehicle belongs to a race.
      model = models[step % models.length];
      assert(frame.step(step++, {draw: false}));
      ++stats.samples;
      assert(result.footprint.length >= 3);
      let baseline = Infinity;
      for (const id of model.used) {
        const [x, y, z] = result.vertices[id];
        const surface = surfaces.below(x, z, ceiling);
        if (!surface) continue;
        ++stats.vertexComparisons;
        baseline = Math.min(baseline, y - surface.y);
      }
      if (!result.closest) {
        assert.equal(baseline, Infinity);
        assert.equal(result.clearance, null);
        assert.equal(result.contacts, 0);
        ++stats.noSurface;
        continue;
      }
      ++stats.overlaps;
      const [x, floor, z] = result.closest.point;
      const gap = result.clearance;
      assert(Number.isFinite(gap) && floor <= ceiling + 1e-7);
      assert(model.bound.materials.includes(result.closest.material));
      assert(gap <= baseline + 1e-5, 'A projected vertex was lower than the polygon minimum');
      const hit = surfaces.below(x, z, ceiling + 1e-7);
      assert(hit && Math.abs(hit.y - floor) < 1e-5, 'Closest point was not on the upper terrain');
      if (!Number.isFinite(baseline)) ++stats.overlapWithoutVertex;
      else if (baseline - gap > 1e-5) ++stats.smallerThanVertexEstimate;
      if (result.contacts) {
        assert(gap <= 1e-6);
        ++stats.intersectingSamples;
        stats.contacts += result.contacts;
      }
    }
  }
  report.cities[cityName] = stats;
}
console.log(JSON.stringify(report, null, 2));
