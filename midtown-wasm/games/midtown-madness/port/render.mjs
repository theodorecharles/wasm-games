import { cameraView } from './scene.mjs';

// Portable unlit static terrain pass. The CPU path can run in Node and
// in a browser without requesting GPU services. Draw the sky dome last,
// with depth fixed behind everything else.
function clipDepth(polygon, depth, sign) {
  const result = [];
  let previous = polygon.at(-1);
  let inside = sign * (previous[2] - depth) >= 0;
  for (const vertex of polygon) {
    const nextInside = sign * (vertex[2] - depth) >= 0;
    if (inside !== nextInside) {
      const t = (depth - previous[2]) / (vertex[2] - previous[2]);
      result.push(previous.map((n, index) => n + (vertex[index] - n) * t));
    }
    if (nextInside) result.push(vertex);
    previous = vertex;
    inside = nextInside;
  }
  return result;
}

function mipLevel(texture, a, b, c, area) {
  const du = (b[3] - a[3]) * (c[4] - a[4]) - (b[4] - a[4]) * (c[3] - a[3]);
  const density = Math.abs(du * texture.width * texture.height / area);
  const index = Math.max(0, Math.round(0.5 * Math.log2(density)));
  return texture.levels[Math.min(index, texture.levels.length - 1)];
}

export function renderTerrain(scene, camera, width, height) {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width * height > 4096 * 4096) {
    throw new Error('Invalid frame dimensions');
  }
  const view = cameraView(camera, width, height);
  const cells = view.select(scene);
  const facades = (scene.facades ?? []).filter(facade => view.visible(facade.sphere));
  const pixels = new Uint8ClampedArray(width * height * 4);
  const depth = new Float32Array(width * height);
  let covered = 0, triangles = 0, skyPixels = 0;

  function project(vertex) {
    const scale = view.focal / vertex[2];
    return [width / 2 + vertex[0] * scale, height / 2 - vertex[1] * scale,
      1 / vertex[2], vertex[3], vertex[4]];
  }
  function draw(a, b, c, texture, sky) {
    const minX = Math.max(0, Math.ceil(Math.min(a[0], b[0], c[0]) - 0.5));
    const minY = Math.max(0, Math.ceil(Math.min(a[1], b[1], c[1]) - 0.5));
    const maxX = Math.min(width - 1, Math.floor(Math.max(a[0], b[0], c[0]) - 0.5));
    const maxY = Math.min(height - 1, Math.floor(Math.max(a[1], b[1], c[1]) - 0.5));
    if (minX > maxX || minY > maxY) return;
    const bx = b[0] - a[0], by = b[1] - a[1], cx = c[0] - a[0], cy = c[1] - a[1];
    const area = bx * cy - by * cx;
    if (Math.abs(area) < 1e-8) return;
    const map = texture && mipLevel(texture, a, b, c, area);
    ++triangles;
    for (let y = minY; y <= maxY; ++y) {
      const dy = y + 0.5 - a[1];
      for (let x = minX; x <= maxX; ++x) {
        const dx = x + 0.5 - a[0];
        const w1 = (dx * cy - dy * cx) / area;
        const w2 = (dy * bx - dx * by) / area;
        const w0 = 1 - w1 - w2;
        if (w0 < -1e-8 || w1 < -1e-8 || w2 < -1e-8) continue;
        const left = w0 * a[2], middle = w1 * b[2], right = w2 * c[2];
        const invZ = left + middle + right;
        const index = y * width + x;
        if (sky ? depth[index] !== 0 : invZ <= depth[index]) continue;
        const offset = index * 4;
        if (map) {
          const u = (left * a[3] + middle * b[3] + right * c[3]) / invZ;
          const v = (left * a[4] + middle * b[4] + right * c[4]) / invZ;
          const tx = Math.floor((u - Math.floor(u)) * map.width) % map.width;
          const ty = Math.floor((v - Math.floor(v)) * map.height) % map.height;
          const color = 4 * (ty * map.width + tx);
          if (map.rgba[color + 3] < 128) continue;
          pixels[offset] = map.rgba[color];
          pixels[offset + 1] = map.rgba[color + 1];
          pixels[offset + 2] = map.rgba[color + 2];
        } else {
          pixels[offset] = pixels[offset + 1] = pixels[offset + 2] = 255;
        }
        if (!depth[index]) ++covered;
        if (sky) ++skyPixels;
        pixels[offset + 3] = 255;
        depth[index] = invZ;
      }
    }
  }

  const groups = cells.concat(facades);
  if (scene.sky) groups.push({ meshes: [scene.sky] });
  for (const cell of groups) {
    for (const mesh of cell.meshes) {
      const sky = mesh === scene.sky;
      const vertices = [];
      for (let i = 0; i < mesh.positions.length; i += 3) {
        let x = mesh.positions[i], y = mesh.positions[i + 1], z = mesh.positions[i + 2];
        if (sky) {
          const scale = view.far * 0.005;
          x = camera.x + scale * x;
          y = camera.y + scale * (y - camera.y * 0.015);
          z = camera.z + scale * z;
        }
        const v = view.transform(x, y, z);
        const uv = vertices.length * 2;
        v.push(mesh.uv?.[uv] ?? 0, mesh.uv?.[uv + 1] ?? 0);
        vertices.push(v);
      }
      for (let i = 0; i < mesh.indices.length; i += 3) {
        const a = vertices[mesh.indices[i]], b = vertices[mesh.indices[i + 1]], c = vertices[mesh.indices[i + 2]];
        const min = Math.min(a[2], b[2], c[2]), max = Math.max(a[2], b[2], c[2]);
        if (max < view.near || min > view.far) continue;
        let polygon = [a, b, c];
        if (min < view.near) polygon = clipDepth(polygon, view.near, 1);
        if (max > view.far) polygon = clipDepth(polygon, view.far, -1);
        const projected = polygon.map(project);
        const map = mesh.maps[mesh.materials[i / 3]];
        for (let j = 2; j < projected.length; ++j) {
          draw(projected[0], projected[j - 1], projected[j], map, sky);
        }
      }
    }
  }
  return { width, height, pixels, covered, skyPixels, triangles, cells: cells.length, facades: facades.length };
}
