import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { openAsBlob } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { decodeMesh, loadChicago } from './geometry.mjs';
import { decodeTexture, hardwareTexture } from './texture.mjs';
import { prepareScene } from './scene.mjs';
import { renderTerrain } from './render.mjs';

const [, , modulePath, corePath, companionPath] = process.argv;
assert(modulePath && corePath, 'Provide the built probe module, CORE.AR, and optionally 1560.ar');
const { default: createModule } = await import(pathToFileURL(modulePath));
const module = await createModule();
const open = async path => openArchive(await openAsBlob(path), module);
const core = await open(corePath);
const original = await loadChicago(core);
const city = companionPath ? await loadChicago(core, await open(companionPath)) : original;
const cells = [...city.cells.values()];
assert(cells.length && city.portals.length);
assert.equal(cells.reduce((total, cell) => total + cell.portals.length, 0), city.portals.length * 2);
const cityMeshes = new Map();
for (const cell of cells) {
  for (const part of cell.meshes) cityMeshes.set(part.name, part);
}
assert(cityMeshes.size > 0);
let meshes = 0, vertices = 0, triangles = 0;
const materials = new Set(), cityMaterials = new Set();
for (const { name } of core.files) {
  if (!name.endsWith('.BMS')) continue;
  const part = cityMeshes.get(name);
  const mesh = part ? await part.load() : decodeMesh(await core.read(name));
  assert.equal(mesh.indices.length, mesh.materials.length * 3);
  for (const texture of mesh.textures.slice(1)) {
    materials.add(texture.name);
    if (part) cityMaterials.add(texture.name);
  }
  ++meshes;
  vertices += mesh.positions.length / 3;
  triangles += mesh.materials.length;
}
assert(meshes >= cityMeshes.size && vertices > 0 && triangles > 0);
for (const name of materials) assert.ok(hardwareTexture(core, name), 'Missing DDS texture ' + name);
let alpha = 0, opaque = 0, mipmaps = 0;
for (const { name } of core.files) {
  if (!/^TEX16[AO]?\/.*\.DDS$/i.test(name)) continue;
  const texture = decodeTexture(await core.read(name));
  if (texture.alpha) ++alpha;
  else ++opaque;
  mipmaps += texture.levels.length;
}
const scene = await prepareScene(city, core);
assert.equal(scene.terrainTextures, cityMaterials.size);
const frames = [];
for (const camera of [
  { x: 0, y: 2, z: 0 },
  { x: 0, y: 200, z: 0, pitch: -1.5 },
  { x: 365, y: 20, z: -700, pitch: -0.2 },
  { x: -760, y: 2, z: -20, yaw: 1.57 },
]) {
  const { pixels, ...report } = renderTerrain(scene, camera, 640, 360);
  assert(report.covered > report.width * report.height / 4, 'Expected textured Chicago terrain');
  assert(report.triangles > 0 && report.cells > 0 && report.cells < cells.length);
  frames.push({ camera, ...report, sha256: createHash('sha256').update(pixels).digest('hex') });
}
assert.equal(new Set(frames.map(frame => frame.sha256)).size, frames.length);
console.log(JSON.stringify({
  cells: cells.length, cellsWithoutMeshes: cells.filter(c => !c.meshes.length).length,
  cityMeshes: cityMeshes.size, meshes, vertices, triangles,
  cityMaterials: cityMaterials.size, materials: materials.size, alpha, opaque, mipmaps,
  discPortals: original.portals.length, discSkipped: original.skipped,
  portals: city.portals.length, skipped: city.skipped,
  frames,
  facades: scene.facades.length, missingFacades: Object.fromEntries(scene.missing),
  sceneTextures: scene.textures.size,
}));
