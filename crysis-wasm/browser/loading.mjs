// Loading may block the engine worker for several seconds. Play the original
// menu timeline on the document's animation clock using CryEngine's live
// progress callbacks, chosen level image, localized labels and menu colors.
export function loadingScreen(canvas,button){
  let current,displayPromise,raf,waiting=false,broken=false
  const updateButton=()=>{button.hidden=!waiting || !canvas.hidden}
  function hide(){
    cancelAnimationFrame(raf)
    const old=current
    current=null
    canvas.hidden=true
    updateButton()
    if(old?.movie && !broken)old.movie.free()
  }
  function failed(error){
    broken=true
    hide()
    console.warn('Level screen unavailable',error)
  }
  canvas.addEventListener('webglcontextlost',()=>failed('WebGL context lost'))
  async function display(){
    const {default:init,Display}=await import('./ce-ui.mjs')
    await init()
    const surface=canvas.transferControlToOffscreen()
    surface.addEventListener('webglcontextlost',()=>failed('WebGL context lost'))
    return new Display(surface)
  }
  async function open(screen){
    displayPromise??=display()
    const ui=await displayPromise
    if(current!==screen || broken)return
    const {bodyFont,labels,image,bytes,view}=screen
    ui.localize(key=>labels[key])
    if(bodyFont)ui.body_font(bodyFont)
    if(image)ui.level_map(image.key,image.bytes)
    const movie=screen.movie=ui.load('Menus_Loading_MP',bytes)
    if(view)movie.viewport(...view)
    else movie.viewport(0,0,1280,720)
    const invoke=(path,...args)=>movie.action(0,path,args)
    function options(){
      for(const [path,args] of Object.entries(screen.settings))invoke(path,...args)
      screen.settings={}
    }
    options()
    if(image)invoke('setMapBackground',image.key)
    screen.bytes=screen.image=screen.bodyFont=null
    let previous=performance.now(),progress=-1,done=false
    function frame(now){
      if(current!==screen || broken)return
      try{
        options()
        if(!done && screen.progress!==progress){
          progress=screen.progress
          invoke('SetProgress',progress)
        }
        if(!done && screen.done){
          done=true
          invoke('setLoadingDone')
        }
        movie.advance(Math.min(.1,(now-previous)/1000))
        previous=now
        movie.render()
        ui.present()
        canvas.hidden=false
        updateButton()
        raf=requestAnimationFrame(frame)
      }catch(error){failed(error)}
    }
    raf=requestAnimationFrame(frame)
  }
  return {
    message(msg){
      if(broken)return
      if(msg.begin){
        hide()
        current=msg
        void open(msg).catch(failed)
        return
      }
      if(current?.seq!==msg.seq)return
      if(msg.end){hide();return}
      if(msg.done)current.done=true
      if(msg.progress!=null)current.progress=msg.progress
      if(msg.settings)Object.assign(current.settings,msg.settings)
    },
    waiting(value){waiting=value;updateButton()},
    hide
  }
}
