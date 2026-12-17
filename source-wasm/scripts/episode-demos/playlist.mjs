// Keep each native playlist inside the game, count and byte limits of stageDemos.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { prepareDemo } from '../hl2-demo.mjs';

// This recording predates the 01a split. The hospital sections also have
// a different play order from the sorted list of files.
const route = [
  'ep1_citadel_00', 'ep1_citadel_01', 'ep1_citadel_02', 'ep1_citadel_02b',
  'ep1_citadel_03', 'ep1_citadel_04', 'ep1_c17_00', 'ep1_c17_00a', 'ep1_c17_01',
  'ep1_c17_02', 'ep1_c17_02b', 'ep1_c17_02a', 'ep1_c17_05', 'ep1_c17_06'
];

export function readArchive(dir) {
  const rows = JSON.parse(fs.readFileSync(path.join(dir, 'recordings.json'), 'utf8'));
  if (!Array.isArray(rows) || !rows.length || rows.length > 44) throw Error('Invalid recording list');
  const groups = [], missing = [], names = new Set();
  let count = 0, ticks = 0, group, previous = -1;
  for (const row of rows) {
    if (typeof row?.present !== 'boolean' || typeof row.name !== 'string' ||
        !/^ep1_(?:citadel|c17)_[a-z0-9_]+\.dem$/i.test(row.name) || names.has(row.name))
      throw Error('Invalid or repeated file in Episode One recording list');
    const index = route.findIndex(map => row.name.startsWith(map + '_'));
    if (index < 0 || index < previous) throw Error('Unexpected route at ' + row.name);
    previous = index;
    names.add(row.name);
    if (!row.present) {
      missing.push(row.name);
      group = null;
      continue;
    }
    const input = fs.readFileSync(path.join(dir, row.name));
    if (createHash('sha256').update(input).digest('hex') !== row.sha256)
      throw Error('Changed recording ' + row.name);
    const demo = prepareDemo(input);
    const expected = route[index + (row.name.endsWith('_2.dem') ? 1 : 0)];
    if (demo.variant !== 'episodic' || demo.protocol !== 24 || demo.skipped ||
        !demo.ticks || demo.map !== expected)
      throw Error('Unexpected converted demo ' + row.name);
    if (!group || group.bytes + input.length > 64 * 1024 * 1024 || group.files.length >= 32) {
      group = { files: [], bytes: 0, ticks: 0 };
      groups.push(group);
    }
    group.files.push(row.name);
    group.bytes += input.length;
    group.ticks += demo.ticks;
    ticks += demo.ticks;
    ++count;
  }
  if (!count) throw Error('No converted demos');
  return { count, ticks, groups, missing };
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  console.log(JSON.stringify(readArchive(process.argv[2]), null, 2));
}
