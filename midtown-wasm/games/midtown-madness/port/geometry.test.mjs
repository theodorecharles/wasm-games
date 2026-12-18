import assert from 'node:assert/strict';
import test from 'node:test';
import { decodeMesh, loadChicago } from './geometry.mjs';
import { decodeTexture, hardwareTexture } from './texture.mjs';

function mesh() {
  // Four positions, one quad, a single untextured material.
  const b = Buffer.alloc(52 + 4 * 12 + 4 * 2 + 1 + 8);
  b.write('3HSM');
  for (let i = 16; i <= 28; i += 4) b.writeUInt32LE(i === 24 ? 1 : 4, i);
  const points = [0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1];
  points.forEach((f, i) => b.writeFloatLE(f, 52 + 4 * i));
  for (let i = 0; i < 4; ++i) {
    b.writeUInt16LE(i, 100 + i * 2);
    b.writeUInt16LE(i, 109 + i * 2);
  }
  return b;
}

test('quad diagonal and triangle sentinel match the native engine', () => {
  const b = mesh();
  const quad = decodeMesh(b);
  assert.deepEqual([...quad.indices], [1, 2, 3, 1, 3, 0]);
  assert.deepEqual([...quad.materials], [0, 0]);
  b.writeUInt16LE(0, 115);
  b.writeUInt16LE(1, 100);
  const triangle = decodeMesh(b);
  assert.deepEqual([...triangle.indices], [0, 1, 2]);
  assert.deepEqual([...triangle.positions.slice(0, 3)], [1, 0, 0]);
});

test('rejects malformed mesh sections and bad references before drawing', () => {
  assert.throws(() => decodeMesh(mesh().slice(0, -1)), /section sizes/);
  const b = mesh();
  b.writeUInt16LE(4, 109);
  assert.throws(() => decodeMesh(b), /adjunct index/);
  b.writeUInt16LE(0, 109);
  b[108] = 1;
  assert.throws(() => decodeMesh(b), /texture index/);
  b.writeUInt16LE(4, 100);
  assert.throws(() => decodeMesh(b), /vertex index/);
  b.writeFloatLE(Infinity, 52);
  b.writeUInt16LE(0, 100);
  assert.throws(() => decodeMesh(b), /vertex coordinate/);
});

function city({ cells = '2\n2\n1,0\n2,0,0,2,9,11', target = 2, edges = 2 } = {}) {
  const p = Buffer.alloc(8 + 12 + 12 * edges);
  p.writeUInt32LE(1, 4);
  p[9] = edges;
  p.writeInt16LE(1, 12);
  p.writeInt16LE(target, 14);
  p.writeFloatLE(3, 16);
  p.writeFloatLE(2, 32);
  return {
    files: [{ name: 'BMS/CHICAGOCITY/CULL01_H.BMS' }],
    has: name => name === 'city/chicago.ptl',
    read(name) {
      if (name === 'city/chicago.cells') return Buffer.from(cells);
      if (name === 'city/chicago.ptl') return p;
      if (name === this.files[0].name) return mesh();
      throw new Error('Unexpected request');
    },
  };
}

test('portal overlay links both cells and meshes load on demand', async () => {
  const source = city({ target: 3 });
  assert.equal((await loadChicago(source)).skipped, 1);
  const graph = await loadChicago(source, city({ edges: 3 }));
  assert.equal(graph.skipped, 0);
  assert.equal(graph.portals.length, 1);
  assert.equal(graph.cells.get(1).portals[0], graph.cells.get(2).portals[0]);
  assert.deepEqual(graph.cells.get(2).tags, [9, 11]);
  assert.deepEqual(graph.portals[0].polygon, [
    [0, 3, 0], [2, 3, 0], [2, 0, 0], [0, 0, 0], [0, 0, 0],
  ]);
  assert.deepEqual(await graph.cells.get(1).meshes[0].load(), decodeMesh(mesh()));
});

test('duplicate cells, missing tags and invalid edge counts are rejected', async () => {
  for (const cells of ['2\n2\n1,0\n1,0', '1\n2\n2,0,0,1']) {
    await assert.rejects(loadChicago(city({ cells })), /cell record/);
  }
  await assert.rejects(loadChicago(city({ edges: 4 })), /edge count/);
});

function dds(alpha) {
  const bytes = Buffer.alloc(138);
  bytes.write('DDS ');
  bytes.writeUInt32LE(124, 4);
  bytes.writeUInt32LE(2, 12);
  bytes.writeUInt32LE(2, 16);
  bytes.writeUInt32LE(4, 20);
  bytes.writeUInt32LE(2, 28);
  const format = alpha ? [32, 0x41, 0, 16, 0xf00, 0xf0, 0xf, 0xf000] :
    [32, 0x40, 0, 16, 0xf800, 0x7e0, 0x1f, 0];
  format.forEach((n, i) => bytes.writeUInt32LE(n, 76 + i * 4));
  bytes.writeUInt16LE(alpha ? 0x81f3 : 0xf81f, 128);
  bytes.writeUInt16LE(0xffff, 136);
  return bytes;
}

test('DDS hardware formats expand color channels and preserve mip levels', () => {
  const texture = decodeTexture(dds(true));
  assert.equal(texture.levels.length, 2);
  assert.deepEqual([...texture.levels[0].rgba.slice(0, 4)], [17, 255, 51, 136]);
  assert.deepEqual([...texture.levels[1].rgba], [255, 255, 255, 255]);
  const opaque = decodeTexture(dds(false));
  assert.deepEqual([...opaque.levels[0].rgba.slice(0, 4)], [255, 0, 255, 255]);
  const archive = new Set(['TEX16O/ROAD.DDS', 'TEX16A/ROAD.DDS']);
  assert.equal(hardwareTexture(archive, 'ROAD'), 'TEX16A/ROAD.DDS');
  assert.equal(hardwareTexture(archive, 'MISSING'), null);
});

test('DDS decoder rejects corrupt mip chains or unsupported formats', () => {
  const bytes = dds(true);
  assert.throws(() => decodeTexture(bytes.slice(0, -1)), /Truncated DDS/);
  bytes.writeUInt32LE(3, 28);
  assert.throws(() => decodeTexture(bytes), /dimensions/);
  bytes.writeUInt32LE(1, 28);
  assert.throws(() => decodeTexture(bytes), /Unexpected DDS/);
  bytes.writeUInt32LE(1, 84);
  assert.throws(() => decodeTexture(bytes), /ARGB4444/);
});
