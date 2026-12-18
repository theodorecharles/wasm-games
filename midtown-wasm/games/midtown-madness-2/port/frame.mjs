import createMM2Frame from './mm2-frame.mjs';
import { createControls } from './controls.mjs';

const phases = ['clock', 'poll', 'manage', 'events', 'audio', 'update', 'beginFrame', 'clear',
  'background', 'beginScene', 'camera', 'draw', 'endScene', 'foreground', 'endFrame'];
const eventTypes = ['move', 'leftdown', 'leftup', 'rightdown', 'rightup',
  'middledown', 'middleup', 'keydown', 'char', 'keyup'];

// One instance owns its event ring, scene root and transform. A caller can
// schedule step() with requestAnimationFrame or an offline test clock.
// An optional pollGamepad(time) hook supplies a standard Gamepad or null.
// controls() exposes one immutable sample for the events and update hooks.
export async function createFrame(hooks = {}, inputOptions = {}) {
  const controls = createControls(inputOptions);
  const module = await createMM2Frame();
  const buffer = module._mm2_buffer() / 4;
  let stepping = false, running = false, time = 0, failure;
  const held = new Set();
  function clearInput() {
    module._mm2_clear_input();
    held.clear();
    controls.clear();
  }
  function begin() {
    if (stepping) throw new Error('Cannot restart an active OpenMM2 frame');
    held.clear();
    controls.clear();
    if (!module._mm2_begin(Number(!!(hooks.poll || hooks.pollGamepad)))) {
      throw new Error('Unable to attach the OpenMM2 frame node');
    }
    running = true;
  }
  function accept(code) {
    if (code < 0) {
      // A dropped key-up must never leave a latched control.
      clearInput();
      throw new Error('OpenMM2 event queue full');
    }
    return code === 1;
  }
  function key(code, down) {
    if (typeof code !== 'string' || !/^[a-zA-Z0-9]{1,24}$/.test(code)) return false;
    return accept(module.ccall('mm2_key', 'number', ['string', 'number'], [code, Number(!!down)]));
  }
  function pointer(x, y, button = 0, down = false) {
    if (![x, y].every(n => Number.isFinite(n) && Math.abs(n) <= 0x7fffffff) ||
        !Number.isInteger(button) || button < 0 || button > 3) return false;
    return accept(module._mm2_pointer(Math.round(x), Math.round(y), button, Number(!!down)));
  }
  function dispatch(index) {
    const phase = phases[index];
    if (phase === 'events') {
      const events = [];
      for (let p; (p = module._mm2_pop());) {
        const [type, x, y, code] = module.HEAP32.subarray(p / 4, p / 4 + 4);
        if (type === 7) held.add(code);
        if (type === 9) held.delete(code);
        events.push({type: eventTypes[type], x, y, code});
      }
      controls.update(held);
      hooks.events?.(events, time);
    } else {
      if (phase === 'poll') controls.poll(hooks.pollGamepad?.(time));
      hooks[phase]?.(time);
    }
  }
  // Never unwind a JS exception across the native update traversal. Let
  // the frame return normally before reporting an error to the caller.
  module.mm2Stage = index => {
    if (failure) return;
    try { dispatch(index); }
    catch (error) { failure = {error}; }
  };
  function step(timestamp, {draw = true, quit = false} = {}) {
    if (stepping) throw new Error('Cannot re-enter an active OpenMM2 frame');
    if (!running) return false;
    if (!Number.isFinite(timestamp)) throw new Error('Invalid frame timestamp');
    time = timestamp;
    failure = null;
    stepping = true;
    try {
      running = !!module._mm2_step(+!!draw, +!!quit);
      if (!running || failure) clearInput();
      if (failure) throw failure.error;
      return running;
    } finally {
      stepping = false;
    }
  }
  function setPose(matrix) {
    if (matrix?.length !== 12) throw new Error('Expected a 3x4 world transform');
    module.HEAPF32.set(matrix, buffer);
    if (!module._mm2_pose()) throw new Error('Invalid world transform');
  }
  function worldPoint(x, y, z) {
    if (!module._mm2_world_point(x, y, z)) throw new Error('Invalid point or inactive frame');
    return module.HEAPF32.slice(buffer, buffer + 3);
  }
  begin();
  return Object.freeze({begin, key, pointer, step, clearInput, controls: controls.read,
    isHeld: code => held.has(code), setPose, worldPoint});
}
