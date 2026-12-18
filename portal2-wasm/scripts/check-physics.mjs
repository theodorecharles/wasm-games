import assert from 'node:assert/strict';
import init from '../.work/physics/collision.mjs';
import {mapChecker,soloReport,steamApps,installation} from './inspect.mjs';
import {startView,readMap} from './world.mjs';
import {probeWorld,worldSolids} from './physics.mjs';
import {drop} from '../web/probes.mjs';

const report=soloReport();
assert(report.checked,'Wait for Steam');
const vm=await init(), check=mapChecker(), results={}, failures={};
for(const name of Object.keys(report.maps)){
  try{
    results[name]=readMap(steamApps,name,lump=>{
      const solids=worldSolids(lump(29));
      return probeWorld(vm,solids,startView(lump(0)));
    },check);
  }catch(e){failures[name]=e.message;}
}
assert.deepEqual(installation(steamApps),report.steam);
const opening=results['sp_a1_intro1.bsp'];
const motion=readMap(steamApps,'sp_a1_intro1.bsp',lump=>{
  const shape=worldSolids(lump(29))[0],pos=startView(lump(0));
  const first=drop(vm,shape,pos);
  const second=drop(vm,shape,pos);
  assert(Math.abs(first.final-second.final)<0.05,'Unstable repeated drop');
  return second;
},check);
const sum=key=>Object.values(results).reduce((acc,row)=>acc+row[key],0);
console.log(JSON.stringify({build:report.steam.build,opening,motion,
  processed:Object.keys(results).length,solids:sum('solids'),ledges:sum('ledges'),triangles:sum('triangles'),
  noStaticFloor:Object.keys(results).filter(id=>results[id].floor===null),
  failures,...process.argv.includes('--all')?{results}:{},
  scope:'World solids, vertical probe and a test sphere. No player controller.'},null,2));
assert(opening && opening.floor !== null,'Missing opening floor');
if(report.steam.build==='27196539') {
  assert.equal(opening.solids,4);
  assert(Math.abs(opening.floor-28)<0.01);
}
if (Object.keys(failures).length) process.exitCode=1;
