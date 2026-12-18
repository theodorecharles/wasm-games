// Read only decoded metadata. Print aggregate counts, never vertex or route data.
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity, cityEntries} from './city.mjs';
import {drivingEntries, decodeRoute} from './driving.mjs';
import {buildWalls} from './walls.mjs';

if (!process.argv[2]) throw new Error('Expected path to MM2CORE.AR');
const core = await openArchive(await openAsBlob(process.argv[2]));
const {routes} = drivingEntries(core.files);
for (const name of cityEntries(core.files)) {
  const key = name.slice(5, -5);
  const city = decodeCity(await core.read(name));
  const {segments, stats, sweep} = buildWalls(city);
  const boundary = s => s.kind === 'boundary';
  const pair = ({a, b}) => Math.min(a, b) * 65536 + Math.max(a, b);
  const ids = new Set(segments.filter(boundary).map(pair));
  const local = new Set(segments.filter(boundary).map(s => s.room + '/' + pair(s)));
  const result = {key, ...stats, segments: segments.length, boundaryPairs: ids.size};
  for (const kind of ['boundary', 'facade', 'sliver']) {
    const group = segments.filter(s => s.kind === kind);
    result[kind] = {
      nondegenerate: group.length,
      nonlevel: group.filter(({a,b}) => city.vertices[3*a+1] !== city.vertices[3*b+1]).length,
      noBoundary: group.filter(s => !ids.has(pair(s))).length,
      noLocalBoundary: group.filter(s => !local.has(s.room + '/' + pair(s))).length,
      firstOutsideHeightTable: group.filter(s => s.parameters[0] >= city.heights.length).length,
      secondOutsideHeightTable: group.filter(s => s.parameters[1] >= city.heights.length).length,
    };
  }
  if (routes.has(key)) {
    const checks = result.paths = {routes: 0, spans: 0, crossing: 0, boundary: 0, facade: 0, sliver: 0};
    for (const file of routes.get(key)) {
      const route = decodeRoute(await core.read(file));
      ++checks.routes;
      for (let i = 1; i < route.length; ++i) {
        const p = route[i-1], q = route[i];
        const from = [p.x, p.y, p.z], to = [q.x, q.y, q.z];
        ++checks.spans;
        // A zero-radius straight chord between stored samples. No width,
        // steering, interpolation model, vertical reach or response is assumed.
        if (!sweep(from, to)) continue;
        ++checks.crossing;
        for (const kind of ['boundary', 'facade', 'sliver']) {
          if (sweep(from, to, 0, s => s.kind === kind)) ++checks[kind];
        }
      }
    }
  }
  console.log(JSON.stringify(result));
}
