// Preview-only slots. The payload is opaque to JS and belongs to the native
// campaign. The outer checksum also protects the selected level and camera.
const MAGIC = 0x50434c4e; // NLCP, little endian
const VERSION = 1;
const HEADER = 44, TRAILER = 4;
const MAX_BYTES = 4 * 1024 * 1024; // nolf_campaign_restore's input limit

function checksum(bytes) {
  let hash = 2166136261;
  for (let i = 0; i < bytes.length - TRAILER; i++) {
    hash = Math.imul(hash ^ bytes[i], 16777619);
  }
  return hash >>> 0;
}

const unsigned = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const valid = ({ mission, level, yaw, pitch }) =>
  unsigned(mission) && unsigned(level) && Number.isFinite(yaw) && Number.isFinite(pitch);

function encode(sequence, { mission, level, yaw, pitch }, payload) {
  if (!Number.isSafeInteger(sequence)) throw new Error('Invalid checkpoint sequence.');
  const bytes = new Uint8Array(HEADER + payload.length + TRAILER);
  const view = new DataView(bytes.buffer);
  view.setUint32(0, MAGIC, true);
  view.setUint32(4, VERSION, true);
  view.setFloat64(8, sequence, true);
  view.setUint32(16, mission, true);
  view.setUint32(20, level, true);
  view.setFloat64(24, yaw, true);
  view.setFloat64(32, pitch, true);
  view.setUint32(40, payload.length, true);
  bytes.set(payload, HEADER);
  view.setUint32(bytes.length - TRAILER, checksum(bytes), true);
  return bytes;
}

function decode(bytes, slot) {
  const size = bytes.length - HEADER - TRAILER;
  if (size <= 0 || size > MAX_BYTES) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  if (view.getUint32(0, true) !== MAGIC || view.getUint32(4, true) !== VERSION ||
      view.getUint32(40, true) !== size ||
      view.getUint32(bytes.length - TRAILER, true) !== checksum(bytes)) return null;
  const sequence = view.getFloat64(8, true);
  const state = {
    mission: view.getUint32(16, true), level: view.getUint32(20, true),
    yaw: view.getFloat64(24, true), pitch: view.getFloat64(32, true),
  };
  if (!valid(state) || !Number.isSafeInteger(sequence) || sequence < 1) return null;
  return { slot, sequence, state, bytes, payload: bytes.subarray(HEADER, HEADER + size) };
}

export function createCheckpoints({ module, persistence }) {
  const { FS } = module;
  const root = persistence.root;
  if (typeof root !== 'string' || !root.startsWith('/') || root.split('/').includes('..')) {
    throw new Error('Missing campaign save directory.');
  }
  const path = slot => root.replace(/\/+$/, '') + '/campaign-preview-v1-' + slot + '.bin';
  let queued = null, flushing = null, readError = null;
  let lastWrite = 0, generation = 0;

  function read(slot) {
    const file = path(slot);
    try {
      const info = FS.analyzePath?.(file);
      if (info && !info.exists) {
        if (info.error && info.error !== 44) throw new Error('Checkpoint lookup failed.');
        return null;
      }
      const stat = FS.stat?.(file);
      if (stat?.mtime) lastWrite = Math.max(lastWrite, Number(stat.mtime) || 0);
      if (stat?.size > MAX_BYTES + HEADER + TRAILER) return null;
      return decode(FS.readFile(file), slot);
    } catch (error) {
      // Emscripten's ENOENT is 44. Never overwrite an unreadable slot.
      if (error?.errno !== 44 && error?.code !== 'ENOENT') readError = error;
      return null;
    }
  }
  function scan() {
    readError = null;
    const slots = [read(0), read(1)].filter(Boolean).sort((a, b) => b.sequence - a.sequence);
    generation = Math.max(generation, slots[0]?.sequence || 0);
    return slots;
  }
  let records = scan();

  function restore() {
    while (records.length) {
      const { state, payload } = records[0];
      let pointer = 0;
      try {
        pointer = module._malloc(payload.length);
        if (!pointer) return null;
        // malloc may grow linear memory, invalidating earlier heap views.
        module.HEAPU8.set(payload, pointer);
        if (module._nolf_campaign_restore(state.mission, state.level, pointer, payload.length) === 1) {
          return { ...state };
        }
      } catch {
        return null;
      } finally {
        if (pointer) module._free(pointer);
      }
      // Native rejection leaves the current world intact. Preserve the older,
      // loadable slot on the next Save, replacing the rejected one instead.
      records.shift();
    }
    return null;
  }

  function replace(slot, bytes) {
    const file = path(slot), temp = file + '.tmp';
    try {
      FS.writeFile(temp, bytes);
      const written = FS.readFile(temp);
      if (written.length !== bytes.length || !written.every((byte, i) => byte === bytes[i])) {
        throw new Error('Incomplete checkpoint write.');
      }
      // IDBFS compares modification times. A rapid slot reuse or a backwards
      // clock change must not look identical to the last synchronized version.
      lastWrite = Math.max(Date.now(), lastWrite + 1);
      FS.utime?.(temp, lastWrite, lastWrite);
      FS.rename(temp, file);
    } catch (error) {
      try { FS.unlink(temp); } catch { /* No temporary file was created. */ }
      throw error;
    }
  }

  async function commit({ state, payload }) {
    if (readError) records = scan();
    if (readError) throw new Error('The previous checkpoint could not be read.');
    const [last, backup] = records;
    const slot = last ? 1 - last.slot : 0;
    const sequence = generation + 1;
    const bytes = encode(sequence, state, payload);
    replace(slot, bytes);
    try {
      if (persistence.markDirty() === false || await persistence.save() !== true) {
        throw new Error('Checkpoint storage is unavailable.');
      }
    } catch (error) {
      // A later automatic sync must not publish a failed write. The newest
      // committed slot is never touched, even if rollback itself fails.
      try {
        if (backup) replace(slot, backup.bytes);
        else FS.unlink(path(slot));
      } catch {
        try { FS.unlink(path(slot)); } catch { /* Detached filesystem. */ }
      }
      throw error;
    }
    generation = sequence;
    records = [{ slot, sequence, state, bytes, payload: bytes.subarray(HEADER, -TRAILER) }];
    if (last) records.push(last);
  }

  async function retry() {
    if (!queued) return true;
    if (!flushing) {
      flushing = Promise.resolve().then(async () => {
        try {
          // Keep only the latest request received during a slow flush.
          while (queued) {
            const snapshot = queued;
            await commit(snapshot);
            if (queued === snapshot) queued = null;
          }
          return true;
        } finally {
          flushing = null;
        }
      });
    }
    return flushing;
  }

  async function save({ mission, level, yaw, pitch }) {
    const state = { mission, level, yaw, pitch };
    if (!valid(state)) throw new Error('Invalid checkpoint position.');
    const pointer = module._nolf_campaign_checkpoint();
    const size = module._nolf_campaign_checkpoint_size();
    const heap = module.HEAPU8;
    if (!unsigned(pointer) || !pointer || !unsigned(size) || !size ||
        size > MAX_BYTES || pointer + size > heap.length) {
      throw new Error('The current campaign cannot be saved.');
    }
    // This buffer is owned by native code and can change on the next frame.
    queued = { state, payload: heap.slice(pointer, pointer + size) };
    return retry();
  }

  return { available: () => records.length > 0, save, restore, retry, pending: () => !!queued };
}
