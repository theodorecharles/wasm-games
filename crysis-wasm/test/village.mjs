// Validate real Village walks and clock transitions, using the foreground
// harness's camera and CryEngine time-of-day samples. Keep recordings local.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {dirname,join} from 'node:path'
assert(process.argv.length>2,'Pass at least one Village recording JSON path')
for(const path of process.argv.slice(2)){
  const {from,to,progress,key,sha256}=JSON.parse(readFileSync(path))
  assert(from.game && to.game && from.focus && to.focus)
  const {streams}=JSON.parse(execFileSync('ffprobe',['-v','error','-show_entries',
    'stream=codec_type,codec_name,width,height,duration','-of','json',path.replace(/\.json$/,'.mp4')]))
  const video=streams.find(s=>s.codec_type==='video')
  const audio=streams.find(s=>s.codec_type==='audio')
  assert.deepEqual([video?.width,video?.height],[1280,720])
  assert.equal(video.codec_name,'h264')
  assert.equal(audio?.codec_name,'aac')
  const duration=(progress.at(-1).time-progress[0].time)/1000
  assert(Math.abs(Number(video.duration)-duration)<1 && Math.abs(Number(audio.duration)-duration)<1,
    'The video and sound must both cover the recorded action')
  for(const state of [from,to]){
    assert.equal(state.level,'village')
    assert.deepEqual(state.canvas,[1280,720])
    assert.equal(state.phase,'running')
    assert.equal(state.sound.state,'running')
    assert.equal(state.sound.errors,0)
    assert(state.control && !state.paused && state.hud.hp>0)
    assert(state.camera[1]>1300,'Still outside town')
  }
  for(const counter of ['updates','draws','presents'])assert(to[counter]>from[counter])
  const log=readFileSync(join(dirname(path),'browser.log'),'utf8')
  assert.match(log,/Level village loading time/i)
  assert.match(log,/DX9 device 1280x720 .*result 00000000/)
  assert.match(log,/WebGL drawing buffer 1280x720/)
  assert.match(log,/Village scenery mode: ignore player 1/)
  assert.doesNotMatch(log,/Present \d+, GL [0-9a-f]+|Target incomplete|DX9 (?:fill|copy).*incomplete|RuntimeError|GPU error/i)
  const distance=Math.hypot(...to.camera.slice(0,3).map((n,i)=>n-from.camera[i]))
  assert(progress.length>10 && progress.every(s=>s.control && s.hp>0))
  const cycle=key.match(/^sky([\d.]+)-([\d.]+)$/)
  if(cycle){
    const [start,end]=cycle.slice(1).map(Number)
    const span=end>=start?end-start:end+24-start
    assert(Math.abs(from.hour-start)<.1 && Math.abs(to.hour-end%24)<.1)
    for(const {position} of progress){
      assert(Math.hypot(...position.map((n,i)=>n-from.camera[i]))<.5,'Viewpoint moved while the clock advanced')
    }
    const hours=progress.map(s=>s.hour)
    assert(hours.every(Number.isFinite))
    assert(new Set(hours).size>=15)
    let wraps=0
    const steps=hours.map((h,i)=>{
      if(i && h<hours[i-1]-12)wraps++
      return h+wraps*24
    })
    if(end===24 || end<start)assert.equal(wraps,1)
    else assert.equal(wraps,0)
    const labeled=progress.filter(s=>s.clock)
    if(end===24 || labeled.length){
      assert(new Set(labeled.map(s=>s.clock)).size>=15)
      for(const {hour,clock} of labeled){
        const mins=Math.round(hour*60)%1440
        const format=n=>String(n).padStart(2,'0')
        assert.equal(clock,format(Math.floor(mins/60))+':'+format(mins%60))
      }
    }
    assert(steps.every((t,i)=>!i || t>=steps[i-1]-.05))
    assert(steps.at(-1)-steps[0]>span*.8)
  }else{
    assert(distance>2 && to.sound.played>from.sound.played)
    assert(progress.every(s=>s.hour>=7 && s.hour<=17))
  }
  console.log('PASS Village',key,sha256.slice(0,12),'hour',from.hour,'to',to.hour,
    'movement',distance.toFixed(2),'m','frames',to.presents-from.presents)
}
