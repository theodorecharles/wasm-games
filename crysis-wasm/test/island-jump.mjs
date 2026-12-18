// Compare the same six-second input on a cold launch from Island save 03.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {dirname,join} from 'node:path'

const clips=process.argv.slice(2)
assert(clips.length,'Pass one or more foreground jump recording JSON files')
for(const path of clips){
  const {from,to,key,progress,sha256}=JSON.parse(readFileSync(path))
  const log=readFileSync(join(dirname(path),'browser.log'),'utf8')
  assert.equal(key,'jump')
  for(const sample of [from,to]){
    assert(sample.focus && sample.game && sample.control && !sample.paused)
    assert(sample.hasManual && sample.hasCheckpoint)
    assert.equal(sample.phase,'running')
    assert.equal(sample.sound.state,'running')
    assert.equal(sample.sound.errors,0)
    assert.equal(sample.hud.objectiveId,'Island.Objective_04')
    assert.equal(sample.hud.hp,sample.hud.hpMax)
  }
  for(const field of ['draws','presents','updates'])assert(to[field]>from[field])
  assert(from.hud.hint?.text?.includes('Space'),'Missing jump hint')
  assert(to.sound.score>from.sound.score && to.sound.played>from.sound.played,'Missing score or effects')
  assert.equal(to.sound.late,from.sound.late)
  assert(Math.abs(from.camera[1]-2090.4)<1)
  assert(Math.abs(to.camera[1]-2105.7)<1)
  const peak=Math.max(...progress.map(s=>s.position[2]))-from.camera[2]
  assert(peak>0.7 && peak<2.5,'Expected an arc above the starting position')
  assert(to.hud.distance<from.hud.distance)
  assert.match(log,/Restoring checkpoint [^\n]*03_Contact/)
  assert.match(log,/Restore check entities=4131 missing=0 wrongClass=0 renamed=0 errors=0/)
  assert.doesNotMatch(log,/Present \d+, GL [0-9a-f]+|Target incomplete|DX9 (?:fill|copy).*incomplete|RuntimeError|GPU error/i)
  const bad=log.match(/Cannot load texture [^,]+, Image file format is invalid/g)||[]
  if(from.startupMs){
    assert.deepEqual(bad,[])
    const progressSteps=log.match(/^log Launcher \d+ [^\n]+/gm)
    assert(progressSteps?.length>=6,'No engine loading milestones')
    assert.match(log,/First engine frame /)
  }
  console.log('PASS cold jump',sha256.slice(0,12),{
    levelSeconds:log.match(/Level island loading time: ([\d.]+)/i)?.[1],startupMs:from.startupMs,
    frames:to.presents-from.presents,peak:peak.toFixed(2),delta:(to.camera[1]-from.camera[1]).toFixed(2),
    invalidTextures:bad.length})
}
