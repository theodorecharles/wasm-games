// Compare the sunset from the same Village street. The accelerated clock
// should not keep daylight in the sky until the final forced update.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {dirname,join} from 'node:path'

function measure(path){
  const {from,to,key}=JSON.parse(readFileSync(path))
  assert.equal(key,'sky15-21.5')
  assert(Math.abs(to.hour-21.5)<.1)
  assert.equal(from.level,'village')
  const plane=160*90
  const pixels=execFileSync('ffmpeg',['-nostdin','-loglevel','error','-i',path.replace(/\.json$/,'.mp4'),
    '-vf','fps=2,scale=160:90,format=gray','-f','rawvideo','-'],{maxBuffer:4*1024*1024})
  const series=[]
  assert(pixels.length%plane===0 && pixels.length>30*plane)
  for(let i=0;i<pixels.length;i+=plane){
    const frame=pixels.subarray(i,i+plane)
    series.push(frame.reduce((sum,value)=>sum+value,0)/plane)
  }
  const jumps=series.slice(1).map((v,i)=>Math.abs(v-series[i]))
  const endJump=Math.max(...jumps.slice(-5))
  console.log('Village sunset',path.split('/').at(-1),{
    frameSamples:series.length,first:series[0].toFixed(1),last:series.at(-1).toFixed(1),
    largestStep:Math.max(...jumps).toFixed(1),endStep:endJump.toFixed(1)})
  return {camera:from.camera,endJump,range:Math.max(...series)-Math.min(...series)}
}
const [before,after]=process.argv.slice(2)
assert(before&&after,'Pass baseline and retest capture JSON paths')
const a=measure(before),b=measure(after)
assert(Math.hypot(...a.camera.slice(0,3).map((n,i)=>b.camera[i]-n))<1)
assert(Math.hypot(...a.camera.slice(3).map((n,i)=>b.camera[i+3]-n))<.05)
const log=readFileSync(join(dirname(after),'browser.log'),'utf8')
assert.match(log,/Village sky rate [0-9.]+ -> 25/)
assert.match(log.slice(log.lastIndexOf('Village sky rate ')),/Village e_sky_update_rate=0\.12\b/)
assert(b.range>35 && b.endJump<10 && b.endJump<a.endJump/2)
console.log('PASS sunset, reduced final brightness step and restored normal sky update rate')
