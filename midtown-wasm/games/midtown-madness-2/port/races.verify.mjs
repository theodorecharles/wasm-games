// Metadata-only acceptance for the supplied core archive. No assets are
// extracted, printed or staged. Keep this Node-only tool out of the Web app.
import assert from 'node:assert/strict';
import { openAsBlob } from 'node:fs';
import { openArchive } from './archive.mjs';
import { raceEntries, loadRace, racePose } from './races.mjs';
import { decodeRoute } from './driving.mjs';

const [path] = process.argv.slice(2);
if (!path) throw new Error('Expected a path to MM2CORE.AR');
const archive = await openArchive(await openAsBlob(path));
const report = {
  format: archive.format, cities: {}, total: {events: 0, checkpoints: 0, tables: 0,
    aiMaps: 0, opponentPaths: 0, opponentSamples: 0, startsFacingNext: 0,
    startsNearOpponent: 0, eventsWithOpponents: 0, maxStartErrorDegrees: 0, maxNearestOpponentXZ: 0},
  headings: {incoming: 0, outgoing: 0, outgoingTested: 0}, radiusColumns: {}, countMismatches: []
};
const allPaths = new Set();
for (const city of ['london', 'sf']) {
  const entries = await raceEntries(archive, city);
  const counters = {blitz: 0, circuit: 0, race: 0, checkpoints: 0, opponentPaths: 0};
  const ids = new Set();
  for (const entry of entries) {
    assert(!ids.has(entry.id));
    ids.add(entry.id);
    const event = await loadRace(archive, entry);
    ++counters[entry.mode];
    ++report.total.events;
    report.radiusColumns[event.radiusColumn] = (report.radiusColumns[event.radiusColumn] || 0) + 1;
    assert.deepEqual(event.points, [event.start, ...event.checkpoints]);
    counters.checkpoints += event.checkpoints.length;
    report.total.checkpoints += event.checkpoints.length;
    for (const [i, p] of event.points.entries()) {
      const pose = racePose(p);
      assert.deepEqual(pose.slice(9), [p.x, p.y, p.z]);
      assert(Math.abs(pose[0] * pose[8] - pose[2] * pose[6] - 1) < 1e-10);
      if (i === 0) continue;
      const dot = q => -pose[6] * (q.x - p.x) - pose[8] * (q.z - p.z);
      if (dot(event.points[i - 1]) < 0) ++report.headings.incoming;
      if (event.points[i + 1]) {
        ++report.headings.outgoingTested;
        if (dot(event.points[i + 1]) > 0) ++report.headings.outgoing;
      }
    }
    const [first, next] = event.points;
    const pose = racePose(first);
    const dx = next.x - first.x, dz = next.z - first.z;
    const alignment = (-pose[6] * dx - pose[8] * dz) / Math.hypot(dx, dz);
    if (alignment > 0) ++report.total.startsFacingNext;
    const error = Math.acos(Math.max(-1, Math.min(alignment, 1))) * 180 / Math.PI;
    report.total.maxStartErrorDegrees = Math.max(report.total.maxStartErrorDegrees, error);

    let nearest = Infinity;
    for (const skill of ['amateur', 'pro']) {
      ++report.total.aiMaps;
      const paths = event.opponentPaths[skill];
      if (event.opponentCountMismatch[skill]) report.countMismatches.push({
        city, event: entry.id, skill, table: entry[skill].opponents, listed: paths.length
      });
      for (const file of paths) {
        const route = decodeRoute(await archive.read(file));
        nearest = Math.min(nearest, Math.hypot(first.x - route[0].x, first.z - route[0].z));
        ++counters.opponentPaths;
        ++report.total.opponentPaths;
        report.total.opponentSamples += route.length;
        allPaths.add(file);
      }
    }
    if (Number.isFinite(nearest)) {
      ++report.total.eventsWithOpponents;
      if (nearest < 30) ++report.total.startsNearOpponent;
      report.total.maxNearestOpponentXZ = Math.max(report.total.maxNearestOpponentXZ, nearest);
    }
  }
  report.cities[city] = counters;
  report.total.tables += new Set(entries.map(entry => entry.mode)).size;
  assert.deepEqual([counters.blitz, counters.circuit, counters.race], [10, 10, 12]);
  assert.equal(counters.checkpoints, city === 'sf' ? 303 : 265);
}
assert.equal(report.total.events, 64);
assert.equal(report.total.tables, 6);
assert.equal(report.total.aiMaps, 128);
assert.equal(report.total.checkpoints, 568);
assert.equal(report.total.startsFacingNext, report.total.events);
assert.equal(report.total.eventsWithOpponents, 44);
assert.equal(report.total.startsNearOpponent, report.total.eventsWithOpponents);
assert.equal(report.total.opponentPaths, 517);
assert.equal(report.total.opponentSamples, 11807);
assert.equal(allPaths.size, report.total.opponentPaths);
assert.deepEqual(report.radiusColumns, {radius: 27, 'poly count': 37});
assert.deepEqual(report.countMismatches, [{city: 'sf', event: 'race0', skill: 'amateur', table: 7, listed: 6}]);
console.log(JSON.stringify(report, null, 2));
