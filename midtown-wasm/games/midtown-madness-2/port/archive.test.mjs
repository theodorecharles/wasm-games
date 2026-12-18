import test from 'node:test';
import assert from 'node:assert/strict';
import { crc32, deflateRawSync } from 'node:zlib';
import { openArchive } from './archive.mjs';
import { createDave } from './fixtures.mjs';

const data = Buffer.from('An independently generated test entry.\n'.repeat(8));
const name = Buffer.from('City\\Test.pkg');

const dave = compressed => createDave(name, data, compressed);

function zip(compressed = false) {
  const bytes = compressed ? deflateRawSync(data) : data;
  const extra = Buffer.from([0xfe, 0xca, 0, 0]);
  const local = Buffer.alloc(30);
  local.writeUInt32LE(0x04034b50);
  local.writeUInt16LE(20, 4);
  local.writeUInt16LE(compressed ? 8 : 0, 8);
  local.writeUInt32LE(crc32(data), 14);
  local.writeUInt32LE(bytes.length, 18);
  local.writeUInt32LE(data.length, 22);
  local.writeUInt16LE(name.length, 26);
  local.writeUInt16LE(extra.length, 28);
  const directory = Buffer.alloc(46);
  directory.writeUInt32LE(0x02014b50);
  local.copy(directory, 6, 4, 28);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50);
  end.writeUInt16LE(1, 8);
  end.writeUInt16LE(1, 10);
  end.writeUInt32LE(directory.length + name.length, 12);
  end.writeUInt32LE(local.length + name.length + extra.length + bytes.length, 16);
  const comment = Buffer.from('test');
  end.writeUInt16LE(comment.length, 20);
  return Buffer.concat([local, name, extra, bytes, directory, name, end, comment]);
}

for (const [format, create] of [['DAVE', dave], ['ZIP', zip]]) {
  for (const compressed of [false, true]) {
    test(format + (compressed ? ' raw deflate' : ' stored') + ' lookup and exact read', async () => {
      const archive = await openArchive(new Blob([create(compressed)]));
      assert.equal(archive.format, format);
      assert.equal(archive.files.length, 1);
      assert.equal(archive.files[0].size, data.length);
      assert.deepEqual(Buffer.from(await archive.read('CITY/test.PKG')), data);
      await assert.rejects(archive.read('missing'), /Missing/);
    });
  }
}

test('DAVE rejects bad offsets and unterminated strings', async () => {
  for (const [offset, value, reason] of [
    [4, 0xffffffff, /index/], [8, 0, /overlap/], [12, name.length, /unterminated/],
    [2048, 0xffffffff, /name/], [2052, 0, /overlap/], [2060, 0xffffffff, /outside/]
  ]) {
    const file = dave();
    file.writeUInt32LE(value, offset);
    await assert.rejects(openArchive(new Blob([file])), reason);
  }
});

test('DAVE excludes directory markers but preserves their files', async () => {
  const file = dave();
  const folder = Buffer.from('City\\\0');
  const names = Buffer.concat([folder, name, Buffer.from([0])]);
  file.writeUInt32LE(2, 4);
  file.writeUInt32LE(32, 8);
  file.writeUInt32LE(names.length, 12);
  file.copy(file, 2064, 2048, 2064);
  file.fill(0, 2048, 2064);
  file.writeUInt32LE(folder.length, 2064);
  names.copy(file, 2080);
  const archive = await openArchive(new Blob([file]));
  assert.equal(archive.files.length, 1);
  assert.deepEqual(Buffer.from(await archive.read('city/test.pkg')), data);
});

test('DAVE enforces both limits on expanded size', async () => {
  for (const delta of [-1, 1]) {
    const file = dave(true);
    file.writeUInt32LE(data.length + delta, 2056);
    const archive = await openArchive(new Blob([file]));
    await assert.rejects(archive.read('city/test.pkg'), /declared size/);
  }
});

test('ZIP validates the local record and payload against its directory', async () => {
  for (const [offset, reason] of [[0, /header/], [30, /header/], [34 + name.length, /checksum/]]) {
    const file = zip();
    file[offset] ^= 1;
    const archive = await openArchive(new Blob([file]));
    await assert.rejects(archive.read('city/test.pkg'), reason);
  }
});

test('rejects unsupported formats and truncated files', async () => {
  await assert.rejects(openArchive(new Blob([Buffer.alloc(20)])), /DAVE or ZIP/);
  await assert.rejects(openArchive(new Blob([zip().subarray(0, -1)])), /DAVE or ZIP/);
  await assert.rejects(openArchive(new Blob([dave().subarray(0, 512)])), /outside/);
});
