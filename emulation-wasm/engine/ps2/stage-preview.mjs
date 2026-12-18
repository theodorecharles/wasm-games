// Assemble a private development site and provision one test disc through the
// real framework validator. Never writes to a game package or a live library.
import { createReadStream } from 'node:fs';
import { copyFile, mkdir, readFile, stat, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const [buildPath, outputPath, frameworkPath, diagnosticPath, mode, existingEntry] = process.argv.slice(2);
const game = mode === '--halo-dive';
if (mode && !game) throw new Error('Unknown preview type.');
if (existingEntry && (!game || !diagnosticPath)) throw new Error('Only reuse a verified Halo Dive entry.');
if (!outputPath || !buildPath || !frameworkPath) {
  throw new Error('Usage: node stage-preview.mjs BUILD_DIR NEW_DIRECTORY FRAMEWORK_ROOT [test.iso [--halo-dive]]');
}
const build = resolve(buildPath);
const output = resolve(outputPath);
const framework = resolve(frameworkPath);
const source = fileURLToPath(new URL('.', import.meta.url));
const site = join(output, 'site');
const data = join(output, 'data');
const web = join(source, '../../web');
const readJson = async name => JSON.parse(await readFile(join(web, name), 'utf8'));
const saveJson = (name, value) => writeFile(join(site, name), JSON.stringify(value, null, 2) + '\n');
const config = await readJson('wasm-game.json');
const manifest = await readJson('wasm-game-data.json');
const variant = config.variants.ps2;
config.defaultVariant = 'ps2';
config.variants = { ps2: variant };
config.nativeManaged = true;
config.preferencesNamespace = config.persistenceNamespace = 'ps2-play-preview';
config.persistence.root = '/persistent/ps2-preview';
manifest.variants = { ps2: manifest.variants.ps2 };
variant.status = 'Development preview';
variant.runtimeReady = true;
config.graphics = variant.graphics = true;
config.advanced = variant.advanced = true;
config.profiles = [
  { value: 'native', label: 'PS2 native (1×)' },
  { value: 'double', label: 'High resolution (2×)' }
];
config.defaultProfile = 'native';
variant.description = 'Test the pad with arrows or WASD, K for Cross and Enter for Start. P pauses. F5 saves, F9 restores, F10 exits.';
if (game) {
  variant.title = 'Halo Dive';
  variant.description = 'Fly through 20 rings at sunset. Enter starts or pauses. Steer with the arrows or WASD and hold K to boost. F5 saves, F9 loads and F10 exits.';
  variant.pwa.name = 'Halo Dive';
  variant.pwa.shortName = 'Halo Dive';
  variant.pwa.description = 'A sunset slalom for the Play! PS2 development host.';
}
await mkdir(output, { mode: 0o700 });
for (const path of [site, data, join(site, 'ps2'), join(site, 'assets')]) await mkdir(path);
await saveJson('wasm-game.json', config);
await saveJson('wasm-game-data.json', manifest);
for (const name of ['data-validator.mjs', 'assets/ps2.svg', 'assets/background.svg']) {
  await copyFile(join(web, name), join(site, name));
}
for (const name of ['game-adapter.js', 'range-disc.mjs']) await copyFile(join(source, name), join(site, name));
await copyFile(join(source, '../../adapters/controller-profiles.mjs'), join(site, 'controller-profiles.mjs'));
for (const name of ['emulator.js', 'emulator.wasm']) await copyFile(join(build, name), join(site, 'ps2', name));
let media;
if (diagnosticPath) {
  const { size } = await stat(diagnosticPath);
  if (size > 2 * 1024 * 1024) throw new Error('Only a small homebrew disc belongs in this preview.');
  if (game && (await readFile(diagnosticPath)).toString('ascii', 32768 + 40, 32768 + 49) !== 'HALO_DIVE') {
    throw new Error('Expected a Halo Dive ISO.');
  }
  const require = createRequire(import.meta.url);
  const { normalizeManifestCollection } = require(join(framework, 'server/provisioning.js'));
  const { createMediaLibraryStore } = require(join(framework, 'server/media-library.js'));
  const store = createMediaLibraryStore({
    manifest: normalizeManifestCollection(manifest).get('ps2').mediaLibrary,
    dataRoot: data, validatorRoot: site
  });
  const upload = await store.beginUpload({ files: [{ name: game ? 'Halo Dive.iso' : 'Controller Test.iso', size }] });
  await store.acceptUploadFile(upload.id, upload.files[0].id, createReadStream(diagnosticPath));
  media = await store.commitUpload(upload.id);
  if (existingEntry) {
    // Keep the existing per-disc state key only after the new validator
    // accepts byte-identical media. Reuse just this private test entry.
    const { rename } = await import('node:fs/promises');
    const original = await readJsonEntry(existingEntry);
    const folder = join(data, 'media/emulation-media-ps2-media/entries');
    const fresh = join(folder, media.id);
    const incoming = await readJsonEntry(fresh);
    if (!/^[a-f0-9]{32}$/.test(original.id) || original.primary !== 'Halo Dive.iso' ||
        original.label !== media.label || original.totalSize !== size ||
        JSON.stringify(original.files) !== JSON.stringify(incoming.files) ||
        JSON.stringify(original.validation) !== JSON.stringify(incoming.validation) ||
        !(await readFile(join(existingEntry, 'files', original.primary))).equals(await readFile(diagnosticPath))) {
      throw new Error('The requested media identity belongs to a different or incompatible disc.');
    }
    await copyFile(join(existingEntry, '.media-entry.json'), join(fresh, '.media-entry.json'));
    await rename(fresh, join(folder, original.id));
    media = { ...media, id: original.id, createdAt: original.createdAt };
  }
}
async function readJsonEntry(path) {
  return JSON.parse(await readFile(join(path, '.media-entry.json'), 'utf8'));
}
console.log(JSON.stringify({ site, data, media }, null, 2));
