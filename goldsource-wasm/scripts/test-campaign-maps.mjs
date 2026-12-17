// Smoke-test only the single-player maps in a locally prepared owner package.
// The disposable Chrome profile isolates these quicksaves from player saves.
import assert from 'node:assert/strict';
import { openAsBlob } from 'node:fs';
import { mkdir, realpath, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright-core';
import { openGameArchive } from '../src/owner-archive.js';

const games = new Map([
  ['half-life', ['valve', /^(?:c\d[a-z0-9]*|t0a[a-z0-9]*|hldemo[123])$/]],
  ['blue-shift', ['bshift', /^ba_[a-z0-9]+$/]],
  ['opposing-force', ['gearbox', /^of(?:\d[a-z0-9]*|boot\d+)$/]]
]);
const { values } = parseArgs({ options: {
  variant: { type: 'string' }, out: { type: 'string' }, maps: { type: 'string' },
  offset: { type: 'string' }, limit: { type: 'string' }, list: { type: 'boolean' }
} });
const { variant } = values;
assert(games.has(variant), 'Choose --variant half-life, blue-shift or opposing-force');
const [game, include] = games.get(variant);
const data = process.env.WASM_GAME_DATA_ROOT;
assert(data, 'Set WASM_GAME_DATA_ROOT to the directory containing goldsource/');
const file = await openAsBlob(path.join(data, 'goldsource', game + '-owner.pk3'));
const archive = await openGameArchive({ entries: [{ mountName: game + '/owner-' + game + '.pk3', file }] }, game);
const maps = [...archive.names()].map(key => key.match(/^maps\/([^/]+)\.bsp$/)?.[1])
  .filter(id => id && include.test(id)).sort();
// This BSP has no independent starting position. Exercise its real entrance separately.
const transition = maps.filter(id => id === 'c1a4e');
const standalone = maps.filter(id => !transition.includes(id));
const offset = Number(values.offset ?? 0);
const limit = Number(values.limit ?? standalone.length);
assert(Number.isSafeInteger(offset) && offset >= 0 && Number.isSafeInteger(limit) && limit > 0);
assert(!values.maps || (!values.offset && !values.limit), 'Use either --maps or --offset/--limit');
const ids = values.maps?.split(',') ?? standalone.slice(offset, offset + limit);
assert(ids.length && new Set(ids).size === ids.length && ids.every(id => standalone.includes(id)),
  'Specify distinct standalone maps from --list');
if (values.list) {
  console.log(JSON.stringify({ variant, standalone: ids, transition }, null, 2));
  process.exit(0);
}
assert(values.out && process.env.GOLDSOURCE_TEST_URL, 'Set --out and GOLDSOURCE_TEST_URL');
const url = new URL(process.env.GOLDSOURCE_TEST_URL);
url.searchParams.set('game', variant);
const out = path.resolve(values.out);
const repo = await realpath(fileURLToPath(new URL('../../', import.meta.url)));
const parent = await realpath(path.dirname(out));
assert(parent !== repo && !parent.startsWith(repo + path.sep), 'Keep engine logs and screenshots outside the repository');
await mkdir(out, { mode: 0o700 });
const save = (name, text) => writeFile(path.join(out, name), text);
const results = [];
const failures = [];
const executablePath = process.env.GOLDSOURCE_CHROME;
const context = await chromium.launchPersistentContext('', {
  executablePath, channel: executablePath ? undefined : 'chrome',
  chromiumSandbox: true, headless: false, viewport: { width: 1600, height: 900 },
  ignoreDefaultArgs: ['--mute-audio'], args: ['--start-maximized']
});
try {
  const page = context.pages()[0];
  page.on('pageerror', err => failures.push(err.message));
  page.on('crash', () => failures.push('Chrome tab crashed'));
  page.on('response', r => {
    if (r.status() >= 400) failures.push(r.status() + ' ' + new URL(r.url()).pathname);
  });
  const history = () => page.evaluate(() => window.__goldsourceEngineHistory?.join('\n') ?? '');
  const clear = () => page.evaluate(() => { window.__goldsourceEngineHistory = []; });
  const command = cmd => page.evaluate(s => { window.__csXash.Cmd_ExecuteString(s); }, cmd);
  const capture = name => page.screenshot({ path: path.join(out, name + '.jpg'), quality: 86, timeout: 5000 });
  const uplinkCheckpoint = () => page.evaluate(async () => {
    const bytes = window.__csXash.em.FS.readFile('/rwdir/valve/save/autosave.sav');
    if (!bytes.length) throw new Error('Empty Uplink autosave');
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
      b => b.toString(16).padStart(2, '0')).join('');
  });
  const expectLog = async (marker, state) => {
    await page.waitForFunction(({ marker, state }) => {
      const current = document.documentElement.dataset.goldsourceState;
      if (current === 'crashed') throw new Error('Engine crashed');
      return (!state || state === current) && window.__goldsourceEngineHistory?.some(s => s.includes(marker));
    }, { marker, state }, { timeout: 15000 });
  };
  const status = async id => {
    await command('status');
    await command('viewpos');
    await expectLog('org (', 'gameplay');
    const log = await history();
    assert.equal([...log.matchAll(/\bmap: (\S+)/g)].at(-1)?.[1], id);
    const position = [...log.matchAll(/\borg \(([^)]+)\)/g)].at(-1)?.[1].trim().split(/\s+/).map(Number);
    assert(position?.length === 3 && position.every(Number.isFinite), 'Expected three finite coordinates');
    return position;
  };

  await page.bringToFront();
  await page.goto(url.href, { waitUntil: 'domcontentloaded' });
  await page.locator('#play:enabled').click({ timeout: 65000 });
  await page.waitForFunction(() => document.querySelector('video') ||
    document.documentElement.dataset.goldsourceState === 'menu', undefined, { timeout: 90000 });
  if (await page.locator('video').count()) await page.keyboard.press('Escape');
  await page.waitForFunction(() => document.documentElement.dataset.goldsourceState === 'menu',
    undefined, { timeout: 90000 });
  await page.waitForTimeout(900);
  await save('startup.log', await history());
  await capture('menu');
  for (const id of ids) {
    const row = { id, passed: false };
    const start = performance.now();
    let before = '';
    results.push(row);
    try {
      await clear();
      await command('map ' + id);
      await expectLog('Custom resource propagation complete.', 'gameplay');
      row.openMs = Math.round(performance.now() - start);
      await page.waitForTimeout(360);
      if (id === 'hldemo1') {
        await expectLog('Saving game to save/autosave.sav');
        row.checkpoint = await uplinkCheckpoint();
      }
      await capture(id);
      row.before = await status(id);
      await page.keyboard.press('F6', { delay: 70 });
      await expectLog('Saving game to save/quick.sav');
      await page.waitForTimeout(200);
      await page.keyboard.press('w', { delay: 120 });
      await page.waitForTimeout(110);
      before = await history();
      const mapConfig = 'maps/' + id + '_load.cfg';
      if (archive.has(mapConfig)) {
        assert(before.includes('execing ' + mapConfig), 'Skipped level configuration ' + mapConfig);
      }
      await clear();
      await page.keyboard.press('F7', { delay: 70 });
      await expectLog('Loading game from save/quick.sav');
      await expectLog('Custom resource propagation complete.', 'gameplay');
      row.after = await status(id);
      await capture(id + '-restored');
      const restored = await history();
      assert(restored.toLowerCase().includes('loading game from save/' + id + '.hl1'), 'Missing restored level');
      if (archive.has(mapConfig)) {
        assert(restored.includes('execing ' + mapConfig), 'Skipped restored configuration ' + mapConfig);
      }
      if (row.checkpoint) {
        assert(!restored.includes('Saving game to save/autosave.sav'), 'Unexpected autosave during restore');
        assert.equal(await uplinkCheckpoint(), row.checkpoint, 'Uplink checkpoint changed on quickload');
      }
      // Trams, falls and scripted camera sequences continue moving after the load.
      row.delta = Math.hypot(...row.after.map((n, i) => n - row.before[i]));
      row.canvas = await page.locator('#canvas').evaluate(c => [c.width, c.height]);
      assert(row.canvas.every(n => n > 0), 'Empty canvas');
      assert.doesNotMatch(before + '\n' + restored, /Host_Error|Sys_Error|FATAL|RuntimeError|Uncaught|Aborted\(|late precache/i);
      assert.deepEqual(failures, []);
      row.passed = true;
    } catch (error) {
      row.error = error.message;
      await capture(id + '-error').catch(() => {});
      throw error;
    } finally {
      const log = before + '\n' + await history().catch(() => '');
      row.notices = log.split('\n').filter(s => /not found|error|fail|warning|unknown|invalid|could not|couldn't|overflow|no entity/i.test(s));
      row.ms = Math.round(performance.now() - start);
      await save(id + '.log', log);
      await save('report.json', JSON.stringify({ variant, ids, transition, results, failures }, null, 2));
      console.log(id, row.passed ? 'passed' : 'failed', row.ms + 'ms', row.notices.length, 'notices');
    }
  }
} finally {
  await context.close();
}
