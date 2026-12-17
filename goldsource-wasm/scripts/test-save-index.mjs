import assert from 'node:assert/strict';
import { resolveObjectURL } from 'node:buffer';
import vm from 'node:vm';
import { offloadSaveIndex } from '../src/save-index.js';

const root = '/persistent/goldsource/blue-shift';
const mount = { mountpoint: root };
const db = {};
const native = [];
const idb = {
  dbs: { [root]: db }, DB_STORE_NAME: 'FILE_DATA',
  getRemoteSet(target, callback) {
    assert.equal(this, idb);
    native.push(target.mountpoint);
    callback(null, 'native');
  }
};
const FS = { filesystems: { IDBFS: idb } };
const original = idb.getRemoteSet;
const results = [];
const done = (error, result) => { assert.ifError(error); results.push(result); };
const scan = () => idb.getRemoteSet(mount, done);
let worker;
const previous = globalThis.Worker;
try {
  globalThis.Worker = undefined;
  assert.equal(offloadSaveIndex(FS, root), undefined);
  assert.equal(idb.getRemoteSet, original);
  globalThis.Worker = class {
    constructor(url) {
      worker = this;
      this.body = resolveObjectURL(url).text();
    }
    postMessage(message) { this.message = message; }
    terminate() { this.terminated = true; }
  };
  assert.equal(offloadSaveIndex({}, root), undefined);
  assert.equal(offloadSaveIndex(FS, '/other'), undefined);
  const release = offloadSaveIndex(FS, root);
  scan();
  assert.deepEqual(worker.message, { name: root, store: idb.DB_STORE_NAME });
  // Only the requested root gets accelerated. A concurrent scan must not
  // steal the callback of the operation that is already running.
  idb.getRemoteSet({ mountpoint: '/other' }, done);
  scan();
  assert.deepEqual(native, ['/other', root]);
  assert.deepEqual(results.splice(0), ['native', 'native']);

  // Exercise the actual script sent to the worker, including its IDB calls.
  let closed = false;
  const cursor = {};
  const tx = { objectStore(name) {
    assert.equal(name, idb.DB_STORE_NAME);
    return { index(key) {
      assert.equal(key, 'timestamp');
      return { openKeyCursor: () => cursor };
    } };
  } };
  const request = { result: {
    transaction(name, mode) {
      assert.equal(name, idb.DB_STORE_NAME);
      assert.equal(mode, 'readonly');
      return tx;
    },
    close() { closed = true; }
  } };
  const self = { postMessage(data) { worker.onmessage({ data: structuredClone(data) }); } };
  vm.runInNewContext(await worker.body, {
    self, indexedDB: { open(name) { assert.equal(name, root); return request; } }
  });
  self.onmessage({ data: worker.message });
  request.onsuccess();
  assert.ok(closed);
  let advanced = 0;
  const paths = Array.from({ length: 300 }, (_, i) => root + '/bshift/save/save' + i + '.sav');
  for (const [i, path] of paths.entries()) {
    cursor.result = { primaryKey: path, key: new Date(i), continue() { advanced++; } };
    cursor.onsuccess();
  }
  cursor.result = null;
  cursor.onsuccess();
  assert.equal(results.length, 0);
  tx.oncomplete();
  assert.equal(advanced, paths.length);
  const remote = results.pop();
  assert.equal(remote.type, 'remote');
  assert.equal(remote.db, db);
  assert.deepEqual(Object.keys(remote.entries), paths);
  paths.forEach((path, i) => assert.equal(remote.entries[path].timestamp.getTime(), i));
  scan();
  worker.onmessage({ data: [] });
  assert.equal(Object.keys(results.pop().entries).length, 0);
  release();
  assert.equal(idb.getRemoteSet, original);
  assert.ok(worker.terminated);

  for (const interrupt of [
    stop => stop(),
    () => worker.onerror({ preventDefault() {} }),
    () => worker.onmessageerror({ preventDefault() {} }),
    () => worker.onmessage({ data: null }),
    () => worker.onmessage({ data: [['not-a-date', 10]] })
  ]) {
    const stop = offloadSaveIndex(FS, root);
    scan();
    interrupt(stop);
    stop();
    worker.onmessage({ data: [] });
    assert.deepEqual(results.splice(0), ['native']);
    assert.equal(idb.getRemoteSet, original);
    assert.ok(worker.terminated);
  }
  globalThis.Worker = class { constructor() { throw new Error('Workers unavailable'); } };
  offloadSaveIndex(FS, root);
  scan();
  assert.deepEqual(results, ['native']);
  assert.equal(idb.getRemoteSet, original);
} finally {
  if (previous === undefined) delete globalThis.Worker;
  else globalThis.Worker = previous;
}
console.log('Save index passed 300 timestamp checks, overlapping scans, teardown and native fallbacks.');
