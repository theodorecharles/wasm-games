#!/usr/bin/env node
// Read-only. Keep the queue and the acceptance criteria in the two Markdown files.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read = file => readFileSync(new URL('../' + file, import.meta.url), 'utf8');
const catalog = JSON.parse(read('games.catalog.json'));
const games = new Map();
for (const engine of catalog.engines) {
  for (const { id, title } of engine.games) {
    assert(!games.has(id), 'Duplicate catalog ID ' + id);
    games.set(id, { title, file: engine.id + '/games/' + id + '/game.json' });
  }
}

const runbook = read('RELEASE-RUNBOOK.md');
const features = runbook.split('## Common acceptance checks\n')[1].split('### Multiplayer')[0]
  .split('\n').filter(line => /^\| [a-z]+ \| /.test(line));
assert.equal(new Set(features.map(line => line.split('|')[1])).size, 13, 'Review common feature table');
assert(features.some(line => line.startsWith('| install | ')), 'Missing Steam installation check');
const states = new Set(['hold', 'test', 'ready', 'live', 'verified', 'rollback']);
const rows = new Map();
const routes = new Set();
const counts = {};
for (const line of read('RELEASE-QUEUE.md').split('\n')) {
  if (!line.startsWith('| [')) continue;
  const cells = line.split('|').slice(1, -1).map(s => s.trim());
  assert.equal(cells.length, 6, 'Expected six cells in ' + line);
  const [entry, lab, route, state, next, record] = cells;
  const id = entry.match(/`([a-z0-9-]+)`$/)?.[1];
  const game = games.get(id);
  assert(game && !rows.has(id), 'Unknown or duplicate game ' + entry);
  assert.equal(entry, '[' + game.title + '](' + game.file + ') `' + id + '`');
  const manifest = JSON.parse(read(game.file));
  assert.equal(manifest.id ?? manifest.variant, id);
  assert(states.has(state) && next && record, 'Incomplete row ' + id);
  if (!['hold', 'test'].includes(state)) assert.notEqual(record, '—', 'Missing receipt ' + id);
  if (['live', 'verified'].includes(state)) assert.notEqual(route, '—', 'Missing live path ' + id);
  if (route !== '—') {
    assert(/^\x60\/[a-z0-9-]+\/\x60$/.test(route) && !routes.has(route), 'Invalid or repeated route ' + route);
    routes.add(route);
  }
  rows.set(id, { ...game, lab, route, state, next, record });
  counts[state] = (counts[state] || 0) + 1;
}
assert.deepEqual([...games.keys()].filter(id => !rows.has(id)), [], 'Missing release rows');
const [arg, ...rest] = process.argv.slice(2);
if (!rest.length && arg === '--check') {
  console.log({ entries: rows.size, families: catalog.engines.length, routes: routes.size, states: counts });
} else if (!rest.length && rows.has(arg)) {
  const g = rows.get(arg);
  console.log([
    '# ' + g.title + ' · ' + arg, '', 'Source manifest  ' + g.file,
    'Lab  ' + g.lab + '    Existing route  ' + g.route, 'Starting state  ' + g.state + '    Prior record  ' + g.record,
    '', g.next, '', '## Candidate identity', '',
    '- [ ] UTC, operator, receipt ID, release scope and previous release',
    '- [ ] Source pins, working changes, SDK, image and program digests',
    '- [ ] Variant, mode, profile, data set, launcher options and storage namespace',
    '- [ ] Lab, staged and public origins, service IDs, route prefix and served hashes',
    '- [ ] Device, display Hz, OS, GPU, browser, audio and controller',
    '', '## Results', '', 'Duplicate rows for additional variants. Enter pass, fail, pending or N/A with reason and evidence.',
    '', '| Feature | Expected behavior | Local | Staging | Public smoke | Evidence |',
    '| --- | --- | --- | --- | --- | --- |',
    ...features.map(row => row + ' pending | pending | pending | — |'),
    '', '## Sign-off', '',
    '- [ ] Title-specific task, second scene and remaining defects',
    '- [ ] Test logs, native measurements, previous-save migration and restore',
    '- [ ] Video and audio hashes, timestamps, observed actions and anomalies per origin',
    '- [ ] Staged Steam entry, package, worker, direct path and shortcut',
    '- [ ] Install size, progress, cold and warm transfer bytes, time to first input, repair and uninstall',
    '- [ ] Rollback rehearsal, prior image, routes, data compatibility and recovery procedure',
    '- [ ] Public verification, release time, regression check and retained predecessor',
    '', 'Decision, exceptions, blockers and next action', ''
  ].join('\n'));
} else {
  console.error('Usage: node scripts/release-checklist.mjs --check | CATALOG_ID');
  process.exitCode = 2;
}
