import { closeSync, lstatSync, openSync, readFileSync, readSync, readdirSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseVpkDirectory } from '../../source-wasm/scripts/vpk-reader.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
export const steamApps = process.env.PORTAL2_STEAMAPPS || join(homedir(), '.local/share/Steam/steamapps');
const sha = bytes => createHash('sha256').update(bytes).digest('hex');

function size(file) {
  const info = lstatSync(file, { throwIfNoEntry: false });
  return info?.isFile() ? info.size : 0;
}

export function sourceReport(path = join(root, '.work/source')) {
  const targets = [
    'engine/engine.vpc', 'game/client/client_portal2.vpc', 'game/server/server_portal2.vpc',
    'materialsystem/materialsystem.vpc', 'studiorender/studiorender.vpc',
    'vscript/vscript.vpc', 'filesystem/filesystem_stdio.vpc',
    'ivp/ivp_physics/ivp_physics.vpc', 'vphysics/vphysics.vpc'
  ];
  const expected = JSON.parse(readFileSync(join(root, 'games/portal2/sources.json'))).localInput.observedCommit;
  let revision = null;
  if (lstatSync(join(path, '.git'), { throwIfNoEntry: false })) {
    revision = execFileSync('git', ['-C', path, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  }
  return { revision, expectedRevision: expected, matches: revision === expected,
    missingProjects: targets.filter(file => !size(join(path, file))) };
}

// Check the local installation only. Never return arbitrary Steam metadata or touch user saves.
export function installation(apps) {
  const acf = join(apps, 'appmanifest_620.acf');
  if (!size(acf)) return { status: 'absent' };
  const fields = Object.fromEntries([...readFileSync(acf, 'utf8').matchAll(
    /^\s*"(appid|installdir|buildid|StateFlags|TargetBuildID)"\s+"([^"]*)"/gm
  )].map(([,key,value]) => [key, value]));
  if (fields.appid !== '620' || fields.installdir !== 'Portal 2') return { status: 'wrong-install' };
  const installed = fields.StateFlags === '4' && /^[1-9]\d*$/.test(fields.buildid);
  return { status: installed ? 'installed' : 'waiting-for-steam',
    build: fields.buildid, target: fields.TargetBuildID };
}

export function mapChecker(bytes = readFileSync(join(root, '.work/map-check.wasm'))) {
  const { memory, input, header_size, check } = new WebAssembly.Instance(new WebAssembly.Module(bytes)).exports;
  const n = header_size();
  const buffer = Buffer.from(memory.buffer, input(), n);
  return path => {
    const bytes = size(path);
    if (!bytes || bytes > 0xffffffff) throw Error('Invalid map file size');
    const fd = openSync(path, 'r');
    try {
      const read = readSync(fd, buffer, 0, n, 0);
      const error = check(read, bytes);
      if (error) throw Error(['','Truncated BSP','Invalid BSP signature','Unsupported BSP version',
        'BSP range outside map','Missing required map sections'][error]);
      return { bytes, bsp: buffer.readUInt32LE(4), revision: buffer.readInt32LE(n-4),
        headerSha256: sha(buffer) };
    } finally { closeSync(fd); }
  };
}

export function packReport(directory) {
  const file = join(directory, 'pak01_dir.vpk');
  if (!size(file) || size(file) > 128 * 1024 * 1024) throw Error('Missing or oversized campaign VPK index');
  const index = readFileSync(file);
  const { entries } = parseVpkDirectory(index);
  if (!entries.length) throw Error('Empty VPK directory');
  const parts = new Map();
  for (const { archive, offset, length } of entries) {
    if (archive === 0x7fff || !length) continue;
    if (!parts.has(archive)) parts.set(archive, size(join(directory, 'pak01_' + String(archive).padStart(3, '0') + '.vpk')));
    if (offset + length > parts.get(archive)) throw Error('Short or missing VPK part ' + archive);
  }
  return { entries: entries.length, parts: parts.size, indexSha256: sha(index) };
}

export function soloReport(apps = steamApps) {
  const steam = installation(apps);
  if (steam.status !== 'installed') return { steam, checked: false };
  const dir = join(apps, 'common/Portal 2/portal2');
  if (!size(join(dir, 'gameinfo.txt'))) throw Error('Missing campaign gameinfo');
  const list = readdirSync(join(dir, 'maps')).filter(f => /^sp_[a-z0-9_]+\.bsp$/i.test(f)).sort();
  if (!list.includes('sp_a1_intro1.bsp')) throw Error('Opening campaign map missing');
  const inspect = mapChecker();
  const maps = Object.fromEntries(list.map(name => {
    try { return [name, inspect(join(dir,'maps',name))]; }
    catch (error) { throw Error(name + ' — ' + error.message); }
  }));
  const pack = packReport(dir);
  const after = installation(apps);
  if (after.status !== 'installed' || after.build !== steam.build) throw Error('Installation changed during check');
  return { steam, checked: true, pack, maps, opening: maps['sp_a1_intro1.bsp'] };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const report = soloReport();
  const { maps, ...summary } = report;
  console.log(JSON.stringify({ source: sourceReport(), ...summary, soloMaps: Object.keys(maps || {}).length,
    playable: false }, null, 2));
  if (process.argv.includes('--require-solo') && !report.checked) process.exitCode = 2;
}
