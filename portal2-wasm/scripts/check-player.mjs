// Human play and the automated drivers use the same saves, but a manual
// checkpoint has no scripted target. Report it separately from the drivers.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {readCheckpoint} from './chamber-input.mjs';
import {verifyPit} from './crossing-check.mjs';
import {soundContributions,elevatorTrips} from './voice-check.mjs';
import {steamApps} from './inspect.mjs';

const json=file=>JSON.parse(readFileSync(file,'utf8'));
const script=readFileSync(join(steamApps,'common/Portal 2/update/scripts/vscripts/transitions/sp_transition_list.nut'),'utf8');
const source=script.match(/MapPlayOrder\s*<-\s*\[([^\]]+)\]/)?.[1];
const order=[...source.matchAll(/^\s*"(sp_[a-z0-9_]+)"/gm)].map(m=>m[1]);
assert.equal(order.length,62);
const [start,...runs]=json(new URL('../test/player-route.json',import.meta.url));
assert.equal(start,json(new URL('../test/solo-route.json',import.meta.url)).at(-1));
let prev=readCheckpoint(start,'solo').host,session;
const {diagnostic}=json(new URL('../test/carry-route.json',import.meta.url));
const rows=[];
for(const id of [...runs,...process.argv.slice(2)]) {
  const {host,name}=readCheckpoint(id,'solo');
  assert.equal(name,'player-save');
  assert.equal(host.previousHash,prev.checkpoint.hash,id+' broken save sequence');
  const dir=join('.work/receipts',id);
  const log=json(join(dir,'play.json'));
  const same=session===log.session;
  const after=same?prev.elapsed:-1;
  const views=json(join(dir,'views.json')).filter(v=>v.elapsed>after);
  assert(views.length,id+' no gameplay');
  assert.equal(log.resolution,'1920x1080');
  assert(log.audio.frames>0 && log.audio.peak>0);
  assert.match(log.runtime,/^solo-\d{13}$/);
  assert.match(log.session,/^manual-solo-\d{13}$/);
  const events=log.sounds.filter(e=>e.tick>after).map(e=>({...e,t:e.tick/60}));
  const maps=[prev.map];
  let prior,frames=0,ms=0;
  for(const view of views) {
    assert(view.pose.length===6 && view.pose.every(Number.isFinite));
    if(view.map!==maps.at(-1)) maps.push(view.map);
    if(prior) {
      assert(view.elapsed>prior.elapsed && view.frames>=prior.frames && view.ms>=prior.ms);
      // Long pauses and map loads don't count as active rendering.
      if(view.map===prior.map && view.ms-prior.ms<500) {
        ms+=view.ms-prior.ms;
        frames+=view.frames-prior.frames;
      }
    }
    prior=view;
  }
  assert.deepEqual(maps,order.slice(order.indexOf(prev.map),order.indexOf(host.map)+1),id+' unexpected map sequence');
  const effects=soundContributions(events);
  if(prev.map==='sp_a1_intro6' && maps.includes('sp_a1_intro7')) {
    assert(views.some(v=>v.elapsed<120 && v.pose.slice(0,3).every((n,i)=>Math.abs(n-prev.savedView[i])<2)),'Initial position');
    verifyPit('player-angle-exit',views,events);
    assert(effects.button.peak>0 && effects.departure.peak>0 && effects.footsteps.peak>0);
  }
  const driver=id===diagnostic?'instrumented':log.automated?'replay':'player';
  rows.push({id,driver,maps:maps.join(' → '),activeFps:ms?Math.round(frames*10000/ms)/10:null,
    steps:effects.footsteps.channels,buttons:effects.button.channels,save:host.checkpoint.size});
  session=log.session;
  prev=host;
}
console.table(rows);
console.log('Verified player saves through',prev.map,'at tick',prev.elapsed);
