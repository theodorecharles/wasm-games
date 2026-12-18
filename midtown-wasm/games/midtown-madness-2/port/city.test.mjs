import assert from 'node:assert/strict';
import test from 'node:test';
import { decodeCity, verifyCity } from './city.mjs';
import { sample } from './fixtures.mjs';

test('room IDs, empty texture slots and unaligned attributes survive reading', () => {
  const b = sample();
  const city = decodeCity(b);
  assert.deepEqual(city.textures, [null, null, 'AB']);
  assert.equal(city.rooms[1].attributes[0], 321);
  assert.equal(city.rooms[2].flags, 8);
  assert.deepEqual(verifyCity(b), {
    vertices: 7, textures: 2, rooms: 2, perimeterVertices: 10, interiorLinks: 4,
    attributeWords: 1, unparsedBytes: 4,
  });
});

test('concave room queries include shared edges and corners', () => {
  const city = decodeCity(sample());
  const roomIds = (x, z) => city.roomsAt(x, z).map(r => r.id);
  assert.deepEqual(roomIds(0.5, 1.5), [1]);
  assert.deepEqual(roomIds(1.5, 1.5), [2]);
  assert.deepEqual(roomIds(1, 1.5), [1, 2]);
  assert.deepEqual(roomIds(1, 1), [1, 2]);
  assert.deepEqual(roomIds(0.25, -1), []);
  assert.deepEqual(roomIds(NaN, 0), []);
  assert.equal(city.contains(0, 1, 1), false);
});

test('invalid references, nonfinite data and truncated sections fail cleanly', () => {
  assert.throws(() => decodeCity(sample({ neighbor: 3 })), /adjacent/);
  assert.throws(() => decodeCity(sample({ vertex: 7 })), /vertex/);
  assert.throws(() => decodeCity(sample({ coordinate: NaN })), /coordinate/);
  assert.throws(() => decodeCity(sample({ textureEnd: 65 })), /texture name/);
  const b = sample();
  for (let end = 0; end < b.length - 4; ++end) {
    assert.throws(() => decodeCity(b.subarray(0, end)), /Truncated PSDL/);
  }
});
