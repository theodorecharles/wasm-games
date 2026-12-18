// Offline component integration. A deterministic host stands in for RAF,
// keyboard, persistence and audio. No browser, game main or saved media.
import assert from 'node:assert/strict';
import {createPreview} from '../preview/client.mjs';
import {mountCampaign, traffic} from './campaign-fixture.mjs';

const m = await mountCampaign();
m.FS.mkdirTree('/save/nolf-wasm');
const host = new EventTarget();
const canvas = new EventTarget();
const doc = canvas.ownerDocument = new EventTarget();
canvas.focus = () => { doc.activeElement = canvas; };
let screen, presentations = 0, labels = [], skeletalFrames = 0, actorFrames = 0;
const noop = () => {};
const surface = {
  canvas, save:noop, restore:noop, setTransform:noop, fillRect:noop,
  fillText(label) { labels.push(label); },
  measureText(text) { return {width:text.length * 10}; },
  createImageData(width, height) { return {width, height, data:new Uint8ClampedArray(width * height * 4)}; },
  putImageData(frame) {
    screen = frame;
    labels = [];
    presentations++;
    if (m._nolf_campaign_actor_triangles()) actorFrames++;
    if (m._nolf_campaign_animated_count()) skeletalFrames++;
  }
};
canvas.getContext = type => type === '2d' && surface;

// Count nonsilent samples, but discard the PCM as soon as it is scheduled.
let audio, decoded = 0, nonzero = 0;
host.AudioContext = class {
  destination = {};
  currentTime = 0;
  pending = new Set();
  constructor() { audio = this; }
  createGain() { return {gain:{}, connect:noop, disconnect:noop}; }
  async suspend() { this.playing = false; }
  async resume() { this.playing = true; }
  async close() { this.playing = false; this.closed = true; }
  createBuffer(channels, frames, rate) {
    const data = Array.from({length:channels}, () => new Float32Array(frames));
    return {frames, rate, data, getChannelData:i => data[i]};
  }
  createBufferSource() {
    const pending = this.pending;
    return {
      connect:noop, disconnect:noop,
      start(time) {
        const {frames, rate, data} = this.buffer;
        this.buffer = null;
        decoded += frames;
        if (data.some(channel => channel.some(f => Math.abs(f) > .001))) nonzero++;
        this.end = time + frames / rate;
        pending.add(this);
      },
      stop() { pending.delete(this); }
    };
  }
  tick(dt) {
    if (!this.playing) return;
    this.currentTime += dt;
    for (const block of [...this.pending]) {
      if (block.end > this.currentTime + 1e-9 || !this.pending.delete(block)) continue;
      block.onended?.();
    }
  }
};
let callback, serial = 0, clock = 0;
host.requestAnimationFrame = cb => {
  assert.equal(callback, undefined);
  callback = cb;
  return ++serial;
};
host.cancelAnimationFrame = id => { assert.equal(id, serial); callback = undefined; };
const states = [], log = [];
const ctx = {
  elements:{canvas}, preferences:{values:() => ({qualityProfile:'full', targetFps:30})},
  log:s => log.push(s), showRuntime:s => states.push(s), setEngineState:s => states.push(s)
};
let writes = 0, modified = 0, failWrite = false, retry;
const persistence = {
  root:'/save/nolf-wasm',
  markDirty() { modified++; return true; },
  async save() { writes++; return !failWrite; }
};
const notice = {error(_, action) { retry = action; }, clear() { retry = null; }};
let client = createPreview({module:m, ctx, host, persistence, notice});
const flush = () => new Promise(resolve => setImmediate(resolve));
async function frame(dt = .1) {
  await Promise.resolve();
  audio?.tick(dt);
  await Promise.resolve();
  const cb = callback;
  callback = undefined;
  cb(clock += dt * 1000);
  assert.notEqual(client.state(), 'crashed', JSON.stringify(log.slice(-3)));
}
function key(code) {
  for (const type of ['keydown','keyup']) {
    host.dispatchEvent(Object.assign(new Event(type, {cancelable:true}), {code}));
  }
}
function inspect(width) {
  assert.equal(screen.width, width);
  assert.equal(screen.height, width * .75);
  const colors = new Set();
  let hash = 0;
  for (const color of new Uint32Array(screen.data.buffer)) {
    colors.add(color);
    hash = Math.imul(hash ^ color, 16777619);
  }
  assert.ok(colors.size > 64, 'No detailed scene pixels in presentation');
  return hash;
}
function send(target, payload) {
  const name = m.stringToNewUTF8(target), command = m.stringToNewUTF8(payload);
  try { assert.equal(m._nolf_campaign_send(name, command), 1); }
  finally { m._free(command); m._free(name); }
}
client.start();
assert.equal(client.state(), 'menu');
assert.equal(doc.activeElement, canvas);
assert.ok(labels.includes('Development preview'));
inspect(640);
assert.equal(m._nolf_campaign_menu(1000,500), 0);
assert.equal(m._nolf_campaign_render(640,480), 0);
client.preferencesChanged({qualityProfile:'fast', targetFps:60});
await frame();
const menu = inspect(320);
// X=380 lies outside the physical width in fast mode. The framework maps
// events into a fixed 640 x 480 grid. A drag outside must cancel activation.
const detail = {inside:true, x:380, y:146, button:0, captured:false};
client.pointerButton({...detail, pressed:true});
client.pointerButton({...detail, inside:false, pressed:false});
assert.equal(client.state(), 'menu');
client.pointerButton({...detail, pressed:true});
host.dispatchEvent(new Event('pointercancel'));
client.pointerButton({...detail, pressed:false});
assert.equal(client.state(), 'menu');
client.pointerButton({...detail, pressed:true});
client.pointerButton({...detail, pressed:false});
assert.equal(client.state(), 'gameplay');
assert.ok(client.captureIntent());
await frame();
assert.equal(m.UTF8ToString(m._nolf_campaign_world()), 'WORLDS/M01S01');
assert.equal(m._nolf_campaign_title(), 2501);
assert.equal(m._nolf_campaign_briefing(), 2701);
assert.equal(m._nolf_campaign_description(), 2601);
assert.equal(m._nolf_campaign_is_transition(), 0);
assert.equal(m._nolf_campaign_music_locked(), 1);
assert.equal(m._nolf_campaign_music_intensity(), 2);
assert.match(m.UTF8ToString(m._nolf_campaign_music_segment()), /^MUSIC\/AMBUSH\/.*\.SGT$/);
assert.ok(Number.isFinite(m._nolf_campaign_roll()));
assert.equal(m._nolf_campaign_camera_active(), 1);
assert.equal(m._nolf_campaign_render(123,200), 0);
const initial = inspect(320);
assert.notEqual(initial, menu);
const textures = m._nolf_campaign_texture_count();
assert.ok(textures >= 145);
assert.ok(m._nolf_campaign_actor_count() > 0);
assert.ok(m._nolf_campaign_sky_count() > 0);
client.preferencesChanged({qualityProfile:'full', targetFps:30});
await frame();
inspect(640);
const count = presentations;
await frame(.01);
assert.equal(presentations, count);
client.preferencesChanged({qualityProfile:'fast', targetFps:60});
for (let i = 0; i < 110 && (!nonzero || i < 65); i++) await frame();
assert.notEqual(inspect(320), initial);
assert.ok(nonzero, 'No non-silent native audio scheduled');
assert.ok(audio.pending.size && audio.pending.size <= 48);
key('Escape');
assert.equal(client.state(), 'paused');
assert.ok(!client.captureIntent());
await frame();
const paused = inspect(320);
const clockBefore = audio.currentTime;
const look = [m._nolf_campaign_yaw(), m._nolf_campaign_pitch()];
key('ArrowUp');
key('ArrowUp');
key('Enter');
await frame();
assert.equal(client.state(), 'paused');
assert.ok(labels.includes('Briefing'));
assert.ok(labels.some(label => /^Page 1 \/ /.test(label)));
key('ArrowRight');
await frame();
assert.ok(labels.some(label => /^Page [12] \/ /.test(label)));
const exitBriefing = {...detail, x:64, y:446};
client.pointerButton({...exitBriefing, pressed:true});
client.pointerButton({...exitBriefing, pressed:false});
await frame();
assert.ok(labels.includes('Paused'));
assert.equal(audio.currentTime, clockBefore);
key('F6');
await flush();
assert.equal(writes, 1);
assert.equal(modified, 1);
const saveDir = () => m.FS.readdir(persistence.root).filter(entry => entry.endsWith('.bin'));
assert.equal(saveDir().length, 1);
key('Escape');
for (let i = 0; i < 30; i++) await frame();
failWrite = true;
key('F6');
await flush();
assert.equal(writes, 2);
assert.equal(saveDir().length, 1, 'Failed write must not replace the last durable slot.');
assert.equal(typeof retry, 'function');
failWrite = false;
assert.equal(await retry(), true);
assert.equal(writes, 3);
assert.equal(saveDir().length, 2);
assert.equal(retry, null);
// Damage the new slot in scratch MEMFS only. A new client must accept
// the previous committed camera, including the active speech line.
const bad = persistence.root + '/campaign-preview-v1-1.bin';
const corrupt = m.FS.readFile(bad);
corrupt[30] ^= 1;
m.FS.writeFile(bad, corrupt);
client.dispose();
assert.equal(callback, undefined);
assert.ok(audio.closed && !audio.pending.size);
client = createPreview({module:m, ctx, host, persistence, notice});
client.start();
client.preferencesChanged({qualityProfile:'fast', targetFps:60});
key('F9');
assert.equal(client.state(), 'gameplay');
assert.deepEqual([m._nolf_campaign_yaw(), m._nolf_campaign_pitch()], look);
await frame();
assert.equal(inspect(320), paused);
assert.ok(audio.pending.size > 0);
client.captureLost();
assert.equal(client.state(), 'paused');
key('Enter');
assert.equal(client.state(), 'gameplay');
// Run only the isolated module's authored opening callbacks. Real native
// stream completion must release the camera and unlock the first objective.
let decisions = 0, accepted = false;
for (let i = 0; i < 4000 && !m._nolf_campaign_has_objective(5010, 0); i++) {
  await frame();
  if (client.state() === 'menu') {
    assert.ok(!client.captureIntent());
    if (!accepted) {
      assert.ok(labels.includes('Confirm'));
      let voiced = false;
      for(let wait=0;wait<300&&!voiced;wait++){
        await frame();
        const count=m._nolf_campaign_pending_dialogue();
        for(let j=0;j<count;j++) {
          if(m._nolf_campaign_event_value(j,13))voiced=true;
        }
      }
      assert.ok(voiced,'Unanswered dialogue must stop speaking once playback ends');
      assert.equal(client.state(),'menu');
      key('ArrowDown');
      key('ArrowUp');
      key('Enter');
      accepted = true;
      decisions++;
    }
  } else accepted = false;
  assert.ok(audio.pending.size <= 48);
}
assert.equal(decisions, 1, JSON.stringify(log.slice(-4)));
assert.equal(m._nolf_campaign_has_objective(5010, 0), 1);
assert.equal(client.state(), 'gameplay');
assert.equal(client.captureIntent(), true);
assert.equal(m._nolf_campaign_camera_active(), 0);
assert.ok(decoded > 1000000);
const eye = () => [0, 1, 2].map(i => m._nolf_campaign_eye(i));
const start = eye();
key('KeyW');
await frame();
assert.notDeepEqual(eye(), start);
doc.pointerLockElement = canvas;
const yaw = m._nolf_campaign_yaw();
canvas.dispatchEvent(Object.assign(new Event('mousemove'), {movementX:24, movementY:-2}));
await frame();
assert.notEqual(m._nolf_campaign_yaw(), yaw);
doc.pointerLockElement = null;
host.dispatchEvent(new Event('blur'));
assert.equal(client.state(), 'paused');
host.dispatchEvent(new Event('focus'));
client.controllerFrame({gamepad:{axes:[.7,0], buttons:[]}});
await frame();
assert.ok(labels.includes('D-pad'));
client.controllerChanged({selection:'disabled'});
key('Enter');
await frame();
for (let i = 0; i < 3; i++) {
  send('casualties', 'trigger');
  await frame();
}
for (let i = 0; i < 24; i++) await frame();
assert.equal(client.state(), 'debrief');
assert.ok(labels.includes('Mission failed'));
key('F9');
assert.equal(client.state(), 'gameplay');
await frame();
assert.equal(inspect(320), paused);
assert.equal(m._nolf_campaign_can_skip(), 1);
assert.ok(labels.includes('Skip scene'));
key('KeyE');
await frame();
// The first camera starts a protected follow-up carrying a decision.
// An extra activation cannot skip that follow-up.
assert.equal(m._nolf_campaign_camera_active(), 1);
assert.equal(m._nolf_campaign_can_skip(), 0);
assert.ok(!labels.includes('Skip scene'));
assert.equal(m._nolf_campaign_activate(0,0,1), 0);
assert.equal(m._nolf_campaign_camera_active(), 1);
doc.hidden = true;
doc.dispatchEvent(new Event('visibilitychange'));
assert.equal(client.state(), 'paused');
doc.hidden = false;
doc.dispatchEvent(new Event('visibilitychange'));
key('ArrowUp');
key('Enter');
assert.equal(client.state(), 'menu');
client.dispose();
assert.ok(audio.closed && !audio.pending.size);
assert.equal(callback, undefined);
assert.ok(!log.some(line => /failed|rejected|could not/i.test(line)), JSON.stringify(log.slice(-4)));
assert.ok(traffic < 256 * 1024 * 1024);
console.log('Preview ABI, inputs, pause, save retry, fallback, camera, choice, failure and recovery passed.');
console.log({presentations, textures, decoded, nonzero, decisions, traffic, actorFrames, skeletalFrames,
  diagnostics:log.length});
assert.ok(actorFrames>0 && skeletalFrames>0);
