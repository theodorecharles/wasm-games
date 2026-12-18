import test from 'node:test';
import assert from 'node:assert/strict';
import {inputPump,playerView} from '../native/game-controls.mjs';

test('native input keeps a short tap, combines deltas and forwards a release on the next frame',()=>{
  const events=[],port={};
  const pump=inputPump({_game_input(...args){events.push(args);return 1;}},port);
  const post=(buttons,dx=0,dy=0)=>port.onmessage({data:{buttons,dx,dy}});
  post(16);
  post(0);
  post(1,125,17);
  post(1,123,-1);
  pump();
  assert.deepEqual(events,[[16,0,0],[0,0,0],[1,0,0],[1,248,16]]);
  post(1);
  post(1024);
  post(-1);
  post(0,NaN);
  post(1,0,0.1);
  pump();
  assert.equal(events.length,4);
  post(0,4150,-5000);
  pump();
  assert.deepEqual(events.slice(-2),[[0,0,0],[0,4096,-4096]]);
});

test('saving is a pause-menu action and closing the session cannot synthesize input',()=>{
  const port={},session={paused:false,quit:false};
  const pump=inputPump({_game_input(){assert.fail('unexpected game action');}},port,session);
  port.onmessage({data:{save:true}});
  assert.equal(session.save,undefined);
  port.onmessage({data:{pause:true}});
  port.onmessage({data:{save:true}});
  assert.equal(session.save,true);
  port.onmessage({data:{quit:true}});
  assert.equal(session.quit,true);
  pump();
});

test('player pose is copied out of the active heap and rejects invalid angles',()=>{
  const HEAPU8=new Uint8Array(100);
  const wasm={HEAPU8,_game_view:()=>0};
  assert.equal(playerView(wasm),null);
  const values=new Float32Array(HEAPU8.buffer,8,6);
  values.set([-2,4,127.5,8.051,0,0]);
  wasm._game_view=()=>8;
  const result=playerView(wasm);
  values[3]=Infinity;
  assert.deepEqual(result,[-2,4,127.5,8.05,0,0]);
  assert.throws(()=>playerView(wasm),/Invalid game view/);
});
