// Native kinematics through the candidate's public JS interface. The two
// axle pairs lie 1.5 units above and below center on a continuous 50% grade.
import assert from 'node:assert/strict';
import {isAbsolute} from 'node:path';
import {pathToFileURL} from 'node:url';

assert(isAbsolute(process.argv[2] ?? ''), 'Expected an absolute path to dist/motion.mjs');
const motion = pathToFileURL(process.argv[2]);
const {createMotion} = await import(motion);
const {buildSurfaces} = await import(new URL('surfaces.mjs', motion));
const tune = {Mass: 1400, 'Engine.MaxHorsePower': 180, 'WheelFront.SteeringLimit': .43,
  'WheelFront.StaticFric': 1.2, 'WheelBack.StaticFric': 1.1, 'Drivetrain.BrakeDynamicCoef': .95};
const wheels = [-3, 3].flatMap(z => [-.8, .8].map(x => ({
  anchor: [x, .3, z], min: [-.1, -.3, -.3], max: [.1, .3, .3],
})));
const pose = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];
const throttle = {throttle: 1};

function strips(grade, spans = [[-100, 100]]) {
  const vertices = [], rooms = [null];
  for (const [low, high, shift = 0] of spans) {
    const n = vertices.length / 3;
    for (const z of [low, high]) {
      for (const x of [-10, 10]) vertices.push(x, shift - grade * z, z);
    }
    rooms.push({id: rooms.length, attributes: Uint16Array.of(0x92, n, n + 1, n + 2, n + 3)});
  }
  return buildSurfaces({vertices: Float32Array.from(vertices), rooms});
}

function vehicle(grade, spans) {
  return createMotion({tune, wheels, pose, surfaces: strips(grade, spans)});
}

function checkSlope(state, grade) {
  const p = state.pose;
  assert.equal(state.support, wheels.length);
  assert.equal(state.reason, '');
  assert(Math.abs(state.grade - grade / Math.hypot(1, grade)) < 1e-6);
  assert(Math.abs(p[10] + grade * p[11]) < 1e-5);
  assert(Math.abs(p[3] * p[6] + p[4] * p[7] + p[5] * p[8]) < 1e-6);
}

for (const grade of [.5, -.5]) {
  const a = await vehicle(grade);
  checkSlope(a.snapshot(), grade);
  const first = a.advance(.137, throttle);
  checkSlope(first, grade);
  assert(first.speed > 0 && first.pose[11] < 0 && grade * first.pose[10] > 0);
  const saved = JSON.parse(JSON.stringify(a.save()));
  assert(saved.remainder > 0 && saved.remainder < 1);
  const b = await vehicle(grade);
  assert.deepEqual(b.restore(saved), first);
  assert.throws(() => b.restore({...saved, y: saved.y + 2}), /save/);
  assert.deepEqual(b.snapshot(), first);
  // On an incline both the normal load and planar travel are reduced by
  // cos(slope). Allow one full second before checking the 2 m crossing.
  for (const dt of [.021, .25, .173, .061, .25, .108]) {
    const next = a.advance(dt, throttle);
    checkSlope(next, grade);
    assert.deepEqual(b.advance(dt, throttle), next);
    assert.deepEqual(b.save(), a.save());
  }
  assert(Math.abs(a.snapshot().pose[11]) > 2);
  assert(Math.abs(Math.hypot(a.snapshot().pose[10], a.snapshot().pose[11]) -
    a.snapshot().signedDistance) < 1e-5);
}

// A gap between the center and axle invalidates support even with genuine
// surfaces under both ends. A mismatched shelf cannot serve as a ramp either.
for (const middle of [[], [[-2, -1, 1.5]], [[-2, -1, -1.5]], [[-2, -1, .25]]]) {
  await assert.rejects(vehicle(.5, [[-100, -2], ...middle, [-1, 100]]), /ground/);
}
await assert.rejects(vehicle(.5, [[-100, 1], [2, 100]]), /ground/);
await assert.rejects(vehicle(2), /ground/);
await assert.rejects(vehicle(.5, [[-100, -.1], [.1, 100]]), /ground/);

// Approach an actual gap, upward cliff and downward cliff under power. The
// front wheels must stop at the edge, with no change to the last good pose.
const uninterrupted = await vehicle(.5);
for (let i = 0; i < 3; ++i) uninterrupted.advance(.25, throttle);
const beyond = uninterrupted.save();
assert(beyond.body[1] < -.75 && beyond.body[1] > -3);
for (const far of [[[-100, -6]], [[-100, -3.75, 1.5]], [[-100, -3.75, -3]]]) {
  const a = await vehicle(.5, [...far, [-3.75, 100]]);
  for (let i = 0; i < 6; ++i) a.advance(.25, throttle);
  const stopped = a.snapshot();
  assert.match(stopped.reason, /ground/);
  assert.equal(stopped.speed, 0);
  assert(stopped.pose[11] >= -.75001 && stopped.pose[11] < -.5, JSON.stringify({far, z:stopped.pose[11]}));
  assert.equal(stopped.support, wheels.length);
  assert.throws(() => a.restore(beyond), /save/);
  assert.deepEqual(a.snapshot(), stopped);
  assert.deepEqual(a.advance(.25, throttle).pose, stopped.pose);
}
// This drop cancels the rise to the front axle. The direct wheel query can
// accept the lower deck, but center support must never cross a drop > 1.
const shelf = await vehicle(.5, [[-100, -3.75, -1.5], [-3.75, 100]]);
for (let i = 0; i < 8; ++i) shelf.advance(.25, throttle);
const edge = shelf.snapshot();
assert.match(edge.reason, /ground/);
assert.equal(edge.speed, 0);
assert(edge.pose[11] >= -3.75001 && edge.pose[11] < -.5);
assert(Math.abs(edge.pose[10] + .5 * edge.pose[11]) < 1e-5);
assert.deepEqual(shelf.advance(.25, throttle).pose, edge.pose);

// A practice car must wait for input on a steep downhill. Holding a brake
// and releasing it at rest must not start the car rolling again.
const parked = await vehicle(-.5);
const stationary = parked.snapshot();
for(let i=0; i<60; ++i) parked.advance(.25, i<20 ? {brakes:1} : {});
assert.deepEqual(parked.snapshot().pose, stationary.pose);
assert.equal(parked.snapshot().signedDistance, 0);
const launched = parked.advance(1 / 120, throttle);
assert(parked.advance(.25).speed > launched.speed);

// A long vehicle on a joined downhill and level road must keep its
// overhangs clear while saving the actual underlying deck.
const normal = [0, 2 / Math.sqrt(5), -1 / Math.sqrt(5)];
const surface = {below(x,z,ceiling) {
  const y = Math.max(-5, z/2);
  if (y > ceiling) return null;
  return {y, normal: z > -10 ? normal : [0,1,0], face:{surface:'road'}};
}};
const bound = {vertices: [-6,6].flatMap(z => [-1,1].map(x => [x,.45,z]))};
const spec = {pose,tune,wheels,bound,surfaces:surface};
const bus = await createMotion(spec);
let lifted = false;
for(let i=0; i<480 && bus.snapshot().pose[11] > -20; ++i) {
  const state = bus.advance(1/120, throttle);
  assert.equal(state.reason,'');
  assert.equal(state.support,4);
  const p=state.pose;
  for(const [,height,z] of bound.vertices) {
    const worldY = p[10] + p[4]*height + p[7]*z;
    const worldZ = p[11] + p[5]*height + p[8]*z;
    assert(worldY > surface.below(0,worldZ,Infinity).y, 'overhang clipped the road');
  }
  if (!lifted && p[10] > state.deck + .5) {
    lifted = true;
    const saved = JSON.parse(JSON.stringify(bus.save()));
    const restored = await createMotion(spec);
    assert.deepEqual(restored.restore(saved),state);
    assert.equal(saved.y,state.deck);
  }
}
assert(lifted && bus.snapshot().pose[11] <= -20);
for (const middle of [[], [[-2,-1,.3]], [[-2,-1,-1.5]]]) {
  await assert.rejects(createMotion({...spec, surfaces:strips(.5,[[-100,-2],...middle,[-1,100]])}), /ground/);
}

// A flat road continues into a 40% downhill grade half a unit behind the
// front wheels. The measured drop at the front axle is only 0.2. Fitting
// through the original center gives a 0.2 / 6 slope, independent of yaw.
function crest({axis = 2, gap = 0, overhang = 0, pitch = .4, type = 0x92} = {}) {
  const vertices = [], rooms = [null];
  for (const [low, high, slope, lift] of [[-20, -2.5-gap, pitch, overhang], [-2.5+gap, 20, 0, 0]]) {
    const n = vertices.length / 3;
    for (const longitudinal of [low,high]) {
      for (const lateral of [-10,10]) {
        const y = lift + (longitudinal+2.5)*slope;
        if (axis === 2) vertices.push(lateral,y,longitudinal);
        else vertices.push(longitudinal,y,-lateral);
      }
    }
    rooms.push({id:rooms.length, attributes:Uint16Array.of(type,n,n+1,n+2,n+3)});
  }
  return buildSurfaces({vertices:Float32Array.from(vertices),rooms});
}
const quarterTurn = [0,0,-1, 0,1,0, 1,0,0, 0,0,0];
for (const axis of [0,2]) {
  const p = axis === 2 ? pose : quarterTurn;
  const surfaces = crest({axis});
  const drive = await createMotion({tune,wheels,pose:p,surfaces});
  const value = drive.snapshot();
  checkSlope(value,-.2/6);
  assert.deepEqual([...value.pose.slice(9)],[0,0,0]);
  assert(Math.abs(value.pose[7]/value.pose[6+axis] - .2/6) < 1e-6);
  const saved = JSON.parse(JSON.stringify(drive.save()));
  const restored = await createMotion({tune,wheels,pose:p,surfaces});
  assert.deepEqual(restored.restore(saved),value);
  assert.deepEqual(restored.advance(.1,throttle),drive.advance(.1,throttle));
}
// Without a verified shared road seam retain the original normal average.
for (const fields of [{gap:.2}, {type:0x8a}, {overhang:-.1}, {pitch:-.4}]) {
  const drive = await createMotion({tune,wheels,pose,surfaces:crest(fields)});
  const slope = fields.pitch ?? .4;
  const mean = slope / (1 + Math.hypot(1,slope));
  checkSlope(drive.snapshot(),-mean);
}
console.log('WASM grade and crest fit, save continuity, blocked restoration, gaps and both cliff directions passed.');
