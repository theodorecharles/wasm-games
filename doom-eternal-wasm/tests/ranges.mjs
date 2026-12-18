import assert from 'node:assert/strict';
import test from 'node:test';
import {createReader, readRange, PAGE, MAX_REPLY, CACHE_BYTES} from '../stream/ranges.mjs';

const big = 12 * 2 ** 30 + 97;
function source(budget, sizes = [big, big]) {
  const requests = [];
  const shared = new Uint8Array(MAX_REPLY);
  const reader = createReader(sizes.map(size => ({size})), (i, a, b, size) => {
    assert.ok(0 <= a && a <= b && b < size && b - a < MAX_REPLY);
    requests.push([i, a, b]);
    for (let j = 0; j <= b - a; j += PAGE) {
      shared.fill((i + (a + j) / PAGE) % 251, j, j + PAGE);
    }
    return shared.subarray(0, b - a + 1);
  }, budget);
  function check(i, at, length) {
    const out = new Uint8Array(length + 8).fill(255);
    const n = reader.read(i, out, 4, length, at);
    assert.equal(n, Math.min(length, Math.max(0, sizes[i] - at)));
    for (let j = 0; j < n; ++j) {
      if (out[j + 4] !== (i + Math.floor((at + j) / PAGE)) % 251)
        assert.fail('Incorrect byte in file ' + i + ' at ' + (at + j));
    }
    assert.equal(out[3], 255);
    assert.equal(out[4 + n], 255);
  }
  return {reader, check, requests};
}

test('unaligned reads above 4 and 8 GiB, EOF and file isolation', () => {
  const {check, requests} = source();
  check(0, 0, 20);
  check(0, 2 ** 32 - 1, PAGE + 3);
  check(0, 2 ** 33 - 13, PAGE + 5);
  check(1, 0, 5);
  check(0, big - 2, 100);
  const before = requests.length;
  check(0, big, 16);
  check(0, big + 10, 16);
  check(0, 0, 0);
  check(0, 0, 20);
  check(0, 2 ** 32 - 1, PAGE + 3);
  assert.equal(requests.length, before);
});

test('a large read uses bounded requests and a small cache can evict during a read', () => {
  const {reader, check, requests} = source(3 * PAGE);
  check(0, 15, 2 * MAX_REPLY + 3);
  assert.ok(requests.length > 2);
  assert.equal(reader.stats().peakBytes, 3 * PAGE);
  check(0, 15, 1);
  assert.equal(requests.at(-1)[1], 0);
});

test('the least recently used page goes first and cached suffixes are reused', () => {
  const {check, requests} = source(2 * PAGE);
  check(0, 0, 1);
  check(0, 2 * PAGE, 1);
  check(0, 0, 1);
  check(1, 0, 1);
  check(0, 0, 1);
  assert.equal(requests.length, 3);
  check(0, 2 * PAGE, 1);
  assert.equal(requests.length, 4);
  const test = source();
  test.check(0, 2 * PAGE, 1);
  test.check(0, 0, 3 * PAGE);
  assert.deepEqual(test.requests[1], [0, 0, 2 * PAGE - 1]);
});

test('a long sequential read cannot accumulate a copy of the archive', () => {
  const calls = [];
  const block = new Uint8Array(MAX_REPLY);
  const reader = createReader([{size: big}], (_, start, end) => {
    calls.push([start, end]);
    return block.subarray(0, end - start + 1);
  });
  const sink = new Uint8Array(MAX_REPLY);
  for (let i = 0; i < 36; ++i) reader.read(0, sink, 0, sink.length, i * MAX_REPLY);
  assert.equal(calls.length, 36);
  assert.equal(reader.stats().peakBytes, CACHE_BYTES);
  assert.equal(reader.stats().networkBytes, MAX_REPLY * 36);
  assert.equal(reader.stats().largestRequest, MAX_REPLY);
});

test('a failed read cannot populate the cache or deliver stale bytes', () => {
  let attempt = 0;
  const reader = createReader([{size: 8}], () => new Uint8Array(++attempt === 1 ? 7 : 8).fill(34));
  const out = new Uint8Array(8);
  assert.throws(() => reader.read(0, out, 0, 8, 0), /Incomplete/);
  assert.equal(reader.stats().residentBytes, 0);
  assert.equal(reader.read(0, out, 0, 8, 0), 8);
  assert.equal(out[7], 34);
  assert.equal(attempt, 2);
  assert.throws(() => reader.read(0, out, 0, 9, 0), RangeError);
  assert.throws(() => reader.read(0, out, 0, 1, 2 ** 53), RangeError);
  assert.throws(() => createReader([], () => {}, CACHE_BYTES + 1), RangeError);
});

test('Range is exact and responses do not go into the HTTP cache', async () => {
  const out = new Uint8Array(4);
  const start = 2 ** 33;
  const get = async (_, opts) => {
    assert.equal(opts.headers.Range, 'bytes=8589934592-8589934595');
    assert.equal(opts.cache, 'no-store');
    assert.equal(opts.mode, 'same-origin');
    assert.equal(opts.redirect, 'error');
    return new Response(Uint8Array.of(1, 2, 3, 4), {
      status: 206, headers: {'Content-Range': 'bytes 8589934592-8589934595/' + big}
    });
  };
  assert.equal(await readRange('/part', big, start, start + 3, out, get), 4);
  assert.deepEqual([...out], [1, 2, 3, 4]);
});

test('abort a whole-file response before touching the body', async () => {
  let signal;
  const get = async (_, opts) => {
    signal = opts.signal;
    return {status: 200, headers: new Headers(), get body() {assert.fail('read entire archive');}};
  };
  await assert.rejects(readRange('/part', big, 0, 3, new Uint8Array(4), get), /partial response/);
  assert.equal(signal.aborted, true);
});

test('reject incorrect, compressed, short and oversized ranges', async () => {
  for (const [length, more, expected] of [
    [4, {'Content-Range': 'bytes 1-4/12'}, /partial/],
    [4, {'Content-Length': '10000000000'}, /partial/],
    [4, {'Content-Encoding': 'gzip'}, /partial/],
    [3, {}, /Short/], [5, {}, /Oversized/],
  ]) {
    const get = async () => new Response(new Uint8Array(length), {
      status: 206, headers: {'Content-Range': 'bytes 0-3/12', ...more}
    });
    await assert.rejects(readRange('/part', 12, 0, 3, new Uint8Array(4), get), expected);
  }
  await assert.rejects(readRange('/part', big, 0, MAX_REPLY, new Uint8Array(4)), RangeError);
});

test('a backward read preserves its cached suffix when the cache is full', () => {
  const {check, requests} = source(3 * PAGE);
  check(0, PAGE, 2 * PAGE);
  check(1, 0, 1);
  check(0, 0, PAGE * 3);
  assert.deepEqual(requests, [[0, PAGE, 3 * PAGE - 1], [1, 0, PAGE - 1], [0, 0, PAGE - 1]]);
  check(1, 0, 1);
  assert.equal(requests.length, 4);
});
