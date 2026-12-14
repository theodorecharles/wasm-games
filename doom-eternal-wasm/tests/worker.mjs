import assert from 'node:assert/strict';
import {once} from 'node:events';
import {createServer} from 'node:http';
import test from 'node:test';
import {isMainThread, parentPort, Worker, workerData} from 'node:worker_threads';
import {openFiles} from '../stream/files.mjs';
import {PAGE, MAX_REPLY} from '../stream/ranges.mjs';

const size = 2 ** 33 + 19;
const sample = offset => Math.floor(offset / PAGE) % 251;

if (isMainThread) {
  test('synchronous reads from a nested I/O worker survive cold starts and failed requests',
    {timeout: 15000}, async t => {
      const ranges = [];
      const server = createServer((req, res) => {
        assert.equal(req.url, '/asset');
        const [, first, last] = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range);
        const start = Number(first), end = Number(last);
        assert.ok(start <= end && end < size && end - start < MAX_REPLY);
        ranges.push([start, end]);
        // Simulate an upstream that ignores Range on the first read.
        if (ranges.length === 1) return res.end('unexpected full response');
        const data = Buffer.alloc(end - start + 1);
        for (let i = 0; i < data.length; i += PAGE)
          data.fill(sample(start + i), i, Math.min(data.length, i + PAGE));
        res.writeHead(206, {
          'Content-Range': 'bytes ' + start + '-' + end + '/' + size,
          'Content-Length': data.length,
        });
        res.end(data);
      });
      server.listen(0, '127.0.0.1');
      await once(server, 'listening');
      t.after(() => { server.close(); server.closeAllConnections(); });
      const origin = 'http://127.0.0.1:' + server.address().port;
      // Keep the server on a separate event loop from the blocking runtime.
      const runtime = new Worker(new URL(import.meta.url), {workerData: {origin}});
      t.after(() => runtime.terminate());
      const [code] = await once(runtime, 'exit');
      assert.equal(code, 0);
      const expected = [[2 ** 32 - PAGE, 2 ** 32 + PAGE - 1], [2 ** 33, size - 1]];
      assert.deepEqual(ranges, [expected[0], ...expected, ...expected, ...expected]);
    });
} else {
  // Map the browser worker primitives onto worker_threads. Use the same
  // shared-memory protocol, HTTP reader and nested worker as the browser.
  globalThis.self = globalThis;
  globalThis.location = new URL(workerData.origin);
  globalThis.crossOriginIsolated = true;
  if (workerData.io) {
    self.postMessage = data => parentPort.postMessage(data);
    await import(workerData.io);
    parentPort.on('message', data => self.onmessage?.({data}));
  } else {
    globalThis.Worker = class {
      constructor(url) {
        this.io = new Worker(new URL(import.meta.url), {
          workerData: {io: url.href, origin: workerData.origin},
        });
        this.io.on('message', data => this.onmessage({data}));
        this.io.on('error', error => this.onerror(error));
      }
      postMessage(data) { this.io.postMessage(data); }
      terminate() { return this.io.terminate(); }
    };
    await assert.rejects(openFiles([{size}], () => 'https://invalid.example/'), /origin/);
    for (let i = 0; i < 3; ++i) {
      const files = await openFiles([{size}], () => '/asset');
      const bytes = new Uint8Array(32).fill(255);
      const read = () => files.read(0, bytes, 0, bytes.length, 2 ** 32 - 1);
      try {
        if (!i) {
          assert.throws(read, /Asset read failed/);
          assert.ok(bytes.every(n => n === 255));
          assert.equal(files.stats().residentBytes, 0);
        }
        assert.equal(read(), 32);
        assert.equal(bytes[0], sample(2 ** 32 - 1));
        assert.equal(bytes[1], sample(2 ** 32));
        assert.equal(files.read(0, bytes, 0, 32, 2 ** 33), 19);
        assert.equal(bytes[18], sample(2 ** 33));
        assert.equal(read(), 32);
        assert.equal(files.stats().requests, 2);
        assert.equal(files.stats().networkBytes, 2 * PAGE + 19);
      } finally {
        files.close();
      }
      assert.throws(read, /closed/);
    }
  }
}
