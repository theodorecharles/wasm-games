import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';

const source = pathToFileURL(process.argv[2]);
const {createHost} = await import(source);
const fragment = await readFile(new URL('instruments.html', source), 'utf8');
assert.doesNotMatch(fragment, /<(?:html|script)\b|id="perspective"/i);
assert.match(fragment, /<slot name="renderer">/);
const events = [], elements = new Map();
const element = () => ({
  addEventListener(name, fn) { this[name] = fn; },
  getContext() { return null; },
  setAttribute(name, value) { this[name] = value; },
  toggleAttribute(name, value) { this[name] = value; },
  append() {}, replaceChildren() {}, style: {}, dataset: {}, children: [],
});
const page = {...element(), createElement: element, defaultView: {...element(), cancelAnimationFrame() {}}, hasFocus: () => true};
for (const [, id] of fragment.matchAll(/\bid="(\w+)"/g)) {
  assert(!elements.has(id));
  elements.set(id, {...element(), ownerDocument: page});
}
const root = {querySelector: sel => elements.get(sel.slice(1)), querySelectorAll: () => []};
const runtime = {ownerDocument: page, attachShadow() { this.shadowRoot = root; return root; }};
let controls, starting = 0, stopping = 0;
const preferences = {qualityProfile: 'balanced', playerName: 'Driver', controller: 'auto', targetFps: 60, dynamicQuality: true};
const canvas = {...element(), width: 960, height: 540};
const context = {
  framework: {
    createQualityController(options) {
      controls = options;
      return {start() { starting++; }, stop() { stopping++; }};
    },
    publicUrl: url => '/private' + url,
  },
  elements: {runtime, canvas}, shell: {resize: () => ({cssWidth: 1110})},
  preferences: {values: () => preferences},
  showRuntime: state => events.push(state), setEngineState: state => events.push(state),
};
const instruments = elements.get('instruments');
const host = createHost(context, instruments);
assert.equal(host.engine, 'menu');
assert.equal(host.driver, 'Driver');
assert.deepEqual(controls.profiles, ['balanced', 'low']);
host.driving(true);
assert(instruments['data-driving']);
host.running(true);
assert.equal(starting, 1);
host.resize({cssWidth: 755});
assert.deepEqual([canvas.width, canvas.height], [752, 423]);
host.state('gameplay');
host.state('gameplay');
assert.deepEqual(events, ['gameplay']);
assert.equal(controls.getFrameCount(), 0);
for (let i = 0; i < 144; ++i) if (host.ready(i * 1000 / 144)) host.presented();
assert.equal(controls.getFrameCount(), 60);
controls.apply('low');
assert.equal(canvas.width, 640);
host.running(false);
assert.equal(stopping, 1);
host.resize({cssWidth: 320});
assert.equal(canvas.width, 640, 'paused render retained');
host.running(true);
assert.equal(canvas.width, 320);
host.controller({mapping: 'standard'});
assert.equal(host.readGamepad().mapping, 'standard');
host.preferences({...preferences, qualityProfile: 'high', targetFps: 30, controller: 'disabled'});
assert.equal(host.readGamepad(), null);
assert.deepEqual(controls.profiles, ['high', 'balanced', 'low']);
assert.equal(controls.targetFps, 30);
host.resize({cssWidth: 1920});
assert.equal(canvas.width, 1280);
assert(host.ready(1000));
assert(!host.ready(1020));
host.running(false);
host.driving(false);
assert(!instruments['data-driving']);

await import(new URL('game-adapter.js', source));
const adapter = globalThis.WasmGameAdapter;
events.length = 0;
let requests = 0;
globalThis.fetch = async (path, options) => {
  assert.equal(path, '/private/instruments.html');
  assert.equal(options.cache, 'no-store');
  return {ok: ++requests > 1, text: () => fragment};
};
await assert.rejects(adapter.start(context), /controls/);
assert(!runtime.shadowRoot);
const first = adapter.start(context);
assert.equal(first, adapter.start(context));
await first;
assert.equal(requests, 2);
assert.equal(runtime.shadowRoot.innerHTML, fragment);
assert.equal(canvas.slot, 'renderer');
assert.equal(adapter.readEngineState(), 'menu');
assert.deepEqual(events, ['menu']);
adapter.resize({cssWidth: 512});
adapter.controllerFrame({gamepad: {index: 1, mapping: 'standard'}});
adapter.controllerChanged({activeIndex: null});
adapter.preferencesChanged({...preferences, targetFps: 120});
assert.equal(controls.targetFps, 120);
adapter.contextLost();
adapter.contextRestored();
const picker = elements.get('archive');
picker.files = [{}];
await picker.change();
assert.deepEqual(events, ['menu', 'loading', 'menu']);
assert.equal(elements.get('status').dataset.error, 'true');
assert.equal(adapter.readEngineState(), 'menu');
console.log('Framework mount, retry, controller, resize, frame limits, quality and error recovery passed.');
