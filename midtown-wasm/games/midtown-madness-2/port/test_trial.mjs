import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
const file = pathToFileURL(process.argv[2]);
const {createTrial, trialKey, planTrial} = await import(file);
const {createGhost} = await import(new URL('ghost.mjs', file));
const {createMotion} = await import(new URL('motion.mjs', file));
const {openProfile} = await import(new URL('profile.mjs', file));
const profile = await openProfile(null);
const tune = {Mass: 1400, 'Engine.MaxHorsePower': 130, 'WheelFront.SteeringLimit': 0.43,
  'WheelFront.StaticFric': 1.2, 'WheelBack.StaticFric': 1.1, 'Drivetrain.BrakeDynamicCoef': 0.95};
const wheels = [-1.25, 1.25].flatMap(z => [-0.8, 0.8].map(x => ({
  anchor: [x, .3, z], min: [-.1, -.3, -.3], max: [.1, .3, .3],
})));
const pose = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];
const surfaces = {below: () => ({normal: [0, 1, 0], y: 0, face: {surface: 'road'}})};
const spec = {tune, wheels, pose, surfaces};
const race = {id: 'sprint', city: 'demo', mode: 'blitz', start: {x: 0, y: 0, z: 0},
  checkpoints: [-20, -40, -60].map(z => ({x: 0, y: 0, z}))};
const graph = {event: () => ({start: true, legs: [{fromStart: true}, {fromStart: false}, {fromStart: true}]})};
const shortened = planTrial(race, graph);
assert.deepEqual(shortened.excluded, [2]);
assert.equal(shortened.checkpoints.length, 2);
assert.equal(race.checkpoints.length, 3);
assert.notEqual(trialKey(shortened, 'test', 1), trialKey(race, 'test', 1));
const run = async options => createTrial(await createMotion(spec), {race, model: 'test', ...options});
const a = await run();
const drive = {throttle: 1};
for (let i = 0; i < 12; ++i) a.advance(.25, drive);
assert.equal(a.current().countdown, null);
assert.equal(a.current().state.speed, 0);
for (let i = 0; i < 9; ++i) a.advance(.25, drive);
assert.equal(a.current().course.passed, 1);
const snapshot = JSON.parse(JSON.stringify(a.save()));
await profile.putRun(snapshot);
const resumed = await run({resume: await profile.getRun()});
assert.deepEqual(a.current(), resumed.current());
await assert.rejects(run({resume: {...snapshot, key: 'stale'}}), /trial save/);
await assert.rejects(run({resume: {...snapshot, ghost: {}}}), /ghost/);
await assert.rejects(run({resume: {...snapshot, motion: {...snapshot.motion, ticks: 3}}}), /clock/);
await assert.rejects(run({resume: {...snapshot, course: {...snapshot.course, position: [4, 0, -9]}}}), /position/);
for (let i = 0; i < 500 && !a.current().course.finished; ++i) {
  assert.deepEqual(a.advance(1 / 60, drive), resumed.advance(1 / 60, drive));
}
const best = a.result();
assert(best.elapsed > 0 && best.elapsed === best.ghost.end);
assert.equal(best.splits.length, 3);
assert.deepEqual(best.splits, resumed.result().splits);
// Straight drive toward z = -60. The radius-10 finish lies between
// physics ticks, and the visible car and stored ghost must stop on it.
const finish = a.current().state;
assert.equal(finish.seconds, best.elapsed);
assert.notEqual(best.elapsed * 120, Math.round(best.elapsed * 120));
assert.equal(finish.pose[11], -50);
assert(Math.abs(finish.signedDistance - 50) < 1e-5);
const ghost = createGhost();
assert(ghost.restore(best.ghost));
const endpoint = ghost.sample(best.elapsed);
assert.deepEqual(endpoint.pose, finish.pose);
assert.equal(endpoint.signedDistance, Math.fround(finish.signedDistance));
const coarse = await run({resume: snapshot});
for (let i = 0; i < 40 && !coarse.current().course.finished; ++i) coarse.advance(.25, drive);
assert.deepEqual(coarse.current().state, finish);
assert.deepEqual(coarse.result(), best);
assert.throws(() => a.save(), /unfinished/);
assert.equal(await profile.putBest(a.key, best), true);
assert.equal(await profile.putBest(a.key, best), false);
const retry = await run({best: await profile.getBest(a.key)});
assert(retry.current().ghost);
const replay = await run({best, replay: true});
assert.throws(() => replay.save(), /unfinished/);
for (let i = 0; i < 500 && !replay.current().course.finished; ++i) replay.advance(1 / 60, {});
assert.deepEqual(replay.current().course, a.current().course);
assert.deepEqual(replay.current().state.pose, a.current().state.pose);
assert.equal(replay.current().state.seconds, best.elapsed);
assert.equal(replay.current().state.signedDistance, endpoint.signedDistance);
const coarseReplay = await run({best, replay: true});
for (let i = 0; i < 40 && !coarseReplay.current().course.finished; ++i) coarseReplay.advance(.25, {});
assert.deepEqual(coarseReplay.current().state, replay.current().state);
assert.equal(replay.result(), null);
assert.equal(replay.reset().course.elapsed, 0);
assert.equal(a.reset().countdown, 3);
assert.deepEqual(a.current().best, best);
assert(a.current().ghost);
assert.equal(a.result(), null);
console.log('Timed challenge, ordered gates, saved motion, resume, ghost playback and finish passed.');

// Synthetic bus crest. The indexed deck enters the low gate before the
// rigid body above it. Ghosts and saved course positions use different Y.
{
  const {roadPose}=await import(file);
  const {createVehicleSession}=await import(new URL('bench.mjs',file));
  const wheels=[-3,3].flatMap(z=>[-.8,.8].map(x=>({
    anchor:[x,.3,z],min:[-.1,-.3,-.3],max:[.1,.3,.3],
  })));
  const bound={vertices:[-6,6].flatMap(z=>[-1,1].map(x=>[x,.45,z]))};
  const normal=[0,2/Math.sqrt(5),-1/Math.sqrt(5)];
  const surfaces={below(x,z,ceiling) {
    const y=Math.max(-5,z/2);
    return y>ceiling?null:{y,normal:z>-10?normal:[0,1,0],face:{surface:'road'}};
  }};
  const race={city:'grade',id:'test',mode:'blitz',start:{x:0,y:0,z:0,angle:0},
    checkpoints:[{x:0,y:-7.75,z:-20},{x:0,y:-5,z:-60}]};
  const spec={tune,wheels,bound,pose,surfaces};
  const challenge={race,model:'fixture'};
  let run,camera,map;
  const session=await createVehicleSession({...spec,start:race.start,challenge,probe:()=>({footprint:[]}),
    chase:{draw(p){camera=p;return true;},dispose(){}},radar:{draw(p){map=p;}},
    telemetry(data){run=data.run;}});
  session.step(0);
  session.key('KeyW',true);
  for(let i=1;i<=12;i++)session.step(i*250);
  let checked=false;
  for(let i=1;i<=480 && !run.course.passed;i++){
    session.step(3000+1000*i/120);
    const state=run.state;
    assert.equal(camera[10],state.pose[10]);
    assert.equal(map[10],state.deck);
    if (state.pose[10] <= state.deck+.5 || checked)continue;
    checked=true;
    const save=JSON.parse(JSON.stringify(session.trial.save()));
    assert.equal(save.motion.y,state.deck);
    assert.equal(save.course.position[1],state.deck);
    const trace=createGhost();
    assert(trace.restore(save.ghost));
    assert.equal(trace.sample(run.course.elapsed).pose[10],state.pose[10]);
    const restore=async resume=>createTrial(await createMotion(spec),{...challenge,resume});
    assert.deepEqual((await restore(save)).save(),save);
    const unlifted=roadPose(state);
    assert(trace.record(run.course.elapsed,unlifted,state.wheelAngle,state.signedDistance));
    const earlier={...save,ghost:trace.save()};
    assert.deepEqual((await restore(earlier)).save(),earlier);
    assert(trace.record(run.course.elapsed,unlifted,state.wheelAngle,state.signedDistance+5));
    await assert.rejects(restore({...earlier,ghost:trace.save()}),/replay position/);
    const altered=structuredClone(earlier);
    altered.course.position[1]+=0.2;
    await assert.rejects(restore(altered),/trial position/);
  }
  assert(checked && run.course.passed===1);
  assert(run.state.pose[10] > race.checkpoints[0].y+3);
  assert(run.state.deck <= race.checkpoints[0].y+3);
  session.dispose();
  console.log('Synthetic overhang preserved camera height, underlying gate contact, radar and previous saves.');
}
