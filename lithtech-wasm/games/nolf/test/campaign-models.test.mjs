// Real DAT, ABC, animation and DTX data through the private WASM boundary.
// Retain frame digests only. Never write owner data or open a display.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mountCampaign,traffic} from './campaign-fixture.mjs';

const m = await mountCampaign();
function send(command, target='by0') {
  const actor = m.stringToNewUTF8(target), msg = m.stringToNewUTF8(command);
  try { return m._nolf_campaign_send(actor,msg); }
  finally { m._free(msg); m._free(actor); }
}
function shot() {
  const p = m._nolf_campaign_render(320,240);
  assert.ok(p && p+320*240*4<=m.HEAPU8.byteLength);
  return {
    hash:createHash('sha256').update(m.HEAPU8.subarray(p,p+320*240*4)).digest('hex'),
    animated:m._nolf_campaign_animated_count(),
    triangles:m._nolf_campaign_actor_triangles(),
    models:m._nolf_campaign_model_count()
  };
}
function checkpoint() {
  const p=m._nolf_campaign_checkpoint();
  assert.ok(p);
  return m.HEAPU8.slice(p,p+m._nolf_campaign_checkpoint_size());
}
function restore(data) {
  const p=m._malloc(data.length);
  try { m.HEAPU8.set(data,p); return m._nolf_campaign_restore(1,0,p,data.length); }
  finally { m._free(p); }
}
assert.equal(m._nolf_campaign_init(),25);
assert.equal(m._nolf_campaign_actor_count(),0);
assert.equal(m._nolf_campaign_start(1),1);
const actors=m._nolf_campaign_actor_count();
assert.ok(actors>0 && m._nolf_campaign_sky_count()>0);
assert.equal(m._nolf_campaign_render(640,1),0);
assert.equal(m._nolf_campaign_model_count(),0);
const first=shot();
assert.ok(first.triangles>0 && first.models>0);
assert.equal(send('animate anim=StDo next=idle'),1);
assert.equal(m._nolf_campaign_tick(.375),1);
const pose=shot(), saved=checkpoint();
assert.ok(pose.animated>0);
assert.deepEqual(shot(),pose);
assert.equal(send('visible 0'),1);
const hidden=shot();
assert.ok(hidden.triangles<pose.triangles);
assert.equal(send('visible true'),1);
assert.deepEqual(shot(),pose);
assert.equal(m._nolf_campaign_tick(.5),1);
assert.ok(shot().animated<pose.animated);
assert.equal(restore(saved),1);
assert.equal(m._nolf_campaign_model_count(),0);
assert.deepEqual(shot(),pose);
assert.deepEqual(checkpoint(),saved);
// Authored M01S01 document #724 has an unambiguous name and no command
// side effects. Validate display metadata and both sides of the save.
function popupIds() {
  const seen=[];
  const count=m._nolf_campaign_events();
  for (let i=0;i<count;++i) {
    const kind=m._nolf_campaign_event_kind(i);
    if (kind===11) seen.push(m._nolf_campaign_event_value(i,3));
    if (kind===12) assert.equal(m._nolf_campaign_audio_open(i),0);
  }
  return seen;
}
assert.deepEqual(popupIds(),[]);
assert.equal(send('activate','Intelligence2'),1);
assert.deepEqual(popupIds(),[20006]);
assert.ok(m.UTF8ToString(m._nolf_campaign_text(20006)).trim().length>0);
const collected=checkpoint();
assert.notDeepEqual(collected,saved);
assert.equal(restore(collected),1);
assert.equal(send('activate','Intelligence2'),0);
assert.deepEqual(popupIds(),[]);
assert.equal(restore(saved),1);
assert.equal(send('activate','Intelligence2'),1);
assert.deepEqual(popupIds(),[20006]);
assert.equal(m._nolf_campaign_init(),25);
assert.equal(m._nolf_campaign_model_count(),0);
assert.equal(m._nolf_campaign_actor_count(),0);
assert.equal(m._nolf_campaign_render(320,240),0);
console.log('Owner model draw, animation timing, visibility, frame equality after restore and release passed.');
console.log({actors, models:first.models, triangles:first.triangles, hidden:hidden.triangles, traffic});
