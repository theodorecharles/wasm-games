import assert from 'node:assert/strict';
import test from 'node:test';
import {createPreview} from '../preview/client.mjs';
import {createDialogue} from '../preview/dialogue.mjs';

// The real preview modules run against synthetic native batches. One mutable
// batch is shared by events, pending_dialogue and pending_sounds, as in the ABI.
function prompt(owner, label, extra = {}) {
  return {kind:13, slot:1, owner, target:owner, payload:String(label),
    choices:'903;;904', textOnly:true, ...extra};
}
const stop = owner => ({kind:14, owner});
const voice = (owner, label) => prompt(owner, label, {choices:'', textOnly:false});

async function mock(t, initial, {onFinish = () => [], restored = []} = {}) {
  let now = 0, raf, id = 0, batch = [], queue = initial.slice();
  const timers = new Map(), files = new Map(), labels = new Map(), logs = [];
  const calls = {answers:[], ended:[], opens:[], pending:0, ticks:0};
  const canvas = Object.assign(new EventTarget(), {width:640, height:480});
  const doc = Object.assign(new EventTarget(), {activeElement:canvas, hidden:false});
  canvas.ownerDocument = doc;
  canvas.focus = () => { doc.activeElement = canvas; };
  canvas.getContext = () => ({
    canvas, save(){}, restore(){}, setTransform(){}, fillRect(){},
    measureText:s => ({width:[...s].length * 8}),
    fillText:(s,x,y) => labels.set(s, {x:x+2, y}),
    createImageData:(w,h) => ({data:new Uint8ClampedArray(w*h*4)}),
    putImageData:() => labels.clear()
  });
  const host = Object.assign(new EventTarget(), {
    performance:{now:()=>now}, setTimeout(fn){ timers.set(++id, fn); return id; },
    clearTimeout(id){ timers.delete(id); }, requestAnimationFrame(fn){ raf=fn; return 1; },
    cancelAnimationFrame(){}
  });
  const module = {
    FS:{
      analyzePath:path=>({exists:files.has(path)}), readFile:path=>files.get(path),
      writeFile:(path,bytes)=>files.set(path,bytes.slice()),
      rename:(old,path)=>{ files.set(path,files.get(old)); files.delete(old); }
    },
    HEAPU8:new Uint8Array(640*480*4+256), _malloc:()=>128, _free(){},
    UTF8ToString:s=>s, stringToNewUTF8:s=>s
  };
  function read(events) { batch = events; return events.length; }
  const api = {
    init:()=>2, start:()=>1, menu:()=>1, render:()=>1, world:()=>'Synthetic',
    title:()=>0, description:()=>0, briefing:()=>0, objective_count:()=>0,
    text:id=>({901:'Question A',902:'Question B',903:'First',904:'Second',905:'Reply'})[id],
    tick(){ calls.ticks++; return 1; }, listener:()=>0, yaw:()=>0, pitch:()=>0, look(){}, swimming:()=>0,
    camera_active:()=>1, can_skip:()=>0, exiting:()=>0, failed:()=>0,
    events:()=>read(queue.splice(0)), event_kind:i=>batch[i].kind,
    event_value:(i,f)=>Number(f===13 ? !!batch[i].voiced : f===14 && !!batch[i].textOnly),
    event_owner:i=>batch[i].owner, event_target:i=>batch[i].target, event_payload:i=>batch[i].payload,
    event_choices:i=>batch[i].choices, event_override:()=>0, event_mood:()=>0, event_slot:i=>batch[i].slot,
    audio_open(i){ calls.opens.push(batch[i].owner); return ++id; },
    audio_rate:()=>1000, audio_channels:()=>1, audio_read:()=>5, audio_close(){},
    dialogue_finished(...args) {
      calls.answers.push(args);
      queue.push(...onFinish(...args));
      return 1;
    },
    dialogue_audio_ended(...args){ calls.ended.push(args); return 1; },
    mission:()=>1, level:()=>1, checkpoint:()=>32, checkpoint_size:()=>2,
    restore(){ queue = []; return 1; },
    pending_dialogue(){ calls.pending++; return read(restored); },
    pending_sounds:()=>read([])
  };
  for (const [name,fn] of Object.entries(api)) module['_nolf_campaign_'+name] = fn;
  const ctx = {elements:{canvas},log:m=>logs.push(m),setEngineState(){},showRuntime(){}};
  const client = createPreview({host,ctx,module,
    persistence:{root:'/mock',markDirty:()=>true,save:async()=>true},
    notice:{clear(){},error:e=>assert.fail(String(e))}});
  function key(code) {
    for (const type of ['keydown','keyup'])
      host.dispatchEvent(Object.assign(new Event(type,{cancelable:true}), {code}));
  }
  function frame(...incoming) {
    queue.push(...incoming);
    now += 20;
    raf(now);
    assert.notEqual(client.state(),'crashed',JSON.stringify(logs));
  }
  function click(position, pressed) { client.pointerButton({...position, button:0, pressed}); }
  async function endAudio() {
    for (const [key, fn] of [...timers]) { timers.delete(key); fn(); }
    await Promise.resolve();
  }
  client.start();
  t.after(()=>client.dispose());
  key('Enter');
  frame();
  await Promise.resolve();
  return {client, key, frame, click, endAudio, labels, calls, timers};
}

test('a timed replacement at the same position cannot inherit the old pointer press', async t => {
  for (const owner of ['A','B']) {
    const {frame,click,labels,calls} = await mock(t,[prompt('A',901)]);
    const point = labels.get('Second');
    assert.ok(point && labels.has('Question A'));
    click(point,true);
    frame(stop('A'), prompt(owner,902));
    await Promise.resolve();
    assert.ok(labels.has('Question B'));
    assert.deepEqual(labels.get('Second'),point);
    click(point,false);
    assert.deepEqual(calls.answers,[]);
    click(point,true);
    click(point,false);
    assert.deepEqual(calls.answers,[[owner,3,904]]);
  }
});

test('a decision survives an ordinary redraw between press and release', async t => {
  const {frame,click,labels,calls} = await mock(t,[prompt('A',901)]);
  const point = labels.get('Second');
  click(point,true);
  frame();
  click(point,false);
  assert.deepEqual(calls.answers,[['A',3,904]]);
});

test('an immediate authored stop cancels a simultaneous completion before the next tick', async t => {
  const {endAudio,calls} = await mock(t,[voice('A',901),voice('B',902)],{
    onFinish:owner=>owner==='A' ? [stop('B')] : []
  });
  assert.deepEqual(calls.opens,['A','B']);
  const ticks = calls.ticks;
  await endAudio();
  assert.equal(calls.ticks,ticks);
  assert.deepEqual(calls.answers,[['A',0,0]]);
});

test('accepting a finished question consumes its immediate reply in the same turn', async t => {
  const {frame,key,calls,labels} = await mock(t,[prompt('A',901)],{
    onFinish:()=>[stop('A'),voice('A',905)]
  });
  assert.deepEqual(calls.ended,[['A',1]]);
  key('ArrowDown');
  key('Enter');
  assert.deepEqual(calls.answers,[['A',3,904]]);
  assert.deepEqual(calls.opens,['A']);
  frame();
  assert.ok(labels.has('Reply') && !labels.has('Question A'));
});

test('restoring a prompt after playback keeps its choices without replay or stale completion', async t => {
  const restored = [prompt('A',902,{voiced:true,textOnly:false})];
  const {client,key,frame,calls,labels,timers} = await mock(t,[voice('A',901)],{restored});
  await client.retrySave();
  const stale = [...timers.values()];
  assert.equal(stale.length,1);
  key('F9');
  frame();
  for (const fn of stale) fn();
  await Promise.resolve();
  assert.equal(calls.pending,1);
  assert.deepEqual(calls.opens,['A']);
  assert.deepEqual(calls.answers,[]);
  assert.deepEqual(calls.ended,[]);
  assert.ok(labels.has('Question B'));
  key('Enter');
  assert.deepEqual(calls.answers,[['A',1,903]]);
});

test('consecutive confirms do not submit a hidden second prompt', async t => {
  const {frame,key,labels,calls} = await mock(t,[prompt('A',901),prompt('B',902)]);
  assert.ok(labels.has('Question A') && !labels.has('Question B'));
  key('Enter');
  key('Enter');
  assert.deepEqual(calls.answers,[['A',1,903]]);
  frame();
  assert.ok(labels.has('Question B'));
  key('Enter');
  assert.deepEqual(calls.answers,[['A',1,903],['B',1,903]]);
});

test('a queued answer starts its script reply when audio ends without waiting for a new tick', async t => {
  const {key,endAudio,calls} = await mock(t,[prompt('A',901,{textOnly:false})],{
    onFinish:()=>[stop('A'),voice('Reply',905)]
  });
  key('Enter');
  assert.deepEqual(calls.answers,[]);
  await endAudio();
  assert.deepEqual(calls.answers,[['A',1,903]]);
  assert.deepEqual(calls.opens,['A','Reply']);
});

test('completion drains a new batch only after native acceptance and cleanup', () => {
  for (const accepted of [0,1]) {
    const order = [];
    const service = createDialogue({
      module:{
        _nolf_campaign_text:v=>String(v), UTF8ToString:v=>v, stringToNewUTF8:v=>v,
        _nolf_campaign_dialogue_finished(){ order.push('finish'); return accepted; },
        _free(){ order.push('free'); }
      },
      onFinished:()=>order.push('drain'), onError:()=>order.push('error')
    });
    const line = voice('A',901);
    service.consume(line);
    service.onDialogueEnd(line);
    service.onDialogueEnd(line);
    assert.deepEqual(order,['finish','free',accepted ? 'drain' : 'error']);
  }
});
