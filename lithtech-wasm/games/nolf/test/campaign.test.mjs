// Component test with the production REZ range adapter, original source
// callbacks and two independent WASM instances. No renderer or game main.
import assert from 'node:assert/strict';
import {mountCampaign,traffic} from './campaign-fixture.mjs';

async function instance() {
  const module=await mountCampaign();
  assert.equal(module._nolf_campaign_init(),25);
  return {
    module,
    send(name,payload) {
      const target=module.stringToNewUTF8(name),message=module.stringToNewUTF8(payload);
      try { assert.equal(module._nolf_campaign_send(target,message),1); }
      finally { module._free(message);module._free(target); }
    },
    events(pending=false) {
      return Array.from({length:pending?module._nolf_campaign_pending_dialogue():module._nolf_campaign_events()},(_,i)=>[
        module._nolf_campaign_event_kind(i),module.UTF8ToString(module._nolf_campaign_event_target(i)),
        module.UTF8ToString(module._nolf_campaign_event_payload(i)),module._nolf_campaign_event_value(i,3)
      ]);
    },
    restore(bytes,level) {
      const ptr=module._malloc(bytes.length);
      try {
        module.HEAPU8.set(bytes,ptr);
        return module._nolf_campaign_restore(1,level,ptr,bytes.length);
      }finally{module._free(ptr);}
    },
    world(){return module.UTF8ToString(module._nolf_campaign_world());}
  };
}

const first=await instance();
assert.equal(first.module._nolf_campaign_start(1),1);
assert.equal(first.world(),'WORLDS/M01S01');
assert.equal(first.module._nolf_campaign_next(),0);
assert.ok(first.events().some(([,target,text])=>target==='player' && text==='music i 2'));
const position=module=>[0,1,2].map(i=>module._nolf_campaign_eye(i));
const spawn=position(first.module);
assert.deepEqual(spawn,[1248,361,0]);
assert.equal(first.module._nolf_campaign_walk(Number.POSITIVE_INFINITY,0),0);
assert.equal(first.module._nolf_campaign_has_objective(5010,1),0);
// The component decodes owner speech to PCM without opening an audio
// device. Drive actual line-completion callbacks after their sample counts.
// The fixture selects the first authored response when asked for a choice.
let M=first.module;
for(const id of [5010,5005,6500,10124])assert.ok(M.UTF8ToString(M._nolf_campaign_text(id)).length>0);
assert.equal(M.UTF8ToString(M._nolf_campaign_text(0xffffffff)),'');
assert.equal(M._nolf_campaign_walk(1,0),0);
const actor=name=>{
  const ptr=M.stringToNewUTF8(name);
  try{return [0,1,2].map(i=>M._nolf_campaign_actor(ptr,i));}finally{M._free(ptr);}
};
const original=actor('diplomat1');
let pending=new Map(),lines=0,frames=0,decisions=0,changes=0;
let introRestored=false,seenText=false,unlocked=false,exitUnlocked=false;
function play(events){
  for(const [j,[kind,target,text,amount]] of events.entries()){
    if(kind===7 && amount===6000)seenText=true;
    if(kind===15 && target==='camera1_CAM4'){
      const q=[0,1,2,3].map(i=>M._nolf_campaign_event_rotation(j,i));
      assert.ok(q.every(Number.isFinite));
      changes++;
    }
    if(kind===0 && target==='HingedDoor0' && text==='unlock')unlocked=true;
    if(kind===0 && target==='end' && text==='unlock')exitUnlocked=true;
    if(kind===14){pending.delete(M.UTF8ToString(M._nolf_campaign_event_owner(j)));continue;}
    if(kind!==13)continue;
    const owner=M.UTF8ToString(M._nolf_campaign_event_owner(j));
    const choices=M.UTF8ToString(M._nolf_campaign_event_choices(j));
    let index=j;
    if(!introRestored){
      assert.equal(owner,'dialogue1');
      assert.equal(text,'10124');
      const p=M._nolf_campaign_checkpoint();
      const bytes=M.HEAPU8.slice(p,p+M._nolf_campaign_checkpoint_size());
      assert.equal(first.restore(bytes,0),1);
      assert.deepEqual(first.events(),[]);
      assert.equal(M._nolf_campaign_pending_dialogue(),1);
      assert.equal(M.UTF8ToString(M._nolf_campaign_event_payload(0)),text);
      index=0;
      introRestored=true;
    }
    const h=M._nolf_campaign_audio_open(index);
    assert.ok(h>0,'Missing voice '+text);
    const rate=M._nolf_campaign_audio_rate(h);
    const channels=M._nolf_campaign_audio_channels(h);
    assert.ok(rate>0 && channels>=1 && channels<=2);
    let count=0,audible=false;
    for(let i=0;i<4096;i++){
      const n=M._nolf_campaign_audio_read(h,4096);
      assert.ok(n>=0);
      if(!n)break;
      if(!audible) {
        const start=M._nolf_campaign_audio_pcm();
        audible=M.HEAPU8.subarray(start,start+n*channels*2).some(x=>x!==0);
      }
      count+=n;
    }
    assert.ok(count>0 && audible);
    assert.equal(M._nolf_campaign_audio_read(h,1),0);
    M._nolf_campaign_audio_close(h);
    assert.equal(M._nolf_campaign_audio_read(h,1),-1);
    frames+=count;lines++;
    if(choices)decisions++;
    pending.set(owner,{remaining:count/rate,choice:choices?1:0});
  }
}
function advanceToObjective(game,id){
  for(let tick=0;tick<7500 && !M._nolf_campaign_has_objective(id,0);tick++){
    assert.equal(M._nolf_campaign_tick(.05),1);
    play(game.events());
    for(const [owner,voice] of [...pending]){
      voice.remaining-=.05;
      if(voice.remaining>0)continue;
      pending.delete(owner);
      const name=M.stringToNewUTF8(owner);
      try {assert.equal(M._nolf_campaign_dialogue_finished(name,voice.choice,0),1);}
      finally{M._free(name);}
      play(game.events());
    }
  }
  assert.equal(M._nolf_campaign_has_objective(id,0),1);
}
advanceToObjective(first,5010);
assert.ok(seenText && changes>0 && unlocked && introRestored && lines>=28 && decisions>=1);
assert.notDeepEqual(actor('diplomat1'),original);
assert.equal(M._nolf_campaign_has_objective(5010,0),1);
assert.deepEqual(position(M),[688,359,-240]);
// Only activate a nearby door when collision blocks a movement step.
const route=[[0,12,25],[10,0,56],[0,-12,5],[0,-12,96],[12,0,106],[0,12,73],[-12,0,10],[0,12,22],[12,0,46],[0,-12,41],[12,0,23]];
function walkRoute(game,route){
  const doors=[];
  for (const [dx,dz,count] of route) {
    for(let step=0;step<count;step++) {
      if(game===first)assert.equal(M._nolf_campaign_has_objective(5010,1),0);
      const [x,,z]=position(M);
      assert.equal(M._nolf_campaign_walk(dx,dz),1);
      assert.equal(M._nolf_campaign_tick(.05),1);
      const [newX,,newZ]=position(M);
      if(newX!==x+dx || newZ!==z+dz) {
        assert.equal(M._nolf_campaign_activate(dx,-4,dz),1);
        for(let i=0;i<40;i++)assert.equal(M._nolf_campaign_tick(.05),1);
        const sounds=game.events().filter(([kind,target])=>kind===1 && /^HingedDoor/.test(target));
        doors.push(...sounds.map(([,target])=>target));
        assert.equal(M._nolf_campaign_walk(x+dx-newX,z+dz-newZ),1);
        assert.equal(M._nolf_campaign_eye(0),x+dx);
        assert.equal(M._nolf_campaign_eye(2),z+dz);
      }
    }
  }
  return doors;
}
assert.deepEqual(walkRoute(first,route),['HingedDoor0','HingedDoor1','HingedDoor2','HingedDoor3']);
const moved=position(first.module);
assert.deepEqual(moved,[3228,71,-504]);
assert.ok(first.events().some(([,target,text])=>target==='HingedDoor3' && text==='triggerclose'));
assert.equal(first.module._nolf_campaign_has_objective(5010,1),1);
const ptr=first.module._nolf_campaign_checkpoint();
const checkpoint=first.module.HEAPU8.slice(ptr,ptr+first.module._nolf_campaign_checkpoint_size());
for (let i=0;i<3;i++) {
  first.send('casualties','trigger');
  assert.equal(first.module._nolf_campaign_tick(.01),1);
}
assert.equal(first.module._nolf_campaign_tick(.5),1);
assert.equal(first.module._nolf_campaign_failed(),0);
assert.equal(first.module._nolf_campaign_tick(.5),1);
assert.equal(first.module._nolf_campaign_failed(),1);
assert.equal(first.module._nolf_campaign_walk(1,0),0);
assert.equal(first.module._nolf_campaign_next(),0);
assert.ok(first.events().some(([kind,,,id])=>kind===8 && id===6500));
assert.equal(first.restore(checkpoint,0),1);
assert.equal(first.module._nolf_campaign_failed(),0);
const second=await instance();
assert.equal(second.restore(checkpoint,1),0);
assert.equal(second.restore(checkpoint,0),1);
assert.deepEqual(position(second.module),moved);
assert.equal(second.module._nolf_campaign_has_objective(5010,1),1);
assert.deepEqual(second.events(),[]);
for(let i=0;i<15;i++) assert.equal(second.module._nolf_campaign_tick(1),1);
assert.ok(second.events().some(([,name,text])=>name==='phasetwo' && text==='trigger'));
M=second.module;
pending.clear();
play(second.events(true));
const original3=actor('diplomat3');
advanceToObjective(second,5006);
assert.notDeepEqual(actor('diplomat3'),original3);
assert.ok(exitUnlocked);
assert.equal(M._nolf_campaign_has_objective(5001,1),1);
assert.deepEqual(position(M),[3448,71,-392]);
const returnRoute=[[0,-8,14],[-8,0,62],[0,12,41],[-12,0,46],[0,-12,22],[-12,0,15],[0,-12,67],[12,0,10],[0,-12,12]];
walkRoute(second,returnRoute);
assert.deepEqual(position(M),[2340,103,-1224]);
assert.equal(M._nolf_campaign_has_objective(5006,1),0);
assert.equal(M._nolf_campaign_next(),0);
// Look toward the switch and activate it. Its authored command completes
// objective 5006 and schedules the exit. No named exit command is sent.
assert.equal(M._nolf_campaign_activate(0,-.3,-1),1);
let faded=false;
for(let i=0;i<8&&!faded;i++) {
  assert.equal(M._nolf_campaign_tick(.05),1);
  faded=second.events().some(([kind,,,seconds])=>kind===3 && seconds===2);
}
assert.ok(faded);
assert.equal(M._nolf_campaign_has_objective(5006,1),1);
assert.equal(second.module._nolf_campaign_next(),0);
second.module._nolf_campaign_tick(1);
const halfway=second.module._nolf_campaign_checkpoint();
const fading=second.module.HEAPU8.slice(halfway,halfway+second.module._nolf_campaign_checkpoint_size());
assert.equal(second.restore(fading,0),1);
assert.equal(second.module._nolf_campaign_next(),0);
second.module._nolf_campaign_tick(1);
assert.equal(second.module._nolf_campaign_next(),1);
assert.equal(second.world(),'WORLDS/M01S02');
assert.equal(second.module._nolf_campaign_has_objective(5006,1),1);
// Independent second-map receiver test.
second.send('clean2','trigger');
second.module._nolf_campaign_tick(.1);
assert.equal(second.module._nolf_campaign_has_objective(5005,0),1);
second.module._nolf_campaign_tick(.5);
assert.ok(second.events().some(([kind,,,id])=>kind===6 && id===5005));
assert.ok(traffic<128*1024*1024);
const steps=[...route,...returnRoute].reduce((sum,[,,count])=>sum+count,0);
console.log('Route decoded '+lines+' speech clips ('+frames+' PCM frames), '+decisions+' response(s) and '+changes+' opening camera transforms.');
console.log('NOLF campaign WASM passed REZ startup, '+steps+' steps, four moving doors, actor contacts, objective, failure, rollback, exit switch, mid-fade reload, world transfer and transmission.');
console.log('Two isolated instances read '+traffic+' owner bytes, checkpoint '+checkpoint.length+' bytes.');
