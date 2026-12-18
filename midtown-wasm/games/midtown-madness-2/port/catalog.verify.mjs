// Read the selected core in place. Emit counts and differences only.
import assert from 'node:assert/strict';
import {openAsBlob} from 'node:fs';
import {basename, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {vehicleCatalog, cityCatalog} from './catalog.mjs';

const [source, dist] = process.argv.slice(2);
if (!source || basename(source).toLowerCase() !== 'mm2core.ar') {
  throw new Error('Expected MM2CORE.AR and an optional directory of reader modules');
}
const reader = name => import(dist ? pathToFileURL(resolve(dist, name)) : new URL(name, import.meta.url));
const {openArchive} = await reader('archive.mjs');
const {vehicleMeshEntries} = await reader('vehiclemesh.mjs');
const {vehicleMaterials} = await reader('materials.mjs');
const {raceEntries} = await reader('races.mjs');
const core = await openArchive(await openAsBlob(source));
const vehicles = await vehicleCatalog(core), cities = await cityCatalog(core);
const meshes = vehicleMeshEntries(core.files);
const text = async path => new TextDecoder('utf-8', {fatal:true}).decode(await core.read(path));
const list = (await text('tune/cars.txt')).trim().split(/\r?\n/);
assert.deepEqual([...vehicles.keys()], list.map(f => f.toLowerCase().replace(/\.info$/, '')));
assert.equal(vehicles.size, 20);
assert.equal(cities.size, 2);
let labels = 0, shaders = 0, events = 0, numericFields = 0;
const differences = [];
for (const [id, record] of vehicles) {
  assert.ok(meshes.has(id), 'Missing directly matched mesh');
  const info = new Map((await text(record.source)).trim().split(/\r?\n/)
    .map(row => row.split('=').map(field => field.trim())));
  assert.equal(record.description, info.get('Description'));
  assert.deepEqual(record.colors, info.get('Colors').split('|'));
  for (const [key, field] of [['horsepower','Horsepower'],['topSpeed','Top Speed'],
      ['durability','Durability'],['mass','Mass']]) {
    assert.equal(String(record[key]), info.get(field));
    numericFields++;
  }
  const rows = vehicleMaterials(await core.read(meshes.get(id)));
  labels += record.colors.length;
  shaders += rows.length;
  if (record.colors.length !== rows.length) {
    differences.push({model:id, labels:record.colors.length, shaders:rows.length});
  }
}
for (const [id, city] of cities) {
  const races = await raceEntries(core,id);
  assert.equal(city.raceDir, id);
  assert.equal(city.description, (await text(city.source)).match(/^LocalizedName=(.+)$/m)?.[1]);
  for (const [mode, names] of [['blitz', city.blitz], ['circuit', city.circuit], ['race', city.checkpoint]]) {
    assert.deepEqual(races.filter(r => r.mode === mode).map(r => r.name), names);
    events += names.length;
  }
}
assert.equal(events,64);
assert.equal(labels,87);
assert.equal(shaders,88);
assert.deepEqual(differences,[{model:'vpford',labels:4,shaders:5}]);
console.log(JSON.stringify({vehicles:vehicles.size, numericFields, cities:cities.size,
  events, labels, shaders, differences, unlistedMeshes:[...meshes.keys()].filter(id=>!vehicles.has(id))}));
