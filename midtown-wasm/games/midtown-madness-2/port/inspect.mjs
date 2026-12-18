// Local CLI for archive verification. Report metadata only, without extraction.
import { openAsBlob } from 'node:fs';
import { createHash } from 'node:crypto';
import { openArchive } from './archive.mjs';
import { cityEntries, decodeCity, verifyCity } from './city.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { appendInstanceSurfaces } from './instance.mjs';
import { appendRoofSurfaces } from './roofs.mjs';

function verifySurfaces(city) {
  const {vertices} = city;
  const {triangles, stats, below} = buildSurfaces(city);
  const surfaces = {};
  let lowerLevels = 0;
  for (const {a, b, c, surface} of triangles) {
    surfaces[surface] = (surfaces[surface] || 0) + 1;
    const center = axis => (vertices[3 * a + axis] + vertices[3 * b + axis] + vertices[3 * c + axis]) / 3;
    const x = center(0), y = center(1), z = center(2);
    const roadsOnly = !['ground', 'sidewalk', 'roof'].includes(surface);
    const hit = below(x, z, y + 1e-6, roadsOnly);
    if (!hit || Math.abs(hit.y - y) > 1e-5 || !(hit.normal[1] > 0)) throw new Error('Missed surface center');
    if (below(x, z, Infinity, roadsOnly).y - y > 1) ++lowerLevels;
  }
  return {...stats, rooms: city.rooms.length - 1, surfaces, checkedCenters: triangles.length, lowerLevels,
    instances: city.instanceStats, roofs: city.roofStats};
}

const [, , path, selected] = process.argv;
if (!path) {
  console.error('Usage: node inspect.mjs owner-archive.ar [entry/path | --verify-all | --verify-cities | --verify-surfaces]');
  process.exitCode = 2;
} else {
  try {
    const blob = await openAsBlob(path);
    const { format, files, read } = await openArchive(blob);
    const report = { format, archiveBytes: blob.size, files: files.length, preview: files.slice(0, 10) };
    if (selected === '--verify-all') {
      const hash = createHash('sha256');
      let expandedBytes = 0;
      let compressedFiles = 0;
      for (const entry of files) {
        const bytes = await read(entry.name);
        hash.update(bytes);
        expandedBytes += bytes.length;
        if (entry.stored !== entry.size) ++compressedFiles;
      }
      report.verified = { files: files.length, compressedFiles, expandedBytes,
        concatenatedSha256: hash.digest('hex') };
    } else if (selected === '--verify-cities' || selected === '--verify-surfaces') {
      report.cities = {};
      for (const name of cityEntries(files)) {
        const bytes = await read(name);
        const key = name.split('/').at(-1).replace(/\.psdl$/i, '');
        report.cities[name] = selected === '--verify-surfaces'
          ? verifySurfaces(appendRoofSurfaces(await appendInstanceSurfaces({files, read}, key, decodeCity(bytes))))
          : verifyCity(bytes);
      }
      if (!Object.keys(report.cities).length) throw new Error('No city PSDL files found');
    } else if (selected) {
      const bytes = await read(selected);
      report.read = {
        name: selected, bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex'),
      };
    }
    console.log(JSON.stringify(report, null, 2));
  } catch (error) {
    console.error('Unable to verify archive:', error.message);
    process.exitCode = 1;
  }
}
