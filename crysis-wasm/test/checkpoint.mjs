// Audit a foreground capture made during the Island introduction after
// "Load last checkpoint" from a beach save. Read only its own QA artifacts.
import {readFileSync} from 'node:fs'
import {join,dirname} from 'node:path'
import assert from 'node:assert/strict'

const input=process.argv[2]
assert(input,'Pass the path to a checkpoint QA clip JSON file')
const {from,to,sha256}=JSON.parse(readFileSync(input))
const log=readFileSync(join(dirname(input),'browser.log'),'utf8')
const index=log.lastIndexOf('Restoring checkpoint ')
assert(index>=0,'No native checkpoint request')
const prefix=log.slice(0,index),restore=log.slice(index)
assert.match(prefix,/Restore check entities=\d+ missing=0 wrongClass=0 renamed=0 errors=0/)
assert.match(restore,/Restore check entities=\d+ missing=0 wrongClass=0 renamed=0 errors=0/)
assert.doesNotMatch(log,/Present \d+, GL [0-9a-f]+|Target incomplete|DX9 (?:fill|copy).*incomplete|RuntimeError|GPU error/i)
for(const state of [from,to]){
  assert(state.game && state.focus && state.hasManual && state.hasCheckpoint)
  assert(state.lastSlot?.ok && state.lastSlot.load && state.lastSlot.checkpoint)
  assert(state.sound.presets.intro>0 && state.sound.errors===0)
  assert.equal(state.phase,'running')
  assert.equal(state.sound.state,'running')
}
for(const k of ['draws','presents','updates'])assert(to[k]>from[k],k)
assert(from.sound.score>0 && to.sound.score>from.sound.score,'No active intro music')
assert(to.sound.late===from.sound.late,'Missed a score buffer')
assert.notDeepEqual(from.camera,to.camera)
console.log('PASS restored cinematic, sound, render and entity checks',sha256)
