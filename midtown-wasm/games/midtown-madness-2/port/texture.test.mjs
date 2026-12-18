import {strict as assert} from 'node:assert';
import {test} from 'node:test';
import {decodeTexture} from './texture.mjs';

function make(format, width = 2, height = 1, levels = 1, count = 2) {
  const stride = format < 17 ? 1 : format - 14;
  const start = format < 17 ? 1038 : 14;
  const bytes = new Uint8Array(new ArrayBuffer(start + count * stride + 7), 7);
  const view = new DataView(bytes.buffer, bytes.byteOffset);
  [width, height, format, levels, 1, 32769, 1].forEach((x, i) => view.setUint16(i * 2, x, true));
  return bytes;
}

test('palette indices 0 and 255, row order and alpha', () => {
  for (const format of [1, 14]) {
    const data = make(format, 1, 2);
    data.set([19, 29, 39, 255], 14);
    data.set([10, 20, 30, format === 1 ? 255 : 83], 14 + 255 * 4);
    data.set([255, 0], 1038);
    const output = decodeTexture(data);
    assert.deepEqual(output, {width: 1, height: 2,
      rgba: Uint8Array.of(30, 20, 10, format === 1 ? 255 : 83, 39, 29, 19, 255)});
  }
});

test('direct BGR and RGBA with odd dimensions, a lower mip and standalone storage', () => {
  for (const format of [17, 18]) {
    const data = make(format, 3, 1, 2, 4);
    const pixel = format === 17 ? [20, 30, 50] : [50, 30, 20, 70];
    data.set([...pixel, ...pixel, ...pixel], 14);
    const {rgba} = decodeTexture(data);
    data.fill(0);
    assert.deepEqual([...rgba], Array(3).fill([50, 30, 20, format === 17 ? 255 : 70]).flat());
  }
});

test('repeated terminal 1x1 in retail 16 and 32 square indexed maps', () => {
  for (const [size, count, levels] of [[16,342,6],[32,1366,7]]) {
    const bytes = make(1, size, size, levels, count);
    assert.equal(decodeTexture(bytes).rgba.length, size * size * 4);
    assert.throws(() => decodeTexture(bytes.subarray(0, -1)), /TEX/);
  }
});

test('unsupported format, bad dimensions, invalid level count, truncated and trailing data', () => {
  const extra = make(17, 2, 1, 1, 3);
  const multiple = make(14, 2, 1, 2, 3);
  const flag = make(1);
  flag[8] = 2;
  for (const invalid of [null, new Uint8Array(13), make(13), make(17, 0), make(14, 65535, 65535),
    make(1, 2, 1, 0), make(1, 2, 1, 3), flag, make(1).subarray(0, 1037), multiple.subarray(0, -1), extra])
    assert.throws(() => decodeTexture(invalid), /TEX/);
});
