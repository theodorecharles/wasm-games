import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import { validateUt99Installation as validate } from '../web/data-validator.mjs';

const catalog = JSON.parse(fs.readFileSync(new URL('../web/wasm-game-data.json', import.meta.url), 'utf8'));
const limits = catalog.mediaLibrary.validator;
const files = [
  'system/core.U', 'system/engine.u', 'SYSTEM/BOTPACK.U', 'System/Default.ini', 'System/DefUser.ini',
  'Maps/Entry.unr', 'Maps/CityIntro.unr', 'Maps/DM-X.unr', 'Music/M.umx', 'Sounds/S.uax', 'Textures/T.utx'
].map(name => ({ name, size: 50, async read() { return Uint8Array.of(0xc1, 0x83, 0x2a, 0x9e); } }));

test('mixed-case installation validates within the declared bundle read budget', async () => {
  let total = 0;
  const result = await validate({ files: files.map(file => ({
    ...file, async read(offset, length) {
      assert.equal(offset, 0);
      assert(length <= limits.maxReadBytes);
      total += length;
      return file.read();
    }
  })) });
  assert.equal(result.accepted, true);
  assert.equal(result.primary, 'system/core.U');
  assert.equal(result.metadata.maps, 3);
  assert(total <= limits.maxTotalReadBytes);
});

test('rejects missing reset defaults, placeholders, unscannable packages and no playable map', async () => {
  for (const name of ['System/Default.ini', 'System/DefUser.ini', 'Music/M.umx', 'Sounds/S.uax',
    'Textures/T.utx', 'Maps/DM-X.unr']) {
    const rest = files.filter(file => file.name !== name);
    for (const substitute of [name + '.txt', name.replace('/', '/nested/')]) {
      const result = await validate({ files: [...rest, { ...files[0], name: substitute }] });
      assert.equal(result.accepted, false, name);
    }
  }
});

test('rejects corrupt package headers including both startup maps', async () => {
  for (const bad of files.filter(file => !file.name.endsWith('.ini'))) {
    const result = await validate({
      files: files.map(file => file === bad ? { ...file, read: () => new Uint8Array(4) } : file)
    });
    assert.equal(result.accepted, false, bad.name);
    assert(result.error.includes(bad.name));
  }
});

function config(name, text) {
  const bytes = new TextEncoder().encode(text);
  return { name: 'System/' + name, size: bytes.length, read: (offset, length) => bytes.slice(offset, offset + length) };
}

test('both stock startup maps are required when no override is present', async () => {
  for (const name of ['Maps/Entry.unr', 'Maps/CityIntro.unr']) {
    const result = await validate({ files: files.filter(file => file.name !== name) });
    assert.equal(result.accepted, false);
    assert(result.error.includes(name));
  }
});

test('the effective URL section selects and verifies the real startup maps, including custom replacements', async () => {
  const custom = [
    ...files.filter(file => !/Entry|CityIntro/.test(file.name)),
    { ...files[0], name: 'Maps/CustomEntry.unr' },
    config('UnrealTournament.ini', '[URL]\r\nLocalMap=bad.unr'),
    config('SE-UnrealTournament.ini', '[url]\r\nentrymap=..\\Maps\\CustomEntry\r\nLocalMap = DM-X.UNR#Gate\r\n[Other]\r\nLocalMap=bad')
  ];
  assert.equal((await validate({ files: custom })).accepted, true);
  const missing = await validate({ files: custom.filter(file => file.name !== 'Maps/CustomEntry.unr') });
  assert.match(missing.error, /Maps\/CustomEntry\.unr/);
  const missingLocal = await validate({ files: [...files, config('UnrealTournament.ini', '[URL]\nLocalMap=Missing')] });
  assert.match(missingLocal.error, /Maps\/Missing\.unr/);
  const corrupt = await validate({ files: custom.map(file => file.name === 'Maps/CustomEntry.unr'
    ? { ...file, read: () => new Uint8Array(4) } : file) });
  assert.match(corrupt.error, /CustomEntry\.unr is not an Unreal package/);
});
