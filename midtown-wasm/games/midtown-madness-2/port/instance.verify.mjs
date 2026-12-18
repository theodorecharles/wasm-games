// Offline geometry acceptance against the owner's archive. No engine,
// vehicle simulation or asset extraction is involved.
import assert from 'node:assert/strict';
import { openAsBlob } from 'node:fs';
import { openArchive } from './archive.mjs';
import { cityEntries, decodeCity } from './city.mjs';
import { appendInstanceSurfaces } from './instance.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { appendRoofSurfaces } from './roofs.mjs';
import { buildReachability } from './reach.mjs';
import { drivingEntries, decodeWheel } from './driving.mjs';
import { raceEntries, loadRace, racePose } from './races.mjs';

const path = process.argv[2];
if (!path) throw new Error('Expected a path to MM2CORE.AR');
const core = await openArchive(await openAsBlob(path));
const {tunes, wheels} = drivingEntries(core.files);
const models = [];
for (const name of tunes.keys()) {
  if (!wheels.has(name)) continue;
  const anchors = [];
  for (const record of wheels.get(name)) anchors.push(decodeWheel(await core.read(record)).anchor);
  models.push(anchors);
}

const report = {models: models.length, cities: {}, events: 0, recovered: 0, unchanged: 0,
  supported: 0, partial: 0, landmark: {models: 0, wheels: 0, maxHeightError: 0}};

// Isolate the effect of the ramp with the same roof polygons in both
// graphs. Keep all identity placements. Exclude all other rotated models.
function checkRamp(city, event) {
  const geometry = appendRoofSurfaces(city);
  const ramp = face => face.room === 333 && face.instance === 'cl_towerramp_l';
  const added = geometry.instanceTriangles.filter(ramp);
  assert.equal(added.length, 31);
  assert(added.every(face => face.rotationAnchors === 12));
  const disconnected = include => {
    const instanceTriangles = geometry.instanceTriangles.filter(face =>
      !face.rotationAnchors || (include && ramp(face)));
    const surfaces = buildSurfaces({...geometry, instanceTriangles});
    const result = buildReachability(geometry, surfaces, 1, 0).event(event);
    return result.legs.filter(leg => !leg.linked).map(leg => leg.gate);
  };
  const before = disconnected(false), after = disconnected(true);
  assert.deepEqual(before, [3, 4, 6]);
  assert.deepEqual(after, []);
  report.ramp = {anchors: added[0].rotationAnchors, triangles: added.length, before, after};
}

for (const file of cityEntries(core.files)) {
  const name = file.slice(5, -5).toLowerCase();
  const original = decodeCity(await core.read(file));
  const city = await appendInstanceSurfaces(core, name, original);
  assert.deepEqual(city.vertices.subarray(0, original.vertices.length), original.vertices);
  assert.equal(city.psdlVertexCount, original.vertices.length / 3);
  assert(city.vertices.length <= 65536 * 3);
  assert.equal(city.bounds, original.bounds);
  assert.equal(city.rooms, original.rooms);
  const before = buildSurfaces(original), after = buildSurfaces(city);
  assert.equal(after.triangles.length - before.triangles.length, city.instanceTriangles.length);
  const rooms = new Set(), rotatedRooms = new Set();
  for (const face of city.instanceTriangles) {
    assert(face.area < 0);
    if (city.rooms[face.room].attributes.length) {
      assert(face.rotationAnchors >= 3);
      rotatedRooms.add(face.room);
    } else assert.equal(face.rotationAnchors, 0);
    assert([face.a, face.b, face.c].every(i => i >= city.psdlVertexCount && i < city.vertices.length / 3));
    rooms.add(face.room);
  }
  report.cities[name] = {...city.instanceStats, groundRooms: rooms.size,
    rotatedRooms: rotatedRooms.size, mergedVertices: city.vertices.length / 3};
  if (name !== 'sf' && name !== 'london') continue;
  assert.equal(city.instanceStats.placed - city.instanceStats.rotated, city.instanceStats.emptyRooms);
  for (const entry of await raceEntries(core, name)) {
    ++report.events;
    const event = await loadRace(core, entry);
    if (name === 'london' && entry.id === 'blitz2') checkRamp(city, event);
    const {start} = event;
    const {x, y, z} = start, pose = racePose(start);
    const old = before.below(x, z, y + 1), hit = after.below(x, z, y + 1);
    assert(hit && hit.normal[1] >= 0.5 && y - hit.y <= 3);
    if (old) {
      assert.deepEqual(hit, old);
      ++report.unchanged;
    } else {
      assert.equal(name, 'london');
      assert.equal(entry.id, 'blitz6');
      assert.equal(hit.face.room, 212);
      assert.equal(hit.face.instance, 'cl_stpauls_l');
      assert.equal(hit.face.offset, 41);
      assert(Math.abs(hit.y - y) < 0.000001);
      ++report.recovered;
    }
    for (const anchors of models) {
      let count = 0;
      for (const [u, , v] of anchors) {
        const wx = x + pose[0] * u + pose[6] * v;
        const wz = z + pose[2] * u + pose[8] * v;
        const wheel = after.below(wx, wz, hit.y + 1);
        if (wheel && Math.abs(wheel.y - hit.y) <= 1 && wheel.normal[1] >= 0.5) ++count;
        if (!old) {
          assert.equal(wheel?.face.instance, hit.face.instance);
          assert.equal(wheel?.face.offset, hit.face.offset);
          ++report.landmark.wheels;
          report.landmark.maxHeightError = Math.max(report.landmark.maxHeightError, Math.abs(y - wheel.y));
        }
      }
      assert(count > anchors.length / 2);
      if (count !== anchors.length) ++report.partial;
      if (!old) ++report.landmark.models;
      ++report.supported;
    }
  }
}
assert.equal(report.events, 64);
assert(report.ramp);
assert.equal(report.unchanged, 63);
assert.equal(report.recovered, 1);
assert.equal(report.supported, 1408);
assert.equal(report.landmark.models, 22);
assert.equal(report.landmark.wheels, 94);
assert(report.landmark.maxHeightError < 0.000001);
console.log(JSON.stringify(report, null, 2));
