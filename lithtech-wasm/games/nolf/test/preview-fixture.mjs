import assert from 'node:assert/strict';
import {createPreview} from '../preview/client.mjs';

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

// No native module, canvas device, real timers, persistent storage or media.
export function mock(t, {answer=false, restored=false, camera=true, skip=false, bindings} = {}) {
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
    init:()=>3,start:()=>1,menu:()=>1,render:()=>1,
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
  function frame(ms=20) {
    now+=ms;tick(now);
    assert.notEqual(client.state(),'crashed',JSON.stringify(logs));
  }
  async function endAudio(){
    // Let resume() establish the silent synthetic clock before draining it.
    await Promise.resolve();
    for(const [id,fn] of [...timers]){timers.delete(id);fn();}
    await Promise.resolve();
    frame();
  }
  return {key,frame,endAudio,labels,doc,client,calls,timers,host,module,canvas};
}
