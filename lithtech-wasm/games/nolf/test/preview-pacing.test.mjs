import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mock } from './preview-fixture.mjs';

function begin(t, targetFps, qualityProfile='fast') {
  const p = mock(t);
  const steps = [];
  p.module._nolf_campaign_tick = dt => { steps.push(dt); return 1; };
  p.client.preferencesChanged({targetFps, qualityProfile});
  p.key('Enter');
  p.frame(0);
  assert.equal(p.client.state(), 'gameplay');
  assert.deepEqual(steps, [0]);
  steps.length = 0;
  return {...p,steps};
}

for (const refresh of [60,75,90,100,120,144,165,240]) {
  for (const target of [30,60,120]) test('refresh '+refresh+', target '+target,t=>{
    const p=begin(t,target);
    for(let i=0;i<2*refresh;++i) p.frame(1000/refresh);
    assert.equal(p.steps.length, 2*Math.min(refresh,target));
    assert.ok(p.steps.every(dt=>dt>0 && dt<=.1));
    assert.ok(Math.abs(p.steps.reduce((sum,dt)=>sum+dt,0)-2)<1e-7);
  });
}
test('jitter keeps elapsed time, including a repeated volume change', t=>{
  const p=begin(t,60,'full');
  for(let i=0;i<288;++i) {
    p.client.preferencesChanged({volume:i%2, targetFps:60});
    p.frame(1000/144 + (i%2===1?.35:-.35));
  }
  assert.equal(p.steps.length,120);
  assert.ok(Math.abs(p.steps.reduce((sum,dt)=>sum+dt,0)-2)<1e-7);
});
test('a long stall drops backlog and restarts with the new target',t=>{
  const p=begin(t,30);
  p.frame(12);p.frame(700);p.frame(1);p.frame(1);
  assert.deepEqual(p.steps,[.1]);
  p.client.preferencesChanged({targetFps:120});
  p.frame(8);p.frame(8);p.frame(9);
  assert.equal(p.steps.length,4);
  assert.equal(p.steps[1],.010);
});
test('pause and resume reset both clocks without a catch-up burst',t=>{
  const p=begin(t,60);
  p.frame(7);p.key('Escape');p.frame(7);p.frame(800);
  assert.equal(p.client.state(),'paused');
  p.key('Escape');p.frame(1);p.frame(6);p.frame(6);p.frame(6);
  assert.equal(p.client.state(),'gameplay');
  assert.deepEqual(p.steps,[0,.018]);
});
