// In-memory adapter, progression and framebuffer checks. Never write text,
// frame pixels, owner assets, saves or logs containing the card bodies.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mountCampaign} from './campaign-fixture.mjs';

const m = await mountCampaign();
function send(value) {
  const target = m.stringToNewUTF8('player'), command = m.stringToNewUTF8('credits ' + value);
  try { return m._nolf_campaign_send(target, command); }
  finally { m._free(command); m._free(target); }
}
function checkpoint() {
  const p = m._nolf_campaign_checkpoint();
  assert.ok(p);
  return m.HEAPU8.slice(p,p + m._nolf_campaign_checkpoint_size());
}
function restore(bytes) {
  const p = m._malloc(bytes.length);
  try {
    m.HEAPU8.set(bytes,p);
    return m._nolf_campaign_restore(1,0,p,bytes.length);
  } finally { m._free(p); }
}
function frame(width) {
  const p = m._nolf_campaign_render(width,width * .75);
  assert.ok(p);
  return createHash('sha256').update(m.HEAPU8.subarray(p,p + width * width * 3)).digest('hex');
}
function mutate(bytes, field, value) {
  const data = bytes.slice();
  const view = new DataView(data.buffer);
  if (field === 'mode') view.setUint8(17,value);
  else view.setFloat32(18,value,true);
  let hash = 2166136261;
  for(let i = 0; i < data.length - 4; ++i) hash = Math.imul(hash ^ data[i],16777619);
  view.setUint32(data.length - 4, hash, true);
  return data;
}
function tick(dt) { assert.equal(m._nolf_campaign_tick(dt),1); }
function active(mode, index, alpha) {
  assert.equal(m._nolf_campaign_credit_mode(),mode);
  assert.equal(m._nolf_campaign_credit_index(),index);
  assert.equal(m._nolf_campaign_credit_alpha(),alpha);
}
assert.equal(m._nolf_campaign_init(),25);
for (const [mode, expected] of [[0,0],[1,41],[2,21],[3,0]])
  assert.equal(m._nolf_campaign_credit_count(mode), expected);
assert.equal(m._nolf_campaign_start(1),1);
active(0,0,0);
tick(.25);
const old = checkpoint();
assert.equal(String.fromCharCode(...old.slice(0,5)), 'LT2CA');
assert.equal(send('INTRO'),1);
active(2,1,0);
tick(.25);
active(2,1,.5);
const snapshot = checkpoint();
assert.equal(String.fromCharCode(...snapshot.slice(0,5)), 'LT2CB');
const visible = [320,640].map(frame);
assert.equal(send('OFF'),1);
active(0,0,0);
for (const [i, width] of [320,640].entries()) assert.notEqual(frame(width),visible[i]);
assert.equal(restore(snapshot),1);
active(2,1,.5);
assert.deepEqual([320,640].map(frame),visible);
for (const [field, value] of [['mode',0],['mode',3],['start',NaN],['start',-.125],['start',1]]) {
  assert.equal(restore(mutate(snapshot,field,value)),0);
  active(2,1,.5);
}
tick(.25);
active(2,1,1);
for (let i = 0; i < 5; ++i) tick(1);
tick(.25);
active(2,1,.5);
tick(.5);
active(2,1,0);
tick(.25);
active(2,2,0);
assert.equal(send('ON'),1);
active(1,1,0);
tick(.75);
active(1,1,1);
assert.equal(restore(old),1);
active(0,0,0);
assert.equal(m._nolf_campaign_start(0),1);
let starts = 0, shown = new Set();
for(let i = 0; i < 2200 && !m._nolf_campaign_exiting(); ++i) {
  for(let j = 0, n = m._nolf_campaign_events(); j < n; ++j) {
    if(m._nolf_campaign_event_kind(j) === 10 && m._nolf_campaign_event_value(j,3) === 2) ++starts;
  }
  if (m._nolf_campaign_credit_mode() === 2 && m._nolf_campaign_credit_alpha() > 0)
    shown.add(m._nolf_campaign_credit_index());
  if (shown.size === 21 && !m._nolf_campaign_credit_mode()) break;
  tick(.125);
}
assert.equal(starts,1);
assert.equal(shown.size,21);
active(0,0,0);
console.log('21 intro and 41 end cards, both sizes, event dispatch, all opening intervals, save and restore, 5 invalid clocks rejected.');
