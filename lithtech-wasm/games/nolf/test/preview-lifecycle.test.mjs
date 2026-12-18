import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mock} from './preview-fixture.mjs';

function preview(t,options={}) {
  const client=mock(t,{camera:false, ...options});
  const {module,key,frame,host}=client;
  const calls={starts:[],walks:[],transfers:0,activations:0,swims:[],drained:[]};
  let mission=1, level=1, failed=false, result=0, queue=[], batch=[];
  const names={101:'Resume',102:'Load',203:'Transfer notice',204:'Failure reason',
    205:'Conversation cue',206:'Mission start',207:'Opening sequence',208:'Scene skipped',914:'Saved'};
  const push=(kind,value)=>queue.push({kind,value});
  function exit(value=1) {result=value;}
  function fail(){failed=true;push(8,204);}
  let onActivate=()=>push(7,205);
  const stubs={
    init:()=>3,
    text:id=>names[id]||'',
    start(id){calls.starts.push(id);mission=id;level=1;result=0;failed=false;push(7,id===0?207:206);return 1;},
    mission:()=>mission,level:()=>level,world:()=>'WORLDS/Level '+level,
    next(){calls.transfers++; const status=result;result=0;if(status===1){level++;push(7,203);}return status;},
    fade_remaining:()=>0,fade_seconds:()=>1,exiting:()=>+!!result,failed:()=>+failed,
    activate(){calls.activations++;onActivate();return 1;},
    walk(...args){calls.walks.push(args);return 1;},swimming:()=>+!!options.swimming,
    swim(...args){calls.swims.push(args);return 1;},
    events(){batch=queue;queue=[];calls.drained.push(...batch);return batch.length;},
    event_kind:i=>batch[i].kind,event_value:(i,n)=>n===3?batch[i].value:0,
  };
  for (const [name,method] of Object.entries(stubs)) module['_nolf_campaign_'+name]=method;
  function pad(...held) {
    const gamepad={index:0,connected:true,buttons:Array.from({length:16},(_,i)=>({pressed:held.includes(i)})),axes:[0,0,0,0]};
    client.client.controllerFrame({gamepad});
    host.dispatchEvent(Object.assign(new Event('wasm-game-framework-controller-frame'), {detail:{gamepad}}));
  }
  function launch(intro=false){if(intro)key('ArrowDown');key('Enter');}
  return {...client,activity:calls,launch,pad,push,exit,fail,setActivation:fn=>{onActivate=fn;}};
}

for(const reason of ['actor','transfer','summary','failure','menu']) {
  test('late save completion preserves '+reason+' state',async t=>{
    const p=preview(t);
    p.launch();p.frame();
    const pending=p.client.retrySave();
    if(reason==='actor') p.key('KeyE');
    if(reason==='transfer') p.exit();
    if(reason==='summary') p.exit(2);
    if(reason==='failure') p.fail();
    if(reason==='menu') {
      p.key('Escape');p.key('ArrowUp');p.key('Enter');
    }
    p.frame();
    const expected={actor:'Conversation cue',transfer:'Transfer notice',summary:'Mission complete',failure:'Failure reason',menu:'New game'}[reason];
    assert.ok(p.labels.includes(expected),p.labels.join('/'));
    assert.equal(await pending,true);
    p.frame();
    assert.ok(p.labels.includes(expected),p.labels.join('/'));
    assert.ok(!p.labels.includes('Saved'),p.labels.join('/'));
  });
}
test('saving in the current scene still reports success', async t=>{
  const p=preview(t);
  p.launch();p.frame();
  assert.equal(await p.client.retrySave(),true);p.frame();
  assert.ok(p.labels.includes('Saved'));
});
for (const after of ['launch','resume','transfer','next']) {
  test('movement taps reach first positive frame after '+after,t=>{
    const p=preview(t);p.launch();
    if (after!=='launch') p.frame();
    if (after==='resume') {p.key('Escape');p.frame();p.key('Escape');}
    if (after==='transfer') {p.exit();p.frame();assert.equal(p.activity.transfers,1);}
    if (after==='next') {p.exit(2);p.frame();assert.equal(p.client.state(),'debrief');p.key('Enter');}
    p.key('KeyW');p.frame();
    assert.equal(p.activity.walks.length,0);
    p.frame();p.frame();
    assert.equal(p.activity.walks.length,1);
    assert.ok(p.activity.walks[0][1]>0);
  });
}
test('gamepad tap after opening and pause cancellation',t=>{
  const p=preview(t,{swimming:true});
  p.launch();p.pad(0);p.pad();p.frame();p.frame();p.frame();
  assert.equal(p.activity.swims.length,1);
  p.key('Space');p.key('Escape');p.frame();p.key('Escape');p.frame();p.frame();
  assert.equal(p.activity.swims.length,1);
});
test('custom bindings affect save/load labels in main, world, pause, and failure',async t=>{
  const p=preview(t,{bindings:{save:'KeyP',load:'KeyL'}});
  p.launch();p.frame();p.key('KeyP');
  await p.client.retrySave();p.frame();
  for(const mode of ['gameplay','paused','debrief','menu']) {
    if(mode==='paused')p.key('Escape');
    if(mode==='debrief'){p.key('Escape');p.fail();}
    if(mode==='menu')p.key('Escape');
    p.frame();
    assert.equal(p.client.state(),mode);
    assert.ok(!p.labels.includes('F6')&&!p.labels.includes('F9'));
    assert.ok(p.labels.includes('L'));
    assert.equal(p.labels.includes('P'),mode==='gameplay'||mode==='paused');
  }
});
test('an explicit movement binding can remove default save/load shortcuts',t=>{
  const p=preview(t,{bindings:{forward:'F6',backward:'F9'}});
  p.launch();p.frame();
  assert.ok(!p.labels.includes('F6')&&!p.labels.includes('F9'));
  p.pad(10);p.frame();
  assert.ok(p.labels.includes('Y')&&p.labels.includes('Back'));
});
test('actor failure enters debrief before another input can pause the world',t=>{
  const p=preview(t);p.launch();p.frame();p.setActivation(p.fail);
  p.key('KeyE');
  assert.equal(p.client.state(),'debrief');
  p.key('KeyE');p.frame();
  assert.equal(p.activity.activations,1);
  assert.ok(p.labels.includes('Failure reason'));
});
test('opening, skip and the next mission drain their respective notices exactly once',t=>{
  const p=preview(t,{camera:true,skip:true});p.launch(true);p.frame();
  assert.equal(p.client.state(),'gameplay');
  assert.ok(p.labels.includes('Opening sequence'));
  for(let i=0;i<61;i++)p.frame(100);
  assert.ok(p.labels.includes('Web Audio unavailable. Dialogue will advance silently.'), p.labels.join('/'));
  p.setActivation(()=>p.push(7,208));p.key('KeyE');p.frame();
  assert.ok(p.labels.includes('Scene skipped'));
  p.exit(2);p.frame();assert.equal(p.client.state(),'debrief');
  p.key('Enter');p.frame();
  assert.deepEqual(p.activity.starts,[0,1]);
  assert.deepEqual(p.activity.drained.map(e=>e.value),[207,208,206]);
});
