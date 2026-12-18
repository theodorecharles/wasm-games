// Read-only offline verification. Emit aggregate counts only.
import {strict as assert} from 'node:assert';
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {vehicleMaterials} from './materials.mjs';
import {decodeVehicleMesh, vehicleMeshEntries} from './vehiclemesh.mjs';
import {decodeTexture} from './texture.mjs';

const dir = process.argv[2] || process.env.HOME + '/wasm-game-data/midtown/midtown-madness-2';
const archive = name => openAsBlob(dir + '/' + name + '.AR').then(openArchive);
const core = await archive('MM2CORE'), source = await archive('MM2TEX');
const matches = vehicleMeshEntries(core.files);
assert.equal(matches.size, 22);
const requested = new Set();
let parts = 0, nulls = 0, references = 0;
for (const path of matches.values()) {
  const pkg = await core.read(path);
  const styles = vehicleMaterials(pkg);
  const partsToCheck = decodeVehicleMesh(pkg).parts.filter(name => /^(BODY|WHL[0-5])_H$/.test(name));
  for (const part of partsToCheck) {
    const mesh = decodeVehicleMesh(pkg, part);
    ++parts;
    for (const group of mesh.groups) {
      for (const style of styles) {
        const stem = style[group.material];
        if (stem === null) ++nulls;
        else {
          requested.add('texture/' + stem.toLowerCase() + '.tex');
          ++references;
        }
      }
    }
  }
}

const all = {}, matched = {}, colors = new Map();
const names = new Set(source.files.map(f => f.name.toLowerCase()));
let paired = 0;
for (const file of source.files.filter(f => /\.tex$/i.test(f.name))) {
  const bytes = await source.read(file.name);
  const path = file.name.toLowerCase();
  const {rgba, width, height} = decodeTexture(bytes);
  const format = bytes[4];
  assert.equal(width, bytes[0] + 256 * bytes[1]);
  assert.equal(height, bytes[2] + 256 * bytes[3]);
  assert.equal(rgba.length, width * height * 4);
  assert.equal(bytes.byteLength, file.size);
  all[format] = (all[format] || 0) + 1;
  if (requested.delete(path)) matched[format] = (matched[format] || 0) + 1;
  if (format === 1)
    for (let i = 17; i < 1038; i += 4) assert.equal(bytes[i], 255);
  if (format === 14 && path.endsWith('_ni.tex')) {
    const base = path.replace(/_ni\.tex$/, '.tex');
    if (!names.has(base)) continue;
    const pair = await source.read(base);
    if (![1,18].includes(pair[4])) continue;
    const other = decodeTexture(pair);
    assert.equal(other.width, width);
    assert.equal(other.height, height);
    let same = 0, swapped = 0;
    for (let i = 0; i < rgba.length; i += 4) {
      const a = rgba[i] - rgba[i + 2], b = other.rgba[i] - other.rgba[i + 2];
      same += Math.abs(a - b);
      swapped += Math.abs(a + b);
    }
    assert(same < swapped);
    ++paired;
  }
  if (/\/(?:vpf350red_sd(?:_dmg)?|vpcaddieblue_bk(?:_dmg)?|gw_vic_garage_blue_f)\.tex$/.test(path)) {
    let bias = 0;
    for (let i = 0; i < rgba.length; i += 4) bias += rgba[i] - rgba[i + 2];
    assert(path.includes('red') ? bias > 0 : bias < 0);
    colors.set(path, format);
  }
}
console.log({models: matches.size, parts, references, nulls, all, matched,
  missing: requested.size, colorChecks: colors.size, paired});
assert.equal(paired, 10);
assert.equal(requested.size, 0);
assert.equal(colors.size, 5);
assert.equal(Object.values(matched).reduce((a,b) => a+b,0), 690);
assert.deepEqual(all, {1:2931, 14:139, 17:300, 18:295});
