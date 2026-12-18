// Local metadata only. Resolve authored player waypoints independently of
// the AI route files. This module neither simulates a driver nor decodes art.
const modes = {blitz: 'Blitz', circuit: 'Circuit', race: 'Checkpoint'};
const skills = {amateur: 'a', pro: 'p'};
const configFields = ['carType', 'timeOfDay', 'weather', 'opponents', 'cops',
  'ambient', 'peds', 'numLaps', 'timeLimit', 'difficulty'];
const pointColumns = [
  'x,y,z,a,radius,frame rate,state changes,texture changes,msg',
  'x,y,z,a,poly count,frane rate,state changes,texture changes,msg'
];
const maxBytes = 256 * 1024;
const maxRecords = 4096;
const identifier = /^[a-z0-9_-]{1,64}$/i;
const decimal = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;

function requireValue(condition, context) {
  if (!condition) throw new Error('Invalid race ' + context);
}

function lines(bytes) {
  requireValue(bytes instanceof Uint8Array && bytes.length <= maxBytes, 'record size');
  const text = new TextDecoder('utf-8', {fatal: true}).decode(bytes).trim();
  requireValue(text && !text.includes('\0'), 'text');
  const rows = text.split(/\r?\n/).map(value => value.trim());
  requireValue(rows.length <= maxRecords + 1, 'row count');
  return rows;
}

function fields(row) {
  return row.split(',').map(field => field.trim());
}

function number(field) {
  const value = Number(field);
  requireValue(typeof field === 'string' && decimal.test(field) && Number.isFinite(Math.fround(value)), 'number');
  return value;
}

function count(field) {
  const value = number(field);
  requireValue(Number.isInteger(value) && value >= 0 && value <= maxRecords, 'count');
  return value;
}

function config(values) {
  const result = {};
  for (const [i, key] of configFields.entries()) {
    result[key] = i <= 4 || key === 'numLaps' ? count(values[i]) : number(values[i]);
  }
  requireValue(result.timeLimit >= 0 && result.ambient >= 0 && result.peds >= 0, 'settings');
  return result;
}

// The two ten-column groups correspond to dgSkillLevel in src/city/state.h.
export function decodeRaceTable(bytes) {
  const [header, ...rows] = lines(bytes);
  const expected = ['description', ...configFields, ...configFields].join(',').toLowerCase();
  requireValue(fields(header).join(',').toLowerCase() === expected, 'table header');
  return rows.map(row => {
    const values = fields(row);
    requireValue(values.length === 21, 'table width');
    return {description: values[0], amateur: config(values.slice(1, 11)), pro: config(values.slice(11))};
  });
}

/** @typedef {{x:number,y:number,z:number,angle:number,radius:number,frameRate:number,
 * stateChanges:number,textureChanges:number,message:string}} RacePoint */

export function decodeWaypoints(bytes) {
  const [header, ...rows] = lines(bytes);
  const columns = fields(header).join(',').toLowerCase();
  requireValue(pointColumns.includes(columns), 'waypoint header');
  requireValue(rows.length >= 2, 'waypoint count');
  // Older files label the fifth column "poly count". Carry the original
  // label forward so callers can distinguish the observed radius convention.
  const radiusColumn = columns.split(',')[4];
  /** @type {RacePoint[]} */
  const points = rows.map(row => {
    const values = fields(row);
    requireValue(values.length === 9, 'waypoint width');
    const [x, y, z, angle, radius, frameRate, stateChanges, textureChanges] = values.slice(0, 8).map(number);
    requireValue(radius > 0 && Number.isFinite(Math.fround(radius)), 'waypoint radius');
    return {x, y, z, angle, radius, frameRate, stateChanges, textureChanges, message: values[8]};
  });
  return {points, radiusColumn};
}

function raceRoot(city, mode, index) {
  requireValue(typeof city === 'string' && identifier.test(city) &&
    Object.hasOwn(modes, mode) && typeof mode === 'string' &&
    Number.isInteger(index) && index >= 0 && index < maxRecords, 'identifier');
  return 'race/' + city.toLowerCase() + '/' + mode + index;
}

// The archive reader handles case folding, archive bounds and decompression.
// Limit each metadata record before asking it to allocate the output bytes.
function metadataReader(archive) {
  const sizes = new Map();
  for (const {name, size} of archive.files) {
    if (/^(tune\/[^/]+\.cinfo|race\/[^/]+\/[^/]+\.(?:csv|aimap|aimap_p|opp))$/i.test(name)) {
      sizes.set(name.toLowerCase(), size);
    }
  }
  function checked(path) {
    const size = sizes.get(path);
    requireValue(Number.isSafeInteger(size) && size > 0 && size <= maxBytes, 'metadata file ' + path);
    return path;
  }
  return {read: path => archive.read(checked(path)), checked};
}

// CINFO is authoritative: developer leftovers, lessons and unused higher
// indices must not appear merely because an extra CSV exists in the archive.
export async function raceEntries(archive, city) {
  requireValue(typeof city === 'string' && identifier.test(city), 'city');
  city = city.toLowerCase();
  const {read} = metadataReader(archive);
  const info = new Map();
  for (const row of lines(await read('tune/' + city + '.cinfo'))) {
    if (!row || row.startsWith('#')) continue;
    const split = row.indexOf('=');
    const key = row.slice(0, split).trim().toLowerCase();
    requireValue(split > 0 && key && !info.has(key), 'city metadata');
    info.set(key, row.slice(split + 1).trim());
  }
  requireValue(info.get('racedir')?.toLowerCase() === city &&
    info.get('mapname')?.toLowerCase() === city, 'city directory');
  const entries = [];
  for (const [mode, label] of Object.entries(modes)) {
    const n = count(info.get(label.toLowerCase() + 'count'));
    if (!n) continue;
    const names = (info.get(label.toLowerCase() + 'names') || '').split('|').map(value => value.trim());
    const table = decodeRaceTable(await read('race/' + city + '/mm' + mode + 'data.csv'));
    requireValue(names.length === n && names.every(Boolean) && table.length === n, 'city event count');
    for (const [index, record] of table.entries()) {
      const waypoints = raceRoot(city, mode, index) + 'waypoints.csv';
      entries.push({id: mode + index, city, mode, index, name: names[index], waypoints, ...record});
    }
  }
  return entries;
}

export function decodeRaceMap(bytes, entry, skill) {
  const {city, mode, index} = entry;
  const root = raceRoot(city, mode, index);
  requireValue(Object.hasOwn(skills, skill), 'skill');
  const rows = lines(bytes).filter(row => row && !row.startsWith('#'));
  const headers = rows.filter(row => row.startsWith('[')).map(row => row.toLowerCase());
  requireValue(headers.join(',') === '[speed limit],[exceptions],[police],[opponent]', 'AI map sections');
  const at = rows.findIndex(row => row.toLowerCase() === '[opponent]');
  const n = count(rows[at + 1]);
  requireValue(rows.length === at + 2 + n, 'AI opponent count');
  return rows.slice(at + 2).map(row => {
    const [model, filename, ...parameters] = row.split(/\s+/);
    requireValue(identifier.test(model) && filename && parameters.length === 10, 'AI opponent fields');
    const path = 'race/' + city.toLowerCase() + '/' + filename.toLowerCase();
    requireValue(path.startsWith(root + '-' + skills[skill] + '-') &&
      /^(?:blitz|circuit|race)\d+-[ap]-\d+\.opp$/i.test(filename), 'AI opponent path');
    return {model, path, parameters: parameters.map(number)};
  });
}

// Load one event. OPP path names come from active AI maps, never a scan
// for similarly named files. The caller may decode selected paths lazily.
export async function loadRace(archive, entry) {
  const {city, mode, index} = entry;
  const root = raceRoot(city, mode, index);
  requireValue(entry.waypoints === root + 'waypoints.csv' && entry.id === mode + index, 'entry path');
  const {read, checked} = metadataReader(archive);
  const {points, radiusColumn} = decodeWaypoints(await read(entry.waypoints));
  const opponents = {}, opponentPaths = {}, opponentCountMismatch = {};
  for (const skill of Object.keys(skills)) {
    const path = root + (skill === 'pro' ? '.aimap_p' : '.aimap');
    opponents[skill] = decodeRaceMap(await read(path), entry, skill);
    opponentPaths[skill] = opponents[skill].map(opponent => checked(opponent.path));
    // One shipped race lists different totals in the table and AI map.
    opponentCountMismatch[skill] = entry[skill].opponents !== opponents[skill].length;
  }
  return {...entry, points, radiusColumn, start: points[0], checkpoints: points.slice(1),
    opponents, opponentPaths, opponentCountMismatch};
}

// Authored degrees, zero toward -Z. XZ forward is (sin(angle), -cos(angle)).
// This is a planar Matrix34 inspection pose. Do not infer vehicle suspension,
// crossing rules or road gradients from a waypoint's orientation.
/** @param {RacePoint} point */
export function racePose({x, y, z, angle}) {
  requireValue([x, y, z, angle].every(v => Number.isFinite(v) && Number.isFinite(Math.fround(v))), 'pose');
  const radians = (angle % 360) * Math.PI / 180;
  const s = Math.sin(radians), c = Math.cos(radians);
  return [c, 0, s, 0, 1, 0, -s, 0, c, x, y, z];
}
