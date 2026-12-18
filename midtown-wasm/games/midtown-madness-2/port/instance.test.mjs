import assert from 'node:assert/strict';
import test from 'node:test';
import { openArchive } from './archive.mjs';
import { decodeCity } from './city.mjs';
import { sample, bundleDave } from './fixtures.mjs';
import { appendInstanceSurfaces, decodeInstances, joinInstanceEdges } from './instance.mjs';
import { buildSurfaces } from './surfaces.mjs';

const city = () => decodeCity(sample({attributes: []}));
const placement = [1, 0, 1];
const square = [[0,0,0], [0,0,1], [1,0,1], [1,0,0]];
const file = 'city/example.inst', mtx = 'geometry/deck_(null).mtx', bnd = 'bound/Deck_BOUND.bnd';

function joinFixture(points, corners, perimeter=[0,1,2,3]) {
  const vertices=Float32Array.from(points.flat());
  const faces=corners.map(([a,b,c,material=0],offset)=>{
    const [p,,q]=points[a], [u,,v]=points[b], [x,,z]=points[c];
    return {a,b,c,material,area:(u-p)*(z-q)-(v-q)*(x-p),room:1,offset,surface:'ground'};
  });
  const before=vertices.slice();
  const joined=joinInstanceEdges(vertices,faces,perimeter);
  return {before,vertices,original:faces,...joined};
}

test('only full perimeter matches can register a shorter collinear boundary and keep its elevation', () => {
  const points=[[0,0,0],[10,2,0],[10,0,-5],[0,0,-5],
    [0,0,-5.00005],[0,0,-.00005],[4,.80002,-.00002]];
  const check=()=>joinFixture(points,[[4,5,6]]);
  const joined=check();
  assert.equal(joined.matched,3);
  assert.deepEqual(joined.vertices.slice(0,12),joined.before.slice(0,12));
  assert.deepEqual([...joined.vertices.slice(12)],[0,0,-5,0,0,0,4,Math.fround(.80002),0]);
  assert.equal(joined.faces[0].area,-20);
  points[6][1]=.802;
  assert.equal(check().matched,2);
  points[5][1]=.002;
  assert.equal(check().matched,0);
});

test('ambiguity and almost-collapsed geometry leave original placements intact', () => {
  const points=[[0,0,0],[10,2,0],[10,0,-5],[0,0,-5],
    [0,0,-5.00005],[0,0,-.00005],[4,.8,-.00002]];
  assert.equal(joinFixture(points,[[4,5,6]],[0,3,0,1,2,3]).matched,0);
  points[4][0]=-.00002;
  points[5][0]=-.00002;
  points[6]=[0,0,-1];
  const output=joinFixture(points,[[4,5,6]]);
  assert.equal(output.matched,0);
  assert.deepEqual(output.vertices,output.before);
});

function crossing({shared=true,gap=.00005,y=0,material=0}={}) {
  const points=[[0,0,0],[10,0,0],[0,0,-4],[7,y,gap],[3,y,gap],[5,y,3]];
  const out=joinFixture(points,[[0,1,2],[3,shared?0:4,5,material]],[]);
  const perimeter=[6,7,8];
  points.push([20,0,20],[20,0,30],[30,0,30]);
  assert.equal(out.splits,0);
  return joinFixture(points,[[0,1,2],[3,shared?0:4,5,material]],perimeter);
}

test('flat shared and interior T-junctions use existing short-edge vertices without moving them', () => {
  for (const shared of [true,false]) {
    const out=crossing({shared});
    assert.equal(out.splits,1);
    assert.deepEqual(out.vertices,out.before);
    assert.equal(out.faces.length,shared?3:4);
    assert(out.faces.every(face=>face.area<0));
    const probe=instanceTriangles=>buildSurfaces({vertices:out.vertices,instanceTriangles,
      rooms:[null,{id:1,attributes:new Uint16Array()}]}).below(5,.00001);
    assert.equal(probe(out.original),null);
    assert.equal(probe(out.faces).y,0);
  }
});

test('dissimilar surfaces, overlaps and real gaps are never joined', () => {
  for (const options of [{y:.001},{gap:.001},{gap:-.00005},{material:2}]) {
    const out=crossing(options);
    assert.equal(out.splits,0);
    assert.deepEqual(out.faces,out.original);
    assert.deepEqual(out.vertices,out.before);
  }
});

function record({name = 'Deck', room = 2, flags = 256, values = [1, 0, ...placement]} = {}) {
  const data = Buffer.alloc(6 + name.length + values.length * 4);
  data.writeUInt16LE(room, 0);
  data.writeUInt16LE(flags, 2);
  data[4] = name.length + 1 + (values.length === 5 ? 128 : 0);
  data.write(name, 5);
  values.forEach((value, i) => data.writeFloatLE(value, 6 + name.length + 4 * i));
  return data;
}

function origin(xyz = placement) {
  const data = Buffer.alloc(48);
  xyz.forEach((n, i) => data.writeFloatLE(n, 36 + 4 * i));
  return data;
}

function shape(points = square, polys = ['quad 0 1 2 3']) {
  return Buffer.from(['version: 1.01', 'verts: ' + points.length, 'materials: 1', 'edges: 0',
    'polys: ' + polys.length, ...points.map(p => 'v ' + p.join(' ')), 'mtl test {',
    'elasticity: 0', 'friction: 1', 'effect: none', 'sound: 0', '}',
    ...polys.map(row => row + ' 0')].join('\n'));
}

const base = {[file]: record(), [mtx]: origin(), [bnd]: shape()};
async function load(data, original = city()) {
  return appendInstanceSurfaces(await openArchive(bundleDave(data)), 'Example', original);
}

test('mixed compact and full transforms decode in order with unaligned offsets', () => {
  const full = record({room: 1, flags: 0, values: Array(12).fill(1)});
  const padded = Buffer.concat([Buffer.alloc(3), full, record()]);
  const entries = decodeInstances(padded.subarray(3));
  assert.deepEqual(entries, [
    {room: 1, flags: 0, name: 'Deck', compact: false, values: Array(12).fill(1)},
    {room: 2, flags: 256, name: 'Deck', compact: true, values: [1, 0, 1, 0, 1]}
  ]);
  assert.deepEqual(decodeInstances(new Uint8Array()), []);
});

test('translated faces preserve the original city, room predicates and camera bounds', async () => {
  const original = city();
  const merged = await load(base, original);
  assert.equal(original.vertices.length, 21);
  assert.equal(merged.psdlVertexCount, 7);
  assert.deepEqual(merged.vertices.slice(0, 21), original.vertices);
  assert.deepEqual([...merged.vertices.slice(21)], [1,0,1, 1,0,2, 2,0,2, 2,0,1]);
  assert.equal(merged.bounds, original.bounds);
  assert.equal(merged.rooms, original.rooms);
  assert.deepEqual(merged.roomsAt(1.3, 1.8), [original.rooms[2]]);
  assert.equal(merged.instanceTriangles.length, 2);
  assert.equal(merged.instanceStats.placed, 1);
  const surfaces = buildSurfaces(merged);
  for (const [x, z] of [[1.2,1.8], [1.7,1.3], [1.5,1.5]]) {
    const {y, face} = surfaces.below(x, z);
    assert.equal(y, 0);
    assert.equal(face.room, 2);
    assert.equal(face.area, -1);
    assert.equal(face.instance, 'Deck');
    assert.equal(face.surface, 'ground');
    assert.equal(surfaces.below(x, z, -1), null);
  }
  assert.equal(surfaces.below(0.9, 1.3), null);
  assert.equal(buildSurfaces(original).below(1.5, 1.5), null);
  assert.equal(await appendInstanceSurfaces({}, 'example', merged), merged);
});

test('sloped planes and triangles retain the signed area of final Float32 vertices', async () => {
  const slope = square.map(([x, , z]) => [x, x + z, z]);
  const ramp = await load({...base, [bnd]: shape(slope)});
  assert.equal(buildSurfaces(ramp).below(1.5, 1.25).y, 0.75);
  const shifted = [512.00012, -0.8, 789.001];
  const tri = await load({[file]: record({values: [1,0,...shifted]}), [mtx]: origin(shifted),
    [bnd]: shape([[0,0,0], [0,0,1.1001], [0.9007,0,0]], ['tri 0 1 2'])});
  const [face] = tri.instanceTriangles;
  assert.equal(face.area, buildSurfaces(tri).triangles[0].area);
  assert.notEqual(face.area, -1.1001 * 0.9007);
});

test('only convex, upward faces with unambiguous heights can support a wheel', async () => {
  const points = [...square, [0,1,0], [1,2,1]];
  const mesh = shape(points, ['quad 0 1 2 3', 'quad 0 1 5 3', 'quad 0 2 3 1',
    'tri 0 3 2', 'tri 0 4 1']);
  const merged = await load({...base, [bnd]: mesh});
  assert.equal(merged.instanceStats.skippedPolygons, 4);
  assert.deepEqual(merged.instanceTriangles.map(f => f.offset), [0, 0]);
});

test('world-space bounds without MTX need two distinct matching perimeter positions', async () => {
  const named = {[file]: record({values: [1,0,0,0,0]})};
  const absolute = square.map(([x, y, z]) => [x + 1, y, z + 1]);
  assert.equal((await load({...named, [bnd]: shape(absolute)})).instanceTriangles.length, 2);
  assert.equal((await load({...named, [bnd]: shape()})).instanceStats.unconfirmed, 1);
  assert.equal((await load({[file]: record(), [bnd]: shape()})).instanceStats.unconfirmed, 1);
});

function populated() {
  const ground = city();
  ground.rooms[2].attributes = Uint16Array.from([178, 3, 4, 6, 2]);
  return ground;
}

test('a rotated landmark adds only authored ramp faces to a populated room', async () => {
  // A quarter-turn maps the four base corners to the existing fan. The
  // second quad extends west one unit and gains one unit in elevation.
  const ramp = shape([...square, [0,1,2], [1,1,2]], ['quad 0 1 2 3', 'quad 1 4 5 2']);
  const original = populated();
  const data = {[file]: record({values: [0,1,2,0,1]}), [bnd]: ramp};
  const merged = await load(data, original);
  assert.equal(merged.instanceStats.rotated, 1);
  assert.equal(merged.instanceStats.rotatedTriangles, 4);
  assert.equal(buildSurfaces(original).below(0.5, 1.5), null);
  const hit = buildSurfaces(merged).below(0.5, 1.5);
  assert.equal(hit.face.rotationAnchors, 4);
  assert.equal(hit.face.offset, 1);
  assert.equal(hit.y, 0.5);
  assert.equal(hit.face.room, 2);
  assert.deepEqual([...merged.vertices.slice(21, 27)], [2,0,1, 1,0,1]);
});

test('rejects wrong signs, scaling, stacked, symmetric and collinear anchor evidence', async () => {
  const centered = square.map(([u, y, v]) => [u - 0.5, y, v - 0.5]);
  const row = populated();
  row.rooms[2].attributes = Uint16Array.from([177, 3, 4, 6]);
  row.vertices.set([1,0,3], 18);
  for (const [values, points = square, original = populated()] of [
    [[0,-1,2,0,1]],
    [[0,2,2,0,1], square.map(([u, y, v]) => [u / 2, y, v / 2])],
    [[0,1,2,1,1]],
    [[0,1,1.5,0,1.5], centered],
    [[0,1,2,0,1], [[0,0,0], [0,0,1], [1,0,1], [2,0,1]], row]
  ]) {
    const merged = await load({[file]: record({values}), [bnd]: shape(points)}, original);
    assert.equal(merged.instanceStats.rotationRejected, 1);
    assert.deepEqual(merged.vertices, original.vertices);
    assert.deepEqual(merged.instanceTriangles, []);
  }
});

test('missing, mismatched, ambiguous or rotated placements never create ground', async () => {
  const variants = [
    {[bnd]: shape()}, {[file]: Buffer.alloc(0)}, {[file]: record()},
    {...base, [file]: record({values: [0,1,1,0,1]})},
    {...base, [file]: record({values: Array(12).fill(1)})},
    {...base, [file]: record({flags: 0})},
    {...base, [file]: Buffer.concat([record(), record()])},
    {...base, [mtx]: origin([1,0,2])}
  ];
  for (const data of variants) {
    const merged = await load(data);
    assert.deepEqual(merged.instanceTriangles, []);
    assert.equal(merged.vertices.length, 21);
  }
  const occupied = city();
  occupied.rooms[2].attributes = new Uint16Array([177, 3, 4, 6]);
  assert.equal((await load(base, occupied)).instanceTriangles.length, 0);
});

test('invalid bytes, names, transforms, geometry and oversized inputs fail before use', async () => {
  const unterminated = record();
  unterminated[9] = 1;
  for (const data of [record().slice(0, -1), record().slice(0, 3), record({name: '../Deck'}),
    unterminated, record({values: [1,0,0,NaN,0]}), record({values: [1,0,Infinity,0,0]})]) {
    assert.throws(() => decodeInstances(data), /INST/);
  }
  await assert.rejects(load({...base, [mtx]: Buffer.alloc(47)}), /MTX/);
  await assert.rejects(load({...base, [bnd]: shape(square, ['tri 0 1 4'])}), /BND/);
  const truncated = {...city(), vertices: new Float32Array(65535 * 3)};
  await assert.rejects(load(base, truncated), /camera vertex limit/);
  const unused = {files: [{name: file, size: 2 ** 22}], read() { assert.fail('unexpected read'); }};
  await assert.rejects(appendInstanceSurfaces(unused, 'example', city()), /budget/);
  await assert.rejects(appendInstanceSurfaces(unused, '../example', city()), /city name/);
});
