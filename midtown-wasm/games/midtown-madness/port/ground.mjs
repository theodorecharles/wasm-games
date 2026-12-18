// Query the high-detail road geometry with Open1560's mmPolygon::MaxY.
// This surface sampler is distinct from loading the physical BND volumes.
export function groundHeight(module, cells, x, z, ceiling, radius = 0.05) {
  if (![x, z, radius, ceiling].every(Number.isFinite) || radius < 0) return null;
  const vertices = [];
  for (const { sphere, meshes } of cells) {
    if (Math.abs(sphere.center[0] - x) > sphere.radius + radius ||
        Math.abs(sphere.center[2] - z) > sphere.radius + radius) continue;
    for (const mesh of [meshes.H, meshes.A2]) {
      if (!mesh) continue;
      for (const index of mesh.indices) {
        const start = index * 3;
        vertices.push(mesh.positions[start], mesh.positions[start + 1], mesh.positions[start + 2]);
      }
    }
  }
  if (!vertices.length) return null;
  const floats = new Float32Array(vertices);
  const ptr = module._malloc(floats.byteLength);
  if (!ptr) throw new Error('Unable to allocate terrain query');
  try {
    module.HEAPU8.set(new Uint8Array(floats.buffer), ptr);
    const value = module._mm1_ground_height(ptr, floats.length / 9, x, z, radius, ceiling);
    return Number.isFinite(value) ? value : null;
  } finally {
    module._free(ptr);
  }
}
