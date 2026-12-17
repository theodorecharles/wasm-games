#!/usr/bin/env node
import assert from 'node:assert/strict';
import { copyFile, mkdir, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { patchTextureUnits, patchRuntimeHooks } from './xash-webgl.mjs';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const web = process.env.GOLDSOURCE_WEB_DIR ? path.resolve(process.env.GOLDSOURCE_WEB_DIR) : path.join(repo, 'web');
if (process.env.GOLDSOURCE_LIBRARYCACHE) {
  assert.ok(process.env.GOLDSOURCE_WEB_DIR, 'Specify GOLDSOURCE_WEB_DIR outside the checkout for Steam artwork.');
}
if (process.env.GOLDSOURCE_WEB_DIR) {
  assert.ok(!existsSync(web), 'Refusing to overwrite an existing alternate web output.');
  await mkdir(web, { recursive: true });
  for (const name of ['wasm-game.json', 'wasm-game-data.json', 'wasm-game-framework.json']) {
    if (existsSync(path.join(repo, 'web', name))) await copyFile(path.join(repo, 'web', name), path.join(web, name));
  }
}
await rm(path.join(web, 'artifacts'), { recursive: true, force: true });
await rm(path.join(web, 'game-adapter.js'), { force: true });
await mkdir(web, { recursive: true });

const assets = path.join(web, 'assets');
await rm(assets, { recursive: true, force: true });
// Icons come from the variant's verified game data. Only an out-of-tree
// build can opt into local Steam artwork. A portable build uses the theme.
if (process.env.GOLDSOURCE_LIBRARYCACHE) {
  const checkout = await realpath(path.dirname(repo));
  const target = await realpath(web);
  assert.ok(process.env.GOLDSOURCE_WEB_DIR && target !== checkout && !target.startsWith(checkout + path.sep),
    'Use a fresh GOLDSOURCE_WEB_DIR outside the checkout for Steam artwork.');
  const manifest = path.join(web, 'wasm-game.json');
  const config = JSON.parse(await readFile(manifest, 'utf8'));
  const apps = { 'half-life': 70, 'blue-shift': 130, 'opposing-force': 50, 'counter-strike': 10 };
  for (const [variant, id] of Object.entries(apps)) {
    const source = path.join(process.env.GOLDSOURCE_LIBRARYCACHE, String(id), 'library_hero.jpg');
    if (!existsSync(source)) continue;
    const image = await readFile(source);
    assert.ok(image.length >= 4 && image.readUInt16BE(0) === 0xffd8 && image.readUInt16BE(image.length - 2) === 0xffd9,
      `Invalid Steam background for ${variant}`);
    await mkdir(assets, { recursive: true });
    const file = `background-${variant}.jpg`;
    await writeFile(path.join(assets, file), image, { flag: 'wx', mode: 0o600 });
    config.variants[variant].background = '/assets/' + file;
  }
  await writeFile(manifest, JSON.stringify(config, null, 2) + '\n');
}

const result = await build({
  entryPoints: [path.join(repo, 'src/framework-adapter.js')],
  outfile: path.join(web, 'game-adapter.js'),
  bundle: true,
  format: 'iife',
  target: ['es2020'],
  minify: true,
  sourcemap: false,
  loader: { '.wasm': 'file', '.pk3': 'file' },
  assetNames: 'artifacts/[name]-[hash]',
  metafile: true,
  legalComments: 'none',
  plugins: [{
    name: 'framework-xash-glue',
    setup(bundle) {
      bundle.onLoad({ filter: /[/\\]native[/\\]xash-framework\.js$/ }, async ({ path: file }) => ({
        contents: patchRuntimeHooks(patchTextureUnits(await readFile(file, 'utf8'))),
        loader: 'js'
      }));
      bundle.onResolve({ filter: /^\.\/generated\/xash$/ }, args => {
        if (!args.importer.endsWith('/node_modules/xash3d-fwgs/dist/xash3d.js')) return null;
        return { path: path.join(repo, 'native/xash-framework.js') };
      });
    }
  }]
});

const outputs = Object.keys(result.metafile.outputs);
assert.ok(outputs.some(file => file.endsWith('game-adapter.js')));
assert.ok(outputs.filter(file => file.endsWith('.wasm')).length >= 11, 'expected core, renderer, menu, and variant-specific game WASM artifacts');
assert.ok(outputs.some(file => file.endsWith('.pk3')), 'expected Xash support data');
console.log(`Built canonical GoldSource adapter with ${outputs.length - 1} immutable artifacts.`);
