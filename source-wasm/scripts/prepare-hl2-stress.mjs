// Prepare a separate HL2 data tree for the local video stress test.
// The normal game must keep its own manifests, models and menu backgrounds.
import {
  chmodSync, constants, copyFileSync, cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync,
  openSync, readSync, closeSync, realpathSync, renameSync, rmSync, writeFileSync
} from 'node:fs';
import { basename, dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { assertAllowedRel } from './source-data-policy.mjs';
import { openVpk } from './vpk-reader.mjs';

const checkout = fileURLToPath(new URL('../../', import.meta.url));
const stressFiles = new Set([
  'detail.vbsp',
  'maps/graphs/test_hardware.ain',
  'scripts/game_sounds_manifest.txt',
  'scripts/level_sounds_lostcoast.txt',
  'scripts/level_voices_lostcoast.txt',
  'scripts/soundscapes_lostcoast.txt',
  'scripts/soundscapes_manifest.txt'
]);

function keep(path) {
  return /^(materials|models|sound)\//.test(path) || stressFiles.has(path);
}

function validateMap(file) {
  if (!lstatSync(file).isFile()) throw Error('Expected a regular map file');
  const fd = openSync(file, 'r');
  try {
    const head = Buffer.alloc(8);
    if (readSync(fd, head, 0, head.length, 0) !== head.length || head.toString('ascii', 0, 4) !== 'VBSP')
      throw Error('Expected an uncompressed Source BSP');
  } finally {
    closeSync(fd);
  }
}

export function prepareStressData(hl2Data, lostCoast, output) {
  const base = realpathSync(hl2Data);
  const coast = realpathSync(lostCoast);
  const target = join(realpathSync(dirname(resolve(output))), basename(resolve(output)));
  const inTree = (path, root) => path === root || path.startsWith(root + sep);
  if (existsSync(target) || [base, coast, resolve(checkout)].some(root => inTree(target, root)))
    throw Error('Choose a fresh private output outside the project and game folders');
  validateMap(join(base, 'hl2/maps/d1_trainstation_01.bsp'));
  const testMap = join(coast, 'maps/test_hardware.bsp');
  validateMap(testMap);

  const pack = openVpk(join(coast, 'lostcoast_pak_dir.vpk'));
  let temp;
  try {
    const picked = new Map();
    for (const entry of pack.entries) {
      const path = entry.path.toLowerCase();
      if (!keep(path)) continue;
      assertAllowedRel(path);
      picked.set(path, entry);
    }
    if (![...picked.keys()].some(p => p.startsWith('materials/')) ||
        ![...picked.keys()].some(p => p.startsWith('models/')))
      throw Error('Lost Coast materials or models missing');

    temp = mkdtempSync(join(dirname(target), '.hl2-stress-'));
    const data = join(temp, 'data');
    cpSync(base, data, {
      recursive: true, mode: constants.COPYFILE_FICLONE,
      filter(src) {
        const stat = lstatSync(src);
        if (!stat.isFile() && !stat.isDirectory()) throw Error('Expected a plain data tree');
        if (stat.isFile()) assertAllowedRel(src);
        return true;
      }
    });
    chmodSync(data, 0o700);
    for (const [path, entry] of picked) {
      const bytes = pack.read(entry);
      const file = join(data, 'hl2', path);
      mkdirSync(dirname(file), { recursive: true });
      if (existsSync(file)) rmSync(file);
      writeFileSync(file, bytes, { flag: 'wx' });
    }
    const map = join(data, 'hl2/maps/test_hardware.bsp');
    if (existsSync(map)) rmSync(map);
    copyFileSync(testMap, map);
    if (existsSync(target)) throw Error('Output appeared during staging');
    renameSync(data, target);
    return { assets: picked.size, map: 'test_hardware' };
  } finally {
    pack.close();
    if (temp) rmSync(temp, { recursive: true, force: true });
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv.length !== 5) throw Error('Usage: node scripts/prepare-hl2-stress.mjs HL2_DATA LOSTCOAST OUTPUT');
  console.log(prepareStressData(...process.argv.slice(2)));
}
