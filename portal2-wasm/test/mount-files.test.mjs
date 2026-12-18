import test from 'node:test';
import assert from 'node:assert/strict';
import {mountFiles,windowReader} from '../native/mount-files.mjs';

test('small reads share bounded windows without crossing files or returning stale ranges',()=>{
  const file=(v,n=19)=>({name:'same.vpk',size:n,slice:(a,b)=>Uint8Array.from({length:b-a},(_,i)=>a+i+v)});
  const {read,stats}=windowReader(x=>x,8,2);
  const a=file(0),b=file(100);
  assert.deepEqual([...read(a,7,3)],[7,8,9]);
  assert.deepEqual([...read(a,0,4)],[0,1,2,3]);
  assert.deepEqual(stats,{reads:2,bytes:16,hits:1});
  assert.equal(read(b,1,1)[0],101);
  assert.equal(read(a,1,1)[0],1);
  assert.equal(read(a,11,1)[0],11);
  assert.equal(stats.reads,4);
  assert.deepEqual([...read(a,15,4)],[15,16,17,18]);
  assert.deepEqual(read(a,0,19),a.slice(0,19));
  assert.equal(read(a,19,0).length,0);
  for(const [at,n] of [[-1,1],[19,1],[1,-1],[2,NaN],[1.1,2]]) assert.throws(()=>read(a,at,n));
  assert.throws(()=>windowReader(()=>new Uint8Array(1)).read(a,0,1),/Short/);
});

test('bulk reads are exact, byte bounded, and independent of small headers',()=>{
  const backing=Uint8Array.from({length:96},(_,i)=>i);
  const file=offset=>({name:'identical.pak',size:48,slice:(a,b)=>backing.subarray(a+offset,b+offset)});
  const a=file(0),b=file(48),events=[];
  const {read,stats}=windowReader(x=>x,8,1,{bulkLimit:21,observe:(f,at,n)=>events.push([f,at,n])});
  assert.equal(read(a,0,1)[0],0);
  assert.equal(read(a,2,10).buffer.byteLength,10);
  assert.equal(read(b,2,10)[0],50);
  assert.equal(read(a,2,10)[0],2); // promote a so that b is evicted first
  assert.equal(read(a,2,11).length,11);
  assert.equal(read(a,2,10).at(-1),11);
  assert.equal(read(b,2,10)[0],50);
  assert.equal(read(a,3,10)[0],3);
  assert.equal(read(a,0,30).length,30);
  assert.equal(read(a,0,30).length,30);
  assert.equal(read(a,1,2)[0],1);
  assert.equal(stats.hits,3);
  assert.deepEqual(events,[[a,0,8],[a,2,10],[b,2,10],[a,2,11],[b,2,10],[a,3,10],[a,0,30],[a,0,30]]);
  assert.equal(stats.reads,events.length);
  assert.equal(stats.bytes,119);
  for(const bulkLimit of [-1,0.5,NaN]) assert.throws(()=>windowReader(x=>x,8,1,{bulkLimit}));
});

function fixture() {
  const nodes=new Map();
  const FS={
    ErrnoError:class extends Error {constructor(errno) {super(String(errno));this.errno=errno;}},
    mkdirTree(){},
    createFile(dir,name,properties,canRead,canWrite) {
      assert(canRead && !canWrite);
      const node={node_ops:{},stream_ops:{}};
      nodes.set(dir+'/'+name,node);
      return node;
    }
  };
  return {FS,nodes};
}

test('owner files are read lazily, with offsets, bounded windows and EOF',()=>{
  const {FS,nodes}=fixture();
  const path='portal2/pak01_040.vpk',chunk=1024*1024,size=chunk+32;
  const calls=[];
  const stats=mountFiles(FS,[{path,size,read:(at,n)=>{
    calls.push([at,n]);
    return new Uint8Array(n).fill(calls.length);
  }}]);
  const node=nodes.get('/'+path),ops=node.stream_ops;
  assert.equal(node.usedBytes,size);
  assert.deepEqual(calls,[]);
  const dest=new Uint8Array(size+4);
  assert.equal(ops.read(null,dest,2,size,7),size-7);
  assert.deepEqual(calls,[[7,chunk],[7+chunk,25]]);
  assert.deepEqual([...dest.slice(0,4)],[0,0,1,1]);
  assert.deepEqual([...dest.slice(chunk,chunk+4)],[1,1,2,2]);
  assert.equal(ops.read(null,dest,0,1,size),0);
  assert.equal(stats.bytes,size-7);
  assert.equal(stats.largest,chunk);
  for(const fn of [ops.write,ops.mmap,ops.allocate,ops.msync,node.node_ops.setattr]) assert.throws(fn);
  assert.throws(()=>ops.read(null,dest,0,1,-1));
});

test('only known game paths are accepted and a short disk read fails',()=>{
  const {FS,nodes}=fixture();
  const item={path:'portal2/maps/sp_a1_intro1.bsp',read:()=>new Uint8Array(0),size:4096};
  for(const path of ['../portal2/pak01_001.vpk','portal2/maps/../config.cfg','/portal2/maps/sp_a.bsp',
    'portal2/pak01_dir.vpk/..','portal2/maps/sp_a1_intro1.bsp.tmp','portal2_dlc3/pak01_010.vpk'])
    assert.throws(()=>mountFiles(FS,[{...item,path}]));
  for(const size of [0,-1,1.1,NaN,2**31]) assert.throws(()=>mountFiles(FS,[{...item,size}]));
  assert.throws(()=>mountFiles(fixture().FS,[item,item]));
  mountFiles(FS,[item]);
  const node=nodes.get('/'+item.path);
  assert.throws(()=>node.stream_ops.read(null,new Uint8Array(16),0,16,0));
});
