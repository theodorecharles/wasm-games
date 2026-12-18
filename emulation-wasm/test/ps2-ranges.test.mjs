import assert from 'node:assert/strict';
import test from 'node:test';
import { openPs2Disc } from '../engine/ps2/range-disc.mjs';
import { validateConsoleMediaBundle } from '../web/data-validator.mjs';

const id = '12'.repeat(16);
const size = 8 * 1024 ** 3;
const baseUrl = '/games/ps2/game-data';
const file = { id: 'disc.bin', name: 'game.iso', size };
function client() {
  return {
    baseUrl, variant: 'ps2',
    media: {
      status: async () => ({ entries: [{ id }] }),
      selection: () => ({ id }),
      detail: async () => ({ id, primary: file.name, totalSize: size, files: [file] })
    }
  };
}

function range(start, count, body = new Uint8Array(count)) {
  return new Response(body, {
    status: 206, headers: {
      'Content-Length': String(count),
      'Content-Range': `bytes ${start}-${start + count - 1}/${size}`
    }
  });
}

test('Play! streams the single selected prefixed ISO beyond wasm32 offsets', async () => {
  const ranges = [];
  const disc = await openPs2Disc(client(), validateConsoleMediaBundle, async (url, options) => {
    assert.equal(url, `${baseUrl}/media/entries/${id}/files/disc.bin?variant=ps2`);
    assert.equal(options.credentials, 'same-origin');
    assert.equal(options.cache, 'no-store');
    ranges.push(options.headers.Range);
    if (ranges.length === 1) return range(32768, 7, new Uint8Array([1,67,68,48,48,49,1]));
    return range(size - 1, 1, new Uint8Array([73]));
  });
  assert.equal((await disc.read(size - 1, 1))[0], 73);
  await assert.rejects(disc.read(size, 1), RangeError);
  await assert.rejects(disc.read(-1, 1), RangeError);
  await assert.rejects(disc.read(0, 256 * 1024 + 1), RangeError);
  assert.deepEqual(ranges, ['bytes=32768-32774', 'bytes=8589934591-8589934591']);
  assert.deepEqual(disc.status(), { reads: 2, received: 8, closed: false });
  disc.close();
  await assert.rejects(disc.read(0, 1), /no longer mounted/);
});

test('Play! rejects wrong selection and missing range support before allocating the ISO', async () => {
  const unavailable = client();
  unavailable.media.selection = () => ({ id: '', error: 'Missing selection' });
  await assert.rejects(openPs2Disc(unavailable, validateConsoleMediaBundle), /Missing selection/);
  let cancelled;
  await assert.rejects(openPs2Disc(client(), validateConsoleMediaBundle, async (url, options) => {
    cancelled = options.signal;
    return {status: 200, get body() { assert.fail('must not consume an entire ISO'); }};
  }), /requested PlayStation 2 disc range/);
  assert.equal(cancelled.aborted, true);
  for (const [body, message] of [
    [range(0, 7), /requested PlayStation 2 disc range/],
    [range(32768, 7, new Uint8Array(6)), /Truncated/],
    [range(32768, 7, new Uint8Array(8)), /exceeded/],
    [range(32768, 7), /ISO 9660/]
  ]) {
    await assert.rejects(openPs2Disc(client(), validateConsoleMediaBundle, async () => body), message);
  }
});

test('invalid disc metadata is rejected before the first range', async () => {
  const original = await client().media.detail();
  const bad = [
    { ...original, id: 'ff'.repeat(16) },
    { ...original, primary: 'another.iso' },
    { ...original, totalSize: size + 2048 },
    { ...original, files: [file, file] },
    { ...original, files: [{ ...file, id: '..' }] },
    { ...original, files: [{ ...file, id: '../other' }] },
    ...[0, size + 1, 17 * 1024 ** 3].map(bytes => ({
      ...original, totalSize: bytes, files: [{ ...file, size: bytes }]
    }))
  ];
  for (const entry of bad) {
    const source = client();
    source.media.detail = async () => entry;
    await assert.rejects(openPs2Disc(source, validateConsoleMediaBundle,
      () => assert.fail('metadata errors must be resolved before reading')), /disc metadata/);
  }
});

test('closing a mounted disc cancels its active range and rejects overlapping reads', async () => {
  let signal;
  const disc = await openPs2Disc(client(), validateConsoleMediaBundle, async (url, options) => {
    if (options.headers.Range === 'bytes=32768-32774') {
      return range(32768, 7, new Uint8Array([1, 67, 68, 48, 48, 49, 1]));
    }
    signal = options.signal;
    return new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => reject(signal.reason), { once: true });
    });
  });
  const pending = disc.read(2048, 2048);
  await assert.rejects(disc.read(4096, 2048), /already pending/);
  disc.close();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(signal.aborted, true);
  assert.deepEqual(disc.status(), { reads: 1, received: 7, closed: true });
});
