import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { makeVpk } from './vpk-fixture.mjs';
import { prepareEpisodes, CAMPAIGNS } from '../scripts/prepare-episodes-data.mjs';
import { buildRootPolicy, ownerRootRecipe } from '../scripts/source-data-policy.mjs';
import { runtimeManifest } from '../scripts/generate-runtime-manifest.mjs';
import { episodeMaps, checkMapSamples, runEpisodeChecks } from '../scripts/episode-check.mjs';
import { iconFrame, stageEpisodeArt } from '../scripts/stage-episode-art.mjs';
import { fileURLToPath } from 'node:url';

test('episode art selects the original large icon and requires a separate output location', () => {
  const chunk = (tag, data) => {
    const result = Buffer.alloc(8 + data.length);
    result.write(tag, 0);
    result.writeUInt32BE(result.length, 4);
    data.copy(result, 8);
    return result;
  };
  const small = chunk('ic08', Buffer.from([1]));
  const large = chunk('ic09', Buffer.from([2,3]));
  const source = chunk('icns', Buffer.concat([small,large]));
  assert.deepEqual(iconFrame(source), Buffer.from([2,3]));
  assert.throws(() => iconFrame(source.subarray(0, -1)), /complete/);
  assert.throws(() => iconFrame(chunk('icns', small)), /512px/);
  for (const size of [0,7,0xffffffff]) {
    const broken = Buffer.from(source);
    broken.writeUInt32BE(size, 12);
    assert.throws(() => iconFrame(broken), /chunk length/);
  }
  assert.throws(() => stageEpisodeArt('ep2', '', '', fileURLToPath(new URL('../web/', import.meta.url))), /outside/);
});

test('campaign checks only accept known levels of one local campaign', async () => {
  const local = 'http://127.0.0.1:8080/';
  for (const [variant, count] of [['episodic', 15], ['ep2', 18], ['lostcoast', 1]]) {
    const maps = episodeMaps[variant];
    assert.equal(maps[0], CAMPAIGNS[variant].startMap);
    assert.equal(maps.length, count);
    assert.equal(new Set(maps).size, count);
    if (variant === 'lostcoast') assert.deepEqual(maps, ['d2_lostcoast']);
    else assert.ok(maps.every(m => /^ep[12]_(?:outland|citadel|c17)_\d{2}[ab]?$/.test(m)));
    for (const url of ['https://example.test/', local + 'subdir/', local + '?a=1', 'file:///tmp/'])
      await assert.rejects(runEpisodeChecks(null, url, {variant, maps}), /loopback/);
    for (const bad of [[], ['background01'], [maps[0] + ';quit'], [episodeMaps[variant === 'ep2' ? 'episodic' : 'ep2'][0]]])
      await assert.rejects(runEpisodeChecks(null, local, {variant, maps: bad}), /campaign maps/);
  }
});

test('campaign proof requires movement, native swaps, audio and a committed save on the same level', () => {
  const map = 'ep1_c17_00';
  const loaded = {map, mode:'gameplay', lock:true, focus:true, detail:'full', size:'1280x720', buffer:'1280x720',
    position:[1,2,3], angles:[0,-180,0], swaps:11, audio:20, loads:1, save:'idle', generation:''};
  const moved = {...loaded, swaps:24, audio:23, position:[71,2,73], save:'saved', generation:'1'};
  const restored = {...moved, position:loaded.position, angles:[0,180,0], swaps:40, audio:38, loads:2};
  const result = checkMapSamples(map, loaded, moved, restored);
  assert.equal(result.movement, 70);
  assert.equal(result.restoreDelta, 0);
  assert.equal(result.restoreAngle, 0);
  assert.throws(() => checkMapSamples(map, loaded, moved, {...restored, angles:[-42,-116,0]}), /view/);
  assert.throws(() => checkMapSamples(map, loaded, {...moved, position:[1,2,73]}, restored), /movement/);
  assert.throws(() => checkMapSamples(map, loaded, moved, {...restored, position:[1,2,73]}), /position/);
  assert.throws(() => checkMapSamples(map, loaded, moved, {...restored, loads:1}), /level load/);
  assert.throws(() => checkMapSamples(map, loaded, moved, {...restored, generation:'2'}), /changed/);
  for (const change of [{map:'ep1_c17_00a'}, {lock:false}, {focus:false}, {detail:'low'}, {buffer:'640x480'},
    {position:[1, NaN, 2]}, {position:[1,2,3]}, {swaps:11}, {audio:20}, {generation:''}, {save:'error'}])
    assert.throws(() => checkMapSamples(map, loaded, {...moved,...change}, restored));
  assert.throws(() => checkMapSamples(map, loaded, moved, {...restored, position:moved.position}), /position/);
});

function fixture(t) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'source-episodes-'));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const steamRoot = path.join(temp, 'steamapps/common/Half-Life 2'), hl2Root = path.join(temp, 'hl2');
  function write(root, rel, bytes) { const file = path.join(root, rel); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, bytes); }
  function pack(game, entries) {
    const prefix = `${game}/${CAMPAIGNS[game].pack}`, vpk = makeVpk(entries);
    write(steamRoot, `${prefix}_dir.vpk`, vpk.bytes);
    for (const [index, bytes] of vpk.archives) write(steamRoot, `${prefix}_${String(index).padStart(3, '0')}.vpk`, bytes);
  }
  for (const [game, info] of Object.entries(CAMPAIGNS)) {
    const appId = info.contentAppId ?? info.appId;
    write(steamRoot, `../../appmanifest_${appId}.acf`, `"appid" "${appId}" "buildid" "${info.buildId}"`);
    write(steamRoot, `${game}/gameinfo.txt`, game);
    write(steamRoot, `${game}/cfg/chapter1.cfg`, `map ${info.startMap}`);
    write(steamRoot, `${game}/maps/${info.startMap}.bsp`, Buffer.from([86, 66, 83, 80, 20, 0, 0, 0]));
    write(steamRoot, `${game}/save/private.sav`, 'private');
    write(steamRoot, `${game}/cfg/config.cfg`, 'private');
    write(steamRoot, `${game}/priority.txt`, 'loose');
    pack(game, [{ path: 'priority.txt', bytes: game, preloadLength: 2, archive: 1 }]);
  }
  for (const title of ['episodic', 'lostcoast'])
    write(steamRoot, title + '/resource/gamemenu.res', '"label" "#GameUI_GameMenu_ReturnToMainMenu"\n"command" "OpenMainMenuDialog"');
  write(hl2Root, 'hl2/gameinfo.txt', 'HL2'); write(hl2Root, 'platform/resource/platform_english.txt', 'platform');
  write(hl2Root, 'hl2/priority.txt', 'HL2');
  write(hl2Root, '.source-wasm-owner.json', JSON.stringify({ recipe: 'steam-legacy-loose-v1', appId: 220, buildId: '12694556', beta: 'steam_legacy', crcVerified: true }));
  for (const [name, combos] of [['lightmappedgeneric_ps20b.vcs', 96], ['vertexlit_and_unlit_generic_ps20b.vcs', 6]]) {
    const bytes = Buffer.alloc(28); bytes.writeUInt32LE(6); bytes.writeUInt32LE(combos, 8); write(hl2Root, `hl2/shaders/fxc/${name}`, bytes);
  }
  return { temp, steamRoot, hl2Root, write, pack, prepare: (game, suffix = game) => prepareEpisodes({ game, steamRoot, hl2Root, destination: path.join(temp, suffix) }) };
}

test('episode composition verifies packed priority, dependency order and isolated manifests/saves', async t => {
  const f = fixture(t);
  const input = JSON.parse(fs.readFileSync(new URL('../web/wasm-game.json', import.meta.url)));
  for (const game of ['episodic', 'ep2']) {
    const result = f.prepare(game), root = result.destination;
    assert.equal(ownerRootRecipe(root), 'steam-episodes-legacy-base-v1');
    assert.deepEqual(result.inputs.map(i => i.directory), game === 'ep2' ? ['episodic', 'ep2'] : ['episodic']);
    for (const directory of result.inputs.map(i => i.directory)) {
      assert.equal(fs.readFileSync(path.join(root, directory, 'priority.txt'), 'utf8'), directory);
      assert.equal(fs.existsSync(path.join(root, directory, 'save/private.sav')), false);
      assert.equal(fs.existsSync(path.join(root, directory, 'cfg/config.cfg')), false);
    }
    assert.equal(fs.readFileSync(path.join(root, 'hl2/priority.txt'), 'utf8'), 'HL2');
    assert.equal(fs.readFileSync(path.join(root, 'episodic/resource/gamemenu.res'), 'utf8'), '"label" "RETURN TO MAIN MENU"\n"command" "Disconnect"');
    assert.equal(fs.readFileSync(path.join(f.steamRoot, game, 'priority.txt'), 'utf8'), 'loose');
    const policy = await buildRootPolicy(root), manifest = runtimeManifest(input, game);
    assert.deepEqual(Object.keys(policy.variants), [game]); assert.equal(policy.variants[game].namespace, `source-${game}`);
    assert.deepEqual(Object.keys(manifest.variants), [game]); assert.equal(manifest.id, game);
    assert.equal(manifest.persistence.root.replace('{variant}', game), `/save/${game}`);
    assert.throws(() => f.prepare(game), /already exists/);
  }
});

test('Lost Coast uses the shared HL2 depot, with separate maps, menus, saves and owner receipt', async t => {
  const f = fixture(t);
  f.write(f.steamRoot, '../../appmanifest_340.acf', '"appid" "340" "buildid" "16425450"');
  f.write(f.hl2Root, 'hl2/maps/d1_trainstation_01.bsp', 'unused');
  f.write(f.hl2Root, 'hl2/cfg/chapter1.cfg', 'unused');
  f.write(f.hl2Root, 'hl2/cfg/skill.cfg', 'required');
  const { destination, inputs } = f.prepare('lostcoast');
  const read = rel => fs.readFileSync(path.join(destination, rel), 'utf8');
  assert.deepEqual(inputs.map(i => [i.directory, i.appId, i.contentAppId]), [['lostcoast', 340, 220]]);
  assert.equal(ownerRootRecipe(destination), 'steam-lostcoast-legacy-base-v1');
  assert.equal(read('hl2/cfg/skill.cfg'), 'required');
  assert.equal(read('lostcoast/cfg/chapter1.cfg'), 'map d2_lostcoast');
  assert.match(read('lostcoast/resource/gamemenu.res'), /"Disconnect"/);
  for (const rel of ['hl2/maps', 'hl2/cfg/chapter1.cfg', 'episodic', 'ep2', 'lostcoast/save', 'lostcoast/cfg/config.cfg'])
    assert.equal(fs.existsSync(path.join(destination, rel)), false, rel);
  const policy = await buildRootPolicy(destination);
  assert.deepEqual(Object.keys(policy.variants), ['lostcoast']);
  assert.equal(policy.variants.lostcoast.namespace, 'source-lostcoast');
  const input = JSON.parse(fs.readFileSync(new URL('../web/wasm-game.json', import.meta.url)));
  const manifest = runtimeManifest(input, 'lostcoast');
  assert.equal(manifest.title, 'Half-Life 2: Lost Coast');
  assert.equal(manifest.persistence.root.replace('{variant}', manifest.id), '/save/lostcoast');
  const receipt = JSON.parse(read('.source-wasm-owner.json'));
  for (const change of [{ contentAppId: 340 }, { appId: 220 }, { game: 'episodic' },
      { inputs: [{ ...receipt.inputs[0], contentAppId: 340 }] }, { crcVerified: false }]) {
    f.write(destination, '.source-wasm-owner.json', JSON.stringify({ ...receipt, ...change }));
    assert.throws(() => ownerRootRecipe(destination), /unexpected Lost Coast/);
  }
  f.write(f.steamRoot, '../../appmanifest_220.acf', '"appid" "220" "buildid" "wrong"');
  assert.throws(() => f.prepare('lostcoast', 'wrong-install'), /Expected lostcoast build/);
});

test('episode preparation rejects corrupt assets, wrong dependencies and unexpected shaders atomically', t => {
  for (const failure of ['crc', 'dependency', 'map', 'shader']) {
    const f = fixture(t);
    if (failure === 'crc') f.pack('episodic', [{ path: 'sound/voice.wav', bytes: 'corrupt', crc: 0 }]);
    if (failure === 'dependency') f.write(f.steamRoot, '../../appmanifest_380.acf', '"appid" "380" "buildid" "wrong"');
    if (failure === 'map') f.write(f.steamRoot, 'ep2/maps/ep2_outland_01.bsp', 'wrong');
    if (failure === 'shader') f.pack('ep2', [{ path: 'shaders/new.vcs', bytes: 'unreviewed' }]);
    assert.throws(() => f.prepare('ep2', 'rejected'), /CRC mismatch|Expected episodic build|BSP version|shader override/);
    assert.equal(fs.existsSync(path.join(f.temp, 'rejected')), false);
  }
});

test('episode receipt requires Episode One as a verified Episode Two dependency', t => {
  const f = fixture(t), { destination } = f.prepare('ep2');
  const file = path.join(destination, '.source-wasm-owner.json'), receipt = JSON.parse(fs.readFileSync(file));
  receipt.inputs = receipt.inputs.filter(input => input.directory !== 'episodic');
  fs.writeFileSync(file, JSON.stringify(receipt));
  assert.throws(() => ownerRootRecipe(destination), /unexpected episode/);
});
