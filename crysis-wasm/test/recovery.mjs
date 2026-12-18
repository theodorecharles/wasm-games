// Validate an uninterrupted foreground recording through a
// reload. This is intentionally separate from the regular offline suite.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {dirname,join} from 'node:path'
const path=process.argv[2]
assert(path,'Pass a path to an automatic reload recording JSON file')
const {from,to,progress,sha256,key}=JSON.parse(readFileSync(path))
assert(from.focus && to.focus && from.game && to.game)
assert(from.updates<to.updates && from.draws<to.draws && from.presents<to.presents)
const dead=progress.findIndex(s=>s.hp<=0 && !s.control && s.countdown>0 && s.shown)
assert(dead>=0,'Did not reach the game over state')
const resumed=progress.findIndex((s,i)=>i>dead && s.recovered && s.hp>0 && s.control)
assert(resumed>dead,'Control did not return')
const countdown=progress.slice(dead,resumed).map(s=>s.countdown).filter(n=>n>0)
assert(countdown.length>0 && countdown[0]>=3 && countdown[0]<=11)
assert(!progress[resumed].shown && progress[resumed].countdown===-1)
if(key==='enter'){
  assert(countdown.at(-1)>1)
  assert(progress[resumed].time-progress[dead].time < countdown[0]*1000)
}else{
  assert.equal(key,'recover')
  assert.equal(countdown.at(-1),1)
}
// A restored camera may arrive after health and control. Moving from the
// death position to the checkpoint alone is not evidence of walking.
const distance=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]))
const lastDeathView=progress[resumed-1].position
const restored=progress.findIndex((s,i)=>i>=resumed && s.control && s.hp>0 &&
  distance(s.position,lastDeathView)>1)
assert(restored>=resumed,'No restored view')
const walked=progress.findIndex((s,i)=>i>restored && s.control && s.hp>0 &&
  distance(s.position,progress[restored].position)>1)
assert(walked>restored,'No movement after recovery')
assert(countdown.every((n,i)=>!i || n<=countdown[i-1]))
assert.equal(to.sound.state,'running')
assert.equal(to.sound.errors,0)
const log=readFileSync(join(dirname(path),'browser.log'),'utf8')
assert.match(log,/Restoring latest save [^\n]+/)
assert.match(log.slice(log.lastIndexOf('Restoring latest save ')),/Restore check entities=\d+ missing=0 wrongClass=0 renamed=0 errors=0/)
console.log('PASS',key==='enter'?'Enter':'automatic','reload',sha256,'seconds to control, restored view and movement',
  ...[resumed,restored,walked].map(i=>((progress[i].time-progress[dead].time)/1000).toFixed(2)))
