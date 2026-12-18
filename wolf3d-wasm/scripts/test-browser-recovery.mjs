#!/usr/bin/env node
// Exercise the actual adapter, shared bootstrap and persistence logic. Fake
// only the browser, native bindings, owner-data and filesystem operations.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const web = process.env.WOLF4SDL_TEST_SITE || path.join(root, 'web');
const shared = process.env.WOLF4SDL_TEST_SITE ? path.join(web, 'shared-shell') :
  path.join(process.env.WASM_FRAMEWORK_DIR || '/home/ted/Development/wasm-game-framework', 'dist');
const framework = createRequire(import.meta.url)(path.join(shared, 'wasm-game-framework.js'));
const bootstrap = fs.readFileSync(path.join(shared, 'wasm-game-bootstrap.js'), 'utf8');
const adapter = fs.readFileSync(path.join(web, 'game-adapter.js'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game.json'), 'utf8'));
const data = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game-data.json'), 'utf8'));

async function fixture(variant, fault) {
  const nodes = new Map(), reload = new Set();
  const app = {state: 'launcher', loads: 0, starts: 0, reloads: 0, writes: [], reload};
  const element = id => {
    const handlers = new Map();
    return {
      id, hidden: false, disabled: false, attributes: {}, textContent: '', style: {},
      addEventListener(type, fn) { handlers.set(type, fn); },
      send(type) { return handlers.get(type)({preventDefault() {}}); },
      appendChild() {}, setAttribute(k,v) { this.attributes[k] = v; },
      removeAttribute(k) { delete this.attributes[k]; }, focus() {},
      before(node) { reload.add(node); }, remove() { reload.delete(this); }
    };
  };
  const get = id => {
    if (!nodes.has(id)) nodes.set(id, element(id));
    return nodes.get(id);
  };
  app.get = get;
  const shell = {
    preferences: {save: () => ({}), values: () => ({targetFps:70})},
    resize() {}, resumeAudio() {}, engineState: () => app.state,
    setEngineState(state, options) {
      app.state = state;
      app.hooks.onEngineStateChange({state, ...options});
    },
    showLoading() { shell.setEngineState('loading'); get('launcher').hidden = true; },
    showLauncher() { shell.setEngineState('launcher'); get('launcher').hidden = false; },
    showRuntime() { get('launcher').hidden = true; }
  };
  const idbfs = {};
  let mounted;
  const FS = {
    filesystems: {IDBFS:idbfs}, mkdirTree() {},
    mount(type, options, mountpoint) {
      assert.equal(mountpoint, '/persistent/wolf4sdl/' + variant);
      if (mounted) throw {errno:10};
      mounted = {type, mountpoint};
    },
    lookupPath(path, opts) {
      assert.equal(path, mounted.mountpoint);
      assert.equal(opts.follow_mount, false);
      return {node:{mounted}};
    },
    syncfs(populate, done) {
      app.writes.push(populate ? 'restore' : 'save');
      done(fault === 'restore' && app.writes.length === 1 ? new Error('Restore failed') : undefined);
    }
  };
  function appendChild(node) {
    if (node.src !== '/' + variant + '.js') return node.onload?.();
    if (++app.loads === 1 && fault === 'network') return node.onerror();
    const engine = env.Module;
    Object.assign(engine, {
      FS, callMain() {
        app.starts++;
        if (fault === 'main') throw new Error('Main failed');
      },
      _WolfWasm_BrowserRuntimeState() {
        if (fault === 'read') throw new Error('State unavailable');
        return fault === 'native' ? 7 : 1;
      },
      _WolfWasm_BrowserContinue() {}, _WolfWasm_BrowserPresentedFrames: () => 0,
      _WolfWasm_BrowserFrameRate(fps) {
        if (fault === 'fps') throw new Error('Frame target unavailable');
        return fps;
      },
      _WolfWasm_BrowserControllerFrame() {},
      _WolfWasm_BrowserControllerKey() {}, _WolfWasm_BrowserMenuPointer() {}
    });
    if (fault === 'stale') delete engine._WolfWasm_BrowserFrameRate;
    if (fault === 'state') delete engine._WolfWasm_BrowserRuntimeState;
    node.onload();
    if (fault === 'abort') return engine.onAbort('Startup abort');
    if (fault === 'worker') return engine.printErr('worker sent an error! startup');
    engine.onRuntimeInitialized();
  }
  const env = {
    WASM_GAME_VARIANT: variant, URL, URLSearchParams, navigator:{}, console,
    location: {search:'', href:'https://local.invalid/', reload() { app.reloads++; }},
    addEventListener() {}, clearInterval() {}, setInterval(callback) { app.poll = callback; return 1; },
    document: {
      getElementById: get, createElement: element, querySelector: () => null, head: {appendChild},
      documentElement: {dataset:{}, style:{setProperty() {}}}, createTextNode: text => ({text}),
      addEventListener() {}
    },
    fetch: async url => ({ok:true, json: () => url.endsWith('data.json') ? data : manifest}),
    WasmGameFramework: {
      ...framework, publicUrl: value => value, configure(hooks) { app.hooks = hooks; return shell; },
      requireCapabilities: () => ({supported:true}), createOwnerDataSet: policy => policy,
      createPasswordClient: () => ({status: async () => ({required:false})}),
      createContainerDataClient: () => ({applyGate: async () => ({ready:true}), load: async () => ({entries:[]})}),
      mountOwnerFiles: async () => {},
      createPersistenceManager: options => framework.createPersistenceManager({...options, intervalMs:0})
    }
  };
  env.window = env;
  vm.createContext(env);
  vm.runInContext(adapter, env);
  vm.runInContext(bootstrap, env);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(get('play').disabled, false, get('error').textContent);
  app.play = () => get('launcher-form').send('submit');
  app.abort = () => env.Module.onAbort('Runtime abort');
  return app;
}

for (const variant of ['wolf3d','spear']) {
  for (const fault of ['network','restore','stale','state','abort','worker','main','native','read','fps']) {
    test(variant + ' startup ' + fault, async () => {
      const app = await fixture(variant, fault);
      await app.play();
      if (fault === 'network' || fault === 'restore') {
        assert.equal(app.state, 'launcher');
        assert.equal(app.reload.size, 0);
        assert.equal(app.starts, 0);
        await app.play();
        assert.equal(app.state, 'menu', app.get('error').textContent);
        assert.equal(app.loads, fault === 'network' ? 2 : 1);
        assert.deepEqual(app.writes, fault === 'restore' ? ['restore','restore'] : ['restore']);
        assert.equal(app.starts, 1);
        app.abort();
      }
      assert.equal(app.state, 'crashed', app.get('error').textContent);
      assert.equal(app.reload.size, 1);
      assert.equal(app.get('play').disabled, true);
      assert.match(app.get('loading-status').textContent, /Reload/);
      const previous = [app.loads, app.starts];
      await app.play();
      assert.deepEqual([app.loads,app.starts], previous);
      const [button] = app.reload;
      button.send('click');
      button.send('click');
      assert.equal(app.reloads, 1);
      assert(!app.writes.includes('save'));
    });
  }
}
