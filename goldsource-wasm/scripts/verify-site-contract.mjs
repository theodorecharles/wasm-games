#!/usr/bin/env node
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const web = path.resolve(process.env.GOLDSOURCE_WEB_DIR || path.join(repo, 'web'));
const framework = path.resolve(process.env.WASM_FRAMEWORK_DIR || path.join(repo, '../../wasm-game-framework'));
const config = JSON.parse(readFileSync(path.join(web, 'wasm-game.json'), 'utf8'));
const data = JSON.parse(readFileSync(path.join(web, 'wasm-game-data.json'), 'utf8'));
const expected = ['half-life', 'blue-shift', 'opposing-force', 'counter-strike'];

assert.equal(JSON.parse(readFileSync(path.join(framework, 'package.json'), 'utf8')).version, '0.9.6');
const frameworkCommit = execFileSync('git', ['-C', framework, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
if (process.env.GOLDSOURCE_FRAMEWORK_RECEIPT) {
  const receipt = JSON.parse(readFileSync(process.env.GOLDSOURCE_FRAMEWORK_RECEIPT, 'utf8'));
  assert.equal(receipt.frameworkCheckoutCommit, frameworkCommit);
  assert.equal(receipt.ownerDataIncluded, false);
  assert.equal(receipt.adapterSourceSHA256, createHash('sha256').update(readFileSync(path.join(repo, 'src/framework-adapter.js'))).digest('hex'));
  let checked = 0;
  for (const [name, expected] of Object.entries(receipt.files)) {
    if (name === 'framework-dist/wasm-game-framework.json') {
      const metadata = JSON.parse(readFileSync(path.join(path.dirname(process.env.GOLDSOURCE_FRAMEWORK_RECEIPT), name), 'utf8'));
      for (const [field, file] of Object.entries({ javascriptSha256: 'wasm-game-framework.js',
        stylesheetSha256: 'wasm-game-framework.css', bootstrapSha256: 'wasm-game-bootstrap.js', documentSha256: 'index.html' })) {
        assert.equal(metadata[field], createHash('sha256').update(readFileSync(path.join(framework, 'dist', file))).digest('hex'));
      }
      continue;
    }
    const mapped = name.startsWith('framework-server/') ? path.join(framework, 'server', name.slice(17))
      : name.startsWith('framework-dist/') ? path.join(framework, 'dist', name.slice(15))
      : name === 'framework-package.json' ? path.join(framework, 'package.json') : null;
    if (!mapped) continue;
    assert.equal(createHash('sha256').update(readFileSync(mapped)).digest('hex'), expected, `Framework overlay bytes changed: ${name}`);
    checked++;
  }
  assert.ok(checked > 10, 'An overlay receipt must attest the actual framework server and browser package.');
  assert.match(readFileSync(path.join(framework, 'dist/wasm-game-framework.js'), 'utf8'), /publicUrl/);
  console.log(`Explicit integration overlay verified against ${checked} actual framework files; this is not the old locked framework release.`);
} else assert.equal(frameworkCommit, '5284c74a039f7854bc791a63dabfe19678a96c7a');
assert.equal(typeof (await import(path.join(framework, 'dist/wasm-game-framework.js'))).default.publicUrl, 'function',
  'GoldSource needs the public-prefix-aware framework for assets and multiplayer');
assert.equal(existsSync(path.join(web, 'index.html')), false, 'the framework must own index.html');
assert.equal(existsSync(path.join(web, 'service-worker.js')), false, 'the framework must own the service worker');
assert.equal(existsSync(path.join(web, 'app.webmanifest')), false, 'the framework must render the web manifest');
assert.equal(readdirSync(web, { recursive: true }).some(name => String(name).endsWith('.css')), false, 'the framework must own CSS');
assert.deepEqual(Object.keys(config.variants), expected);
assert.deepEqual(Object.keys(data.variants), expected);
assert.equal(config.displayMode, 'dynamic');
assert.equal(config.nativeManaged, true);
assert.equal(config.syncBackbuffer, false);
assert.equal(config.resizeTransition, 'immediate');
assert.equal(config.fullscreen, true);
assert.equal(config.menuCursor, 'browser');
assert.equal(config.controller.mode, 'wasdMouse');
assert.equal(config.persistence.root, '/persistent/goldsource/{variant}');
assert.equal(readFileSync(path.join(repo, 'src/framework-adapter.js'), 'utf8').includes('WolfWasmShell'), false);

for (const key of expected) {
  const variant = config.variants[key];
  assert.equal((variant.controller || config.controller).mode, 'wasdMouse');
  const policy = data.variants[key];
  assert.equal(variant.icon, `/game-data/files/icon-512?variant=${key}`);
  assert.equal(variant.icon, variant.pwa.icons.find(icon => icon.sizes === '512x512')?.src);
  if (key !== 'counter-strike') {
    assert.equal(variant.maxDpr, 3);
    const metadata = JSON.parse(readFileSync(path.join(repo, 'games', key, 'game.json'), 'utf8'));
    assert.equal(metadata.icon, variant.icon);
    assert.equal(metadata.description, variant.description);
    const mounted = policy.files.filter(file => file.mountName).map(({ name, path, mountName, size, sha256 }) =>
      ({ name, path, mountName, size, sha256 }));
    assert.deepEqual(metadata.dataFiles, mounted, key + ' owner package checksums are stale');
  }
  if (variant.background) {
    assert.equal(variant.background, `/assets/background-${key}.jpg`);
    const image = readFileSync(path.join(web, variant.background));
    assert.equal(image.readUInt16BE(0), 0xffd8);
    assert.equal(image.readUInt16BE(image.length - 2), 0xffd9);
  }
  assert.match(variant.pwa.id, /^\/apps\/goldsource\//);
  assert.deepEqual(variant.pwa.icons.map(icon => icon.sizes), ['192x192', '512x512']);
  assert.ok(variant.pwa.icons.every(icon => icon.src.includes(`variant=${key}`)), `${key} PWA icons must be variant-scoped`);
  assert.ok(policy.files.some(file => file.key === 'valve' && file.required !== false));
  assert.ok(policy.files.some(file => file.key === 'valve-liblist' && file.mountName === 'valve/liblist.gam'),
    `${key} must mount the descriptor Xash uses to register the Valve directory`);
  assert.ok(policy.files.some(file => file.key === 'icon-192' && file.mount === false));
  assert.ok(policy.files.some(file => file.key === 'icon-512' && file.mount === false));
  for (const file of policy.files) {
    assert.ok(Number.isSafeInteger(file.size) && file.size > 0, `${key}/${file.key} needs an exact size`);
    assert.match(file.sha256, /^[a-f0-9]{64}$/, `${key}/${file.key} needs an exact SHA-256`);
  }
}

assert.equal(config.variants['blue-shift'].identity, false);
assert.match(config.variants['counter-strike'].description, /multiplayer/i);
assert.ok(data.variants['blue-shift'].files.some(file => file.key === 'bshift'));
assert.ok(data.variants['blue-shift'].files.some(file => file.key === 'bshift-liblist'));
assert.ok(data.variants['opposing-force'].files.some(file => file.key === 'gearbox'));
assert.ok(data.variants['opposing-force'].files.some(file => file.key === 'gearbox-liblist'));
assert.ok(data.variants['counter-strike'].files.some(file => file.key === 'cstrike'));
assert.ok(data.variants['counter-strike'].files.some(file => file.key === 'cstrike-liblist'));
const csHostStart = readFileSync(path.join(repo, 'runtime/counter-strike/start.sh'), 'utf8');
assert.match(csHostStart, /yohimik\/cs-web-server@sha256:[a-f0-9]{64}/,
  'Counter-Strike multiplayer host image must be immutable');
assert.match(csHostStart, /CS_BRIDGE_PORT:-4192/,
  'Counter-Strike host default must match the adapter bridge fallback');
assert.ok(existsSync(path.join(repo, 'runtime/counter-strike/stop.sh')),
  'Counter-Strike multiplayer host needs a targeted stop command');

const adapter = path.join(web, 'game-adapter.js');
assert.ok(existsSync(adapter) && statSync(adapter).size > 1000, 'built adapter is missing');
const bundle = readFileSync(adapter, 'utf8');
for (const hook of ['getFrameCount', 'goldsourceFrameCount', 'goldsourceRenderedFps', 'goldsourceAudioContexts',
  'wasm-game-framework-user-gesture', 'noInitialRun']) {
  assert.ok(bundle.includes(hook), `Missing bundled Xash hook ${hook}`);
}
const artifacts = readdirSync(path.join(web, 'artifacts')).map(name => path.join(web, 'artifacts', name));
for (const [name, required] of [
  ['opfor-client', ['HUD_Init', 'HUD_Redraw']],
  ['opfor-server', ['monster_gonome', 'monster_geneworm', 'monster_shocktrooper', 'monster_pitworm']],
  ['bshift-client', ['HUD_Init', 'HUD_Redraw']],
  ['bshift-server', ['item_armorvest', 'item_helmet', 'monster_rosenberg',
    '_ZN12CBaseMonster16CallMonsterThinkEv', '_ZN11CBaseEntity17SUB_CallUseToggleEv',
    '_ZN9CFuncPlat10CallGoDownEv', '_ZN9CFuncPlat10CallHitTopEv', '_ZN9CFuncPlat13CallHitBottomEv']]
]) {
  const modules = artifacts.filter(file => path.basename(file).startsWith(name + '-framework-') && file.endsWith('.wasm'));
  assert.equal(modules.length, 1, `Missing or duplicate ${name} library`);
  const bytes = readFileSync(modules[0]);
  const exports = WebAssembly.Module.exports(new WebAssembly.Module(bytes));
  if (name === 'opfor-server') {
    for (const footstep of ['gonome/gonome_step1.wav', 'gonome/gonome_step2.wav']) {
      assert.ok(bytes.includes(footstep), `Missing Gonome footstep precache for ${footstep}`);
    }
  }
  for (const symbol of required) {
    assert.ok(exports.some(item => item.kind === 'function' && item.name === symbol), `${name} needs ${symbol}`);
  }
}
assert.ok(artifacts.filter(file => file.endsWith('.wasm')).length >= 9);
assert.ok(artifacts.some(file => file.endsWith('.pk3')));
const patchedCore = artifacts.find(file => /xash-framework-.*\.wasm$/.test(file));
assert.ok(patchedCore, 'the built site must use the patched native Xash core');
const coreBytes = readFileSync(patchedCore);
const coreModule = new WebAssembly.Module(coreBytes);
assert.ok(WebAssembly.Module.imports(coreModule).some(item => item.name === 'eglSwapBuffers'),
  'Native frame metering requires the EGL swap import');
const coreExports = new Set(WebAssembly.Module.exports(coreModule)
  .filter(item => item.kind === 'function').map(item => item.name));
for (const symbol of [
  'WasmGame_RuntimeState', 'WasmGame_CaptureIntent', 'WasmGame_PlayerNameStatus',
  'WasmGame_PointerDelta', 'WasmGame_PointerMove', 'WasmGame_Resize',
  'WasmGame_SetInputCaptured', 'WasmGame_ControllerAction', 'WasmGame_ControllerMouse'
]) {
  assert.ok(coreExports.has(symbol), `patched Xash core does not export ${symbol}`);
}
for (const command of ['-noenginejoy', 'host_writeconfig', 'ui_cmd_on_connect']) {
  assert.ok(coreBytes.includes(command), `missing Xash control or persistence command ${command}`);
}
const renderer = readFileSync(artifacts.find(file => /libref_webgl2-.*\.wasm$/.test(file)));
for (const name of ['r_shadows', 'r_detailtextures', 'r_sprite_lighting', 'r_decals']) {
  assert.ok(renderer.includes(name), `missing WebGL 2 profile setting ${name}`);
}
assert.equal(artifacts.some(file => /\/xash-[A-Z0-9]+\.wasm$/.test(file)), false,
  'the package core without the framework state seam must not be shipped');
for (const file of artifacts.filter(file => file.endsWith('.wasm'))) {
  assert.deepEqual(readFileSync(file).subarray(0, 4), Buffer.from([0, 97, 115, 109]), `${path.basename(file)} is not WebAssembly`);
}
for (const file of artifacts.filter(file => file.endsWith('.pk3'))) {
  assert.deepEqual(readFileSync(file).subarray(0, 4), Buffer.from([80, 75, 3, 4]), `${path.basename(file)} is not PK3 data`);
}

const tracked = execFileSync('git', ['-C', repo, 'ls-files'], { encoding: 'utf8' }).split('\n').filter(Boolean);
for (const file of tracked) {
  assert.equal(/(^|\/)(dayone|hldm|uplink)\.zip$/i.test(file), false, `unlicensed demo archive remains tracked: ${file}`);
  assert.equal(/\.(wad|bsp|mdl|sav)$/i.test(file), false, `game-data asset remains tracked: ${file}`);
}
console.log('Verified GoldSource framework 0.9.6 suite, browser cursor, native controller, persistence, PWA, and game-data boundary contract.');
