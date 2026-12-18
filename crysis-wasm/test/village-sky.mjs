// Paired foreground stills from the road by the excavator at 11 AM.
// Reject the nearly uniform sky seen on the precision regression. Use
// percentiles within a sky-only strip to avoid birds and isolated hot pixels.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {dirname,join,basename} from 'node:path'

function measure(file){
  const log=readFileSync(join(dirname(file),'browser.log'),'utf8')
  assert.match(log,/WebGL drawing buffer 1280x720/)
  assert.match(log,/Village clouds 130, view distance 5000 m/)
  assert.match(log,/Village q_ShaderSky=2\b/)
  assert.match(log,/Village walk start 1 1214\.653 1532\.193 105/)
  const data=execFileSync('ffmpeg',['-nostdin','-v','error','-i',file,'-vf',
    'scale=640:360,format=rgb24','-frames:v','1','-f','rawvideo','-'])
  assert.equal(data.length,640*360*3)
  const red=[],blue=[]
  for(let y=3;y<55;++y)for(let x=65;x<470;++x){
    const k=3*(640*y+x)
    red.push(data[k])
    blue.push(data[k+2]-data[k])
  }
  const p=(series,f)=>series[Math.floor(f*series.length)]
  const sort=(a,b)=>a-b
  red.sort(sort)
  blue.sort(sort)
  const contrast=p(red,.90)-p(red,.10)
  const colorRange=p(blue,.90)-p(blue,.10)
  console.log(basename(file),{contrast,colorRange})
  return {contrast,colorRange}
}
const [before,after]=process.argv.slice(2)
assert(before&&after,'Pass two screenshots of the same view toward the coast')
const old=measure(before),fixed=measure(after)
assert(old.contrast<10 && old.colorRange<10,'Expected the old uniform sky as the baseline')
assert(fixed.contrast>20 && fixed.colorRange>15,'No distinction between clouds and blue sky')
console.log('PASS Village sky contrast from the same coast viewpoint')
