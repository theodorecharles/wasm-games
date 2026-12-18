// Optional cache for immutable /disk/N byte ranges in the asset worker.
// Keep the first small ranges. LRU would flush them during level streaming
// before the next startup. Neither saves nor runtime modules enter this DB.
const DB = 'eternal-local-asset-ranges-v1';
const STORE = 'ranges';
export const MAX_BYTES = 256 * 1024 * 1024;
export const MAX_CHUNK = 512 * 1024;
export const MAX_RECORDS = 2048;
const MAX_WRITES = 2; // At most 1 MiB of copied transfer data pending.

function valid(key) {
  if (!Array.isArray(key) || key.length !== 4 || !key.every(Number.isSafeInteger)) return false;
  const [file, size, start, length] = key;
  return file >= 0 && start >= 0 && length > 0 && length <= MAX_CHUNK && length <= size - start;
}
function open(indexedDB) {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onerror = () => reject(req.error);
    req.onsuccess = () => resolve(req.result);
  });
}
function transaction(db, mode, run) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode);
    tx.onabort = () => reject(tx.error || new Error('Asset cache transaction aborted'));
    const request = run(tx.objectStore(STORE));
    tx.oncomplete = () => resolve(request.result);
  });
}
async function digest(bytes) {
  return new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
}
async function setup(db, version, writable, release) {
  const entries = new Map();
  let used = 0, pending = 0, closed = false;
  // Read only bounded keys, never the payloads. A different installation or
  // build replaces the entire dedicated cache, keeping the cap per origin.
  const keys = await transaction(db, 'readonly', s => s.getAllKeys(undefined, MAX_RECORDS + 1));
  for (const full of keys) {
    const key = Array.isArray(full) ? full.slice(1) : [];
    if (!valid(key) || full[0] !== version || entries.size >= MAX_RECORDS || used + key[3] > MAX_BYTES) {
      await transaction(db, 'readwrite', s => s.clear());
      entries.clear();
      used = 0;
      break;
    }
    entries.set(key.join('/'), 'ready');
    used += key[3];
  }
  function close() {
    closed = true;
    release();
  }
  db.onversionchange = close;
  async function load(key) {
    const value = await transaction(db, 'readonly', s => s.get([version, ...key]));
    const bytes = value?.bytes, hash = value?.hash;
    if (!(bytes instanceof Uint8Array) || bytes.length !== key[3] ||
        !(hash instanceof Uint8Array) || hash.length !== 32) return null;
    const actual = await digest(bytes);
    return actual.every((v, i) => v === hash[i]) ? bytes : null;
  }
  async function read(key) {
    if (closed || !valid(key)) return null;
    const id = key.join('/');
    if (entries.get(id) !== 'ready') return null;
    let timer;
    try {
      // Keep the network's 30 s deadline within the 35 s worker deadline.
      // A late read never writes into the shared transfer buffer.
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('Asset cache timed out')), 500);
      });
      const bytes = await Promise.race([load(key), timeout]);
      if (!bytes) entries.set(id, 'invalid');
      return bytes;
    } catch (err) {
      console.warn('Asset cache read disabled', err.name);
      close();
      return null;
    } finally {
      clearTimeout(timer);
    }
  }
  function remember(key, output) {
    if (closed || !writable || pending >= MAX_WRITES || !valid(key) || key[3] > output.length) return;
    const id = key.join('/'), previous = entries.get(id);
    if (previous && previous !== 'invalid') return;
    if (!previous && (entries.size >= MAX_RECORDS || used + key[3] > MAX_BYTES)) return;
    // Reserve before async work and copy only this range. The producer can
    // reuse the shared output as soon as the caller publishes completion.
    const bytes = new Uint8Array(output.subarray(0, key[3]));
    if (!previous) used += bytes.length;
    entries.set(id, 'pending');
    pending++;
    digest(bytes).then(hash => {
      if (closed) return;
      return transaction(db, 'readwrite', s => s.put({bytes, hash}, [version, ...key]));
    }).then(() => entries.set(id, 'ready')).catch(err => {
      writable = false;
      entries.set(id, 'invalid');
      console.warn('Asset cache writes disabled', err.name);
    }).finally(() => pending--);
  }
  return {read, remember, close, get reservedBytes() { return used; }};
}

// Opening and writing run outside the synchronous caller's critical path.
// A separate, nonblocking Web Lock serializes the budget across tabs.
export async function openRangeCache(config, host = globalThis) {
  const hex = s => typeof s === 'string' && /^[0-9a-f]{64}$/.test(s);
  if (config?.schema !== 1 || config.game !== 'doom-eternal' ||
      !hex(config.build) || !hex(config.install)) return null;
  const version = [config.game, config.schema, config.build, config.install].join('/');
  try {
    if (!host.indexedDB || !host.navigator?.locks) return null;
    let release;
    const held = new Promise(resolve => release = resolve);
    return await new Promise((resolve, reject) => {
      host.navigator.locks.request(DB, {ifAvailable: true}, async lock => {
        if (!lock) return resolve(null);
        const db = await open(host.indexedDB);
        try {
          const space = await host.navigator.storage.estimate();
          const writable = space.quota - space.usage >= MAX_BYTES * 2;
          resolve(await setup(db, version, writable, release));
          await held;
        } finally {
          db.close();
        }
      }).catch(reject);
    });
  } catch (err) {
    console.warn('Asset cache unavailable', err.name);
    return null;
  }
}
