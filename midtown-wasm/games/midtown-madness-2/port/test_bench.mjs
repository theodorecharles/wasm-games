import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { openArchive } from './archive.mjs';
import { drivingEntries } from './driving.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { bundleDave, syntheticVehicle } from './fixtures.mjs';

const url = pathToFileURL(process.argv[2]);
const { installBench } = await import(url);
const html = await readFile(new URL('instruments.html', url), 'utf8') + '<canvas id="perspective"></canvas>';
const columns = 'CarType,TimeofDay,Weather,Opponents,Cops,Ambient,Peds,NumLaps,TimeLimit,Difficulty';
const table = 'Description, ' + columns + ', ' + columns + '\n' +
  'test,0,1,2,0,0,.3,.4,1,99,1,0,3,1,0,1,.1,.2,4,75,2\n';
const map = '[Speed Limit]\n20\n[Exceptions]\n0\n[Police]\n0\n[Opponent]\n0\n';
const bytes = {
  'tune/road.cinfo': Buffer.from('MapName=road\nRaceDir=road\nBlitzCount=0\nCircuitCount=0\n' +
    'CheckpointCount=1\nCheckpointNames=Test\n'),
  'race/road/mmracedata.csv': Buffer.from(table),
  'race/road/race0waypoints.csv': Buffer.from('x,y,z,a,radius,frame rate,state changes,texture changes,msg\n' +
    '0,0,0,0,1,0,0,0,\n0,0,-30,0,1,0,0,0,\n500,0,-30,0,1,0,0,0,\n'),
  'race/road/race0.aimap': Buffer.from(map), 'race/road/race0.aimap_p': Buffer.from(map),
  'tune/vehicle/example.vehcarsim': Buffer.from('type: a\nvehCarSim {\n Mass 1500\n InertiaBox 1 1 1\n' +
    ' CenterOfGravity 0 0 0\n Engine {\n  MaxRPM 4000\n  MaxHorsePower 100\n }\n' +
    ' WheelFront {\n  SteeringLimit 0.4\n  StaticFric 1.1\n }\n}\n'),
  'geometry/example.pkg': syntheticVehicle(),
  'tune/camera/example.camPovCS': Buffer.from('type: a\ncamPovCS {\nOffset 0 1 0\nPitch 0\nLookAt 0\n' +
    'ApproachOn 0\nPOVJitterAmp 0\nCameraFOV 70\nCameraNear 0.1\nCameraFar 200\n}'),
  'bound/example_BOUND.bnd': Buffer.from('version: 1.01\nverts: 4\nmaterials: 1\nedges: 0\npolys: 1\n' +
    'v -1 0.2 -2\nv 1 0.2 -2\nv 1 0.2 2\nv -1 0.2 2\n' +
    'mtl default {\nelasticity: 0.1\nfriction: 0.5\neffect: none\nsound: 0\n}\nquad 0 1 2 3 0\n'),
};
for (let i = 0; i < 4; ++i) {
  const wheel = Buffer.alloc(48);
  wheel.writeFloatLE(i % 2 ? 1 : -1, 36);
  wheel.writeFloatLE(i < 2 ? -1.5 : 1.5, 44);
  bytes['geometry/example_whl' + i + '.mtx'] = wheel;
}
const core = await openArchive(bundleDave(bytes));
const city = {
  vertices: new Float32Array([-200, 0, -200, 200, 0, -200, 200, 0, 200, -200, 0, 200]),
  rooms: [null, {id: 1, attributes: new Uint16Array([0xaa, 0, 1, 2, 3])}],
};
const surfaces = buildSurfaces(city);
const source = {name: 'road', city, surfaces, core, entries: drivingEntries(core.files)};
const elements = {};
let fills = 0, pending = null, tickId = 0;
const ctx = {beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, clearRect() {}, fillRect() {},
  fill() { ++fills; }, stroke() {}};
const events = () => ({
  addEventListener(type, fn) { this[type] = fn; },
  removeEventListener(type, fn) { assert.equal(this[type], fn); delete this[type]; },
});
for (const [, id] of html.matchAll(/\bid="(\w+)"/g)) {
  assert(!elements[id], 'Duplicate element ' + id);
  elements[id] = {...events(), children: [], value: '', textContent: '', focused: false,
    width: 420, height: 420, append(node) { this.children.push(node); },
    replaceChildren() { this.children = []; },
    getContext(type) { return type === '2d' ? ctx : null; }, setAttribute() {},
    focus() { this.focused = true; }, classList: {toggle() {}}};
}
const touch = {...events(), dataset: {key: 'ArrowUp'}, setPointerCapture() {}};
const win = {...events(), navigator: {getGamepads: () => []},
  requestAnimationFrame(fn) { assert.equal(pending, null); pending = fn; return ++tickId; },
  cancelAnimationFrame(id) { if (id === tickId) pending = null; }};
const document = {...events(), defaultView: win, hasFocus: () => true,
  querySelector: id => elements[id.slice(1)], querySelectorAll: () => [touch], createElement: () => ({})};
elements.challengeHud.ownerDocument = {createElement: () => ({
  style: {}, children: [], append(child) { this.children.push(child); }, setAttribute() {}, textContent: '', hidden: false,
})};
function hudField(key) {
  const strip = elements.challengeHud.children[0].children[0];
  const field = strip.children.find(child => child.className === 'run-' + key);
  return field.children.slice(0, 3).map(child => child.textContent);
}
const settle = () => new Promise(resolve => setImmediate(resolve));
const bench = installBench(document);
const {bench: panel, event, startPoint, startTest, views, feedback, telemetry, viewStatus, runtime, perspective} = elements;
const step = time => { const fn = pending; pending = null; fn(time); };
await bench.configure(source);
assert(!panel.hidden && !startTest.disabled, feedback.textContent);
assert.equal(event.children.length, 1);
assert.equal(startPoint.children.length, 3);
startPoint.value = '2';
startPoint.change();
await startTest.click();
assert.match(feedback.textContent, /ground/);
assert(!pending && !startTest.disabled);
startPoint.value = '0';
startPoint.change();
await startTest.click();
assert(!runtime.hidden && views.focused && pending, feedback.textContent);
assert.equal(elements.subject.textContent, 'Test · example · Start');
assert(!elements.cameraView.hidden);
views.keydown({code:'KeyV',preventDefault(){}});
assert.match(elements.cameraView.textContent,/Chase/);
elements.cameraView.click();
assert.match(elements.cameraView.textContent,/Driver/);
step(0);
assert.match(viewStatus.textContent, /WebGL 2 required/);
assert(perspective.hidden && fills > 0);
assert.match(telemetry.textContent, /Drive · 0.0 m\/s · Marker 30.0 m.*Body gap 0.20 m/);
const input = {code: 'KeyW', preventDefault() {}};
views.keydown(input);
for (let i = 1; i <= 30; ++i) step(i * 1000 / 60);
assert.match(telemetry.textContent, /Throttle 100%/);
assert.doesNotMatch(telemetry.textContent, /Drive · 0.0 m\/s/);
views.keyup(input);
elements.gear.click();
assert.match(feedback.textContent, /Stop before shifting/);
win.blur();
assert(!pending);
elements.pauseTest.click();
step(30000);
assert.match(telemetry.textContent, /Throttle 0%/);
elements.resetTest.click();
elements.gear.click();
step(30010);
assert.match(telemetry.textContent, /Reverse/);
touch.pointerdown({pointerId: 1, preventDefault() {}});
step(30040);
assert.match(telemetry.textContent, /Throttle 100%/);
const up = {code: 'ArrowUp', preventDefault() {}};
views.keydown(up);
touch.pointercancel({pointerId: 1});
step(30060);
assert.match(telemetry.textContent, /Throttle 100%/);
views.keyup(up);
step(30080);
assert.match(telemetry.textContent, /Throttle 0%/);
document.hidden = true;
document.visibilitychange();
assert(!pending);
elements.stopTest.click();
assert(runtime.hidden && !elements.planPanel.hidden && !startTest.disabled);
assert(!perspective.webglcontextlost);
const lateStart = startTest.click();
bench.release();
await lateStart;
assert(panel.hidden && !pending && !perspective.webglcontextlost);
document.hidden = false;
await bench.configure(source);
assert(!elements.timed.disabled, feedback.textContent);
await elements.timed.click();
assert(!runtime.hidden && pending && elements.markerControl.hidden, feedback.textContent);
step(0);
assert(!elements.challengeHud.hidden);
views.keydown(input);
for (let i = 1; i <= 14; ++i) step(i * 250);
await elements.saveRun.click();
assert(!pending && !elements.resumeRun.hidden, feedback.textContent);
elements.stopTest.click();
await elements.resumeRun.click();
assert(!pending && !runtime.hidden, feedback.textContent);
elements.pauseTest.click();
step(5000);
views.keydown(input);
for (let i = 1; i <= 30 && pending; ++i) step(5000 + 250 * i);
assert(!pending && elements.saveRun.disabled, feedback.textContent);
assert.match(feedback.textContent, /Finished/);
assert.equal(hudField('gap')[2], 'Checking best');
await settle();
assert.match(feedback.textContent, /New best .*This tab only/);
const firstTime = hudField('clock')[1];
assert.deepEqual(hudField('clock'), ['New best', firstTime, 'Best ' + firstTime]);
assert.equal(hudField('gap')[2], 'First finish');
assert(!pending, 'redrawing the record must not schedule more motion');
elements.stopTest.click();
await event.change();
assert(!elements.watch.hidden, feedback.textContent);
await elements.watch.click();
assert(!runtime.hidden && elements.saveRun.hidden && elements.gear.disabled);
step(10);
for (let i = 1; i <= 40 && pending; ++i) step(10 + 250 * i);
assert.equal(feedback.textContent, 'Replay complete');
await settle();
assert.deepEqual(hudField('clock'), ['Replay', firstTime, 'Best ' + firstTime]);
assert.deepEqual(hudField('gap'), ['Last sector', firstTime, 'Gate 1']);
elements.resetTest.click();
assert.equal(hudField('clock')[0], 'Replay');
assert.equal(hudField('gap')[1], '—');
bench.release();
assert(panel.hidden && !pending);
const states = [];
let presented = 0, active = false, visible = false, accepting = true, pad = null;
// A hosted renderer is slotted beside the instrument shadow tree. Match
// the shell's synchronous game-canvas focus at each gameplay transition.
let focusedSurface;
function focus(surface) {
  if (surface === focusedSurface) return;
  const prior = focusedSurface;
  focusedSurface = surface;
  prior?.blur?.({relatedTarget:surface});
}
views.focus = () => focus(views);
perspective.focus = () => focus(perspective);
const escape = () => focusedSurface.keydown({code:'Escape', preventDefault() {}});
win.navigator.getGamepads = () => assert.fail('Only framework-selected input may be sampled');
const hosted = installBench(document, {
  resolution: 640, driver: 'Pat', readGamepad: () => pad,
  state(value) {
    if (states.at(-1) === value) return;
    states.push(value);
    if (value === 'gameplay') perspective.focus();
  }, running(value) { active = value; },
  driving(value) { visible = value; }, ready: () => accepting, presented() { ++presented; },
});
await hosted.configure(source);
await elements.timed.click();
assert.equal(elements.subject.textContent, 'Pat · Test · example');
assert(visible && active);
assert.equal(perspective.width, 640);
step(0);
assert.equal(states.at(-1), 'loading');
assert.equal(presented, 1);
accepting = false;
step(1);
assert.equal(presented, 1);
accepting = true;
for (let i = 1; i <= 12; i++) step(250 * i);
assert.equal(states.at(-1), 'gameplay');
pad = {mapping: 'standard', buttons: Array(8).fill(0).fill(1, 7)};
step(3100);
assert.match(telemetry.textContent, /Throttle 100%/);
pad = null;
step(3200);
assert.match(telemetry.textContent, /Throttle 0%/);
hosted.contextLost();
assert(!pending && !active && visible);
assert.equal(states.at(-1), 'paused');
hosted.contextRestored();
assert(!pending && !active);
elements.pauseTest.click();
step(4000);
views.keydown(input);
for (let i = 1; i <= 30 && pending; ++i) step(4000 + i * 250);
assert.equal(states.at(-1), 'debrief');
assert(!active && visible);
// Restart from the results panel. No click or pointer interaction should
// be needed before accelerating or using Escape on the focused renderer.
elements.resetTest.click();
await settle();
assert.equal(feedback.textContent, '', 'stale completion must not overwrite restart');
assert.equal(hudField('clock')[0], 'Start in');
step(15000);
assert.equal(states.at(-1),'loading');
assert.equal(focusedSurface,views);
for(let i=1;i<=12;i++)step(15000+i*250);
assert.equal(states.at(-1),'gameplay');
assert.equal(focusedSurface,perspective);
assert.equal(typeof focusedSurface.keydown,'function','the focused shell canvas needs keyboard input');
focusedSurface.keydown(input);
step(18250);
assert.match(telemetry.textContent,/Throttle 100%/);
assert.doesNotMatch(telemetry.textContent,/Drive · 0.0 m\/s/);
focusedSurface.keyup(input);
step(18300);
assert.match(telemetry.textContent,/Throttle 0%/);
escape();
assert.equal(states.at(-1),'paused');
assert(!pending);
escape();
step(18500);
assert.equal(states.at(-1),'gameplay');
// Restart while driving. Publish the new clock immediately and retain
// throttle pressed in the count across #views -> game-canvas focus.
elements.resetTest.click();
assert.equal(states.at(-1),'loading');
step(19000);
focusedSurface.keydown(input);
for(let i=1;i<=12;i++)step(19000+i*250);
assert.equal(focusedSurface,perspective);
step(22250);
assert.match(telemetry.textContent,/Throttle 100%/);
assert.doesNotMatch(telemetry.textContent,/Drive · 0.0 m\/s/);
// Focus leaving both drive surfaces clears stale keys, including pressed
// keys whose keyup will now land in a different control.
focus(elements.pauseTest);
step(22300);
assert.match(telemetry.textContent,/Throttle 0%/);
assert(!elements.pauseTest.keydown);
perspective.focus();
for (const flag of ['altKey','ctrlKey','metaKey','isComposing']) {
  focusedSurface.keydown({code:'KeyW',[flag]:true,preventDefault(){ assert.fail(flag); }});
}
step(22350);
assert.match(telemetry.textContent,/Throttle 0%/);
escape();
assert.equal(states.at(-1),'paused');
elements.stopTest.click();
assert.equal(states.at(-1), 'menu');
perspective.keydown({code:'KeyW',preventDefault(){ assert.fail('menu keyboard input'); }});
assert(!active && !visible && !pending);
// A fresh launch publishes loading before the first archive read completes.
// Match the real replay -> menu -> new race sequence and deliver the initial
// key edge once. A held key has no obligation to repeat after focus changes.
let releaseRead, blocked = false;
const launchSource = {...source,core:{...core,read(name) {
  if (!blocked || name !== 'tune/vehicle/example.vehcarsim') return core.read(name);
  blocked = false;
  return new Promise((resolve,reject) => {
    releaseRead = fail => fail ? reject(Error('Fixture missing tuning')) : resolve(core.read(name));
  });
}}};
await hosted.configure(launchSource);
await settle();
assert(!elements.watch.hidden,'hosted best available');
await elements.watch.click();
step(0);
for (let i=1;i<=40 && pending;i++) step(i*250);
assert.equal(states.at(-1),'debrief');
assert.equal(feedback.textContent,'Replay complete');
elements.stopTest.click();
assert.equal(states.at(-1),'menu');
panel.focus = () => focus(panel);
function coldStart(button = elements.timed) {
  blocked = true;
  releaseRead = null;
  focus(button);
  const started = button.click();
  assert.equal(states.at(-1),'loading');
  assert(releaseRead && !pending && !active);
  return started;
}
function loadingKey(code, down, options = {}) {
  const event = {code, target:focusedSurface,preventDefault() {}, ...options};
  focusedSurface[down?'keydown':'keyup']?.(event);
}
function countdown() {
  step(0);
  for (let i=1;i<=12;i++) step(250*i);
  assert.equal(states.at(-1),'gameplay');
  assert.equal(focusedSurface,perspective);
  step(3250);
}
const opened = coldStart();
loadingKey('KeyW',true);
releaseRead();
await opened;
countdown();
assert.match(telemetry.textContent,/Throttle 100%/,'held W from preparation must reach GO');
assert.doesNotMatch(telemetry.textContent,/Drive · 0.0 m\/s/);
loadingKey('KeyW',false);
step(3300);
assert.match(telemetry.textContent,/Throttle 0%/);
elements.stopTest.click();
assert.equal(panel.tabIndex,-1);
const untouched = {preventDefault(){assert.fail('unrelated key or form interaction');}};
const staged = coldStart();
assert.equal(focusedSurface,panel);
loadingKey('KeyW',true);
loadingKey('KeyW',true,{repeat:true});
loadingKey('KeyA',true);
loadingKey('KeyW',false,{ctrlKey:true});
loadingKey('KeyW',true,{repeat:true}); // cancelled hold must stay released
for (const flag of ['altKey','ctrlKey','metaKey','isComposing']) {
  loadingKey('KeyW',true,{[flag]:true,...untouched});
}
loadingKey('ArrowUp',true,{target:elements.laps,...untouched});
for (const code of ['KeyP','Escape','KeyR','KeyV','Tab','Enter']) loadingKey(code,true,untouched);
releaseRead();
await staged;
assert.equal(focusedSurface,views);
step(0);
assert.match(telemetry.textContent,/Steering -100% · Throttle 0%/);
loadingKey('KeyA',false);
loadingKey('ArrowUp',true);
for (let i=1;i<=12;i++) step(250*i);
step(3250);
assert.match(telemetry.textContent,/Steering 0% · Throttle 100%/);
loadingKey('ArrowUp',false,{altKey:true,...untouched});
step(3300);
assert.match(telemetry.textContent,/Throttle 0%/);
elements.stopTest.click();
const releaseEarly = coldStart();
loadingKey('KeyW',true);
releaseRead();
await releaseEarly;
assert.equal(focusedSurface,views);
loadingKey('KeyW',false);
countdown();
assert.match(telemetry.textContent,/Throttle 0%/);
elements.stopTest.click();

// Even when focus comes back before the held archive read resolves, an
// intervening focus or visibility loss invalidates all buffered controls.
for (const invalidate of [
  () => { focus(elements.watch); focus(panel); },
  () => win.blur(),
  () => { document.hidden=true; document.visibilitychange(); document.hidden=false; },
  () => hosted.contextLost(),
]) {
  const opening = coldStart();
  loadingKey('KeyW',true);
  invalidate();
  releaseRead();
  await opening;
  countdown();
  assert.match(telemetry.textContent,/Throttle 0%/);
  elements.stopTest.click();
}
const failedRead = coldStart();
loadingKey('KeyW',true);
releaseRead(true);
await failedRead;
assert(!active && !visible && !pending);
assert.match(feedback.textContent,/Fixture missing tuning/);
assert.equal(states.at(-1),'menu');
const retried = coldStart();
releaseRead();
await retried;
countdown();
assert.match(telemetry.textContent,/Throttle 0%/);
elements.stopTest.click();

// Practising also benefits from held launch keys, but loading a save and
// spectating a ghost should never take ownership of setup keyboard input.
const practice = coldStart(elements.startTest);
loadingKey('ArrowUp',true);
releaseRead();
await practice;
step(0);
step(250);
assert.match(telemetry.textContent,/Throttle 100%/);
loadingKey('ArrowUp',false);
step(400);
assert.match(telemetry.textContent,/Throttle 0%/);
elements.stopTest.click();
await settle();
assert(!elements.watch.hidden);
const replayStart = coldStart(elements.watch);
assert.notEqual(focusedSurface,panel);
panel.keydown({...untouched,code:'KeyW',target:panel});
releaseRead();
await replayStart;
step(0);
assert.equal(telemetry.textContent,'Best run replay');
elements.stopTest.click();

// Resolving the previous archive while a new launch is waiting must
// neither transfer obsolete keys nor drop the new launch's held keys.
const cancelled = coldStart();
loadingKey('KeyW',true);
const staleRead = releaseRead;
hosted.release();
await hosted.configure(launchSource);
const current = coldStart();
loadingKey('KeyD',true);
staleRead();
await cancelled;
assert(!active && !pending);
releaseRead();
await current;
countdown();
assert.match(telemetry.textContent,/Steering 100% · Throttle 0%/);
loadingKey('KeyD',false);
step(3280);
assert.match(telemetry.textContent,/Steering 0% · Throttle 0%/);
elements.stopTest.click();
hosted.release();
console.log('Blocked preparation, menu handoff, held drive keys, cancelled input and re-entry passed.');

// A local route can contain a marker above the old one-unit placement
// ceiling. Use the real gate band without touching the recorded next point.
const raised = {};
const testPanel=installBench(document);
// Keep the actual course start on the flat low deck. The raised road starts
// just beyond a short connecting transition.
raised.vertices=Float32Array.of(-200,0,50,200,0,50,-200,0,-5,200,0,-5,
  -200,1.5,-15,200,1.5,-15,-200,1.5,-200,200,1.5,-200);
raised.rooms=[null,{id:1,attributes:Uint16Array.of(0x94,0,1,2,3,4,5,6,7)}];
const raisedRoad={...source,city:raised,surfaces:buildSurfaces(raised)};
await testPanel.configure(raisedRoad);
startPoint.value='1';
startPoint.change();
await startTest.click();
assert(!runtime.hidden&&pending,feedback.textContent);
assert.match(elements.subject.textContent,/Point 1.*1.50 m above marker/);
step(0);
assert.match(telemetry.textContent,/Marker 500.0 m/);
elements.stopTest.click();
testPanel.release();

// Recreate a removed remote marker in a synthetic archive. Loading the
// old run offers an explicit correction without mutating the stored record.
const {createMotion}=await import(new URL('motion.mjs',url));
const {createTrial,planTrial}=await import(new URL('trial.mjs',url));
const {raceEntries,loadRace,racePose}=await import(new URL('races.mjs',url));
const {decodeTune,decodeWheel}=await import(new URL('driving.mjs',url));
const {buildReachability}=await import(new URL('reach.mjs',url));
const {openProfile}=await import(new URL('profile.mjs',url));
const oldCity={
  vertices:Float32Array.of(-50,.025,-12,50,.025,-24,50,.025,-1,
    -10,0,-70,10,0,-70,-10,0,30,10,0,30),
  rooms:[null,
    {id:1,minX:49,maxX:51,minZ:-24,maxZ:-1,attributes:Uint16Array.of(0x8a,0,0,1,2)},
    {id:2,minX:-10,maxX:10,minZ:-70,maxZ:30,attributes:Uint16Array.of(0x92,3,4,5,6)}],
  contains(id,x,z){const r=this.rooms[id];return x>=r.minX&&x<=r.maxX&&z>=r.minZ&&z<=r.maxZ;},
};
const oldFloor=buildSurfaces(oldCity,{legacySidewalks:true}),newFloor=buildSurfaces(oldCity);
const recoveredSource={...source,city:oldCity,surfaces:newFloor};
const profile=await openProfile(null);
const original=await loadRace(core,(await raceEntries(core,'road'))[0]);
const planned=planTrial(original,buildReachability(oldCity,newFloor,1,1e-5));
const tune=decodeTune(bytes['tune/vehicle/example.vehcarsim']);
const wheels=Array.from({length:4},(_,i)=>decodeWheel(bytes['geometry/example_whl'+i+'.mtx']));
const motion=await createMotion({tune,wheels,surfaces:oldFloor,pose:racePose(planned.start)});
const slot=createTrial(motion,{race:planned,model:'example'}).save();
const oldY=Math.fround(oldFloor.below(0,-12,1).y);
slot.delay=0;
slot.ghost=null;
Object.assign(slot.motion,{body:[0,-12,0,0,0],ticks:72001,signedDistance:12,y:oldY});
Object.assign(slot.course,{ticks:72001,position:[0,oldY,-12]});
await profile.putRun(slot);
await testPanel.configure(recoveredSource);
await elements.resumeRun.click();
assert(!elements.recovery.hidden&&runtime.hidden&&!pending,feedback.textContent);
assert.match(elements.recoveryMessage.textContent,/save stays unchanged/);
elements.cancelRecovery.click();
assert(elements.recovery.hidden);
assert.deepEqual(await profile.getRun(),slot);
await elements.resumeRun.click();
await elements.recoverRun.click();
assert(elements.recovery.hidden&&!runtime.hidden&&!pending,feedback.textContent);
assert.match(feedback.textContent,/Corrected position loaded/);
assert.deepEqual(await profile.getRun(),slot);
await elements.saveRun.click();
const corrected=await profile.getRun();
assert.equal(corrected.motion.y,0);
assert.equal(corrected.course.position[1],0);
assert.deepEqual(corrected.motion.body,slot.motion.body);
assert.equal(corrected.course.ticks,slot.course.ticks);
testPanel.release();
// Exercise authored deadlines through the compiled host with an in-memory
// archive. All positions and metadata below are synthetic test records.
const packed={...bytes,
  'tune/road.cinfo':Buffer.from('LocalizedName=Workshop\nMapName=road\nRaceDir=road\n' +
    'BlitzCount=1\nBlitzNames=Prompt\nCircuitCount=1\nCircuitNames=Circle\n' +
    'CheckpointCount=1\nCheckpointNames=Test\n'),
  'tune/cars.txt':Buffer.from('example.info\n'),
  'tune/example.info':Buffer.from('BaseName=example\nDescription=Fixture\nColors=Blue|Green\n' +
    'Horsepower=100\nTop Speed=60\nDurability=1000\nMass=1500\n')};
for (const mode of ['blitz','circuit']) {
  packed['race/road/mm'+mode+'data.csv']=Buffer.from(table.replace(',99,1',',2,1').replace(',75,2',',1,2'));
  packed['race/road/'+mode+'0waypoints.csv']=Buffer.from(
    'x,y,z,a,radius,frame rate,state changes,texture changes,msg\n'+
    '0,0,0,0,1,0,0,0,\n0,0,-30,0,1,0,0,0,\n');
  for(const ext of ['aimap','aimap_p'])packed['race/road/'+mode+'0.'+ext]=Buffer.from(map);
}
const authored=await openArchive(bundleDave(packed));
await testPanel.configure({...source,core:authored,entries:drivingEntries(authored.files)});
assert.match(elements.cityTitle.textContent,/Workshop/);
assert.match(elements.carInfo.textContent,/Fixture.*Blue, Green/);
assert.equal(event.value,'blitz0');
assert(!elements.presetControl.hidden);
assert.equal(elements.preset.children.length,3);
elements.preset.value='pro';
elements.preset.change();
assert.match(elements.presetNote.textContent,/1 seconds?/);
await elements.timed.click();
assert.match(elements.subject.textContent,/Pro Blitz/);
for(let i=0;i<=14;i++)step(i*250);
await elements.saveRun.click();
const savedPreset=await profile.getPreset();
assert.equal(savedPreset.skill,'pro');
assert.equal(savedPreset.motion.ticks,60);
assert.deepEqual(await profile.getRun(),corrected);
elements.stopTest.click();
event.value='circuit0';
await event.change();
elements.preset.value='pro';
elements.preset.change();
assert(elements.lapsControl.hidden);
assert.match(elements.presetNote.textContent,/4 laps/);
await elements.resumePreset.click();
assert.equal(event.value,'blitz0');
assert.equal(elements.preset.value,'pro');
assert(!pending&&!runtime.hidden);
elements.pauseTest.click();
for(let i=0;i<=2;i++)step(4000+i*250);
assert(!pending&&elements.saveRun.disabled);
assert.match(feedback.textContent,/Time up/);
assert.deepEqual(await profile.getRun(),corrected);
assert.deepEqual(await profile.getPreset(),savedPreset);
assert.equal(await profile.getBest(savedPreset.key),null);
elements.resetTest.click();
assert(pending&&!elements.saveRun.disabled);
elements.stopTest.click();
event.value='race0';
await event.change();
assert(elements.presetControl.hidden);
assert.equal(elements.preset.value,'trial');
assert.equal(elements.timed.textContent,'Start time trial');
testPanel.release();
// An existing, newer database must never be overwritten or presented as
// a saved result. Reject just the local fake profile open for this test.
const unavailable = installBench(document);
const previousFactory = Object.getOwnPropertyDescriptor(globalThis, 'indexedDB');
try {
  Object.defineProperty(globalThis, 'indexedDB', {configurable:true, value:{
    open() { throw Object.assign(new Error('Newer database'), {name:'VersionError'}); },
  }});
  await unavailable.configure(source);
} finally {
  if (previousFactory) Object.defineProperty(globalThis, 'indexedDB', previousFactory);
  else delete globalThis.indexedDB;
}
assert.match(elements.storage.textContent, /Unsupported/);
await elements.timed.click();
step(0);
views.keydown(input);
for (let i=1;i<=50 && pending;i++) step(i*250);
await settle();
assert(!pending);
assert.match(feedback.textContent, /Finished.*Not saved/);
assert.equal(hudField('clock')[0], 'Finished');
assert.equal(hudField('gap')[2], 'Not saved');
unavailable.release();
console.log('Synthetic vehicle UI, placement, explicit recovery, timed presets, separate saves and cleanup passed.');
