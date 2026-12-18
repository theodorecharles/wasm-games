import test from 'node:test';
import assert from 'node:assert/strict';
import {vehicleMeshEntries, decodeVehicleMesh, decodeVehicleAssembly} from './vehiclemesh.mjs';

import { syntheticVehicle as synthetic } from './fixtures.mjs';

test('assembly requires matching wheel bounds and never fills in missing geometry', () => {
  const packageBytes = synthetic(['BODY_H', 'WHL0_H', 'WHL2_H']);
  const wheel = {min: [0, 0, 0], max: [1, 1, 1], anchor: [1, 0.5, 2]};
  const body = decodeVehicleAssembly(packageBytes, [wheel, wheel, wheel, wheel]);
  assert.equal(body.wheelCount, 4);
  assert.equal(body.wheels.length, 2);
  assert.equal(body.wheels[0].front, true);
  assert.equal(body.wheels[1].front, false);
  assert.equal(body.wheels[1].radius, 0.5);
  assert.deepEqual(body.wheels[0].anchor, wheel.anchor);
  assert.throws(() => decodeVehicleAssembly(packageBytes, [{...wheel, max: [2, 1, 1]}]), /dimensions/);
});

test('find only direct same-name tune, wheel and package matches', () => {
  const files = ['tune/vehicle/Test.vehcarsim', 'geometry/test_whl0.mtx', 'geometry/TEST.PKG',
    'geometry/other.pkg', 'geometry/test_body.pkg'].map(name => ({name}));
  assert.deepEqual([...vehicleMeshEntries(files)], [['test', 'geometry/TEST.PKG']]);
  assert.equal(vehicleMeshEntries(files.slice(1)).size, 0);
  assert.throws(() => vehicleMeshEntries([...files, {name: 'geometry/test.pkg'}]));
});

test('packet-relative triangles rebase on a nonzero byteOffset and unaligned members', () => {
  const bytes = synthetic(['BODY_H', 'BODY_M']);
  const padded = new Uint8Array(bytes.length + 17);
  padded.set(bytes, 9);
  const mesh = decodeVehicleMesh(padded.subarray(9, 9 + bytes.length));
  assert.equal(mesh.part, 'BODY_H');
  assert.deepEqual(mesh.parts, ['BODY_H', 'BODY_M']);
  assert.deepEqual([...mesh.indices], [0, 1, 2, 3, 4, 5]);
  assert.deepEqual(mesh.min, [0, 0, 0]);
  assert.deepEqual(mesh.max, [1, 1, 1]);
  assert.deepEqual([...mesh.normals.slice(0, 3)], [0, 0, 1]);
  assert.deepEqual([...mesh.uvs.slice(0, 6)], [0, 0, 1, 0, 0, 1]);
  assert.deepEqual(mesh.groups[1], {firstIndex: 3, indexCount: 3, material: 3});
  assert.equal(decodeVehicleMesh(bytes, 'BODY_M').positions.length, 18);
  assert.throws(() => decodeVehicleMesh(bytes, 'BODY_L'));
});

test('reject broken framing, packet counts, attributes and out-of-packet indices', () => {
  const bytes = synthetic();
  for (let n = 0; n < bytes.length; n++) assert.throws(() => decodeVehicleMesh(bytes.subarray(0, n)));
  assert.throws(() => decodeVehicleMesh(synthetic(['BODY_H', 'BODY_H'])));
  const payload = 20;
  for (const offset of [0, 4, 8, 15, 16, ...[0, 4, 8, 12, 16, 20, 28, 32, 36, 48, 132].map(i => payload + i)]) {
    const bad = bytes.slice();
    new DataView(bad.buffer).setUint32(offset, 0xffffffff, true);
    assert.throws(() => decodeVehicleMesh(bad), 'Bad field at ' + offset);
  }
  const badIndex = bytes.slice();
  badIndex[badIndex.length - 2] = 3;
  assert.throws(() => decodeVehicleMesh(badIndex), /outside packet/);
});

test('nonfinite optional UVs do not manufacture texture data or discard valid positions', () => {
  const bytes = synthetic();
  new DataView(bytes.buffer).setFloat32(20 + 36 + 24, NaN, true);
  const result = decodeVehicleMesh(bytes);
  assert.equal(result.uvs, null);
  assert.deepEqual([...result.indices], [0, 1, 2, 3, 4, 5]);
});
