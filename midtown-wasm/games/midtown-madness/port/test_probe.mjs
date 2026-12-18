import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { groundHeight } from './ground.mjs';

const [, , modulePath, archivePath] = process.argv;
assert(modulePath, 'expected path to generated probe module');

const { default: createMM1AssetProbe } = await import(pathToFileURL(modulePath));
const module = await createMM1AssetProbe();

const road = {
  positions: [0, 0, 0, 0, 0, 10, 10, 10, 0],
  indices: [0, 1, 2],
};
const bridge = { positions: [0, 7, 0, 10, 7, 0, 0, 7, 10], indices: [0, 1, 2] };
const cells = [{ sphere: { center: [5, 0, 5], radius: 10 }, meshes: { H: road, A2: bridge } }];
assert.equal(groundHeight(module, cells, 2, 1, 12), 7);
assert.equal(groundHeight(module, cells, 2, 1, 6, 0.5), 2.5);
assert.equal(groundHeight(module, cells, 2, 1, 6, 0), 2);
assert.equal(groundHeight(module, cells, 9, 9, 12), null);
assert.equal(groundHeight(module, cells, 2, 1, -1), null);
assert.equal(groundHeight(module, cells, 2, 1, 6, -1), null);

function inspect(bytes) {
  const pointer = module._malloc(Math.max(bytes.byteLength, 1));
  assert.ok(pointer, 'could not allocate archive buffer');
  try {
    module.HEAPU8.set(bytes, pointer);
    const resultPointer = module._mm1_probe_archive(pointer, bytes.byteLength);
    return JSON.parse(module.UTF8ToString(resultPointer));
  } finally {
    module._free(pointer);
  }
}

function syntheticArchive() {
  const names = new TextEncoder().encode('CORE\0AR\0UI\0');
  const payloads = [new Uint8Array([1, 2, 3]), new Uint8Array([4, 5])];
  const headerBytes = 16;
  const nodeBytes = 12 * payloads.length;
  const payloadOffset = headerBytes + nodeBytes + names.byteLength;
  const bytes = new Uint8Array(payloadOffset + payloads[0].length + payloads[1].length);
  const view = new DataView(bytes.buffer);

  view.setUint32(0, 0x53455241, true);
  view.setUint32(4, 2, true);
  view.setUint32(8, 2, true);
  view.setUint32(12, names.byteLength, true);

  view.setUint32(16, payloadOffset, true);
  view.setUint32(20, payloads[0].length | (5 << 23), true);
  view.setUint32(24, 0, true);

  view.setUint32(28, payloadOffset + payloads[0].length, true);
  view.setUint32(32, payloads[1].length | (5 << 23), true);
  view.setUint32(36, 8 << 14, true);

  bytes.set(names, headerBytes + nodeBytes);
  bytes.set(payloads[0], payloadOffset);
  bytes.set(payloads[1], payloadOffset + payloads[0].length);
  return bytes;
}

const valid = inspect(syntheticArchive());
assert.equal(valid.valid, true);
assert.equal(valid.format, 'AngelRes');
assert.equal(valid.nodeCount, 2);
assert.equal(valid.rootCount, 2);
assert.equal(valid.resolvedNodes, 2);
assert.equal(valid.fileCount, 2);
assert.deepEqual(valid.filePreview, ['CORE.AR', 'UI.AR']);
assert.deepEqual(valid.roots.map((root) => root.name), ['CORE.AR', 'UI.AR']);

function nestedArchive() {
  // Change CORE.AR to a directory with a single numbered "UI\1.AR" file.
  const bytes = syntheticArchive();
  const view = new DataView(bytes.buffer);
  view.setUint32(8, 1, true);
  view.setUint32(16, 1, true);
  view.setUint32(20, 1, true);
  view.setUint32(24, 1, true);
  view.setUint32(36, (8 << 14) | (1024 << 1), true);
  bytes[50] = 1;
  bytes[51] = 0;
  view.setUint32(12, 12, true);
  return bytes;
}

const nested = inspect(nestedArchive());
assert.deepEqual(nested.filePreview, ['CORE/UI1024.AR']);
assert.equal(nested.fileCount, 1);
assert.equal(nested.resolvedNodes, 2);

const reads = [];
const syntheticBlob = new Blob([syntheticArchive()]);
const index = await openArchive({
  size: syntheticBlob.size,
  slice(start, end) {
    reads.push([start, end]);
    return syntheticBlob.slice(start, end);
  },
}, module);
assert.deepEqual(reads, [[0, 16], [0, 51]], 'indexing must not read the file payloads');
assert.equal(index.files.length, 2);
assert.equal(index.has('/VFS/core.ar'), true);
assert.deepEqual(await index.read('UI.AR'), new Uint8Array([4, 5]));
assert.deepEqual(reads.at(-1), [54, 56]);
await assert.rejects(index.read('absent'), /Missing archive entry/);
const tree = await openArchive(new Blob([nestedArchive()]), module);
assert.deepEqual(await tree.read('core\\ui1024.ar'), new Uint8Array([4, 5]));
await assert.rejects(openArchive(syntheticBlob.slice(0, 54), module), /payload is outside/);

// These all satisfy the old bounds-only check, but cannot be mounted by
// the native virtual filesystem.
const unsorted = syntheticArchive();
unsorted[40] = 90;
assert.match(inspect(unsorted).error, /could not resolve/);
const overlap = syntheticArchive();
new DataView(overlap.buffer).setUint32(16, 0, true);
assert.match(inspect(overlap).error, /overlaps/);
const orphan = syntheticArchive();
new DataView(orphan.buffer).setUint32(8, 1, true);
assert.match(inspect(orphan).error, /outside the directory tree/);
const cycle = nestedArchive();
new DataView(cycle.buffer).setUint32(16, 0, true);
assert.match(inspect(cycle).error, /cycle/);
const unterminated = nestedArchive();
unterminated[51] = 2;
assert.match(inspect(unterminated).error, /unterminated/);
const outOfRange = nestedArchive();
new DataView(outOfRange.buffer).setUint32(16, 2, true);
assert.match(inspect(outOfRange).error, /child range/);
const badExt = nestedArchive();
new DataView(badExt.buffer).setUint32(32, 2 | (12 << 23), true);
assert.match(inspect(badExt).error, /outside/);

function portalArchive({ edges = 3, cell = 1, extraBytes = 12, height = 4 } = {}) {
  const names = new TextEncoder().encode('CITY\0CHICAGO\0PTL\0');
  const start = 40 + names.length;
  const size = 8 + 36 + extraBytes;
  const bytes = new Uint8Array(start + size);
  const view = new DataView(bytes.buffer);
  const words = [0x53455241, 2, 1, names.length, 1, 1, 1, start, size | (13 << 23), 5 << 14];
  words.forEach((word, i) => view.setUint32(i * 4, word, true));
  bytes.set(names, 40);
  view.setInt32(start + 4, 1, true);
  view.setInt8(start + 9, edges);
  view.setInt16(start + 12, cell, true);
  view.setInt16(start + 14, 2, true);
  view.setFloat32(start + 16, height, true);
  return bytes;
}

assert.equal(valid.chicago, undefined);
assert.deepEqual(inspect(portalArchive()).chicago, { portals: 1, extraEdges: 1, referencedCells: 2 });
assert.equal(inspect(portalArchive({ edges: 2, extraBytes: 0 })).chicago.extraEdges, 0);
assert.match(inspect(portalArchive({ edges: 4 })).error, /edge count/);
assert.match(inspect(portalArchive({ cell: -1 })).error, /cell index/);
assert.match(inspect(portalArchive({ height: NaN })).error, /height/);
assert.match(inspect(portalArchive({ extraBytes: 8 })).error, /Truncated/);
assert.match(inspect(portalArchive({ extraBytes: 16 })).error, /trailing/);

const badMagic = syntheticArchive();
badMagic[0] = 0;
assert.deepEqual(inspect(badMagic), { valid: false, error: 'Magic is not ARES' });

const truncated = syntheticArchive().subarray(0, 20);
assert.equal(inspect(truncated).valid, false);

if (archivePath) {
  const archive = new Uint8Array(await readFile(archivePath));
  const report = inspect(archive);
  assert.equal(report.valid, true, `${archivePath}: ${report.error}`);
  assert.ok(report.nodeCount > 0);
  assert.equal(report.resolvedNodes, report.nodeCount);
  assert.ok(report.fileCount > 0);
  const nativeIndex = await openArchive(new Blob([archive]), module);
  assert.equal(nativeIndex.files.length, report.fileCount);
  assert.deepEqual(nativeIndex.files.slice(0, 64).map(file => file.name), report.filePreview);
  for (const file of [nativeIndex.files[0], nativeIndex.files.at(-1)]) {
    assert.deepEqual(await nativeIndex.read(file.name), archive.slice(file.offset, file.offset + file.size));
  }
  // Check the known restored companion archive without requiring its
  // contents in the source tree or restricting other owner archives.
  if (createHash('sha256').update(archive).digest('hex') ===
      'b975430a06036731ddb656809bd6e92e6af16583f53b9c569d6b8ce94ef6bfa4') {
    assert.equal(report.resolvedNodes, 29);
    assert.equal(report.fileCount, 21);
    assert.deepEqual(report.chicago, { portals: 1939, extraEdges: 40, referencedCells: 965 });
  }
  console.log(JSON.stringify(report));
} else {
  console.log('synthetic archive contract: ok');
}
