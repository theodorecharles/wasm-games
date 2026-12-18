// Metadata and geometry only. Never start a scene or advance a vehicle.
import {openAsBlob} from 'node:fs';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const dist=pathToFileURL(process.argv[3]+'/');
const load=name=>import(new URL(name+'.mjs',dist));
const {openArchive}=await load('archive');
const {decodeCity}=await load('city');
const {appendInstanceSurfaces}=await load('instance');
const {appendRoofSurfaces}=await load('roofs');
const {buildSurfaces}=await load('surfaces');
const {buildReachability}=await load('reach');
const {vehicleMeshEntries}=await load('vehiclemesh');
const {raceEntries,loadRace}=await load('races');
const {availableRules}=await load('event-rules');
const {trialKey,planTrial}=await load('trial');
const {drivingEntries}=await load('driving');
const {openProfile}=await load('profile');
const profile=await openProfile(null);
const core=await openArchive(await openAsBlob(process.argv[2]));
const {tunes,wheels,routes}=drivingEntries(core.files);
const models=[...vehicleMeshEntries(core.files).keys()].filter(k=>tunes.has(k)&&wheels.has(k));
assert.equal(models.length,22);
const report={cities:0,events:0,orderedPoints:0,blitz:0,circuit:0,checkpointOnly:0,
  models:models.length,eventKeys:0,trialKeys:0,clockSeconds:[],lapCounts:{},
  routes:0,rawPathPoints:0,nonzeroTargetSpeeds:0};
const keys=new Set();
async function checkKey(key) {
  assert(!keys.has(key));
  assert.equal(await profile.getBest(key),null);
  keys.add(key);
}
for (const name of ['sf','london']) {
  const map=decodeCity(await core.read('city/'+name+'.psdl'));
  const city=appendRoofSurfaces(await appendInstanceSurfaces(core,name,map));
  const graph=buildReachability(city,buildSurfaces(city),1,0);
  ++report.cities;
  for(const entry of await raceEntries(core,name)){
    const event=await loadRace(core,entry);
    const race=planTrial(event,graph);
    assert.equal(race.excluded.length,0);
    assert.deepEqual(race.checkpoints,event.checkpoints);
    ++report.events;
    report.orderedPoints+=race.checkpoints.length;
    const choices=availableRules(race);
    if(entry.mode==='race'){
      ++report.checkpointOnly;
      assert.equal(choices.length,0);
    }else assert.equal(choices.length,2);
    for(const {skill,seconds,laps} of choices) {
      ++report[race.mode];
      if (race.mode==='blitz'){
        assert.equal(laps,1);
        assert.equal(seconds,entry[skill].timeLimit);
        report.clockSeconds.push(seconds);
      }else{
        assert.equal(seconds,null);
        assert.equal(laps,entry[skill].numLaps);
        report.lapCounts[laps]=(report.lapCounts[laps]??0)+1;
      }
      for(const model of models){
        await checkKey(trialKey(race,model,laps,skill));
        ++report.eventKeys;
      }
    }
    for(const model of models)for(let n=1;n<=(entry.mode==='circuit'?4:1);++n){
      await checkKey(trialKey(race,model,n));
      ++report.trialKeys;
    }
  }
  for(const path of routes.get(name)) {
    const [header,...records]=new TextDecoder().decode(await core.read(path)).trim().split(/\r?\n/);
    const col=header.split(',').indexOf('target speed');
    assert(col>=0);
    ++report.routes;
    for(const row of records) {
      const speed=Number(row.split(',')[col]);
      assert(Number.isFinite(speed));
      ++report.rawPathPoints;
      if(speed)++report.nonzeroTargetSpeeds;
    }
  }
}
report.clockSeconds={min:Math.min(...report.clockSeconds),max:Math.max(...report.clockSeconds)};
assert.deepEqual([report.events,report.orderedPoints,report.blitz,report.circuit,report.checkpointOnly],
  [64,568,40,40,24]);
assert.equal(report.eventKeys,1760);
assert.equal(report.trialKeys,2728);
assert.deepEqual([report.routes,report.rawPathPoints,report.nonzeroTargetSpeeds],[612,13887,0]);
console.log(JSON.stringify(report,null,2));
