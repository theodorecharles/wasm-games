// Offline replay of local evidence. Never opens a browser or modifies a
// checkpoint. A chain can span multiple builds and does not certify a release.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {checkExitView} from './visual-check.mjs';
import {verifyPit} from './crossing-check.mjs';
import {frameStats} from './live-check.mjs';
import {cases} from './campaign-cases.mjs';
import {readCheckpoint} from './chamber-input.mjs';
import {elevatorTrips,soundContributions} from './voice-check.mjs';

const json=file=>JSON.parse(readFileSync(file,'utf8'));
const [start,...runs]=json(new URL('../test/solo-route.json',import.meta.url));
assert(runs.length>0);
let previous=readCheckpoint(start,'solo');
assert.equal(previous.name,'factories-chamber');
const rows=[];
function verifyStep(previous,receipt) {
  const current=readCheckpoint(receipt,'solo');
  const {name,host}=current;
  const plan=cases[name];
  assert.equal(plan.from,previous.name,receipt);
  assert.equal(host.previousHash,previous.host.checkpoint.hash,receipt);
  const path=join('.work/receipts',receipt);
  const log=json(join(path,'live.json'));
  const views=json(join(path,'views.json'));
  if(log.name!=null) assert.equal(log.name,name);
  if(log.checkpoint!=null) assert.equal(log.checkpoint,host.previousHash);
  assert(log.success && log.restored && log.saved!==false && !log.failure && !log.error,receipt);
  assert.deepEqual(log.errors,[]);
  assert.deepEqual(log.maps.map(entry=>entry.map),plan.maps);
  assert.deepEqual(views.filter((v,i)=>!i || v.map!==views[i-1].map).map(v=>v.map),plan.maps);
  assert(views.some(v=>v.elapsed<120 && v.pose.length===6 &&
    v.pose.every((value,i)=>Math.abs(value-previous.host.savedView[i])<2)),receipt+' restore');
  assert(views.some(v=>v.elapsed===host.elapsed && v.map===host.map &&
    v.pose.length===6 && v.pose.every((value,i)=>value===host.savedView[i])),receipt+' save');
  assert(!log.sounds.some(e=>e.sound.startsWith('start ') && e.sound.includes('/portal_invalid_surface_')),receipt+' portal placement');
  verifyPit(name,views,log.sounds);
  if(['campaign-fling','campaign-return'].includes(name)) assert(log.portal,receipt+' missing portal frames');
  if(log.portal) {
    const samples=json(join(path,'motion.json'));
    for(const {view} of samples.filter(s=>s.section==='flight')) {
      assert.deepEqual(view,views.find(v=>v.elapsed===view.elapsed),receipt+' sample pose');
    }
    const portal=checkExitView(path,samples);
    assert(portal.visible,receipt+' exit view');
    assert.deepEqual(portal,log.portal,receipt+' portal stills');
  }
  const effects=soundContributions(log.sounds);
  if(plan.switches) assert(effects.pedestal.channels>=plan.switches,receipt+' switches');
  if(plan.button!==false && (plan.endOnSave || plan.switches || plan.cube)) assert(effects.button.peak>0,receipt+' floor button');
  const steps=effects.footsteps.channels;
  assert(steps>0,receipt+' footsteps');
  const lifts=elevatorTrips(log.sounds).length;
  assert.equal(lifts,plan.maps.length-1,receipt+' elevator sound');
  assert.equal(log.resolution,'1920x1080');
  if(log.initialHeight!=null) assert.equal(log.initialHeight,1080);
  const first=views[0],last=views.at(-1);
  assert(last.frames>first.frames && last.ms>first.ms);
  assert.equal(log.fps,Math.round((last.frames-first.frames)*10000/(last.ms-first.ms))/10);
  if(log.segments) assert.deepEqual(log.segments,frameStats(views));
  rows.push({name,build:log.runtime??'unrecorded',resolution:log.resolution,
    fps:log.fps,lifts,steps,save:host.checkpoint.size,arrival:plan.maps.at(-1)});
  return current;
}
const chain=new Map([[start,previous]]);
for(const receipt of runs) {
  previous=verifyStep(previous,receipt);
  chain.set(receipt,previous);
}
console.table(rows);
console.log('Validated',runs.length,'linked Full HD runs from the vault save. Local progress only.');
// Also replay the uninterrupted route. Restoring at the pit bypasses the
// level change and would miss failures specific to the previous elevator.
rows.length=0;
for(const [from,to] of json(new URL('../test/solo-branches.json',import.meta.url))) {
  assert(chain.has(from),'Missing elevator predecessor');
  verifyStep(chain.get(from),to);
}
console.table(rows);
console.log('Verified the elevator and both shaft crossings in one run.');
