import assert from 'node:assert/strict';
import test from 'node:test';
import { drivingEntries, decodeRoute, decodeTune, decodeWheel, inspectPose } from './driving.mjs';

const header = 'x,y,z,brake,forward offset,side offset,target speed,speed start,side start';
const sample = header + '\r\n1,2,3,-1,0,0,0,0,0\r\n2,2,3,0,1,2,3,4,5\r\n';
const tune = 'type: a\nvehCarSim {\n Mass 1000\n InertiaBox 1 2 3\n CenterOfGravity 0 -.1 0\n' +
  ' Engine {\n  MaxRPM 6e3\n }\n Wheel {\n  Mass 30\n }\n}\n';

test('direct model associations only, case-insensitive names and stable wheel order', () => {
  const files = ['tune/vehicle/A.vehcarsim', 'tune/vehicle/A_opp.vehcarsim',
    'geometry/A_whl1.mtx', 'geometry/a_WHL0.mtx', 'geometry/a_BODY.mtx',
    'race/City/foo.opp', 'other/City/foo.opp'].map(name => ({name}));
  const {routes, tunes, wheels} = drivingEntries(files);
  assert.equal(tunes.size, 2);
  assert.equal(wheels.size, 1);
  assert(!wheels.has('a_opp'));
  assert.deepEqual(wheels.get('a'), ['geometry/a_WHL0.mtx', 'geometry/A_whl1.mtx']);
  assert.deepEqual(routes.get('city'), ['race/City/foo.opp']);
});

test('vehicle fields retain units and ignore repeated names in other blocks', () => {
  assert.deepEqual(decodeTune(Buffer.from(tune)), {
    Mass: 1000, InertiaBox: [1, 2, 3], CenterOfGravity: [0, -0.1, 0], 'Engine.MaxRPM': 6000,
  });
  for (const bad of ['wrong', tune.slice(0, -2), tune.replace('1 2 3', '1 2'),
    tune.replace('1000', '0'), tune.replace('1000', '1\n Mass 3'), tune.replace('Engine', 'Wheel')]) {
    assert.throws(() => decodeTune(Buffer.from(bad)));
  }
});

test('axle-specific tire, brake, steering and aero settings keep their scopes', () => {
  const extra = ` SSSValue .8
 DrivetrainType 1
 Aero {
  Drag .4
  AngVelDamp 0 1 2
  AngVel2Damp 0 .25 3
 }
 Trans {
  High 90
 }
 WheelFront {
  SlidingFric 1.1
  OptimumSlipPercent .14
  BrakeCoef .9
 }
 WheelBack {
  SlidingFric .85
  HandbrakeCoef 1.1
 }
}`;
  const values = decodeTune(Buffer.from(tune.trim().slice(0, -1) + extra));
  assert.equal(values['Aero.Drag'], .4);
  assert.deepEqual(values['Aero.AngVelDamp'], [0,1,2]);
  assert.deepEqual(values['Aero.AngVel2Damp'], [0,.25,3]);
  assert.equal(values['Trans.High'], 90);
  assert.equal(values['WheelFront.OptimumSlipPercent'], .14);
  assert.equal(values['WheelBack.SlidingFric'], .85);
  assert.equal(values['WheelBack.HandbrakeCoef'], 1.1);
  assert.equal(values['WheelFront.BrakeCoef'], .9);
  assert.equal(values.SSSValue, .8);
  assert.equal(values.DrivetrainType, 1);
  for (const broken of [extra.replace('0 .25 3', '0 .25'), extra.replace('High 90', 'High nan'),
      extra.replace('BrakeCoef .9', 'BrakeCoef .9\n  BrakeCoef .8')])
    assert.throws(() => decodeTune(Buffer.from(tune.trim().slice(0, -1) + broken)));
});

test('wheel records use little-endian floats, including unaligned slices', () => {
  const bytes = Buffer.alloc(50).subarray(2);
  [-1, -2, -3, 1, 2, 3, 0, 0, 0, 2, .5, -2].forEach((v, i) => bytes.writeFloatLE(v, i * 4));
  assert.deepEqual(decodeWheel(bytes).anchor, [2, .5, -2]);
  assert.throws(() => decodeWheel(bytes.slice(1)), /size/);
  bytes.writeFloatLE(9, 0);
  assert.throws(() => decodeWheel(bytes), /bounds/);
  bytes.writeFloatLE(-1, 0);
  bytes.writeFloatLE(Infinity, 44);
  assert.throws(() => decodeWheel(bytes), /bounds/);
});

test('route fields are finite, typed and bounded', () => {
  const route = decodeRoute(Buffer.from(sample));
  assert.deepEqual(route[1], {x: 2, y: 2, z: 3, brake: 0, forwardOffset: 1, sideOffset: 2,
    targetSpeed: 3, speedStart: 4, sideStart: 5});
  for (const bad of [header, sample.replace('x', 'y'), sample.replace('-1', ''), sample.replace('-1', '1e99'),
    sample.replace('-1,', ''), sample.replace('-1', 'NaN')]) {
    assert.throws(() => decodeRoute(Buffer.from(bad)));
  }
  assert.throws(() => decodeRoute(Buffer.alloc(256 * 1024 + 1)), /size/);
});

test('sample yaw skips repeated points and uses the previous segment at the end', () => {
  const [first, last] = decodeRoute(Buffer.from(sample));
  const route = [first, first, last];
  let matrix;
  const frame = {setPose(value) { matrix = value; }, worldPoint() { return matrix.slice(9); }};
  const surfaces = {below(x, z, y) { assert.equal(y, 3); return null; }};
  for (let i = 0; i < route.length; ++i) {
    const {origin} = inspectPose(frame, surfaces, route, i);
    assert.equal(matrix[6], -1);
    assert.equal(origin.surface, null);
    assert.deepEqual(origin.point, [route[i].x, 2, 3]);
  }
  assert.throws(() => inspectPose(frame, surfaces, route, -1), /index/);
  assert.throws(() => inspectPose(frame, surfaces, [first, first], 0), /distinct/);
});
