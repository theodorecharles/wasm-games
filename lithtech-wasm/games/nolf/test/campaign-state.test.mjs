// Isolate cross-version state, named SoundFX, score selection, metadata and
// actor timing at the WASM boundary. No device, game main, or persisted bytes.
import assert from 'node:assert/strict';
import {mountCampaign, traffic} from './campaign-fixture.mjs';

const m = await mountCampaign();
const str = p => p ? m.UTF8ToString(p) : '';
function token(value, action) {
  const pointer = m.stringToNewUTF8(value);
  try { return action(pointer); }
  finally { m._free(pointer); }
}
function send(target, message) {
  return token(target, name => token(message, command => m._nolf_campaign_send(name, command)));
}
function checkpoint(module = m) {
  const ptr = module._nolf_campaign_checkpoint();
  assert.ok(ptr);
  return module.HEAPU8.slice(ptr, ptr + module._nolf_campaign_checkpoint_size());
}
function restore(bytes, id = 1) {
  const ptr = m._malloc(bytes.length);
  try {
    m.HEAPU8.set(bytes, ptr);
    return m._nolf_campaign_restore(id, 0, ptr, bytes.length);
  } finally { m._free(ptr); }
}
function batch(count = m._nolf_campaign_events()) {
  return Array.from({length:count}, (_, index) => ({
    index, kind:m._nolf_campaign_event_kind(index),
    target:str(m._nolf_campaign_event_target(index)),
    owner:str(m._nolf_campaign_event_owner(index)),
    payload:str(m._nolf_campaign_event_payload(index))
  }));
}
function activeCues() {
  const cues = batch(m._nolf_campaign_pending_sounds());
  assert.ok(cues.length <= 6);
  for (const {index, kind, target, owner} of cues) {
    assert.ok(kind === 16 && target && owner);
    const value = column => m._nolf_campaign_event_value(index, column);
    assert.ok(value(3)>0 && value(4)>=0 && value(5)>=0 && value(5)<=100 && value(6)>0);
    assert.ok(value(7)===0 || value(7)===1);
    const channel = m._nolf_campaign_audio_open(index);
    assert.ok(channel);
    assert.equal(m._nolf_campaign_audio_read(channel, 64), 64);
    assert.equal(m._nolf_campaign_audio_rewind(channel), 1);
    m._nolf_campaign_audio_close(channel);
  }
  return cues;
}
assert.equal(m._nolf_campaign_init(), 25);
assert.equal(m._nolf_campaign_start(17), 1);
assert.equal(m._nolf_campaign_is_transition(), 1);
assert.deepEqual([m._nolf_campaign_title(),m._nolf_campaign_description(),m._nolf_campaign_briefing()],
  [2519,2619,2719]);
for (const id of [2519,2619,2719]) assert.ok(str(m._nolf_campaign_text(id)));
assert.equal(m._nolf_campaign_start(0), 1);
batch();
assert.equal(send('CREDITMUSIC','on'), 1);
const credits = batch().find(e => e.owner.toUpperCase() === 'CREDITMUSIC' && e.kind === 1);
assert.ok(credits && credits.payload.toUpperCase() === 'SND/MUSIC/CREDITS.WAV');
const voice = m._nolf_campaign_audio_open(credits.index);
assert.ok(voice && m._nolf_campaign_audio_read(voice, 128) === 128);
m._nolf_campaign_audio_close(voice);
token(credits.target, target => m._nolf_campaign_sound_finished(target));
assert.equal(send('CREDITMUSIC','toggle'), 1);
assert.ok(batch().some(e => e.kind === 1 && e.target === credits.target));
assert.equal(send('CREDITMUSIC','off'), 1);
assert.ok(batch().some(e => e.kind === 17 && e.target === credits.target));

assert.equal(m._nolf_campaign_start(1), 1);
batch();
const cues = activeCues();
assert.ok(cues.length);
assert.equal(send(cues[0].owner,'off'), 1);
assert.ok(batch().some(e => e.target === cues[0].target && e.kind === 17));
assert.equal(activeCues().length, cues.length - 1);
assert.equal(m._nolf_campaign_music_locked(), 1);
assert.equal(m._nolf_campaign_music_intensity(), 2);
const original = str(m._nolf_campaign_music_segment());
assert.equal(original,'MUSIC/AMBUSH/SILENCE2SUB.SGT');
const generation = m._nolf_campaign_music_generation();
assert.equal(m._nolf_campaign_music_ended(generation-1),0);
assert.equal(m._nolf_campaign_music_open(generation-1),0);
const score = m._nolf_campaign_music_open(generation);
assert.ok(score);
assert.equal(m._nolf_campaign_music_open(generation),0);
assert.equal(m._nolf_campaign_music_skipped(),0);
assert.equal(m._nolf_campaign_audio_channels(score),2);
assert.equal(m._nolf_campaign_audio_rate(score),22050);
assert.equal(m._nolf_campaign_audio_read(score,4097),-1);
const firstScoreBlock = () => {
  assert.equal(m._nolf_campaign_audio_read(score,4096),4096);
  const base = m._nolf_campaign_audio_pcm();
  return m.HEAPU8.slice(base,base + 16384);
};
const firstBlock = firstScoreBlock();
assert.ok(firstBlock.some(n => n !== 0));
assert.equal(m._nolf_campaign_audio_rewind(score),1);
assert.deepEqual(firstScoreBlock(),firstBlock);
let frames = 4096, count;
while ((count = m._nolf_campaign_audio_read(score,4096)) > 0) {
  frames += count;
  assert.ok(frames < 22050 * 120);
}
assert.equal(count,0);
assert.ok(Math.abs(frames - m._nolf_campaign_music_duration(generation)*22050) <= 1);
m._nolf_campaign_audio_close(score);
assert.equal(m._nolf_campaign_audio_read(score,128),-1);
assert.equal(m._nolf_campaign_music_ended(generation),1);
assert.equal(m._nolf_campaign_music_ended(generation),0);
assert.equal(str(m._nolf_campaign_music_segment()), 'MUSIC/AMBUSH/SUBAMBIENT.SGT');
console.log('Verified '+frames+' rendered stereo score frames, exact duration, rewind and transition.');
assert.equal(send('player','unlockmusic'), 1);
assert.equal(send('player','music i 1'), 1);
assert.equal(m._nolf_campaign_music_intensity(), 2);
assert.equal(send('player','lockmood'), 1);
assert.equal(send('player','music i 1'), 1);
assert.equal(m._nolf_campaign_music_intensity(), 1);
assert.notEqual(str(m._nolf_campaign_music_segment()), original);
const actor = () => token('by1', ptr => str(m._nolf_campaign_actor_animation(ptr)));
assert.equal(send('by1','animate anim=StDo next=idle'), 1);
assert.equal(actor(), 'StDo');
assert.equal(m._nolf_campaign_tick(.375), 1);
const saved = checkpoint();
assert.equal(m._nolf_campaign_tick(.375), 1);
assert.equal(actor(), 'StDo');
assert.equal(m._nolf_campaign_tick(.01), 1);
assert.equal(actor(), '');
assert.equal(restore(saved), 1);
assert.deepEqual(checkpoint(),saved);
assert.equal(actor(), 'StDo');
assert.equal(m._nolf_campaign_music_intensity(), 1);
assert.equal(activeCues().length, cues.length - 1);
assert.equal(m._nolf_campaign_tick(.375), 1);
assert.equal(actor(), 'StDo');
assert.equal(m._nolf_campaign_tick(.01), 1);
assert.equal(actor(), '');
if (process.argv[3]) {
  const old = await mountCampaign(process.argv[3]);
  assert.equal(old._nolf_campaign_init(),25);
  assert.equal(old._nolf_campaign_start(1),1);
  for (let i=0;i<70;i++) assert.equal(old._nolf_campaign_tick(.1),1);
  assert.equal(restore(checkpoint(old)),1);
  assert.equal(m._nolf_campaign_pending_dialogue(),1);
  assert.equal(m._nolf_campaign_yaw(),old._nolf_campaign_yaw());
  assert.equal(m._nolf_campaign_pitch(),old._nolf_campaign_pitch());
  assert.equal(m._nolf_campaign_camera_active(),old._nolf_campaign_camera_active());
  const migrated = checkpoint();
  assert.equal(restore(migrated),1);
  assert.deepEqual(checkpoint(),migrated);
  console.log('Previous preview camera and pending dialogue migrated and saved again.');
}
assert.equal(m._nolf_campaign_start(1),1);
assert.equal(send('cinema2','on'),1);
assert.equal(m._nolf_campaign_tick(.5),1);
function promptLine() {
  const line=batch(m._nolf_campaign_pending_dialogue()).find(e=>e.owner.toLowerCase()==='cinema2');
  assert.ok(line);
  return {...line, slot:m._nolf_campaign_event_slot(line.index),
    choices:str(m._nolf_campaign_event_choices(line.index)),voiced:m._nolf_campaign_event_value(line.index,13)};
}
const line=promptLine();
assert.ok(line.choices && !line.voiced);
const ended=slot=>token(line.owner,p=>m._nolf_campaign_dialogue_audio_ended(p,slot));
assert.equal(ended(line.slot+1),0);
assert.equal(ended(line.slot),1);
assert.equal(ended(line.slot),0);
const waiting=checkpoint();
assert.equal(restore(waiting),1);
assert.deepEqual(checkpoint(),waiting);
assert.deepEqual(promptLine(),{...line,voiced:1});
assert.equal(token(line.owner,p=>m._nolf_campaign_dialogue_finished(p,1,0)),1);
const reply=promptLine();
assert.equal(reply.voiced,0);
assert.equal(reply.payload,'10155');
assert.equal(ended(line.slot),0);
console.log('Voiced decision restored without replay, answered and advanced once.');
assert.equal(m._nolf_campaign_event_value(reply.index,14),0);
assert.equal(m._nolf_campaign_start(4),1);
assert.equal(str(m._nolf_campaign_world()),'WORLDS/M03S01');
assert.equal(send('cinema1','on'),1);
let question;
for (let tick=0; tick<80 && !question; ++tick) {
  assert.equal(m._nolf_campaign_tick(.125),1);
  question=batch(m._nolf_campaign_pending_dialogue()).find(e=>e.payload==='9000');
}
assert.ok(question);
assert.equal(m._nolf_campaign_event_value(question.index,14),1);
const slot=m._nolf_campaign_event_slot(question.index);
assert.equal(token(question.owner,p=>m._nolf_campaign_dialogue_audio_ended(p,slot)),1);
const silentSave=checkpoint();
assert.equal(restore(silentSave,4),1);
const silent=batch(m._nolf_campaign_pending_dialogue()).find(e=>e.payload==='9000');
assert.ok(silent);
assert.equal(m._nolf_campaign_event_value(silent.index,13),1);
assert.equal(token(question.owner,p=>m._nolf_campaign_dialogue_finished(p,1,0)),1);
const spoken=batch(m._nolf_campaign_pending_dialogue()).find(e=>e.payload==='10670');
assert.ok(spoken);
assert.equal(m._nolf_campaign_event_value(spoken.index,14),0);
const spokenVoice=m._nolf_campaign_audio_open(spoken.index);
assert.ok(spokenVoice && m._nolf_campaign_audio_read(spokenVoice,128)===128);
m._nolf_campaign_audio_close(spokenVoice);
console.log('Text-only choice, saved waiting state and selected spoken response passed.');
console.log('Metadata, credit cue, named stop and restart, ambient loop, music lock, timed NEXT and reload passed.');
console.log('Read '+traffic+' bytes without writing media.');
