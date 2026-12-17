import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Run the same JS as the game worker. This exercises state changes which
// would be invisible in a simple test of the bin counters.
const source = readFileSync(new URL('../patches/files/source_wasm_exposure.h', import.meta.url), 'utf8');
const body = source.match(/return EM_ASM_INT\(\{([\s\S]+?)\}, out, Width, Height,/)[1];
const execute = new Function('GLctx', 'Module', 'HEAPU8', 'performance', '$0', '$1', '$2', '$3', '$4', body);

function fixture() {
  const initial = { DRAW: 'scene', READ: 'copy', PACK: 'transfer', RENDER: 'texture', scissor: true };
  const bindings = { ...initial };
  const state = { ready: 'waiting', status: 'ok', issued: 0, read: 0, lost: false, cleanup: 0 };
  const gl = {
    TIMEOUT_EXPIRED: 'waiting', WAIT_FAILED: 'failed', FRAMEBUFFER_COMPLETE: 'ok',
    PIXEL_PACK_BUFFER: 'PACK', PIXEL_PACK_BUFFER_BINDING: 'PACK',
    DRAW_FRAMEBUFFER: 'DRAW', DRAW_FRAMEBUFFER_BINDING: 'DRAW',
    READ_FRAMEBUFFER: 'READ', READ_FRAMEBUFFER_BINDING: 'READ',
    RENDERBUFFER: 'RENDER', RENDERBUFFER_BINDING: 'RENDER',
    VIEWPORT: 'viewport', PACK_ROW_LENGTH: 'rowLength', SAMPLES: 'samples',
    isContextLost: () => state.lost,
    getParameter: key => key === 'viewport' ? [5, 11, 1024, 640] : bindings[key] ?? 0,
    bindFramebuffer(key, value) { bindings[key] = value; },
    bindRenderbuffer(key, value) { bindings[key] = value; },
    bindBuffer(key, value) { bindings[key] = value; },
    createFramebuffer: () => 'measure', createRenderbuffer: () => 'color', createBuffer: () => 'pack',
    deleteFramebuffer() { ++state.cleanup; }, deleteRenderbuffer() { ++state.cleanup; }, deleteBuffer() { ++state.cleanup; },
    isEnabled: () => bindings.scissor,
    enable() { bindings.scissor = true; },
    disable() { bindings.scissor = false; },
    isBuffer: b => b === 'pack',
    renderbufferStorage() {}, framebufferRenderbuffer() {},
    checkFramebufferStatus: () => state.status,
    bufferData(key, length) { assert.equal(length, 128 * 72 * 4); },
    blitFramebuffer(...args) {
      assert.equal(bindings.scissor, false);
      assert.equal(bindings.READ, initial.DRAW);
      assert.equal(bindings.DRAW, 'measure');
      assert.deepEqual(args.slice(0, 8), [133, 171, 901, 491, 0, 0, 128, 72]);
    },
    readPixels(...args) {
      assert.equal(bindings.READ, 'measure');
      assert.equal(bindings.PACK, 'pack');
      assert.equal(args.at(-1), 0);
      ++state.issued;
    },
    fenceSync: () => 'fence',
    clientWaitSync(fence, flags, timeout) {
      assert.deepEqual([fence, flags, timeout], ['fence', 0, 0]);
      return state.ready;
    },
    deleteSync() {},
    getBufferSubData(key, offset, pixels) {
      assert.equal(bindings.PACK, 'pack');
      assert.equal(offset, 0);
      pixels.fill(43);
      ++state.read;
    }
  };
  const module = {};
  const heap = new Uint8Array(128 * 72 * 4 + 32);
  function sample(time) {
    const before = { ...bindings };
    const result = execute(gl, module, heap, { now: () => time }, 16, 128, 72, 0.75, 0.5);
    assert.deepEqual(bindings, before);
    return result;
  }
  return { state, heap, bindings, sample };
}

test('HDR sampling keeps one request in flight, restores GL state and copies only signaled samples', () => {
  const { state, heap, sample } = fixture();
  assert.equal(sample(0), 0);
  assert.equal(sample(9), 0);
  assert.equal(sample(89), 0);
  assert.equal(state.issued, 1);
  assert.equal(state.read, 0);
  state.ready = 'ready';
  assert.equal(sample(95), 1);
  assert.equal(heap[15], 0);
  assert.equal(heap[16], 43);
  assert.equal(heap.at(-17), 43);
  assert.equal(heap.at(-16), 0);
  assert.equal(sample(101), 0);
  assert.equal(sample(113), 1);
  assert.equal(sample(125), 0);
  assert.equal(state.issued, 2);
  assert.equal(state.read, 2);
});

test('HDR sampling skips incompatible reads, discards stale results and resets after context loss', () => {
  const { state, bindings, sample } = fixture();
  bindings.rowLength = 144;
  sample(0);
  bindings.rowLength = 0;
  bindings.samples = 4;
  sample(65);
  assert.equal(state.issued, 0);
  bindings.samples = 0;
  bindings.scissor = false;
  sample(130);
  state.ready = 'ready';
  assert.equal(sample(470), 0);
  sample(510);
  state.ready = 'failed';
  assert.equal(sample(530), 0);
  assert.equal(state.read, 0);
  state.lost = true;
  sample(600);
  state.lost = false;
  state.ready = 'ready';
  sample(620);
  assert.equal(sample(635), 1);
  assert.equal(state.read, 1);
});

test('an unsupported framebuffer releases its objects without retrying every frame', () => {
  const { state, sample } = fixture();
  state.status = 'incomplete';
  sample(0);
  sample(300);
  assert.equal(state.cleanup, 3);
  assert.equal(state.issued, 0);
});
