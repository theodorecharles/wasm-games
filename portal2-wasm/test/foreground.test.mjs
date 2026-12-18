import assert from 'node:assert/strict';
import test from 'node:test';
import {chooseDisplay} from '../scripts/foreground.mjs';

const panel={name:'eDP-1',width:3200,height:2000,scale:2,dpmsStatus:true,focused:true};
const external={name:'DP-3',width:1920,height:1080,scale:1,mirrorOf:'none'};

test('the built-in panel works alone, including when scaled',()=>{
  assert.equal(chooseDisplay([panel]),panel);
  for(const flags of [{disabled:true},{dpmsStatus:false},{mirrorOf:'eDP-1'}]) {
    assert.equal(chooseDisplay([{...external,...flags},panel]),panel);
  }
  assert.equal(chooseDisplay([]),undefined);
  assert.equal(chooseDisplay([{...panel,disabled:true}]),undefined);
});

test('prefer the largest active external screen without changing monitor order',()=>{
  const second={...external,name:'HDMI-A-1',width:3840,height:2160};
  const monitors=Object.freeze([panel,external,second]);
  assert.equal(chooseDisplay([panel,external]),external);
  assert.equal(chooseDisplay(monitors),second);
  assert.equal(chooseDisplay([{...external,width:0},panel]),panel);
});
