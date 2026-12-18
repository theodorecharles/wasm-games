// Read-only local data check. No frame, rendering or simulation required.
import { openAsBlob } from 'node:fs';
import { openArchive } from './archive.mjs';
import { decodeCity } from './city.mjs';
import { drivingEntries, decodeRoute } from './driving.mjs';
import { buildMedians } from './medians.mjs';
import { buildSurfaces } from './surfaces.mjs';

if (!process.argv[2]) throw new Error('Expected path to MM2CORE.AR');
const core = await openArchive(await openAsBlob(process.argv[2]));
const {routes} = drivingEntries(core.files);
for (const {name} of core.files) {
  const key = /^city\/([^/]+)\.psdl$/i.exec(name)?.[1];
  if (!key) continue;
  const city = decodeCity(await core.read(name));
  const medians = buildMedians(city);
  const counts = {key, ...medians.stats, triangles: medians.triangles.length};
  if (routes.has(key)) {
    const ground = buildSurfaces(city);
    Object.assign(counts, {paths: routes.get(key).length, samples: 0, aboveOnly: 0,
      noGeometry: 0, inMedian: 0, outsideMedianRoom: 0, rooms: {}});
    for (const file of routes.get(key)) {
      const route = decodeRoute(await core.read(file));
      for (const sample of route) {
        ++counts.samples;
        const x = Math.fround(sample.x), z = Math.fround(sample.z);
        if (ground.below(x, z, sample.y + 1)) continue;
        if (ground.below(x, z)) { ++counts.aboveOnly; continue; }
        ++counts.noGeometry;
        const face = medians.at(x, z);
        if (!face) continue;
        ++counts.inMedian;
        if (!city.contains(face.room, x, z)) ++counts.outsideMedianRoom;
        const row = counts.rooms[face.room] ??= {profile: face.profile, samples: 0};
        ++row.samples;
      }
    }
  }
  console.log(JSON.stringify(counts));
}
