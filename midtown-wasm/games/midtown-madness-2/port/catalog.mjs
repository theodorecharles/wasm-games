// Display metadata only. The authored roster selects the vehicle records.
// A color name is not a texture lookup key and shader counts can differ.
const maxBytes = 8192;
const maxRecords = 128;
const maxLabels = 127;
const decoder = new TextDecoder('utf-8', {fatal: true});
const vehicleFile = /^([a-z0-9_-]{1,64})\.info$/i;
const cityFile = /^([a-z0-9_-]{1,64})\.cinfo$/i;

function check(ok, detail) {
  if (!ok) throw new Error('Invalid catalog ' + detail);
}

function index(core, pattern) {
  const files = new Map();
  for (const file of core.files) {
    const path = file.name.replaceAll('\\', '/').toLowerCase();
    if (!path.startsWith('tune/')) continue;
    const base = path.slice(5);
    if (!pattern.test(base) && !(pattern === vehicleFile && base === 'cars.txt')) continue;
    check(!files.has(base) && files.size < maxRecords + 1, 'index');
    files.set(base, file);
  }
  return files;
}

async function lines(core, file) {
  check(file && Number.isSafeInteger(file.size) && file.size > 0 && file.size <= maxBytes &&
    (file.stored === undefined || (Number.isSafeInteger(file.stored) &&
      file.stored > 0 && file.stored <= maxBytes)), 'entry size');
  const bytes = await core.read(file.name);
  check(bytes instanceof Uint8Array && bytes.length === file.size, 'record length');
  const rows = decoder.decode(bytes).split(/\r?\n/);
  while (rows.at(-1) === '') rows.pop();
  check(rows.length > 0 && rows.length <= maxRecords &&
    rows.every(row => /^[\x20-\x7e\t]+$/.test(row) && row.trim()), 'record text');
  return rows;
}

async function fields(core, file) {
  const data = new Map();
  for (const row of await lines(core, file)) {
    const match = /^([a-z][a-z0-9 ]{0,47})=([^=]+)$/i.exec(row);
    check(match, 'field');
    const key = match[1].trim().toLowerCase();
    const value = match[2].trim();
    check(!data.has(key) && value && !value.includes('\t'), 'field ' + key);
    data.set(key, value);
  }
  return data;
}

function positive(text, name) {
  check(typeof text === 'string' && /^[1-9][0-9]*$/.test(text) &&
    Number.isSafeInteger(Number(text)), name);
  return Number(text);
}

function label(text) {
  check(typeof text === 'string' && text.length > 0 && text.length <= 128 && !text.includes('|'), 'label');
  return text;
}

function labels(text, expected) {
  check(typeof text === 'string', 'list');
  const items = text.split('|');
  check(items.length <= maxLabels && (expected === undefined || items.length === expected), 'label count');
  return items.map(item => label(item.trim()));
}

export async function vehicleCatalog(core) {
  const files = index(core, vehicleFile);
  const vehicles = new Map();
  for (const row of await lines(core, files.get('cars.txt'))) {
    const base = row.trim().toLowerCase();
    const id = vehicleFile.exec(base)?.[1];
    check(id && !vehicles.has(id), 'vehicle list');
    const file = files.get(base);
    const data = await fields(core, file);
    check(data.get('basename')?.toLowerCase() === id, 'vehicle identity');
    vehicles.set(id, {
      description: label(data.get('description')),
      colors: labels(data.get('colors')),
      horsepower: positive(data.get('horsepower'), 'horsepower'),
      topSpeed: positive(data.get('top speed'), 'top speed'),
      durability: positive(data.get('durability'), 'durability'),
      mass: positive(data.get('mass'), 'mass'),
      source: file.name
    });
  }
  return vehicles;
}

export async function cityCatalog(core) {
  const files = index(core, cityFile);
  const cities = new Map();
  for (const [base, file] of files) {
    const id = cityFile.exec(base)[1];
    const data = await fields(core, file);
    const raceDir = data.get('racedir')?.toLowerCase();
    check(data.get('mapname')?.toLowerCase() === id && raceDir === id, 'city identity');
    const names = mode => labels(data.get(mode + 'names'), positive(data.get(mode + 'count'), mode));
    cities.set(id, {
      description: label(data.get('localizedname')), raceDir,
      blitz: names('blitz'), circuit: names('circuit'), checkpoint: names('checkpoint'),
      source: file.name
    });
  }
  return cities;
}
