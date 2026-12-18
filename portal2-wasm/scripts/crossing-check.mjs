// One passage through a shaft can appear in several closely spaced
// camera samples. Count only the discontinuity at each linked exit.
import assert from 'node:assert/strict';

export function verifyPit(name,views,sounds) {
  const full=name==='player-angle-exit';
  const ramp=full || name==='campaign-angle';
  if(!ramp && !['campaign-fling','campaign-return','campaign-flight'].includes(name)) return;
  const links=[];
  for(let i=1;i<views.length;i++) {
    const entry=views[i-1],exit=views[i];
    if(entry.map!=='sp_a1_intro6' || exit.map!==entry.map ||
      exit.elapsed<=entry.elapsed || exit.elapsed-entry.elapsed>12) continue;
    const [x,y,z]=entry.pose,[a,b,c]=exit.pose;
    if(!ramp && Math.abs(x)<108 && Math.abs(y)<115 && z<-230 &&
       a<-220 && a>-422 && Math.abs(b)<60 && c>278) links.push('west');
    if(ramp && Math.abs(x-1568)<64 && Math.abs(y)<64 && z<-460) {
      if(a>1088 && a<1410 && Math.abs(b-384)<70 && c>145) links.push('angled');
      if(a>1068 && a<1260 && b<-128 && b>-384 && c>230) links.push('straight');
    }
  }
  const firstOnly=name==='campaign-flight';
  const expected=full?['angled','straight','straight']:ramp?['angled','straight']:firstOnly?['west']:['west','west'];
  assert.deepEqual(links,expected,'Missing shaft crossing');
  if(firstOnly) return;
  const events=sounds.filter(e=>e.sound.startsWith('start ')).map(e=>e.sound.split(' ')[1]);
  const pickup=events.findIndex(s=>s.startsWith('player/object_use_lp_'));
  const enter=events.findIndex((s,i)=>i>pickup && s.includes('/portal_enter_'));
  const exit=events.findIndex((s,i)=>i>enter && s.includes('/portal_exit_'));
  const drop=events.findIndex((s,i)=>i>pickup && s.startsWith('player/object_use_stop_'));
  const press=events.findIndex((s,i)=>i>exit && s.startsWith('buttons/portal_button_down_'));
  assert(pickup>=0 && enter>pickup && exit>enter && drop>exit && press>exit,
    'Expected a pickup, a crossing while carrying the cube, and an activated button');
  if(full) {
    const last=events.findIndex((s,i)=>i>press && s.includes('/portal_exit_'));
    assert(last>drop && views.some(v=>v.map==='sp_a1_intro6' && v.pose[0]>2320 && v.pose[2]>390),
      'Expected the final launch and passage through the upper exit');
  }
}
