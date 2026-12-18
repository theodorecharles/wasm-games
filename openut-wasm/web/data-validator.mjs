const PACKAGE_MAGIC = 0x9e2a83c1;

function reject(error) {
  return Object.freeze({ accepted: false, error });
}

function normalizeName(name) {
  return String(name || '').replaceAll('\\', '/').replace(/^\/+/, '');
}

function uint32le(bytes, offset) {
  return (bytes[offset] | (bytes[offset + 1] << 8) | (bytes[offset + 2] << 16) | (bytes[offset + 3] << 24)) >>> 0;
}

function findExact(files, relative) {
  const wanted = relative.toLowerCase();
  return files.find(file => normalizeName(file.name).toLowerCase() === wanted) || null;
}

function packages(files, directory, extension) {
  const prefix = `${directory.toLowerCase()}/`;
  const suffix = `.${extension.toLowerCase()}`;
  return files.filter(file => {
    const name = normalizeName(file.name).toLowerCase();
    return name.startsWith(prefix) && name.endsWith(suffix) && !name.slice(prefix.length).includes('/');
  });
}

async function isUnrealPackage(file, label) {
  if (!file || file.size < 4) return `${label} is missing or too small`;
  const header = await file.read(0, 4);
  if (header.length !== 4 || uint32le(header, 0) !== PACKAGE_MAGIC) {
    return `${label} is not an Unreal package`;
  }
  return null;
}

async function startupNames(files) {
  // Mirror SE's INI precedence. The browser may have a newer saved INI,
  // which is checked again by Openut_PrepareLaunch before the first map.
  const ini = ['SE-UnrealTournament.ini', 'UnrealTournament.ini', 'Default.ini']
    .map(name => findExact(files, 'System/' + name)).find(Boolean);
  const bytes = await ini.read(0, Math.min(ini.size, 65536));
  const lines = new TextDecoder().decode(bytes).split(/[\r\n]+/);
  let inUrl = false;
  const selected = new Map();
  for (const raw of lines) {
    const line = raw.trim();
    if (line.startsWith('[') && line.endsWith(']')) inUrl = line.toLowerCase() === '[url]';
    if (!inUrl) continue;
    const option = /^(entrymap|localmap)\s*=\s*(.*)$/i.exec(line);
    if (option && !selected.has(option[1].toLowerCase())) selected.set(option[1].toLowerCase(), option[2]);
  }
  return ['EntryMap', 'LocalMap'].map((key, index) => {
    const configured = selected.get(key.toLowerCase()) || (index ? 'CityIntro' : 'Entry');
    const name = configured.split('#', 1)[0].split(/[\\/]/).pop();
    return 'Maps/' + (/\.unr$/i.test(name) ? name : name + '.unr');
  });
}

export async function validateUt99Installation({ files }) {
  if (!Array.isArray(files) || !files.length) return reject('the installation bundle is empty');

  const names = new Set();
  for (const file of files) {
    const name = normalizeName(file.name);
    if (name.split('/').some(part => !part || part === '.' || part === '..')) return reject(`invalid installation path: ${file.name}`);
    const folded = name.toLowerCase();
    if (names.has(folded)) return reject(`duplicate installation path: ${name}`);
    names.add(folded);
  }

  // The engine opens both reset defaults even if the user already has INIs.
  for (const path of ['System/Default.ini', 'System/DefUser.ini']) {
    if (!findExact(files, path)?.size) return reject(`${path} is missing or empty`);
  }

  const maps = packages(files, 'Maps', 'unr');
  const core = findExact(files, 'System/Core.u');
  const engine = findExact(files, 'System/Engine.u');
  const tournament = findExact(files, 'System/UnrealTournament.u') || findExact(files, 'System/Botpack.u');
  const [entryName, introName] = await startupNames(files);
  const entry = findExact(maps, entryName);
  const intro = findExact(maps, introName);
  const playable = maps.find(file => file !== entry && !/\/(entry|cityintro)\.unr$/i.test(normalizeName(file.name)));
  // Sample only direct children, matching the engine's nonrecursive scan.
  // EntryMap and LocalMap can be overridden in a custom installation.
  for (const [file, label] of [
    [core, 'System/Core.u'],
    [engine, 'System/Engine.u'],
    [tournament, 'System/UnrealTournament.u or BotPack.u'],
    [entry, entryName],
    [intro, introName],
    [playable, 'Playable map under Maps/*.unr'],
    [packages(files, 'Textures', 'utx')[0], 'Textures/*.utx'],
    [packages(files, 'Sounds', 'uax')[0], 'Sounds/*.uax'],
    [packages(files, 'Music', 'umx')[0], 'Music/*.umx']
  ]) {
    const error = await isUnrealPackage(file, file?.name || label);
    if (error) return reject(error);
  }

  return Object.freeze({
    accepted: true,
    primary: core.name,
    label: 'Unreal Tournament',
    identity: 'ut99',
    version: 'package-tree-v1',
    metadata: Object.freeze({
      format: 'ut99-directory-tree',
      fileCount: files.length,
      maps: maps.length
    })
  });
}

export default validateUt99Installation;
