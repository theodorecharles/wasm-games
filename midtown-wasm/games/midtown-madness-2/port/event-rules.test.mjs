import test from 'node:test';
import assert from 'node:assert/strict';
import {eventRules,availableRules} from './event-rules.mjs';
import {createTrial,trialKey} from './trial.mjs';
import {createGhost} from './ghost.mjs';
import {openProfile} from './profile.mjs';

const point = x => ({x,y:0,z:0});
const race = {city:'fixture',mode:'blitz',id:'blitz0',start:point(0),checkpoints:[point(20)],
  amateur:{timeLimit:2,numLaps:3},pro:{timeLimit:1,numLaps:2}};
const circuit = {...race,id:'circuit0',mode:'circuit'};
const model = 'sample';

// Only the public motion contract and the fixed scheduler are simulated.
function motion(transform = state => state) {
  let ticks=0;
  function state() {
    const x=ticks/12;
    return transform({pose:Float32Array.of(1,0,0,0,1,0,0,0,1,x,0,0),speed:ticks?10:0,
      seconds:ticks/120,wheelAngle:0,signedDistance:x}, ticks);
  }
  return {
    reset(){ticks=0;return state();},
    advance(dt,controls,after) {
      for(let i=0;i<Math.round(dt*120);++i){++ticks;if(!after(state()))break;}
      return state();
    },
    save(){return {ticks};},
    restore(data){ticks=data.ticks;return state();}
  };
}
function setup(options={}, driver=motion()) {
  const trial=createTrial(driver,{race,model,skill:'pro',...options});
  if (!options.resume&&!options.replay) {
    for(let i=0;i<12;i++)trial.advance(.25,{});
    assert.equal(trial.current().course.elapsed,0);
  }
  return trial;
}
function frames(trial,n) {
  for(let i=0;i<n;++i)trial.advance(.25,{});
  return trial.current();
}

test('use lap counts only for circuits and deadlines only for Blitz',()=>{
  assert.equal(eventRules(race),null);
  assert.deepEqual(availableRules(race).map(r=>[r.skill,r.laps,r.seconds]),[['amateur',1,2],['pro',1,1]]);
  assert.deepEqual(availableRules(circuit).map(r=>[r.skill,r.laps,r.seconds]),[['amateur',3,null],['pro',2,null]]);
  assert.deepEqual(availableRules({...race,mode:'race'}),[]);
  assert.deepEqual(availableRules({...race,excluded:[3]}),[]);
  assert.deepEqual(availableRules({...race,checkpoints:[]}),[]);
  assert.throws(()=>eventRules(race,'invalid'),/Unavailable/);
  for(const timeLimit of [0,-2,1.5,Infinity,'20',NaN]) {
    assert.throws(()=>eventRules({...race,pro:{timeLimit}},'pro'),/Unavailable/);
  }
  assert.throws(()=>trialKey(circuit,model,1,'pro'),/preset laps/);
  assert.equal(setup({race:circuit,laps:2}).current().course.total,4);
});

test('stop at the deadline tick and never save, record a best or simulate after a timeout',()=>{
  const delayed={...race,checkpoints:[point(20.01)]};
  const trial=setup({race:delayed});
  assert.equal(frames(trial,3).remaining,.25);
  trial.advance(11/120,{});
  const timeout=trial.advance(.25,{});
  assert.equal(timeout.expired,true);
  assert.equal(timeout.course.finished,false);
  assert.equal(timeout.remaining,0);
  assert.equal(timeout.state.seconds,1);
  assert.equal(trial.result(),null);
  assert.throws(()=>trial.save(),/unfinished/);
  assert.deepEqual(frames(trial,4),timeout);
  assert.equal(trial.reset().expired,false);
  assert.equal(trial.current().remaining,1);
  assert.equal(trial.current().best,null);
});

test('accept a final-tick crossing and replay only a result inside the correct limit',()=>{
  const trial=setup();
  const finish=frames(trial,5);
  assert.equal(finish.course.finished,true);
  assert.equal(finish.expired,false);
  const best=trial.result();
  assert.equal(best.elapsed,1);
  const playback=setup({replay:true,best});
  assert.equal(frames(playback,4).course.finished,true);
  assert.equal(playback.result(),null);
  assert.throws(()=>setup({replay:true,best:{...best,elapsed:1.01,splits:[1.01]}}),/best splits/);
  const fast=setup({race:{...race,checkpoints:[point(19.5)]}});
  assert.equal(frames(fast,4).expired,false);
  assert(Math.abs(fast.result().elapsed-.95)<1e-6);
});

test('a fractional finish uses adjacent ticks across heading wrap, saves and frame pacing', () => {
  // A diagonal enters the radius-10 gate along the 6,8 direction halfway
  // between ticks 13 and 14. The prior ghost grid frame is at tick 12.
  const distance = ticks => ticks * ticks / 1024;
  const finish = (distance(13) + distance(14)) / 2;
  const [x, y, z] = [.75 * finish, finish / 4, finish];
  const course = {...race, checkpoints: [{x: x + 6, y, z: z + 8}]};
  const driver = () => motion((state, ticks) => {
    const heading = (ticks < 14 ? 170 : -170) * Math.PI / 180;
    const c = Math.cos(heading), s = Math.sin(heading), d = distance(ticks);
    return {...state, heading, reverse: true, speed: -ticks / 4, signedDistance: -1.25 * d,
      wheelAngle: ticks < 14 ? .25 : -.125,
      pose: Float32Array.of(c,0,s, 0,1,0, -s,0,c, .75 * d,d / 4,d)};
  });
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, a + ' != ' + b);
  const check = frame => {
    [-1,0,0, 0,1,0, 0,0,-1, x,y,z].forEach((value,i) => near(frame.pose[i], value));
    near(frame.signedDistance, -1.25 * finish);
    near(frame.wheelAngle, .0625);
  };
  const complete = (trial, dt) => {
    for (let i = 0; i < 30 && !trial.current().course.finished; ++i) trial.advance(dt, {});
    const result = trial.current();
    assert.equal(result.course.finished, true);
    assert.equal(result.state.seconds, result.course.elapsed);
    near(result.state.seconds, 13.5 / 120);
    near(Math.abs(result.state.heading), Math.PI);
    assert.equal(result.state.reverse, true);
    check(result.state);
    assert.deepEqual(trial.advance(.25, {}), result);
    return result.state;
  };
  const options = {race: course};
  const coarse = setup(options, driver());
  const final = complete(coarse, .25);
  near(final.speed, -13.5 / 4);
  assert.deepEqual(complete(setup(options, driver()), 1/120), final);
  const partial = setup(options, driver());
  partial.advance(13/120, {});
  const resume = JSON.parse(JSON.stringify(partial.save()));
  const resumed = setup({...options, resume}, driver());
  assert.deepEqual(complete(resumed, .125), final);
  const withoutGhost = setup({...options, resume:{...resume, ghost:null}}, driver());
  assert.deepEqual(complete(withoutGhost, .25), final);
  assert.equal(withoutGhost.result().ghost, null);

  const best = coarse.result();
  assert.deepEqual(resumed.result(), best);
  assert.equal(best.elapsed, best.ghost.end);
  const trace = createGhost();
  assert.ok(trace.restore(best.ghost));
  check(trace.sample(best.elapsed));
  const play = dt => complete(setup({...options, best, replay:true}, driver()), dt);
  const replay = play(.25);
  assert.deepEqual(replay, play(1/120));
  near(replay.speed, -1.25 * (finish - distance(12)) / (best.elapsed - .1));
});

test('first and deadline ticks both honor fractional gate entry', () => {
  for (const tick of [1, 120]) {
    const left = Math.fround((tick - 1) / 12), right = Math.fround(tick / 12);
    const crossing = left + (right - left) * .25;
    const options = {race: {...race, checkpoints: [point(10 + crossing)]}};
    const trial = setup(options);
    const finish = frames(trial, 4);
    assert.equal(finish.expired, false);
    assert.equal(finish.course.finished, true);
    assert.equal(finish.course.elapsed, (tick - .75) / 120);
    assert.equal(finish.state.seconds, finish.course.elapsed);
    assert.equal(finish.state.pose[9], Math.fround(crossing));
    assert.equal(finish.state.speed, tick === 1 ? 2.5 : 10);
    const replay = setup({...options, replay:true, best:trial.result()});
    assert.deepEqual(frames(replay, 4).state.pose, finish.state.pose);
  }
});

test('authenticate the preset, retain the V4 layout key, and isolate the two saved runs',async()=>{
  const free=setup({skill:'trial'});
  assert.equal('skill' in free.save(),false);
  assert.equal(trialKey(race,model,1),free.key);
  const event=setup();
  frames(event,3);
  const data=JSON.parse(JSON.stringify(event.save()));
  const from=setup({resume:data});
  assert.deepEqual(from.current(),event.current());
  assert.equal(frames(from,1).course.finished,true);
  assert.notEqual(free.key,event.key);
  assert.notEqual(event.key,trialKey(race,model,1,'amateur'));
  const edited={...race,pro:{timeLimit:3}};
  assert.throws(()=>setup({race:edited,resume:data}),/trial save/);
  assert.throws(()=>setup({resume:{...data,skill:'amateur'}}),/trial save/);
  assert.throws(()=>setup({resume:{...data,course:{...data.course,ticks:120},motion:{ticks:120}}}),/trial clock/);
  const storage=await openProfile(null);
  await storage.putRun(free.save());
  await storage.putPreset(data);
  assert.deepEqual(await storage.getPreset(),data);
  assert.deepEqual(await storage.getRun(),free.save());
  await storage.clearRun();
  assert.deepEqual(await storage.getPreset(),data);
});
