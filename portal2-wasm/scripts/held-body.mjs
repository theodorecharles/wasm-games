// Read the server-side attachment from a saved solo game. Compare the
// body's recorded location to the target in the same physics controller.
import assert from 'node:assert/strict';
import {savedMap} from './save-map.mjs';

function serverFile(save) {
  const map=savedMap(save);
  let offset=20+save.readUInt32LE(8)+save.readUInt32LE(16);
  const count=save.readUInt32LE(offset);
  offset+=4;
  for(let i=0;i<count;i++){
    const name=save.toString('latin1',offset,offset+260).split('\0')[0];
    const size=save.readUInt32LE(offset+260);
    offset+=264;
    assert(offset+size<=save.length);
    if(name===map+'.HL1') return save.subarray(offset,offset+size);
    offset+=size;
  }
  throw Error('No server save for current map');
}

export function heldBody(save) {
  const data=serverFile(save);
  assert.equal(data.toString('latin1',0,4),'VALV');
  const end=24+data.readUInt32LE(8);
  const labels=data.toString('latin1',24,end).split('\0');
  assert.equal(labels.length,data.readUInt32LE(12)+1);
  const start=end+data.readUInt32LE(16);
  const key=(name,length)=>{
    const bytes=Buffer.alloc(4);
    bytes.writeUInt16LE(length);
    const id=labels.indexOf(name);
    assert(id>=0,'Missing physics field '+name);
    bytes.writeUInt16LE(id,2);
    return bytes;
  };
  function field(name,length,from=start,stop=data.length) {
    const match=data.indexOf(key(name,length),from);
    assert(match>=from && match+4+length<=stop,'Missing '+name);
    return match+4;
  }
  const controller=field('CGrabController',4);
  const attached=data.readUInt32LE(field('m_attachedEntity',4,controller));
  assert.equal(data.readUInt32LE(field('m_hAttachedObject',4)),attached,'Detached');
  const header=key('PhysObjectHeader_t',4);
  let entry=start;
  for(;;){
    entry=data.indexOf(header,entry+1);
    assert(entry!==-1,'Missing held physics object');
    if(data.readUInt32LE(entry+20)===attached) break;
  }
  const next=data.indexOf(header,entry+4);
  const limit=next===-1?data.length:next;
  const state=field('vphysics_save_cphysicsobject_t',4,entry,limit);
  const vec=i=>[0,4,8].map(n=>data.readFloatLE(i+n));
  const origin=vec(field('origin',12,state,limit));
  const target=vec(field('targetPosition',12,controller));
  const sleep=data.indexOf(key('isAsleep',1),state);
  const asleep=sleep>=0 && sleep+5<=limit && data[sleep+4]===1;
  const error=Math.hypot(...origin.map((p,i)=>p-target[i]));
  assert(Number.isFinite(error));
  return {attached,origin,target,error,asleep};
}
