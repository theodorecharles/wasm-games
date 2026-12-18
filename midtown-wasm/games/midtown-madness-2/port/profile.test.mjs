import test from 'node:test';
import assert from 'node:assert/strict';
import { openProfile } from './profile.mjs';

const course = 'london:race0:vp4x4:1:v1';
const other = 'sf:circuit2:road-ster:3:v1';
const best = elapsed => ({elapsed, splits: [elapsed / 2, elapsed], ghost: null});
const run = () => ({identity: course, motion: {pose: Float32Array.of(10, 2, 3)},
  course: {ticks: 240, splits: [1.25]}, ghost: {version: 1, hz: 10,
    start: 0, end: 600, count: 6001, data: 'A'.repeat(6001 * 48)}});

// Serialize readwrite transactions, with an optional abort after the request
// succeeds. No external dependencies are needed for these failure paths.
function fixture() {
  let ready = Promise.resolve();
  const records = new Map();
  const factory = {
    records, connections: [], failNext: null,
    open() {
      const db = {
        objectStoreNames: {contains: name => name === 'records'},
        close() { db.closed = true; },
        transaction(name, mode) {
          assert.equal(name, 'records');
          const request = {};
          let commit, cancelled = false;
          const store = {
            keyPath: null, autoIncrement: false,
            get(key) { request.key = key; return request; },
            put(value, key) {
              assert.equal(mode, 'readwrite');
              commit = () => records.set(key, structuredClone(value));
            },
            delete(key) { assert.equal(mode, 'readwrite'); commit = () => records.delete(key); }
          };
          const tx = {objectStore: () => store, abort() { cancelled = true; }};
          ready = ready.then(async () => {
            request.result = structuredClone(records.get(request.key));
            request.onsuccess();
            await Promise.resolve();
            if (cancelled || factory.failNext) {
              tx.error = factory.failNext;
              factory.failNext = null;
              tx.onabort();
            } else {
              commit?.();
              tx.oncomplete();
            }
          });
          return tx;
        }
      };
      factory.connections.push(db);
      const request = {result: db};
      queueMicrotask(() => request.onsuccess());
      return request;
    }
  };
  return factory;
}

test('debrief sees the prior best at commit, including other tabs, ties and quota aborts', async () => {
  const factory = fixture();
  const a = await openProfile(factory), b = await openProfile(factory);
  const first = a.submitBest(course, best(15));
  const second = b.submitBest(course, best(13.324));
  const third = a.submitBest(course, best(14));
  assert.deepEqual(await first, {improved:true, previous:null});
  assert.deepEqual(await second, {improved:true, previous:15});
  assert.deepEqual(await third, {improved:false, previous:13.324});
  assert.deepEqual(await b.submitBest(course, best(13.324)), {improved:false, previous:13.324});
  factory.failNext = new Error('Quota exceeded');
  await assert.rejects(a.submitBest(course, best(13)), /Quota exceeded/);
  assert.deepEqual(await b.getBest(course), best(13.324));
});

async function roundTrip(factory, persistent) {
  const a = await openProfile(factory);
  assert.equal(a.persistent, persistent);
  assert.equal(await a.getRun(), null);
  assert.equal(await a.getSettings(), null);
  assert.equal(await a.getBest(course), null);
  assert.equal(await a.putSettings({city: 'london', enabled: false, volume: 0.45}), true);
  const original = run();
  const pending = a.putRun(original);
  original.motion.pose[0] = 999;
  original.course.splits.push(17);
  original.ghost.data = '';
  assert.equal(await pending, true);
  const b = await openProfile(factory);
  const restored = await b.getRun();
  assert.deepEqual(restored, run());
  restored.motion.pose[0] = 888;
  restored.course.splits.push(22);
  assert.deepEqual(await a.getRun(), run());
  await b.putRun({identity: other, ghost: null});
  assert.deepEqual(await a.getRun(), {identity: other, ghost: null});

  const result = {...best(600), ghost: run().ghost};
  assert.equal(await a.putBest(course, result), true);
  assert.equal(await b.putBest(course, best(600)), false);
  assert.equal(await a.putBest(course, best(601)), false);
  assert.deepEqual(await b.getBest(course), result);
  assert.equal(await b.putBest(other, best(10)), true);
  await Promise.all([a.putBest(course, best(42)), b.putBest(course, best(77)),
    a.putBest(course, best(23)), b.putBest(course, best(44))]);
  assert.deepEqual(await b.getBest(course), best(23));
  assert.deepEqual(await a.getBest(other), best(10));
  assert.equal(await a.clearRun(), true);
  assert.equal(await b.clearRun(), true);
  assert.equal(await b.getRun(), null);
  assert.deepEqual(await a.getBest(course), best(23));
  assert.deepEqual(await b.getSettings(), {city: 'london', enabled: false, volume: 0.45});
}

test('unavailable or denied storage shares a page-only fallback', async () => {
  await roundTrip(null, false);
  const denied = await openProfile({open() { throw new DOMException('denied', 'SecurityError'); }});
  assert.equal(denied.persistent, false);
  assert.deepEqual(await denied.getBest(course), best(23));
  const unavailable = await openProfile({
    open() {
      const request = {error: new DOMException('denied', 'NotAllowedError')};
      queueMicrotask(() => request.onerror());
      return request;
    }
  });
  assert.equal(unavailable.persistent, false);
});

test('persistent records reopen, isolate mutable snapshots and keep the fastest time', () =>
  roundTrip(fixture(), true));

// An optional preloaded IndexedDB implementation exercises an actual IDB
// request queue and schema upgrade in addition to the deterministic fixture.
if (typeof globalThis.IDBFactory === 'function') {
  test('IndexedDB schema creation, second connection and concurrent writes', () =>
    roundTrip(new globalThis.IDBFactory(), true));

  test('a newer database releases stale connections without silently replacing them', async () => {
    const factory = new globalThis.IDBFactory();
    const original = await openProfile(factory);
    await original.putRun(run());
    const upgraded = await new Promise((resolve, reject) => {
      const request = factory.open('midtown-madness-2-challenge', 2);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    assert.equal(original.persistent, false);
    await assert.rejects(original.clearRun(), /closed/);
    await assert.rejects(openProfile(factory), /Unsupported challenge profile version/);
    const saved = await new Promise((resolve, reject) => {
      const request = upgraded.transaction('records').objectStore('records').get('run');
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    assert.deepEqual(saved.data, run());
    upgraded.close();
  });
}

test('failed writes never report success, lose the previous run or downgrade to memory', async () => {
  const factory = fixture(), profile = await openProfile(factory);
  await profile.putRun(run());
  await profile.putBest(course, best(20));
  for (const attempt of [() => profile.putRun({identity: other}), () => profile.clearRun(),
    () => profile.putBest(course, best(10))]) {
    factory.failNext = new DOMException('quota exceeded', 'QuotaExceededError');
    await assert.rejects(attempt(), {name: 'QuotaExceededError'});
    assert.equal(profile.persistent, true);
    assert.deepEqual(await profile.getRun(), run());
    assert.deepEqual(await profile.getBest(course), best(20));
  }
  assert.equal(await profile.putBest(course, best(11)), true);
});

test('unsupported versions, corrupt envelopes and stale connections fail explicitly', async () => {
  const newer = {open() {
    const request = {error: new DOMException('newer', 'VersionError')};
    queueMicrotask(() => request.onerror());
    return request;
  }};
  await assert.rejects(openProfile(newer), /Unsupported challenge profile version/);
  const factory = fixture(), profile = await openProfile(factory);
  const record = {version: 2, key: 'run', data: {identity: course}};
  factory.records.set('run', record);
  for (const attempt of [profile.getRun(), profile.putRun(run()), profile.clearRun()])
    await assert.rejects(attempt, /Unsupported challenge profile version/);
  assert.equal(factory.records.get('run'), record);
  factory.records.set('run', {version: 1, key: 'settings', data: {}});
  await assert.rejects(profile.getRun(), /Invalid challenge profile record/);
  factory.records.set('best:' + course, {version: 1, key: 'best:' + course, data: best(NaN)});
  await assert.rejects(profile.putBest(course, best(10)), /Invalid/);
  factory.connections[0].onversionchange();
  assert.ok(factory.connections[0].closed);
  assert.equal(profile.persistent, false);
  await assert.rejects(profile.getRun(), /closed/);
});

test('blocked or structurally incompatible databases never shadow progress with a blank store', async () => {
  const database = {closed: false, close() { this.closed = true; }, objectStoreNames: {contains: () => false}};
  const incompatible = {open() {
    const request = {result: database};
    queueMicrotask(() => request.onsuccess());
    return request;
  }};
  await assert.rejects(openProfile(incompatible), /Unsupported challenge profile version/);
  assert.equal(database.closed, true);
  database.closed = false;
  const blocked = {open() {
    const request = {result: database};
    queueMicrotask(() => { request.onblocked(); request.onsuccess(); });
    return request;
  }};
  await assert.rejects(openProfile(blocked), /blocked/);
  assert.equal(database.closed, true);
});

test('invalid keys, non-finite or cyclic values and excessive records are rejected before writing', async () => {
  const profile = await openProfile(fixture());
  for (const key of ['', 'a::b', 'same/key', 'id\n', 'a'.repeat(193), 'city:..', null]) {
    await assert.rejects(profile.putBest(key, best(12)), /Invalid challenge course key/);
    await assert.rejects(profile.getBest(key), /Invalid challenge course key/);
  }
  for (const data of [best(0), best(-2), best(Infinity), {...best(2), splits: {}},
    {...best(2), ghost: []}, {...best(2), ghost: {data: 'a'.repeat(1024 * 1024)}}])
    await assert.rejects(profile.putBest(course, data));
  const cyclic = {};
  cyclic.loop = cyclic;
  const accessor = Object.defineProperty({}, 'motion', {enumerable: true, get() { assert.fail('getter ran'); }});
  for (const value of [null, [], {x: undefined}, {x: new Date()}, {x: new Blob(['test'])},
    {x: Float64Array.of(NaN)}, {x: Infinity}, {x: new Array(1000000)}, {x: new Array(2)},
    {x: new Uint8Array(2 * 1024 * 1024)}, {x: 2n}, cyclic, accessor, JSON.parse('{"__proto__":{}}')])
    await assert.rejects(profile.putRun(value), /challenge/i);
  await assert.rejects(profile.putSettings({name: 'あ'.repeat(24000)}), /too large/);
  assert.equal(await profile.getBest(course), null);
  assert.equal(await profile.getRun(), null);
  assert.equal(await profile.getSettings(), null);
});
