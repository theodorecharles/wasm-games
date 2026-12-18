// Challenge progress belongs to the current origin. No archive handles, art,
// or media enter this store. A fallback lasts only as long as this page.
const database = 'midtown-madness-2-challenge';
const storeName = 'records';
const version = 1;
const limits = {settings: 64 * 1024, run: 2 * 1024 * 1024, best: 1024 * 1024};
const session = new Map();
const text = new TextEncoder();
const numericArrays = [Float32Array, Float64Array, Int8Array, Uint8Array, Uint8ClampedArray,
  Int16Array, Uint16Array, Int32Array, Uint32Array];

function object(value) {
  if (!value || typeof value !== 'object') return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function bestKey(id) {
  if (typeof id !== 'string' || id.length > 192 || !/^[A-Za-z0-9_-]+(?::[A-Za-z0-9_-]+)*$/.test(id))
    throw new TypeError('Invalid challenge course key');
  return 'best:' + id;
}

// Bound the copy before queuing a transaction. Keep numeric views independent
// of their backing buffer (a pose may be a small slice of a large heap).
function snapshot(kind, data) {
  let budget = limits[kind];
  function spend(bytes) {
    budget -= bytes;
    if (budget < 0) throw new RangeError('Challenge ' + kind + ' record is too large');
  }
  function string(s) {
    if (s.length > budget) throw new RangeError('Challenge ' + kind + ' record is too large');
    spend(text.encode(s).length);
    return s;
  }
  function copy(value, depth) {
    spend(8);
    if (depth > 24) throw new RangeError('Challenge record is nested too deeply or cyclic');
    if (value === null || typeof value === 'boolean' || Number.isFinite(value)) return value;
    if (typeof value === 'string') return string(value);
    if (ArrayBuffer.isView(value)) {
      const Type = numericArrays.find(t => t.prototype === Object.getPrototypeOf(value));
      if (!Type) throw new TypeError('Invalid challenge numeric array');
      spend(value.byteLength);
      const clone = new Type(value);
      if (!clone.every(Number.isFinite)) throw new TypeError('Non-finite challenge data');
      return clone;
    }
    const array = Array.isArray(value);
    if (!array && !object(value)) throw new TypeError('Invalid challenge data');
    if (array && value.length > budget / 8) throw new RangeError('Challenge array is too large');
    const clone = array ? [] : {};
    const keys = Object.keys(value);
    if (array && keys.length !== value.length) throw new TypeError('Invalid challenge array');
    for (const [index, key] of keys.entries()) {
      const field = Object.getOwnPropertyDescriptor(value, key);
      if (key === '__proto__' || (array && key !== String(index)) || !Object.hasOwn(field, 'value'))
        throw new TypeError('Invalid challenge property');
      if (!array) string(key);
      clone[key] = copy(field.value, depth + 1);
    }
    return clone;
  }
  if (!object(data)) throw new TypeError('Expected a challenge ' + kind + ' object');
  const result = copy(data, 0);
  if (kind === 'best' && (!Number.isFinite(result.elapsed) || result.elapsed <= 0 ||
      !Array.isArray(result.splits) || !(result.ghost === null || object(result.ghost))))
    throw new TypeError('Invalid challenge best time, splits or ghost');
  return result;
}

function unsupported() {
  return new Error('Unsupported challenge profile version. Existing progress has been left intact.');
}

function connect(factory) {
  return new Promise((resolve, reject) => {
    let request;
    try {
      if (factory === undefined) factory = globalThis.indexedDB;
      if (!factory) return resolve(null);
      request = factory.open(database, version);
    } catch (error) {
      if (error.name === 'VersionError') return reject(unsupported());
      return resolve(null);
    }
    let blocked = false;
    request.onblocked = () => {
      blocked = true;
      reject(new Error('Challenge profile upgrade blocked. Close other challenge tabs and retry.'));
    };
    request.onupgradeneeded = event => {
      if (blocked || event.oldVersion !== 0) {
        request.transaction.abort();
        return reject(unsupported());
      }
      request.result.createObjectStore(storeName);
    };
    request.onerror = () => {
      if (request.error?.name === 'VersionError') reject(unsupported());
      else resolve(null); // Storage denied, unavailable or full at first open.
    };
    request.onsuccess = () => {
      const db = request.result;
      if (blocked || !db.objectStoreNames.contains(storeName)) {
        db.close();
        return reject(unsupported());
      }
      resolve(db);
    };
  });
}

// An update reads, compares, and writes in a single transaction, including
// when two tabs finish the same course. A request may succeed before a quota
// abort, so report success only after the complete event.
function transact(db, key, write, apply) {
  if (!db) return apply(session.get(key), data => session.set(key, data), () => session.delete(key));
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, write ? 'readwrite' : 'readonly');
    const store = tx.objectStore(storeName);
    if (store.keyPath !== null || store.autoIncrement) throw unsupported();
    let result, failure;
    tx.oncomplete = () => resolve(result);
    tx.onabort = () => reject(failure || tx.error || new Error('Challenge profile transaction aborted'));
    const request = store.get(key);
    request.onsuccess = () => {
      try {
        result = apply(request.result, data => store.put(data, key), () => store.delete(key));
      } catch (error) {
        failure = error;
        tx.abort();
      }
    };
  });
}

// The optional factory lets offline tests supply a local IndexedDB instance.
export async function openProfile(factory) {
  const db = await connect(factory);
  let closed = false;
  if (db) {
    db.onversionchange = () => { closed = true; db.close(); };
    db.onclose = () => { closed = true; };
  }

  async function access(key, action, input) {
    if (closed) throw new Error('Challenge profile closed. Reopen it before continuing.');
    const kind = key.startsWith('best:') ? 'best' : key === 'preset' ? 'run' : key;
    const data = action === 'put' ? snapshot(kind, input) : null;
    return transact(db, key, action !== 'get', (record, put, remove) => {
      let old = null;
      if (record !== undefined) {
        if (!object(record) || record.version !== version) throw unsupported();
        if (record.key !== key || !Object.hasOwn(record, 'data')) throw new Error('Invalid challenge profile record');
        old = snapshot(kind, record.data);
      }
      if (action === 'get') return old;
      if (action === 'clear') remove();
      else {
        if (kind === 'best') {
          // Snapshot the prior time in the same transaction as the write.
          // Another tab may have set a faster time since the start.
          const improved = !old || data.elapsed < old.elapsed;
          if (improved) put({version, key, data});
          return {improved, previous: old?.elapsed ?? null};
        }
        put({version, key, data});
      }
      return true;
    });
  }

  async function submitBest(id, data) { return access(bestKey(id), 'put', data); }

  return {
    get persistent() { return !!db && !closed; },
    getSettings: () => access('settings', 'get'),
    putSettings: data => access('settings', 'put', data),
    getRun: () => access('run', 'get'),
    putRun: data => access('run', 'put', data),
    clearRun: () => access('run', 'clear'),
    getPreset: () => access('preset', 'get'),
    putPreset: data => access('preset', 'put', data),
    async getBest(id) { return access(bestKey(id), 'get'); },
    submitBest,
    async putBest(id, data) { return (await submitBest(id, data)).improved; }
  };
}
