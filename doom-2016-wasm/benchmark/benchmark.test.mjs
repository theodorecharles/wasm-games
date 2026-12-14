import test from 'node:test';
import assert from 'node:assert/strict';
import {track} from './camera.mjs';
import {frames} from './frames.mjs';

test('camera takes the short path across the angle wrap',()=>{
 const flight=track([[0,0,0,0,170,1],[1000,10,-10,20,-170,7]]);
 assert.deepEqual(flight.sample(500),[5,-5,10,180,4]);
 assert.deepEqual(flight.sample(1100),[10,-10,20,190,7]);
 assert.equal(flight.duration,1000);
});
test('camera never overshoots at a turn and does not depend on frame rate',()=>{
 const flight=track([[0,0,0,0,45,0],[250,5,0,0,45,0],[600,-3,0,0,45,0]]);
 const at=flight.sample(600);
 for(let t=0;t<=850;t+=3.3){
   const [x]=flight.sample(t);
   assert(x>=-3&&x<=5);
 }
 assert.deepEqual(flight.sample(600),at);
});
test('invalid paths fail before camera control',()=>{
 for(const k of [[],[[1,0,0,0,0,0]],[[0,0,0,0,0,100]],[[0,NaN,0,0,0,0]],[[0,0,0,0,0,0],[0,0,0,0,0,0]]])
   assert.throws(()=>track(k));
});
test('count full presentation intervals and overlapping synchronous reads only',()=>{
 const s=frames();
 s.read(0,400,100000);
 s.present(400);s.present(416);
 s.read(418,457,99);s.read(457,460,101);
 s.present(476);s.present(530);s.read(532,541,50);s.present(585);
 const r=s.result();
 assert.equal(r.frames,4);assert.equal(r.fps,21.62);
 assert.equal(r.reads,3);assert.equal(r.blockedMs,51);assert.equal(r.bytes,250);
 assert.equal(r.slow,3);assert.equal(r.overlap,2);assert.equal(r.dominated,1);
 assert.equal(r.p95,60);assert.equal(r.p99,60);assert.equal(r.missed45,3);assert.equal(r.missed60,3);
});
test('reject incomplete intervals and clocks that move backwards',()=>{
 const s=frames();s.present(123);
 assert.throws(()=>s.result());
 assert.throws(()=>s.present(122));
});
test('split visibility query time at the 50 ms boundary and ignore startup',()=>{
 const s=frames();
 s.present(1000,350);s.present(1010,353);s.present(1020,358);
 s.present(1070,379);s.present(1160,408);
 assert.deepEqual(s.result().visibility,{slowFrames:2,regularFrames:2,slowMeanMs:25,regularMeanMs:4});
});
test('missing and reset counters are distinct from a measured zero',()=>{
 const s=frames();
 s.present(0);s.present(50,100);s.present(100,0);s.present(110,0);
 s.present(180,NaN);s.present(240,200);
 assert.deepEqual(s.result().visibility,{slowFrames:0,regularFrames:1,slowMeanMs:null,regularMeanMs:0});
});
