// Local QA playlist in campaign order, including the save/load continuations.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { prepareDemo } from '../hl2-demo.mjs';

export const portalMaps = [
  ...['00', '01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '13', '14', '15']
    .map(id => 'testchmb_a_' + id),
  'escape_00', 'escape_01', 'escape_02'
];
const parts = { testchmb_a_02: 2, testchmb_a_10: 2, testchmb_a_11: 2, escape_01: 2, escape_02: 4 };
const route = portalMaps.flatMap(map => Array.from({ length: parts[map] ?? 1 }, (_, i) => ({
  name: map + (i ? '_' + i : '') + '.dem', map
})));

export function portalPlaylist(dir) {
  const rows = JSON.parse(fs.readFileSync(path.join(dir, 'recordings.json'), 'utf8'));
  if (!Array.isArray(rows) || rows.length !== route.length) throw Error('Incomplete Portal demo set');
  let bytes = 0, ticks = 0;
  const files = route.map(({ name, map }, i) => {
    if (rows[i]?.name !== name) throw Error('Expected next recording ' + name);
    const file = path.join(dir, name);
    const size = fs.statSync(file).size;
    bytes += size;
    if (size > 32 * 1024 * 1024 || bytes > 64 * 1024 * 1024) throw Error('Oversize Portal playlist');
    const data = fs.readFileSync(file);
    if (createHash('sha256').update(data).digest('hex') !== rows[i].sha256) throw Error('Changed recording ' + name);
    const demo = prepareDemo(data);
    if (demo.variant !== 'portal' || demo.map !== map || demo.protocol !== 15 || demo.skipped || !demo.ticks)
      throw Error('Unexpected Portal recording ' + name);
    ticks += demo.ticks;
    return name;
  });
  return { files, bytes, ticks, maps: portalMaps.length };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv.length !== 3) throw Error('Usage: portal.mjs PRIVATE_DIRECTORY');
  console.log(JSON.stringify(portalPlaylist(process.argv[2])));
}
