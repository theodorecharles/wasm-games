// Reopen a checkpoint made by the normal opening playthrough. Only the
// temporary QA profile gets a new slot. Existing save entries are never
// touched. The native container is passed through intact.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {lstatSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {atCheckpoint,checkpoints} from './campaign-cases.mjs';
import {savedMap} from './save-map.mjs';

export function readCheckpoint(receipt,slot='test',root='.work/receipts') {
  assert(['test','solo'].includes(slot));
  const name=/^([a-z-]+)-[0-9]{13}$/.exec(receipt)?.[1];
  const manual=name==='player-save';
  assert(manual || Object.hasOwn(checkpoints,name),'Provide a checkpoint receipt in PORTAL2_CHECKPOINT');
  const dir=join(root,receipt);
  const path=join(dir,'chamber.sav');
  const info=lstatSync(path);
  assert(info.isFile() && info.size<=32*1024*1024 && lstatSync(dir).isDirectory());
  const host=JSON.parse(readFileSync(join(dir,'checkpoint.json')));
  const bytes=readFileSync(path);
  const opening=name==='factories-chamber';
  if(opening) assert(host.rideBenchmark.elapsed>=19800);
  else {
    assert.equal(slot,'solo');
    assert(host.previousHash && host.previousHash!==host.checkpoint.hash,'Stale checkpoint');
  }
  const map=opening?(host.map??checkpoints[name].map):host.map;
  assert.equal(savedMap(bytes),map,'Checkpoint map differs from the native save');
  if(manual) {
    assert.equal(receipt,'player-save-'+host.checkpoint.saved);
    assert.match(host.previousHash,/^[a-f0-9]{64}$/);
    const view=JSON.parse(readFileSync(join(dir,'views.json'))).at(-1);
    assert.equal(view.map,map);
    assert(Number.isInteger(view.elapsed) && view.elapsed>=0 && view.elapsed===host.elapsed);
    assert(Array.isArray(view.pose) && view.pose.length===6 && view.pose.every(Number.isFinite));
    assert.deepEqual(view.pose,host.savedView);
  } else assert(atCheckpoint(name,{map,elapsed:host.elapsed,pose:host.savedView}),'Checkpoint location does not match '+name);
  assert.equal(host.checkpoint.size,bytes.length);
  assert.equal(host.checkpoint.hash,createHash('sha256').update(bytes).digest('hex'));
  assert(!host.checkpoint.path || ['/userdata/save/browser.sav','/userdata/SAVE/browser.sav'].includes(host.checkpoint.path));
  return {name,host,bytes};
}

export async function stageChamber(page,receipt,slot='test') {
  const {host,bytes}=readCheckpoint(receipt,slot);
  await page.evaluate(async ({base64,checkpoint,slot})=>{
    const {validateSave}=await import(new URL('private/factories/game-saves.mjs',location.href));
    const bytes=Uint8Array.from(atob(base64),x=>x.charCodeAt(0));
    validateSave(bytes);
    await new Promise((resolve,reject)=>{
      const open=indexedDB.open('portal2.local.solo.v1',1);
      open.onupgradeneeded=()=>open.result.createObjectStore('saves');
      open.onerror=()=>reject(open.error);
      open.onsuccess=()=>{
        const db=open.result;
        const tx=db.transaction('saves','readwrite');
        tx.onabort=()=>reject(tx.error);
        tx.oncomplete=()=>resolve();
        tx.objectStore('saves').add({...checkpoint,bytes,path:checkpoint.path||'/userdata/save/browser.sav'},slot);
        db.close();
      };
    });
  },{slot,base64:bytes.toString('base64'),checkpoint:host.checkpoint});
  return host;
}
