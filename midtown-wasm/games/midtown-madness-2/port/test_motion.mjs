import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const {createMotion, describeVehicle} = await import(pathToFileURL(process.argv[2]));
const {createFrame} = await import(new URL('frame.mjs', pathToFileURL(process.argv[2])));
const tune = {Mass: 1400, 'Engine.MaxHorsePower': 130, 'WheelFront.SteeringLimit': 0.43,
  'WheelFront.StaticFric': 1.2, 'WheelBack.StaticFric': 1.1, 'Drivetrain.BrakeDynamicCoef': 0.95};
const wheels = [-1.25, 1.25].flatMap(z => [-0.8, 0.8].map(x => ({
  anchor: [x, 0.3, z], min: [-0.1, -0.3, -0.3], max: [0.1, 0.3, 0.3],
})));
const pose = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];
const road = {normal: [0, 1, 0], y: 0, face: {surface: 'road'}};
const surfaces = {below: () => road};
const spec = {tune, wheels, surfaces, pose};
assert.equal(describeVehicle(tune, wheels).wheelbase, 2.5);
assert.throws(() => describeVehicle(tune, wheels.slice(1)), /wheel pairs/);
await assert.rejects(createMotion({...spec, tune: {...tune, Mass: 0}}), /tuning/);
await assert.rejects(createMotion({...spec, pose: pose.with(10, 4)}), /ground/);
assert.equal((await createMotion({...spec, pose: pose.with(10, 2.5)})).snapshot().pose[10], 0);
const a = await createMotion(spec), b = await createMotion(spec);
assert.throws(() => a.advance(-1), /interval/);
assert.throws(() => a.advance(0, {brakes: 2}), /axes/);
const idle = a.snapshot();
idle.pose[9] = 17;
assert.equal(a.snapshot().pose[9], 0);
assert(Math.abs(a.snapshot().signedDistance + a.snapshot().pose[11]) < 1e-6);
const drive = {throttle: 1};
for (let i = 0; i < 60; ++i) a.advance(1 / 60, drive);
for (let i = 0; i < 144; ++i) b.advance(1 / 144, drive);
assert.deepEqual(a.snapshot(), b.snapshot(), 'fixed steps are independent of display rate');
assert(a.snapshot().pose[11] < 0 && a.snapshot().speed > 0);
assert.equal(a.snapshot().pose[9], 0);
assert(!a.shift());
const left = a.advance(0.25, {...drive, steering: -1});
const right = b.advance(0.25, {...drive, steering: 1});
assert(left.pose[9] < 0 && right.pose[9] > 0);
assert.equal(left.pose[9], -right.pose[9]);
const saved = JSON.parse(JSON.stringify(a.save()));
assert.equal(saved.version, 2, 'a moving turn stores both additional motion components');
assert.equal(saved.body.length, 7);
assert(left.sideSpeed !== 0 && left.yawRate < 0);
assert.equal(left.sideSpeed, -right.sideSpeed);
assert.equal(left.yawRate, -right.yawRate);
const restored = await createMotion(spec);
assert.deepEqual(restored.restore(saved), left);
const compare = await createMotion(spec);
compare.restore(saved);
for (const invalid of [{version: 7}, {ticks: .5}, {reverse: true}, {body: [0, 0, NaN, 0, 0]},
  {version: 1}, {body: saved.body.slice(0, 5)}, {body: saved.body.with(5, NaN)},
  {body: saved.body.with(6, 1e5)}, {body: saved.body.with(3, 0)},
  {y: 10}, {reason: 'unknown'}, {remainder: 4}]) {
  assert.throws(() => restored.restore({...saved, ...invalid}), /save/);
  assert.deepEqual(restored.snapshot(), left);
}
assert.deepEqual(restored.advance(.223, drive), compare.advance(.223, drive));
let callbacks = 0;
compare.advance(.2, {brakes: 1}, () => ++callbacks < 3);
assert.equal(callbacks, 3);
assert(compare.save().remainder < 1);
for (let i = 0; i < 8; ++i) {
  a.advance(.25, {brakes: 1});
  b.advance(.25, {handBrake: 1});
}
assert.equal(a.snapshot().speed, 0);
assert.equal(b.snapshot().speed, 0);
assert(a.shift());
const stopped = a.snapshot().signedDistance;
assert(a.advance(.25, drive).speed < 0);
assert(a.snapshot().signedDistance < stopped);
a.reset();
assert.equal(a.snapshot().signedDistance, 0);
assert.equal(a.advance(100, drive).seconds, .25, 'discard long frame backlogs');
const slope = await createMotion({...spec, surfaces: {
  below: (x, z) => ({...road, y: -.1 * z, normal: [0, 1, .1]}),
}});
const up = slope.advance(.25, drive);
assert(up.pose[10] > 0 && up.grade > 0 && up.speed < a.snapshot().speed);
assert(Math.abs(up.pose[4] * up.pose[7] + up.pose[5] * up.pose[8]) < 1e-6);
const gap = await createMotion({...spec, surfaces: {below: (x, z) => z >= -2 ? road : null}});
const wall = await createMotion({...spec, walls: {
  sweep: (from, to) => to[2] <= -.3 ? {t: .9, normal: [0, 0, 1]} : null,
}});
for (let i = 0; i < 5; ++i) { gap.advance(.25, drive); wall.advance(.25, drive); }
assert.match(gap.snapshot().reason, /ground/);
assert.match(wall.snapshot().reason, /Boundary/);
assert.equal(gap.snapshot().speed, 0);
assert.equal(wall.snapshot().speed, 0);
assert(wall.shift());
const before = wall.snapshot().pose[11];
assert(wall.advance(.25, drive).pose[11] > before);

// A genuine wheel/edge contact permits tangential motion only. Missing
// ground or a head-on crossing cannot be fixed by inventing a new deck.
const edgeX = -1.5;
const halfRoad = {below: x => x >= edgeX ? road : null};
const edges = {sweep(from,to,width,accept) {
  if (from[0] < edgeX || to[0] >= edgeX || !accept({kind:'boundary'})) return null;
  return {t:(edgeX-from[0])/(to[0]-from[0]), normal:[1,0,0]};
}};
function approach(angle) {
  const c=Math.cos(angle), s=Math.sin(angle);
  return { ...spec, pose:[c,0,s,0,1,0,-s,0,c,0,0,0], surfaces:halfRoad, edges };
}
const glance=await createMotion(approach(-.16));
for(let i=0;i<150;++i) {
  const state=glance.advance(1/120,drive);
  assert.equal(state.support,4);
  assert.equal(state.reason,'');
  assert(state.pose[9] >= edgeX);
}
assert(glance.snapshot().pose[11]<-4);
const direct=await createMotion(approach(-Math.PI/2));
for(let i=0;i<8;++i) direct.advance(.25,drive);
assert.equal(direct.snapshot().speed,0);
assert.equal(direct.snapshot().support,4);
assert.match(direct.snapshot().reason,/ground/);
const stoppedX=direct.snapshot().pose[9];
assert(direct.shift());
assert(direct.advance(.25,drive).pose[9]>stoppedX);
assert.equal(direct.snapshot().reason,'');
const c = await createMotion(spec);
const frame = await createFrame({update() {
  const state = c.advance(1 / 60, frame.controls());
  frame.setPose(state.pose);
}});
frame.key('KeyW', true);
frame.key('KeyD', true);
for (let i = 0; i < 30; ++i) frame.step(i * 1000 / 60);
const here = frame.worldPoint(0, 0, 0);
assert.deepEqual(here, c.snapshot().pose.slice(9));
assert(here[0] > 0 && here[2] < 0);

// The legacy five-value save remains valid, with zero unobserved slip.
const legacy = {...saved, version: 1, body: saved.body.slice(0, 5)};
const compatible = await createMotion(spec);
const old = compatible.restore(legacy);
assert.deepEqual(compatible.save(), legacy);
assert.equal(old.sideSpeed, 0);
assert.equal(old.yawRate, 0);
assert.equal(compatible.reset().sideSpeed, 0);
assert.equal(compatible.save().version, 1);

const testCar = fields => createMotion({...spec, tune: {...tune, ...fields}});
for (const invalid of [{DrivetrainType: 3}, {CenterOfGravity:[0,0,2]}, {InertiaBox:[1,2,0]},
    {'WheelBack.OptimumSlipPercent':0}, {'Aero.AngVel2Damp':[0,-1,0]}, {'Trans.High':0}])
  await assert.rejects(testCar(invalid), /tuning/);
const speedAtLaunch = async type => (await testCar({DrivetrainType:type})).advance(.25, drive).speed;
assert(await speedAtLaunch(2) > await speedAtLaunch(0));
assert(await speedAtLaunch(0) > await speedAtLaunch(1), 'power transfer loads the rear axle');

async function atSpeed(fields) {
  const sim = await testCar(fields);
  for (let i = 0; i < 16; ++i) sim.advance(.25, drive);
  return sim;
}
const capped = await atSpeed({'Trans.High': 10 / .44704});
assert(capped.snapshot().speed > 9.5 && capped.snapshot().speed <= 10);
const heavy = await atSpeed({InertiaBox: [3,2,8]});
const light = await atSpeed({});
const assist = await atSpeed({SSSValue: 1});
const turn = {steering:1};
const lightTurn = light.advance(.1, turn);
assert(heavy.advance(.1, turn).yawRate < lightTurn.yawRate);
assert(assist.advance(.1, turn).wheelAngle < lightTurn.wheelAngle);
assert(light.advance(.1, {}).yawRate > 0, 'yaw does not vanish when the wheel centers');
const backing = await testCar({});
assert(backing.shift());
backing.advance(.25, drive);
assert(backing.advance(.25, {...drive, steering:1}).yawRate < 0);

// A high-speed lane change followed by full braking must not spin the
// vehicle broadside. Check the whole transition, not just the final speed.
const sports = await testCar({Mass:950, 'Engine.MaxHorsePower':850, 'Trans.High':180,
  DrivetrainType:0, InertiaBox:[3,2,4], SSSValue:1, 'Aero.Drag':0,
  'WheelFront.StaticFric':2.4, 'WheelBack.StaticFric':2.2,
  'WheelFront.OptimumSlipPercent':.3, 'WheelBack.OptimumSlipPercent':.2,
  'Aero.AngVel2Damp':[0,1.7,0], 'Drivetrain.BrakeDynamicCoef':2});
for (let i=0; i<40; ++i) sports.advance(.25, drive);
assert(sports.snapshot().speed > 60);
for (let i=0; i<5; ++i) sports.advance(.25, {steering:.7, throttle:.5});
let peakSide = 0;
for (let i=0; i<40; ++i) sports.advance(.25, {brakes:1}, s => {
  peakSide = Math.max(peakSide, Math.abs(s.sideSpeed));
});
assert(peakSide < 12, 'retain lateral grip while braking, peak side velocity ' + peakSide);
assert.equal(sports.snapshot().speed, 0);
assert.equal(sports.snapshot().sideSpeed, 0);
assert.equal(sports.snapshot().yawRate, 0);
console.log('Independent WASM axle dynamics, grip, steering, save compatibility, grade and input checks passed.');
