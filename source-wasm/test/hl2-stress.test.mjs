import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { benchmarkScore, campaignSlots, runVideoTest } from '../scripts/hl2-stress.mjs';
import { prepareStressData } from '../scripts/prepare-hl2-stress.mjs';
import { makeVpk } from './vpk-fixture.mjs';

test('stress test overlay keeps the base intact and only publishes verified assets', t => {
  const tmp = mkdtempSync(join(tmpdir(), 'hl2-stress-'));
  t.after(() => rmSync(tmp, { recursive: true, force: true }));
  const base = join(tmp, 'game'), coast = join(tmp, 'lostcoast'), dest = join(tmp, 'benchmark');
  for (const dir of ['game/hl2/maps', 'game/hl2/materials', 'lostcoast/maps'])
    mkdirSync(join(tmp, dir), { recursive: true });
  writeFileSync(join(base, 'hl2/maps/d1_trainstation_01.bsp'), 'VBSPbase');
  writeFileSync(join(coast, 'maps/test_hardware.bsp'), 'VBSPtest');
  writeFileSync(join(base, 'hl2/materials/sand.vtf'), 'base');
  const pack = join(coast, 'lostcoast_pak_dir.vpk');
  const entries = [
    { path: 'materials/Sand.vtf', bytes: 'coast' },
    { path: 'models/boat.mdl', bytes: 'boat' },
    { path: 'scripts/level_sounds_lostcoast.txt', bytes: 'samples' },
    { path: 'maplist.txt', bytes: 'other game' }
  ];
  writeFileSync(pack, makeVpk([...entries, { path: 'sound/bad.wav', bytes: 'bad', crc: 1 }]).bytes);
  assert.throws(() => prepareStressData(base, coast, dest), /CRC mismatch/);
  assert.equal(existsSync(dest), false);
  assert.equal(readdirSync(tmp).length, 2);
  assert.throws(() => prepareStressData(base, coast, join(base, 'copy')), /fresh private/);
  writeFileSync(pack, makeVpk(entries).bytes);
  assert.deepEqual(prepareStressData(base, coast, dest), { assets: 3, map: 'test_hardware' });
  const read = (root, path) => readFileSync(join(root, 'hl2', path), 'utf8');
  assert.equal(read(base, 'materials/sand.vtf'), 'base');
  assert.equal(read(dest, 'materials/sand.vtf'), 'coast');
  assert.equal(read(dest, 'maps/d1_trainstation_01.bsp'), 'VBSPbase');
  assert.equal(read(dest, 'maps/test_hardware.bsp'), 'VBSPtest');
  assert.equal(existsSync(join(dest, 'hl2/maplist.txt')), false);
  assert.throws(() => prepareStressData(base, coast, dest), /fresh private/);
});

test('the video stress report checks native results, the clock, and actual render size', () => {
  const start = { frame: 13, seconds: 2.5 }, end = { frame: 18, seconds: 2.6, fps: 50 };
  const result = '"framerate" "50.000000"\n"width" "3840"\n"height" "2160"\n"AASamples" "0"\n"AnisoLevel" "16"';
  const measure = (last = end, t = [4,9,19,39,99], data = result) => benchmarkScore(start,last,t,data,3840,2160);
  assert.deepEqual(measure(), {
    width:3840, height:2160, frames:5, seconds:.1, fps:50,
    frameTimeMs: {median:10, p95:60, p99:60, longest:60}, over33ms:1, over50ms:1,
    options:{AASamples:0, AnisoLevel:16}
  });
  assert.throws(() => measure(null), /markers/);
  assert.throws(() => measure({...end, fps:80}), /disagree/);
  assert.throws(() => measure(end,[1,5,3,9,11]), /timing/);
  assert.throws(() => measure(end,[1,5,9]), /Missing engine/);
  assert.throws(() => measure(end,undefined,result.replace('3840','1920')), /dimensions/);
  assert.throws(() => measure(end,undefined,result.replace('50.000000','')), /disagree/);
});

test('the benchmark detects slot rotation, thumbnail writes and same-size save changes', async () => {
  const files = new Map([['quick.SAV', [1]], ['quick.tga', [2]], ['autosave.sav', [3]]]);
  const FS = {
    readdir: path => { assert.equal(path, '/save'); return ['.', '..', ...files.keys()]; },
    readFile: path => Uint8Array.from(files.get(path.slice('/save/'.length)))
  };
  const original = await campaignSlots(FS, '/save');
  files.set('test_hardware.hl1', [4]);
  assert.equal(await campaignSlots(FS, '/save'), original);
  for (const name of ['quick.SAV', 'quick.tga', 'autosave.sav']) {
    const value = files.get(name);
    files.set(name, [8]);
    assert.notEqual(await campaignSlots(FS, '/save'), original);
    files.delete(name);
    assert.notEqual(await campaignSlots(FS, '/save'), original);
    files.set(name, value);
    assert.equal(await campaignSlots(FS, '/save'), original);
  }
  files.set('autosave01.sav', files.get('autosave.sav'));
  files.delete('autosave.sav');
  assert.notEqual(await campaignSlots(FS, '/save'), original);
});

test('stress test options reject unsupported sizes and non-local previews before navigation', async () => {
  const local = 'http://127.0.0.1:8080/';
  for (const host of ['https://example.test/',local+'path/',local+'?a=1','file:///tmp/test'])
    await assert.rejects(runVideoTest(null,host), /loopback/);
  for (const options of [{width:1921},{height:0},{width:4096},{fps:0},{profile:'other'},{height:2400}])
    await assert.rejects(runVideoTest(null,local,options), /configuration/);
});

test('the benchmark uses shared map data but reads results from the active Source game', async () => {
  const local = 'http://127.0.0.1/';
  for (const game of ['episodic', 'ep2', 'hl2', 'lostcoast', 'portal']) {
    const files = {
      'wasm-game.json': JSON.stringify({defaultVariant: game, profiles: [{value: 'ultra'}]}),
      'game-adapter.js': readFileSync(new URL('../web/game-adapter.js', import.meta.url), 'utf8'),
      'source-engine.js': 'let frameClock; Atomics.add(frameClock, 0, 1);'
    };
    const routes = new Map();
    const page = {
      request: {get: async url => ({ok: () => true, text: () => files[new URL(url).pathname.slice(1)]})},
      context: () => ({route: (url, fn) => fn({fulfill: ({body}) => routes.set(url, body)})}),
      on() {},
      goto() { throw Error('stop before navigation'); }
    };
    if (game === 'portal') {
      await assert.rejects(runVideoTest(page, local), /unavailable/);
      assert.equal(routes.size, 0);
      continue;
    }
    await assert.rejects(runVideoTest(page, local), /stop before navigation/);
    const source = routes.get(local + 'game-adapter.js*');
    assert.ok(source.includes('if (context.variant !== "' + game + '")'));
    const root = game === 'lostcoast' ? 'lostcoast' : 'hl2';
    assert.ok(source.includes("stat('/game/" + root + "/maps/test_hardware.bsp')"));
    assert.ok(source.includes("readFile('/game/' + context.variant + '/results/results.txt'"));
    assert.ok(source.includes("bench.originalSlots = bench.slots()"));
    assert.doesNotThrow(() => new Function(source));
  }
});
