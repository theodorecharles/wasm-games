import test from 'node:test';
import assert from 'node:assert/strict';
import {boundsEntries, decodeBound, createBoundsQuery} from './bounds.mjs';

const encode = text => new TextEncoder().encode(text);
const sample = [
  'version: 1.01', 'verts: 5', 'materials: 1', 'edges: 0', 'polys: 1', '',
  'v -1 1 -1', 'v 1 1 -1', 'v 1 1 1', 'v -1 1 1', 'v 20 0 20',
  'mtl sample {', 'elasticity: 0.1', 'friction: 0.5', 'effect: none', 'sound: 0', '}',
  'quad 0 1 2 3 0'
].join('\r\n');
const panel = decodeBound(encode(sample));
const identity = {worldPoint: (...point) => point};
const plane = y => [[-5, y, -5], [5, y, -5], [0, y, 5]];
function query(...faces) {
  const vertices = faces.flat(2);
  const triangles = faces.map((_, i) => ({room: i + 1, a: i * 3, b: i * 3 + 1, c: i * 3 + 2}));
  return createBoundsQuery({vertices}, {triangles});
}
const near = (a, b) => assert(Math.abs(a - b) < 1e-8, 'expected ' + a + ' to be near ' + b);

test('indexes directly named bounds and parses only complete BND 1.01 records', () => {
  const files = ['Bound\\Car_BOUND.bnd', 'bound/car_body.bnd', 'geometry/car_BOUND.bnd',
    'bound/unopt.bnd', 'bound/car_BOUND.bbnd'].map(name => ({name}));
  assert.deepEqual([...boundsEntries(files)], [['car', files[0].name]]);
  assert.equal(panel.vertices.length, 5);
  assert.deepEqual(panel.materials, [{name: 'sample', elasticity: .1, friction: .5, effect: 'none', sound: '0'}]);
  assert.deepEqual(panel.polygons, [{indices: [0, 1, 2, 3], material: 0}]);
  const tri = sample.replace('quad 0 1 2 3 0', 'tri 2 1 0 0');
  assert.deepEqual(decodeBound(encode(tri)).polygons[0], {indices: [2, 1, 0], material: 0});
});

test('rejects incomplete, oversized, unsupported and non-finite files', () => {
  for (const bad of ['1.02', '']) assert.throws(() => decodeBound(encode(sample.replace('1.01', bad))));
  for (const [a, b] of [['verts: 5', 'verts: 4'], ['verts: 5', 'verts: 9999999'], ['materials: 1', 'materials: 0'],
    ['edges: 0', 'edges: 2'], ['v 1 1 1', 'v 0x3 1 1'], ['elasticity: 0.1', 'elasticity: NaN'],
    ['friction: 0.5', 'friction: 1e500'], ['sample {', 'sample }'], ['}', 'end'], ['sound:', 'effect:']]) {
    assert.throws(() => decodeBound(encode(sample.replace(a, b))), /BND/);
  }
  for (const row of ['tri 0 4 3 2', 'tri 0 4 5 0', 'tri -1 0 1 0', 'quad 0 0 1 2 0', 'tri 0 1 2', '']) {
    assert.throws(() => decodeBound(encode(sample.replace('quad 0 1 2 3 0', row))), /BND/);
  }
  for (const bad of [null, new Uint8Array(2 ** 21 + 1), encode(sample + '\nextra'), encode(sample + '\0')]) {
    assert.throws(() => decodeBound(bad), /BND/);
  }
});

test('uses current frame transform, discards unused vertices from the outline and retains material identity', () => {
  const probe = query(plane(0));
  const first = probe(identity, panel);
  assert.equal(first.footprint.length, 4);
  assert.equal(first.vertices.length, 5);
  assert.deepEqual(first.footprint, panel.vertices.slice(0, 4));
  near(first.clearance, 1);
  assert.equal(first.contacts, 0);
  assert.equal(first.closest.material, panel.materials[0]);
  const second = probe({worldPoint: (x, y, z) => new Float32Array([z, y - 1, -x])}, panel);
  near(second.clearance, 0);
  assert.equal(second.contacts, 1);
  assert.deepEqual(second.vertices[0], [-1, 0, 1]);
  assert.equal(first.vertices[0][1], 1);
  const away = probe({worldPoint: (x, y, z) => [x + 100, y, z]}, panel);
  assert.equal(away.clearance, null);
  assert.equal(away.closest, null);
  assert.equal(away.contacts, 0);
});

test('includes ground peaks entirely inside the footprint and both face windings', () => {
  const ramp = [[-.5, 0, -.25], [.5, 0, -.25], [0, 2, .25]];
  for (const face of [ramp, [...ramp].reverse()]) {
    const hit = query(plane(0), face)(identity, panel);
    near(hit.clearance, -1);
    assert.equal(hit.contacts, 1);
    assert.equal(hit.closest.face.room, 2);
    hit.closest.point.forEach((n, i) => near(n, ramp[2][i]));
  }
});

test('clips sloped faces at vehicle edges and ceiling even when all road vertices are outside', () => {
  const probe = query([[-2, 0, 0], [2, 0, 0], [0, 4, 2]]);
  const hit = probe(identity, panel);
  near(hit.clearance, -1);
  near(hit.closest.point[2], 1);
  assert.equal(hit.contacts, 1);
  const capped = probe(identity, panel, .75);
  near(capped.clearance, .25);
  near(capped.closest.point[1], .75);
  assert.equal(capped.contacts, 0);
});

test('distinguishes stacked decks from a missing surface', () => {
  const probe = query(plane(0), plane(5));
  near(probe(identity, panel).clearance, -4);
  near(probe(identity, panel, 1).clearance, 1);
  assert.equal(probe(identity, panel, -1).clearance, null);
  assert.equal(query()(identity, panel).contacts, 0);
});

test('retains vertical vehicle walls and ignores cavities in the convex display outline', () => {
  const wall = {...panel, vertices: [[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]]};
  const side = query(plane(0))(identity, wall);
  assert.equal(side.contacts, 1);
  near(side.clearance, -1);
  const split = {...panel,
    vertices: [[-2, 0, -1], [-1, 0, 0], [-2, 0, 1], [2, 0, -1], [1, 0, 0], [2, 0, 1]],
    polygons: [{indices: [0, 1, 2], material: 0}, {indices: [3, 4, 5], material: 0}]};
  const gap = query([[-.5, 0, -.25], [.5, 0, -.25], [0, 0, .25]])(identity, split);
  assert.equal(gap.footprint.length, 4);
  assert.equal(gap.clearance, null);
  assert.equal(gap.contacts, 0);
});

test('rejects invalid transform, degenerate terrain and invalid ceiling before a query result', () => {
  const probe = query(plane(0));
  assert.throws(() => probe({worldPoint: () => [1, 2, Infinity]}, panel), /world point/);
  assert.throws(() => probe(identity, panel, NaN), /ceiling/);
  assert.throws(() => query([[0, 0, 0], [1, 0, 1], [2, 0, 2]]), /terrain triangle/);
});
