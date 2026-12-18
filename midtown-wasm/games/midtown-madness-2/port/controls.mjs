// Host input for the getters named in OpenMM2 src/mminput/input.h. The
// supplied mmInput::Update delegates to Windows. These bindings and linear
// dead zone are host defaults, not recovered game settings or steering curves.
// Key numbers are ioEvent codes emitted by gfx/sdlpipe.cpp::ConvertSDLKeyCode.
const defaults = {
  left: [203, 30], right: [205, 32],      // arrows or A/D
  throttle: [200, 17], brakes: [208, 31], // arrows or W/S
  handBrake: [57],                       // space
  panLeft: [16], panRight: [18],         // Q/E
};
const neutral = Object.freeze({steering: 0, throttle: 0, brakes: 0, handBrake: 0, camPan: 0});

function bindings(keys) {
  if (!keys || typeof keys !== 'object' || Array.isArray(keys) ||
      Object.keys(keys).some(action => !Object.hasOwn(defaults, action))) {
    throw new Error('Invalid keyboard bindings');
  }
  const result = {...defaults, ...keys};
  const assigned = new Set();
  for (const [action, codes] of Object.entries(result)) {
    if (!Array.isArray(codes)) throw new Error('Expected an array of key codes for ' + action);
    for (const code of codes) {
      if (!Number.isInteger(code) || code < 1 || code > 255 || assigned.has(code)) {
        throw new Error('Invalid or duplicate key code for ' + action);
      }
      assigned.add(code);
    }
    result[action] = codes.slice();
  }
  return result;
}

function axis(value, deadZone) {
  if (!Number.isFinite(value) || Math.abs(value) <= deadZone) return 0;
  return Math.sign(value) * (Math.min(Math.abs(value), 1) - deadZone) / (1 - deadZone);
}

function digital(negative, positive, analog) {
  // Held directions take priority over a drifting stick. Opposites cancel.
  return negative || positive ? Number(positive) - Number(negative) : analog;
}

// Snapshot a standard Gamepad during ioJoystick::PollAll. A host can reuse
// the same mutable Gamepad object across frames or return null on disconnect.
function readPad(pad, deadZone) {
  if (!pad || pad.connected === false || pad.mapping !== 'standard') return neutral;
  function button(index) {
    const button = pad.buttons?.[index];
    const value = typeof button === 'number' ? button : button?.value ?? Number(button?.pressed === true);
    return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0;
  }
  return {
    steering: digital(button(14) >= 0.5, button(15) >= 0.5, axis(pad.axes?.[0], deadZone)),
    throttle: Math.max(button(7), button(12)),
    brakes: Math.max(button(6), button(13)),
    handBrake: button(0),
    camPan: axis(pad.axes?.[2], deadZone),
  };
}

// One sample per frame, after ioEventQueue::Pop has applied all key changes.
// The owning frame retains the single source of held keys, including aliases.
export function createControls({keys = {}, deadZone = 0.15} = {}) {
  if (!Number.isFinite(deadZone) || deadZone < 0 || deadZone >= 1) throw new Error('Invalid dead zone');
  const codes = bindings(keys);
  let pad = neutral, current = neutral;
  function poll(gamepad) {
    pad = readPad(gamepad, deadZone);
  }
  function update(held) {
    const down = action => codes[action].some(code => held.has(code));
    current = Object.freeze({
      steering: digital(down('left'), down('right'), pad.steering),
      throttle: down('throttle') ? 1 : pad.throttle,
      brakes: down('brakes') ? 1 : pad.brakes,
      handBrake: down('handBrake') ? 1 : pad.handBrake,
      camPan: digital(down('panLeft'), down('panRight'), pad.camPan),
    });
    pad = neutral;
  }
  function clear() { current = pad = neutral; }
  return Object.freeze({poll, update, clear, read: () => current});
}
