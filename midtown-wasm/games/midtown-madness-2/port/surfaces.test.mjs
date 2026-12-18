import assert from 'node:assert/strict';
import test from 'node:test';
import {buildSurfaces, instructions} from './surfaces.mjs';

function fixture(points, ...rooms) {
  return {
    vertices: new Float32Array(points.flat()), heights: new Float32Array([0, 4, 6]),
    textures: new Array(260).fill(null),
    rooms: [null, ...rooms.map((words, i) => ({id: i + 1, attributes: new Uint16Array(words)}))],
  };
}
const flat = [[0, 0, 0], [2, 0, 0], [0, 0, 2], [2, 0, 2]];
const rows = columns => [0, 5].flatMap(z => Array.from({length: columns}, (_, x) => [x, z * 0.4, z]));

test('static instances add support to empty rooms without expanding valid PSDL references', () => {
  const city = fixture([...flat, [0, 3, 0], [2, 3, 0], [0, 3, 2]], [0x92, 0, 1, 2, 3], []);
  city.psdlVertexCount = 4;
  const face = {a: 4, b: 5, c: 6, offset: 42, room: 2, surface: 'ground', instance: 'test'};
  city.instanceTriangles = [face];
  const {below} = buildSurfaces(city);
  assert.equal(below(.5, .5).y, 3);
  assert.equal(below(.5, .5).face.instance, 'test');
  assert.equal(below(.5, .5, 2).y, 0);
  assert.equal(below(.5, .5, 4, true).face.room, 1);
  assert.throws(() => buildSurfaces({...city, instanceTriangles: [{...face, a: 7}]}), /instance/);
  city.rooms[1].attributes[1] = 5;
  assert.throws(() => buildSurfaces(city), /vertex index/);
});

test('decoded strips preserve both curbs and yield a slope normal and bounded road height', () => {
  const city = fixture(rows(4), [0x51, 3, 0x82, 0, 1, 2, 3, 4, 5, 6, 7]);
  const {triangles, below} = buildSurfaces(city);
  assert.equal(triangles.length, 6);
  const hit = below(1.5, 2.5, 1, true);
  assert.equal(hit.face.surface, 'road');
  assert.equal(hit.face.texture, 259);
  assert.equal(hit.y, 1);
  assert.ok(Math.abs(hit.normal[2] / hit.normal[1] + 0.4) < 1e-10);
  assert.ok(Math.abs(Math.hypot(...hit.normal) - 1) < 1e-12);
  assert.equal(below(0.5, 3).face.surface, 'sidewalk');
  assert.equal(below(0.5, 3, Infinity, true), null);
  assert.equal(below(1.5, 2.5, 0.99), null);
  assert.equal(below(3, 5).y, 2);
  assert.equal(below(4, 3), null);
  assert.equal(below(NaN, 3), null);
});

test('two road decks share an XZ footprint without snapping the lower segment to the bridge', () => {
  const elevated = flat.map(([x, , z]) => [x, 5, z]);
  const city = fixture([...flat, ...elevated], [0x92, 0, 1, 2, 3], [0xa4, 4, 5, 6, 7]);
  const {below} = buildSurfaces(city);
  assert.equal(below(1, 1).face.room, 2);
  assert.equal(below(1.75, 1.75).y, 5);
  assert.equal(below(1, 1, 4, true).face.room, 1);
  assert.equal(below(1, 1, 0).y, 0);
  assert.equal(below(1, 1, -1), null);
});

test('divided roads preserve both carriageways and do not fill the unknown median', () => {
  const city = fixture(rows(6), [0xc0, 2, 37058, 38, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  const {triangles, below} = buildSurfaces(city);
  assert.equal(triangles.length, 8);
  assert.equal(below(1.5, 3).face.surface, 'road');
  assert.equal(below(3.5, 3).face.surface, 'road');
  assert.equal(below(2.5, 3), null);
});

test('extended fans and trailing texture selectors retain original room offsets', () => {
  const city = fixture(flat, [0x50, 7, 0x30, 2, 0, 1, 3, 2, 0xa9, 0, 1, 2, 0x50, 8], []);
  const commands = [...instructions(city, city.rooms[1])];
  assert.deepEqual(commands.map(c => c.offset), [0, 2, 8, 12]);
  assert.equal(commands.at(-1).trailing, true);
  const {triangles, stats, below} = buildSurfaces(city);
  assert.equal(triangles.length, 3);
  assert.equal(stats.empty, 1);
  assert.equal(stats.trailing, 1);
  assert.equal(below(0.5, 0.5, 0, true).face.surface, 'intersection');
  assert.equal(below(1.75, 1.75).face.surface, 'ground');
  assert.equal(below(1.75, 1.75, 0, true), null);
});

test('non-ground records preserve parameters without inventing ground from wall or roof data', () => {
  const city = fixture(flat, [
    0x1c, 1, 200, 0, 1, 0x3c, 63, 2, 0, 1, 0x4b, 2899, 1408, 1792,
    0x5e, 1, 2, 3, 65535, 0, 1, 0xe2, 2, 0, 1, 2,
  ]);
  const commands = [...instructions(city, city.rooms[1])];
  assert.deepEqual(commands.map(c => c.kind), ['sliver', 'boundary', 'tunnel', 'facade', 'roof']);
  assert.equal(commands[3].parameters[3], 65535);
  assert.equal(buildSurfaces(city).triangles.length, 0);
});

test('vertical and repeated vertices cannot produce an invalid surface normal', () => {
  const city = fixture([[0, 0, 0], [0, 1, 0], [1, 1, 0]], [0x8a, 0, 1, 2, 2]);
  const {below, triangles, stats} = buildSurfaces(city);
  assert.equal(triangles.length, 0);
  assert.equal(stats.degenerate, 2);
  assert.equal(below(0, 0), null);
});

test('remote repeated sidewalk anchors stay in the raw stream without crossing unrelated rooms', () => {
  const city = fixture([[-100, 1, 1], [100, 1, 1], ...flat], [0x0a, 0,0, 2,4, 0x8a, 1,1, 3,5]);
  const room = Object.assign(city.rooms[1], {minX:0,maxX:2,minZ:0,maxZ:2});
  const {triangles, below, stats} = buildSurfaces(city);
  assert.equal(triangles.length, 0);
  assert.equal(below(-10,1), null);
  assert.equal(below(10,1), null);
  assert.equal(stats.remoteSidewalks, 2);
  assert.equal(stats.counts.sidewalk, 2);
  assert.deepEqual([...instructions(city,room)].map(op=>[...op.indices]), [[0,0,2,4],[1,1,3,5]]);
});

test('local and slightly projecting sidewalk tips, ordinary strips and non-marker vertices survive', () => {
  const city = fixture([[0,0,1], [-1,0,1], [2,0,0], [2,0,2], [-50,0,1]],
    [0x0a, 0,0, 2,3, 0x0a, 1,1, 2,3, 0x0a, 4,4, 2,3, 0x92, 1,1, 2,3]);
  const room = Object.assign(city.rooms[1], {minX:0,maxX:2,minZ:0,maxZ:2});
  assert.equal(buildSurfaces(city).triangles.length, 4);
  city.vertices[3] = -20;
  const result = buildSurfaces(city);
  assert.equal(result.stats.remoteSidewalks, 1);
  assert.deepEqual(result.triangles.map(t => t.surface), ['sidewalk','sidewalk','road']);
  room.maxZ = 1;
  assert.equal(buildSurfaces(city).stats.remoteSidewalks, 0);
  delete room.maxZ;
  assert.equal(buildSurfaces(city).triangles.length, 4);
});

test('malformed counts, unknown codes and unbounded index references fail at the offending room', () => {
  for (const words of [[0x180], [0xff], [0x80], [0x80, 65535], [0x81, 0, 1, 2, 3],
    [0x50], [0x51, 4], [0x50, 256], [0xb1, 0, 1, 4], [0xb1, 0, 1],
    [0x31, 0, 1, 2], [0xb1, 0, 1, 2, 0xb1, 0, 1, 2], [0xe2, 3, 0, 1, 2],
    [0xbe, 2, 0, 0, 0], [0xde, 0, 3, 0, 0, 0, 1]]) {
    assert.throws(() => buildSurfaces(fixture(flat, words)), /PSDL room 1/);
  }
});
