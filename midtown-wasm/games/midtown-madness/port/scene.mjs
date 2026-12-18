import { decodeTexture, hardwareTexture } from './texture.mjs';
import { decodeMesh } from './geometry.mjs';
import { decodeFacades, facadeParts, positionMesh } from './facades.mjs';

// StaticTerrainLodTable from mmcity/cellrend.cpp, indexed by quality.
const distanceLimits = [[150, 50], [200, 100], [250, 150], [325, 200]];

export function terrainLevel(distance, quality) {
  const [far, near] = distanceLimits[quality];
  return distance > far ? 'L' : distance > near ? 'M' : 'H';
}

// The two geometry passes have independent LOD chains. A2 is always
// drawn with the first pass, A with the second, as in mmCellRenderer.
export function terrainMeshes(meshes, level) {
  const parts = [meshes.A2, null, meshes.A, null];
  for (const suffix of ['', '2']) {
    const high = meshes['H' + suffix];
    const medium = meshes['M' + suffix] ?? high;
    const low = meshes['L' + suffix] ?? medium;
    parts[suffix ? 3 : 1] = level === 'H' ? high : level === 'M' ? medium : low;
  }
  return parts.filter(Boolean);
}

function bounds(meshes) {
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const { positions } of meshes) {
    for (let i = 0; i < positions.length; ++i) {
      const axis = i % 3;
      min[axis] = Math.min(min[axis], positions[i]);
      max[axis] = Math.max(max[axis], positions[i]);
    }
  }
  const center = min.map((value, i) => (value + max[i]) / 2);
  const radius = Math.hypot(...center.map((value, i) => value - min[i]));
  if (!Number.isFinite(radius)) throw new Error('Empty Chicago mesh');
  return { center, radius };
}

export async function prepareScene(city, core, { skyTexture = 'SKY_NC' } = {}) {
  const cells = [];
  const textures = new Map();
  async function bindTextures(mesh) {
    mesh.maps = [null];
    for (const { name } of mesh.textures.slice(1)) {
      if (!textures.has(name)) {
        const path = hardwareTexture(core, name);
        if (!path) throw new Error('Missing texture ' + name);
        textures.set(name, decodeTexture(await core.read(path)));
      }
      mesh.maps.push(textures.get(name));
    }
    return mesh;
  }
  for (const cell of city.cells.values()) {
    const meshes = {};
    for (const part of cell.meshes) {
      meshes[part.variant] = await bindTextures(await part.load());
    }
    // Use the primary geometry for LOD distance, but include the full
    // height of every variant for conservative frustum rejection.
    const lod = bounds([meshes.H ?? meshes.A2 ?? meshes.H2]);
    cells.push({ id: cell.id, meshes, lod, sphere: bounds(Object.values(meshes)) });
  }
  const terrainTextures = textures.size;
  const facades = [], missing = new Map(), models = new Map();
  if (core.has('CITY/CHICAGO.FCD')) {
    for (const record of decodeFacades(await core.read('CITY/CHICAGO.FCD'))) {
      const meshes = [];
      for (const path of facadeParts(record, core)) {
        if (!models.has(path)) models.set(path, await bindTextures(decodeMesh(await core.read(path))));
        meshes.push(positionMesh(models.get(path), record));
      }
      if (meshes.length) facades.push({ id: record.cell, meshes, sphere: bounds(meshes) });
      else missing.set(record.name, 1 + (missing.get(record.name) ?? 0));
    }
  }
  let sky = null;
  if (skyTexture && core.has('BMS/MMSKY.BMS')) {
    sky = decodeMesh(await core.read('BMS/MMSKY.BMS'));
    if (sky.textures.length !== 2) throw new Error('Unexpected sky material count');
    sky.textures[1].name = skyTexture;
    await bindTextures(sky);
  }
  return { cells, textures, terrainTextures, facades, missing, sky };
}

export function cameraView(camera, width, height) {
  const { x, y, z, yaw = 0, pitch = 0, fov = Math.PI / 3, near = 0.2, far = 1000,
    quality = 3 } = camera;
  if (![x, y, z, yaw, pitch, fov, near, far].every(Number.isFinite) ||
      fov <= 0 || fov >= Math.PI || near <= 0 || far <= near ||
      !Number.isInteger(quality) || !distanceLimits[quality] || !(width > 0 && height > 0)) {
    throw new Error('Invalid camera');
  }
  const sinY = Math.sin(yaw), cosY = Math.cos(yaw);
  const sinP = Math.sin(pitch), cosP = Math.cos(pitch);
  const slopeY = Math.tan(fov / 2), slopeX = slopeY * width / height;
  const scaleX = Math.hypot(1, slopeX), scaleY = Math.hypot(1, slopeY);
  function transform(px, py, pz) {
    const dx = px - x, dy = py - y, dz = pz - z;
    const forward = sinY * dx - cosY * dz;
    return [cosY * dx + sinY * dz, cosP * dy - sinP * forward, cosP * forward + sinP * dy];
  }
  function visible({ center, radius }) {
    const [side, up, depth] = transform(...center);
    return depth + radius >= near && depth - radius <= far &&
      Math.abs(side) <= depth * slopeX + radius * scaleX &&
      Math.abs(up) <= depth * slopeY + radius * scaleY;
  }
  function select(scene) {
    const visibleCells = [];
    for (const cell of scene.cells) {
      if (!visible(cell.sphere)) continue;
      const [cx, cy, cz] = cell.lod.center;
      const distance = Math.hypot(x - cx, y - cy, z - cz) - cell.lod.radius;
      const level = terrainLevel(distance, quality);
      visibleCells.push({ id: cell.id, distance, level, meshes: terrainMeshes(cell.meshes, level) });
    }
    return visibleCells.sort((a, b) => a.distance - b.distance);
  }
  return { transform, visible, select, focal: height / (2 * slopeY), near, far };
}
