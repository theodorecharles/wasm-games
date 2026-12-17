// IDBFS iterates its timestamp index once per sync. Dispatching hundreds of
// cursor events on the rendering thread can keep a completed save in memory
// for seconds. Read only keys and dates off-thread. IDBFS still compares the
// two listings, reads the file bytes and owns the write transaction.
function scanIndex() {
  self.onmessage = ({ data: { name, store } }) => {
    const open = indexedDB.open(name);
    // The main thread has already mounted and populated this database.
    open.onupgradeneeded = () => open.transaction.abort();
    open.onerror = () => self.postMessage(null);
    open.onsuccess = () => {
      const db = open.result;
      try {
        const rows = [];
        const tx = db.transaction(store, 'readonly');
        const request = tx.objectStore(store).index('timestamp').openKeyCursor();
        request.onsuccess = () => {
          const cursor = request.result;
          if (!cursor) return;
          rows.push([cursor.primaryKey, cursor.key]);
          cursor.continue();
        };
        tx.oncomplete = () => self.postMessage(rows);
        tx.onabort = () => self.postMessage(null);
      } catch {
        self.postMessage(null);
      } finally {
        // Closing lets the transaction finish without holding up other opens.
        db.close();
      }
    };
  };
}

export function offloadSaveIndex(FS, root) {
  const idb = FS.filesystems?.IDBFS;
  const original = idb?.getRemoteSet;
  if (typeof original !== 'function' || !idb.dbs?.[root] ||
      !idb.DB_STORE_NAME || typeof Worker !== 'function') return;
  let worker;
  let pending;
  let stopped = false;
  function disable() {
    if (stopped) return;
    stopped = true;
    idb.getRemoteSet = original;
    worker?.terminate();
    if (pending) {
      const { mount, callback, timer } = pending;
      pending = null;
      clearTimeout(timer);
      original.call(idb, mount, callback);
    }
  }
  idb.getRemoteSet = (mount, callback) => {
    if (stopped || mount.mountpoint !== root || !idb.dbs?.[root] || pending) {
      return original.call(idb, mount, callback);
    }
    pending = { mount, callback, timer: setTimeout(disable, 3000) };
    try {
      if (!worker) {
        const body = new Blob(['(', scanIndex.toString(), ')()'], { type: 'text/javascript' });
        const url = URL.createObjectURL(body);
        try { worker = new Worker(url); }
        finally { URL.revokeObjectURL(url); }
        worker.onerror = worker.onmessageerror = event => {
          event.preventDefault();
          disable();
        };
        worker.onmessage = ({ data }) => {
          if (!pending) return;
          const db = idb.dbs?.[root];
          if (!db || !Array.isArray(data)) return disable();
          const entries = Object.create(null);
          for (const row of data) {
            if (!Array.isArray(row) || typeof row[0] !== 'string' || !(row[1] instanceof Date)) {
              return disable();
            }
            entries[row[0]] = { timestamp: row[1] };
          }
          const request = pending;
          pending = null;
          clearTimeout(request.timer);
          request.callback(null, { type: 'remote', db, entries });
        };
      }
      worker.postMessage({ name: root, store: idb.DB_STORE_NAME });
    } catch {
      disable();
    }
  };
  return disable;
}
