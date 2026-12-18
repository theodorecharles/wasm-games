// Check the initial view of the corrugated gate in the Village daylight test.
// Compare against the original capture before the transient shape disappeared.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {dirname,join,basename} from 'node:path'

function inspect(file){
  const log=readFileSync(join(dirname(file),'browser.log'),'utf8')
  assert.match(log,/Village walk start 1 1298 1531 106/)
  assert.match(log,/Scenery menu road/)
  assert.match(log,/WebGL drawing buffer 1280x720/)
  const data=execFileSync('ffmpeg',['-nostdin','-v','error','-i',file,'-vf',
    'crop=ih*16/9:ih,scale=640:360,format=rgb24','-frames:v','1','-f','rawvideo','-'])
  assert.equal(data.length,640*360*3)
  let green=0
  for(let y=60;y<210;++y)for(let x=402;x<639;++x){
    const k=3*(y*640+x)
    const r=data[k],g=data[k+1],b=data[k+2]
    if(g>r+20 && g>b+32 && b<25)green++
  }
  console.log(basename(file),green,'saturated green pixels in the gate view')
  return green
}
const [before,...after]=process.argv.slice(2)
assert(before && after.length,'Pass a baseline and at least one new view')
assert(inspect(before)>7000,'Expected the original foliage artifact in the baseline')
for(const [index,file] of after.entries()){
  const view=JSON.parse(readFileSync(file.replace(/\.jpg$/,'.view.json')))
  assert(view.level==='village' && view.focus && view.control && !view.paused)
  assert.deepEqual(view.canvas,[1280,720])
  assert(Math.abs(view.hour-11)<.05)
  if(index===0){
    const log=readFileSync(join(dirname(file),'browser.log'),'utf8')
    const starts=[...log.matchAll(/Scenery menu road at update (\d+)/g)].map(match=>Number(match[1]))
    const sinceJump=view.updates-starts.filter(n=>n<=view.updates).at(-1)
    assert(sinceJump>=0 && sinceJump<650,'Capture the initial view before the artifact expires')
  }
  const pose=[1298,1531,106.75,-.531,.847,-.024]
  assert(pose.every((v,i)=>Math.abs(v-view.camera[i])<(i<3 ? .25 : .03)),'Check the gas station camera')
  assert(inspect(file)<300,'Solid green shape still obscures the gate')
}
console.log('PASS Village gas station foliage')
