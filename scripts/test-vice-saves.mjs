import test from 'node:test';
import assert from 'node:assert/strict';
import {setImmediate as tick} from 'node:timers/promises';
import {createSaveQueue} from '../gta-vice-city-wasm/web/saves.mjs';

function fixture(delay = 30000) {
  const writes = [];
  const results = [];
  const fs = {
    syncfs(inward, done) {
      assert.equal(inward, false);
      writes.push(done);
    }
  };
  const queue = createSaveQueue(fs, {
    delay,
    onSaved: () => results.push('saved'),
    onError: error => results.push(error.message)
  });
  return {queue, writes, results};
}

test('hiding a clean tab does not overwrite any data', async () => {
  const {queue, writes} = fixture();
  queue.background();
  await queue.flush();
  assert.equal(writes.length, 0);
});

test('one flush covers a burst of writes and a simultaneous restart', async () => {
  const {queue, writes, results} = fixture();
  queue.mark();
  queue.mark();
  queue.background();
  const restart = queue.flush();
  assert.equal(writes.length, 1);
  writes[0]();
  await restart;
  assert.deepEqual(results, ['saved']);
  await queue.flush();
  assert.equal(writes.length, 1);
});

test('a write during sync runs once more before the restart can finish', async () => {
  const {queue, writes, results} = fixture();
  queue.mark();
  const done = queue.flush();
  queue.mark();
  queue.mark();
  assert.equal(writes.length, 1);
  writes[0]();
  await tick();
  assert.equal(writes.length, 2);
  assert.deepEqual(results, []);
  writes[1]();
  await done;
  assert.deepEqual(results, ['saved']);
});

test('a failed write can be retried without another change', async () => {
  const {queue, writes, results} = fixture();
  queue.mark();
  const restart = queue.flush();
  writes[0](new Error('quota'));
  await assert.rejects(restart, /quota/);
  assert.deepEqual(results, ['quota']);
  const retry = queue.flush();
  writes[1]();
  await retry;
  assert.deepEqual(results, ['quota', 'saved']);
});

test('a background error is reported and does not generate an unhandled rejection', async () => {
  const {queue, writes, results} = fixture();
  queue.mark();
  queue.background();
  writes[0](new Error('storage'));
  await tick();
  assert.deepEqual(results, ['storage']);
  queue.background();
  writes[1]();
  await tick();
  assert.deepEqual(results, ['storage', 'saved']);
});

test('normal game writes commit even if the tab remains visible', async () => {
  const {queue, writes, results} = fixture(0);
  queue.mark();
  queue.mark();
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(writes.length, 1);
  writes[0]();
  await tick();
  assert.deepEqual(results, ['saved']);
});
