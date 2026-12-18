#!/usr/bin/env node
// Portal's current Steam shaders use a newer combo ABI than the pinned engine.
// Produce a separate runtime tree using the owner's matching Source shaders.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';

const sha = bytes => createHash('sha256').update(bytes).digest('hex');
function files(root, relative = '') {
  const output = [];
  for (const name of fs.readdirSync(path.join(root, relative)).sort()) {
    const rel = path.posix.join(relative, name), stat = fs.lstatSync(path.join(root, rel));
    if (stat.isSymbolicLink()) throw new Error(`Symlink in owner input: ${rel}`);
    if (stat.isDirectory()) output.push(...files(root, rel));
    else if (stat.isFile()) output.push(rel);
  }
  return output;
}
export function preparePortalRuntime({ portalRoot, shaderRoot, destination }) {
  [portalRoot, shaderRoot, destination] = [portalRoot, shaderRoot, destination].map(value => path.resolve(value));
  for (const root of [portalRoot, shaderRoot]) {
    if (fs.lstatSync(root).isSymbolicLink()) throw new Error('Owner root must not be a symlink');
    if (destination === root || destination.startsWith(root + path.sep)) throw new Error('Destination must be separate from owner inputs');
  }
  if (fs.existsSync(destination)) throw new Error('Destination already exists');
  const readReceipt = root => JSON.parse(fs.readFileSync(path.join(root, '.source-wasm-owner.json')));
  const portal = readReceipt(portalRoot), shader = readReceipt(shaderRoot);
  if (portal.recipe !== 'steam-portal-loose-v1' || portal.appId !== 400 || portal.buildId !== '19017868' || portal.crcVerified !== true) {
    throw new Error('Expected verified Portal build 19017868');
  }
  if (shader.recipe !== 'steam-legacy-loose-v1' || shader.appId !== 220 || shader.buildId !== '12694556'
      || shader.beta !== 'steam_legacy' || shader.crcVerified !== true) throw new Error('Expected verified HL2 steam_legacy shaders');
  const portalFiles = files(portalRoot), shaderFiles = files(shaderRoot, 'hl2/shaders');
  const originals = portalFiles.filter(rel => rel.startsWith('hl2/shaders/'));
  if (JSON.stringify(originals) !== JSON.stringify(shaderFiles)) throw new Error('Shader file sets differ; explicit review required');
  for (const [name, combos] of [['lightmappedgeneric_ps20b.vcs', 96], ['vertexlit_and_unlit_generic_ps20b.vcs', 6]]) {
    const bytes = fs.readFileSync(path.join(shaderRoot, 'hl2/shaders/fxc', name));
    if (bytes.length < 28 || bytes.readUInt32LE(0) !== 6 || bytes.readUInt32LE(8) !== combos) {
      throw new Error(`Shader combo ABI does not match the pinned Source engine: ${name}`);
    }
  }
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const staging = fs.mkdtempSync(path.join(path.dirname(destination), '.portal-runtime-'));
  let published = false;
  try {
    for (const rel of portalFiles) {
      if (rel === '.source-wasm-owner.json') continue;
      const target = path.join(staging, rel); fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.copyFileSync(path.join(portalRoot, rel), target, fs.constants.COPYFILE_FICLONE);
    }
    const replacements = shaderFiles.map(rel => {
      const before = fs.readFileSync(path.join(portalRoot, rel)), bytes = fs.readFileSync(path.join(shaderRoot, rel));
      fs.writeFileSync(path.join(staging, rel), bytes);
      return { path: rel, originalSha256: sha(before), sha256: sha(bytes), size: bytes.length };
    });
    const receipt = { schema: 1, recipe: 'steam-portal-legacy-shaders-v1', appId: 400, buildId: portal.buildId,
      crcVerified: true, portalRoot, shaderRoot, portalReceiptSha256: sha(fs.readFileSync(path.join(portalRoot, '.source-wasm-owner.json'))),
      shaderAppId: 220, shaderBuildId: shader.buildId,
      shaderReceiptSha256: sha(fs.readFileSync(path.join(shaderRoot, '.source-wasm-owner.json'))), replacements };
    fs.writeFileSync(path.join(staging, '.source-wasm-owner.json'), JSON.stringify(receipt, null, 2) + '\n');
    fs.renameSync(staging, destination); published = true;
    return { destination, recipe: receipt.recipe, shaderFiles: replacements.length };
  } finally {
    if (!published) fs.rmSync(staging, { recursive: true, force: true });
  }
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [portalRoot, shaderRoot, destination] = process.argv.slice(2);
  if (!portalRoot || !shaderRoot || !destination) throw new Error('Usage: prepare-portal-runtime-data.mjs PORTAL_LOOSE_ROOT HL2_LEGACY_ROOT NEW_DESTINATION');
  console.log(JSON.stringify(preparePortalRuntime({ portalRoot, shaderRoot, destination }), null, 2));
}
