import test from 'node:test';
import assert from 'node:assert/strict';
import {mock} from './preview-fixture.mjs';
import {createAudio} from '../preview/audio.mjs';

// Native buffers and the clock are synthetic. The fake audio render thread
// can advance during a synchronous call while onended stays queued.
function install(host, api, rate = 22050) {
  let now = 0, id = 0;
  const blocks = [], closed = [], positions = new Map();
  const length = Math.round(rate * 1.137);
  const edge = () => ({connect(){}, disconnect(){}});
  host.AudioContext = class {
    destination = {};
    get currentTime() { return now; }
    createGain() { return {...edge(), gain:{value:1}}; }
    createBuffer(channels, frames, hz) {
      assert.equal(hz,rate);
      const pcm = new Float32Array(frames);
      return {pcm,duration:frames/hz,getChannelData(){return pcm;}};
    }
    createBufferSource() {
      return {...edge(),
        start(when) {
          this.begin = Math.max(now,when);
          this.end = this.begin + this.buffer.duration;
          blocks.push(this);
        },
        stop() { this.stopped = true; }
      };
    }
    async suspend() {}
    async resume() {}
    async close() {}
  };
  Object.assign(api,{
    _nolf_campaign_audio_open() { positions.set(++id,0); return id; },
    _nolf_campaign_audio_read(handle,requested) {
      const at = positions.get(handle);
      assert.ok(Number.isInteger(at));
      const count = Math.min(requested,length-at);
      const samples = new DataView(api.HEAPU8.buffer);
      for (let i=0;i<count;i++) samples.setInt16(256+2*i, (at+i)%32000, true);
      positions.set(handle,at+count);
      return count;
    },
    _nolf_campaign_audio_pcm:()=>256,
    _nolf_campaign_audio_close(handle) {assert.ok(positions.delete(handle));closed.push(handle);},
    _nolf_campaign_audio_rate:()=>rate,
    _nolf_campaign_audio_channels:()=>1
  });
  function complete() {
    for (const block of blocks) {
      if (!block.stopped) {
        now = Math.max(now,block.end);
        block.onended?.();
      }
    }
  }
  return {blocks,closed,positions,complete,length,
    delay(seconds) {now+=seconds;}, time(){return now;}};
}

for(const operation of ['start','handoff','restore']) {
  for(const [rate,delay] of [[22050,1.727979],[22050,3.370667],[48000,.42]]) {
    test(operation+' defers new speech through '+delay+' s of first draw at '+rate+' Hz',async t=>{
      const p=mock(t,{restored:true});
      const m=p.module;
      const sim=install(p.host,m,rate);
      let generation=0, exit=false, needsFirstDraw=false, events=0;
      m._nolf_campaign_start=()=>{
        if(operation==='start') {needsFirstDraw=true; events=1;}
        return 1;
      };
      m._nolf_campaign_events=()=>{const n=events;events=0;return n;};
      m._nolf_campaign_pending_dialogue=()=>1;
      m._nolf_campaign_restore=()=>{needsFirstDraw=true;return 1;};
      m._nolf_campaign_next=()=>{needsFirstDraw=true;exit=false;events=1;return 1;};
      m._nolf_campaign_event_choices=()=>'';
      m._nolf_campaign_exiting=()=>+exit;
      m._nolf_campaign_fade_remaining=()=>0;
      m._nolf_campaign_render=()=>{
        if(needsFirstDraw) {
          needsFirstDraw=false;
          assert.equal(sim.positions.size,1,'open must occur in the native event batch');
          generation++;
          sim.delay(delay);
        }
        return 1;
      };
      p.key('Enter');
      await Promise.resolve();
      p.frame();
      if(operation==='restore'){
        await p.client.retrySave();
        p.key('F9');
        await Promise.resolve();
        p.frame();
      } else if(operation==='handoff'){
        exit=true;
        p.frame();
      }
      await Promise.resolve();
      assert.equal(generation,1);
      assert.equal(sim.blocks.length,3,'same three-block limit');
      sim.complete();
      await Promise.resolve();
      let gap=0,index=0;
      for(const block of sim.blocks) {
        const i=sim.blocks.indexOf(block);
        if(i)gap+=Math.max(0,block.begin-sim.blocks[i-1].end);
        for(const value of block.buffer.pcm) assert.equal(value, (index++%32000)/32768);
      }
      assert.equal(index,sim.length);
      assert.deepEqual(sim.closed,[1]);
      assert.equal(p.calls.answers.length,1);
      assert.ok(gap<1e-9,'synthetic intra-stream gap '+gap.toFixed(6)+' s');
      assert.equal(sim.blocks[0].begin,delay);
    });
  }
}

test('the first draw after a rejected restore keeps the original stream intact',async t=>{
  const p=mock(t,{answer:true,restored:false});
  const s=install(p.host,p.module);
  p.key('Enter'); await Promise.resolve();p.frame();await p.client.retrySave();
  const first=s.blocks[0];
  assert.equal(s.blocks.length,3);
  p.key('F9');await Promise.resolve();p.frame();
  assert.equal(p.calls.restores,1);
  assert.equal(s.blocks[0],first);
  assert.ok(!first.stopped);
  assert.deepEqual(s.closed,[]);
  s.complete();assert.deepEqual(s.closed,[1]);
});

test('queued speech can be stopped or replaced before the first draw',async()=>{
  const host={},module={HEAPU8:new Uint8Array(16384)};
  const s=install(host,module);
  const finished=[];
  const a=createAudio({module,host,onDialogueEnd:e=>finished.push(e.owner)});
  await a.resume();
  a.prepareScene();
  a.consume({kind:13,owner:'A'});
  a.consume({kind:14,owner:'A'});
  a.consume({kind:13,owner:'B'});
  a.consume({kind:13,owner:'B'});
  assert.deepEqual(s.closed,[1,2]);
  assert.equal(s.blocks.length,0);
  s.delay(3);a.frameReady();a.frameReady();s.complete();
  await Promise.resolve();
  assert.deepEqual(finished,['B']);
  assert.deepEqual(s.closed,[1,2,3]);
  await a.dispose();
});

test('pause before first draw does not start playback until resume and reset cancels stale handles',async()=>{
  const host={},module={HEAPU8:new Uint8Array(16384)};
  const s=install(host,module);
  const a=createAudio({module,host});
  await a.resume();
  a.prepareScene();a.consume({kind:13,owner:'A'});a.reset();a.frameReady();
  assert.deepEqual(s.closed,[1]);assert.equal(s.blocks.length,0);
  a.prepareScene();a.consume({kind:13,owner:'B'});await a.pause();a.frameReady();
  assert.equal(s.blocks.length,0);
  await a.resume();assert.equal(s.blocks.length,3);
  await a.dispose();assert.deepEqual(s.closed,[1,2]);assert.ok(s.blocks.every(x=>x.stopped));
});

test('unsupported score duration starts at the first draw, including replacements',async()=>{
  let generation=1, count=0;
  const host={},module={
    _nolf_campaign_music_generation:()=>generation,
    _nolf_campaign_music_segment:()=>1,
    _nolf_campaign_music_open:()=>0,
    _nolf_campaign_music_duration:()=>generation,
    _nolf_campaign_music_ended:()=>{count++;generation++;},
    UTF8ToString:()=> 'silent'
  };
  const s=install(host,module);
  const a=createAudio({module,host});
  await a.resume();a.prepareScene();a.syncScore();s.delay(4);a.syncScore();
  assert.equal(count,0);generation++;a.syncScore();s.delay(6);
  a.frameReady();a.syncScore();assert.equal(count,0);
  s.delay(1.9);a.syncScore();assert.equal(count,0);
  s.delay(.2);a.syncScore();assert.equal(count,1);
  assert.equal(s.blocks.length,0);
  await a.dispose();
});
