import assert from 'node:assert/strict';
import test from 'node:test';
import {verifyPit} from '../scripts/crossing-check.mjs';

const map='sp_a1_intro6';
const views=poses=>poses.map((pose,i)=>({map,elapsed:i*6,pose}));
const pit=views([[-42,-32,-328],[-360,0,397],[0,-68,-316],[-368,2,387]]);
const angle=views([[1568,0,-598],[1210,382,232],[1568,0,-560],[1136,-296,328]]);
const carry=['player/object_use_lp_01.wav','portal/portal_enter_02.wav','portal/portal_exit_01.wav',
  'buttons/portal_button_down_01.wav','player/object_use_stop_01.wav'].map(path=>({sound:'start '+path+' volume 12'}));

test('carrying through a shaft requires two separate crossings and the right exit surfaces',()=>{
  verifyPit('campaign-fling',pit,carry);
  verifyPit('campaign-return',pit,carry);
  verifyPit('campaign-angle',angle,carry);
  verifyPit('campaign-flight',pit.slice(0,2),[]);
  assert.throws(()=>verifyPit('campaign-return',pit.slice(0,2),carry),/shaft/);
  assert.throws(()=>verifyPit('campaign-angle',[...angle.slice(2),...angle.slice(0,2)],carry),/shaft/);
  assert.throws(()=>verifyPit('campaign-angle',angle.with(1,{...angle[1],map:'sp_a1_intro5'}),carry),/shaft/);
  assert.throws(()=>verifyPit('campaign-return',pit.with(3,{...pit[3],elapsed:1200}),carry),/shaft/);
});

test('a missed pickup, an early drop, or a silent switch cannot pass as a cube delivery',()=>{
  const [grab,enter,exit,press,release]=carry;
  for(const sounds of [[enter,exit,press],[grab,release,enter,exit,press],[grab,enter,exit,release]]) {
    assert.throws(()=>verifyPit('campaign-angle',angle,sounds),/pickup/);
  }
  verifyPit('campaign-angle',angle,[grab,enter,exit,release,press]);
});
