'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const game = require('../web/wasm-game.json');
const shell = file => fs.readFileSync(path.join(__dirname, '../.generated/shared-shell', file), 'utf8');

async function launcher(storage, search = '') {
  const fields = {};
  const element = () => ({
    options: [], textContent: '', hidden: true, style: { setProperty() {} }, dataset: {},
    setAttribute() {}, addEventListener() {},
    appendChild(child) {
      this.options.push(child);
      if (child.selected) this.value = child.value;
    }
  });
  const location = new URL('https://localhost/wolfet/' + search);
  const context = vm.createContext({
    URL, URLSearchParams, location, navigator: {},
    document: {
      getElementById: id => fields[id] ||= element(), head: element(), documentElement: element(),
      createElement: element, addEventListener() {}, querySelector() { return null; }
    },
    localStorage: {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value)
    },
    fetch: async url => {
      assert.equal(url, '/wasm-game.json');
      return { ok: true, json: () => game };
    }
  });
  vm.runInContext(shell('wasm-game-framework.js'), context);
  const framework = context.WasmGameFramework;
  let preferences;
  // Exercise bootstrap's real launcher fields, versioned keys, defaults, and
  // overrides. The fake document never executes appended adapter scripts.
  context.WasmGameFramework = {
    ...framework,
    createContainerDataClient() {}, createPersistenceManager() {},
    createPasswordClient: () => ({ status: async () => ({ required: false }) }),
    configure(config) {
      preferences = framework.createPreferences(config.preferences);
      return { preferences };
    }
  };
  vm.runInContext(shell('wasm-game-bootstrap.js'), context);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(preferences, fields.error?.textContent);
  return { fields, preferences };
}

test('controller auto-detection is visible on first launch without overwriting an old disabled choice', async () => {
  const storage = new Map();
  const fresh = await launcher(storage);
  assert.equal(fresh.preferences.values().controller, 'auto');
  assert.equal(fresh.fields['controller-row'].hidden, false);
  const legacyKey = 'wasm-game-preferences:wolfet';
  const oldValue = JSON.stringify({ controller: 'disabled', playerName: 'Existing' });
  storage.set(legacyKey, oldValue);
  const old = await launcher(storage);
  assert.equal(old.preferences.values().controller, 'disabled');
  assert.equal(old.preferences.values().playerName, 'Existing');
  assert.equal(old.fields['controller-row'].hidden, false);
  assert.match(old.fields['controller-mode'].textContent, /auto-detect/i);
  assert.ok(old.fields['game-controller'].options.some(option => option.value === 'auto'));
  assert.equal(storage.size, 1);
  assert.equal(storage.get(legacyKey), oldValue);
  old.fields['game-controller'].value = 'auto';
  old.preferences.save();
  assert.equal((await launcher(storage)).preferences.values().controller, 'auto');
  assert.equal(storage.get(legacyKey), oldValue);
});

test('explicit controller selections, including disconnected devices, survive reload', async () => {
  const storage = new Map();
  const { preferences } = await launcher(storage);
  for (const controller of ['disabled', 'device:1234abcd']) {
    const saved = JSON.stringify({ controller });
    storage.set(preferences.storageKey, saved);
    const restored = await launcher(storage);
    assert.equal(restored.preferences.values().controller, controller);
    assert.equal(restored.fields['controller-row'].hidden, false);
    const launch = await launcher(storage, '?wgGame=wolfet&wgController=auto');
    assert.equal(launch.preferences.values().controller, 'auto');
    assert.equal(storage.get(preferences.storageKey), saved);
  }
});
