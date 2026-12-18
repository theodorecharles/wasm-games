// Compare the same player save, stationary interval, turn and walk on
// two builds. The later, instrumented airlock save is a recovery point.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {readCheckpoint} from './chamber-input.mjs';
import {heldBody} from './held-body.mjs';

const distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
const run=id=>{
  const {host,bytes}=readCheckpoint(id,'solo');
  assert.equal(host.map,'sp_a1_intro7');
  const play=JSON.parse(readFileSync('.work/receipts/'+id+'/play.json'));
  assert.equal(play.resolution,'1920x1080');
  return {host,play,body:heldBody(bytes)};
};
const {stuck,before,after}=JSON.parse(readFileSync(new URL('../test/carry-route.json',import.meta.url)));
const initial=run(stuck),old=run(before),fixed=run(after);
assert.equal(initial.play.runtime,old.play.runtime);
assert.notEqual(old.play.runtime,fixed.play.runtime);
assert(initial.body.asleep && initial.body.error>20);
for(const {host,play,body} of [old,fixed]) {
  assert.equal(host.previousHash,initial.host.checkpoint.hash);
  assert.equal(play.automated,true);
  assert.equal(body.attached,initial.body.attached);
  assert(host.elapsed>=480 && distance(host.savedView,initial.host.savedView)>30);
}
assert(distance(old.body.target,fixed.body.target)<1);
assert(distance(old.host.savedView,fixed.host.savedView)<1);
assert(old.body.asleep && old.body.error>80);
assert.deepEqual(old.body.origin,initial.body.origin);
assert(!fixed.body.asleep && fixed.body.error<1);
console.log('Carry replay verified. Position error',old.body.error.toFixed(2),'→',fixed.body.error.toFixed(2));
