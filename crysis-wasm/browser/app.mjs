import {installFramework,hintText} from './framework.mjs'
import {gameMixer} from './mixer.mjs'
import {installControls,checkRelease} from './installation.mjs'
import {setupLauncher} from './launcher.mjs'
import {loadingScreen} from './loading.mjs'
let audio,worker,bridge,loadStarted
let pauseGame=()=>{}
function startAudio(){
  if(['ended','exiting','error'].includes(state.phase))return
  if(!audio)audio=gameMixer(id=>worker?.postMessage({type:'sound-ended',id}))
  audio.unlock()
}
for(const event of ['pointerdown','keydown','click'])window.addEventListener(event,startAudio)
const $=s=>document.querySelector(s)
const installation=$('#installation'), output=$('output'), canvas=$('canvas')
const launcher=setupLauncher()
const cinema=$('#cinema'),menuTools=$('#menuTools')
const levelScreen=loadingScreen($('#levelMovie'),$('#continueLevel'))
function updateMenuTools(){
  const front=state.phase==='menu'
  menuTools.hidden=!front && !state.nativePause
  $('#browserOptions').hidden=!state.nativePause
  $('#fastStart').hidden=!front || state.intro
  $('#skipMovie').hidden=!front || !state.intro
  $('#leaveMenu').hidden=!front || state.intro
}
const movieLayer=$('#ceMovies'),movieOption=$('#originalHUD'),uiPointer=$('#uiPointer')
try{movieOption.checked=localStorage.getItem('crysis.originalHUD')!=='off'}catch{}
movieOption.onchange=()=>{
  try{localStorage.setItem('crysis.originalHUD',movieOption.checked?'on':'off')}catch{}
}
function report(text,error=false){
  output.classList.toggle('error',error)
  output.textContent=text
}
const notice=$('#notice')
let noticeTimer
function notify(text){
  notice.textContent=text
  notice.hidden=false
  clearTimeout(noticeTimer)
  noticeTimer=setTimeout(()=>{notice.hidden=true},3000)
}
const subtitles=$('#subtitles'),playerStatus=$('#status'),hud=$('#hud')
function showStatus(snapshot){
  const active=state.movieFailure?[]:state.movies||[]
  const map=active.includes('HUD_PDA_Map')
  const equipment=active.includes('HUD_WeaponAccessories')
  const warning=active.includes('HUD_ErrorMessages')
  // The movie player independently filters status, menus and subtitles.
  // A timeline that skipped a frame is still the owner of its HUD element.
  movieLayer.hidden=active.length===0
  uiPointer.hidden=state.paused || (!map && !equipment && !warning)
  const original=name=>movieOption.checked && !state.movieFailure && !state.missingHud?.includes(name)
  $('#hud aside').hidden=original('HUD_AmmoHealthEnergySuit')
  hud.hidden=state.phase!=='running' || state.nativePause || map || warning || !snapshot?.visible || !playerStatus.checked
  if(hud.hidden)return
  const clock=$('#villageClock')
  clock.hidden=!state.timeLapse
  if(state.timeLapse){
    const minutes=Math.round(state.hour*60)%1440
    clock.textContent=[Math.floor(minutes/60),minutes%60].map(n=>String(n).padStart(2,'0')).join(':')
  }
  const {hp,hpMax,energy,objective,submerged,hint}=snapshot
  const message=$('#hint')
  const text=hintText(hint)
  message.hidden=original('HUD_OverlayMessageFading') || !text || text.startsWith('@')
  if(!message.hidden){
    const left=hint.x<100
    message.classList.toggle('start',left)
    message.style.left=(left?Math.max(4,hint.x/8):Math.max(31,Math.min(69,hint.x/8)))+'%'
    message.style.top=Math.max(12,Math.min(76,hint.y/5.12))+'%'
    message.style.color='rgb('+[hint.r,hint.g,hint.b].map(x=>Math.round(x*255)).join(',')+')'
    if(message.textContent!==text)message.textContent=text
  }
  for(const [selector,amount] of [['#health',hpMax>0?100*hp/hpMax:0],['#suit',energy]]){
    const row=$(selector)
    row.hidden=selector==='#suit' && amount<0
    const value=Math.max(0,Math.min(100,Math.round(amount)))
    row.querySelector('em').style.transform='scaleX('+value/100+')'
    row.querySelector('span').textContent=value
    row.classList.toggle('low',value<=25)
  }
  $('#depth').hidden=!(submerged>0)
  if(submerged>0)$('#depth').textContent='Submerged · '+Math.floor(submerged)+' s'
  const label=objective?.trim()
  // The game announces objectives and tracks them on its radar and PDA.
  // Retain the HTML objective only for a missing or disabled native HUD.
  const originalObjective=active.includes('HUD_MissionObjectives') ||
    (original('HUD_Messages') && original('HUD_RadarCompassStealth'))
  $('#objective').hidden=originalObjective || !label || label.startsWith('@')
  $('#objective div').textContent=label||''
  const {distance,bearing}=snapshot
  $('#waypoint').hidden=original('HUD_MissionObjective_Icon') || !(distance>0) || !Number.isFinite(bearing)
  if(!$('#waypoint').hidden){
    $('#waypoint svg').style.transform='rotate('+bearing+'rad)'
    $('#waypoint span').textContent=Math.round(distance)+' m'
  }
}
const pauseMenu=$('#pause'),volume=$('#volume'),display=$('#display')
try{
  const prefs=JSON.parse(localStorage.getItem('crysis.preferences')||'{}')
  if(Number.isFinite(prefs.volume))volume.value=prefs.volume
  display.checked=prefs.display===true
  subtitles.checked=prefs.subtitles!==false
  playerStatus.checked=prefs.playerStatus!==false
}catch{}
const showVolume=()=>$('#percent').textContent=volume.value+'%'
showVolume()
function remember(){
  try{localStorage.setItem('crysis.preferences',JSON.stringify({volume:Number(volume.value),display:display.checked,subtitles:subtitles.checked,playerStatus:playerStatus.checked}))}catch{}
}
const state={phase:'waiting',draws:0,presents:0,updates:0,paused:false}
window.cryEngineStatus=state
const profileWarning=$('#profileWarning'),profileRetry=$('#profileRetry')
function placeWarning(){
  // A modal dialog makes the rest of the page inert, including retry buttons.
  if(pauseMenu.open)$('#slotNote').after(profileWarning)
  else document.body.append(profileWarning)
}
function profileWrite(data){
  if(data.profileWrite==='failed'){
    state.profileError=true
    profileRetry.disabled=false
    profileRetry.textContent='Retry save'
    profileWarning.querySelector('span').textContent=data.quota
      ? 'Browser storage is full. Keep this tab open, free space and retry. Clearing site data removes saves.'
      : 'The browser couldn’t store your progress. Keep this tab open, check available storage and retry.'
    placeWarning()
    profileWarning.hidden=false
    if(state.phase==='exiting'){
      report('Waiting to save your profile before closing.')
      profileRetry.focus()
    }
  }else if(state.profileError){
    state.profileError=false
    profileWarning.hidden=true
    if(state.phase!=='exiting')notify('Profile saved to this browser.')
  }
}
profileRetry.onclick=()=>{
  if(!worker || profileRetry.disabled)return
  profileRetry.disabled=true
  profileRetry.textContent='Saving…'
  worker.postMessage({type:'retry-profile'})
}
pauseMenu.addEventListener('close',()=>{if(!profileWarning.hidden)placeWarning()})
$('#restart').onclick=()=>location.reload()
function finish(phase,message) {
  Object.assign(state,{phase,status:message,paused:false,pausePending:false,slotPending:false})
  bridge?.sync()
  if(phase!=='exiting')bridge?.shell.destroy()
  if(pauseMenu.open)pauseMenu.close()
  state.nativePause=false
  state.waitingStart=false
  levelScreen.waiting(false)
  levelScreen.hide()
  state.intro=false
  state.cinemaSeq=null
  audio?.endCinema()
  menuTools.hidden=cinema.hidden=movieLayer.hidden=uiPointer.hidden=hud.hidden=notice.hidden=$('#recover').hidden=true
  launcher.transition(phase==='ended'?'Session complete':phase==='exiting'?'Closing session':'Unable to start')
  $('#launcher').hidden=false
  installation.hidden=$('#mode').hidden=$('#controllerRow').hidden=true
  report(message,phase==='error')
  if(phase==='exiting'){
    if(!profileWarning.hidden)placeWarning()
    return
  }
  profileWarning.hidden=true
  audio?.dispose()
  worker?.terminate()
  $('#restart').hidden=false
  $('#restart').focus()
}
function fail(message) {
  finish('error',message)
  if($('#client').dataset.build)$('#steamLink').hidden=false
  console.error(message)
}
function quitPanel(open){
  $('#quitConfirm').hidden=!open
  $('#quit').hidden=open
  if(open)$('#cancelQuit').focus()
}
function slotControls(){
  const unavailable=state.hud?.canSave===false
  $('#save').disabled=unavailable || !!state.slotPending
  $('#restore').disabled=!state.hasManual || !!state.slotPending
  $('#checkpoint').disabled=!state.hasCheckpoint || !!state.slotPending
  const note=[unavailable && 'Saving is unavailable here.',!state.hasManual && 'No manual save yet.'].filter(Boolean).join(' ')
  $('#slotNote').hidden=!note
  $('#slotNote').textContent=note
}
if(!globalThis.crossOriginIsolated || !canvas.transferControlToOffscreen)
  fail('Open the game in its own tab in desktop Chrome. This page needs browser threads and OffscreenCanvas.')
else if(!globalThis.WebGL2RenderingContext || !globalThis.Worker)
  fail('Enable hardware acceleration and open the game in a browser with WebGL 2.')
async function startClient(blobs){
  if(state.phase!=='waiting')return
  state.phase='loading'
  loadStarted=performance.now()
  state.files=blobs.length
  launcher.transition($('#mode').selectedOptions[0].textContent,true)
  $('progress').value=1
  $('#mode').hidden=true
  report('Opening game files…')
  bridge.sync()
  installation.hidden=$('#controllerRow').hidden=true
  startAudio()
  audio.setVolume(volume.value/100)
  const {build,audioIntegrity}=$('#client').dataset
  await checkRelease(build)
  let soundIndex
  try{
    const response=await fetch('./game-data/files/audio-index',audioIntegrity?{integrity:audioIntegrity}:{})
    if(!response.ok)throw Error('Could not load the audio index')
    const index=await response.json()
    const files=index.files.map(([path,size])=>blobs.find(b=>b.name.toLowerCase()===path.toLowerCase() && b.data.size===size)?.data)
    if(!files.every(Boolean))throw Error('Audio index does not match this installation. Rebuild it for the chosen Game folder.')
    audio.init(files)
    soundIndex=index
    if(window.collectShaderFailure)window.gameAudioTest=audio
  }catch(e){console.warn('Cannot initialize sound',e);notify('Sound data unavailable')}
  worker=new Worker('./engine.mjs',{type:'module',name:'CryEngine'})
  const offscreen=canvas.transferControlToOffscreen()
  const menuMode=state.originalMenu=$('#mode').value==='menu'
  const movieCanvas=movieOption.checked || menuMode?movieLayer.transferControlToOffscreen():null
  const cinemaCanvas=$('#mode').value!=='village'?cinema.transferControlToOffscreen():null
  worker.onerror=e=>fail(e.message || 'Game worker stopped')
  worker.onmessage=({data})=>{
    if(data.phase==='ended' || data.phase==='exiting'){
      if(data.displayLost && data.phase==='exiting')audio?.freeze(true)
      finish(data.phase,data.status)
      if(data.displayLost && data.phase==='ended')launcher.transition('Display interrupted')
      return
    }
    if('padReady' in data){state.padReady=data.padReady;return}
    if(data.padFeedback){bridge.feedback(data.padFeedback);return}
    if(data.padPause){pauseGame(true);return}
    if(data.profileWrite){profileWrite(data);return}
    if(data.loadProblem){notify(data.loadProblem);return}
    if(data.checkpointFailed){notify('CryEngine could not create this checkpoint.');return}
    if(data.phase==='loading-map')state.pausePending=false
    if(data.loadMovie){
      if(data.loadMovie.begin){
        state.phase='loading-map'
        state.waitingStart=false
        levelScreen.waiting(false)
        launcher.transition('Campaign',true)
        $('#launcher').hidden=false
        updateMenuTools()
        bridge.sync()
      }
      levelScreen.message(data.loadMovie)
      return
    }
    if('waitingStart' in data){
      state.waitingStart=data.waitingStart
      if(state.waitingStart)state.pausePending=false
      levelScreen.waiting(state.waitingStart)
      if(!state.waitingStart)levelScreen.hide()
      bridge.sync()
      return
    }
    if(data.menuUnavailable){
      state.originalMenu=false
      notify('Main menu unavailable. Starting Island directly.')
      return
    }
    if('menuSubtitles' in data){
      subtitles.checked=data.menuSubtitles
      remember()
      return
    }
    if('binding' in data){
      state.binding=data.binding
      if(state.binding)canvas.focus()
      return
    }
    if(data.navigationFailed){
      state.pausePending=false
      bridge.sync()
      notify(data.navigationFailed)
      return
    }
    if(data.missionChange){
      const restart=data.missionChange==='restart'
      Object.assign(state,{phase:'loading-map',control:false,paused:false,nativePause:false,
        pausePending:false,binding:false,waitingStart:false,hud:null})
      bridge.sync()
      audio.freeze(false)
      showStatus(null)
      updateMenuTools()
      launcher.transition(restart?'Restart mission':'Crysis main menu',true)
      $('#launcher').hidden=false
      report(restart?'Loading the mission’s opening save…':'Leaving the mission…')
      return
    }
    if(data.menuAction){
      if(data.menuAction==='reserved-key')notify('Choose another key or press Esc to cancel.')
      else if(data.menuAction==='unsupported-action')notify('This action is unavailable in the browser.')
      else if(data.menuAction==='fixed-video')notify('Browser rendering stays at 1280 × 720. Use Saves & settings for fullscreen.')
      else if(data.menuAction==='invalid-name')notify('Use 1–48 letters, numbers, underscores or hyphens.')
      else if(data.menuAction==='unavailable')notify('That save is unavailable. Reopen the list to refresh it.')
      else if(data.menuAction==='resume')pauseGame(false)
      else if(['restart','return'].includes(data.menuAction)){
        if(!state.nativePause || state.pausePending || state.slotPending)return
        state.pausePending=true
        bridge.input.release()
        bridge.sync()
        worker.postMessage({type:'menu-navigate',action:data.menuAction})
      }
      else if(state.nativePause && ['load','save'].includes(data.menuAction)){
        slot(data.menuAction==='load',false,data.slotName)
      }
      else if(state.nativePause)worker.postMessage({type:'browser-options',quit:data.menuAction==='quit'})
      else if(data.menuAction==='quit' && state.phase==='menu')$('#endGame').click()
      return
    }
    if(data.introUnavailable){
      notify('The intro video is unavailable. Continuing to Island.')
      return
    }
    if(data.cinemaSilence){audio.endCinema(data.cinemaSilence);return}
    if(data.cinemaStart){
      if(state.cinemaSeq)audio.endCinema(state.cinemaSeq)
      state.cinemaSeq=data.cinemaStart
      state.intro=data.intro
      bridge.sync()
      cinema.hidden=false
      updateMenuTools()
      return
    }
    if(data.cinemaAudio){
      if(data.cinemaAudio.monitor || data.cinemaAudio.seq===state.cinemaSeq)audio.cinemaAudio(data.cinemaAudio)
      return
    }
    if(data.cinemaEnd){
      if(data.cinemaEnd===state.cinemaSeq){
        audio.endCinema(data.cinemaEnd)
        state.cinemaSeq=null
        cinema.hidden=true
        if(state.intro && state.phase==='menu'){
          state.phase='loading-map'
          launcher.transition('Island',true)
          $('#launcher').hidden=false
          report('Loading Island…')
          bridge.sync()
        }
        state.intro=false
        bridge.sync()
        updateMenuTools()
      }
      return
    }
    if(data.movieFailure || data.movies){
      if(data.movieFailure)state.binding=false
      Object.assign(state,data)
      showStatus(state.hud)
      if(data.movieFailure){
        if(state.nativePause)worker.postMessage({type:'browser-options'})
        notify(state.phase==='menu'?'Menu unavailable. Choose Start Island or exit.':'Original HUD unavailable. Using basic status.')
      }
      return
    }
    if(data.cursor){
      const [x,y]=data.cursor
      uiPointer.style.setProperty('--x',(x*100/1280)+'%')
      uiPointer.style.setProperty('--y',(y*100/720)+'%')
      return
    }
    if('hasManual' in data)state.hasManual=data.hasManual
    if('hasCheckpoint' in data)state.hasCheckpoint=data.hasCheckpoint
    if(data.slotsUpdated || data.checkpointStored){
      slotControls()
      return
    }
    if('countdown' in data){
      const panel=$('#recover')
      state.countdown=data.countdown
      if(data.countdown>0)delete state.recovered
      panel.hidden=data.countdown<0
      panel.querySelector('div').textContent=data.countdown>0?'Loading last save in '+data.countdown+' s':'Loading last save…'
      panel.querySelector('small').hidden=data.countdown<1
      if(!data.resetMusic)return
    }
    if('recovered' in data){
      state.recovered=data.recovered
      if(!data.recovered){
        $('#recover div').textContent='Could not load the last save. Press Esc to choose another save.'
        $('#recover small').hidden=true
      }
      return
    }
    if(data.resetMusic){audio.resetScene();return}
    if(data.music){
      const {generation}=data.music
      audio.music(data.music,()=>worker.postMessage({type:'music-ended',generation}))
      return
    }
    if(data.audio){void audio.handle(data.audio);return}
    if('paused' in data){
      state.pausePending=false
      state.paused=data.paused
      state.nativePause=data.nativePause && !state.movieFailure
      if(data.nativePause && !state.nativePause)worker.postMessage({type:'browser-options'})
      updateMenuTools()
      showStatus(state.hud)
      audio.freeze(state.paused)
      bridge.sync()
      if(state.nativePause){
        if(document.pointerLockElement===canvas)document.exitPointerLock()
        canvas.focus()
      }else if(state.paused){
        quitPanel(false)
        $('#mission').textContent=state.level==='village'?'Village · Temporary session':state.hud?.objective && !state.hud.objective.startsWith('@')?state.hud.objective:'Campaign'
        $('#villageRoad').disabled=!state.control
        slotControls()
        if(!pauseMenu.open)pauseMenu.showModal()
        if(!profileWarning.hidden)placeWarning()
        if(data.confirmQuit)quitPanel(true)
      }else{
        pauseMenu.close()
        canvas.focus()
      }
      return
    }
    if(data.slotResult){
      const {ok,load,checkpoint}=data.slotResult
      state.lastSlot={ok,load,checkpoint:!!checkpoint}
      state.slotPending=state.loadingSlot=false
      bridge.sync()
      slotControls()
      if(data.slotResult.persistenceError)return
      if(data.slotResult.problem){notify(data.slotResult.problem);return}
      if(data.slotResult.named){
        notify(load?(ok?'Game loaded':'Could not load this save'):(ok?'Saved to your profile':'Could not save here'))
        return
      }
      if(checkpoint){notify(ok?'Checkpoint loaded':'Unable to load the last checkpoint');return}
      notify(load?(ok?'Game loaded':'Unable to load the manual save'):(ok?'Game saved':'Cannot save right now'))
      return
    }
    if(data.compilerCase){
      window.collectShaderFailure?.(data.compilerCase)
      return
    }
    if(data.error){state.stack=data.stack;fail(data.error);return}
    if(data.phase==='menu'){
      Object.assign(state,{originalMenu:true,nativePause:false,paused:false,pausePending:false,
        slotPending:false,loadingSlot:false,waitingStart:false,binding:false,mapName:'',countdown:-1})
      levelScreen.waiting(false)
      levelScreen.hide()
      $('#recover').hidden=true
      if(pauseMenu.open)pauseMenu.close()
      audio.freeze(!document.hasFocus())
    }
    Object.assign(state,data)
    bridge.sync()
    if(data.phase==='menu'){
      if(document.pointerLockElement===canvas)document.exitPointerLock()
      showStatus(null)
      if(data.levelError)notify(data.levelError)
      $('#launcher').hidden=true
      canvas.focus()
      updateMenuTools()
    }else if(data.phase==='loading-map' && (state.originalMenu || data.mapName)){
      showStatus(null)
      launcher.transition(data.mapName || 'Campaign',true)
      $('#launcher').hidden=false
      updateMenuTools()
    }
    if(data.hud && state.phase==='running' && state.updates>0)showStatus(data.hud)
    if(state.phase==='running')state.status='Running'
    if(data.status){
      report(data.status)
      if(data.step)$('progress').value=Math.max($('progress').value,data.step)
      if(window.collectShaderFailure)console.log('Launcher',Math.round(performance.now()-loadStarted),data.status)
    }
    if(state.presents>0 && state.draws>0 && state.phase==='running' && !$('section').hidden){
      state.startupMs=Math.round(performance.now()-loadStarted)
      console.log('Game ready',state.startupMs,'ms',state.files,'files')
      $('section').hidden=true
      levelScreen.hide()
      canvas.focus()
    }
  }
  state.phase='loading'
  report('Loading CryEngine 2…')
  const resume=$('#mode').value==='resume',checkpoint=$('#mode').value==='checkpoint'
  const village=$('#mode').value==='village'
  state.level=village?'village':'campaign'
  if(village && window.collectShaderFailure){
    window.villageTest=message=>{
      if(message.type==='hour' || message.type==='position')worker.postMessage(message)
    }
  }
  const transfer=[offscreen,movieCanvas,cinemaCanvas].filter(Boolean)
  worker.postMessage({build,canvas:offscreen,movieCanvas,cinemaCanvas,menuMode,originalHud:movieOption.checked,showStatus:playerStatus.checked,blobs,resume,checkpoint,village,soundIndex,display:display.checked,subtitles:subtitles.checked,captureFailures:typeof window.collectShaderFailure==='function'},transfer)
  const {input:controls}=bridge
  const release=()=>controls.release()
  const pause=pauseGame=value=>{
    if(state.waitingStart || state.pausePending || state.phase!=='running' || !state.updates || state.paused===value)return
    state.pausePending=true
    release()
    bridge.sync()
    worker.postMessage({type:'pause',value})
  }
  const slot=(load,checkpoint=false,slotName)=>{
    if(state.slotPending || state.pausePending || state.phase!=='running' || !state.updates)return
    if((!load && state.hud?.canSave===false) || (load && !slotName && !(checkpoint?state.hasCheckpoint:state.hasManual))){
      state.lastSlot={ok:false,load}
      if(!state.paused || state.nativePause)notify(load?'No manual save yet':'Saving is unavailable at this point')
      return
    }
    if(state.paused)pause(false)
    state.slotPending=true
    state.loadingSlot=load
    if(load)release()
    bridge.sync()
    state.lastSlot=null
    notify(checkpoint?'Loading checkpoint…':load?'Loading game…':'Saving game…')
    worker.postMessage({type:'slot',load,checkpoint,slotName})
  }
  if(village){
    $('#villageTime').hidden=false
    const presets={day:[11,11,0],evening:[17,17,0],night:[22,22,0],
      dawn:[4.75,11,17],dusk:[15,21.5,19],cycle:[0,24,36]}
    $('#applyTime').onclick=()=>{
      const [from,to,seconds]=presets[$('#skyPreset').value]
      worker.postMessage({type:'hour',from,to,seconds})
      pause(false)
    }
    $('#villageRoad').onclick=()=>{
      if(!state.control)return
      worker.postMessage({type:'position',xyz:[1298,1531,106]})
      pause(false)
    }
  }
  $('#skipMovie').onclick=()=>worker.postMessage({type:'menu-skip'})
  $('#fastStart').onclick=()=>worker.postMessage({type:'menu-start'})
  $('#browserOptions').onclick=()=>worker.postMessage({type:'browser-options'})
  $('#leaveMenu').onclick=()=>$('#endGame').click()
  if(movieCanvas){
    canvas.addEventListener('wheel',event=>{
      if((state.phase==='menu' || state.nativePause) && !state.intro && event.deltaY){
        if(state.binding)worker.postMessage({type:'menu-input',binding:event.deltaY<0?-4:-5})
        else worker.postMessage({type:'menu-input',lines:-Math.sign(event.deltaY)*3})
      }
    },{passive:true})
    for(const [type,event] of [['pointermove',0],['pointerdown',1],['pointerup',2],['dblclick',3],['pointercancel',2]]){
      canvas.addEventListener(type,e=>{
        if(!(state.phase==='menu' || state.nativePause) || state.intro || state.pausePending)return
        if(state.binding){
          if(event===1 && e.button>=0 && e.button<=2){
            e.preventDefault()
            worker.postMessage({type:'menu-input',binding:-1-e.button})
          }
          return
        }
        if(event && e.button!==0 && type!=='pointercancel')return
        if(event===1)canvas.setPointerCapture(e.pointerId)
        const rect=canvas.getBoundingClientRect()
        if(!rect.width || !rect.height)return
        const x=Math.floor((e.clientX-rect.left)*1280/rect.width)
        const y=Math.floor((e.clientY-rect.top)*720/rect.height)
        worker.postMessage({type:'menu-pointer',x,y,event})
      })
    }
  }
  $('#resume').onclick=()=>pause(false)
  $('#quit').onclick=()=>quitPanel(true)
  $('#cancelQuit').onclick=()=>{quitPanel(false);$('#resume').focus()}
  $('#endGame').onclick=()=>{
    if(state.slotPending){quitPanel(false);return}
    finish('exiting','Closing the game…')
    worker.postMessage({type:'exit'})
  }
  $('#checkpoint').onclick=()=>slot(true,true)
  $('#restore').onclick=()=>slot(true)
  $('#save').onclick=()=>slot(false)
  $('#fullscreen').onclick=async()=>{
    try{
      if(document.fullscreenElement)await document.exitFullscreen()
      else await document.documentElement.requestFullscreen()
    }catch(e){console.warn('Fullscreen unavailable',String(e))}
  }
  volume.oninput=()=>{audio.setVolume(volume.value/100);showVolume();remember()}
  subtitles.onchange=()=>{worker.postMessage({type:'subtitles',value:subtitles.checked});remember()}
  playerStatus.onchange=()=>{
    worker.postMessage({type:'status',value:playerStatus.checked})
    showStatus(state.hud)
    remember()
  }
  display.onchange=()=>{worker.postMessage({type:'display',value:display.checked});remember()}
  function dismiss(){
    if(state.paused && !$('#quitConfirm').hidden){$('#cancelQuit').click();return}
    pause(!state.paused)
  }
  pauseMenu.oncancel=e=>{e.preventDefault();dismiss()}
  const enterLevel=()=>{
    if(state.waitingStart)worker.postMessage({type:'level-enter'})
  }
  $('#continueLevel').onclick=enterLevel
  window.addEventListener('pointerup',enterLevel)
  for(const type of ['keydown','keyup'])window.addEventListener(type,e=>{
    if(state.waitingStart){
      if(e.ctrlKey || e.metaKey || e.altKey)return
      e.preventDefault()
      if(type==='keyup')enterLevel()
      return
    }
    if(state.phase==='menu' && state.intro && ['Space','Escape'].includes(e.code)){
      e.preventDefault()
      if(type==='keydown' && !e.repeat)$('#skipMovie').click()
      return
    }
    if((state.nativePause || state.phase==='menu') && !state.pausePending && !state.intro && e.target===canvas){
      if(state.binding){
        if(e.metaKey || (e.ctrlKey && e.keyCode!==17) || (e.altKey && e.keyCode!==18))return
        e.preventDefault()
        if(type==='keydown' && !e.repeat){
          if([0,91,92,93,116,120,122,123].includes(e.keyCode))notify('Choose another key or press Esc to cancel.')
          else worker.postMessage({type:'menu-input',binding:e.keyCode})
        }
        return
      }
      if(!e.ctrlKey && !e.metaKey && !e.altKey &&
          (e.code==='Escape' || e.code==='Tab' || (e.code==='Enter' && !state.nativePause))){
        e.preventDefault()
        if(type==='keydown' && !e.repeat)worker.postMessage({type:'menu-input',navKey:e.keyCode})
        return
      }
    }
    if(state.nativePause && !state.pausePending && e.target===canvas){
      const selectAll=(e.ctrlKey || e.metaKey) && e.code==='KeyA'
      if(selectAll || (!e.ctrlKey && !e.metaKey && !e.altKey && (e.key.length===1 ||
        ['ArrowLeft','ArrowRight','Backspace','Delete','Home','End','Enter'].includes(e.key)))){
        e.preventDefault()
        if(type==='keydown')worker.postMessage({type:'menu-input',key:selectAll?'SelectAll':e.key,shift:e.shiftKey})
        return
      }
    }
    if(e.code==='Enter' && state.countdown>0 && !state.paused && !state.pausePending){
      e.preventDefault()
      if(type==='keydown' && !e.repeat)worker.postMessage({type:'recover'})
      return
    }
    if(e.code==='Escape' && state.phase==='running'){
      e.preventDefault()
      if(type==='keydown' && !e.repeat)dismiss()
      return
    }
    if((e.code==='F5' || e.code==='F9') && !e.ctrlKey && !e.metaKey && !e.altKey && state.phase==='running'){
      e.preventDefault()
      if(!e.repeat && type==='keydown')slot(e.code==='F9')
      return
    }
    if(state.phase!=='running' || state.paused || state.pausePending || e.repeat || e.metaKey)return
    if(state.loadingSlot || !state.updates)return
    if(e.code==='KeyK' || e.code==='Space' || e.code==='Tab')e.preventDefault()
    controls.keyboard(e,type==='keydown')
  })
  window.addEventListener('blur',()=>{release();pause(true)})
  for(const type of ['blur','focus'])window.addEventListener(type,()=>{
    if(state.phase==='menu')audio.freeze(type==='blur')
    worker.postMessage({type})
  })
}
if(state.phase==='waiting'){
  try{
    bridge=installFramework({canvas,state,controller:launcher.controller,controllerSelect:$('#controller'),start:startClient,
      send:message=>worker?.postMessage(message),pause:value=>pauseGame(value)})
    installControls({activate:launcher.activate,start:blobs=>bridge.adapter.start(blobs).catch(e=>fail(e.message)),
      waiting:()=>state.phase==='waiting',report})
  }catch(e){fail(e.message)}
}
