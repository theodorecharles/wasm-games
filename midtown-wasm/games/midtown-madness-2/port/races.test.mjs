import assert from 'node:assert/strict';
import test from 'node:test';
import { openArchive } from './archive.mjs';
import { bundleDave } from './fixtures.mjs';
import { decodeRaceMap, decodeRaceTable, decodeWaypoints, loadRace, raceEntries, racePose } from './races.mjs';

const columns = 'CarType,TimeofDay,Weather,Opponents,Cops,Ambient,Peds,NumLaps,TimeLimit,Difficulty';
const table = 'Description, ' + columns + ', ' + columns + '\r\n' +
  'fixture,0,1,2,2,0,.3,.4,1,99,1,0,3,1,0,1,.1,.2,4,75,2\r\n';
const header = 'x,y,z,a,radius,frame rate,state changes,texture changes,msg';
const samples = '1,2,3,-270,5,0,0,0,\r\n6,2,3,90,7,0,0,0,gate\r\n6,2,0,0,2,0,0,0,\r\n';
const waypoints = header + '\r\n' + samples;
const info = 'MapName=sample\nRaceDir=sample\nBlitzCount=0\nCircuitCount=0\n' +
  'CheckpointCount=1\nCheckpointNames=First course\n';
const mapHeader = '[Speed Limit]\n20\n[Exceptions]\n0\n[Police]\n0\n# comment\n[Opponent]\n';
const map = mapHeader + '1\ncar01 RaCe0-a-0.opp .5 1 2 3 4 5 6 7 8 9\n';
const data = {
  'TUNE/sample.cinfo': info,
  'race/sample/mmracedata.csv': table,
  'race/sample/race0waypoints.csv': waypoints,
  'race/sample/race0.aimap': map,
  'race/sample/race0.aimap_p': mapHeader + '0\n',
  'race/sample/race0-a-0.opp': 'unused synthetic path contents',
  'race/sample/race0-a-1.opp': 'unreferenced path',
  'race/sample/race1waypoints.csv': 'developer leftover'
};
function fixture(files = data) {
  return openArchive(bundleDave(Object.fromEntries(
    Object.entries(files).map(([key, value]) => [key, Buffer.from(value)]))));
}

test('archive manifest selects standard races, active references and both skill groups lazily', async () => {
  const archive = await fixture();
  const reads = [];
  const source = {...archive, read: name => { reads.push(name); return archive.read(name); }};
  const entries = await raceEntries(source, 'SAMPLE');
  assert.deepEqual(reads, ['tune/sample.cinfo', 'race/sample/mmracedata.csv']);
  assert.equal(entries.length, 1);
  const [entry] = entries;
  assert.equal(entry.name, 'First course');
  assert.equal(entry.id, 'race0');
  assert.equal(entry.amateur.ambient, 0.3);
  assert.equal(entry.amateur.opponents, 2);
  assert.equal(entry.pro.numLaps, 4);
  assert.equal(entry.pro.timeLimit, 75);
  const event = await loadRace(source, entry);
  assert.deepEqual(reads.slice(2), [entry.waypoints, 'race/sample/race0.aimap', 'race/sample/race0.aimap_p']);
  assert.equal(event.start, event.points[0]);
  assert.deepEqual(event.checkpoints, event.points.slice(1));
  assert.equal(event.checkpoints[0].message, 'gate');
  assert.equal(event.checkpoints[1].radius, 2);
  assert.equal(event.start.angle, -270);
  assert.deepEqual(event.opponentPaths, {amateur: ['race/sample/race0-a-0.opp'], pro: []});
  assert.deepEqual(event.opponentCountMismatch, {amateur: true, pro: false});
  assert.equal(event.opponents.amateur[0].model, 'car01');
  assert.deepEqual(event.opponents.amateur[0].parameters, [.5,1,2,3,4,5,6,7,8,9]);
});

test('both waypoint headers preserve authored values and the exact label of column five', () => {
  const old = waypoints.replace('radius,frame rate', 'poly count,frane rate');
  const modern = decodeWaypoints(Buffer.from(waypoints));
  const legacy = decodeWaypoints(Buffer.from(old));
  assert.equal(modern.radiusColumn, 'radius');
  assert.equal(legacy.radiusColumn, 'poly count');
  assert.deepEqual(legacy.points, modern.points);
});

test('authored headings produce right-handed local -Z forward poses without modifying origin', () => {
  for (const [angle, dx, dz] of [[0,0,-1], [90,1,0], [-90,-1,0], [180,0,1], [450,1,0], [-270,1,0]]) {
    const pose = racePose({x: 12, y: -5, z: 6, angle});
    assert.deepEqual(pose.slice(9), [12, -5, 6]);
    assert(Math.abs(-pose[6] - dx) < 1e-10 && Math.abs(-pose[8] - dz) < 1e-10);
    assert(Math.abs(pose[0] * pose[8] - pose[6] * pose[2] - 1) < 1e-10);
  }
  assert.throws(() => racePose({x: NaN, y: 1, z: 2, angle: 3}), /pose/);
  assert.throws(() => racePose({x: 0, y: 1, z: 2, angle: Infinity}), /pose/);
});

test('bounded records reject incomplete or malformed waypoint and configuration data', () => {
  for (const bad of [samples, header + '\n1,2,3,4,5,0,0,0,', waypoints.replace('5,0,0,0,', '0,0,0,0,'),
    waypoints.replace('1,2,3', '1,2'), waypoints.replace('1,2,3', '1,,3'), waypoints.replace('1,2,3', '1,2,1e99'),
    waypoints.replace('1,2,3', '1,2,NaN'), waypoints.replace('1,2,3', '1,2,0x10'), waypoints + '\0']) {
    assert.throws(() => decodeWaypoints(Buffer.from(bad)), /Invalid race/);
  }
  for (const bad of [table.replace('CarType', 'Other'), table.replace('fixture,0', 'fixture,1.5'),
    table.replace('99,1', '99'), table.replace('99,1', '-1,1'), table.replace('99,1', '1e999,1')]) {
    assert.throws(() => decodeRaceTable(Buffer.from(bad)), /Invalid race/);
  }
  assert.throws(() => decodeRaceTable(new Uint8Array(256 * 1024 + 1)), /size/);
  assert.throws(() => decodeWaypoints(Buffer.from('x\n'.repeat(4099))), /row count/);
});

test('city metadata must agree with the map directory, names and table length', async () => {
  for (const bad of [info + 'MapName=sample', info.replace('RaceDir=sample', 'RaceDir=elsewhere'),
    info.replace('Count=1', 'Count=2'), info.replace('First course', ''), info.replace('Count=1', 'Count=-1')]) {
    const archive = await fixture({...data, 'TUNE/sample.cinfo': bad});
    await assert.rejects(raceEntries(archive, 'sample'), /Invalid race/);
  }
  let reads = 0;
  const fake = {files: [{name: 'tune/sample.cinfo', size: 2 ** 20}], read() { ++reads; }};
  await assert.rejects(raceEntries(fake, 'sample'), /metadata file/);
  await assert.rejects(raceEntries(fake, '../sample'), /city/);
  assert.equal(reads, 0);
});

test('AI map requires the selected skill, race and a bounded numeric parameter row', () => {
  const entry = {city: 'sample', mode: 'race', index: 0};
  for (const bad of [map.replace('RaCe0', 'race1'), map.replace('-a-', '-p-'), map.replace('RaCe0', '../race0'),
    map.replace('car01', 'bad/vehicle'), map.replace('9\n', 'x\n'), map.replace(' 9\n', '\n'),
    map.replace('[Opponent]\n1', '[Opponent]\n0'), map.replace('[Police]', '[Opponent]')]) {
    assert.throws(() => decodeRaceMap(Buffer.from(bad), entry, 'amateur'), /Invalid race/);
  }
});

test('missing and oversized paths fail before use and a changed event cannot select a different file', async () => {
  const records = {...data};
  delete records['race/sample/race0-a-0.opp'];
  const archive = await fixture(records);
  const [entry] = await raceEntries(archive, 'sample');
  await assert.rejects(loadRace(archive, entry), /metadata file .*\.opp/);
  const oversized = {...archive, files: [...archive.files, {name: 'race/sample/race0-a-0.opp', size: 2 ** 20}]};
  await assert.rejects(loadRace(oversized, entry), /metadata file .*\.opp/);
  await assert.rejects(loadRace(archive, {...entry, waypoints: 'race/sample/race1waypoints.csv'}), /entry path/);
  await assert.rejects(loadRace(archive, {...entry, index: -1}), /identifier/);
});
