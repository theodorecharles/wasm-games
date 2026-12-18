import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,rmSync,symlinkSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,dirname} from 'node:path';
import {roomBytes,mergeRoomReads} from '../scripts/room-input.mjs';
import {displayInputs,surfaceFiles} from '../native/runtime-modules.mjs';

test('renderer reads extend only declared archive ranges',()=>{
  const path='portal2/pak01_000.vpk';
  const layout=[{path,ranges:[[16,24],[32,38]]}];
  const original=structuredClone(layout);
  const merged=mergeRoomReads(layout,[path],[[[48,52],[24,35],[3,9],[7,19]]]);
  assert.deepEqual(merged,[{path,ranges:[[3,38],[48,52]]}]);
  assert.deepEqual(layout,original);
  assert.throws(()=>mergeRoomReads(layout,['elsewhere'],[[]]));
  for(const bad of [[-1,9],[3,1],[0,100*1024*1024],[1,2.5]])
    assert.throws(()=>mergeRoomReads(layout,[path],[[bad]]));
});
function samples(t) {
  const dir=mkdtempSync(join(tmpdir(),'opening-room-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const file=join(dir,'index.json'),map='portal2/maps/sp_a1_intro1.bsp';
  const script='scripts/vscripts/transitions/sp_transition_list.nut';
  for(const name of [map,'portal2/'+script,'update/'+script,'platform/resource/linux_fonts/DejaVuSans.ttf',
      ...surfaceFiles.map(s=>'portal2/scripts/'+s),...displayInputs]) {
    mkdirSync(dirname(join(dir,name)),{recursive:true});
    writeFileSync(join(dir,name),name===map?'abcdefghij':'extras');
  }
  return {map,dir,read(layout,modelConfig=true,inputs=modelConfig?displayInputs:[]) {
    writeFileSync(file,JSON.stringify({layout,modelConfig,displayInputs:inputs==='legacy'?undefined:inputs}));
    return roomBytes(dir,file);
  }};
}

test('replay reads only the measured slices of compiled shaders',t=>{
  const {dir,map,read}=samples(t);
  const path='platform/shaders/fxc/test_ps20b.vcs';
  mkdirSync(dirname(join(dir,path)),{recursive:true});
  writeFileSync(join(dir,path),'0123456789');
  const base=[{path:map,ranges:[[0,1]]}];
  const spans=[[path,[[1,3],[6,8],[3,4]]]];
  const layout=mergeRoomReads(base,[],[],spans);
  assert.deepEqual(layout.at(-1),{path,ranges:[[1,4],[6,8]]});
  const packet=read(layout);
  assert.equal(packet.subarray(packet.readUInt32LE(0)+4).toString(),'a12367'+'extras'.repeat(6+displayInputs.length));
  assert.throws(()=>mergeRoomReads(base,[],[],spans.concat(spans)),/Mismatched/);
  assert.throws(()=>mergeRoomReads(base,[],[],[[path,[]]]),/shader/);
  for(const invalid of ['../test.vcs','platform/shaders/other/test.vcs','platform/shaders/fxc/test.dll',
      'platform/shaders/fxc/../../cfg/autoexec.vcs','platform/shaders/fxc/a/b.vcs']) {
    assert.throws(()=>mergeRoomReads(base,[],[],[[invalid,[[1,2]]]]),/shader/);
    assert.throws(()=>read([...base,{path:invalid,ranges:[[1,2]]}]),/Bad room file/);
  }
});

test('local room replay packs only the measured spans and known loose files',t=>{
  const {map,read}=samples(t);
  const packet=read([{path:map,ranges:[[1,3],[6,10]]}]);
  const offset=packet.readUInt32LE(0)+4;
  const entries=JSON.parse(packet.subarray(4,offset).toString());
  assert.equal(entries.length,7+displayInputs.length);
  assert.deepEqual(entries.slice(7).map(e=>e.path),displayInputs);
  const single=[{path:map,ranges:[[1,3]]}];
  const old=read(single,true,displayInputs.slice(0,5));
  assert.deepEqual(read(single,true,'legacy'),old);
  assert.deepEqual(JSON.parse(old.subarray(4,4+old.readUInt32LE(0))).slice(7).map(e=>e.path),displayInputs.slice(0,5));
  for(const invalid of [null,'steam.inf',['../steam.inf'],[displayInputs[1]],displayInputs.concat('unmeasured')])
    assert.throws(()=>read(single,true,invalid),/Invalid display input/);
  const prior=read([{path:map,ranges:[[1,3]]}],false);
  assert.equal(JSON.parse(prior.subarray(4,4+prior.readUInt32LE(0)).toString()).length,7);
  assert.deepEqual(entries[0].spans,[[1,3,0],[6,10,2]]);
  assert.equal(packet.subarray(offset).toString(),'bcghij'+'extras'.repeat(6+displayInputs.length));
});

test('room replay rejects links, arbitrary paths, overlapping and out-of-bounds reads',t=>{
  const {map,dir,read}=samples(t);
  const row={path:map,ranges:[[0,3]]};
  for(const ranges of [[[0,1],[0,3]],[[3,2]],[[0,11]],[[-1,2]],[[.25,1]]])
    assert.throws(()=>read([{path:map,ranges}]),/bounds/);
  assert.throws(()=>read([row,row]),/Bad room file/);
  assert.throws(()=>read([row,{path:'../index.json',ranges:[[0,1]]}]),/Bad room file/);
  symlinkSync(join(dir,map),join(dir,'portal2/pak01_000.vpk'));
  assert.throws(()=>read([row,{path:'portal2/pak01_000.vpk',ranges:[[0,1]]}]),/link/);
});
