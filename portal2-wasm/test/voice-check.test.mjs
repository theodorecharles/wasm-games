import test from 'node:test';
import assert from 'node:assert/strict';
import {elevatorTrips,matchEnvelope,soundContributions} from '../scripts/voice-check.mjs';

test('channel checks require sound in the actual stereo mix and combine repeated blocks',()=>{
  const events=[
    'request player/footsteps/glass.wav vol 50 pitch 100',
    'start player/footsteps/glass.wav volume 12 pitch 100',
    'mix player/footsteps/glass.wav peak 0 skipped 0 frames 500 channel 20',
    'mix player/footsteps/glass.wav peak 50 skipped 500 frames 500 channel 20',
    'mix player/footsteps/stone.wav peak 50 skipped 0 frames 500 channel 23',
    'mix player/footsteps/stone.wav peak 120 skipped 0 frames 500 channel 23',
    'mix player/footsteps/stone.wav peak 90 skipped 0 frames 500 channel 24',
    'mix )plats/elevator_door_open_01.wav peak 2120 skipped 0 frames 500 channel 25'
  ].map((sound,t)=>({sound,t}));
  const output=soundContributions(events);
  assert.deepEqual(output.footsteps,{channels:2,first:4,last:6,peak:120});
  assert.equal(output.opening.peak,2120);
  assert.equal(output.arrival.channels,0);
});

test('separate rides need a fresh close, departure, arrival and open in order',()=>{
  const mix=(name,t,peak=20)=>({t,sound:'mix )plats/elevator_'+name+'_01.wav peak '+peak+' skipped 0 frames 4096 channel '+t});
  const ride=[mix('door_open',1),mix('tube_close',2),mix('depart_lp',3),
    mix('arrive',5),mix('arrive_stop',6),mix('door_open',7)];
  const first={closing:2,departure:3,arrival:5,opening:7};
  const next=[mix('door_close',8),mix('depart_lp',9)];
  assert.deepEqual(elevatorTrips(ride),[first]);
  assert.deepEqual(elevatorTrips([...ride,...next,mix('arrive',10,0),mix('tube_open',11)]),[first]);
  assert.deepEqual(elevatorTrips([...ride,...next,mix('arrive',10),mix('tube_open',11)]),
    [first,{closing:8,departure:9,arrival:10,opening:11}]);
  assert.deepEqual(elevatorTrips(ride.slice(2)),[]);
});

test('dialogue check locates scaled speech underneath a background level',()=>{
  const reference=[2,12,1,8,1,17,3,1,9,4,1,1];
  const signal=[...Array(29).fill(12),...reference.map(v=>4+v*3.1),10,14,23,32,5,2,2];
  assert.deepEqual(matchEnvelope(signal,reference),{time:0.58,score:1});
});

test('silence and incomplete playback cannot pass a dialogue match',()=>{
  const ref=[2,12,1,8,1,17,3,1];
  for(const signal of [Array(45).fill(0),Array(30).fill(2),ref.slice(0,-1)])
    assert.deepEqual(matchEnvelope(signal,ref),{time:null,score:0});
});
