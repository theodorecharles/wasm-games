import {test} from 'node:test';
import assert from 'node:assert/strict';
import {landmarkPlacements} from './landmarks.mjs';

function xyz(values) {
  const data=Buffer.alloc(values.length*4);
  values.forEach((n,i)=>data.writeFloatLE(n,i*4));
  return data;
}
function words(...ns) {
  const data=Buffer.alloc(ns.length*4);
  ns.forEach((n,i)=>data.writeUInt32LE(n,i*4));
  return data;
}
function level({uv=1,normal=1,material=0}={}) {
  return Buffer.concat([
    words(1,3,3,1,0x112, 1,material,3,3),
    xyz([0,0,0, 0,normal,0, 0,0]),
    xyz([0,0,2, 0,normal,0, 0,uv]),
    xyz([2,0,0, 0,normal,0, 1,0]),
    words(3), Buffer.from([0,0,1,0,2,0]),
  ]);
}
const origin=[4,2,5];

function fixture({offset=origin,mtx=offset,parts={H:level()},name='stone',world=false}={}) {
  const tag=name ? Buffer.from(name+'\0') : Buffer.alloc(0);
  const shaders=Buffer.concat([words(129,1),Buffer.from([tag.length]),tag,Buffer.alloc(16)]);
  const pkg=[Buffer.from('PKG3')];
  for (const [key,data] of Object.entries({...parts,shaders,offset:xyz(offset)}))
    pkg.push(Buffer.from('FILE'),Buffer.from([key.length+1]),Buffer.from(key+'\0'),words(data.length),data);
  const data=new Map([['Geometry/tower.pkg',Buffer.concat(pkg)]]);
  if (mtx) data.set('geometry/TOWER_(null).mtx',Buffer.concat([Buffer.alloc(36),xyz(mtx)]));
  const core={
    files:[...data].map(([name,b])=>({name,size:b.length,stored:b.length})),
    calls:[],
    async read(k) { this.calls.push(k); return data.get(k); },
  };
  const entry={compact:true,flags:256,room:1,name:'Tower',values:[1,0,...(world?[0,0,0]:origin)]};
  const room={perimeter:[0,1,2],minX:0,maxX:10,minZ:0,maxZ:10};
  const city={vertices:new Float32Array([0,0,0, 0,0,2, 2,0,0]),rooms:[null,room]};
  return {core,entry,room,city,run:(entries=[entry],active)=>landmarkPlacements(core,entries,city,active)};
}

test('matching offset and MTX apply translation exactly once and retain names, UVs and room',async()=>{
  const f=fixture();
  const [model,...rest]=await f.run();
  assert.equal(rest.length,0);
  assert.deepEqual(model.values,[1,0,0,0,1,0,0,0,1,4,2,5]);
  assert.equal(model.name,'Tower');
  assert.equal(model.room,1);
  assert.deepEqual(model.materials,['stone']);
  assert.deepEqual(Array.from(model.mesh.positions),[0,0,0,0,0,2,2,0,0]);
  assert.deepEqual(Array.from(model.mesh.uvs),[0,0,0,1,1,0]);
  assert.deepEqual(f.entry.values,[1,0,...origin]);
});

test('non-identity, full, wrong-room, other flags and malformed names never touch the archive',async()=>{
  const f=fixture();
  for (const change of [{flags:255},{flags:257},{name:'../tower'},{compact:false},{room:2},
      {values:[0,1,...origin]},{values:[1,0,0,0,NaN]}])
    assert.deepEqual(await f.run([{...f.entry,...change}]),[]);
  assert.equal(f.core.calls.length,0);
});

test('disagreeing origins, ambiguous file names and distant rooms stay excluded',async()=>{
  for(const options of [{offset:[2,2,2],mtx:origin},{mtx:[1,2,3]},{mtx:null}])
    assert.deepEqual(await fixture(options).run(),[]);
  for(const file of [0,1]) {
    const f=fixture();
    f.core.files.push({...f.core.files[file],name:f.core.files[file].name.toUpperCase()});
    assert.deepEqual(await f.run(),[]);
  }
  const far=fixture();
  far.room.minX=15;
  far.room.maxX=30;
  assert.deepEqual(await far.run(),[]);
});

test('missing MTX requires zero origin and two distinct perimeter positions',async()=>{
  const f=fixture({world:true,offset:[0,0,0],mtx:null});
  assert.equal((await f.run()).length,1);
  f.room.perimeter=[0,0,1];
  f.city.vertices[4]=0.1;
  assert.deepEqual(await f.run(),[]);
  f.city.vertices[4]=0.00001;
  assert.equal((await f.run()).length,1);
});

test('choose highest independently usable authored level, preserving explicit plain materials',async()=>{
  const parts={L:level(),VL:level(),M:level({normal:0}),H:level({uv:NaN})};
  const [model]=await fixture({parts,name:null}).run();
  assert.equal(model.mesh.part,'M');
  assert.deepEqual(model.materials,[null]);
  const [lo]=await fixture({parts:{L:level(),H:level({material:2}),VL:level()}}).run();
  assert.equal(lo.mesh.part,'L');
  for (const part of [level({normal:2}),level({material:1}),level({uv:1e6}),Buffer.alloc(1)])
    assert.deepEqual(await fixture({parts:{H:part}}).run(),[]);
});

test('bounded reads, broken optional entry and cancellation preserve the remaining city',async()=>{
  const invalid=fixture();
  invalid.core.files[0].size=1024*1024+1;
  assert.deepEqual(await invalid.run(),[]);
  assert.deepEqual(invalid.core.calls,['geometry/TOWER_(null).mtx']);
  const stopped=fixture();
  assert.deepEqual(await stopped.run(undefined,()=>stopped.core.calls.length===0),[]);
  assert.equal(stopped.core.calls.length,1);
  const f=fixture(), read=f.core.read.bind(f.core);
  let first=true;
  f.core.read=async path=>{
    if(first) { first=false; throw new Error('Synthetic failed read'); }
    return read(path);
  };
  assert.equal((await f.run([f.entry,f.entry])).length,1);
});

function placed({offset=[0,0,0],mtx=null}={}) {
  const f=fixture({offset,mtx});
  f.room.attributes=new Uint16Array([0xb1,0,1,2]);
  f.city.vertices=new Float32Array([4,2,5, 4,2,7, 6,2,5]);
  return f;
}

test('literal INST only when three non-collinear same-room ground anchors match the translated mesh',async()=>{
  for (const args of [{},{offset:[4,8,7],mtx:[4,8,7]}]) {
    const f=placed(args);
    f.city.vertices[1]+=0.0009;
    const [item]=await f.run();
    assert.deepEqual(item.values.slice(9),origin);
    f.city.vertices[1]+=0.0002;
    assert.deepEqual(await f.run(),[]);
  }
});

test('reject a repeated anchor, a missing literal triangle or conflicting package metadata',async()=>{
  const f=placed();
  f.room.attributes[3]=0;
  assert.deepEqual(await f.run(),[]);
  f.room.attributes=new Uint16Array([0xbc,0,1,0,1]);
  assert.deepEqual(await f.run(),[]);
  const conflict=placed({offset:[0,0,0],mtx:[1,2,3]});
  assert.deepEqual(await conflict.run(),[]);
});

test('exclude an ambiguous fit to both package and INST placements',async()=>{
  const f=placed();
  f.room.attributes=new Uint16Array([0x31,0,1,2,0xb1,3,4,5]);
  f.city.vertices=new Float32Array([...f.city.vertices,0,0,0,0,0,2,2,0,0]);
  assert.deepEqual(await f.run(),[]);
});

test('collinear ground matches supply no independent lateral placement evidence',async()=>{
  const data=level();
  data.writeFloatLE(0,36+64);
  data.writeFloatLE(3,36+64+8);
  const f=fixture({offset:[0,0,0],mtx:null,parts:{H:data}});
  f.room.attributes=new Uint16Array([0xb1,0,1,2]);
  f.city.vertices=new Float32Array([4,2,5,4,2,7,4,2,8]);
  assert.deepEqual(await f.run(),[]);
});
