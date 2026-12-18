// The shared framework owns pointer lock, device selection and gamepad polling.
const defaults = {
  forward: ['KeyW', 'ArrowUp'], backward: ['KeyS', 'ArrowDown'],
  left: ['KeyA'], right: ['KeyD'],
  turnLeft: ['ArrowLeft'], turnRight: ['ArrowRight'],
  lookUp: ['PageUp'], lookDown: ['PageDown'],
  up: ['Space'], down: ['KeyC', 'ControlLeft', 'ControlRight'],
  run: ['ShiftLeft', 'ShiftRight'], activate: ['KeyE'], save: ['F6'], load: ['F9']
};
const menuDirection = {forward: 'up', backward: 'down', left: 'left', right: 'right',
  turnLeft: 'left', turnRight: 'right'};
const legacyOrder = ['forward', 'backward', 'right', 'left'];
const controllerEvent = 'wasm-game-framework-controller-';
const clean = v => Number.isFinite(v) ? v : 0;
const clamp = v => Math.max(-1, Math.min(1, clean(v)));
const idle = () => ({forward: 0, right: 0, up: 0, yaw: 0, pitch: 0, run: false});

function keyMap(bindings) {
  const map = new Map();
  const specified = new Set();
  for (const name of Object.keys(defaults)) {
    const binding = Array.isArray(bindings) ? bindings[legacyOrder.indexOf(name)] : bindings?.[name];
    const codes = Array.isArray(binding) ? binding : [binding];
    for (const code of codes) {
      if (typeof code !== 'string' || !/^[A-Za-z][A-Za-z0-9]*$/.test(code) || map.has(code)) continue;
      map.set(code, name);
      specified.add(name);
    }
  }
  // Explicit rebindings win over defaults, including E for movement.
  for (const [name, codes] of Object.entries(defaults)) {
    for (const code of codes) {
      if (specified.has(name) && !code.startsWith('Arrow')) continue;
      if (!map.has(code)) map.set(code, name);
    }
  }
  return map;
}

function stick(axes, index) {
  const x = clamp(axes?.[index]), y = -clamp(axes?.[index + 1]);
  const radius = Math.hypot(x, y);
  if (radius <= .18) return [0, 0];
  const scale = Math.min(1, (radius - .18) / .82) / radius;
  return [x * scale, y * scale];
}

function pressedButtons(buttons) {
  let bits = 0;
  for (let i = 0; i < 16; ++i) {
    const b = buttons?.[i];
    if (b?.pressed || clean(b?.value ?? b) >= .5) bits |= 1 << i;
  }
  return bits;
}

export function createControls({canvas, host = globalThis, bindings, isPopup = () => false, onAction = () => {}, onGesture = () => {}}) {
  const doc = canvas.ownerDocument ?? host.document;
  const listeners = [];
  const held = new Set(), taps = new Set();
  let keys = keyMap(bindings);
  let playing = false, disposed = false, blurred = false;
  let dx = 0, dy = 0;
  let device = null, previous = 0, buttons = 0, padTaps = 0, suppressed = 0;
  let move = [0, 0], look = [0, 0], suppressMove = false, suppressLook = false;
  let direction = null, nextRepeat = 0, repeatEvent;
  let locked = doc?.pointerLockElement === canvas;

  function listen(target, name, callback) {
    if (!target?.addEventListener) return;
    target.addEventListener(name, callback);
    listeners.push(() => target.removeEventListener(name, callback));
  }
  function active() {
    const el = doc?.activeElement;
    return !disposed && !blurred && !doc?.hidden &&
      (!el || el === canvas || el === doc.body || el === doc.documentElement);
  }
  function clearPad(disconnect) {
    // A held confirm must not become a swim command when the menu closes.
    suppressed = disconnect ? 0 : previous;
    suppressMove = !disconnect && (suppressMove || move[0] !== 0 || move[1] !== 0);
    suppressLook = !disconnect && (suppressLook || look[0] !== 0 || look[1] !== 0);
    if (disconnect) { previous = 0; device = null; }
    buttons = padTaps = 0;
    move = look = [0, 0];
    direction = repeatEvent = null;
    nextRepeat = 0;
  }
  function reset() {
    held.clear();
    taps.clear();
    dx = dy = 0;
    clearPad(false);
  }
  function keydown(event) {
    const {code, target} = event;
    // The framework already prevents Space and arrows from scrolling during capture.
    const captured = playing && doc?.pointerLockElement === canvas;
    if (!active() || (event.defaultPrevented && !captured) || event.isComposing || event.metaKey || event.altKey ||
        (event.ctrlKey && code !== 'ControlLeft' && code !== 'ControlRight') ||
        (target && target !== host && target !== canvas && target !== doc && target !== doc?.body)) return;
    const command = keys.get(code);
    let action;
    if (code === 'Escape' || code === 'Backspace') action = playing ? 'pause' : 'back';
    else if (!playing && ['Enter','NumpadEnter','Space'].includes(code)) action = 'accept';
    else if (command === 'load' || command === 'save' || ((playing || isPopup()) && command === 'activate')) action = command;
    else if (!playing) action = menuDirection[command];
    if (!action && (!playing || !command)) return;
    event.preventDefault();
    if (event.repeat || held.has(code)) {
      if (event.repeat && !playing && held.has(code) && action && menuDirection[command] === action) onAction(action, event);
      return;
    }
    held.add(code);
    if (event.isTrusted) onGesture(event);
    if (action) onAction(action, event);
    else taps.add(code); // Preserve short taps that end before the next rendered frame.
  }
  function pointerDown(event) {
    if (!active() || event.button !== 0 || event.isPrimary === false || event.defaultPrevented) return;
    if (event.isTrusted) onGesture(event);
    if (playing && doc?.pointerLockElement === canvas) onAction('activate', event);
  }
  function mousemove(event) {
    if (!active() || !playing || doc?.pointerLockElement !== canvas) return;
    dx += clean(event.movementX);
    dy += clean(event.movementY);
  }
  function controllerFrame(event) {
    const detail = event.detail, pad = detail?.gamepad;
    if (!pad || detail.selection === 'disabled' || detail.mode === 'disabled' || pad.connected === false) return clearPad(true);
    if (!active()) return clearPad(false);
    const key = String(pad.index) + '/' + (pad.key ?? pad.id ?? '');
    if (device !== key) clearPad(true);
    device = key;
    const raw = pressedButtons(pad.buttons);
    suppressed &= raw;
    buttons = raw & ~suppressed;
    const edges = buttons & ~previous;
    previous = raw;
    move = stick(pad.axes, 0);
    look = stick(pad.axes, 2);
    if (!move[0] && !move[1]) suppressMove = false;
    if (!look[0] && !look[1]) suppressLook = false;
    if (suppressMove) move = [0, 0];
    if (suppressLook) look = [0, 0];
    const edge = i => Boolean(edges & (1 << i));
    if (playing) {
      padTaps |= edges;
      const action = edge(9) ? 'pause' : edge(2) ? 'activate' : edge(3) ? 'save' : edge(8) ? 'load' : null;
      if (action) onAction(action, event);
      return;
    }
    const action = edge(1) || edge(9) ? 'back' : edge(0) || (isPopup() && edge(2)) ? 'accept' :
      edge(3) ? 'save' : edge(8) ? 'load' : null;
    const [x,y] = movement(buttons);
    const threshold = direction ? .38 : .55;
    const next = Math.max(Math.abs(x), Math.abs(y)) < threshold ? null :
      Math.abs(x) > Math.abs(y) ? (x > 0 ? 'right' : 'left') : (y > 0 ? 'up' : 'down');
    const changed = next !== direction;
    direction = next;
    repeatEvent = event;
    if (changed || action) nextRepeat = .38;
    if (action || (changed && next)) onAction(action || next, event);
  }
  function movement(bits) {
    const x = clamp(move[0] + ((bits >> 15) & 1) - ((bits >> 14) & 1));
    const y = clamp(move[1] + ((bits >> 12) & 1) - ((bits >> 13) & 1));
    return [x,y];
  }
  function sample(dt) {
    const seconds = Math.min(.1, Math.max(0, clean(dt)));
    if (!active()) { reset(); return idle(); }
    if (!playing) {
      if (direction && (nextRepeat -= seconds) <= 0) {
        nextRepeat = .12;
        onAction(direction, repeatEvent);
      }
      return idle();
    }
    const down = name => {
      for (const code of held) if (keys.get(code) === name) return 1;
      for (const code of taps) if (keys.get(code) === name) return 1;
      return 0;
    };
    const bits = buttons | padTaps;
    const [x,y] = movement(bits);
    const forward = clamp(y + down('forward') - down('backward'));
    const right = clamp(x + down('right') - down('left'));
    const length = Math.max(1, Math.hypot(right, forward));
    const run = Boolean(down('run') || (bits & (1 << 10)));
    // GameClientShell::CalculateCameraRotation uses rad/s for digital
    // turning and looking. The preview uses positive pitch for looking up.
    const turn = (down('turnRight') - down('turnLeft')) * (run ? 2.3 : 1.5);
    const tilt = (down('lookUp') - down('lookDown')) * 2.5;
    const result = {
      forward: forward / length, right: right / length,
      up: clamp(down('up') - down('down') + (bits & 1) - ((bits >> 1) & 1)),
      yaw: dx * .0025 + look[0] * seconds * 2.6 + turn * seconds,
      pitch: -dy * .0025 + look[1] * seconds * 2 + tilt * seconds || 0,
      run
    };
    // The first frame after a switch has dt=0. Look is applied even
    // then, but movement waits for the first positive time step.
    if (seconds > 0) {
      taps.clear();
      padTaps = 0;
    }
    dx = dy = 0;
    return result;
  }

  listen(host, 'keydown', keydown);
  listen(host, 'keyup', event => held.delete(event.code));
  listen(host, 'blur', () => { blurred = true; reset(); });
  listen(host, 'focus', () => { blurred = false; });
  listen(canvas, 'blur', reset);
  listen(canvas, host.PointerEvent ? 'pointerdown' : 'mousedown', pointerDown);
  listen(canvas, 'mousemove', mousemove);
  listen(doc, 'visibilitychange', reset);
  listen(doc, 'pointerlockchange', () => {
    const now = doc.pointerLockElement === canvas;
    if (locked && !now) reset();
    locked = now;
  });
  listen(host, controllerEvent + 'frame', controllerFrame);
  listen(host, controllerEvent + 'change', event => {
    if (event.detail?.activeIndex == null || event.detail?.selection === 'disabled') clearPad(true);
  });

  function shortcut(name) {
    for (const [code, action] of keys) {
      if (action !== name || code === 'Escape' || code === 'Backspace') continue;
      if (!playing && ['Enter','NumpadEnter','Space'].includes(code)) continue;
      return code.replace(/^(Key|Digit)/, '');
    }
    return '';
  }

  return Object.freeze({
    sample, reset, shortcut,
    activateKey() {
      return shortcut('activate') || (doc?.pointerLockElement === canvas ? 'Click' : '');
    },
    setBindings(next) { reset(); keys = keyMap(next); },
    setGameplay(value) {
      if (playing !== Boolean(value)) { playing = Boolean(value); reset(); }
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      for (const remove of listeners) remove();
      reset();
      clearPad(true);
    }
  });
}
