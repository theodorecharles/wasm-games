import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {archiveSave} from '../scripts/manual-play.mjs';
import {readCheckpoint} from '../scripts/chamber-input.mjs';
import {savedMap} from '../scripts/save-map.mjs';

function fixture() {
  const table=Buffer.from('GameHeader\0mapName\0');
  const fields=Buffer.alloc(140);
  fields.writeUInt16LE(4);
  fields.writeUInt32LE(1,4);
  fields.writeUInt16LE(128,8);
  fields.writeUInt16LE(1,10);
  fields.write('sp_a1_intro7',12);
  const header=Buffer.alloc(20);
  [0x5641534a,0x74,fields.length,2,table.length].forEach((v,i)=>header.writeUInt32LE(v,4*i));
  return Buffer.concat([header,table,fields,Buffer.from('sp_a1_intro6\0')]);
}
test('the primary save field identifies the current level even with an earlier name in the payload',()=>{
  const b=fixture();
  assert.equal(savedMap(b),'sp_a1_intro7');
  assert.equal(savedMap(Buffer.concat([Buffer.alloc(2),b]).subarray(2)),'sp_a1_intro7');
  b.writeUInt32LE(28,8);
  assert.throws(()=>savedMap(b),/Truncated/);
  b.writeUInt32LE(140,8);
  b.writeUInt32LE(3,12);
  assert.throws(()=>savedMap(b),/symbols/);
});
test('a local player backup restores exact bytes and cannot silently replace an older copy',t=>{
  const dir=mkdtempSync(join(tmpdir(),'solo-check-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const bytes=fixture();
  const checkpoint={saved:1797127146001,path:'/userdata/SAVE/browser.sav',size:bytes.length,
    hash:createHash('sha256').update(bytes).digest('hex')};
  const views=[{map:'sp_a1_intro7',elapsed:390,pose:[0,12,6,4,-65,0]}];
  const data={checkpoint,views,encoded:bytes.toString('base64')};
  const previous='f'.repeat(64);
  assert.throws(()=>archiveSave(dir,checkpoint.hash,data));
  assert.throws(()=>archiveSave(dir,previous,{...data,views:[{...views[0],map:'sp_a1_intro6'}]}));
  const id=archiveSave(dir,previous,data);
  assert.equal(id,'player-save-1797127146001');
  assert.throws(()=>archiveSave(dir,previous,data),/EEXIST/);
  assert.throws(()=>readCheckpoint(id,'test',dir));
  const loaded=readCheckpoint(id,'solo',dir);
  assert.deepEqual(loaded.bytes,bytes);
  assert.equal(loaded.host.previousHash,previous);
  bytes[bytes.length-1]++;
  writeFileSync(join(dir,id,'chamber.sav'),bytes);
  assert.throws(()=>readCheckpoint(id,'solo',dir));
});
