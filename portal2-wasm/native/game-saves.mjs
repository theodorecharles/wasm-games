// Single-player only. Save the engine's finished JSAV container. The
// temporary per-level files and all other browser mounts remain private.
const limit=32*1024*1024;
const paths=['/userdata/save/browser.sav','/userdata/SAVE/browser.sav'];
const database='portal2.local.solo.v1';
export function validateSave(bytes) {
  if(!(bytes instanceof Uint8Array) || bytes.length<24 || bytes.length>limit)
    throw Error('Invalid save size');
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
  const read=i=>view.getUint32(i,true);
  if(read(0)!==0x5641534a || read(4)!==0x74) throw Error('Incompatible game save');
  if(!read(8) || !read(12) || !read(16) || read(12)>read(16) || 20+read(8)+read(16)>=bytes.length)
    throw Error('Invalid save header');
}
async function digest(bytes) {
  const value=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(value),b=>b.toString(16).padStart(2,'0')).join('');
}
// Keep the existing store and "solo" key so an earlier local build can
// still read the current manual save. The QA slot never enters the menu.
const manual=['solo','history-1','history-2','history-3','history-4','history-5'];
const visible=[...manual,'auto','import'];
export const maxSaveBytes=limit;

export function savedMap(bytes) {
  validateSave(bytes);
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
  const count=view.getUint32(12,true),start=20+view.getUint32(16,true);
  if(count>65536 || start>1024*1024) throw Error('Unexpected save symbol table');
  const decode=part=>new TextDecoder('latin1').decode(part);
  const strings=decode(bytes.subarray(20,start)).split('\0');
  if(strings.length!==count+1 || strings[count]!=='') throw Error('Incomplete save symbols');
  const end=start+view.getUint32(8,true);
  let pos=start;
  function field(name,size) {
    if(pos+4+size>end) throw Error('Truncated save field');
    if(view.getUint16(pos,true)!==size || strings[view.getUint16(pos+2,true)]!==name)
      throw Error('Unexpected '+name+' field');
    pos+=4+size;
    return pos-size;
  }
  if(!view.getUint32(field('GameHeader',4),true)) throw Error('Empty save header');
  const at=field('mapName',128);
  const name=bytes.subarray(at,at+128);
  const nul=name.indexOf(0);
  const map=decode(name.subarray(0,nul));
  if(nul<=0 || !/^sp_[a-z0-9_]+$/.test(map)) throw Error('Missing saved map');
  return map;
}

function transaction(mode,prepare) {
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open(database,1);
    open.onupgradeneeded=()=>open.result.createObjectStore('saves');
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result;
      let tx;
      try {
        tx=db.transaction('saves',mode);
        tx.onabort=()=>reject(tx.error || Error('Save transaction interrupted'));
        const result=prepare(tx.objectStore('saves'));
        tx.oncomplete=()=>resolve(result());
      } catch(error) {
        tx?.abort();
        reject(error);
      } finally {db.close();}
    };
  });
}

function slot(key,record) {
  if(key!=='test' && !visible.includes(key)) throw Error('Invalid save slot');
  if(record && !['test','solo','auto','import'].includes(key)) throw Error('Read-only save slot');
  return transaction(record?'readwrite':'readonly',store=>{
    if(record && key==='solo') {
      // Schedule reads before writes, then rotate inside this transaction.
      // If any write exceeds quota, IndexedDB rolls back the whole rotation.
      for(let i=manual.length-1;i>0;i--) {
        const request=store.get(manual[i-1]);
        request.onsuccess=()=>{
          if(request.result) store.put(request.result,manual[i]);
          else store.delete(manual[i]);
        };
      }
    }
    const request=record?store.put(record,key):store.get(key);
    return ()=>request.result;
  });
}
async function verify(value,expectedHash) {
  if(!value || !paths.includes(value.path) || !Number.isSafeInteger(value.saved) ||
     value.saved<=0 || value.saved>8.64e15) throw Error('No local single-player save');
  validateSave(value.bytes);
  if(value.hash!==await digest(value.bytes)) throw Error('Damaged game save');
  if(expectedHash && value.hash!==expectedHash) throw Error('The save list changed. Please select your save again.');
  return value;
}
export async function listSaves() {
  const records=await transaction('readonly',store=>{
    const reads=visible.map(key=>store.get(key));
    return ()=>reads.map(read=>read.result);
  });
  const rows=[];
  for(const [i,value] of records.entries()) {
    if(!value) continue;
    const key=visible[i];
    try {
      const {hash,saved,bytes}=await verify(value);
      rows.push({key,hash,saved,map:savedMap(bytes),size:bytes.length});
    } catch(error) {
      rows.push({key,error:error.message});
    }
  }
  return rows.sort((a,b)=>(b.saved||0)-(a.saved||0));
}
// Browser exports contain the finished server, client and entity files
// for one active map. Reject incomplete transfers before offering Load.
function checkBundle(bytes,map) {
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
  const expect=new Set(['HL1','HL2','HL3'].map(ext=>map+'.'+ext));
  let pos=20+view.getUint32(8,true)+view.getUint32(16,true);
  if(pos+4>bytes.length || view.getUint32(pos,true)!==expect.size) throw Error('Incomplete save bundle');
  pos+=4;
  while(expect.size) {
    if(pos+264>bytes.length) throw Error('Truncated save bundle');
    const field=bytes.subarray(pos,pos+260);
    const end=field.indexOf(0);
    const name=new TextDecoder('latin1').decode(field.subarray(0,end));
    if(end<=0 || !expect.delete(name)) throw Error('Unexpected saved level file');
    const size=view.getUint32(pos+260,true);
    if(!size) throw Error('Empty saved level file');
    pos+=264+size;
  }
  if(pos!==bytes.length) throw Error('Save file length mismatch');
}
export async function importSave(bytes,maps) {
  // A temporary slot for a local JSAV. It does not overwrite Continue
  // or the player's manual history. Verify the embedded level first.
  validateSave(bytes);
  const copy=new Uint8Array(bytes);
  const map=savedMap(copy);
  if(!maps.includes(map)) throw Error('Save requires a map outside this campaign');
  checkBundle(copy,map);
  const record={path:paths[1],saved:Date.now(),hash:await digest(copy),bytes:copy};
  await slot('import',record);
  return {key:'import',map,hash:record.hash,saved:record.saved,size:copy.length};
}
export async function savedAt() {
  const value=await slot('solo');
  if(!value) return null;
  return (await verify(value)).saved;
}
export async function saveGame(wasm,key) {
  // A load can leave a lowercase staging file alongside the engine's
  // uppercase SAVE directory. Preserve IndexedDB if no new native data
  // appeared. Never report a fresh timestamp for the old checkpoint.
  if(!['test','solo','auto'].includes(key)) throw Error('Invalid save slot');
  const exists=path=>wasm.FS.analyzePath(path).exists;
  const before=new Map();
  for(const path of paths) if(exists(path)) before.set(path,await digest(wasm.FS.readFile(path)));
  const result=wasm._save_game();
  if(result===0 || (result===-2 && key==='auto'))
    throw Object.assign(Error('This part of the map does not allow saving yet.'),{retrySave:true});
  if(result!==1) throw Error('Engine save failed ('+result+')');
  for(const path of paths) {
    if(!exists(path)) continue;
    const bytes=new Uint8Array(wasm.FS.readFile(path));
    const hash=await digest(bytes);
    if(before.get(path)===hash) continue;
    validateSave(bytes);
    const saved=Date.now();
    await slot(key,{hash,bytes,saved,path});
    return {hash,size:bytes.length,saved};
  }
  throw Error('Engine did not write a new save. The previous checkpoint is intact.');
}
// Measured in active game ticks. A restore and a duplicate map report
// never cause an autosave. Wait for the scene to settle after a transition.
export function checkpointClock() {
  let current,due=Infinity,attempts=0;
  return {
    observe(map,elapsed) {
      if(!map || current===map) return;
      due=current?elapsed+180:Infinity;
      attempts=0;
      current=map;
    },
    cancel() {due=Infinity;},
    ready(elapsed) {
      if(elapsed<due) return false;
      attempts++;
      due=Infinity;
      return true;
    },
    defer(elapsed) {
      if(attempts>=6) return false;
      due=elapsed+300;
      return true;
    }
  };
}
export async function readSave(key,expectedHash) {
  return verify(await slot(key),expectedHash);
}
export async function restoreGame(wasm,key,expectedHash) {
  const {bytes,hash,saved,path}=await readSave(key,expectedHash);
  wasm.FS.mkdirTree(path.slice(0,path.lastIndexOf('/')));
  wasm.FS.writeFile(path,bytes);
  return {hash,size:bytes.length,saved};
}
