import assert from 'node:assert/strict'
import {readFileSync,openSync,readSync,closeSync} from 'node:fs'
import {join,resolve} from 'node:path'
import {homedir} from 'node:os'
import initialize from '../.work/runtime/codec.mjs'
import {decode} from '../browser/decode.mjs'
import {parameter,voiceMakeup,peakCurve} from '../browser/voice.mjs'
import {soundEvents} from '../browser/sound-events.mjs'
assert.equal(voiceMakeup(0,12,0),1)
assert(Math.abs(voiceMakeup(-20,12,11)-1)<1e-6)
assert(voiceMakeup(-30,12,18)<1.2)
const peaks=peakCurve()
assert.equal(peaks[2048],0)
assert.equal(peaks[3072],.5)
assert(peaks.at(-1)>.8 && peaks.at(-1)<.85)
for(let i=1;i<peaks.length;i++){
  assert(peaks[i]>=peaks[i-1])
  assert.equal(peaks[i]+peaks[peaks.length-1-i],0)
}
const root=process.env.CRYSIS_GAME || join(homedir(),'wasm-game-data/crysis/Game')
const {files,samples,events,dialogue,voices}=JSON.parse(readFileSync('.work/runtime/audio-index.json'))
const sources=files.map(([s])=>openSync(resolve(root,s),'r'))
const codec=await initialize()
const dialog=Object.keys(dialogue).find(k=>k.startsWith('dialog/island/'))
const cave=events['sounds/cutscenes:00_island_intro:island_intro_alien_open_b']
assert(cave && dialog)
const messages=[]
const router=soundEvents({samples,events,dialogue,voices},m=>messages.push(m.audio))
const opening=router.resolve('Sounds/Cutscenes:00_Island_Intro','Island_Intro_Alien_Open_B')
assert(opening)
assert.equal(opening.fields[1],44100)
const speech=router.resolve('Languages/'+dialog+'.mp3','')
assert(speech && speech!==opening)
router.start(1,opening.id,0,0,0,1,1,0)
assert.equal(router.status(1),1)
assert.equal(messages[0].entries[0][0],cave[0][0][0][0][0][0])
router.set(1,2,1)
router.set(1,6,5)
assert.equal(router.time(1),5000)
router.finished(1)
assert.equal(router.status(1),0)
const hum=router.resolve('Sounds/physics:usable_objects','fridge_hum_loop')
assert.equal(hum.fields[6],15)
assert(router.parameter(42,0,hum.id,'distance',-1,15)>=0)
router.start(2,hum.id,0,1,0,1,1,0,42)
assert.equal(messages.at(-1).entries[0][2],0)
router.parameter(42,2,hum.id,'distance',-1,3)
assert(messages.at(-1).value[0]>0)
router.set(0,0,0)
assert.equal(router.status(0),0)
assert(voices.masked && voices.cutscene && voices.player && voices.core && voices.suit)
const effect=router.resolve('Sounds/dialog:dialog','masked')
assert(effect && effect.fields[0]===0 && effect.fields[4]===1)
const masked=router.resolve('Languages/'+dialog+'.mp3','','masked')
assert.notEqual(masked.id,speech.id)
assert.equal(masked.fields[0],speech.fields[0])
router.start(3,masked.id,0,0,0,1,1,0,43)
const voice=messages.at(-1)
assert.equal(voice.preset,'masked')
assert.equal(voice.entries[0][0],dialogue[dialog])
const cutoff=parameter(voice.effects['Lowpass Simple'][0],10,22000,0)
assert(cutoff>8000 && cutoff<16000)
router.parameter(43,3,masked.id,'distance',-1,75)
assert.equal(messages.at(-1).op,8)
assert(parameter(messages.at(-1).value['Lowpass Simple'][0],10,22000,0)<cutoff)
assert(messages.at(-2).value[0]<voice.entries[0][2])
router.finished(3)
const ids=process.argv.includes('--all')?samples.keys():[cave[0][0][0][0][0][0],dialogue[dialog],
  ...['ima','mpeg','pcm'].flatMap(type=>[1,2].map(ch=>samples.findIndex(v=>v[6]===type && v[5]===ch)))]
let count=0,short=0,empty=0
for(const i of ids){
  const entry=samples[i]
  const [f,start,size,frames,rate,channels,format]=entry
  const buffer=Buffer.alloc(size)
  assert.equal(readSync(sources[f],buffer,0,size,start),size)
  try{
    const pcm=decode(codec,entry,buffer)
    if(pcm.length<frames*channels*.98)++short
    if(!process.argv.includes('--all')){
      const peak=pcm.reduce((x,y)=>Math.max(x,Math.abs(y)),0)
      console.log(i,format,pcm.length/channels,frames,rate,channels,peak)
      assert(peak>0)
    }
    ++count
  }catch(e){if(++empty<=8)console.warn('Audio error',i,entry,e.message)}
}
for(const fd of sources)closeSync(fd)
console.log({count,short,empty})
assert(!empty && !short)
