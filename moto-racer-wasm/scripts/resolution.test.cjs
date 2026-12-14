'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const RaceResolution = require('../web/resolution.js');

test('in-race raster follows sustained load, recovers and respects the screen', () => {
  const scale = new RaceResolution();
  let t = 0;
  const sample = (delta,busy=false) => scale.sample(t+=delta,1920,1080,3840,2160,busy);
  assert.deepEqual(sample(16),[1920,1080]);
  for (let i=0;i<30;i++) sample(34);
  const slowed = sample(34);
  assert.ok(slowed[1]<1080 && slowed[0]*9===slowed[1]*16);
  for (let i=0;i<1600;i++) sample(16.7);
  assert.deepEqual(sample(16),[3840,2160]);
  for (let i=0;i<65;i++) sample(16.7,true);
  assert.ok(sample(17)[1]<2160);
  assert.deepEqual(scale.sample(t+=17,1920,1080,1280,720,false),[1280,720]);
  assert.deepEqual(scale.sample(t+=17,640,480,1280,720,false),[640,480]);
});

test('a brief stall or resuming a hidden tab does not downscale the race', () => {
  const scale = new RaceResolution();
  for (const time of [50,67,84,119,136,153,3000,3017])
    assert.deepEqual(scale.sample(time,1920,1080,3840,2160,false),[1920,1080]);
});

test('the Play Link grid is a race even though it is smaller than the menu', () => {
  const scale = new RaceResolution();
  assert.deepEqual(scale.sample(1,640,480,1920,2160,false),[640,480]);
  const run = time => scale.sample(time,320,180,1920,2160,false);
  assert.deepEqual(run(17),[1920,1080]);
  for (let t=50;t<1000;t+=33) run(t);
  assert.ok(run(1000)[1]<1080);
  for (let t=1017;t<10000;t+=17) run(t);
  assert.deepEqual(run(10000),[1920,1080]);
  assert.deepEqual(scale.sample(10017,640,480,1920,2160,false),[640,480]);
});

test('resizing a window fits the available pixels and growing it recovers up to 4K', () => {
  const scale = new RaceResolution();
  let now = 0;
  const frame = (width,height) => scale.sample(now+=1000/60,1920,1080,width,height,false);
  assert.deepEqual(frame(960,1080),[960,540]);
  assert.deepEqual(frame(1920,450),[800,450]);
  // A sub-450p window is allowed to override the normal minimum.
  const [w,h] = frame(455,256);
  assert.ok(w <= 455 && h <= 256 && !(w%2) && !(h%2));
  for (let i=0;i<2100;i++) frame(7680,4320);
  assert.deepEqual(frame(7680,4320),[3840,2160]);
});
