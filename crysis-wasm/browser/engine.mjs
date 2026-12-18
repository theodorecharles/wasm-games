import {missingCampaignFiles,checkRelease} from './installation.mjs'
import {soundEvents} from './sound-events.mjs'
import {createMovies} from './movies.mjs'
import {createCinema} from './cinema.mjs'
import {cacheReads} from './asset-cache.mjs'
import {compiler} from './shader-compiler.mjs'
import createCompiler from './hlsl.mjs'
import initialize from './crysis.mjs'
let m,stageAudio,movies,focused=true,updates=0,stopped=false
let cinema,menuMode=false,front=false,nativePause=false,lastMenuFrame=0,waitingStart=false
const send=data=>self.postMessage(data)
let returning=false,loadingLevel=false,levelError='',levelChanged=false,allowFront=false
// Called synchronously by CryAction before it discards the player’s world.
// Defer UI changes and native calls until serialization has unwound.
let missingLevels,loadProblem='',lostWorld=false
function canLoadLevel(name,registered){
  const level=name.split(/[\\/]/).pop().toLowerCase()
  const missing=missingLevels.get(level)
  if(registered && !missing)return true
  loadProblem=missing?'Missing or empty '+missing+'. Repair the Game folder and reopen Crysis.':
    level?'CryEngine could not find '+level.slice(0,80)+'. Check your Game folder.':
      'The save has no mission information. Choose another save.'
  return false
}
function onLoadFailed(destroyed){
  if(destroyed){
    lostWorld=true
    levelError||='Unable to restore this mission. Choose another save.'
  }else loadProblem||='CryEngine could not load this save. Choose another save.'
}
function takeProblem(){
  const message=loadProblem
  loadProblem=''
  return message
}
let padToken=null
function padPause(){
  if(padToken!==null && !stopped && !paused && !front && !waitingStart && !loadingLevel && !returning)
    send({padPause:true})
}
function padVibration(low,high,seconds){
  if(padToken!==null && !stopped)send({padFeedback:{token:padToken,low,high,seconds}})
}
let lastSubtitle=-1,awaitingCamera=false
function onLevel(event,name){
  const mapName=String(name).split(/[\\/]/).pop().slice(0,80)
  loadingLevel=event===0
  if(event<0){
    levelError=(event===-1?'Map not found':'Could not load map')+(mapName?' · '+mapName:'')
    return
  }
  if(event===0){
    levelError=''
    levelChanged=true
    awaitingCamera=true
    if(m)m.hudHint=m.hudSnapshot=null
    send({phase:'loading-map',mapName,control:false,hud:null,status:mapName?'Loading '+mapName+'…':'Loading the campaign…'})
  }
}
function syncMenuSettings(){
  const value=m._ce_menu_subtitles()
  if(value>=0 && value!==lastSubtitle){
    lastSubtitle=value
    send({menuSubtitles:!!value})
  }
}
const repeated=new Map()
// Report actual CryEngine milestones while the worker is busy in WASM.
// Later saves and level loads can repeat these messages out of order.
const startupStages=[
  ['CE2 Init Shaders','Preparing system shaders…'],
  ['CE2 Initializing Animation System','Initializing animation…'],
  ['CE2 ===== Loading terrain','Reading terrain…'],
  ['CE2 ===== Loading vegetation','Loading vegetation and buildings…'],
  ['CE2 Loading Particle Library: breakable_objects','Loading level effects…'],
  ['CE2 Loading Character ','Loading characters…'],
  ['CE2 Checkpoint DeleteDynamicEntities','Restoring the mission state…'],
  ['CE2   Precaching PrecacheCamera','Preparing views of the level…'],
  ['CE2 -- Precaching textures','Loading textures…'],
  ['CE2 Precaching textures done','Starting the first frame…']
]
let stageIndex=0,begin=0,archiveStats,firstFrame=false
function engineLog(text) {
  if(!firstFrame && typeof text==='string'){
    for(let i=stageIndex;i<startupStages.length;i++){
      const [prefix,status]=startupStages[i]
      if(!text.startsWith(prefix))continue
      stageIndex=i+1
      send({status,step:stageIndex+2})
      break
    }
  }
  const label=String(text).match(/DrawIndexedPrimitive error|DrawPrimitive error|locomotion group|Failed to load animation CAF|asset for animation-name|Invalid animation|Animation not found|Failed to load texture|File not found/)?.[0]
  if(label){
    let n=(repeated.get(label)||0)+1
    repeated.set(label,n)
    if(n>2 && n%1000)return
  }
  console.warn(text)
}
function logTail(){
  try { return m.FS.readFile('/crysis/Game.log',{encoding:'utf8'}).split('\n').filter(t=>/D3D|Direct3D|error:|device|initializ|DXUT|memory|capabilit|adapter|video|driver/i.test(t)).slice(0,42).join('\n') }catch{return ''}
}
function fail(e){
  if(stopped){console.error(e.stack || String(e));return}
  stopped=true
  console.error(e.stack || e,logTail())
  send({error:String(e),stack:String(e.stack||e).slice(0,900)})
}
let userMount,village=false,skyTransition,heldHour
function adjustSky({from,to,seconds}){
  if(!village || !m || !Number.isFinite(from) || !Number.isFinite(to) ||
    !Number.isFinite(seconds) || from<0 || from>=24 || to<0 || to>24 || seconds<0 || seconds>120)return
  heldHour=from
  skyTransition=seconds>0?{from,to,seconds,elapsed:0,previous:performance.now()}:null
  m._ce_village_hour(from,1)
}
function tickSky(){
  if(!skyTransition){
    if(heldHour!==undefined && !paused && Math.abs(m._ce_village_hour(-1,0)-heldHour)>.001)
      m._ce_village_hour(heldHour,0)
    return
  }
  const step=skyTransition,now=performance.now()
  if(!paused)step.elapsed+=(now-step.previous)/1000
  step.previous=now
  if(paused)return
  const progress=Math.min(1,step.elapsed/step.seconds)
  const delta=step.to>=step.from?step.to-step.from:step.to+24-step.from
  heldHour=(step.from+delta*progress)%24
  m._ce_village_hour(heldHour,progress===1?1:2)
  if(progress===1)skyTransition=null
}
// Two IDBFS mirrors must not reconcile the same campaign at once. A stale
// tab can otherwise interpret a newer tab's checkpoints as deleted files.
// The browser releases the lock on worker termination, including tab close.
let releaseProfile
async function openProfile(){
  if(!navigator.locks?.request)return
  await new Promise((resolve,reject)=>{
    navigator.locks.request('crysis:/crysis/user',{mode:'exclusive',ifAvailable:true},lock=>{
      if(!lock){
        reject(Error('This campaign profile is in use in another tab. Close that game before starting a second campaign.'))
        return
      }
      return new Promise(release=>{releaseProfile=release;resolve()})
    }).catch(reject)
  })
}

let writeQueue=Promise.resolve()
async function persistProfile(){
  // Wait for Emscripten's automatic writes, then perform an explicit sync.
  // IDBFS's automatic completion callback alone doesn't report quota errors.
  const until=performance.now()+15000
  while(userMount?.idbPersistState){
    if(performance.now()>until)throw Error('Timed out writing the local profile')
    await new Promise(resolve=>setTimeout(resolve,10))
  }
  await new Promise((resolve,reject)=>m.FS.syncfs(false,e=>e?reject(e):resolve()))
}
function flushUserFiles(){
  if(village)return Promise.resolve()
  const next=writeQueue.then(persistProfile)
  // Keep the chain usable after a failed write. Let callers wait on their
  // own result, including writes queued during a previous IndexedDB commit.
  writeQueue=next.then(()=>send({profileWrite:'stored'}),error=>{
    console.error('Local profile write',error)
    send({profileWrite:'failed',quota:error?.name==='QuotaExceededError'})
  })
  return next
}
function checkpointWritten(ok){
  // This callback comes from inside CCryAction. Finish the game frame before
  // touching the filesystem. Quicksaves and named saves flush in their handler.
  if(village || stopped)return
  if(!ok){send({checkpointFailed:true});return}
  queueMicrotask(async()=>{
    if(stopped)return
    try{
      await flushUserFiles()
      if(!stopped)send({hasCheckpoint:true,checkpointStored:true})
    }catch{} // The serialized writer already published the storage warning.
  })
}
function hasManualSlot(){
  const root='/crysis/user'
  const folder=m.FS.readdir(root).find(name=>name.toLowerCase()==='savegames')
  if(!folder)return false
  const path=root+'/'+folder
  return m.FS.readdir(path).some(name=>!/(?:^|_)MenuSave-/i.test(name) &&
    /(?:^|_)browser\.crysisjmsf$/i.test(name) && m.FS.stat(path+'/'+name).size>0)
}
let retryExit=false,displayLost=false
function onDisplayLost(){
  if(displayLost)return
  displayLost=true
  // The D3D objects belong to the lost context. Stop the frame loop
  // immediately and retain MEMFS until even a retried save is durable.
  if(!stopped)void exitGame()
}
async function exitGame(){
  if(stopped && !retryExit)return
  stopped=true
  retryExit=false
  send({phase:'exiting',displayLost,status:displayLost?'Graphics context lost. Closing the session…':'Closing the game…'})
  // A quota failure must leave MEMFS alive, even when native shutdown has
  // already run. Retrying then only has to persist the final profile.
  try{await flushUserFiles()}catch{retryExit=true;return}
  if(!nativeClosed && !displayLost){
    try{m._ce_shutdown();nativeClosed=true;cinema?.close()}
    catch(e){send({error:'Could not finish closing the game. '+String(e)});return}
    try{await flushUserFiles()}catch{retryExit=true;return}
  }
  releaseProfile?.()
  if(displayLost){
    if(!nativeClosed)cinema?.close()
    send({phase:'ended',displayLost,status:village
      ?'Graphics context lost. Restart the Village walk.'
      :'Graphics context lost. Your profile is saved. Restart to load your last save or checkpoint.'})
    return
  }
  send({phase:'ended',status:village?'Village walk closed. Temporary saves discarded.':'Game closed. Your local profile is saved.'})
}
let nativeClosed=false
let pendingRestore=null
function sample(){
  if(!m._ce_menu_screen(5,0))return
  const pos=m._ce_camera()>>2
  if(!pos)return
  const camera=Array.from(m.HEAPF32.subarray(pos,pos+6),x=>+x.toFixed(3))
  const draws=m._ce_draws(),presents=m._ce_presents()
  if(!updates || !draws || !presents)return
  awaitingCamera=false
  const control=!!m._ce_read_hud()
  if(!firstFrame){
    firstFrame=true
    // Keep direct launches fast. Enable the front end once a direct mission
    // has started so Return, subsequent maps and the ending can use it too.
    if(allowFront)menuMode=m.menuMode=true
    if(village)adjustSky({from:11,to:11,seconds:0})
    console.log('First engine frame',JSON.stringify({workerMs:Math.round(performance.now()-begin),camera,...archiveStats}))
  }
  const hour=village?m._ce_village_hour(-1,0):undefined
  send({phase:'running',updates,draws,presents,camera,control,hud:m.hudSnapshot,hour,timeLapse:!!skyTransition})
  if(pendingRestore){
    send({countdown:-1})
    send(pendingRestore)
    pendingRestore=null
  }
}
let musicGeneration=0,musicInFlight=0,nextMusic=0,scoreActive=false,paused=false
function music(){
  if(!stageAudio || performance.now()<nextMusic)return
  // Keep cues responsive while idle. Build a reserve once a pattern has
  // started so first-use shader compilation cannot starve the music output.
  while(musicInFlight<(scoreActive?24:3)){
    const ptr=m._ce_music()
    if(!ptr){nextMusic=performance.now()+80;break}
    const pcm=new Int16Array(m.HEAPF32.buffer,ptr+4,4410).slice()
    scoreActive=pcm.some(v=>v!==0)
    self.postMessage({music:{generation:musicGeneration,gain:m.HEAPF32[ptr>>>2],pcm}},[pcm.buffer])
    musicInFlight++
  }
}
let lastCountdown=-1,recoverNow=false
function resetMissionState(){
  modalCursor=null
  buttonInMenu=false
  m._ce_reset_recovery()
  lastCountdown=-1
  recoverNow=false
  send({resetMusic:true})
  musicInFlight=nextMusic=0
  scoreActive=false
  ++musicGeneration
  send({countdown:-1})
}
function resetAfterLoad(result){
  m._ce_wait_for_view()
  pendingRestore=result
  resetMissionState()
  if(paused)m._ce_pause(1)
}
function checkRecovery(){
  const tick=m._ce_recovery_tick()
  const countdown=recoverNow && tick>0?0:tick
  recoverNow=false
  // A failed load stays on screen until a manual restore or a live player.
  if(countdown===lastCountdown || (lastCountdown===0 && countdown>0))return false
  lastCountdown=countdown
  send({countdown})
  if(countdown!==0)return false
  // Never replace the world from inside a running game update.
  const ok=!!m._ce_latest_save()
  if(ok)resetAfterLoad({recovered:true})
  else send({recovered:false})
  return ok
}
// The game owns the equipment menu and PDA. Supply its hardware cursor on a
// pointer-locked canvas without escaping to the browser's pause dialog.
let modalCursor=null,buttonInMenu=false
function movieMouse([kind,button,pressed,,dx,dy]){
  if(kind===1 && button===1 && !pressed && buttonInMenu){
    buttonInMenu=false
    if(modalCursor)m._ce_hud_cursor(...modalCursor,2)
    return true
  }
  if(!modalCursor || paused)return false
  if(kind===2){
    modalCursor[0]=Math.max(0,Math.min(1279,modalCursor[0]+dx))
    modalCursor[1]=Math.max(0,Math.min(719,modalCursor[1]+dy))
    send({cursor:modalCursor})
    // A map drag needs both the Flash cursor and the relative CryInput axis.
    return m._ce_hud_cursor(...modalCursor,0)===1
  }
  if(kind===1 && button===1 && pressed){
    buttonInMenu=!!m._ce_hud_cursor(...modalCursor,1)
    return buttonInMenu
  }
  return false
}
function closePauseScreen(){
  if(!nativePause)return
  nativePause=false
  m._ce_menu_screen(2,0)
  movies.present()
}
function enterFront(){
  returning=false
  front=true
  waitingStart=loadingLevel=levelChanged=awaitingCamera=false
  nativePause=paused=false
  pendingRestore=null
  updates=0
  firstFrame=false
  m.hudHint=m.hudSnapshot=null
  m._ce_wait_for_view()
  resetMissionState()
  send({phase:'menu',status:'Crysis main menu',levelError,updates:0,control:false,hud:null})
  levelError=''
}
function navigate(restart){
  if(!paused || !nativePause || village || !allowFront || !m._ce_menu_navigate(+restart)){
    send({navigationFailed:restart?'The opening save for this mission is unavailable.':'Unable to leave this mission.'})
    return
  }
  paused=nativePause=false
  returning=!restart
  send({missionChange:restart?'restart':'return'})
  resetMissionState()
}
function recoverMenu(){
  if(!lostWorld)return false
  lostWorld=false
  if(!menuMode)throw Error(levelError)
  if(!m._ce_front_status())m._ce_menu_screen(8,0)
  if(m._ce_front_status()!==1 || !movies.has('Menus_StartMenu'))throw Error(levelError)
  enterFront()
  self.requestAnimationFrame(update)
  return true
}
function update(){
  try {
    if(stopped || recoverMenu())return
    if(village)tickSky()
    if(paused){
      if(nativePause){
        const now=performance.now()
        m._ce_menu_screen(0,Math.min(.1,(now-lastMenuFrame)/1000))
        lastMenuFrame=now
        syncMenuSettings()
        movies.present()
      }
      self.requestAnimationFrame(update)
      return
    }
    const active=m._ce_update(+focused)
    if(recoverMenu())return
    if(loadProblem)send({loadProblem:takeProblem()})
    if(!active){
      if(levelError)throw Error(levelError)
      void exitGame()
      return
    }
    movies?.present()
    if(levelChanged){
      levelChanged=false
      resetMissionState()
    }
    if(menuMode){
      const menuStatus=m._ce_front_status()
      if(menuStatus && (!front || levelError)){
        if(menuStatus<0 || !movies.has('Menus_StartMenu')){
          if(levelError)throw Error(levelError)
          void exitGame()
          return
        }
        enterFront()
      }
      if(front)syncMenuSettings()
    }
    if(levelError)throw Error(levelError+'. Reopen the launcher and check the linked Game folder.')
    if(returning || loadingLevel){
      music()
      self.requestAnimationFrame(update)
      return
    }
    if(menuMode){
      const waiting=!!m._ce_menu_screen(6,0)
      if(waiting!==waitingStart){
        waitingStart=waiting
        send({waitingStart})
      }
      if(waiting){
        music()
        self.requestAnimationFrame(update)
        return
      }
    }
    if(front){
      if(!m._ce_menu_screen(5,0)){
        music()
        self.requestAnimationFrame(update)
        return
      }
      front=false
      send({phase:'loading-map',status:'Starting the campaign…'})
    }
    if(movies?.modal()){
      if(!modalCursor){
        modalCursor=[640,360]
        m._ce_hud_cursor(...modalCursor,0)
        send({cursor:modalCursor})
      }
    }else modalCursor=null
    if(!pendingRestore)checkRecovery()
    if(recoverMenu())return
    music()
    if(++updates<=5 || !firstFrame || awaitingCamera || pendingRestore || updates%15===0)sample()
    self.requestAnimationFrame(update)
  } catch(e){fail(e)}
}
self.onmessage=async({data})=>{
  if(data.type==='retry-profile'){
    if(retryExit){await exitGame();return}
    if(!stopped && m && userMount){
      try{
        await flushUserFiles()
        if(!stopped)send({slotsUpdated:true,hasManual:hasManualSlot(),hasCheckpoint:!!m._ce_checkpoint(0)})
      }catch{} // A failed retry keeps the profile and retry action available.
    }
    return
  }
  if(stopped)return
  if(data.type==='exit'){if(m && (updates || front))await exitGame();return}
  if(data.type==='xinput'){
    const args=data.args
    if(!m?._ce_gamepad || args?.length!==8 || !args.every(Number.isInteger))return
    padToken=args[0]<0?null:data.token
    if(args[0]>0 && (!focused || paused || front || waitingStart || loadingLevel || returning))
      m._ce_gamepad(0,0,0,0,0,0,0,0)
    else m._ce_gamepad(...args)
    return
  }
  if(data.type==='hud-back'){
    if(m && modalCursor && !paused && !front && !waitingStart && !loadingLevel && !returning)
      m._ce_hud_back()
    return
  }
  if(data.type==='level-enter'){
    if(m && menuMode && waitingStart)m._ce_menu_screen(7,0)
    return
  }
  if(data.type==='menu-navigate'){
    try{navigate(data.action==='restart')}catch(error){fail(error)}
    return
  }
  if(data.type==='menu-input'){
    if(waitingStart || !(nativePause || front))return
    try{
      if(Number.isInteger(data.binding)){
        // K shares the left Ctrl action. Reject browser-only shortcuts.
        const key=m.ccall('ce_binding_name','string',['number'],[data.binding===75?17:data.binding])
        movies?.bind(nativePause,key)
      }else if(data.navKey){
        if(!m._ce_menu_key(+nativePause,data.navKey) && data.navKey===27 && nativePause)
          send({menuAction:'resume'})
      }else movies?.input(nativePause,data)
    }catch(error){fail(error)}
    return
  }
  if(data.type==='menu-pointer'){
    if(m && (front || nativePause))m._ce_menu_pointer(data.x,data.y,data.event)
    return
  }
  if(data.type==='menu-start' || data.type==='menu-skip'){
    if(front && m)m._ce_menu_screen(data.type==='menu-start'?4:3,0)
    return
  }
  if(data.type==='browser-options'){
    if(paused && nativePause){
      closePauseScreen()
      send({paused:true,nativePause:false,confirmQuit:!!data.quit,hasCheckpoint:!!m._ce_checkpoint(0)})
    }
    return
  }
  if(data.type==='music-ended'){
    if(data.generation===musicGeneration)musicInFlight=Math.max(0,musicInFlight-1)
    return
  }
  if(data.type==='sound-ended'){stageAudio?.finished(data.id);return}
  if(data.type==='pause'){
    if(!m || stopped || !updates || waitingStart || front || loadingLevel || returning)return
    try{
      if(!data.value)closePauseScreen()
      const result=m._ce_pause(+data.value)
      if(result<0)throw Error('Pause unavailable')
      paused=!!result
      if(skyTransition)skyTransition.previous=performance.now()
      if(paused && movies?.pauseScreen && !nativePause){
        nativePause=!!m._ce_menu_screen(1,0) && movies.has('Menus_IngameMenu')
        if(!nativePause)m._ce_menu_screen(2,0)
        lastMenuFrame=performance.now()
      }
      send(paused?{paused,nativePause,hasCheckpoint:!!m._ce_checkpoint(0)}:{paused,nativePause})
    }catch(e){fail(e)}
    return
  }
  if(data.type==='hour'){adjustSky(data);return}
  if(data.type==='position'){
    if(village && data.xyz?.length===3 && data.xyz.every(Number.isFinite)){
      const ok=m._ce_village_position(...data.xyz)
      console.log('Village walk start',ok,...data.xyz)
    }
    return
  }
  if(data.type==='subtitles'){
    if(m && !stopped){
      m._ce_subtitles(+data.value,0)
      lastSubtitle=+data.value
    }
    return
  }
  if(data.type==='status'){
    movies?.status(data.value)
    return
  }
  if(data.type==='display'){if(m && !stopped)m._ce_display(+data.value);return}
  if(data.type==='recover'){
    if(m && !paused && lastCountdown>0)recoverNow=true
    return
  }
  if(data.type==='slot'){
    if(!m || stopped || !updates)return
    if(waitingStart || front || loadingLevel || returning){
      send({slotResult:{ok:false,load:data.load}})
      return
    }
    try {
      const checkpoint=!!(data.load && data.checkpoint)
      const named=typeof data.slotName==='string'
      const ok=named?!!m.ccall('ce_menu_slot','number',['string','number'],[data.slotName,+data.load])
        :checkpoint?!!m._ce_checkpoint(1):!!m._ce_manual_slot(+data.load)
      if(ok && !data.load){
        try{await flushUserFiles()}
        catch(e){
          console.error('Manual save',e)
          send({slotResult:{ok:false,load:false,persistenceError:true}})
          return
        }
      }
      if(lostWorld)return // enterFront clears pending slot controls
      const result={slotResult:{ok,load:data.load,checkpoint,named,problem:takeProblem()},hasManual:hasManualSlot(),hasCheckpoint:!!m._ce_checkpoint(0)}
      if(ok && data.load)resetAfterLoad(result)
      else send(result)
    }catch(e){fail(e)}
    return
  }
  if(data.type==='key'){
    m?._ce_key(data.key,+data.down)
    return m?._ce_event(0,data.key,+data.down,data.mods||0,data.unicode||0,0)
  }
  if(data.type==='mouse'){
    if(!movieMouse(data.args))m?._ce_event(...data.args)
    return
  }
  if(data.type==='focus'){focused=true;cinema?.focus(true);return}
  if(data.type==='blur'){
    focused=false
    cinema?.focus(false)
    if(m)for(let v=0;v<256;v++)m._ce_key(v,0)
    return
  }
  try {
    village=!!data.village
    begin=performance.now()
    const captured=new Set()
    const capture=(bytes,entry,profile,error)=>{
      const key=entry+'.'+profile+'.'+(/RuntimeError/.test(error)?'trap':'error')
      if(captured.has(key) || captured.size>=20 || bytes.length>350000)return
      captured.add(key)
      send({compilerCase:{key,source:new TextDecoder().decode(new Uint8Array(bytes)),error}})
    }
    const compileShader=await compiler(createCompiler,await (await fetch('./hlsl.wasm')).arrayBuffer(),
      data.captureFailures?capture:undefined)
    if(data.soundIndex)stageAudio=soundEvents(data.soundIndex,send)
    movies=await createMovies(data.movieCanvas,send,{
      hud:!!data.originalHud,showStatus:data.showStatus,blobs:data.blobs,pauseScreen:data.menuMode || (data.originalHud && !village),
      label:key=>m?.ccall('ce_movie_label','string',['string'],[key]) || undefined,
      thumbnail:name=>{
        const ptr=m?.ccall('ce_menu_thumbnail','number',['string'],[name])
        if(!ptr)return
        const bytes=m.HEAPF32.buffer
        const header=new DataView(bytes,ptr,4)
        const w=header.getUint16(0,true),h=header.getUint16(2,true)
        if(!w || !h || w>512 || h>288)return
        return new Uint8Array(bytes,ptr,4+3*w*h).slice()
      }
    })
    menuMode=!!(data.menuMode && movies)
    allowFront=!!movies?.pauseScreen && !village
    if(data.cinemaCanvas){
      cinema=await createCinema(data.cinemaCanvas,data.blobs,send)
      if(!focused)cinema?.focus(false)
    }
    if(data.movieCanvas && !movies)send({movieFailure:true})
    missingLevels=missingCampaignFiles(data.blobs)
    m=await initialize({compileShader,stageAudio,movies,menuMode,cinema,onLevel,canLoadLevel,onLoadFailed,checkpointWritten,padVibration,padPause,canvas:data.canvas,onAbort:reason=>fail(new Error(String(reason))),print:console.log,printErr:engineLog})
    // A deployment may have switched while the worker was loading the runtime.
    // Check once more before opening any writable profile or starting a mission.
    await checkRelease(data.build)
    m.FS.mkdir('/crysis')
    m.FS.mkdir('/crysis/user')
    // Only user profiles and checkpoints are writable across launches.
    // Restore them before the engine checks for a default profile.
    // The village walk uses a fresh, entirely in-memory profile.
    if(!village){
      await openProfile()
      userMount=m.FS.mount(m.IDBFS,{autoPersist:true},'/crysis/user').mount
      await new Promise((resolve,reject)=>m.FS.syncfs(true,e=>e?reject(e):resolve()))
    }
    const hasManual=hasManualSlot()
    send({hasManual})
    if(data.resume && !hasManual)throw Error('No manual save was found in this Chrome profile. Choose New game to start Island.')
    console.log('Restored user folders',m.FS.readdir('/crysis/user').join(' '))
    m.FS.mkdir('/crysis/Game')
    const io=archiveStats=cacheReads(m.WORKERFS)
    m.FS.mount(m.WORKERFS,{blobs:data.blobs},'/crysis/Game')
    m.FS.chdir('/crysis')
    send({phase:'initializing',step:2,status:'Initializing the original game client…'})
    data.canvas.addEventListener('webglcontextlost',onDisplayLost,{once:true})
    const result=m._ce_initialize()
    console.log('Archive reads',JSON.stringify(io))
    if(result!==1)throw Error('CryEngine startup returned '+result)
    send({padReady:typeof m._ce_gamepad==='function' && typeof m._ce_hud_back==='function'})
    m._ce_display(+data.display)
    lastSubtitle=+data.subtitles
    m._ce_subtitles(lastSubtitle,+data.captureFailures)
    console.log('Local profile folders',m.FS.readdir('/crysis/user').join(' '))
    if(menuMode && movies.has('Menus_StartMenu')){
      enterFront()
      self.requestAnimationFrame(update)
      return
    }
    if(data.menuMode){
      allowFront=false
      send({menuUnavailable:true})
    }
    m.menuMode=menuMode=false
    send({phase:'loading-map',status:data.checkpoint?'Restoring your last checkpoint…':data.resume?'Restoring your save…':village?'Loading Village…':'Loading Island…'})
    if(data.checkpoint){
      if(!m._ce_checkpoint(0))throw Error('No checkpoint was found in this profile. Choose New game to start Island.')
      if(!m._ce_checkpoint(1))throw Error(takeProblem() || levelError || 'Unable to load the last checkpoint. Choose another start mode.')
      send({hasCheckpoint:true})
    }else if(data.resume){
      if(!m._ce_manual_slot(1))throw Error(takeProblem() || levelError || 'Unable to load the local manual save. Choose New game to start Island.')
    }else if(!m._ce_start_level(+village))throw Error('Failed to start the level')
    m._ce_wait_for_view()
    self.requestAnimationFrame(update)
  }catch(e){fail(e)}
}
