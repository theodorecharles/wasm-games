import assert from 'node:assert/strict';
import test from 'node:test';
const root = '../preview/';
const {createPreview} = await import(root + 'client.mjs');
const {drawHud} = await import(root + 'hud.mjs');
const {createDialogue} = await import(root + 'dialogue.mjs');
const waiting = 'Response selected. Waiting for audio.';

function drawing(width = 640) {
  const canvas = Object.assign(new EventTarget(), { width, height: width * .75 });
  const labels = [];
  const surface = {
    canvas, save(){}, restore(){}, setTransform(){},
    measureText: s => ({width: [...s].length * 8}),
    fillText: s => labels.push(s),
    fillRect: (x, y, w, h) => { if (!x && !y && w === 640 && h === 480) labels.push('veil'); },
    createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData: () => { labels.length = 0; }
  };
  canvas.getContext = () => surface;
  return { canvas, labels, surface };
}

test('early answer remains visible without live choices until the matching voice ends', () => {
  const answers = [];
  const service = createDialogue({module: {
    _nolf_campaign_text: v => String(v),
    UTF8ToString: v => v, stringToNewUTF8: v => v, _free(){},
    _nolf_campaign_dialogue_finished: (...args) => answers.push(args)
  }});
  const line = {owner:'Test', target:'Friend', choices:'100;;200', kind:13, payload:'300'};
  service.consume(line);
  service.choose(1);
  assert.equal(service.move(-1), false);
  assert.equal(service.choose(0), false);
  const {labels, surface} = drawing();
  const zones = drawHud(surface, {mode:'world', dialogue:service.current()});
  assert.ok(labels.includes(waiting));
  assert.ok(labels.includes('200'));
  assert.ok(!labels.includes('Confirm') && !labels.includes('Select'));
  assert.equal(zones.length, 0);
  assert.equal(service.onDialogueEnd({...line}), false);
  assert.deepEqual(answers, []);
  service.onDialogueEnd(line);
  service.onDialogueEnd(line);
  assert.deepEqual(answers, [['Test', 3, 200]]);
  assert.equal(service.current(), null);
});

test('at both resolutions a decision is visible above an opaque scene fade', () => {
  for (const width of [320, 640]) {
    const {labels, surface} = drawing(width);
    const dialogue = {text:'Hello', choices:['Yes', 'No'], selected:0};
    const zones = drawHud(surface, {mode:'world', fade:1, dialogue});
    assert.equal(zones.length, 2);
    assert.ok(labels.indexOf('veil') >= 0 && labels.indexOf('veil') < labels.indexOf('Yes'));
    assert.ok(labels.includes('Confirm') && labels.includes('Pause'));
    const other = drawing(width);
    drawHud(other.surface, {mode:'world', fade:1});
    assert.equal(other.labels.at(-1), 'veil');
  }
});

// No native module, canvas device, real timers, persistent storage or media.
function mock(t, {answer=false, restored=false, camera=true, skip=false, bindings} = {}) {
  const {canvas,labels} = drawing();
  const doc = Object.assign(new EventTarget(), {activeElement:canvas, hidden:false});
  canvas.ownerDocument = doc;
  canvas.focus = () => { doc.activeElement = canvas; };
  const files = new Map(), timers = new Map();
  let tick, serial = 0, now = 0, initial = answer;
  const host = Object.assign(new EventTarget(), {
    performance:{now:()=>now}, setTimeout(fn){timers.set(++serial,fn);return serial;},
    clearTimeout(id){timers.delete(id);}, requestAnimationFrame(fn){tick=fn;return 1;}, cancelAnimationFrame(){}
  });
  const calls = {answers:[],pending:0,opens:0,restores:0,ticks:0,resets:0};
  const module = {
    FS: {
      analyzePath: path=>({exists:files.has(path)}), readFile:path=>files.get(path),
      writeFile:(path, bytes)=>files.set(path,bytes.slice()),
      rename:(old,path)=>{files.set(path,files.get(old));files.delete(old);}
    },
    HEAPU8:new Uint8Array(640*480*4+256), _malloc:()=>128, _free(){},
    UTF8ToString:s=>s, stringToNewUTF8:s=>s
  };
  const stubs = {
    init:()=>2,start:()=>1,menu:()=>1,render:()=>1,
    text:id=>({901:'Welcome',902:'Restore rejected',903:'First',904:'Second'})[id],
    world:()=>'Mock',title:()=>0,description:()=>0,briefing:()=>0,objective_count:()=>0,
    tick(){calls.ticks++;return 1;},listener:()=>0,yaw:()=>0,pitch:()=>0,look(){},swimming:()=>0,
    camera_active:()=>+camera,can_skip:()=>+skip,exiting:()=>0,failed:()=>0,
    events(){if (!initial) return 0; initial=false;return 1;},
    event_kind:()=>13,event_value:()=>0,event_target:()=>'Test',event_owner:()=>'Mock',
    event_payload:()=>'901',event_choices:()=>'903;904',event_override:()=>0,event_mood:()=>0,event_slot:()=>0,
    audio_open(){calls.opens++;return 1;},audio_rate:()=>1000,audio_channels:()=>1,
    audio_read:()=>5,audio_close(){},dialogue_finished(...args){calls.answers.push(args);return 1;},
    dialogue_audio_ended:()=>1,mission:()=>1,level:()=>1,checkpoint:()=>32,checkpoint_size:()=>2,
    restore(){calls.restores++;return +restored;},pending_sounds:()=>0,
    pending_dialogue(){calls.pending++;return restored ? 0 : +answer;}
  };
  for (const [name,fn] of Object.entries(stubs)) module['_nolf_campaign_' + name]=fn;
  const logs = [];
  const ctx = {elements:{canvas},log:m=>logs.push(m),setEngineState(){},showRuntime(){}};
  const client = createPreview({host,ctx,module,bindings,
    persistence:{root:'/mock',markDirty:()=>true,save:async()=>true},
    notice:{clear(){},error:e=>assert.fail(String(e))}});
  client.start();
  t.after(()=>client.dispose());
  function key(code) {
    for(const type of ['keydown','keyup'])host.dispatchEvent(Object.assign(new Event(type,{cancelable:true}),{code}));
  }
  function frame() {
    now+=20;tick(now);
    assert.notEqual(client.state(),'crashed',JSON.stringify(logs));
  }
  async function endAudio(){
    // Let resume() establish the silent synthetic clock before draining it.
    await Promise.resolve();
    for(const [id,fn] of [...timers]){timers.delete(id);fn();}
    await Promise.resolve();
    frame();
  }
  key('Enter');frame();
  return {key,frame,endAudio,labels,doc,client,calls,timers};
}

test('protected camera hides unusable actions and permits pause via visibility loss', t => {
  const {key,frame,client,labels,doc,calls}=mock(t);
  assert.equal(client.state(),'gameplay');
  assert.ok(!labels.includes('Interact') && !labels.includes('Skip scene'));
  assert.ok(labels.includes('Pause'));
  doc.hidden=true;doc.dispatchEvent(new Event('visibilitychange'));
  const pausedAt=calls.ticks;
  frame();frame();
  assert.equal(client.state(),'paused');
  assert.equal(calls.ticks,pausedAt);
  doc.hidden=false;doc.dispatchEvent(new Event('visibilitychange'));
  key('Escape');frame();
  assert.equal(client.state(),'gameplay');
  assert.ok(calls.ticks>pausedAt);
});

test('ordinary interaction and skippable views follow the active keyboard binding', t => {
  for(const skip of [true,false]){
    const {labels,client,frame}=mock(t,{camera:skip,skip,bindings:{activate:'KeyQ'}});
    assert.ok(labels.includes(skip?'Skip scene':'Interact'));
    assert.ok(labels.includes('Q') && !labels.includes('E'));
    client.preferencesChanged({bindings:{forward:'KeyE'}});
    frame();
    assert.ok(!labels.includes('E'));
  }
});

test('a failed checkpoint load preserves the confirmed answer and pending voice through pause', async t => {
  const {key,frame,endAudio,client,doc,calls,timers,labels}=mock(t,{answer:true});
  await client.retrySave();
  key('ArrowDown');key('Enter');frame();
  assert.equal(client.state(),'menu');
  doc.hidden=true;doc.dispatchEvent(new Event('visibilitychange'));frame();
  assert.equal(client.state(),'paused');
  assert.equal(timers.size,0);
  doc.hidden=false;doc.dispatchEvent(new Event('visibilitychange'));
  key('F9');frame();
  assert.equal(calls.restores,1);
  assert.equal(calls.pending,0);
  assert.equal(calls.opens,1);
  assert.ok(labels.includes('Restore rejected'));
  key('Escape');frame();
  assert.ok(labels.includes(waiting));
  assert.equal(timers.size,1);
  await endAudio();
  assert.deepEqual(calls.answers,[['Mock',2,904]]);
  assert.equal(client.state(),'gameplay');
});

test('a successful restore discards the previous queued answer and pending voice',async t=>{
  const {key,frame,endAudio,client,calls,timers}=mock(t,{answer:true,restored:true});
  await client.retrySave();
  key('Enter');key('F9');frame();
  assert.equal(calls.restores,1);
  assert.equal(calls.pending,1);
  assert.equal(timers.size,0);
  await endAudio();
  assert.deepEqual(calls.answers,[]);
  assert.equal(client.state(),'gameplay');
});

test('answer after audio remains selectable and duplicate confirmation is ignored', async t=>{
  const {key,frame,endAudio,client,calls,labels}=mock(t,{answer:true});
  await endAudio();
  assert.equal(client.state(),'menu');
  assert.ok(labels.includes('Confirm') && !labels.includes(waiting));
  key('ArrowDown');key('Enter');key('Enter');frame();
  assert.equal(client.state(),'gameplay');
  assert.deepEqual(calls.answers,[['Mock',2,904]]);
});

test('controller hints preserve activation in skippable views and suppress it in protected views', ()=>{
  for (const canSkip of [true,false]) {
    const {labels,surface}=drawing();
    drawHud(surface,{mode:'world',canSkip,canInteract:false,activateKey:'Q',gamepad:true});
    assert.equal(labels.includes('X'),canSkip);
    assert.equal(labels.includes('Skip scene'),canSkip);
    assert.ok(!labels.includes('Q') && !labels.includes('Interact') && labels.includes('Start'));
  }
});
