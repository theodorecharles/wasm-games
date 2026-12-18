import test from 'node:test';
import assert from 'node:assert/strict';
import {buildMedians} from './medians.mjs';
import {buildSurfaces} from './surfaces.mjs';

function fixture(...profiles) {
  const vertices = new Float32Array([0, 5, 10].flatMap(z =>
    [0, 1, 2, 3, 4, 5].flatMap(x => [x + z / 5, 10 + 3 * z + x, z])));
  const rooms = [null, ...profiles.map(([header, value], i) => ({id: i + 1,
    attributes: new Uint16Array([0x50, 1, 0xc0, 3, header, value, ...Array.from({length: 18}, (_, j) => j)])}))];
  return {vertices, rooms, textures: [null, 'road'], heights: []};
}

test('projected centre strip is separate from contact geometry on sloping and skewed roads', () => {
  const city = fixture([0x90c2, 38]);
  const original = structuredClone(city);
  const {triangles, at, stats} = buildMedians(city);
  assert.deepEqual(city, original);
  assert.deepEqual(triangles.map(({a,b,c}) => [a,b,c]),
    [[2,8,3],[8,9,3],[8,14,9],[14,15,9]]);
  assert.equal(stats.profiles[2], 1);
  assert.equal(stats.spans, 2);
  const face = at(4, 7.5);
  assert.equal(face.row, 1);
  assert.equal(face.offset, 2);
  assert.equal(face.profile, 2);
  assert.equal(face.surface, 'median');
  assert.deepEqual([...face.parameters], [0x90c2, 38]);
  assert.ok(!('y' in face) && !('normal' in face));
  assert.equal(buildSurfaces(city).below(4, 7.5), null);
  assert.equal(at(3, 7.5), null);
  assert.equal(at(5, 7.5), null);
  assert.equal(at(2, 0), triangles[0]);
  assert.equal(at(5, 10), triangles[3]);
  assert.equal(at(Infinity, 0), null);
  assert.equal(at(0, NaN), null);
});

test('room selection on overlaps preserves observed and unrecognised words', () => {
  const {at, stats} = buildMedians(fixture([0x9001, 1280], [0x9643, 256], [0x9002, 256]));
  assert.deepEqual(stats.profiles, {1: 1, 2: 0, 3: 1, unknown: 1});
  assert.equal(at(3, 2.5).profile, 1);
  assert.equal(at(3, 2.5, 2).profile, 3);
  assert.equal(at(3, 2.5, 3).profile, null);
  assert.equal(at(3, 2.5, 4), null);
});

test('repeated and folded rows never introduce extra footprint triangles', () => {
  const city = fixture([0x9002, 38]);
  const words = city.rooms[1].attributes;
  words.set([2, 3], 14);
  assert.equal(buildMedians(city).stats.degenerate, 2);
  words.set([9, 8], 14);
  const folded = buildMedians(city);
  assert.equal(folded.stats.folded, 2);
  assert.equal(folded.triangles.length, 0);
  words[14] = 777;
  assert.throws(() => buildMedians(city), /invalid vertex index/);
});

test('ordinary roads yield no median overlay', () => {
  const city = fixture([0x9001, 1280]);
  city.rooms[1].attributes = new Uint16Array([0x82, 0,1,2,3,6,7,8,9]);
  assert.deepEqual(buildMedians(city).triangles, []);
});
