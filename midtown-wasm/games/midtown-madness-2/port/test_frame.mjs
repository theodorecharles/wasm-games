import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const { createFrame } = await import(pathToFileURL(process.argv[2]));
const log = [];
let batch;
const phases = ['clock', 'poll', 'manage', 'events', 'audio', 'update', 'beginFrame', 'clear',
  'background', 'beginScene', 'camera', 'draw', 'endScene', 'foreground', 'endFrame'];
const frame = await createFrame(Object.fromEntries(phases.map(name => [name, (...args) => {
  log.push([name, args.at(-1)]);
  if (name === 'events') batch = args[0];
  if (name === 'update') {
    assert.throws(() => frame.step(0), /re-enter/);
    assert.throws(() => frame.begin(), /restart/);
  }
}])));
const second = await createFrame();
const neutral = {steering: 0, throttle: 0, brakes: 0, handBrake: 0, camPan: 0};
assert.deepEqual(frame.controls(), neutral);
assert.equal(frame.key('KeyUnknown', true), false);
assert.equal(frame.pointer(0, 0, 4), false);
assert.equal(frame.pointer(NaN, 0), false);
assert.throws(() => frame.step(NaN), /timestamp/);
for (const code of ['ArrowUp', 'ArrowLeft', 'ArrowRight', 'KeyW', 'Space', 'Escape']) {
  assert.equal(frame.key(code, true), true);
}
frame.pointer(1, 2);
frame.pointer(4.4, 5.6);
for (const button of [1, 2, 3]) {
  frame.pointer(6, 7, button, true);
  frame.pointer(6, 7, button, false);
}
assert.equal(frame.step(42), true);
assert.deepEqual(log.splice(0), phases.map(n => [n, 42]));
assert.deepEqual(batch.slice(0, 6).map(e => e.code), [200, 203, 205, 17, 57, 1]);
assert.deepEqual(batch[6], {type: 'move', x: 4, y: 6, code: 0});
assert.deepEqual(batch.slice(7).map(e => e.type),
  ['leftdown', 'leftup', 'middledown', 'middleup', 'rightdown', 'rightup']);
assert(frame.isHeld(200));
assert.deepEqual(frame.controls(), {...neutral, throttle: 1, handBrake: 1});
second.step(0);
assert(!second.isHeld(200));
assert.deepEqual(second.controls(), neutral);
frame.key('ArrowUp', false);
frame.step(43, {draw: false});
assert.deepEqual(log.splice(0), phases.slice(0, 6).map(n => [n, 43]));
assert.equal(batch[0].type, 'keyup');
assert(!frame.isHeld(200));
assert(frame.isHeld(17));
assert.equal(frame.controls().throttle, 1);

// A full ring can still replace its last pointer motion. Subsequent input
// would be dropped by the upstream queue, so clear any latched keys.
for (let i = 0; i < 30; ++i) assert(frame.key('Space', true));
frame.pointer(1, 2);
frame.pointer(2, 3);
frame.step(50);
assert.equal(batch.length, 31);
assert.equal(batch.at(-1).y, 3);
for (let i = 0; i < 31; ++i) assert(frame.key('Space', true));
assert.throws(() => frame.key('KeyW', false), /queue full/);
assert(!frame.isHeld(17));
assert.deepEqual(frame.controls(), neutral);
frame.step(51);
assert.equal(batch.length, 0);

const pose = [0, 0, -1, 0, 1, 0, 1, 0, 0, 10, 2, 20];
frame.setPose(pose);
assert.deepEqual([...frame.worldPoint(1, 2, 3)], [13, 4, 19]);
assert.deepEqual([...second.worldPoint(1, 2, 3)], [1, 2, 3]);
assert.throws(() => frame.setPose(pose.slice(1)), /transform/);
assert.throws(() => frame.setPose(pose.with(0, Infinity)), /transform/);
assert.throws(() => frame.worldPoint(0, NaN, 0), /point/);
assert.deepEqual([...frame.worldPoint(1, 2, 3)], [13, 4, 19]);
log.length = 0;
frame.key('KeyW', true);
assert.equal(frame.step(52, {quit: true}), false);
assert.deepEqual(log.splice(0), phases.map(n => [n, 52]));
assert(!frame.isHeld(17));
assert.deepEqual(frame.controls(), neutral);
assert.equal(frame.step(53), false);
assert.equal(frame.key('KeyW', true), false);
assert.throws(() => frame.setPose(pose), /transform/);
assert.throws(() => frame.worldPoint(0, 0, 0), /inactive/);
frame.begin();
assert.equal(frame.step(54), true);
assert.deepEqual(log, phases.map(n => [n, 54]));
assert.deepEqual([...frame.worldPoint(1, 2, 3)], [1, 2, 3]);
let draws = 0;
const recover = await createFrame({
  update(time) { if (time < 3) throw new Error('bad data'); },
  draw() { ++draws; },
});
recover.key('KeyW', true);
for (let i = 0; i < 3; ++i) assert.throws(() => recover.step(i), /bad data/);
assert(!recover.isHeld(17));
assert.deepEqual(recover.controls(), neutral);
assert.equal(draws, 0);
assert(recover.step(3));
assert.equal(draws, 1);

// Every default binding must match the native SDL translator. Release via
// clearInput() as a host would on blur, including queued but unprocessed keys.
for (const [channel, value, codes] of [
  ['steering', -1, ['ArrowLeft', 'KeyA']], ['steering', 1, ['ArrowRight', 'KeyD']],
  ['throttle', 1, ['ArrowUp', 'KeyW']], ['brakes', 1, ['ArrowDown', 'KeyS']],
  ['handBrake', 1, ['Space']], ['camPan', -1, ['KeyQ']], ['camPan', 1, ['KeyE']],
]) {
  for (const code of codes) {
    assert(second.key(code, true));
    assert.deepEqual(second.controls(), neutral);
    second.step(10, {draw: false});
    assert.deepEqual(second.controls(), {...neutral, [channel]: value}, code);
    assert(second.key(code, true));
    second.clearInput();
    assert.deepEqual(second.controls(), neutral);
    second.step(11);
    assert.deepEqual(second.controls(), neutral);
  }
}

let pad = {mapping: 'standard', axes: [-0.625], buttons: {7: {value: 0.4}}};
const samples = [];
let atEvents;
const player = await createFrame({
  pollGamepad(time) {
    samples.push(time);
    if (time === 6) throw new Error('device error');
    return pad;
  },
  events() { atEvents = player.controls(); },
  update() { assert.equal(player.controls(), atEvents); },
}, {deadZone: 0.25, keys: {handBrake: [42]}});
player.key('ShiftLeft', true);
player.step(1, {draw: false});
assert.deepEqual(atEvents, {...neutral, steering: -0.5, throttle: 0.4, handBrake: 1});
player.key('ShiftLeft', false);
player.key('Space', true);
player.step(2);
assert.deepEqual(player.controls(), {...neutral, steering: -0.5, throttle: 0.4});
pad = null;
player.step(3);
assert.deepEqual(player.controls(), neutral);
player.key('KeyW', true);
player.step(4);
assert.equal(player.controls().throttle, 1);
player.begin();
assert.deepEqual(player.controls(), neutral);
player.step(5);
assert.deepEqual(player.controls(), neutral);
player.key('KeyD', true);
assert.throws(() => player.step(6), /device error/);
assert.deepEqual(player.controls(), neutral);
player.step(7);
assert.deepEqual(player.controls(), neutral);
assert.deepEqual(samples, [1, 2, 3, 4, 5, 6, 7]);
console.log('OpenMM2 WASM event ring, SDL translation, input mappings, graph update, shutdown and transforms passed.');
