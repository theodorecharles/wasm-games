import createMM2City from './mm2-city.mjs';
import { openArchive } from './archive.mjs';
import { decodeCity } from './city.mjs';

const identity = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];

function rigidTransform(values) {
  if (!values || values.length !== 12) return false;
  for (let i = 0; i < 9; i += 3) {
    for (let j = 0; j <= i; j += 3) {
      const dot = values[i] * values[j] + values[i + 1] * values[j + 1] + values[i + 2] * values[j + 2];
      if (!(Math.abs(dot - Number(i === j)) < 1e-4)) return false;
    }
  }
  return true;
}

export async function createCityCamera() {
  const module = await createMM2City();
  function project(vertices, { local = identity, parent = identity, projection } = {}) {
    if (!(vertices instanceof Float32Array) || !vertices.length || vertices.length % 3 ||
        vertices.length > 65536 * 3) throw new Error('Expected up to 65536 PSDL vertices');
    if (!rigidTransform(local) || !rigidTransform(parent) || projection?.length !== 16) {
      throw new Error('Expected two rigid transforms and a 4x4 projection matrix');
    }
    const count = vertices.length / 3;
    const address = module._malloc(4 * (40 + count * 7));
    if (!address) throw new Error('Cannot allocate MM2 projection buffer');
    try {
      const start = address / 4, output = start + 40 + vertices.length;
      const heap = module.HEAPF32;
      heap.set(local, start);
      heap.set(parent, start + 12);
      heap.set(projection, start + 24);
      heap.set(vertices, start + 40);
      if (!module._mm2_project(address, count, output * 4)) throw new Error('Invalid camera data');
      return heap.slice(output, output + count * 4);
    } finally {
      module._free(address);
    }
  }
  async function load(blob, path) {
    const core = await openArchive(blob);
    const city = decodeCity(await core.read(path));
    return { city, project: transforms => project(city.vertices, transforms) };
  }
  return { project, load };
}
