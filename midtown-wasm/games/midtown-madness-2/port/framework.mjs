import {installInspector} from './inspector.mjs';

const widths = {high: 1280, balanced: 960, low: 640};
const profiles = Object.keys(widths);

// The monitor counts actual completed scene draws. Quality and gameplay
// clocks are deliberately independent of the browser's display cadence.
export function createHost(context, instruments) {
  const canvas = context.elements.canvas;
  let engine = 'menu', frames = 0, gamepad = null, fps = 60, name = '';
  let active = false, ceiling = 960, width = 960, viewport = Infinity, deadline;
  function resize(detail) {
    if (detail?.cssWidth > 0) viewport = detail.cssWidth;
    // Never clear a frozen frame on pause or finish.
    if (!active) return;
    const size = Math.max(16, Math.min(width, Math.floor(viewport / 16) * 16));
    if (canvas.width !== size) canvas.width = size;
    if (canvas.height !== size * 9 / 16) canvas.height = size * 9 / 16;
  }
  let quality;
  function preferences(values) {
    fps = [30, 60, 120].includes(values.targetFps) ? values.targetFps : 60;
    name = String(values.playerName || 'Driver').slice(0, 32);
    if (values.controller === 'disabled') gamepad = null;
    width = ceiling = widths[values.qualityProfile] || widths.balanced;
    deadline = undefined;
    quality?.stop();
    quality = context.framework.createQualityController({
      profiles: profiles.filter(key => widths[key] <= ceiling),
      getFrameCount: () => frames, targetFps: fps, enabled: !!values.dynamicQuality,
      apply(profile) {
        width = widths[profile];
        resize();
      },
    });
    if (active) quality.start();
    resize();
  }
  function state(next) {
    if (engine === next) return;
    engine = next;
    context.setEngineState(next);
  }
  preferences(context.preferences.values());
  return {
    state, resize, preferences,
    get engine() { return engine; },
    get driver() { return name; },
    get resolution() { return width; },
    controller(pad) { gamepad = pad ?? null; },
    readGamepad() { return gamepad; },
    driving(value) {
      instruments.toggleAttribute('data-driving', value);
      if (value) instruments.scrollTop = 0;
    },
    running(value) {
      active = value;
      deadline = undefined;
      if (value) {
        resize();
        quality.start();
      } else quality.stop();
    },
    ready(time) {
      const period = 1000 / fps;
      if (deadline !== undefined && time < deadline - .1) return false;
      deadline = deadline === undefined || time >= deadline + period ? time + period : deadline + period;
      return true;
    },
    presented() { ++frames; },
  };
}

export async function mount(context) {
  const {runtime, canvas} = context.elements;
  const response = await fetch(context.framework.publicUrl('/instruments.html'), {cache: 'no-store'});
  if (!response.ok) throw new Error('Could not load Street Trials controls');
  const fragment = await response.text();
  if (!fragment.includes('id="instruments"') || /<(?:html|script)\b/i.test(fragment)) {
    throw new Error('Expected the Street Trials instrument panel');
  }
  const root = runtime.shadowRoot || runtime.attachShadow({mode: 'open'});
  root.innerHTML = fragment;
  const page = runtime.ownerDocument;
  const host = createHost(context, root.querySelector('#instruments'));
  // A named slot keeps the sole WebGL canvas in the shell's light DOM. The
  // controls and map stay isolated from launcher styles and element IDs.
  canvas.slot = 'renderer';
  canvas.setAttribute('aria-label', 'Perspective driving view');
  const panel = installInspector({
    defaultView: page.defaultView,
    querySelector: selector => selector === '#perspective' ? canvas : root.querySelector(selector),
    querySelectorAll: selector => root.querySelectorAll(selector),
    createElement: tag => page.createElement(tag),
    addEventListener: (...args) => page.addEventListener(...args),
    hasFocus: () => page.hasFocus(),
    get hidden() { return page.hidden; },
  }, host);
  context.showRuntime('menu');
  host.resize(context.shell.resize());
  return {host, panel};
}
