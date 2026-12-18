// Full read-through without extracting retail content. The shared reader
// verifies each entry's payload and preload together against the VPK CRC.
import {openVpk} from '../../source-wasm/scripts/vpk-reader.mjs';
import {installation,steamApps} from './inspect.mjs';
import {join} from 'node:path';
import assert from 'node:assert/strict';

const state=installation(steamApps);
assert.equal(state.status,'installed');
let total=0, payload=0;
for(const mount of ['portal2','portal2_dlc1','portal2_dlc2','update']){
  const pack=openVpk(join(steamApps,'common/Portal 2',mount,'pak01_dir.vpk'));
  try{
    const ordered=pack.entries.sort((a,b)=>a.archive-b.archive||a.offset-b.offset);
    assert(ordered.length>0);
    for(const entry of ordered){
      assert(entry.length+entry.preload.length<=128*1024*1024,'Unexpectedly large VPK entry');
      payload+=pack.read(entry).length;
      total++;
    }
    console.log(mount,ordered.length,'entries passed');
  } finally {pack.close();}
}
assert.deepEqual(installation(steamApps),state,'Steam changed during the scan');
console.log({build:state.build,total,payload});
