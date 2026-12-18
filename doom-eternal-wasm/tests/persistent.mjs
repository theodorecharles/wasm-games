// No actual IndexedDB, browser, HTTP or game data used.
import assert from 'node:assert/strict';
import test from 'node:test';
import {setTimeout as delay} from 'node:timers/promises';
import {Worker, isMainThread, parentPort, workerData} from 'node:worker_threads';
import {openRangeCache, MAX_CHUNK, MAX_RECORDS, MAX_BYTES} from '../stream/asset-cache.mjs';
import {openFiles} from '../stream/files.mjs';
import {PAGE} from '../stream/ranges.mjs';

const cfg = {archives: [0], schema: 1, game: 'doom-eternal', build: 'a'.repeat(64), install: 'b'.repeat(64)};
const version = [cfg.game, cfg.schema, cfg.build, cfg.install].join('/');
const offset = 2 ** 32, size = 2 ** 34;
const key = [0, size, offset, PAGE];
const dbKey = k => JSON.stringify([version, ...k]);
async function until(test) {
  for (let n = 0; n < 200; n++) {
    if (test()) return;
    await delay(5);
  }
  assert.fail('Fake storage did not settle');
}

function fakeStorage() {
  const values = new Map();
  const name = 'eternal-local-asset-ranges-v1';
  const state = {values, free: MAX_BYTES * 3, opened: 0, locked: false, puts: 0, clears: 0};
  const db = {
    createObjectStore(store) { assert.equal(store, 'ranges'); },
    close() {},
    transaction(store, mode) {
      assert.equal(store, 'ranges');
      const tx = {objectStore: id => {
        assert.equal(id, 'ranges');
        function request(run) {
          const r = {};
          queueMicrotask(() => {
            try { r.result = run(); tx.oncomplete(); }
            catch (err) { tx.error = err; tx.onabort(); }
          });
          return r;
        }
        return {
          getAllKeys(_, limit) {
            assert.equal(mode, 'readonly');
            assert.equal(limit, MAX_RECORDS + 1);
            return request(() => [...values.keys()].slice(0, limit).map(k => JSON.parse(k)));
          },
          get(k) {
            assert.equal(mode, 'readonly');
            if (state.stall) return {};
            return request(() => {
              if (state.readError) throw new Error('Fake unavailable');
              return structuredClone(values.get(JSON.stringify(k)));
            });
          },
          clear() {
            assert.equal(mode, 'readwrite');
            return request(() => { values.clear(); state.clears++; });
          },
          put(v, k) {
            assert.equal(mode, 'readwrite');
            return request(() => {
              state.puts++;
              if (state.quota) throw new DOMException('Fake quota exceeded', 'QuotaExceededError');
              values.set(JSON.stringify(k), structuredClone(v));
            });
          },
        };
      }};
      return tx;
    },
  };
  const host = {
    navigator: {
      storage: {estimate: async () => ({quota: state.free, usage: 0})},
      locks: {async request(id, opts, cb) {
        assert.equal(id, name);
        assert.deepEqual(opts, {ifAvailable: true});
        if (state.locked) return cb(null);
        state.locked = true;
        try { return await cb({name}); } finally { state.locked = false; }
      }},
    },
    indexedDB: {open(id, schema) {
      assert.equal(id, name);
      assert.equal(schema, 1);
      const req = {result: db};
      queueMicrotask(() => {
        if (state.openError) { req.error = new Error('Fake denied'); req.onerror(); return; }
        if (!state.opened++) req.onupgradeneeded();
        req.onsuccess();
      });
      return req;
    }},
  };
  return {host, state};
}

if (!isMainThread) {
  // Seed the fake DB with valid bytes, including the probe, so the worker
  // must bypass the first record but may reuse the second at a large offset.
  const {host, state} = fakeStorage();
  const cache = await openRangeCache(cfg, host);
  cache.remember([0, size, 0, PAGE], new Uint8Array(PAGE).fill(3));
  cache.remember(key, new Uint8Array(PAGE).fill(42));
  await until(() => state.values.size === 2);
  cache.close();
  await until(() => !state.locked);
  Object.assign(globalThis, {self: globalThis, indexedDB: host.indexedDB});
  Object.defineProperty(globalThis, 'navigator', {value: host.navigator});
  self.postMessage = msg => parentPort.postMessage(msg);
  self.fetch = async (url, {headers}) => {
    assert.match(url, /^https:\/\/synthetic\.invalid\/disk\/[01]$/);
    assert.equal(headers.Range, 'bytes=0-' + (PAGE - 1));
    await until(() => state.opened === 2);
    await delay(10);
    return new Response(new Uint8Array(PAGE).fill(7), {status: 206, headers: {
      'content-range': 'bytes 0-' + (PAGE - 1) + '/' + size,
      'content-length': String(PAGE),
    }});
  };
  await import(workerData);
  parentPort.on('message', data => self.onmessage({data}));
} else {
test('opt-in requires explicit schema, game, build, install and an available exclusive lock', async () => {
  const {host,state} = fakeStorage();
  for (const c of [null, {}, {...cfg, schema: 2}, {...cfg, game: 'x'}, {...cfg, install: ''}, {...cfg, build: 'bad'}])
    assert.equal(await openRangeCache(c, host), null);
  assert.equal(state.opened, 0);
  const cache = await openRangeCache(cfg, host);
  assert.equal(await openRangeCache(cfg, host), null);
  assert.equal(state.opened, 1);
  cache.close();
  await until(() => !state.locked);
  state.openError = true;
  assert.equal(await openRangeCache(cfg, host), null);
  assert.equal(await openRangeCache(cfg, {}), null);
});

test('snapshots only validated exact ranges, survives cold starts, invalidates other builds and installs', async () => {
  const {host,state} = fakeStorage();
  const out = new Uint8Array(new SharedArrayBuffer(MAX_CHUNK)).fill(81);
  let cache = await openRangeCache(cfg, host);
  for (const k of [[0, size, offset, 0], [0,size,offset,MAX_CHUNK + 1], [0,size,size,1], [0,2**53,0,7]])
    cache.remember(k, out);
  assert.equal(cache.reservedBytes, 0);
  cache.remember(key, out);
  cache.remember(key, out);
  out.fill(0);
  await until(() => state.values.size === 1);
  const record = state.values.get(dbKey(key));
  assert.equal(record.bytes.byteLength, PAGE);
  assert.equal(record.bytes.buffer.byteLength, PAGE);
  assert.ok(record.bytes.every(x => x === 81));
  assert.equal(record.hash.length, 32);
  assert.equal(state.puts, 1);
  cache.close();
  await until(() => !state.locked);
  cache = await openRangeCache(cfg, host);
  assert.deepEqual(await cache.read(key), record.bytes);
  for (const k of [[1,size,offset,PAGE],[0,size,0,PAGE],[0,size+1,offset,PAGE],[0,size,offset,1]])
    assert.equal(await cache.read(k), null);
  for (const next of [{...cfg, build: 'c'.repeat(64)}, {...cfg, build:'c'.repeat(64), install:'d'.repeat(64)}]) {
    cache.close();
    await until(() => !state.locked);
    cache = await openRangeCache(next, host);
    assert.equal(state.values.size, 0);
    assert.equal(await cache.read(key), null);
    cache.remember(key, out);
    await until(() => state.values.size === 1);
  }
  assert.equal(state.clears, 2);
  cache.close();
});

test('corrupt bytes and short payloads fall back and can be replaced within the existing budget', async () => {
  const {host,state} = fakeStorage();
  const cache = await openRangeCache(cfg, host);
  const out = new Uint8Array(PAGE).fill(99);
  cache.remember(key, out);
  await until(() => state.puts === 1);
  state.values.get(dbKey(key)).bytes[0] = 0;
  assert.equal(await cache.read(key), null);
  cache.remember(key, out);
  await until(() => state.puts === 2);
  assert.equal(cache.reservedBytes, PAGE);
  assert.deepEqual(await cache.read(key), out);
  state.values.get(dbKey(key)).bytes = out.subarray(1);
  assert.equal(await cache.read(key), null);
  cache.close();
});

test('bounded keys enforce the payload and entry caps without allocating hundreds of MiB', async () => {
  const {host,state} = fakeStorage();
  for (let i = 0; i < MAX_BYTES / MAX_CHUNK - 1; i++)
    state.values.set(dbKey([1,size,i * MAX_CHUNK,MAX_CHUNK]), null);
  const bytes = new Uint8Array(MAX_CHUNK);
  let cache = await openRangeCache(cfg, host);
  assert.equal(cache.reservedBytes, MAX_BYTES - MAX_CHUNK);
  cache.remember([0,size,0,MAX_CHUNK], bytes);
  cache.remember(key, bytes);
  assert.equal(cache.reservedBytes, MAX_BYTES);
  await until(() => state.puts === 1);
  assert.equal(state.values.size, MAX_BYTES / MAX_CHUNK);
  cache.close();
  await until(() => !state.locked);
  state.values.clear();
  for (let i = 0; i < MAX_RECORDS; i++) state.values.set(dbKey([1,size,i,1]), null);
  cache = await openRangeCache(cfg, host);
  cache.remember(key, bytes);
  assert.equal(cache.reservedBytes, MAX_RECORDS);
  cache.close();
  await until(() => !state.locked);
  state.values.set(dbKey(key), null);
  cache = await openRangeCache(cfg, host);
  assert.equal(cache.reservedBytes, 0);
  assert.equal(state.values.size, 0);
  for (let i = 0; i < 10; i++) cache.remember([0,size,i*PAGE,PAGE],bytes);
  assert.equal(cache.reservedBytes, 2 * PAGE);
  await until(() => state.values.size === 2);
  cache.close();
});

test('low space, failed writes, unavailable reads and stalled storage do not block fallback', async () => {
  const {host,state} = fakeStorage();
  const bytes = new Uint8Array(PAGE);
  state.free = MAX_BYTES;
  let cache = await openRangeCache(cfg, host);
  cache.remember(key, bytes);
  assert.equal(cache.reservedBytes, 0);
  cache.close();
  await until(() => !state.locked);
  state.free = MAX_BYTES * 3;
  state.quota = true;
  cache = await openRangeCache(cfg, host);
  cache.remember(key, bytes);
  await until(() => state.puts === 1);
  assert.equal(await cache.read(key), null);
  cache.remember([0,size,0,PAGE], bytes);
  assert.equal(cache.reservedBytes, PAGE);
  cache.close();
  await until(() => !state.locked);
  for (const fail of ['readError', 'stall']) {
    state.values.set(dbKey(key), null);
    state[fail] = true;
    cache = await openRangeCache(cfg, host);
    assert.equal(await cache.read(key), null);
    await until(() => !state.locked);
    state[fail] = false;
  }
});

test('actual worker bypasses the first read and reports persisted hits separately from network', async t => {
  globalThis.self = {crossOriginIsolated: true, location: new URL('https://synthetic.invalid/')};
  globalThis.Worker = class {
    constructor(url) {
      this.worker = new Worker(new URL(import.meta.url), {workerData: url.href});
      this.worker.on('message', data => this.onmessage({data}));
      this.worker.on('error', err => this.onerror(err));
      t.after(() => this.worker.terminate());
    }
    postMessage(data) { this.worker.postMessage(data); }
    terminate() { this.worker.terminate(); }
  };
  t.after(() => { delete globalThis.self; delete globalThis.Worker; });
  await assert.rejects(openFiles([{size}], () => '/different/0', cfg), /immutable installation/);
  const loader = await openFiles([{size}, {size}], i => '/disk/' + i, cfg);
  try {
    const bytes = new Uint8Array(4);
    assert.equal(loader.read(0, bytes, 0, 4, 0), 4);
    assert.deepEqual([...bytes], [7, 7, 7, 7]);
    assert.equal(loader.read(0, bytes, 0, 4, offset), 4);
    assert.deepEqual([...bytes], [42, 42, 42, 42]);
    assert.equal(loader.read(1, bytes, 0, 4, 0), 4); // This file is off the archive allowlist.
    assert.deepEqual([...bytes], [7, 7, 7, 7]);
    const stats = loader.stats();
    assert.equal(stats.requests, 3);
    assert.equal(stats.networkRequests, 2);
    assert.equal(stats.networkBytes, 2 * PAGE);
    assert.equal(stats.persistentHits, 1);
    assert.equal(stats.persistentBytes, PAGE);
    assert.equal(stats.persistentReservedBytes, 2 * PAGE);
  } finally { loader.close(); }
});
}
