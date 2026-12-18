// Runs on the engine worker. CryPak supplies the owner's original HUD movies.
// One WebGL surface receives the display lists, in the order of CE Render calls.
const wheelCommands=new Set([
  'QuickMenuSpeedPreset','QuickMenuStrengthPreset','QuickMenuDefensePreset',
  'QuickMenuDefault','QuickMenuSwitchWeaponAccessories','Cloak'
])
const stats='HUD_AmmoHealthEnergySuit',attachments='HUD_WeaponAccessories'
const pda='HUD_PDA_Map',radar='HUD_RadarCompassStealth',loading='Menus_Loading_MP'
const warning='HUD_ErrorMessages',subtitle='HUD_Subtitle',wheel='HUD_QuickMenu'
// Hiding the status display must leave dialog controls, captions and the
// game's cinematic bars usable. Advance every timeline even when hidden.
const independent=new Set([pda,attachments,warning,wheel,subtitle,'HUD_CineBar'])
const hudCommands=new Map([
  [stats,['soundstart_malfunction']],
  [pda,['MapOpened','menu_highlight','menu_select']],
  ['HUD_Initialize',['StopInitialize']],
  ['HUD_Binoculars',['closeBinoculars']],
  ['HUD_ProgressBar',['hud_download_start','hud_download_loop','hud_download_stop']],
  ['HUD_VehicleHUD',['vehicle_init']],
  ['HUD_ScopeSniper',['law_locking']]
])
const menuEvents=new Set(['UpdateSingleplayerDifficulties','UpdateSaveGames','menu_difficulty',
  'main_highlight','menu_highlight','menu_select','menu_select_dialog','menu_winopen','menu_winclose',
  'main_start','main_open','main_warning_open','main_warning_close','credits_start','credits_stop',
  'menu_checkbox_select','menu_changeSlider','menu_dropdown_select','menu_close','ScreenChange',
  'UpdateCVars','UpdateActionmaps','UpdateHUD','SaveProfile'])
// These match the installed Options timeline and default profile. Do not
// forward arbitrary option names or let desktop video modes resize WebGL.
const switches=new Set(['cl_invertController','i_forcefeedback','cl_invertMouse','g_enableAlternateIronSight','hud_showAllObjectives',
  'hud_subtitles','g_blood','dt_enable'])
const levels=new Set(['s_SFXVolume','s_MusicVolume','s_DialogVolume','cl_bob'])
const colors=new Set(['hud_colorLine','hud_colorOver','hud_colorText'])
function optionValue(name,arg){
  if(switches.has(name)){
    if(arg==='true' || arg==='1')return '1'
    if(arg==='false' || arg==='0')return '0'
    return
  }
  if(!/^\d{1,8}(?:\.\d{1,20})?$/.test(arg))return
  const value=Number(arg)
  if(levels.has(name) && value<=1)return arg
  if(name==='cl_sensitivity' && value>=10 && value<=110)return arg
  if(name==='cl_controllersensitivity' && value>=1 && value<=110)return arg
  if(!Number.isInteger(value))return
  if(colors.has(name) && value<=0xffffff)return arg
  if(name==='hud_crosshair' && value<=7)return arg
  if(name==='SetDifficulty' && value>=1 && value<=4)return arg
}
const resettable=new Set([...switches,...levels,...colors,'cl_sensitivity','cl_controllersensitivity','hud_crosshair','g_difficultyLevel'])
const actionPath='Root.MainMenu.Options.'
function endBinding(entry,send){
  if(!entry.binding)return
  entry.binding=null
  send({binding:false})
}
// CryEngine obtains the selected map name from the current level's XML.
// Resolve just that texture from the user's read-only Game folder. No URL is
// fetched, and the terrain texture archive is never copied into the HUD.
function levelMaps(display,blobs){
  const files=new Map()
  for(const {name,data} of blobs){
    const key=name.toLowerCase()
    if(/^levels\/[a-z0-9_-]+\/[a-z0-9_-]+\.dds$/.test(key))files.set(key,data)
  }
  const reader=new FileReaderSync()
  let current
  return function supply(path,loadingScreen=false){
    if(typeof path!=='string')return
    const key=path.replaceAll('\\','/').replace(/\/+/g,'/').toLowerCase().replace(/^(?:\/crysis\/)?(?:game\/)?/,'')
    const file=files.get(key)
    if(!file)return
    if(loadingScreen || key!==current){
      // Only the largest DXT1 mip is needed. Limit reads before allocating.
      const raw=reader.readAsArrayBuffer(file.slice(0,128+2048*2048/2))
      if(raw.byteLength<128)return
      const meta=new DataView(raw)
      const w=meta.getUint32(16,true),h=meta.getUint32(12,true)
      if(meta.getUint32(0)!==0x44445320 || meta.getUint32(84)!==0x44585431 ||
         w<4 || h<4 || w>2048 || h>2048 || w%4 || h%4 || 128+w*h/2>raw.byteLength)return
      const bytes=new Uint8Array(raw,0,128+w*h/2)
      if(loadingScreen)return {key,bytes}
      display.level_map(key,bytes)
      current=key
    }
    return key
  }
}
export async function createMovies(canvas,send,{hud,label,blobs,pauseScreen,thumbnail,showStatus=true}){
  if(!canvas)return null
  let display
  try {
    const {default:init,Display}=await import('./ce-ui.mjs')
    await init()
    display=new Display(canvas)
    display.localize(label)
  } catch(error){
    console.warn('Original HUD unavailable',error)
    return null
  }
  const movies=new Map()
  // A deliberate hide or unload (cutscenes, suit damage, map changes)
  // never requests a substitute HTML widget. Only failed loads do.
  const missingHud=new Set()
  // Accept only a slot that CryEngine supplied to a currently open game
  // menu. Neither the timeline nor Ruffle receives a file-system handle.
  if(thumbnail && typeof display.thumbnails==='function')display.thumbnails(name=>{
    if(!name.toLowerCase().endsWith('.crysisjmsf'))return
    for(const entry of movies.values()){
      if(!entry.saves)continue
      for(const slot of entry.saves){
        if(slot.toLowerCase()===name.toLowerCase())return thumbnail(slot)
      }
    }
  })
  const supplyMap=levelMaps(display,blobs)
  let bodyFont,sequence=0
  // CryEngine can synchronously emit many progress frames during a single
  // call into Wasm. Retain the real calls and send them to the other event
  // loop, where the artwork can appear while engine loading is in progress.
  function loadingCall(screen,path,args){
    if(path==='setMapBackground'){
      let image
      try{image=supplyMap(args[0],true)}
      catch(error){console.warn('Level artwork unavailable',error)}
      const labels={}
      for(const key of ['@ui_PRESSANYKEYTOSTARTLEVEL','@ui_menu_LOADING_IN_PROGRESS']){
        const value=label(key)
        if(value)labels[key]=value
      }
      send({loadMovie:{begin:true,...screen,bodyFont,image,labels}})
      screen.sent=true
      return
    }
    if(path==='SetProgress'){
      if(!Number.isFinite(args[0]))return
      const progress=Math.max(0,Math.min(100,Math.floor(args[0])))
      if(progress<=screen.progress)return
      screen.progress=progress
      if(screen.sent)send({loadMovie:{seq:screen.seq,progress}})
    }else if(path==='setLoadingDone'){
      screen.done=true
      if(screen.sent)send({loadMovie:{seq:screen.seq,done:true}})
    }else if(['setText','setLineColor','setTextColor','setOverColor','setBackColor','resetColor'].includes(path)){
      if(path==='setText')args=args.map(s=>typeof s==='string' && s.startsWith('@')?label(s)||s:s)
      screen.settings[path]=args
      if(screen.sent)send({loadMovie:{seq:screen.seq,settings:{[path]:args}}})
    }
  }
  let failed=false,reported='',active=new Set(),rendered=new Set()
  function guard(work){
    if(failed)return
    try{return work()}catch(error){
      // A runtime failure in the optional movie player must not stop the game
      // worker, its game loop or its outstanding save operations.
      failed=true
      console.warn('HUD playback stopped',error)
      send({movieFailure:true})
    }
  }
  canvas.addEventListener('webglcontextlost',()=>{
    if(!failed){failed=true;send({movieFailure:true})}
  })
  function release(id){
    const entry=movies.get(id)
    if(!entry)return
    endBinding(entry,send)
    movies.delete(id)
    if(entry.screen?.sent)send({loadMovie:{seq:entry.screen.seq,end:true}})
    guard(()=>entry.movie.free())
  }
  return {
    get hud(){return !!hud && !failed},
    pauseScreen,
    missing(name){missingHud.add(name)},
    status(enabled){showStatus=!!enabled},
    has(name){return !failed && Array.from(movies.values()).some(entry=>entry.name===name)},
    load(id,name,bytes){
      if(failed)return
      try{
        if(name.startsWith('FrontEnd/') || name==='Menus_Credits'){
          display.child(name,bytes)
          return true
        }
        if(name==='Font_Body'){
          display.body_font(bytes)
          bodyFont=bytes.slice()
          return true
        }
        release(id)
        const movie=display.load(name,bytes)
        missingHud.delete(name)
        const screen=name===loading?{seq:++sequence,bytes:bytes.slice(),settings:{},progress:0}:null
        const entry={movie,name,screen}
        if(name==='Menus_StartMenu' || name==='Menus_IngameMenu'){
          entry.saves=new Set()
          entry.actions=new Set()
          entry.captured=new Set()
        }
        movies.set(id,entry)
        return {width:movie.width,height:movie.height}
      }catch(error){
        console.warn('Cannot load original UI movie',name,error)
        if(error instanceof WebAssembly.RuntimeError){failed=true;send({movieFailure:true})}
      }
    },
    release,
    frame(id,op,value){
      const entry=movies.get(id)
      if(!entry || entry.screen)return
      guard(()=>{
        if(op===0){entry.movie.advance(value);return}
        if(!showStatus && !entry.name.startsWith('Menus_') && !independent.has(entry.name))return
        if(entry.name===subtitle && !entry.caption)return
        // QuickMenu stays registered even while its timeline is hidden.
        if(entry.name===wheel && !entry.movie.action(2,'_visible',[]))return
        entry.movie.render()
        rendered.add(entry.name)
      })
    },
    action(id,kind,path,args){
      const entry=movies.get(id)
      if(!entry || failed)return
      if(entry.screen && kind===0){
        loadingCall(entry.screen,path,args)
        return null
      }
      if(kind===0 && entry.name===subtitle && path==='setText')entry.caption=!!args[0]
      if(kind===0 && entry.actions){
        if(path===actionPath+'setActionmapKey'){
          const action=args[0]+'//'+args[1]
          if(/^(?:default|player|vehicle|landvehicle|seavehicle|vtol|helicopter)\/\/[\w.-]{1,80}$/.test(action))
            entry.actions.add(action)
        }
        if(path==='resetSPGames')entry.saves.clear()
        if(path==='addGameToList' && typeof args[0]==='string'){
          entry.saves.add(args[0])
          // Keep the on-disk namespace out of the game's displayed slot name.
          if(typeof args[2]==='string'){
            args[2]=args[2].replace(/^MenuSave-/i,'')
            if(!args[1] || args[1]==='no description' || args[1]==='?')args[1]=args[2]
          }
        }
      }
      if(kind===0 && path==='setMapBackground' && (entry.name===radar || entry.name===pda)){
        try{
          const key=supplyMap(args[0])
          if(!key)return
          args[0]=key
        }catch(error){
          console.warn('Level map unavailable',error)
          return
        }
      }
      if(kind===0 && path==='setMessageText' && entry.name==='HUD_OverlayMessageFading' && typeof args[0]==='string'){
        // Browser crouch alias. Preserve the localized sentence and its layout.
        args[0]=args[0].replace(/\[\s*(?:left\s*|l)?ctrl\s*\]/i,'[ K ]')
      }
      return guard(()=>entry.movie.action(kind,path,args))
    },
    viewport(id,x,y,w,h){
      const entry=movies.get(id)
      if(!entry)return
      if(entry.screen)entry.screen.view=[x,y,w,h]
      else guard(()=>entry.movie.viewport(x,y,w,h))
    },
    cursor(id,button,x,y){guard(()=>movies.get(id)?.movie.cursor(button,x,y))},
    bind(inGame,key){
      const name=inGame?'Menus_IngameMenu':'Menus_StartMenu'
      const entry=Array.from(movies.values()).find(e=>e.name===name)
      if(!entry?.binding)return
      guard(()=>{
        if(key==='escape'){
          entry.movie.action(0,'Root.MainMenu.PressBtnDialog.gotoAndPlay',['close'])
        }else{
          if(!/^[a-z0-9_]{1,31}$/.test(key || '')){
            send({menuAction:'reserved-key'})
            return
          }
          const mapped='@cc_'+key
          entry.captured.add(mapped)
          // The game's own dialog checks for conflicts, tracks pending edits
          // and only issues SetKey when the player applies those edits.
          entry.movie.action(0,actionPath+'updateAction',[...entry.binding.split('//'),mapped])
        }
        endBinding(entry,send)
      })
    },
    input(inGame,{lines,key,shift}){
      const name=inGame?'Menus_IngameMenu':'Menus_StartMenu'
      const entry=Array.from(movies.values()).find(e=>e.name===name)
      if(!entry)return
      guard(()=>{
        if(Number.isFinite(lines))entry.movie.wheel(lines)
        else if(typeof key==='string')entry.movie.input(key,!!shift)
      })
    },
    command(id){
      const entry=movies.get(id)
      if(!entry)return
      return guard(()=>{
        // Only dispatch the original commands used by these specific movies.
        // No ExternalInterface, arbitrary URL navigation or console commands.
        for(let pair;(pair=entry.movie.command());){
          const [name,arg]=pair
          if(entry.actions){
            const main=entry.name==='Menus_StartMenu'
            if(menuEvents.has(name))return [name,'']
            if(name==='RestoreDefaultProfile' && resettable.has(arg))return pair
            const option=optionValue(name,arg)
            if(option!==undefined)return [name,option]
            if(name==='CatchNextInput'){
              if(entry.actions?.has(arg)){
                entry.binding=arg
                send({binding:true})
              }else{
                entry.movie.action(0,'Root.MainMenu.PressBtnDialog.gotoAndPlay',['close'])
                send({menuAction:'unsupported-action'})
              }
              continue
            }
            if(name==='SetKey'){
              const parts=arg.split('//')
              if(parts.length===3 && entry.actions?.has(parts[0]+'//'+parts[1]) &&
                (entry.captured.has(parts[2]) || parts[2]==='key'))return pair
              continue
            }
            if(name==='AutoDetectHardware' || name==='SetTemporaryResolution' || name==='SetVideoMode' ||
               name.startsWith('sys_spec_') || /^r_(Fullscreen|VSync|Gamma|Contrast|Brightness)$/.test(name)){
              if(!entry.videoReported){
                entry.videoReported=true
                send({menuAction:'fixed-video'})
              }
              continue
            }
            if(main && name==='StartSingleplayerGame' && ['Easy','Normal','Realistic','Delta'].includes(arg))return pair
            if(name==='setSaveGameSortMode' && /^[1-5]$/.test(arg))return pair
            if(name==='setSaveGameSortModeUpDown' && /^[01]$/.test(arg))return pair
            if(name==='LoadGame'){
              if(!entry.saves.has(arg) || /[\\/:\0]/.test(arg) || arg.includes('..')){
                send({menuAction:'unavailable'})
                continue
              }
              if(main)return pair
              send({menuAction:'load',slotName:arg})
            }
            if(!main && name==='SaveGame'){
              if(/^[\w-]{1,48}$/.test(arg))send({menuAction:'save',slotName:arg})
              else send({menuAction:'invalid-name'})
            }
            if(!main && name==='Resume')send({menuAction:'resume'})
            if(!main && name==='Restart')send({menuAction:'restart'})
            if(!main && name==='Return')send({menuAction:'return'})
            if(name==='Quit' || name==='Disconnect')send({menuAction:'quit'})
            continue
          }
          // Single-player dialogs only need to dismiss. Do not forward the
          // multiplayer team or spectator actions carried by the same movie.
          if(entry.name===warning && name==='WarningBox')return [name,'']
          if(entry.name===wheel && wheelCommands.has(name)){
            if(name==='QuickMenuSwitchWeaponAccessories' && !Array.from(movies.values()).some(x=>x.name===attachments))continue
            return [name,'']
          }
          if(hudCommands.get(entry.name)?.includes(name))return [name,'']
          if(entry.name===pda && name==='PDA' && ['Open','Close','TabChanged','SelfClose'].includes(arg))return pair
          if(entry.name===attachments && name==='WeaponAccessory' && /^[\w.-]{1,96}\+[\w.-]{0,96}$/.test(arg))return pair
        }
      })
    },
    present(){
      guard(()=>{
        display.present()
        // Sample visibility on the actual render pass, including frames where
        // CE suppresses the crosshair or draws no movies during cinematics.
        const key=[...rendered].sort().join(',')+'|'+[...missingHud].sort().join(',')
        if(key!==reported){
          send({movies:[...rendered],missingHud:[...missingHud]})
          reported=key
        }
        const previous=active
        active=rendered
        rendered=previous
        rendered.clear()
      })
    },
    modal(){return !failed && (active.has(attachments) || active.has(pda) || active.has(warning))}
  }
}
