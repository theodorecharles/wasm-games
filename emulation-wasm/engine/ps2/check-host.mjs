// Run the complete EE, IOP, SPU and PADMAN loop with Play's null GS in Node.
// Use only the test ISO produced by controller-disc.py. No retail data is read.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { open } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const factory = createRequire(import.meta.url)(resolve(process.argv[2]));
const image = await open(process.argv[3]);
const { size: fixtureSize } = await image.stat();
assert.ok(fixtureSize <= 2 * 1024 ** 2, 'use only the controller test ISO');
const wide = process.argv.includes('--wide-iso');
const block = 262144;
const layer = 3 * 1024 ** 3;
const payload = 5 * 1024 ** 3;
const size = wide ? payload + block : fixtureSize;
const windows = new Map();
const unexpected = [];
if (wide) {
  // A logical DVD image with only three physical chunks. Relocate the guest
  // above 4 GiB and erase its low copy so a wrapped offset cannot boot.
  const source = Buffer.alloc(block);
  await image.read(source, 0, block, 0);
  const primary = Buffer.from(source);
  const record = primary.indexOf('PAD.ELF;1') - 33;
  assert.ok(record > 16 * 2048);
  const lba = primary.readUInt32LE(record + 2);
  const bytes = primary.readUInt32LE(record + 10);
  primary.fill(0, lba * 2048, lba * 2048 + bytes);
  for (const [position, value] of [[record + 2, payload / 2048 + lba], [16 * 2048 + 80, layer / 2048]]) {
    primary.writeUInt32LE(value, position);
    primary.writeUInt32BE(value, position + 4);
  }
  windows.set(0, primary);
  windows.set(layer, source);
  windows.set(payload, source);
}
const root = '/persistent/ps2';
const id = 'ab'.repeat(16);
const stateFile = `${root}/states/${id}.0.zip`;
const trace = [];
const diagnostics = [];
const sprites = [];
const samples = { frames: 0, nonzero: 0 };
const ranges = [];
const module = await factory({
  async readDiscChunk(start, count) {
    assert.ok(Number.isSafeInteger(start) && start >= 0 && start + count <= size);
    assert.ok(count > 0 && count <= 262144);
    ranges.push([start, count]);
    if (wide) {
      if (!windows.has(start)) unexpected.push(start);
      assert.ok(windows.has(start), 'unexpected sequential DVD layer scan');
      return windows.get(start).subarray(0, count);
    }
    const chunk = new Uint8Array(count);
    const { bytesRead } = await image.read(chunk, 0, count, start);
    assert.equal(bytesRead, count);
    return chunk;
  },
  writeSamples(data, rate) {
    assert.equal(rate, 44100);
    assert.equal(data.length % 2, 0);
    samples.frames += data.length / 2;
    if (data.some(value => value !== 0)) samples.nonzero++;
  },
  print() {},
  printErr(line) { diagnostics.push(String(line)); }
});

async function until(label, callback) {
  const start = performance.now();
  for (;;) {
    module._Ps2Pump();
    const state = module._Ps2Status();
    if (state === 4 && label !== 'rejected') throw new Error('Guest failed to boot');
    const result = callback(state);
    if (result) {
      trace.push({ label, frame: module._Ps2Frames(), state, ms: Math.round(performance.now() - start) });
      return result;
    }
    assert.ok(performance.now() - start < 15000, 'Timeout waiting for ' + label);
    await wait(5);
  }
}

async function boot() {
  const accepted = module.ccall('Ps2Boot', 'number', ['number', 'string', 'string'], [size, id, root]);
  assert.equal(accepted, 1);
  await until('boot', state => state === 2 && module._Ps2Frames() >= 5);
}

async function advance(count) {
  const frame = module._Ps2Frames();
  await until('advance', state => state === 2 && module._Ps2Frames() >= frame + count);
}

async function stop() {
  module._emulation_host_set_button(0, 13, 1, 1); // Start exits through the EE.
  await until('exit', state => state === 5);
  const mark = module._Ps2ExitMark();
  module._emulation_host_shutdown();
  await until('stopped', state => state === 0);
  assert.equal(module._emulation_host_commit_save_data(), 1);
  return mark;
}

function checkSprite(rgba) {
  if (!process.argv.includes('--check-gs')) return;
  const bytes = module.FS.readFile(stateFile);
  const script = fileURLToPath(new URL('./check-gs.py', import.meta.url));
  const sprite = JSON.parse(execFileSync('python3', [script], { input: bytes }));
  assert.deepEqual(sprite, {
    primitive: 6, rgba, right: sprite.right, bottom: 306,
    display: 10 << 9, frame: 10 << 16
  });
  sprites.push(sprite);
}

async function exercise() {
  module.FS.mkdirTree(root);
  for (const [length, invalidId] of [[size - 1, id], [17 * 1024 ** 3, id], [size, '../x']]) {
    assert.equal(module.ccall('Ps2Boot', 'number', ['number', 'string', 'string'], [length, invalidId, root]), 0);
  }
  await boot();
  for (const name of ['config', 'saves/mc0', 'saves/mc1', 'states', 'screenshots']) {
    assert.ok(module.FS.isDir(module.FS.stat(root + '/' + name).mode));
  }
  module._Ps2Pause(1);
  module._Ps2Pause(0);
  await advance(4);
  assert.equal(module._emulation_host_load_state(0), 0, 'missing state must stay unavailable');
  module._emulation_host_set_button(0, 3, 1, 1);
  await advance(16);
  module._Emulation_BrowserReleaseAll();
  await advance(2);
  module._Ps2Pause(1);
  await until('pause', state => state === 3);
  const pausedFrame = module._Ps2Frames();
  await wait(120);
  assert.equal(module._Ps2Frames(), pausedFrame);
  assert.equal(module._emulation_host_save_state(0), 1);
  assert.equal(module._emulation_host_save_state(0), 0, 'reject a second outstanding save');
  assert.equal(await until('saved', () => module._Ps2StateResult()), 1);
  const stateBytes = module.FS.stat(stateFile).size;
  assert.ok(stateBytes > 0);
  checkSprite(0x80dce875);
  module._emulation_host_set_button(0, 4, 1, 1);
  module._Ps2Pause(0);
  await advance(4);
  module._Ps2Pause(1);
  await until('pause with Cross', state => state === 3);
  assert.equal(module._emulation_host_save_state(0), 1);
  assert.equal(await until('replaced', () => module._Ps2StateResult()), 1);
  assert.equal(module.FS.analyzePath(stateFile + '.pending').exists, false);
  checkSprite(0x809460ff);
  module._Emulation_BrowserReleaseAll();
  module._Ps2Pause(0);
  await advance(4);
  const moved = await stop();
  assert.ok(module.FS.stat(root + '/config/config.xml').size > 0);
  assert.ok(moved > 288, 'the guest must receive a D-pad press');
  for (const sprite of sprites) assert.equal(sprite.right, moved + 64);
  await boot();
  const initial = await stop();
  assert.equal(initial, 288, 'the unmodified guest must start at its initial coordinate');
  await boot();
  assert.equal(module._emulation_host_load_state(0), 1);
  assert.equal(await until('restored', () => module._Ps2StateResult()), 1);
  await advance(4);
  const restored = await stop();
  assert.equal(restored, moved, 'guest coordinate must survive state reload');
  if (!wide) {
    // A valid ISO9660 volume may contain no bootable PS2 game. Remove just
    // the boot record, then verify recovery and another clean launch.
    const read = module.readDiscChunk;
    module.readDiscChunk = async (start, count) => {
      const chunk = await read(start, count);
      if (start === 0) {
        const offset = Buffer.from(chunk).indexOf('SYSTEM.CNF;1');
        assert.ok(offset > 0);
        chunk[offset] = 88;
      }
      return chunk;
    };
    const accepted = module.ccall('Ps2Boot', 'number', ['number', 'string', 'string'], [size, id, root]);
    assert.equal(accepted, 1);
    await until('rejected', state => state === 4);
    module._emulation_host_shutdown();
    await until('stopped', state => state === 0);
    assert.match(diagnostics.join('\n'), /SYSTEM\.CNF/);
    module.readDiscChunk = read;
    await boot();
    assert.equal(await stop(), 288);
  }
  assert.ok(samples.frames > 0 && ranges.length > 0);
  assert.equal(samples.nonzero, 0, 'this test disc has no sound');
  assert.equal(module.FS.analyzePath('/dev/ps2-media.iso').exists, false);
  if (wide) {
    assert.deepEqual(unexpected, []);
    assert.deepEqual(new Set(ranges.map(([position]) => position)), new Set(windows.keys()));
    assert.ok(ranges.length <= 15, 'mount and boot must use a bounded number of requests');
  }
  console.log(JSON.stringify({ initial, moved, restored, stateBytes, samples, sprites, ranges, trace }, null, 2));
}
try {
  await exercise();
  await image.close();
  // Emscripten keeps its pthread pool alive in the no-exit browser build.
  process.exit(0);
} catch (error) {
  console.error(error, diagnostics, trace);
  process.exit(1);
}
