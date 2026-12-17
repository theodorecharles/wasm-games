import { fileURLToPath } from 'node:url';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import regressions from './adapter-regressions.js';

const source = fs.readFileSync(new URL('../web/game-adapter.js', import.meta.url), 'utf8');
const framework = createRequire(import.meta.url)((process.env.WASM_FRAMEWORK_DIR ||
  process.env.WASM_GAME_FRAMEWORK_ROOT || fileURLToPath(new URL('../../../wasm-game-framework', import.meta.url))) + '/dist/wasm-game-framework.js');

function policyFixture(indexOverrides = {}, payload = 'gameinfo') {
  const version = 'steam-legacy-loose-v1';
  const files = [{ key: 'hl2-gameinfo.txt', name: 'gameinfo.txt', path: 'hl2/gameinfo.txt', size: 8, required: true }];
  const policy = { variants: { hl2: { version, namespace: 'source-hl2', files } } };
  const revision = 'a'.repeat(64);
  const index = { variant: 'hl2', revision,
    policySha256: { 'hl2/gameinfo.txt': createHash('sha256').update('gameinfo').digest('hex') },
    ...indexOverrides };
  const app = regressions.fixture(source, policy, { index, recipe: version,
    owner: { 'hl2/gameinfo.txt': 'gameinfo', 'hl2/cfg/default.cfg': 'bindings' } });
  app.context.framework.createOwnerDataSet = framework.createOwnerDataSet;
  app.context.dataClient = { async load(set, options) {
    assert.equal(set.cache.version, version + '-hl2-' + index.revision);
    assert.equal(options.persist, false);
    app.loads = (app.loads || 0) + 1;
    return set.load(() => {
      app.downloads = (app.downloads || 0) + 1;
      return Object.defineProperty(new Blob([payload]), 'name', { value: 'gameinfo.txt' });
    }, options);
  }};
  return app;
}

test('framework loads only the revision-scoped metadata and avoids a second eager fetch', async () => {
  const app = policyFixture();
  await app.init(); await app.start();
  assert.equal(app.loads, 1);
  assert.equal(app.downloads, 1);
  assert.deepEqual(app.requests.filter(url => url.startsWith('/owner/')), ['/owner/hl2/cfg/default.cfg?rev=' + 'a'.repeat(64)]);
  const warm = policyFixture();
  await warm.init(); await warm.start();
  assert.equal(warm.downloads, undefined, 'an unchanged revision restores the metadata from the real framework cache');
  const corrupt = policyFixture({ revision: 'b'.repeat(64) }, 'badxxxxx');
  await corrupt.init();
  await assert.rejects(corrupt.start(), /SHA-256/);
  assert.ok(!corrupt.calls.includes('main'));
  assert.equal(corrupt.downloads, 1, 'a replacement with the same size must be downloaded and revalidated');
});

test('mismatched recipe, variant, revision and policy never enter the engine', async () => {
  for (const index of [{ recipe: 'steam-portal-v1' }, { variant: 'portal' }, { revision: 'invalid' }, { policySha256: {} }]) {
    const app = policyFixture(index);
    await app.init();
    await assert.rejects(app.start(), /recipe or variant|revision|metadata/);
    assert.ok(!app.calls.includes('main'));
    assert.equal(app.loads, undefined);
  }
});
function fixture(fetch) {
  const scope = { console, URL, Uint8Array, fetch, setTimeout };
  scope.globalThis = scope;
  const seam = '  global.WasmGameAdapter = Object.freeze({';
  vm.runInNewContext(source.replace(seam, '  global.preloadTest = preloadOwnerFiles;\n' + seam), scope);
  return scope.preloadTest;
}
test('startup preload bounds concurrency, deduplicates files and retains exact bytes', async () => {
  let active = 0, maximum = 0, requests = 0;
  const preload = fixture(async () => {
    requests++; active++; maximum = Math.max(maximum, active);
    await new Promise(resolve => setTimeout(resolve, 1));
    active--;
    return { ok: true, arrayBuffer: async () => Uint8Array.from([1, 2, 3, 4]).buffer };
  });
  const rows = Array.from({ length: 25 }, (_, i) => [`portal/materials/${i}.vtf`, 4]);
  const result = await preload(rows, [...rows, rows[0]]);
  assert.equal(maximum, 8); assert.equal(requests, 25);
  assert.equal(result.size, 25);
  assert.deepEqual([...result.get(rows[0][0])], [1, 2, 3, 4]);
});
test('startup plans reject changed sizes, absent files, private paths and oversized memory before fetching', async () => {
  const preload = fixture(() => { throw Error('Must not fetch'); });
  const rows = [['portal/materials/a.vtf', 4]];
  for (const plan of [[['portal/materials/a.vtf', 5]], [['portal/missing', 4]], [['portal/save/test.sav', 4]]]) {
    await assert.rejects(preload(rows, plan), /Startup-file plan/);
  }
  const large = Array.from({ length: 40 }, (_, i) => [`portal/materials/${i}.vtf`, 15 * 1024 * 1024]);
  await assert.rejects(preload(large, large), /memory limit/);
});
test('short or failed preloads fail visibly instead of mounting incomplete data', async () => {
  const rows = [['portal/materials/a.vtf', 4]];
  await assert.rejects(fixture(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(3) }))(rows, rows), /byte count mismatch/);
  await assert.rejects(fixture(async () => ({ ok: false, status: 503 }))(rows, rows), /HTTP 503/);
});

test('transient startup responses retry with a finite limit', async () => {
  const rows = [['portal/materials/a.vtf', 4]];
  let attempts = 0;
  const loaded = await fixture(async () => ++attempts === 1
    ? { ok: false, status: 502 }
    : { ok: true, arrayBuffer: async () => new ArrayBuffer(4) })(rows, rows);
  assert.equal(attempts, 2); assert.equal(loaded.size, 1);
  attempts = 0;
  await assert.rejects(fixture(async () => { attempts++; return { ok: false, status: 503 }; })(rows, rows), /HTTP 503/);
  assert.equal(attempts, 3);
});

const transferRecipes = {
  hl2: 'steam-legacy-loose-v1', portal: 'steam-portal-legacy-shaders-v1',
  lostcoast: 'steam-lostcoast-legacy-base-v1',
  episodic: 'steam-episodes-legacy-base-v1', ep2: 'steam-episodes-legacy-base-v1'
};

for (const [game, version] of Object.entries(transferRecipes)) {
  test(game + ' retries startup only while the browser still owns the canvas', async () => {
    for (const fault of ['before', 'pool', 'handoff']) {
      const canvas = { width: 1280, height: 720 };
      const heap = new Int32Array(new SharedArrayBuffer(16384));
      const stats = { main: 0, discarded: 0, stopped: 0 };
      const root = '/save/' + game, slot = root + '/save/slot.sav';
      const app = regressions.fixture(source, { variants: { [game]: { version } } }, {
        recipe: version, owner: { [game + '/gameinfo.txt']: 'ok' },
        document: { documentElement: { dataset: {} }, querySelector: () => canvas },
        native: {
          sourceWasmRuntime: 'pthread-side-module-v1', HEAP32: heap, HEAPU8: new Uint8Array(heap.buffer),
          PThread: { terminateAllThreads() { stats.stopped++; } },
          callMain() {
            assert.equal(this.canvas, canvas);
            assert.equal(Buffer.from(this.FS.readFile(slot)).toString(), 'previous');
            if (++stats.main > 1) return 0;
            this.FS.writeFile(slot, 'unfinished');
            // Emscripten can return 6 either side of transfer. A rejected
            // startup lets bootstrap offer Play on the same DOM canvas.
            if (fault === 'before') return 6;
            canvas.controlTransferredOffscreen = true;
            if (fault === 'pool') return 6;
            this.canvas = null;
            throw Error('worker handoff failed');
          }
        }
      });
      app.context.variant = game;
      app.context.persistence = {
        root, async attach(FS) {
          FS.mkdirTree(root + '/save');
          FS.writeFile(slot, 'previous');
          return {};
        },
        discard() { stats.discarded++; }
      };
      await app.init();
      if (fault === 'before') await assert.rejects(app.start(), /status 6/);
      else await app.start();
      assert.equal(app.adapter.readEngineState(), 'crashed');
      assert.deepEqual(stats, { main: 1, discarded: 1, stopped: 1 });
      assert.equal(app.modules[0].sourceWasmState(5, 3, 1), false);
      await app.start();
      assert.equal(stats.main, fault === 'before' ? 2 : 1);
      assert.equal(app.modules.length, stats.main);
      assert.equal(app.adapter.readEngineState(), fault === 'before' ? 'loading' : 'crashed');
    }
  });
}
