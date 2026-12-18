// Node only. Report aggregate geometry metadata and failing gate ordinals.
// No vehicle state, original geometry or waypoint coordinates are emitted.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {decodeCity} from './city.mjs';
import {appendInstanceSurfaces} from './instance.mjs';
import {appendRoofSurfaces} from './roofs.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {raceEntries, loadRace} from './races.mjs';
import {buildReachability} from './reach.mjs';

const [archive, ...options] = process.argv.slice(2);
if (!archive || !options.every(v => ['--strict', '--without-roofs'].includes(v))) {
  throw new Error('Expected MM2CORE.AR [--strict] [--without-roofs]');
}
const core = await openArchive(await openAsBlob(archive));
for (const city of ['london', 'sf']) {
  const base = await appendInstanceSurfaces(core, city, decodeCity(await core.read('city/' + city + '.psdl')));
  const roofs = !options.includes('--without-roofs');
  const geometry = roofs ? appendRoofSurfaces(base) : base;
  const surfaces = buildSurfaces(geometry);
  const races = [];
  for (const entry of await raceEntries(core, city)) races.push(await loadRace(core, entry));
  for (const seam of [0, 1e-5]) {
    const graph = buildReachability(geometry, surfaces, 1, seam);
    const stats = {city, roofs, seam, ...graph.stats, events: races.length, starts: 0, complete: 0,
      gates: 0, returns: 0, center: 0, supported: 0, linked: 0, fromStart: 0, ordered: 0,
      filteredComplete: 0, issues: []};
    for (const race of races) {
      const result = graph.event(race);
      stats.starts += +result.start;
      stats.complete += +result.complete;
      if (!result.start) stats.issues.push({id: race.id, gate: 'start'});
      for (const leg of result.legs) {
        if (leg.gate === 'return') ++stats.returns;
        else ++stats.gates;
        for (const key of ['center', 'supported', 'linked', 'fromStart', 'ordered']) stats[key] += +leg[key];
        if (!leg.linked || !leg.fromStart) {
          stats.issues.push({id: race.id, gate: leg.gate, supported: leg.supported,
            linked: leg.linked, fromStart: leg.fromStart});
        }
      }
      // Re-evaluate the reduced route separately. Never count a filtered
      // layout as an intact course or omit a circuit return.
      const checkpoints = race.checkpoints.filter((_, i) => result.legs[i].fromStart);
      if (checkpoints.length && graph.event({...race, checkpoints}).complete) ++stats.filteredComplete;
    }
    console.log(JSON.stringify(stats));
    assert.equal(stats.events, 32);
    assert.equal(stats.starts, 32);
    assert.equal(stats.returns, 10);
    assert.equal(stats.gates, city === 'london' ? 265 : 303);
    assert.equal(stats.filteredComplete, stats.events);
    // Acceptance covers the challenge's configured seam. The strict option
    // also rejects a discontinuity visible only at zero seam tolerance.
    if ((options.includes('--strict') || (roofs && seam > 0)) && stats.complete !== stats.events) {
      process.exitCode = 1;
    }
  }
}
