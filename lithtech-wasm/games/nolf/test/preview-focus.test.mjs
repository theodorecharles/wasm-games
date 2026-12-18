import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mock} from './preview-fixture.mjs';

test('world hints follow native candidates without sending activation', t => {
  const p=mock(t,{camera:false});
  p.key('Enter');
  for (const [kind,label] of ['Interact','Talk','Read','Door','Switch','Locked'].entries()) {
    p.module._nolf_campaign_interaction=()=>kind;
    p.frame();
    assert.ok(p.labels.includes(label), JSON.stringify(p.labels));
  }
  p.module._nolf_campaign_camera_active=()=>1;
  p.frame();
  assert.ok(!p.labels.includes('Locked'));
  p.module._nolf_campaign_can_skip=()=>1;
  p.frame();
  assert.ok(p.labels.includes('Skip scene') && !p.labels.includes('Locked'));
});

for(const parent of ['pause','summary','failure']) test('paged objectives return to '+parent,t=>{
  const p=mock(t,{camera:false});
  const show=(...codes)=>{for(const code of codes) p.key(code);p.frame();};
  p.module._nolf_campaign_objective_count=()=>20;
  p.module._nolf_campaign_objective=i=>500+i;
  p.module._nolf_campaign_text=i=>i>=500&&i<=519?'Title '+i:'';
  p.module._nolf_campaign_has_objective=i=>+(i%2===1);
  show('Enter');
  if (parent==='pause') show('Escape');
  if (parent==='summary') {
    p.module._nolf_campaign_exiting=()=>1;
    p.module._nolf_campaign_next=()=>2;
    p.module._nolf_campaign_fade_remaining=()=>0;
    p.frame();
  }
  if(parent==='failure') {p.module._nolf_campaign_failed=()=>1;p.frame();}
  assert.ok(p.labels.includes('Review objectives'));
  const previous=p.client.state();
  show('ArrowDown');
  show('ArrowDown','Enter');
  assert.ok(p.labels.includes('Objectives'));
  const seen=new Set();
  for (let page=0;page<5;page++) {
    for(const s of p.labels) if (/^[✓□] Title \d+$/.test(s)) seen.add(s);
    show('ArrowRight');
  }
  assert.equal(seen.size,20);
  assert.ok(seen.has('□ Title 500') && seen.has('✓ Title 519'));
  show('Escape');
  assert.equal(p.client.state(),previous);
  assert.ok(p.labels.includes('Review objectives'));
});

test('direct entry describes the actual destination when the old label implies a selector',t=>{
  const p=mock(t);
  p.module._nolf_campaign_text=id=>id===21?'Select mission':'';
  for (const code of ['Enter','Escape','ArrowUp','Enter']) p.key(code);
  p.frame();
  assert.ok(p.labels.includes('Start first mission'));
  p.key('ArrowDown');p.key('Enter');p.frame();
  assert.equal(p.client.state(),'gameplay');
});

for (const [target,role,override,label] of [
  ['hero1','','','Cate Archer'],['pLaYeR','','','Voice'],['player','Hero','','Voice'],['player','','Announcer','Announcer'],['standIn','Hero','','Cate Archer'],
  ['hero1','MaleBystander','','Male Bystander'],['hero1','Hero','Caller','Caller'],
  ['thing22','UNITYAgent','','UNITY Agent'],['side_desk3','','','Side Desk']
]) test('subtitle role '+target+' / '+role+' / '+override,t=>{
  const p=mock(t,{answer:true});
  p.module._nolf_campaign_event_target=()=>target;
  p.module._nolf_campaign_event_role=()=>role;
  p.module._nolf_campaign_event_override=()=>override;
  p.key('Enter');p.frame();
  assert.ok(p.labels.includes(label),p.labels.join(' '));
  assert.equal(p.calls.answers.length,0);
});
