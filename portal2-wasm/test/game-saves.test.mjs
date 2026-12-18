import test from 'node:test';
import assert from 'node:assert/strict';
import {validateSave,saveGame,readSave,restoreGame,savedAt} from '../native/game-saves.mjs';

test('only a bounded JSAV header with valid symbol and data spans reaches the engine',()=>{
  const data=new Uint8Array(123).subarray(2);
  const view=new DataView(data.buffer,data.byteOffset);
  [0x5641534a,0x74,50,7,11].forEach((v,i)=>view.setUint32(i*4,v,true));
  validateSave(data);
  for(const [at,value] of [[0,0],[4,0x73],[8,0xffffffff],[12,0],[12,15],[16,60]]) {
    const copy=data.slice();
    new DataView(copy.buffer).setUint32(at,value,true);
    assert.throws(()=>validateSave(copy));
  }
  assert.throws(()=>validateSave(data.slice(0,23)));
  assert.throws(()=>validateSave(null));
});

test('a map that disables saves cannot replace a previous checkpoint',async()=>{
  const FS={analyzePath:()=>({exists:false})};
  await assert.rejects(saveGame({FS,_save_game:()=>0},'test'),/does not allow saving/);
  await assert.rejects(saveGame({FS,_save_game:()=>-2},'test'),/Engine save failed/);
});

test('QA and solo saves stay separate and only intact containers can restore',async t=>{
  const rows=new Map();
  const original=Object.getOwnPropertyDescriptor(globalThis,'indexedDB');
  t.after(()=>{
    if(original) Object.defineProperty(globalThis,'indexedDB',original);
    else delete globalThis.indexedDB;
  });
  const db={
    close(){},
    transaction(table,mode) {
      assert.equal(table,'saves');
      const tx={objectStore:()=>({
        put(value,key) {
          assert.equal(mode,'readwrite');
          rows.set(key,structuredClone(value));
          return {result:key};
        },
        get(key){return {result:structuredClone(rows.get(key))};}
      })};
      queueMicrotask(()=>tx.oncomplete());
      return tx;
    }
  };
  Object.defineProperty(globalThis,'indexedDB',{configurable:true,value:{open(name){
    assert.equal(name,'portal2.local.solo.v1');
    const request={result:db};
    queueMicrotask(()=>request.onsuccess());
    return request;
  }}});
  const data=new Uint8Array(160),header=new DataView(data.buffer);
  [0x5641534a,0x74,50,7,11].forEach((n,i)=>header.setUint32(i*4,n,true));
  const writes=[];
  const files=new Map(),nativePath='/userdata/SAVE/browser.sav';
  const wasm={_save_game:()=>{files.set(nativePath,data.slice());return 1;},FS:{
    analyzePath:path=>({exists:files.has(path)}),
    readFile:path=>files.get(path),mkdirTree:path=>assert.equal(path,'/userdata/SAVE'),
    writeFile:(path,bytes)=>writes.push([path,bytes])
  }};
  const qa=await saveGame(wasm,'test');
  assert.equal(await savedAt(),null);
  files.set('/userdata/save/browser.sav',data.slice());
  data[122]=77;
  const solo=await saveGame(wasm,'solo');
  assert.notEqual(qa.hash,solo.hash);
  assert.equal(rows.get('solo').path,nativePath);
  assert.equal(rows.get('solo').bytes[122],77);
  await assert.rejects(saveGame(wasm,'solo'),/did not write a new save/);
  assert.equal(await savedAt(),solo.saved);
  assert.deepEqual(await restoreGame(wasm,'test'),qa);
  assert.deepEqual(await restoreGame(wasm,'solo'),solo);
  assert.equal(writes[0][1][122],0);
  assert.equal(writes[1][1][122],77);
  rows.get('test').bytes[122]++;
  await assert.rejects(restoreGame(wasm,'test'),/Damaged/);
  rows.get('solo').path='/userdata/cfg/custom.cfg';
  await assert.rejects(restoreGame(wasm,'solo'),/No local/);
  await assert.rejects(readSave('coop'),/Invalid save slot/);
  assert.equal(writes.length,2);
});
