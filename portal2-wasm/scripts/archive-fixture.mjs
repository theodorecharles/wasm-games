// Derive the expected effective Game search path from the installed indexes.
// This writes no content. Only the test runner has access to the filenames.
import {lstatSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {openVpk} from '../../source-wasm/scripts/vpk-reader.mjs';
import {steamApps,installation} from './inspect.mjs';
import assert from 'node:assert/strict';
assert.equal(installation(steamApps).status,'installed');
const dir=join(steamApps,'common/Portal 2');
const seen=new Map(), files=new Set();
for(const mount of ['update','portal2_dlc2','portal2_dlc1','portal2']) {
  const name=mount+'/pak01_dir.vpk';
  files.add(name);
  const pack=openVpk(join(dir,name));
  try {
    for(const {path,crc,length,offset,archive,preload} of pack.entries) {
      const existing=seen.get(path);
      if(existing) { if(existing.crc!==crc) existing.override=true; continue; }
      const file=length && archive!==0x7fff ? mount+'/pak01_'+String(archive).padStart(3,'0')+'.vpk' : name;
      files.add(file);
      seen.set(path,{path,crc,size:length+preload.length,file,offset,preload:preload.length});
    }
  } finally { pack.close(); }
}
for(const file of files) {
  const stat=lstatSync(join(dir,file));
  assert(stat.isFile() && stat.size>0 && stat.size<0x80000000,file);
}
const full=[...seen.values()].sort((a,b)=>a.file.localeCompare(b.file)||a.offset-b.offset);
const cases=new Map();
for(const row of full) {
  const key=row.file;
  if(row.size && (!cases.has(key) || cases.get(key).size>row.size)) cases.set(key,row);
  if(row.size && row.preload && row.size!==row.preload && !cases.has('split')) cases.set('split',row);
  if(row.override && row.size && !cases.has('override')) cases.set('override',row);
}
const samples=[...new Set(cases.values())];
assert(samples.some(r=>r.override) && samples.some(r=>r.preload && r.size!==r.preload));
for(const [suffix,entries] of [['sample',samples],['full',full]]) {
  writeFileSync(join('.work/compile',process.env.PORTAL2_CANDIDATE==='1'?'candidate':'factories','archives-'+suffix+'.json'),JSON.stringify({paths:[...files],entries})+'\n');
}
console.log(files.size,'archive files,',full.length,'effective paths,',samples.length,'sampled entries');
