// Render a deterministic camera path over the static city. No game loop,
// traffic, or player input is involved. Pipe RGBA directly into an encoder.
import { once } from 'node:events';
import { createHash } from 'node:crypto';
import { openAsBlob } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { loadChicago } from './geometry.mjs';
import { prepareScene } from './scene.mjs';
import { renderTerrain } from './render.mjs';

const [, , modulePath, corePath, companionPath] = process.argv;
if (!modulePath || !corePath || process.stdout.isTTY) {
  throw new Error('Provide the probe module, CORE.AR and optional 1560.ar, and pipe stdout to ffmpeg');
}
const { default: createModule } = await import(pathToFileURL(modulePath));
const module = await createModule();
const open = async path => openArchive(await openAsBlob(path), module);
const core = await open(corePath);
const city = await loadChicago(core, companionPath ? await open(companionPath) : null);
const scene = await prepareScene(city, core);
const width = 640, height = 360, fps = 24, frames = fps * 6;
const hashes = new Set();
let minCovered = width * height;
const streamHash = createHash('sha256');
for (let index = 0; index < frames; ++index) {
  const camera = { x: 2, y: 1.8, z: 60 - 140 * index / (frames - 1) };
  const { pixels, covered } = renderTerrain(scene, camera, width, height);
  minCovered = Math.min(minCovered, covered);
  streamHash.update(pixels);
  hashes.add(createHash('sha256').update(pixels).digest('hex'));
  if (!process.stdout.write(pixels)) await once(process.stdout, 'drain');
}
console.error(JSON.stringify({
  kind: 'static Chicago terrain camera test', width, height, fps, frames,
  unique: hashes.size, minCovered, rgbaSha256: streamHash.digest('hex'),
}));
