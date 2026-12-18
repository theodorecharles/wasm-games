'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const build = path.resolve(process.argv[2]);
const framework = path.resolve(process.argv[3] || process.env.COD2_WASM_FRAMEWORK_DIR ||
  path.join(require('node:os').homedir(), 'Development/wasm-game-framework'));
const packageMetadata = require('./preview-framework')(framework);
const preview = path.join(build, 'preview');
const site = path.join(build, 'site');
const worker = path.join(__dirname, '../downstream/worker');
const client = path.join(build, 'client');
const manifest = JSON.parse(fs.readFileSync(path.join(site, 'wasm-game.json'), 'utf8'));
const variant = manifest.variants['cod2-mp'];
const description = 'Development preview of the reconstructed multiplayer client.';
Object.assign(manifest, {
  runtimeReady: false, runtimeStatus: 'development-preview', description,
  displayMode: '4:3', canvasWidth: 1024, canvasHeight: 768,
  // The native device is created at Play. All three modes keep the UI's 4:3 aspect.
  graphics: true, advanced: true, fps: true, dynamicQuality: false, defaultDynamicQuality: false,
  profiles: [
    { value: 'performance', label: 'Performance (640 × 480)' },
    { value: 'balanced', label: 'Balanced (800 × 600)' },
    { value: 'high', label: 'High (1024 × 768)' }
  ],
  defaultProfile: 'high', fpsTargets: [30, 60], defaultFps: 60,
  // UI_MouseEventAbsolute receives the native UI's fixed virtual coordinates.
  pointerWidth: 640, pointerHeight: 480, pointerFit: 'contain',
  fullscreen: true, pointerLock: true, menuCursor: 'native',
  controller: { mode: 'wasdMouse' }, persistence: { root: '/profiles/cod2-mp', namespace: 'cod2-mp' }
});
Object.assign(variant, { description, loadingTitle: 'Starting Call of Duty 2…' });
variant.pwa.description = description;
const sources = [
  [worker, 'cod2-worker.js'], [worker, 'game-adapter.js'],
  [client, 'cod2.js'], [client, 'cod2.wasm'],
  [site, 'cod2-diagnostic.svg'], [site, 'wasm-game-data.json']
];
const allowed = new Set(['wasm-game.json', 'wasm-game-framework.json', ...sources.map(([, name]) => name)]);
fs.mkdirSync(preview, { recursive: true });
for (const filename of fs.readdirSync(preview)) {
  assert.ok(allowed.has(filename) && fs.lstatSync(path.join(preview, filename)).isFile(),
    'Unexpected content in private preview directory: ' + filename);
}
for (const [source, name] of sources) {
  const target = path.join(preview, name);
  if (name === 'game-adapter.js') {
    const audio = fs.readFileSync(path.join(worker, 'cod2-audio.js'), 'utf8');
    const adapter = fs.readFileSync(path.join(source, name), 'utf8');
    fs.writeFileSync(target, audio + '\n;\n' + adapter);
  } else {
    fs.copyFileSync(path.join(source, name), target);
  }
}
fs.writeFileSync(path.join(preview, 'wasm-game-framework.json'), JSON.stringify(packageMetadata, null, 2) + '\n');
fs.writeFileSync(path.join(preview, 'wasm-game.json'), JSON.stringify(manifest, null, 2) + '\n');
console.log('Staged private CoD2 worker client under ' + preview);
