import test from 'node:test';
import assert from 'node:assert/strict';
import {mixerPump,openGameAudio} from '../native/game-audio.mjs';

test('the mixer consumes complete stereo frames, rebases after a long stall and copies out of shared memory',()=>{
  const sizes=[],blocks=[];
  const HEAPU8=new Uint8Array(new SharedArrayBuffer(65536));
  const wasm={HEAPU8,_input_buffer:()=>8,_read_game_audio:n=>{sizes.push(n);return n;}};
  const pump=mixerPump(wasm,pcm=>blocks.push(pcm),0);
  new Int16Array(HEAPU8.buffer,8,2).set([-257,1023]);
  pump(4);
  pump(10);
  HEAPU8.fill(0);
  pump(20);
  pump(3000);
  pump(3001);
  assert.deepEqual(sizes,[256,512,8192]);
  assert.deepEqual([...blocks[0].subarray(0,2)],[-257,1023]);
  assert.equal(blocks[1].length,1024);
  assert.ok(blocks[0].buffer instanceof ArrayBuffer);
  wasm._read_game_audio=()=>0;
  pump(3010);
  assert.equal(blocks.length,3);
  wasm._read_game_audio=()=>-1;
  assert.throws(()=>pump(3020),/unavailable/);
});

test('browser output keeps channel order, sample rate and timing across stalls',async()=>{
  const scheduled=[];
  const node={connect(){},disconnect(){}};
  const ctx={currentTime:1,state:'running',resume(){},close(){this.state='closed';},
    createGain:()=>node,createBufferSource:()=>({...node,start(at){scheduled.push({at,buffer:this.buffer});}}),
    createBuffer(channels,n,rate) {
      assert.equal(channels,2);
      assert.equal(rate,44100);
      const data=[new Float32Array(n),new Float32Array(n)];
      return {getChannelData:i=>data[i],duration:n/rate};
    }};
  const player=await openGameAudio(ctx);
  const pcm=Int16Array.of(-32768,16384,-8192,0);
  assert.throws(()=>player.queue(pcm.subarray(1)),/Invalid/);
  player.queue(pcm);
  player.queue(pcm);
  const {at,buffer}=scheduled[0];
  assert.deepEqual([...buffer.getChannelData(0)],[-1,-0.25]);
  assert.deepEqual([...buffer.getChannelData(1)],[0.5,0]);
  assert.equal(scheduled[1].at,at+2/44100);
  ctx.currentTime=2;
  player.queue(pcm);
  assert.equal(player.metrics.resyncs,1);
  assert.ok(scheduled[2].at>2);
  await player.close();
  player.queue(pcm);
  assert.equal(scheduled.length,3);
});
