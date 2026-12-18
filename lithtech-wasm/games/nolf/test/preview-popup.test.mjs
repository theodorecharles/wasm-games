import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mock} from './preview-fixture.mjs';
import {createStoryText} from '../preview/popup.mjs';

const names = {
  7:'Mission heading\nMission detail', 8:'Radio', 9:'Open note', 10:'New note',
  11:Array.from({length:14},(_,i)=>'paragraph '+(i+1)).join('\n'),
  12:'a'.repeat(1000), 13:'first\nsecond\nthird', 14:'blank', 46:'Close', 605:'Intelligence'
};
function setup(t,bindings) {
  const p = mock(t,{camera:false,bindings});
  let queue=[], batch=[];
  const events = (...rows)=>queue.push(...rows);
  const calls={move:0, act:0, saved:0};
  const stubs={
    text:id=>names[id] || '',
    activate(){ calls.act++; events([11,9],[12,9,'NotePopup']); return 1; },
    walk(){calls.move++;return 1;}, checkpoint(){calls.saved++;return 0;},
    events(){batch=queue;queue=[];return batch.length;},
    event_kind:i=>batch[i][0], event_value:(i,k)=>k===3?batch[i][1]:0,
    event_payload:i=>batch[i][2]||'', event_choices:()=>'', event_owner:()=>'', event_target:()=>'player'
  };
  for (const [name,method] of Object.entries(stubs)) p.module['_nolf_campaign_'+name]=method;
  function pad(...held){
    const gamepad={index:0, connected:true, buttons:Array.from({length:16},(_,i)=>({pressed:held.includes(i)})), axes:[0,0,0,0]};
    p.client.controllerFrame({gamepad});
    p.host.dispatchEvent(Object.assign(new Event('wasm-game-framework-controller-frame'), {detail:{gamepad}}));
  }
  function press(x,y,pressed){ p.client.pointerButton({x,y,pressed,button:0}); }
  p.key('Enter');p.frame();
  return {...p,counts:calls,events,pad,press};
}

test('popup is independent of timed notifications and effects never open audio', t=>{
  const p=setup(t);
  p.events([7,7],[11,9],[12,9,'First'],[12,9,'Second']);
  p.frame();
  assert.equal(p.calls.opens,0);
  assert.equal(p.client.state(),'menu');
  assert.ok(p.labels.includes('Open note'));
  const count=p.calls.ticks;
  p.key('KeyW');p.key('F6');p.key('F9');
  for (let i=0;i<325;i++) p.frame();
  assert.equal(p.calls.ticks,count+325);
  assert.deepEqual(p.counts,{move:0,act:0,saved:0});
  assert.ok(p.labels.includes('Open note'));
  p.key('Escape');p.frame();
  assert.equal(p.client.state(),'gameplay');
  assert.ok(!p.labels.includes('Open note') && p.labels.includes('Mission heading') && p.labels.includes('Mission detail'));
  p.frame();
  assert.equal(p.counts.move,0);
});
test('fresh remapped activation closes the popup without forwarding to the world',t=>{
  const p=setup(t,{activate:['KeyQ']});
  p.key('KeyQ');p.frame();
  assert.ok(p.labels.includes('Open note'));
  p.key('KeyE');p.frame();
  assert.ok(p.labels.includes('Open note'));
  p.key('KeyQ');p.frame();
  assert.ok(!p.labels.includes('Open note'));
  assert.equal(p.client.state(),'gameplay');
  assert.equal(p.counts.act,1);
});
test('holding X cannot dismiss an item from the same activation',t=>{
  const p=setup(t);
  p.pad(2);p.pad(2);p.frame();
  assert.ok(p.labels.includes('Open note'));
  p.pad();p.pad(2);p.frame();
  assert.equal(p.client.state(),'gameplay');
  assert.equal(p.counts.act,1);
});
for (const qualityProfile of ['fast','quality']) {
  test('pointer paging and dismissal at '+qualityProfile+' resolution',t=>{
    const p=setup(t);
    p.client.preferencesChanged({qualityProfile});
    p.events([11,11]);p.frame();
    assert.ok(p.labels.includes('paragraph 1') && p.labels.includes('Next'));
    p.press(525,420,true); p.press(525,420,false);p.frame();
    assert.ok(p.labels.includes('paragraph 14') && p.labels.includes('Previous'));
    p.key('ArrowLeft');p.frame();
    assert.ok(p.labels.includes('paragraph 1'));
    p.key('KeyE');p.frame();
    assert.ok(p.labels.includes('paragraph 14'));
    p.press(110,420,true);p.press(110,420,false);p.frame();
    assert.equal(p.client.state(),'gameplay');
  });
}
test('replacement clears stale pointer presses and missing strings never trap input',t=>{
  const p=setup(t);
  p.events([11,9]);p.frame();p.press(110,420,true);
  p.events([11,10]);p.frame();p.press(110,420,false);p.frame();
  assert.ok(p.labels.includes('New note'));
  p.key('Escape');p.frame();
  p.events([11,9999],[12,9999,'Fake']);p.frame();
  assert.equal(p.client.state(),'gameplay');
  assert.equal(p.calls.opens,0);
});
test('mission text clear leaves transmission and unrelated audio intact', t=>{
  const p=setup(t);
  p.events([6,8,'0'],[7,7]);p.frame();
  assert.ok(p.labels.includes('Radio') && p.labels.includes('Mission heading'));
  p.events([7,0]);p.frame();
  assert.ok(p.labels.includes('Radio') && !p.labels.includes('Mission heading'));
  assert.equal(p.calls.opens,1);
});
test('story channels reset cleanly, cap FX associations, and never clip long unbroken words', t=>{
  const p=setup(t);
  const text=createStoryText(p.canvas.getContext('2d'),id=>names[id]||'');
  text.consume(7,13);
  assert.deepEqual(text.caption().lines,['first','second']);
  text.tick(1.7);
  assert.deepEqual(text.caption().lines,['second','third']);
  text.tick(2.1);
  assert.ok(text.caption().alpha>0 && text.caption().alpha<1);
  text.tick(2);
  assert.equal(text.caption(),null);
  text.consume(11,12);
  assert.deepEqual(text.effects(),['DefaultPopup']);
  text.consume(12,55,'orphan');
  for(const label of 'abcdef') text.consume(12,12,label);
  assert.deepEqual(text.effects(),['a','b','c','d','e']);
  p.labels.length=0;
  text.draw(false,'E');text.action('accept');text.draw(false,'E');
  assert.equal(p.labels.filter(s=>/^a+$/.test(s)).join(''),names[12]);
  text.reset();
  assert.equal(text.caption(),null);
  assert.equal(text.active(),false);
});
