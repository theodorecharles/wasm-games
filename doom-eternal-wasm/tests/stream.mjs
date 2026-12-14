import {verifyGPU} from '../probe/gpu.mjs';
import assert from 'node:assert/strict';
import {isMainThread, Worker, parentPort, workerData} from 'node:worker_threads';
import {openStream, size, sample, load} from '../probe/reads.mjs';

if (!isMainThread) {
  const api = await openStream(workerData);
  const reads = await sample(api, workerData);
  parentPort.postMessage({ data: api.memory.buffer, reads });
} else {
  const base = process.argv[2];
  const page = await fetch(base);
  const headers = page.headers;
  assert.match(await page.text(), /<script type="module" src="\.\/ui\.mjs">/);
  for (const name of ['ui.mjs', 'worker.mjs', 'gpu.mjs', 'reads.mjs', 'record.mjs']) {
    const mod = await fetch(base + name);
    assert.equal(mod.status, 200);
    assert.match(mod.headers.get('content-type'), /javascript/);
  }
  assert.equal(headers.get('cross-origin-opener-policy'), 'same-origin');
  assert.equal(headers.get('cross-origin-embedder-policy'), 'require-corp');
  const worker = new Worker(new URL(import.meta.url), {workerData:base});
  const {data, reads} = await new Promise((resolve, reject) => {
    worker.once('message', resolve);
    worker.once('error', reject);
    worker.once('exit', code => reject(new Error('No worker result. Exit ' + code)));
  });
  assert(data instanceof SharedArrayBuffer);
  assert.equal(data.byteLength, 1048576);
  assert.equal(new Uint8Array(data, reads[0].offset, 1)[0], 0);
  assert.equal(new Uint8Array(data, reads[1].offset, 1)[0], (2 ** 32 - 32768) % 251);
  assert.equal(new Uint8Array(data, reads[3].offset, 1)[0], (Number(size) - 3) % 251);
  if (process.env.WEBGPU_MODULE) {
    const {create, globals} = await import(process.env.WEBGPU_MODULE);
    Object.assign(globalThis, globals);
    const {offset, count, digest} = reads[1];
    console.log(await verifyGPU(new Uint8Array(data, offset, count).slice(), digest, create([])));
  }
  const api = await openStream(base);
  assert.equal(api.reserve(4, 0n, 1, size), 0);
  assert.equal(api.reserve(0, size, 1, size), 0);
  assert.equal(api.reserve(0, 3n, 65537, size), 65536);
  assert.equal(api.publish(0, 65535), 0);
  assert.equal(api.matches(0, 3n), 0);
  api.release(0);
  assert.equal(api.reserve(0, (1n << 64n) - 4n, 64, (1n << 64n) - 1n), 3);
  api.release(0);
  await assert.rejects(load(api, base, 0, 0n, 1, () => new Response('x')), /Wrong server/);
  const bad = bytes => new Response(Uint8Array.from(bytes), {status:206,
    headers:{'Content-Range':'bytes 0-1/' + size}});
  await assert.rejects(load(api, base, 0, 0n, 2, () => bad([0])), /Short read/);
  await assert.rejects(load(api, base, 0, 0n, 2, () => bad([0, 0])), /Incorrect data/);
  assert.equal((await load(api, base, 0, 0n, 2)).count, 2);
  for (const range of ['0-65536', '7-5', size + '-' + size, '0-1,5-7']) {
    const r = await fetch(base + 'fixture', {headers:{Range:'bytes=' + range}});
    assert.equal(r.status, 416);
    assert.equal(r.headers.get('content-range'), 'bytes */' + size);
  }
  assert.equal((await fetch(base + 'upstream.json')).status, 404);
  console.log('Wasm64 worker, four simultaneous ranges, 4/8 GiB boundaries, truncation and retry passed.');
}
