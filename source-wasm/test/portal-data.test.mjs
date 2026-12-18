import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { makeVpk } from './vpk-fixture.mjs';
import { buildRootPolicy, ownerRootRecipe } from '../scripts/source-data-policy.mjs';
import { stageEpisodeArt } from '../scripts/stage-episode-art.mjs';
import { runtimeIcon, runtimeManifest } from '../scripts/generate-runtime-manifest.mjs';
import { preparePortalRuntime } from '../scripts/prepare-portal-runtime-data.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const packs = ['portal/portal_pak', 'hl2/hl2_textures', 'hl2/hl2_sound_vo_english',
  'hl2/hl2_sound_misc', 'hl2/hl2_misc', 'platform/platform_misc'];
function fixture(t) {
  const temp = mkdtempSync(path.join(os.tmpdir(), 'source-portal-'));
  t.after(() => rmSync(temp, { recursive: true, force: true }));
  const steam = path.join(temp, 'steam'), destination = path.join(temp, 'owner');
  function loose(rel, bytes) {
    const file = path.join(steam, rel); mkdirSync(path.dirname(file), { recursive: true }); writeFileSync(file, bytes);
  }
  function pack(prefix, entries) {
    const archive = makeVpk(entries); loose(`${prefix}_dir.vpk`, archive.bytes);
    for (const [index, bytes] of archive.archives) loose(`${prefix}_${String(index).padStart(3, '0')}.vpk`, bytes);
  }
  for (const prefix of packs) pack(prefix, []);
  for (const game of ['hl2', 'portal']) {
    loose(`${game}/gameinfo.txt`, `"GameInfo" { game "${game}" }`);
    loose(`${game}/steam.inf`, 'ClientVersion=fixture');
  }
  loose('portal/maps/testchmb_a_00.bsp', Buffer.from([86, 66, 83, 80, 20, 0, 0, 0]));
  pack('hl2/hl2_misc', [
    { path: 'scripts/surfaceproperties_manifest.txt', bytes: 'manifest' },
    { path: 'scripts/surfaceproperties.txt', bytes: 'surface' },
    { path: 'shaders/fxc/vertexlit_and_unlit_generic_vs20.vcs', bytes: Buffer.from([6, 0, 0, 0]) }
  ]);
  const manifest = path.join(temp, 'appmanifest_400.acf');
  writeFileSync(manifest, '"AppState" { "appid" "400" "buildid" "19017868" }');
  const env = { ...process.env, SOURCE_WASM_GAME: 'portal', PORTAL_STEAM_ROOT: steam,
    PORTAL_OWNER_ROOT: destination, PORTAL_APP_MANIFEST: manifest, HL2_VPK_REPAIR_ROOT: '' };
  const run = () => spawnSync(process.execPath, [path.join(root, 'scripts/prepare-steam-legacy-data.mjs')], { env, encoding: 'utf8' });
  return { temp, steam, destination, manifest, loose, pack, env, run };
}

test('Portal extraction preserves game/shared precedence and produces a Portal-only policy', async t => {
  const f = fixture(t);
  f.loose('portal/priority.txt', 'loose');
  f.loose('portal/cfg/config.cfg', 'private bindings');
  f.loose('portal/save/slot.sav', 'private save');
  f.pack('portal/portal_pak', [{ path: 'priority.txt', bytes: 'Portal packed', preloadLength: 2, archive: 1 }]);
  f.pack('hl2/hl2_textures', [{ path: 'priority.txt', bytes: 'shared packed' }]);
  const result = f.run(); assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(path.join(f.destination, 'portal/priority.txt'), 'utf8'), 'Portal packed');
  assert.equal(readFileSync(path.join(f.destination, 'hl2/priority.txt'), 'utf8'), 'shared packed');
  assert.equal(existsSync(path.join(f.destination, 'portal/cfg/config.cfg')), false);
  assert.equal(existsSync(path.join(f.destination, 'portal/save/slot.sav')), false);
  assert.equal(readFileSync(path.join(f.steam, 'portal/priority.txt'), 'utf8'), 'loose');
  assert.equal(ownerRootRecipe(f.destination), 'steam-portal-loose-v1');
  const policy = await buildRootPolicy(f.destination);
  assert.deepEqual(Object.keys(policy.variants), ['portal']);
  assert.equal(policy.variants.portal.namespace, 'source-portal');
  assert.ok(policy.variants.portal.files.some(file => file.path === 'hl2/scripts/surfaceproperties.txt'));
  assert.ok(policy.variants.portal.files.every(file => !file.path.startsWith('.')));
  const site = path.join(f.temp, 'site'); mkdirSync(site);
  const generated = spawnSync(process.execPath, [path.join(root, 'scripts/generate-game-data.mjs')], {
    env: { ...f.env, HL2_OWNER_ROOT: f.destination, SOURCE_WASM_WEB_DIR: site }, encoding: 'utf8'
  });
  assert.equal(generated.status, 0, generated.stderr);
  const stub = JSON.parse(readFileSync(path.join(site, 'wasm-game-data.json')));
  assert.deepEqual(Object.keys(stub.variants), ['portal']);
  assert.equal(stub.variants.portal.version, 'steam-portal-loose-v1');
});

test('Portal refuses wrong app/build, corrupt packed bytes and incompatible opening maps', t => {
  for (const error of ['app', 'build', 'crc', 'map']) {
    const f = fixture(t);
    if (error === 'app') writeFileSync(f.manifest, '"appid" "220" "buildid" "19017868"');
    if (error === 'build') writeFileSync(f.manifest, '"appid" "400" "buildid" "1"');
    if (error === 'crc') f.pack('portal/portal_pak', [{ path: 'sound/voice.wav', bytes: 'bad', crc: 0 }]);
    if (error === 'map') f.loose('portal/maps/testchmb_a_00.bsp', 'wrong map');
    const result = f.run(); assert.notEqual(result.status, 0);
    assert.match(result.stderr, /Portal.*build|CRC mismatch|BSP version/);
    assert.equal(existsSync(f.destination), false);
  }
});

test('Portal receipt and standalone manifest cannot silently fall back to HL2', t => {
  const f = fixture(t), result = f.run(); assert.equal(result.status, 0, result.stderr);
  const receipt = path.join(f.destination, '.source-wasm-owner.json');
  const owner = JSON.parse(readFileSync(receipt)); owner.appId = 220; writeFileSync(receipt, JSON.stringify(owner));
  assert.throws(() => ownerRootRecipe(f.destination), /unexpected Portal/);
  const input = JSON.parse(readFileSync(path.join(root, 'web/wasm-game.json')));
  const before = JSON.stringify(input), portal = runtimeManifest(input, 'portal');
  assert.equal(portal.id, 'portal'); assert.equal(portal.defaultVariant, 'portal');
  assert.deepEqual(Object.keys(portal.variants), ['portal']);
  assert.equal(portal.persistence.root, '/save/{variant}');
  assert.equal(portal.pwa.name, 'Portal');
  assert.equal(JSON.stringify(input), before);
  assert.equal(runtimeManifest(input).id, 'hl2');
  assert.throws(() => runtimeManifest(input, 'unknown'), /reviewed Source/);
});

test('Portal uses the native resizable surface and its own artwork at both manifest levels', () => {
  const input = JSON.parse(readFileSync(path.join(root, 'web/wasm-game.json')));
  const manifest = runtimeManifest(input, 'portal');
  for (const level of [manifest, manifest.variants.portal]) {
    assert.equal(level.displayMode, 'dynamic');
    assert.equal(level.nativeManaged, true);
    assert.equal(level.pointerWidth, null);
    assert.equal(level.pointerHeight, null);
    assert.equal(level.icon, '/portal-icon.png');
    assert.equal(level.background, '/portal-background.png');
    assert.deepEqual(level.pwa.icons, [
      { src: level.icon, sizes: '512x512', type: 'image/png', purpose: 'any' }
    ]);
  }
  assert.equal(runtimeIcon('portal'), null);
  assert.ok(manifest.profiles.some(p => p.value === 'ultra'));
  assert.ok(manifest.fpsTargets.includes(120));
  assert.throws(() => stageEpisodeArt('portal', '', '', path.join(root, 'web')), /outside/);
});

test('Portal staging selects its own install and library art, refusing to overwrite either image', t => {
  const tmp = mkdtempSync(path.join(os.tmpdir(), 'portal-art-'));
  t.after(() => rmSync(tmp, { recursive: true, force: true }));
  const site = path.join(tmp, 'site');
  const install = path.join(tmp, 'game');
  const resources = path.join(install, 'portal/resource');
  mkdirSync(site);
  mkdirSync(resources, { recursive: true });
  const stage = () => stageEpisodeArt('portal', install, tmp, site);
  assert.throws(stage, { code: 'ENOENT', path: path.join(resources, 'game.icns') });
  const icns = Buffer.from('69636e7300000011696330390000000900', 'hex');
  writeFileSync(path.join(resources, 'game.icns'), icns);
  assert.throws(stage, { code: 'ENOENT', path: path.join(tmp, '400/library_hero.jpg') });
  const background = path.join(site, 'portal-background.png');
  writeFileSync(background, 'existing');
  assert.throws(stage, /already exists/);
  assert.equal(readFileSync(background, 'utf8'), 'existing');
  assert.equal(existsSync(path.join(site, 'portal-icon.png')), false);
});

test('Portal compatibility recipe replaces only the complete matching shader set and retains provenance', t => {
  const f = fixture(t);
  function vcs(combos) { const b = Buffer.alloc(28); b.writeUInt32LE(6); b.writeUInt32LE(combos, 8); return b; }
  f.loose('hl2/shaders/fxc/lightmappedgeneric_ps20b.vcs', vcs(288));
  f.loose('hl2/shaders/fxc/vertexlit_and_unlit_generic_ps20b.vcs', vcs(18));
  const result = f.run(); assert.equal(result.status, 0, result.stderr);
  const shaderRoot = path.join(f.temp, 'legacy'), destination = path.join(f.temp, 'runtime');
  mkdirSync(path.join(shaderRoot, 'hl2/shaders/fxc'), { recursive: true });
  const shaderReceipt = { recipe: 'steam-legacy-loose-v1', appId: 220, buildId: '12694556', beta: 'steam_legacy', crcVerified: true };
  writeFileSync(path.join(shaderRoot, '.source-wasm-owner.json'), JSON.stringify(shaderReceipt));
  for (const [name, count] of [['lightmappedgeneric_ps20b.vcs', 96], ['vertexlit_and_unlit_generic_ps20b.vcs', 6], ['vertexlit_and_unlit_generic_vs20.vcs', 192]]) {
    writeFileSync(path.join(shaderRoot, 'hl2/shaders/fxc', name), vcs(count));
  }
  const input = { portalRoot: f.destination, shaderRoot, destination };
  const prepared = preparePortalRuntime(input);
  assert.equal(prepared.shaderFiles, 3);
  assert.equal(ownerRootRecipe(destination), 'steam-portal-legacy-shaders-v1');
  for (const rel of ['portal/maps/testchmb_a_00.bsp', 'portal/gameinfo.txt', 'hl2/scripts/surfaceproperties.txt']) {
    assert.deepEqual(readFileSync(path.join(destination, rel)), readFileSync(path.join(f.destination, rel)));
  }
  const shaderRel = 'hl2/shaders/fxc/lightmappedgeneric_ps20b.vcs';
  assert.equal(readFileSync(path.join(destination, shaderRel)).readUInt32LE(8), 96);
  assert.equal(readFileSync(path.join(f.destination, shaderRel)).readUInt32LE(8), 288);
  const receipt = JSON.parse(readFileSync(path.join(destination, '.source-wasm-owner.json')));
  assert.equal(receipt.shaderBuildId, '12694556');
  assert.ok(receipt.replacements.every(r => /^[a-f0-9]{64}$/.test(r.originalSha256) && /^[a-f0-9]{64}$/.test(r.sha256)));
  assert.throws(() => preparePortalRuntime(input), /already exists/);
  const second = { ...input, destination: path.join(f.temp, 'refused') };
  writeFileSync(path.join(shaderRoot, shaderRel), vcs(288));
  assert.throws(() => preparePortalRuntime(second), /combo ABI/);
  assert.equal(existsSync(second.destination), false);
  writeFileSync(path.join(shaderRoot, '.source-wasm-owner.json'), JSON.stringify({ ...shaderReceipt, buildId: 'wrong' }));
  assert.throws(() => preparePortalRuntime(second), /verified HL2/);
});
