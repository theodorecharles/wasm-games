import test from 'node:test';
import assert from 'node:assert/strict';
import {appendRoofSurfaces} from './roofs.mjs';

function fixture(points, ...rings) {
  const vertices = Float32Array.from(points.flat());
  return {vertices, heights: Float32Array.of(13, 20), textures: [null, 'roof'],
    rooms: [null, ...rings.map(([height, ...indices], id) =>
      ({id: id + 1, attributes: Uint16Array.of(0x50, 1, 0xe0, indices.length - 1, height, ...indices)}))]};
}
const square = [[0, 1, 0], [0, 5, 2], [2, 3, 2], [2, 0, 0]];
const inside = (city, x, z) => city.roofTriangles.some(({a, b, c, area}) => {
  const v = city.vertices;
  const side = (p, q) => (v[q*3]-v[p*3]) * (z-v[p*3+2]) - (v[q*3+2]-v[p*3+2]) * (x-v[p*3]);
  return [side(a,b),side(b,c),side(c,a)].every(n => n * area >= 0);
});

test('height index is absolute and source indices, existing layers and texture slots survive', () => {
  const original = fixture(square, [0,0,1,2,3], [1,0,1,2,3]);
  original.instanceTriangles = [{room: 3}];
  const snapshot = structuredClone(original);
  const city = appendRoofSurfaces(original);
  assert.deepEqual(original, snapshot);
  assert.equal(city.instanceTriangles, original.instanceTriangles);
  assert.equal(appendRoofSurfaces(city), city);
  assert.deepEqual(city.vertices.subarray(0, original.vertices.length), original.vertices);
  assert.equal(city.roofTriangles.length, 4);
  assert.equal(city.roofStats.addedVertices, 8);
  for (const f of city.roofTriangles) {
    assert.equal(f.heightIndex, f.room - 1);
    assert.equal(f.surface, 'roof');
    assert.equal(f.texture, 1);
    assert.equal(f.offset, 2);
    for (const [i, index] of [f.a, f.b, f.c].entries()) {
      const [x,,z] = square[f.sourceIndices[i]];
      assert.deepEqual([...city.vertices.subarray(index * 3, index * 3 + 3)], [x, city.heights[f.heightIndex], z]);
    }
  }
});

test('concave roofs keep the notch empty in either winding and preserve area', () => {
  const points = [[0,0,0],[3,0,0],[3,0,1],[1,0,1],[1,0,3],[0,0,3]];
  for (const order of [[0,1,2,3,4,5], [5,4,3,2,1,0]]) {
    const city = appendRoofSurfaces(fixture(points, [0, ...order]));
    assert.equal(city.roofTriangles.length, 4);
    assert.equal(city.roofTriangles.reduce((sum, f) => sum + Math.abs(f.area) / 2, 0), 5);
    assert(inside(city, 0.5, 2.5));
    assert(inside(city, 2.5, 0.5));
    assert(!inside(city, 2, 2));
  }
});

test('duplicate closure, adjacent repeats and shared source indices reuse vertices', () => {
  const city = appendRoofSurfaces(fixture(square, [0,0,1,1,2,3,0], [0,0,1,2]));
  assert.equal(city.roofTriangles.length, 3);
  assert.equal(city.roofStats.addedVertices, 4);
});

test('ambiguous, inverted or collinear outlines leave neither orphan vertices nor partial faces', () => {
  const bad = fixture([...square, [4,0,0], [0,14,1]],
    [0,0,2,1,3], [0,0,1,2,1,3], [0,0,3,4], [0,0,5,3]);
  const city = appendRoofSurfaces(bad);
  assert.equal(city.roofStats.ambiguous, 3);
  assert.equal(city.roofStats.belowBase, 1);
  assert.equal(city.roofTriangles.length, 0);
  assert.deepEqual(city.vertices, bad.vertices);
  assert.throws(() => appendRoofSurfaces(fixture(square, [2,0,1,2])), /height/);
  assert.throws(() => appendRoofSurfaces(fixture(square, [1,0,1,99])), /vertex/);
});
