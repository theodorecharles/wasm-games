import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const dist=pathToFileURL(process.argv[2]);
const {registerType}=await import(dist);
const {createFrame}=await import(new URL('frame.mjs',dist));
const fixture=['Semi or bus,,,','vpbus,vplorry,ENDOFDATA','Police Car,,,','vpfire,ENDOFDATA',
  'Always nitro,,,','FALSE,,,'];
const encode=rows=>new TextEncoder().encode(rows.join('\r\n')+'\r\n');
const normal={heavy:false,emergency:false,alwaysNitro:false};
assert.deepEqual(await registerType(encode(fixture),'vpsport'),normal);
assert.deepEqual(await registerType(encode(fixture),'VPBUS'),{...normal,heavy:true});
assert.deepEqual(await registerType(encode(fixture),'vpfire'),{...normal,emergency:true});
assert.deepEqual(await registerType(encode([...fixture.slice(0,5),'TRUE,,,']),'vplorry'),
  {...normal,heavy:true,alwaysNitro:true});
assert.deepEqual(await registerType(encode(fixture),'vpsport'),normal);
for (const row of ['vpbus','vpbus,ENDOFDAT','vpbus,,ENDOFDATA','vpbus,ENDOFDATA,other',
  'vp'+ 'l'.repeat(2100)+',ENDOFDATA','vpbus\0,ENDOFDATA','vpa/vpb,ENDOFDATA']){
  const invalid=fixture.slice();
  invalid[1]=row;
  assert.equal(await registerType(encode(invalid),'vpbus'),null);
}
assert.equal(await registerType(encode(fixture.slice(0,5)),'vpbus'),null);
assert.equal(await registerType(encode([...fixture,'extra']),'vpbus'),null);
assert.equal(await registerType(encode(fixture),'vpbus\0'),null);
const frame=await createFrame();
assert(frame.key('KeyH',true));
frame.step(0,{draw:false});
assert(frame.isHeld(35));
frame.clearInput();
assert(!frame.isHeld(35));
// The integration test uses an artificial flat plane and no rendering or
// audio devices. Redundant input sources must release independently.
const {createVehicleSession}=await import(new URL('bench.mjs',dist));
const wheels=[-1,1].flatMap(z=>[-1,1].map(x=>({
  anchor:[x,.3,z],min:[-.1,-.3,-.3],max:[.1,.3,.3]})));
const values=[];
let pauses=0, disposed=0;
const session=await createVehicleSession({
  start:{x:0,y:0,z:0,angle:0},wheels,tune:{Mass:1000,'Engine.MaxHorsePower':100,
    'WheelFront.SteeringLimit':.4,'WheelFront.StaticFric':1,'WheelBack.StaticFric':1,
    'Drivetrain.BrakeDynamicCoef':.9},
  surfaces:{below:()=>({y:0,normal:[0,1,0],face:{surface:'road'}})},
  probe:()=>({footprint:[]}),chase:{dispose(){}},radar:{},
  sound:{update(input){values.push(input.horn);},pause(){++pauses;},dispose(){++disposed;}}
});
const tick=t=>session.step(t,{draw:false});
tick(0);
session.key('KeyH',true);tick(1);
session.key('KeyH',true,1);tick(2);
session.key('KeyH',false);tick(3);
session.key('KeyH',false,1);tick(4);
session.key('KeyH',true);tick(5);
session.suspend();tick(6);
assert.deepEqual(values,[false,true,true,true,false,true,false]);
session.dispose();
assert.equal(pauses,2);
assert.equal(disposed,1);
console.log('Registration, invalid records, SDL H, simultaneous inputs, pause and cleanup passed.');

// Synthetic 120 Hz motion on a flat plane. No archive, browser or device.
const race = {id: 'synthetic', mode: 'blitz', city: 'demo', start: {x: 0, y: 0, z: 0, angle: 0},
  checkpoints: [-20, -40].map(z => ({x: 0, y: 0, z})), amateur: {timeLimit: 12}};
async function fixtureSession(options) {
  const cues = [], reverse = [];
  let focused = true;
  const actor = await createVehicleSession({
    start: race.start, wheels, focused: () => focused,
    tune: {Mass: 1000, 'Engine.MaxHorsePower': 100, 'WheelFront.SteeringLimit': .4,
      'WheelFront.StaticFric': 1, 'WheelBack.StaticFric': 1, 'Drivetrain.BrakeDynamicCoef': .9},
    surfaces: {below: () => ({y: 0, normal: [0, 1, 0], face: {surface: 'road'}})},
    probe: () => ({footprint: []}), chase: {dispose() {}}, radar: {},
    sound: {update(input) { reverse.push(input.reverse); }, cue(name) { cues.push(name); },
      pause() { cues.push('pause'); }, dispose() {}},
    challenge: options && {race, model: 'vptest', ...options}
  });
  let time = 0;
  const step = () => { actor.step(time, {draw: false}); time += 250; };
  return {actor, cues, reverse, step, focus: value => { focused = value; }};
}

{
  const {actor, cues, reverse, step, focus} = await fixtureSession();
  step();
  assert(actor.shift());
  step();
  assert(actor.shift());
  step();
  focus(false);
  assert(actor.shift());
  step();
  assert.deepEqual(reverse, [false, true, false]);
  assert.deepEqual(cues, ['shift', 'shift']);
  actor.dispose();
}
{
  const {actor, cues, step} = await fixtureSession({skill: 'amateur'});
  step();
  actor.suspend();
  step();
  for (let i = 0; i < 12; ++i) step();
  assert.deepEqual(cues, ['startracelow', 'pause', 'startracelow', 'startracelow', 'startracehigh']);
  for (let i = 0; i < 48; ++i) step();
  assert(actor.trial.current().expired);
  actor.suspend(true);
  assert.deepEqual(cues.slice(5), ['timerwarning', 'pause', 'youlose']);
  actor.reset();
  step();
  assert.deepEqual(cues.slice(-2), ['pause', 'startracelow']);
  actor.dispose();
}
{
  const {actor, cues, step} = await fixtureSession({});
  actor.key('KeyW', true);
  for (let i = 0; i < 60 && !actor.trial.current().course.finished; ++i) step();
  assert(actor.trial.current().course.finished);
  assert.equal(actor.shift(), false);
  actor.suspend(true);
  assert.deepEqual(cues.slice(4), ['waypoint', 'pause', 'lastwaypoint']);
  const best = actor.trial.result();
  actor.dispose();
  const replay = await fixtureSession({best, replay: true});
  for (let i = 0; i < 60 && !replay.actor.trial.current().course.finished; ++i) replay.step();
  assert(replay.actor.trial.current().course.finished);
  replay.actor.suspend(true);
  assert.deepEqual(replay.cues, ['pause']);
  replay.actor.dispose();
}
console.log('Successful gear changes, countdown, pause, gate, finish, warning, timeout and replay passed.');

// The shared reverse loop requires both native registration and a named WAV.
{
  const {soundProfile} = await import(dist);
  const metadata = new Map([
    ['aud/cardata/shared/vehtypes.csv', encode(fixture)],
    ['aud/cardata/shared/semidata.csv', encode(['reverse sample,air blow sample,reverse volume,air blow volume',
      'testalarm,unused,0.87,0.8'])],
    ['aud/aud22/engines/slow.22k.wav', new Uint8Array(44)],
    ['aud/aud22/testalarm.22k.wav', new Uint8Array(44)]
  ]);
  for (const name of ['vpbus', 'vpsport']) metadata.set('aud/cardata/player/' + name + '.csv',
    encode(['Horn wave name,Horn volume,flags,Num Engine Samples', 'none,0,0,1',
      'Engine wave name', 'slow,0.5,0.8,1,850,1500,3500,0.7,1.4,1,4000']));
  const profile = model => soundProfile([{files: [...metadata.keys()].map(name => ({name, size: 128, stored: 128})),
    read: name => metadata.get(name)}], model);
  assert.equal((await profile('vpsport')).alarm, null);
  const alarm = (await profile('vpbus')).alarm;
  assert.equal(alarm.volume, .87);
  assert.equal(alarm.files[0].path, 'aud/aud22/testalarm.22k.wav');
  metadata.delete('aud/aud22/testalarm.22k.wav');
  assert.equal((await profile('vpbus')).alarm, null);
}
console.log('Heavy vehicle reverse metadata and missing sample checks passed.');
