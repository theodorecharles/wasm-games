// Optional offline validation. Report aggregate counts only.
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {vehicleMeshEntries, decodeVehicleMesh} from './vehiclemesh.mjs';

const core = await openArchive(await openAsBlob(process.argv[2]));
const matches = vehicleMeshEntries(core.files);
if (!matches.size) throw new Error('No matched vehicle packages');
const counts = {packages: matches.size, bytes: 0, parts: 0, groups: 0, vertices: 0, triangles: 0,
  bodyVertices: 0, bodyTriangles: 0, withoutUVs: 0, positive: 0, negative: 0, nearZero: 0};
for (const path of matches.values()) {
  const bytes = await core.read(path);
  counts.bytes += bytes.length;
  const body = decodeVehicleMesh(bytes);
  counts.bodyVertices += body.positions.length / 3;
  counts.bodyTriangles += body.indices.length / 3;
  for (const part of body.parts) {
    const mesh = part === body.part ? body : decodeVehicleMesh(bytes, part);
    const {positions: p, normals: n, indices} = mesh;
    counts.parts++;
    counts.groups += mesh.groups.length;
    counts.vertices += p.length / 3;
    counts.triangles += indices.length / 3;
    if (!mesh.uvs) counts.withoutUVs++;
    // Check whether triangle winding agrees with the sum of the three normals.
    for (let i = 0; i < indices.length; i += 3) {
      const a = indices[i] * 3, b = indices[i + 1] * 3, c = indices[i + 2] * 3;
      let dot = 0;
      for (let j = 0; j < 3; j++) {
        const u = (j + 1) % 3, v = (j + 2) % 3;
        const cross = (p[b + u] - p[a + u]) * (p[c + v] - p[a + v])
          - (p[b + v] - p[a + v]) * (p[c + u] - p[a + u]);
        dot += (n[a + j] + n[b + j] + n[c + j]) * cross;
      }
      if (Math.abs(dot) < 1e-10) counts.nearZero++;
      else if (dot < 0) counts.negative++;
      else counts.positive++;
    }
  }
}
console.log(JSON.stringify(counts));
