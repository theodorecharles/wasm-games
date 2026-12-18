// Bridge the shared shell to CryInput. Merge held inputs before forwarding
// edges so an unplugged pad cannot cancel the same key held on a keyboard.
export function gameInput(send,toggleMenu){
  const held=new Map()
  let activePad=null,menuDown=false,dx=0,dy=0
  function edge(owner,code,down,mods=0,unicode=0){
    const sources=held.get(code)||new Set()
    const before=sources.size>0
    if(down)sources.add(owner)
    else sources.delete(owner)
    if(sources.size)held.set(code,sources)
    else held.delete(code)
    if(before===!!sources.size)return
    if(code<0)send({type:'mouse',args:[1,-code,+down,0,0,0]})
    else send({type:'key',key:code,down,mods,unicode})
  }
  // K is unassigned in the installed profile. Deliver the same CryInput
  // key as left control without asking Chrome to handle Ctrl+W.
  function keyboard(event,down){
    const alias=event.code==='KeyK'
    const mods=+event.shiftKey+2*event.ctrlKey+4*event.altKey
    if(alias)edge('crouch-key',17,down,down?mods|2:mods,0)
    else edge('keyboard',event.keyCode,down,mods,event.key.length===1?event.key.charCodeAt(0):0)
  }
  function release(owner){
    for(const [code,sources] of held){
      for(const source of sources)if(!owner || owner===source)edge(source,code,false)
    }
    dx=dy=0
  }
  const move=(x,y)=>send({type:'mouse',args:[2,0,640,360,x,y]})
  function controllerChanged({activeIndex,selection}){
    if(activeIndex!==activePad || selection==='disabled'){
      release('pad')
      menuDown=false
    }
    activePad=activeIndex
  }
  function controllerFrame({actions:a,deltaMs},playable,canPause){
    if(!a)return
    const menu=a.menu>.5
    const pressed=menu && !menuDown
    menuDown=menu
    if(pressed && canPause){release('pad');toggleMenu();return}
    if(!playable){release('pad');return}
    for(const [action,code] of bindings)edge('pad',code,a[action]>.2)
    // The framework normalizes dead zones. Carry fractional pixels across
    // frames so small stick movements remain usable at high refresh rates.
    const dt=Math.min(50,Math.max(0,deltaMs))*.85
    dx+=a.lookX*dt
    dy+=a.lookY*dt
    const x=Math.trunc(dx),y=Math.trunc(dy)
    dx-=x;dy-=y
    if(x || y)move(x,y)
  }
  return {edge,keyboard,release,move,controllerChanged,controllerFrame}
}

// Keep the mission's translation and only replace the conflicting
// keyboard binding in the crouch tutorial. Pad labels are independent.
export function hintText(hint){
  const text=hint?.text?.trim()
  return hint?.id==='@tutorial.crouch'
    ? text?.replace(/\[\s*(?:left\s*|l)?ctrl\s*\]/i,'[ K ]')
    : text
}

const bindings=Object.entries({
  forward:87,backward:83,left:65,right:68,jump:32,crouch:17,sprint:16,
  reload:82,attack:-1,altAttack:-3,melee:86,scoreboard:9,
  previousWeapon:-5,nextWeapon:-4,weapon:49
})

// Gameplay uses the original CXInputDevice. Pass raw standard Gamepad axes
// once, so its own dead zone, sensitivity and response curves stay intact.
// Browser-only screens continue using normalized menu coordinates.
const padButtons=[0x1000,0x2000,0x4000,0x8000,0x100,0x200,0,0,
  0x20,0x10,0x40,0x80,1,2,4,8]
const neutral=[0,0,0,0,0,0,0,0]

export function xinputPacket(pad){
  const axis=i=>Math.round(Math.max(-1,Math.min(1,(pad.axes[i]||0)*(i%2?-1:1)))*32767)
  const trigger=i=>Math.round(Math.max(0,Math.min(1,pad.buttons[i]?.value||0))*255)
  let mask=0
  for(let i=0;i<padButtons.length;i++)if(pad.buttons[i]?.pressed)mask|=padButtons[i]
  return [1,mask,trigger(6),trigger(7),axis(0),axis(1),axis(2),axis(3)]
}

function nativeController({send,state,input,pause}){
  const layout=document.querySelector('#padLayout')
  if(layout){
    try{layout.value=localStorage.getItem('crysis.padLayout')==='keys'?'keys':'native'}catch{}
    const help=()=>{
      document.querySelector('#nativeControls').hidden=layout.value!=='native'
      document.querySelector('#keyControls').hidden=layout.value!=='keys'
    }
    help()
    layout.onchange=()=>{
      help()
      try{localStorage.setItem('crysis.padLayout',layout.value)}catch{}
    }
  }
  let index=null,identity='',generation=0,last=null,actuator=null
  let prevBack=false,prevStart=false,prevB=false,prevA=false,heldA=false
  let modal=false,dx=0,dy=0,blocked=0,leftHeld=false,rightHeld=false
  function stopEffect(){
    if(!actuator)return
    try{actuator.reset?.()?.catch?.(()=>{})}catch{}
    actuator=null
  }
  function feedback({token,low,high,seconds}){
    if(index===null || token!==generation)return
    if(!low && !high){stopEffect();return}
    if(!last?.[0] || state.paused || state.pausePending || document.hidden || !document.hasFocus())return
    try{
      const pad=navigator.getGamepads?.()[index]
      if(!pad?.connected || pad.id!==identity || pad.mapping!=='standard')return
      const motor=pad.vibrationActuator
      if(!motor?.playEffect)return
      actuator=motor
      // A bounded effect also ends if the game thread stalls during a load.
      const duration=Math.min(2000,Math.max(16,Math.round(1000*seconds)||100))
      motor.playEffect('dual-rumble',{startDelay:0,duration,strongMagnitude:low,weakMagnitude:high})
        ?.catch?.(()=>{})
    }catch{} // No feedback device is required to play.
  }
  function packet(args){
    if(last && args.every((v,i)=>v===last[i]))return
    last=args
    send({type:'xinput',token:generation,args})
  }
  function clearCursor(){
    if(modal)input.release('pad')
    modal=false
    dx=dy=0
  }
  function suspend(){
    clearCursor()
    if(index!==null)packet(neutral)
    stopEffect()
  }
  function detach(){
    if(index===null)return
    clearCursor()
    stopEffect()
    packet([-1,0,0,0,0,0,0,0])
    index=null
    last=null
    prevBack=prevStart=prevA=prevB=heldA=leftHeld=rightHeld=false
    blocked=0
  }
  function changed({activeIndex,selection}){
    if(activeIndex!==index || selection==='disabled')detach()
  }
  function frame({gamepad:pad,actions:a,deltaMs},consumed){
    if(!state.padReady || layout?.value==='keys' || pad?.mapping!=='standard'){
      detach()
      return false
    }
    if(index!==pad.index || identity!==pad.id){
      detach()
      input.release('pad')
      generation++
      index=pad.index
      identity=pad.id
    }
    const down=i=>!!pad.buttons[i]?.pressed
    const back=down(8) && !prevBack,start=down(9) && !prevStart
    const cancel=down(1) && !prevB,select=down(0) && !prevA
    prevBack=down(8);prevStart=down(9);prevA=down(0);prevB=down(1)
    const args=xinputPacket(pad)
    // Consume the entire press that closed a screen, including the release.
    // A held Start, for instance, must not reopen the map after resuming.
    blocked&=args[1]
    if(args[2]<=30)leftHeld=false
    if(args[3]<=30)rightHeld=false
    if(!prevA)heldA=false
    function consume(mask=0xffff){
      blocked|=args[1]&mask
      leftHeld=args[2]>30
      rightHeld=args[3]>30
    }
    const live=state.phase==='running' && !state.waitingStart && !state.pausePending && !state.loadingSlot
    if(!live || state.paused){
      consume()
      suspend()
      if(live && !state.binding && (start || back))pause(false)
      return true
    }
    const cursor=!state.movieFailure && state.movies?.some(n=>n==='HUD_PDA_Map' || n==='HUD_WeaponAccessories' || n==='HUD_ErrorMessages')
    if(consumed){consume();suspend();return true}
    if(!state.control){
      clearCursor()
      consume(0xffef)
      if(back){suspend();pause(true);return true}
      if(state.countdown>0 && select)send({type:'recover'})
      // CHUD skips a skippable cutscene on release of the original Start.
      if(state.countdown>0 || state.recovered===false)packet(neutral)
      else packet([1,args[1]&~blocked&0x10,0,0,0,0,0,0])
      return true
    }
    if(cursor){
      consume()
      packet(neutral)
      if(!modal){modal=true;heldA=prevA && !select}
      if(cancel || back || start){
        clearCursor()
        send({type:'hud-back'})
        return true
      }
      // The Linux target has no desktop hardware mouse. Move the same
      // in-game pointer that the locked mouse uses for the map and equipment.
      const ms=Math.min(50,Math.max(0,deltaMs))
      dx+=a.lookX*ms
      dy+=a.lookY*ms
      const x=Math.trunc(dx),y=Math.trunc(dy)
      dx-=x;dy-=y
      if(x || y)input.move(x,y)
      input.edge('pad',-1,prevA && !heldA)
      input.edge('pad',-4,down(5))
      input.edge('pad',-5,down(4))
      return true
    }
    if(modal)clearCursor()
    args[1]&=~blocked
    if(leftHeld)args[2]=0
    if(rightHeld)args[3]=0
    packet(args)
    return true
  }
  return {frame,changed,suspend,feedback}
}

export function engineState(s){
  if(s.phase==='error')return 'crashed'
  if(s.phase==='waiting' || s.phase==='ended')return 'launcher'
  if(s.phase==='menu')return s.intro?'loading':'menu'
  if(s.waitingStart || s.phase!=='running' || !s.updates || !s.draws || !s.presents)return 'loading'
  if(s.paused || s.pausePending)return 'paused'
  if(!s.control || s.loadingSlot)return 'loading'
  return 'gameplay'
}

export function installFramework({canvas,state,send,pause,start,controllerSelect,controller}){
  const framework=globalThis.WasmGameFramework
  if(!framework)throw Error('WASM Game Framework is unavailable. Reload the launcher to try again.')
  const input=gameInput(send,()=>pause(!state.paused))
  const pad=nativeController({send,state,input,pause})
  const config={canvas,launcher:'#launcher',runtime:'#menuPointer',displayMode:'16:9',syncBackbuffer:false,
    pointerLock:true,menuCursor:'browser',desktopNotice:false,controller:{mode:'wasdMouse'}}
  config.controller.defaultSelection=controller||'auto'
  // The shell positions the cursor in the fitted game area. Send the same
  // absolute CryEngine coordinates as the mouse, including drag and release.
  let shell,continueDown=false,selectDown=false,backDown=false
  let x=640,y=360,drag=false,consumeSelect=false,consumeBack=false,padIndex=null
  const point=event=>send({type:'menu-pointer',event,x:Math.floor(x),y:Math.floor(y)})
  function cancelDrag(){
    if(drag){
      send({type:'menu-pointer',event:0,x:-1,y:-1})
      send({type:'menu-pointer',event:2,x:-1,y:-1})
      drag=false
    }
    shell?.setControllerCursor(null)
  }
  function menuFrame({actions:a,deltaMs}){
    if(!a)return false
    const select=a.jump>.5,back=a.crouch>.5
    const click=select && !selectDown,escape=back && !backDown
    selectDown=select
    backDown=back
    if(!select)consumeSelect=false
    if(!back)consumeBack=false
    const active=state.nativePause || state.phase==='menu'
    if(active || state.waitingStart){
      if(select)consumeSelect=true
      if(back)consumeBack=true
    }
    if(!active || state.pausePending || state.waitingStart || state.intro || state.binding){
      if(drag)cancelDrag()
      if(state.phase==='menu' && state.intro && (click || escape))send({type:'menu-skip'})
      if(state.binding && escape)send({type:'menu-input',binding:27})
      return consumeSelect || consumeBack
    }
    if(escape){
      cancelDrag()
      send({type:'menu-input',navKey:27})
      return true
    }
    const vx=a.lookX || a.right-a.left,vy=a.lookY || a.backward-a.forward
    if(vx || vy || click || (drag && !select)){
      const ms=Math.min(50,Math.max(0,deltaMs))
      x=Math.min(1279,Math.max(0,x+ms*vx))
      y=Math.min(719,Math.max(0,y+ms*vy))
      if(shell?.setControllerCursor({normalizedX:x/1280,normalizedY:y/720})){
        point(0)
        if(click){point(1);drag=true}
        if(drag && !select){point(2);drag=false}
      }else if(drag)cancelDrag()
    }
    return true
  }
  const adapter=Object.freeze({
    start,readEngineState:()=>engineState(state),
    captureLost:()=>pause(true),
    controllerFrame:detail=>{
      const down=detail.actions?.jump>.5 || detail.actions?.menu>.5
      if(state.waitingStart && continueDown && !down)send({type:'level-enter'})
      continueDown=down
      const consumed=menuFrame(detail)
      if(pad.frame(detail,consumed))return
      input.controllerFrame(detail,!consumed && engineState(state)==='gameplay',
        state.phase==='running' && !state.waitingStart && !state.pausePending)
    },
    controllerChanged:detail=>{
      if(padIndex!==detail.activeIndex || detail.selection==='disabled'){
        cancelDrag()
        selectDown=backDown=continueDown=consumeSelect=consumeBack=false
      }
      padIndex=detail.activeIndex
      pad.changed(detail)
      input.controllerChanged(detail)
    },
    pointerMove:detail=>{
      if(detail.captured && engineState(state)==='gameplay')input.move(detail.movementX,detail.movementY)
    }
  })
  framework.validateAdapterContract(config,adapter)
  // Pointer events report the first button down and the last one up. Use
  // mouse events for every button edge, including a middle-button release
  // while another button stays held. Reserve the lock-acquiring click.
  let acquiring=false
  canvas.addEventListener('pointerdown',event=>{
    if(event.button===0)acquiring=document.pointerLockElement!==canvas
  })
  canvas.addEventListener('mousedown',event=>{
    if(event.button<0 || event.button>2 || (event.button===0 && acquiring))return
    if(document.pointerLockElement===canvas && engineState(state)==='gameplay'){
      if(event.button===1)event.preventDefault()
      input.edge('mouse',-1-event.button,true)
    }
  })
  canvas.addEventListener('auxclick',event=>{if(event.button===1)event.preventDefault()})
  window.addEventListener('mouseup',event=>{
    if(event.button===0)acquiring=false
    if(event.button>=0 && event.button<=2)input.edge('mouse',-1-event.button,false)
  })
  canvas.addEventListener('pointercancel',()=>{acquiring=false;input.release('mouse')})
  canvas.addEventListener('wheel',event=>{
    event.preventDefault()
    if(!event.deltaY || engineState(state)!=='gameplay' || !shell.inputCaptured())return
    const code=event.deltaY<0?-4:-5
    input.edge('mouse',code,true)
    input.edge('mouse',code,false)
  },{passive:false})
  canvas.addEventListener('contextmenu',event=>event.preventDefault())
  shell=framework.configure({...config,
    controllerSelect,controllerRow:'#controllerRow',
    engineState:adapter.readEngineState(),readEngineState:adapter.readEngineState,
    onPointerMove:adapter.pointerMove,onCaptureLost:adapter.captureLost,
    onControllerFrame:adapter.controllerFrame,onControllerChange:adapter.controllerChanged,
    onInputCaptureChange:value=>{state.captured=value},
    shouldCapture:event=>event?.button==null || event.button===0
  })
  controllerSelect.addEventListener('change',()=>{
    try{localStorage.setItem('crysis.controller',controllerSelect.value)}catch{}
  })
  function sync(){
    const next=adapter.readEngineState()
    state.engineState=next
    if(shell.engineState()!==next){
      if(next!=='gameplay'){pad.suspend();input.release()}
      if(next!=='menu' && next!=='paused')cancelDrag()
      shell.setEngineState(next)
    }
  }
  state.framework=framework.version
  sync()
  return {input,sync,adapter,shell,feedback:pad.feedback}
}
