import test from 'node:test';
import assert from 'node:assert/strict';
import {worldSolids,probeWorld} from '../scripts/physics.mjs';
import {drop,trace} from '../web/probes.mjs';

test('accept world solids only inside declared bounds and reject malformed sizes',()=>{
  const data=Buffer.alloc(100);
  data.writeInt32LE(80,4);
  data.writeInt32LE(4,8);
  data.writeInt32LE(1,12);
  data.writeInt32LE(76,16);
  data.write('VPHY',20);
  data.writeUInt32LE(256,24);
  data.writeUInt32LE(48,28);
  data.write('IVPS',92);
  assert.equal(worldSolids(data)[0].length,48);
  for (const [at,value] of [[0,1],[4,0],[8,5],[12,0],[12,2],[16,-1],[16,77],[20,0],[24,1],[28,50],[44,1],[92,0]]) {
    const bad=Buffer.from(data);
    bad.writeInt32LE(value,at);
    assert.throws(()=>worldSolids(bad));
  }
  assert.throws(()=>worldSolids(data.subarray(0,95)));
});

test('align the input for IVP and release the original allocation on error',()=>{
  let calls=0;
  const freed=[];
  const vm={HEAPU8:new Uint8Array(1024),
    _malloc:()=>calls++===0?8:256,
    _free:p=>freed.push(p),
    _floor_probe:p=>{assert.equal(p,16);return -2;}};
  assert.throws(()=>probeWorld(vm,[Buffer.alloc(48)],[1,2,3]),/Invalid IVP layout/);
  assert.deepEqual(freed,[256,8]);
  calls=freed.length=0;
  assert.throws(()=>drop(vm,Buffer.alloc(48),[1,2,3]),/Invalid IVP layout/);
  assert.deepEqual(freed,[256,8]);
});

test('script traces reject loops or an incomplete campaign',()=>{
  function simulate(order) {
    let calls=0;
    const text=new TextEncoder().encode(order);
    const vm={HEAPU8:new Uint8Array(16384),_malloc:()=>calls++===0?16:128,
      _free(){},_vm_smoke:()=>16,
      _trace_route(_src,_len,dest){vm.HEAPU8.set(text,dest);return text.length;}};
    return trace(vm,Buffer.from('fixture'));
  }
  const ids=['sp_a1_intro1','sp_a1_intro2','sp_a4_finale4'];
  assert.deepEqual(simulate(ids.join('\n')),ids);
  assert.throws(()=>simulate([...ids,...ids].join('\n')),/Unexpected/);
  assert.throws(()=>simulate(ids.slice(0,2).join('\n')),/Unexpected/);
});
