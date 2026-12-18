// Run the real UI module and wasm under Node with only the DOM controls mocked.
import assert from 'node:assert/strict';
import { File } from 'node:buffer';
import { openAsBlob } from 'node:fs';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';

function control() {
  return {
    dataset: {},
    addEventListener(type, fn) { this[type] = fn; }
  };
}

const input = control();
const drop = control();
const selfTest = control();
const status = control();
const output = control();
const files = control(), sceneStatus = control(), panel = control();
const view = control(), release = control(), canvas = control();
let frame;
const context = {
  createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
  putImageData: image => { frame = createHash('sha256').update(image.data).digest('hex'); },
  clearRect: () => { frame = undefined; },
};
Object.assign(canvas, { width: 320, height: 180, getContext: () => context, focus() {} });
const controls = {
  '#archive': input, '#drop': drop, '#self-test': selfTest, '#status': status, '#output': output,
  '#scene-files': files, '#scene-status': sceneStatus, '#scene-controls': panel,
  '#view': view, '#release': release, '#scene': canvas,
  '#ground': control(),
};
globalThis.document = { querySelector: selector => controls[selector] };
globalThis.File ??= File;
await import(pathToFileURL(process.argv[2]));

await selfTest.click();
assert.equal(status.dataset.state, 'valid');
assert.deepEqual(JSON.parse(output.textContent).filePreview, ['PROBE.AR']);

let reads = 0;
input.files = [{ name: 'large.ar', size: 0x80000000, arrayBuffer() { ++reads; } }];
await input.change();
assert.equal(reads, 0, 'oversized archive must be rejected before reading the file');
assert.equal(status.dataset.state, 'invalid');
assert.equal(input.disabled, false);

let reject;
input.files = [{
  name: 'retry.ar', size: 10,
  arrayBuffer: () => new Promise((_, fail) => { reject = fail; }),
}];
input.value = 'retry.ar';
const pending = input.change();
assert.ok(input.disabled && selfTest.disabled);
drop.drop({ preventDefault() {}, dataTransfer: { files: [{ arrayBuffer() { ++reads; } }] } });
assert.equal(reads, 0, 'do not start a second read over the pending one');
reject(new Error('Read failed'));
await pending;
assert.match(status.textContent, /Read failed/);
assert.equal(input.value, '');
assert.equal(input.disabled, false);
assert.equal(selfTest.disabled, false);
await selfTest.click();
assert.equal(status.dataset.state, 'valid');

files.files = [{ name: '1560.ar' }];
await files.change();
assert.match(sceneStatus.textContent, /Select CORE/);
assert.equal(panel.hidden, true);
assert.equal(files.disabled, false);
if (process.argv[3]) {
  files.files = [Object.assign(await openAsBlob(process.argv[3]), { name: 'core.ar' })];
  if (process.argv[4]) files.files.push(Object.assign(await openAsBlob(process.argv[4]), { name: '1560.ar' }));
  await files.change();
  assert.equal(panel.hidden, false, sceneStatus.textContent);
  assert.match(sceneStatus.textContent, /facades/);
  assert.match(controls['#ground'].textContent, /Height above terrain/);
  const street = frame;
  assert(street);
  canvas.keydown({ key: 'w', preventDefault() {} });
  assert.notEqual(frame, street);
  canvas.keydown({ key: 'Home', preventDefault() {} });
  assert.equal(frame, street);
  view.value = '1';
  view.change();
  assert.notEqual(frame, street);
  release.click();
  assert.equal(panel.hidden, true);
  assert.equal(frame, undefined);
}
