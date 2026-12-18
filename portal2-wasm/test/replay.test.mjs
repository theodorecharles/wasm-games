import assert from 'node:assert/strict';
import test from 'node:test';
import {validReplay} from '../native/factory-run.mjs';
import {readReplay} from '../scripts/chrome-replay.mjs';

const level={name:'sp_a1_intro1.bsp'};
function sample() {
  const data=Buffer.alloc(1200).subarray(3);
  data.write('HL2DEMO');
  data.writeInt32LE(4,8);
  data.writeInt32LE(2001,12);
  data.write('sp_a1_intro1',536);
  data.write('portal2',796);
  data.writeInt32LE(1618,1060);
  return data;
}

test('Local replay header must refer to a mounted solo map in this game',()=>{
  assert(validReplay(sample(),[level]));
  assert(!validReplay(sample(),[]));
  for(const [offset,newValue] of [[0,'BAD'],[536,'mp_coop_laser'],[796,'hl2']]) {
    const data=sample();
    data.write(newValue,offset);
    assert(!validReplay(data,[level]));
  }
});
test('Local replay rejects unknown protocols, clock rollover, truncated and oversized data',()=>{
  assert(!validReplay(sample().subarray(0,1072),[level]));
  assert(!validReplay(null,[level]));
  for(const [offset,newValue] of [[8,3],[12,24],[1060,-62],[1060,0]]) {
    const data=sample();
    data.writeInt32LE(newValue,offset);
    assert(!validReplay(data,[level]));
  }
  const large=Buffer.alloc(16*1024*1024+1);
  sample().copy(large);
  assert(!validReplay(large,[level]));
});

test('Pinned local replay set covers the opening to the finale',{skip:!process.env.PORTAL2_DEMOS},()=>{
  const folder=process.env.PORTAL2_DEMOS;
  const maps=new Set();
  let commands=0;
  for(let id=1;id<=107;id++) {
    const {row,bytes}=readReplay(folder,id);
    maps.add(row.map);
    commands+=row.inputs;
    assert(validReplay(bytes,[{name:row.map+'.bsp'}]));
    assert.equal(bytes.readInt32LE(1060),row.ticks);
  }
  assert.equal(commands,286863);
  assert.equal(maps.size,62);
  assert.equal(readReplay(folder,1).row.map,'sp_a1_intro1');
  assert.equal(readReplay(folder,10).row.map,'sp_a1_wakeup');
  assert.equal(readReplay(folder,107).row.map,'sp_a4_finale4');
  assert.throws(()=>readReplay(folder,108));
});
