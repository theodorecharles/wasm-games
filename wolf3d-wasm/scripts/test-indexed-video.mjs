#!/usr/bin/env node
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const adapter = readFileSync(process.env.WOLF4SDL_ADAPTER_FILE ||
  new URL('../web/game-adapter.js', import.meta.url), 'utf8');
assert.match(adapter, /preRun: \[prepareIndexedVideo\]/);
const prepare = adapter.slice(adapter.indexOf('  function prepareIndexedVideo('),
  adapter.indexOf('  async function loadEngine('));
const install = context => vm.runInNewContext(prepare + '\nprepareIndexedVideo();', context);

function fixture() {
  const memory = new WebAssembly.Memory({ initial: 1, maximum: 32, shared: true });
  const fallback = [];
  const SDL = {
    defaults: { copyOnLock: true, discardOnLock: false, opaqueFrontBuffer: true },
    copyIndexedColorData(...args) { fallback.push([this, ...args]); return 27; }
  };
  const context = {
    SDL, Uint8Array, Uint32Array, HEAPU8: new Uint8Array(memory.buffer), refreshes: 0,
    growMemViews() {
      this.refreshes++;
      if (this.HEAPU8.buffer !== memory.buffer) this.HEAPU8 = new Uint8Array(memory.buffer);
    }
  };
  return { context, SDL, memory, fallback };
}

test('Indexed uploads refresh once, reuse ImageData and survive heap growth and palette changes', () => {
  const { context, SDL, memory, fallback } = fixture();
  install(context);
  assert.deepEqual(SDL.defaults, { copyOnLock: false, discardOnLock: true, opaqueFrontBuffer: false });
  const colors32 = Uint32Array.from({ length: 256 }, (_, i) => 0xff000000 | (i * 65423));
  let expectedRefreshes = 0;
  for (const [width, height] of [[8, 8], [64, 24], [320, 240], [640, 480], [960, 720], [1280, 960]]) {
    const count = width * height;
    const buffer = 97;
    const needed = Math.ceil((count + buffer) / 65536);
    if (memory.buffer.byteLength < needed * 65536) memory.grow(needed - memory.buffer.byteLength / 65536);
    const source = new Uint8Array(memory.buffer, buffer, count);
    for (let i = 0; i < count; ++i) source[i] = i;
    const guarded = new Uint32Array(count + 2).fill(0x12345678);
    const image = { data: new Uint8ClampedArray(guarded.buffer, 4, count * 4) };
    const surface = { width, height, buffer, colors32, image };
    SDL.copyIndexedColorData(surface);
    const pixels = image.data32;
    assert.equal(context.refreshes, ++expectedRefreshes);
    assert.deepEqual(pixels, Uint32Array.from(source, index => colors32[index]));
    colors32[0] ^= 0x00334455;
    SDL.copyIndexedColorData(surface);
    assert.equal(context.refreshes, ++expectedRefreshes);
    assert.equal(image.data32, pixels);
    assert.equal(guarded[0], 0x12345678);
    assert.equal(guarded[count + 1], 0x12345678);
    assert.deepEqual(pixels, Uint32Array.from(source, index => colors32[index]));
  }
  assert.equal(fallback.length, 0);
});

test('Unknown drivers leave the original color function and lock policy in place', () => {
  for (const missing of ['HEAPU8', 'growMemViews', 'copyIndexedColorData', 'discardOnLock']) {
    const { context, SDL } = fixture();
    delete context[missing];
    delete SDL[missing];
    delete SDL.defaults[missing];
    const original = SDL.copyIndexedColorData;
    install(context);
    assert.equal(SDL.copyIndexedColorData, original);
    assert.equal(SDL.defaults.copyOnLock, false);
    assert.equal(SDL.defaults.opaqueFrontBuffer, true);
    assert.ok(!SDL.defaults.discardOnLock);
  }
});

test('Partial updates and unsupported surfaces delegate with original arguments and receiver', () => {
  const { context, SDL, fallback } = fixture();
  install(context);
  const surface = { width: 4, height: 4, buffer: 128, colors32: new Uint32Array(256),
    image: { data: new Uint8ClampedArray(64) } };
  for (const args of [[surface, 1, 1, 2, 2], [{}], [{ ...surface, buffer: 65535 }],
    [{ ...surface, colors32: new Uint32Array(8) }], [{ ...surface, width: 5 }]]) {
    assert.equal(SDL.copyIndexedColorData(...args), 27);
    assert.deepEqual(fallback.shift(), [SDL, ...args]);
  }
});
