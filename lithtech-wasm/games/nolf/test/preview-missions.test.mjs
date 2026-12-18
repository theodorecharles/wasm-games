import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mock} from './preview-fixture.mjs';

// Three sparse catalogue IDs distinguish an authored route from id + 1.
// All strings, objectives, frames and timings here are synthetic.
function route(t) {
  const p = mock(t);
  const state = {
    id:-1, level:0, exiting:false, fade:0, failed:false, canRestart:true,
    rejectStart:false, rejectRestart:false, rejectTransfer:false,
    starts:[], transfers:0, retries:0, saves:0, restores:[], batch:[]
  };
  let pending = [];
  function enter(id, level) {
    Object.assign(state, {id,level,exiting:false,fade:0,failed:false});
    pending = [300 + level];
    return 1;
  }
  const impl = {
    first_mission:opening => opening ? 3 : 7,
    next_mission:() => ({3:7,7:19})[state.id] ?? -1,
    is_transition:() => +(state.id === 3),
    mission:() => state.id,
    level:() => state.level,
    world:() => 'WORLDS/Test-' + state.id + '-' + state.level,
    title:() => 100 + state.id,
    text:id => ({101:'Resume',103:'Opening',107:'First',119:'Last',
      200:'Task',300:'Entry',301:'Transfer',303:'Restart'})[id] || '',
    start(id) {
      state.starts.push(id);
      return state.rejectStart ? 0 : enter(id,0);
    },
    can_restart_level:() => +state.canRestart,
    restart_level() {
      state.retries++;
      if (state.rejectRestart) return 0;
      enter(state.id,state.level);
      pending = [303];
      return 1;
    },
    exiting:() => +state.exiting, failed:() => +state.failed,
    fade_seconds:() => 1, fade_remaining:() => state.fade,
    next() {
      state.transfers++;
      if (state.rejectTransfer) return 0;
      return state.id === 7 && state.level === 0 ? enter(7,1) : 2;
    },
    objective_count:() => +(state.id === 7),
    objective:() => 200, has_objective:() => +(state.level === 1),
    events() { state.batch=pending; pending=[]; return state.batch.length; },
    event_kind:() => 7, event_value:(i,key) => key === 3 ? state.batch[i] : 0,
    checkpoint() {state.saves++; return 32;},
    restore(id,level) {
      state.restores.push([id,level]);
      state.canRestart=false;
      return enter(id,level);
    }
  };
  for (const [key,fn] of Object.entries(impl)) p.module['_nolf_campaign_' + key]=fn;
  function keys(...codes) { for (const code of codes) p.key(code); p.frame(); }
  function exit(fade=0) {state.exiting=true;state.fade=fade;p.frame();}
  function fail() {state.failed=true;p.frame();}
  function has(label) {assert.ok(p.labels.includes(label),JSON.stringify(p.labels));}
  function lacks(label) {assert.ok(!p.labels.includes(label),JSON.stringify(p.labels));}
  return {...p, state, keys, exit, fail, has, lacks};
}

test('world handoff waits for fade, changes level once and retains objectives in summary',t=>{
  const p=route(t);
  p.keys('Enter');
  p.has('First · Test-7-0');
  p.exit(.2);
  p.keys('F6');
  assert.equal(p.state.saves,0);
  assert.equal(p.state.transfers,0);
  p.state.fade=0;p.frame();p.frame();
  assert.equal(p.state.transfers,1);
  p.has('First · Test-7-1');p.has('Transfer');
  p.exit();p.frame();
  assert.equal(p.client.state(),'debrief');
  assert.equal(p.state.transfers,2);
  p.has('Mission complete');p.has('Task');p.has('1 / 1');p.has('Next mission');
  p.keys('Enter');
  assert.deepEqual(p.state.starts,[7,19]);
  p.has('Last · Test-19-0');p.lacks('Task');
  p.exit();
  p.has('Mission complete');p.lacks('Next mission');p.lacks('Continue');
  p.keys('Enter');
  assert.equal(p.client.state(),'menu');
  p.lacks('Continue');
  assert.deepEqual(p.state.starts,[7,19]);
});

test('opening summary and main menu preserve one explicit Continue to the next authored id',t=>{
  const p=route(t);
  p.keys('ArrowDown','Enter');p.exit();
  p.has('Opening');p.has('Continue');p.lacks('Next mission');
  p.keys('Escape');
  assert.equal(p.client.state(),'menu');
  p.has('Continue');p.has('New game');p.has('Opening sequence');
  p.keys('Enter');
  p.has('First · Test-7-0');
  assert.deepEqual(p.state.starts,[3,7]);
});

test('leaving the regular summary for the main menu does not lose progression',t=>{
  const p=route(t);
  p.keys('Enter');p.exit();p.exit();
  p.keys('ArrowDown','Enter');
  p.has('Continue');
  p.keys('Enter');
  assert.deepEqual(p.state.starts,[7,19]);
});

test('rejected world handoff pauses without repeated loads, save or timeline drift',t=>{
  const p=route(t);
  p.keys('Enter');p.state.rejectTransfer=true;p.exit();
  p.has('Retry transfer');p.has('Could not load the next level.');
  assert.equal(p.client.state(),'paused');
  const ticks=p.calls.ticks;
  p.keys('F6');p.frame();p.frame();
  assert.equal(p.state.saves,0);
  assert.equal(p.calls.ticks,ticks);
  assert.equal(p.state.transfers,1);
  p.keys('Enter');
  assert.equal(p.state.transfers,2);
  p.keys('Escape');
  assert.equal(p.client.state(),'menu');
  p.has('Retry transfer');
  p.state.rejectTransfer=false;
  p.keys('Enter');
  p.has('First · Test-7-1');p.has('Transfer');
  assert.equal(p.state.transfers,3);
});

test('a failed next mission retains the summary and can be selected again',t=>{
  const p=route(t);
  p.keys('Enter');p.exit();p.exit();
  p.state.rejectStart=true;p.keys('Enter');
  assert.equal(p.client.state(),'debrief');
  p.has('Mission complete');p.has('Next mission');p.has('Task');
  p.state.rejectStart=false;p.keys('Enter');
  p.has('Last · Test-19-0');
});

test('later level restart uses indexed native start state and recovers from rejection',t=>{
  const p=route(t);
  p.keys('Enter');p.exit();p.fail();
  p.has('Restart level');p.has('Restart mission');
  p.state.rejectRestart=true;p.keys('Enter');
  assert.equal(p.client.state(),'debrief');
  p.has('Could not restart this level.');
  p.state.rejectRestart=false;p.keys('Enter');
  assert.equal(p.state.retries,2);
  assert.deepEqual(p.state.starts,[7]);
  p.has('First · Test-7-1');p.has('Restart');
});

test('first level and unavailable entry snapshots provide a full mission restart',t=>{
  const p=route(t);
  p.keys('Enter');p.fail();
  p.has('Restart mission');p.lacks('Restart level');
  p.keys('Enter');p.exit();p.state.canRestart=false;p.fail();
  p.has('Restart mission');p.lacks('Restart level');
  p.keys('Enter');
  assert.equal(p.state.retries,0);
  assert.deepEqual(p.state.starts,[7,7,7]);
  p.has('First · Test-7-0');
});

test('saved continuation restores the exact level and hides unsupported restart',async t=>{
  const p=route(t);
  p.keys('Enter');p.exit();
  assert.equal(await p.client.retrySave(),true);
  p.fail();p.keys('Escape');
  p.has('Continue saved game');
  p.keys('ArrowUp','Enter');
  assert.deepEqual(p.state.restores,[[7,1]]);
  p.has('First · Test-7-1');
  p.fail();p.lacks('Restart level');
});

test('return from pause keeps the original scene available without resetting its timer',t=>{
  const p=route(t);
  p.keys('Enter');p.exit();
  p.keys('Escape','ArrowUp','Enter');
  p.has('Resume');p.lacks('First · Test-7-1');
  const ticks=p.calls.ticks;p.frame();
  assert.equal(p.calls.ticks,ticks);
  p.keys('Enter');
  assert.equal(p.client.state(),'gameplay');
  assert.deepEqual(p.state.starts,[7]);
  p.has('First · Test-7-1');
});

test('pointer selection uses the authored successor and cannot activate it twice',t=>{
  const p=route(t);
  p.keys('ArrowDown','Enter');p.exit();
  const press=pressed=>p.client.pointerButton({button:0,x:42,y:144,inside:true,pressed});
  press(true);press(false);press(false);p.frame();
  assert.deepEqual(p.state.starts,[3,7]);
});

test('gamepad confirmation of a retry only restarts the current level once',t=>{
  const p=route(t);
  p.keys('Enter');p.exit();p.fail();
  const pad={index:0,connected:true,axes:[0,0],buttons:[{pressed:true}]};
  for(let i=0;i<2;i++)p.host.dispatchEvent(Object.assign(
    new Event('wasm-game-framework-controller-frame'),{detail:{gamepad:pad}}));
  p.frame();
  assert.equal(p.state.retries,1);p.has('First · Test-7-1');
});
