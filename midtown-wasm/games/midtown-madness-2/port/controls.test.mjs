import test from 'node:test';
import assert from 'node:assert/strict';
import { createControls } from './controls.mjs';

const idle = {steering: 0, throttle: 0, brakes: 0, handBrake: 0, camPan: 0};
const standard = {mapping: 'standard', connected: true};

test('keyboard aliases, conflicting directions and independent pedals', () => {
  const input = createControls();
  const held = new Set([203, 30, 200, 208, 57, 16]);
  assert.deepEqual(input.read(), idle);
  input.update(held);
  const first = input.read();
  assert.deepEqual(first, {steering: -1, throttle: 1, brakes: 1, handBrake: 1, camPan: -1});
  assert.throws(() => { first.brakes = 0; }, TypeError);
  held.delete(203);
  input.update(held);
  assert.deepEqual(input.read(), first);
  input.update(new Set([30, 32, 16, 18, 57]));
  assert.deepEqual(input.read(), {...idle, handBrake: 1});
  input.update(new Set([205, 31, 18]));
  assert.deepEqual(input.read(), {...idle, steering: 1, brakes: 1, camPan: 1});
  assert.equal(first.steering, -1);
});

test('custom keyboard map replaces individual defaults and is copied per instance', () => {
  const keys = {brakes: [], handBrake: [42]};
  const custom = createControls({keys});
  const original = createControls();
  keys.handBrake[0] = 57;
  for (const input of [custom, original]) input.update(new Set([31, 57, 17]));
  assert.deepEqual(custom.read(), {...idle, throttle: 1});
  assert.deepEqual(original.read(), {...idle, throttle: 1, brakes: 1, handBrake: 1});
  custom.update(new Set([42]));
  assert.deepEqual(custom.read(), {...idle, handBrake: 1});
});

test('invalid key assignments and out-of-range dead zones are rejected', () => {
  for (const keys of [null, [], {turn: [21]}, {left: 9}, {left: [0]}, {left: [256]},
    {left: [17]}, {left: [4, 4]}, {left: [2.5]}, {left: ['203']}]) {
    assert.throws(() => createControls({keys}), /key/);
  }
  for (const deadZone of [-1, 1, Infinity, NaN, '0']) {
    assert.throws(() => createControls({deadZone}), /dead zone/);
  }
});

test('gamepad axes have a continuous dead zone and analog triggers keep their values', () => {
  const input = createControls({deadZone: 0.25});
  const axes = new Float32Array([-0.625, 1, 0.25]);
  const buttons = {0: {pressed: true}, 6: {value: 0.25, pressed: false}, 7: {value: 0.75, pressed: true}};
  const pad = {...standard, axes, buttons};
  input.poll(pad);
  axes[0] = 1;
  buttons[6].value = 1;
  input.update(new Set());
  assert.deepEqual(input.read(), {steering: -0.5, throttle: 0.75, brakes: 0.25, handBrake: 1, camPan: 0});
  axes[2] = -1;
  input.poll(pad);
  input.update(new Set());
  assert.deepEqual(input.read(), {steering: 1, throttle: 0.75, brakes: 1, handBrake: 1, camPan: -1});
  input.update(new Set());
  assert.deepEqual(input.read(), idle);
});

test('keyboard overrides only active channels, D-pad overrides sticks, opposites cancel', () => {
  const input = createControls();
  const buttons = {6: 0.75, 7: 0.5, 12: 1, 14: 1};
  const pad = {...standard, axes: [1, 0, -1], buttons};
  input.poll(pad);
  input.update(new Set());
  assert.deepEqual(input.read(), {...idle, steering: -1, camPan: -1, throttle: 1, brakes: 0.75});
  input.poll(pad);
  input.update(new Set([32, 18]));
  assert.deepEqual(input.read(), {...idle, steering: 1, camPan: 1, throttle: 1, brakes: 0.75});
  buttons[15] = buttons[13] = 1;
  input.poll(pad);
  input.update(new Set([16, 18]));
  assert.deepEqual(input.read(), {...idle, throttle: 1, brakes: 1});
});

test('unavailable devices release controls and malformed values cannot escape valid ranges', () => {
  const input = createControls();
  const pad = {...standard, axes: [-2, 0, Infinity], buttons: {0: NaN, 6: -1, 7: 1.5}};
  input.poll(pad);
  input.update(new Set());
  assert.deepEqual(input.read(), {...idle, steering: -1, throttle: 1});
  for (const device of [null, undefined, {}, {...pad, mapping: ''}, {...pad, connected: false}]) {
    input.poll(device);
    input.update(new Set());
    assert.deepEqual(input.read(), idle);
  }
  input.poll(pad);
  input.clear();
  input.update(new Set());
  assert.deepEqual(input.read(), idle);
});
