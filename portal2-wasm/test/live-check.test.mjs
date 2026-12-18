import assert from 'node:assert/strict';
import test from 'node:test';
import {cases,checkpoints,atCheckpoint} from '../scripts/campaign-cases.mjs';
import {idleChange,exitLight} from '../scripts/visual-check.mjs';
import {frameStats} from '../scripts/live-check.mjs';

test('idle check allows gentle movement and flags abrupt repeated actions',()=>{
  const gray=Buffer.from(Array.from({length:8},(_,i)=>[i,10+i]).flat());
  assert.deepEqual(idleChange(gray,2),{frames:8,peak:1,steady:true});
  gray[8]+=24;
  assert.deepEqual(idleChange(gray,2),{frames:8,peak:13,steady:false});
  assert.throws(()=>idleChange(gray,3),/Incomplete/);
  assert.throws(()=>idleChange(gray,8),/eight/);
});

test('a single bright frame cannot disguise a black portal approaching the exit',()=>{
  const size=48*52;
  const gray=Buffer.alloc(size*3,4);
  assert(!exitLight(gray).visible);
  gray.fill(50,0,size);
  assert(!exitLight(gray).visible);
  gray.fill(28,size,size*2);
  assert.deepEqual(exitLight(gray),{lit:[1,1,0],visible:true});
  assert.throws(()=>exitLight(gray.subarray(1)),/Incomplete/);
});

test('host frame rates exclude gaps between maps and separate repeat visits',()=>{
  const view=(map,ms,frames,heap)=>({map,ms,frames,heap});
  const spans=frameStats([view('first',10,5,32),view('first',1010,65,48),
    view('second',7010,85,48),view('second',7510,120,48),view('first',8010,121,64)]);
  assert.deepEqual(spans,[
    {map:'first',gapMs:null,frames:60,durationMs:1000,fps:60,maxHeap:48},
    {map:'second',gapMs:6000,frames:35,durationMs:500,fps:70,maxHeap:48},
    {map:'first',gapMs:500,frames:0,durationMs:0,fps:null,maxHeap:64}
  ]);
  assert.deepEqual(frameStats([]),[]);
});

test('each route starts from the right map and reaches its own save',()=>{
  for(const [name,plan] of Object.entries(cases)) {
    assert.equal(checkpoints[plan.from].map,plan.maps[0],name);
    if(plan.drive) assert(plan.maps.includes(plan.drive),name);
    if(plan.approach) assert.equal(cases[plan.approach].drive,plan.maps[0],name);
    if(Object.hasOwn(checkpoints,name)) {
      const {map,after}=checkpoints[name];
      assert(plan.maps.includes(map) && plan.ticks>after,name);
      if(plan.endOnSave) assert.equal(map,plan.maps.at(-1),name);
    }
  }
});

test('a fourth map save cannot be mistaken for a different chamber or a partial view',()=>{
  const name='campaign-pit',view={map:'sp_a1_intro4',elapsed:3272,pose:[472,167,65,4,-4,0]};
  assert(atCheckpoint(name,view));
  assert(!atCheckpoint('campaign-double',view));
  assert(!atCheckpoint('constructor',view));
  assert(!atCheckpoint(name,{...view,map:'sp_a1_intro3'}));
  assert(!atCheckpoint(name,{...view,elapsed:2400}));
  assert(!atCheckpoint(name,{...view,pose:view.pose.slice(0,5)}));
  assert(!atCheckpoint(name,{...view,pose:[472,167,65,4,NaN,0]}));
});
