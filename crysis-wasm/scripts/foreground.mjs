// Interactive local integration tests. Browser actions require the per-task lock.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {appendFileSync,mkdirSync,readFileSync,statfsSync,writeFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {homedir} from 'node:os'
import {resolve,join} from 'node:path'
import {createInterface} from 'node:readline'
import {selectDisplay,showOnDisplay} from '../../portal2-wasm/scripts/foreground.mjs'
const require=createRequire(import.meta.url)
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || '/usr/lib/node_modules/@playwright/cli/node_modules/playwright')
const lock=join(homedir(),'.local/bin/codex-browser-lock')
function held(who) {
  let owner
  try {execFileSync(lock,['status'])} catch(e) {
    if(e.status!==1 || !e.stdout.toString().startsWith('BUSY: '))throw e
    owner=JSON.parse(e.stdout.toString().slice(6))
  }
  assert(who && owner?.owner===who,'Acquire the browser lock for this test')
  process.kill(owner.pid,0)
}
const label=process.argv[2]
held(label)
process.umask(0o077)
const dir=resolve('.work','qa',String(Date.now()))
const disk=statfsSync('.')
assert(disk.bavail*disk.bsize>250*1024**3)
mkdirSync(dir,{recursive:true})
console.log('Run',dir)
const release=process.env.CE_PREVIEW
if(release)assert(/^ce2-[0-9]+$/.test(release))
let url='http://127.0.0.1:28274/'
const sha256=createHash('sha256').update(readFileSync('.work/runtime/crysis.wasm')).digest('hex')
const display=selectDisplay()
// A dedicated QA profile lets the next foreground launch verify IndexedDB recovery.
const browser=await chromium.launchPersistentContext(resolve('.work',release?'qa-steam-profile':'qa-profile'),{viewport:null,executablePath:'/opt/google/chrome/chrome',headless:false,
  ignoreDefaultArgs:['--mute-audio'],args:['--start-fullscreen','--window-position='+(display.x+100)+','+(display.y+60),
    '--enable-gpu','--use-gl=angle','--use-angle=gl']})
browser.on('close',()=>process.exit(0))
let page=browser.pages()[0]||await browser.newPage()
await showOnDisplay(page,display)
page.setDefaultTimeout(15000)
let count=0
const repeats=new Map()
function log(...parts){
  const text=parts.join(' ')
  const repeated=text.match(/Failed to load animation|asset for animation-name|[Ll]ocalized [Ss]tring|Failed to load file|Missing animation|Unable to find animation|[Ww]arning.*?\[File=/)?.[0]
  if(repeated){
    const key=repeated.slice(0,20),n=(repeats.get(key)||0)+1
    repeats.set(key,n)
    if(n>2 && n%1000!==0)return
  }
  if(++count<18000 || (parts[0]==='error' && count<20000))appendFileSync(join(dir,'browser.log'),text.slice(0,3800)+'\n')
}
page.on('console',m=>log(m.type(),m.text()))
page.on('pageerror',e=>log('error',e.stack||e))
page.on('requestfailed',r=>log('failed',r.url(),r.failure()?.errorText))
const state=()=>page.evaluate(()=>({...window.cryEngineStatus,focus:document.visibilityState==='visible'&&document.hasFocus(),
  sound:window.gameAudioTest?.inspect(),game:!!document.querySelector('section')?.hidden,
  canvas:[document.querySelector('#canvas').width,document.querySelector('#canvas').height]}))
const active=s=>s.focus && s.game && !s.paused && !s.pausePending && s.phase==='running' && s.updates>0 && s.draws>0 && s.presents>0
// Exercise actual browser input through CryInput while recording.
async function movement(key,ms){
  assert(/^(?:[wasdk]|kw|Shift|jump|sprint)$/.test(key))
  const forward=['sprint','jump','kw'].includes(key)
  const button=forward?'w':key
  const modifier=key==='kw'?'k':key==='sprint'?'Shift':null
  if(modifier)await page.keyboard.down(modifier)
  try{
    await page.keyboard.down(button)
    try{
      if(key==='jump'){
        await page.waitForTimeout(260)
        await page.keyboard.press('Space',{delay:160})
        ms=Math.max(0,ms-420)
      }
      await page.waitForTimeout(ms)
    }finally{await page.keyboard.up(button)}
  }finally{if(modifier)await page.keyboard.up(modifier)}
}
const gameFolder=process.env.CRYSIS_GAME||join(homedir(),'wasm-game-data/crysis/Game')
async function readyLauncher(){
  await page.locator('#installation[aria-busy=false]').waitFor({state:'visible'})
  const s=await state()
  assert(s.focus && !s.game && s.phase==='waiting')
}
async function testLink(arg){
  await readyLauncher()
  const play=page.locator('#play')
  if(arg==='drop'){
    // Playwright's Locator.drop does not accept directories. Use Chrome's
    // native drag sequence on this test page for the supplied Game folder.
    const box=await page.locator('#installation').boundingBox()
    const session=await browser.newCDPSession(page)
    try{
      for(const type of ['dragEnter','dragOver','drop']){
        await session.send('Input.dispatchDragEvent',{type,x:box.x+box.width*.5,y:box.y+box.height*.75,
          data:{items:[],files:[gameFolder],dragOperationsMask:3}})
      }
    }finally{await session.detach()}
    await page.waitForFunction(()=>document.querySelector('output').textContent.length>0)
    await readyLauncher()
    const message=await page.locator('output').textContent()
    assert(message.includes('Game folder linked'),message)
    assert(await play.isVisible())
    console.log('Linked',message)
  }else if(arg==='forget'){
    await page.locator('#forget').click()
    await readyLauncher()
    assert(await play.isHidden())
  }else if(arg==='reload' || arg==='empty'){
    await page.reload()
    await readyLauncher()
    assert.equal(await play.isVisible(),arg==='reload')
  }else if(arg==='checkpoint'||arg==='resume'||arg==='island'){
    await page.locator('#mode').selectOption(arg)
    await play.click()
    // Release the shared lock while Chrome asks to renew folder access.
    // A later status check verifies the actual startup.
    await page.waitForTimeout(300)
    if((await state()).phase==='waiting' && await page.locator('#installation').getAttribute('aria-busy')==='false')
      throw Error(await page.locator('output').textContent())
  }else if(arg==='once'){
    await page.locator('#mode').selectOption('checkpoint')
    await page.locator('h1').click()
    await page.locator('input[type=file]').setInputFiles(gameFolder)
  }else throw Error('Unknown launcher test')
  log('Installation',arg,await page.locator('output').textContent())
}
async function command(who,op,arg){
  held(who)
  if(op==='stop'){await browser.close();return}
  if(op==='boot'){
    if(process.env.CE_TEST_PAD==='1')await page.addInitScript(origin=>{
      if(location.href!==origin)return
      let pad=null
      Object.defineProperty(navigator,'getGamepads',{configurable:true,get:()=>()=>[pad]})
      window.simulateGamepad=(x,y,look,menu,connected)=>{
        pad=connected ? {id:'CE2 local QA controller',mapping:'standard',index:0,connected:true,
          axes:[x,y,look,0],buttons:Array.from({length:17},(_,i)=>({pressed:i===9 && menu,value:i===9 && menu?1:0}))} : null
      }
    },url)
    if(release){
      const {previewLaunch}=await import('./preview-test.mjs')
      page=await previewLaunch({browser,page,display,release,dir,log,checkLock:()=>held(who)})
      url=page.url()
      page.on('console',m=>log(m.type(),m.text()))
      page.on('pageerror',e=>log('error',e.stack||e))
      page.on('requestfailed',r=>log('failed',r.url(),r.failure()?.errorText))
    }else{
      await page.goto(url,{waitUntil:'domcontentloaded'})
      assert.equal(page.url(),url)
    }
    if(!release)await page.exposeFunction('collectShaderFailure',data=>{
      if(page.url()!==url || !/^[A-Za-z0-9_]+\.(?:ps|vs)_[a-z0-9_]+\.(?:error|trap)$/.test(data.key))return
      writeFileSync(join(dir,data.key+'.json'),JSON.stringify(data),{flag:'wx'})
    })
    await readyLauncher()
    if(!release && process.env.CE_LAUNCHER!=='1'){
      if(process.env.CE_VILLAGE==='1')await page.locator('#mode').selectOption('village')
      else if(process.env.CE_CHECKPOINT==='1')await page.locator('#mode').selectOption('checkpoint')
      else if(process.env.CE_RESUME==='1')await page.locator('#mode').selectOption('resume')
      await page.locator('h1').click()
      await page.locator('input[type=file]').setInputFiles(gameFolder)
      await page.waitForFunction(()=>['error','ended','running'].includes(window.cryEngineStatus.phase),null,{timeout:4600})
        .catch(()=>log('waiting for startup'))
    }
  }else{
    assert.equal(page.url(),url)
    if(op==='ui'){
      await readyLauncher()
      const {launcherChecks}=await import('./preview-test.mjs')
      await launcherChecks(page,log)
    }else if(op==='link'){
      await testLink(arg)
    }else if(op==='hour' || op==='position'){
      const s=await state()
      assert(active(s) && s.level==='village')
      const args=arg.split(',').map(Number)
      assert(args.every(Number.isFinite))
      if(op==='position'){
        assert(args.length===3 && args.every(x=>x>=0 && x<=4096) && s.control)
        await page.evaluate(xyz=>window.villageTest({type:'position',xyz}),args)
      }else{
        const [from,to=from,seconds=0]=args
        assert(from>=0 && from<24 && to>=0 && to<=24 && seconds>=0 && seconds<=120)
        await page.evaluate(values=>window.villageTest({type:'hour',...values}),{from,to,seconds})
      }
      await page.waitForTimeout(op==='hour'?1100:1800)
    }else if(op==='shoot'){
      assert(/^[a-z0-9-]+$/.test(arg))
      const shot=await state()
      await page.screenshot({path:join(dir,arg+'.jpg'),quality:91})
      if(shot.level==='village' && shot.camera){
        const {updates,level,hour,camera,focus,control,canvas,paused}=shot
        writeFileSync(join(dir,arg+'.view.json'),JSON.stringify({sha256,updates,level,hour,camera,focus,control,canvas,paused}))
      }
    }else if(op==='record'){
      assert(!release,'Recordings use the local QA mixer')
      const [name,time,key]=arg.split(',')
      const lapse=key?.match(/^sky(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$/)
      if(key && !lapse)assert(/^(?:[wasd]|kw|jump|sprint|recover|enter)$/.test(key))
      assert(/^crysis-\d{3}$/.test(name) && Number(name.slice(7))>=228)
      const seconds=Number(time)
      assert(Number.isInteger(seconds) && seconds>=3 && seconds<=45)
      const from=await state()
      assert(active(from),'Waiting for genuine in-game frames')
      if(lapse)assert(from.level==='village' && +lapse[1]<24 && +lapse[2]<=24)
      const recovery=key==='recover' || key==='enter'
      if(recovery)assert(from.countdown>0 && !from.control,'Waiting for a real recovery countdown')
      const out=join(dir,name)
      await page.evaluate(()=>{
        const rows=window.captureProgress=[]
        window.captureSampler=setInterval(()=>{
          const s=window.cryEngineStatus
          rows.push({time:performance.now(),hour:s.hour,clock:document.querySelector("#villageClock:not([hidden])")?.textContent,updates:s.updates,hp:s.hud?.hp,position:s.camera?.slice(0,3),
            countdown:s.countdown,shown:!document.querySelector('#recover').hidden,control:s.control,hint:s.hud?.hint?.id,hintLabel:document.querySelector('#hint:not([hidden])')?.textContent,
            recovered:s.recovered})
        },200)
      })
      let progress,recording=false,video=false
      try {
        if(from.sound){
          await page.evaluate(()=>window.gameAudioTest.record())
          recording=true
        }
        await page.screencast.start({path:out+'.webm',size:{width:1280,height:720},fps:30,quality:90})
        video=true
        if(lapse){
          await page.evaluate(values=>window.villageTest({type:'hour',...values}),
            {from:+lapse[1],to:+lapse[2],seconds:seconds-1.15})
          await page.waitForTimeout(seconds*1000)
        }else if(recovery){
          const end=Date.now()+1000*seconds
          if(key==='enter'){
            await page.waitForTimeout(1200)
            await page.keyboard.press('Enter')
          }
          while(Date.now()<end-1700){
            const s=await state()
            if(s.recovered && s.control && active(s)){
              await movement('w',1250)
              break
            }
            await page.waitForTimeout(150)
          }
          await page.waitForTimeout(Math.max(0,end-Date.now()))
        }else if(key){
          await page.waitForTimeout(750)
          const hold=Math.min(seconds*1000-1500,8000)
          await movement(key,hold)
          await page.waitForTimeout(seconds*1000-750-hold)
        }else await page.waitForTimeout(seconds*1000)
      }finally{
        progress=await page.evaluate(()=>{
          clearInterval(window.captureSampler)
          const rows=window.captureProgress
          delete window.captureSampler
          delete window.captureProgress
          return rows
        })
        try{
          if(video)await page.screencast.stop()
        }finally{
          if(recording){
            const data=await page.evaluate(()=>window.gameAudioTest.stopRecording())
            if(data)writeFileSync(out+'.opus.webm',Buffer.from(data,'base64'),{flag:'wx'})
          }
        }
      }
      const to=await state()
      assert(active(to) && to.presents>from.presents && to.draws>from.draws && to.updates>from.updates)
      writeFileSync(out+'.json',JSON.stringify({from,to,sha256,key,progress}),{flag:'wx'})
    }else if(op==='pad'){
      assert.equal(process.env.CE_TEST_PAD,'1')
      const [x,y,look,menu,on]=arg.split(',').map(Number)
      assert([x,y,look].every(n=>Number.isFinite(n) && Math.abs(n)<=1))
      assert([menu,on].every(n=>n===0||n===1))
      await page.evaluate(values=>window.simulateGamepad(...values),[x,y,look,!!menu,!!on])
      await page.waitForTimeout(340)
    }else if(op==='scenery'){
      const initial=await state()
      assert(initial.paused && initial.focus && initial.level==='village')
      if(!await page.locator('#villageTime').evaluate(el=>el.open))await page.locator('#villageTime summary').click()
      if(arg==='road')await page.locator('#villageRoad').click()
      else{
        assert(['day','evening','night','dawn','dusk','cycle'].includes(arg))
        await page.locator('#skyPreset').selectOption(arg)
        await page.locator('#applyTime').click()
      }
      await page.waitForFunction(n=>!window.cryEngineStatus.paused && window.cryEngineStatus.updates>n,initial.updates)
      log('Scenery menu',arg,'at update',initial.updates)
    }else if(op==='menu'){
      const before=await state()
      assert(before.paused && before.focus && before.game)
      assert(['quit','cancelQuit','endGame','resume','subtitles','status','display','save','restore','checkpoint'].includes(arg))
      await page.locator('#'+arg).click()
      if(arg==='endGame')await page.waitForFunction(()=>['ended','error'].includes(window.cryEngineStatus.phase),null,{timeout:24000})
      if(arg==='resume')await page.waitForFunction(()=>!window.cryEngineStatus.paused)
      if(arg==='save'||arg==='restore'||arg==='checkpoint'){
        await page.waitForFunction(()=>!window.cryEngineStatus.slotPending)
        if(arg!=='save')await page.waitForFunction(n=>window.cryEngineStatus.updates>n,before.updates)
      }
    }else if(op==='retry'){
      assert(['ended','error'].includes((await state()).phase))
      await Promise.all([page.waitForEvent('load'),page.locator('#restart').click()])
      await page.locator('input[type=file]').waitFor({state:'attached'})
      assert.equal((await state()).phase,'waiting')
    }else if(op==='preferences'){
      const current=await state()
      assert(current.focus && current.paused)
      if(arg){
        const level=Number(arg)
        assert(Number.isInteger(level) && level>=0 && level<=100)
        await page.locator('#volume').fill(String(level))
      }
      const options=await page.evaluate(()=>({
        volume:Number(document.querySelector('#volume').value),
        subtitles:document.querySelector('#subtitles').checked,
        status:document.querySelector('#status').checked,
        display:document.querySelector('#display').checked
      }))
      assert(Math.abs((await state()).sound.output-options.volume/100)<.0001)
      console.log('Preferences',JSON.stringify(options))
      writeFileSync(join(dir,'preferences.json'),JSON.stringify(options))
    }else if(op==='profile'){
      assert(active(await state()))
      const summary=await page.evaluate(async()=>{
        const db=await new Promise((resolve,reject)=>{
          const r=indexedDB.open('/crysis/user')
          r.onsuccess=()=>resolve(r.result)
          r.onerror=()=>reject(r.error)
          r.onupgradeneeded=()=>r.transaction.abort()
        })
        try {
          const store=db.transaction('FILE_DATA').objectStore('FILE_DATA')
          return await new Promise((resolve,reject)=>{
            const r=store.openCursor()
            const result={profiles:0,checkpoints:0,bytes:0,manual:0}
            r.onsuccess=()=>{
              const c=r.result
              if(!c)return resolve(result)
              const bytes=c.value.contents?.byteLength||0
              if(bytes && /\/profile\.xml$/i.test(c.key))++result.profiles
              if(bytes && /\.crysisjmsf$/i.test(c.key)){++result.checkpoints;result.bytes+=bytes}
              if(bytes && /browser\.crysisjmsf$/i.test(c.key))result.manual=bytes
              c.continue()
            }
            r.onerror=()=>reject(r.error)
          })
        }finally{db.close()}
      })
      console.log('Storage',JSON.stringify(summary))
      assert(summary.profiles && summary.checkpoints,'Waiting for persistent profile and save')
    }else if(op==='look'){
      assert(active(await state()))
      const [x,y]=arg.split(',').map(Number)
      assert([x,y].every(n=>Number.isInteger(n) && Math.abs(n)<=800))
      if(!await page.evaluate(()=>!!document.pointerLockElement))await page.locator('canvas').click()
      await page.waitForFunction(()=>document.pointerLockElement===document.querySelector('canvas'),null,{timeout:2000})
      try {
        const {x:cx,y:cy}=await page.evaluate(()=>({x:innerWidth/2,y:innerHeight/2}))
        await page.mouse.move(cx+x,cy+y,{steps:20})
        await page.waitForTimeout(300)
      }finally{
        await page.evaluate(()=>document.exitPointerLock())
        await page.locator('#pause').waitFor({state:'visible',timeout:3000})
        await page.locator('#resume').click()
        await page.waitForFunction(()=>!window.cryEngineStatus.paused)
      }
    }else if(op==='walk'){
      assert(active(await state()))
      const [key,seconds]=arg.split(',')
      assert(+seconds>=0.1 && +seconds<=8)
      await movement(key,+seconds*1000)
      await page.waitForTimeout(620)
    }else if(op==='key'){
      assert(/^[a-zA-Z0-9]+$/.test(arg))
      const prev=await state()
      assert(prev.focus && prev.game)
      await page.keyboard.press(arg)
      if(arg==='Escape'){
        await page.waitForFunction(paused=>window.cryEngineStatus.paused!==paused,prev.paused,{timeout:3000})
      }
      if(arg==='F5' || arg==='F9')await page.waitForFunction(
        load=>window.cryEngineStatus.lastSlot?.load===load,arg==='F9',{timeout:8000})
      if(arg==='F9')await page.waitForFunction(n=>window.cryEngineStatus.updates>n,prev.updates)
    }else assert.equal(op,'status')
  }
  const result=await state()
  writeFileSync(join(dir,'latest.json'),JSON.stringify(result))
  console.log('Ready',JSON.stringify(result))
}
async function run(...args){
  try {await command(...args)}catch(e){log(e.stack);console.log('Problem',String(e).slice(0,250))}
}
const lines=createInterface({input:process.stdin,terminal:false})
await run(label,'boot')
for await (const line of lines)await run(...line.trim().split(/ +/))
