import test from 'node:test';
import assert from 'node:assert/strict';
import {vehicleCatalog, cityCatalog} from './catalog.mjs';

const sample = [
  'BaseName=vpalpha', 'Description=Test Model', 'Colors=Dark Blue|Silver|Orange!',
  'Horsepower=120\t', 'Top Speed=59 \t', 'Durability=125000', 'Mass=2050',
  'Order=-1', 'ScoringBias=1.5'
].join('\r\n') + '\r\n\r\n\r\n';
const city = [
  'LocalizedName=Test Town', 'MapName=town', 'RaceDir=Town',
  'BlitzCount=2', 'BlitzNames=First|Second', 'CircuitCount=1',
  'CircuitNames=Third', 'CheckpointCount=1', 'CheckpointNames=Last! '
].join('\n');
const roster = {'tune/cars.txt': 'VPALPHA.info\r\n', 'tune/VPAlpha.info': sample};
function archive(records) {
  const bytes = new Map(Object.entries(records).map(([key, value]) =>
    [key, value instanceof Uint8Array ? value : new TextEncoder().encode(value)]));
  const reads = [];
  return {files: [...bytes].map(([name, data]) => ({name, size: data.length})),
    reads, async read(name) { reads.push(name); return bytes.get(name); }};
}

test('Roster order, direct names and numeric fields survive case differences and trailing whitespace', async () => {
  const core = archive({...roster,
    'tune/cars.txt': 'VPbeta.info\r\nvpalpha.info\r\n',
    'TUNE\\VPBETA.info': sample.replace('vpalpha', 'vpBeta').replace('Test Model','Model B'),
    'tune/unlisted.info':'ignored', 'tune/other.inf':'ignored', 'tune/backup.vinfo':'ignored',
    'tune/name.info.bak':'ignored', 'geometry/vpalpha.pkg':'ignored'
  });
  const catalog = await vehicleCatalog(core);
  assert.deepEqual([...catalog.keys()], ['vpbeta','vpalpha']);
  assert.equal(catalog.get('vpbeta').description, 'Model B');
  assert.deepEqual(catalog.get('vpalpha'), {
    description: 'Test Model', colors: ['Dark Blue','Silver','Orange!'],
    horsepower: 120, topSpeed: 59, durability: 125000, mass: 2050, source: 'tune/VPAlpha.info'
  });
  assert.deepEqual(core.reads, ['tune/cars.txt','TUNE\\VPBETA.info','tune/VPAlpha.info']);
});

test('Missing, duplicate and escaping vehicle references fail without scanning aliases', async () => {
  for (const list of ['vpalpha.info\nVPALPHA.info','missing.info','../vpalpha.info',
      'vehicle/vpalpha.info','vpalpha.inf','vpalpha.info.bak','vpalpha.info\0','\r\n']) {
    await assert.rejects(vehicleCatalog(archive({...roster,'tune/cars.txt':list})));
  }
  await assert.rejects(vehicleCatalog(archive({'tune/VPAlpha.info':sample})), /entry/);
  await assert.rejects(vehicleCatalog(archive({...roster,'TUNE/vpAlpha.INFO':sample})), /index/);
});

test('Reject malformed or ambiguous records, including mismatched file and BaseName', async () => {
  for (const record of [
    sample.replace('vpalpha','other'), sample.replace('Test Model','  '),
    sample.replace('Description','WrongField'), sample.replace('Description','Description=Other\ndescription'),
    sample.replace('Dark Blue|Silver','Dark Blue||Silver'), sample.replace('Orange!', 'Orange!|'),
    sample.replace('Orange!', 'Orange!\0'), sample.replace('Silver','a'.repeat(129)),
    sample.replace('Mass=2050','Mass=2e3'), sample.replace('59 ','59mph'),
    sample.replace('125000','9007199254740992'), sample.replace('120','-1'),
    sample.replace('Mass=','mass=0\nMass='), sample.replace('Order=-1','Order-1'),
    Uint8Array.of(0xff,0xfe,0xfd)
  ]) {
    await assert.rejects(vehicleCatalog(archive({...roster,'tune/VPAlpha.info':record})));
  }
});

test('Bound metadata allocation before read and verify decoded length', async () => {
  for(const invalid of [{size:-1},{size:8193},{size:NaN},{stored:1e9}]) {
    const core = archive(roster);
    Object.assign(core.files[1], invalid);
    await assert.rejects(vehicleCatalog(core), /entry size/);
    assert.deepEqual(core.reads, ['tune/cars.txt']);
  }
  const core = archive(roster);
  core.files[1].size++;
  await assert.rejects(vehicleCatalog(core), /record length/);
});

test('City metadata preserves explicit race order and trims only label edges', async () => {
  const core = archive({'tune/Town.cinfo':city,'tune/town.info':'ignored'});
  assert.deepEqual([...(await cityCatalog(core))], [['town',{
    description:'Test Town', raceDir:'town', blitz:['First','Second'], circuit:['Third'],
    checkpoint:['Last!'], source:'tune/Town.cinfo'
  }]]);
  assert.deepEqual(core.reads, ['tune/Town.cinfo']);
  assert.equal((await cityCatalog(archive({}))).size, 0);
});

test('City identifiers, counts, missing names and duplicate city keys are checked', async () => {
  for(const text of [city.replace('=town','=other'),city.replace('=Town','=../Town'),
      city.replace('BlitzCount=2','BlitzCount=3'),city.replace('First|Second','First|'),
      city.replace('=Last!','=Last!|Extra'),city.replace('=Test Town','='),
      city.replace('CircuitCount=1','CircuitCount=1.5'), city+'\nmapname=town']) {
    await assert.rejects(cityCatalog(archive({'tune/town.cinfo':text})));
  }
  await assert.rejects(cityCatalog(archive({'tune/town.cinfo':city,'TUNE/TOWN.CINFO':city})), /index/);
});
