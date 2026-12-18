import assert from 'node:assert/strict';
import {existsSync, openAsBlob} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import test from 'node:test';

const dist = process.env.MM2_TEST_DIST;
const base = dist ? pathToFileURL(resolve(dist) + '/') : new URL('./', import.meta.url);
const load = name => import(new URL(name+'.mjs',base));
const {recoverLegacy} = await load('legacy');
const {createMotion,ground} = await load('motion');
const {createTrial,planTrial} = await load('trial');
const {createGhost} = await load('ghost');
const {buildSurfaces} = await load('surfaces');
const {buildReachability} = await load('reach');
const {buildWalls} = await load('walls');
const {createBoundsQuery,decodeBound,boundsEntries} = await load('bounds');
const {raceEntries,loadRace,racePose} = await load('races');
const compiled = dist || existsSync(new URL('mm2-motion.mjs',base));
const unit = (name,fn) => test(name,{skip:compiled ? false : 'Set MM2_TEST_DIST to the compiled distribution'},fn);
const clone = x => JSON.parse(JSON.stringify(x));

function fixture(height=.025) {
  const room = (id,minX,maxX,minZ,maxZ,words) =>
    ({id,minX,maxX,minZ,maxZ,attributes:new Uint16Array(words)});
  const rooms = [null,room(1,49,51,-12,12,[0x8a,0,0,1,2]),room(2,-8,8,-60,45,[0x92,3,4,5,6])];
  const vertices = new Float32Array([-50,height,0, 50,height,-12, 50,height,12,
    -8,0,-60, 8,0,-60, -8,0,45, 8,0,45]);
  const city = {vertices,rooms,contains(id,x,z) {
    const r = rooms[id];
    return x>=r.minX && x<=r.maxX && z>=r.minZ && z<=r.maxZ;
  }};
  const tune = {Mass:1400,'Engine.MaxHorsePower':130,'WheelFront.SteeringLimit':.43,
    'WheelFront.StaticFric':1.2,'WheelBack.StaticFric':1.1,'Drivetrain.BrakeDynamicCoef':.95};
  const wheels = [-1.25,1.25].flatMap(z=>[-.8,.8].map(x=>({
    anchor:[x,.3,z],min:[-.1,-.3,-.3],max:[.1,.3,.3],
  })));
  const bound = {vertices:[[-1,.2,-2],[1,.2,-2],[1,.2,2],[-1,.2,2]],
    polygons:[{indices:[0,1,2,3],material:0}],materials:[{}]};
  const point = z=>({x:0,y:0,z,angle:0});
  const race = {id:'sprint',city:'demo',mode:'blitz',start:point(35),checkpoints:[point(10),point(-35)]};
  const surfaces = buildSurfaces(city);
  return {city,surfaces,graph:buildReachability(city,surfaces),probe:createBoundsQuery(city,surfaces),
    walls:buildWalls(city),origin:racePose(race.start),model:'test',laps:1,race,wheels,tune,bound};
}

// Serialize an unfinished example at a prescribed pose, without advancing
// the simulation, starting a game or opening storage.
async function snapshot(ctx, point={x:0,z:0,y:0,angle:0}, ticks=601) {
  const {city,race,wheels,tune,origin,model,laps} = ctx;
  const surfaces = ctx.previous ?? buildSurfaces(city,{legacySidewalks:true});
  const motion = await createMotion({tune,wheels,surfaces,pose:origin});
  const trial = createTrial(motion,{race,model,laps});
  const start = motion.snapshot();
  const data = trial.save();
  const {x,y,z,angle} = point;
  const pose = racePose({x,y,z,angle});
  const yaw = Math.atan2(-pose[6],pose[8])+0;
  const state = ground(surfaces,x,y,z,yaw,wheels,3);
  assert.equal(state.surface,'sidewalk');
  data.delay = 0;
  const distance = Math.hypot(x-origin[9],z-origin[11]);
  Object.assign(data.motion,{ticks,y:state.pose[10],body:[x,z,yaw,0,.1],signedDistance:distance,remainder:.25});
  Object.assign(data.course,{ticks,position:[...state.pose.subarray(9)],splits:ctx.splits ?? [2.2]});
  const ghost = createGhost();
  assert(ghost.record(0,start.pose,0,0));
  if (ticks<=72000) {
    assert(ghost.record(ticks/120,state.pose,.1,distance));
    data.ghost = ghost.save();
  } else data.ghost = null;
  const saved = clone(data);
  const restored = createTrial(motion,{race,model,laps,resume:saved});
  assert.deepEqual(clone(restored.save()),saved);
  return saved;
}

async function verify(ctx,data) {
  const {race,model,laps,surfaces,origin,wheels,tune} = ctx;
  const raw = JSON.stringify(data);
  const motion = await createMotion({tune,wheels,surfaces,pose:origin});
  assert.throws(()=>createTrial(motion,{race,model,laps,resume:data}),/motion save/);
  const proposed = await recoverLegacy(data,ctx);
  assert.equal(JSON.stringify(data),raw);
  assert.ok(proposed,'old floor should be recoverable');
  const {resume,message} = proposed;
  assert.match(message,/save stays unchanged/i);
  const expected = clone(data);
  const [x,z] = data.motion.body;
  const road = surfaces.below(x,z,data.motion.y+.001);
  expected.motion.y = expected.course.position[1] = Math.fround(road.y);
  if (expected.ghost) {
    assert.equal(resume.ghost.data.slice(0,-48),expected.ghost.data.slice(0,-48));
    assert.notEqual(resume.ghost.data,expected.ghost.data);
    expected.ghost.data = resume.ghost.data;
  }
  assert.deepEqual(resume,expected);
  const next = createTrial(motion,{race,model,laps,resume});
  assert.deepEqual(clone(next.save()),resume);
  assert.equal(next.current().state.support,wheels.length);
  assert.equal(await recoverLegacy(resume,ctx),null);
  resume.motion.body[0] = 123;
  resume.course.splits.push(1);
  assert.equal(JSON.stringify(data),raw);
}

test('the compatibility layer alone exposes the removed floor', async()=>{
  const ctx = fixture();
  assert.equal(await recoverLegacy(null,ctx),null);
  assert.equal(ctx.surfaces.stats.remoteSidewalks,1);
  assert.equal(ctx.surfaces.below(0,0).face.surface,'road');
  assert.equal(buildSurfaces(ctx.city,{legacySidewalks:true}).below(0,0).face.surface,'sidewalk');
});

unit('recover exact trial position and ghost endpoints for short and long runs',async()=>{
  const ctx = fixture();
  for (const ticks of [600,601,72000,72001]) await verify(ctx,await snapshot(ctx,undefined,ticks));
});

unit('mismatches in identity, clock, motion, course or recorded endpoint are refused',async()=>{
  const ctx = fixture();
  const valid = await snapshot(ctx);
  for (const change of [
    d=>d.version++, d=>d.key+='x', d=>d.city='other', d=>d.event='other', d=>d.model='other',
    d=>d.laps++, d=>d.delay=.2, d=>d.extra=true, d=>d.motion.version++, d=>d.motion.ticks++,
    d=>d.motion.y+=.00001, d=>d.motion.remainder=1, d=>d.motion.body[2]=.03,
    d=>d.motion.body[4]=.2, d=>d.motion.signedDistance++, d=>d.motion.body[3]=-1,
    d=>d.motion.reason='bad', d=>d.motion.reverse=0, d=>delete d.motion.reverse,
    d=>d.course.version++, d=>d.course.course='old', d=>d.course.ticks++,
    d=>d.course.splits=[.2,.1], d=>d.course.splits.push(3), d=>d.course.splits[0]=8,
    d=>d.course.position[0]+=.0001, d=>d.course.position[1]+=.0001, d=>d.course.position[2]+=.0001,
    d=>d.course.passed=5, d=>d.ghost=null, d=>delete d.ghost, d=>d.ghost.count--,
    d=>d.ghost.end+=.0001, d=>d.ghost.data=d.ghost.data.slice(1),
    d=>{const b=Buffer.from(d.ghost.data,'base64'); b.writeFloatLE(.0249,b.length-16); d.ghost.data=b.toString('base64');},
    d=>{const b=Buffer.from(d.ghost.data,'base64'); b.writeFloatLE(1,16); d.ghost.data=b.toString('base64');},
  ]) {
    const data=clone(valid);
    change(data);
    const original=JSON.stringify(data);
    assert.equal(await recoverLegacy(data,ctx),null,String(change));
    assert.equal(JSON.stringify(data),original);
  }
  const expired = await snapshot(ctx,undefined,72001);
  expired.ghost = valid.ghost;
  assert.equal(await recoverLegacy(expired,ctx),null);
});

unit('never switch rooms, graph components or decks to bypass invalid support or a collision',async()=>{
  const ctx = fixture();
  const data = await snapshot(ctx);
  const {city,surfaces,probe} = ctx;
  for (const mismatch of [
    {city:{...city,contains:()=>false}}, {city:{...city,contains:()=>true}},
    {graph:{component:()=>null}}, {graph:{component:(()=>{let index=0; return ()=>index++;})()}},
    {surfaces:{...surfaces,triangles:[...surfaces.triangles,{room:1,offset:0,surface:'sidewalk'}]}},
    {surfaces:{...surfaces,below:(x,z,...args)=>Math.abs(x)>.7 && z<0 ? null : surfaces.below(x,z,...args)}},
    {probe:(...args)=>({...probe(...args),contacts:1})},
    {probe:(...args)=>({...probe(...args),clearance:-.001})},
    {walls:{sweep:()=>({t:0})}}, {walls:{sweep:(a,b,r)=>r===0 ? {t:0} : null}},
  ]) assert.equal(await recoverLegacy(data,{...ctx,...mismatch}),null);
  for (const height of [.0005,.051,1.5]) {
    const other = fixture(height);
    assert.equal(await recoverLegacy(await snapshot(other,{x:0,y:height,z:0,angle:0}),other),null);
  }
});

test('optional London archive check at the four known removed sidewalk floors',
  {skip:!process.env.MM2_CORE}, async t=>{
  const {openArchive} = await load('archive');
  const {decodeCity} = await load('city');
  const {appendRoofSurfaces} = await load('roofs');
  const {appendInstanceSurfaces} = await load('instance');
  const {vehicleMeshEntries} = await load('vehiclemesh');
  const {drivingEntries,decodeTune,decodeWheel} = await load('driving');
  const core = await openArchive(await openAsBlob(process.env.MM2_CORE));
  const city = appendRoofSurfaces(await appendInstanceSurfaces(core,'london',
    decodeCity(await core.read('city/london.psdl'))));
  const surfaces = buildSurfaces(city);
  const previous = buildSurfaces(city,{legacySidewalks:true});
  const graph = buildReachability(city,surfaces,1,1e-5);
  const probe = createBoundsQuery(city,surfaces);
  const walls = buildWalls(city);
  const {tunes,wheels} = drivingEntries(core.files);
  const bounds=boundsEntries(core.files), meshes=vehicleMeshEntries(core.files);
  const vehicles=[];
  for (const [model,file] of tunes) {
    if (!wheels.has(model) || !bounds.has(model) || !meshes.has(model)) continue;
    vehicles.push({model,tune:decodeTune(await core.read(file)),bound:decodeBound(await core.read(bounds.get(model))),
      wheels:await Promise.all(wheels.get(model).map(async path=>decodeWheel(await core.read(path))))});
  }
  assert.equal(vehicles.length,22);
  const events = await raceEntries(core,'london');
  let checked=0;
  for (const [id,index] of [['blitz0',3],['circuit0',1],['circuit6',11],['race0',6]]) {
    const event = await loadRace(core,events.find(entry=>entry.id===id));
    const point = event.points[index];
    const race = planTrial(event,graph);
    const origin = racePose(race.start);
    const splits = Array.from({length:index-1},(_,i)=>(i+1)*6);
    for (const vehicle of vehicles) {
      const ctx = {city,surfaces,previous,graph,probe,walls,origin,race,laps:1,splits,...vehicle};
      for (const ticks of [12001,72001]) {
        const data = await snapshot(ctx,point,ticks);
        await verify(ctx,data);
        ++checked;
      }
    }
    t.diagnostic(id+' point '+index+' passed '+vehicles.length+' vehicles before and after the ghost cutoff');
  }
  assert.equal(checked,176);
});
