// The IDBFS timestamp index lets the launcher show saved slots without
// reading any save contents. CryEngine remains responsible for loading them.
export function slotFromKey(key){
  if(!/^\/crysis\/user\/savegames\/[^/]+\.crysisjmsf$/i.test(key))return
  // Named saves are selected in the native game menu. Exclude them from
  // both the single F5 slot and automatic-checkpoint date in this launcher.
  if(/(?:\/|_)MenuSave-/i.test(key))return
  return /(?:\/|_)browser\.crysisjmsf$/i.test(key)?'resume':'checkpoint'
}
export async function slots(store=globalThis.indexedDB){
  const name='/crysis/user'
  if(!store?.databases)return null
  if(!(await store.databases()).some(row=>row.name===name))return {}
  return new Promise((resolve,reject)=>{
    const req=store.open(name)
    req.onupgradeneeded=()=>req.transaction.abort()
    req.onerror=()=>reject(req.error)
    req.onblocked=()=>resolve(null)
    req.onsuccess=()=>{
      const db=req.result
      try{
        const tx=db.transaction('FILE_DATA','readonly')
        const cursor=tx.objectStore('FILE_DATA').index('timestamp').openKeyCursor(null,'prev')
        let found={}
        tx.oncomplete=()=>resolve(found)
        tx.onabort=()=>reject(tx.error)
        cursor.onsuccess=()=>{
          const c=cursor.result
          if(!c)return
          const id=slotFromKey(c.primaryKey)
          if(id && !found[id])found[id]=c.key
          if(!found.checkpoint || !found.resume)c.continue()
        }
      }catch(error){reject(error)}
      finally{db.close()}
    }
  })
}

export function preferences(query,storage){
  const options=new URLSearchParams(query)
  let fullscreen=false,controller
  try{
    fullscreen=storage?.getItem('crysis.fullscreen')==='true'
    controller=storage?.getItem('crysis.controller')
  }catch{}
  if(!/^(auto|disabled|device:[0-9a-f]{8})$/.test(controller))controller='auto'
  if(options.get('wgGame')==='crysis'){
    const pad=options.get('wgController'),full=options.get('wgFullscreen')
    if(pad==='auto'||pad==='disabled')controller=pad
    if(full==='0'||full==='1')fullscreen=full==='1'
  }
  return {fullscreen,controller}
}

function atlas(){
  // Abstract contour lines for the mission selector. No extra map download.
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  svg.setAttribute('viewBox','0 0 660 600')
  for(const [cx,cy,radius,angle] of [[316,312,211,.54],[548,381,53,2],[133,155,46,-.6],[201,91,24,1]]){
    for(let j=0;j<24;j++){
      const path=document.createElementNS(svg.namespaceURI,'path')
      let d=''
      const t=1-j/25
      for(let p=0;p<220;p++){
        const a=2*Math.PI*p/220
        const r=radius*t*(1+.17*Math.sin(3*a+t+angle-.54)+.084*Math.cos(7*a-2*t+2*angle-1.08)+.048*Math.sin(14*a+3*t)+.04*Math.cos(27*a+t)+.022*Math.sin(37*a))
        const x=.73*r*Math.cos(a),y=1.12*r*Math.sin(a)
        d+=(p?'L':'M')+Math.round(cx+x*Math.cos(angle)-y*Math.sin(angle)-j*1.2)+' '+Math.round(cy+x*Math.sin(angle)+y*Math.cos(angle)-j*1.5)
      }
      path.setAttribute('d',d+'Z')
      path.setAttribute('stroke',j===0?'#90e5ea':j%4?'#4696a5':'#6ac1c6')
      path.setAttribute('stroke-opacity',j===0?'.9':'.54')
      path.setAttribute('fill',j===0?'#23666f77':'none')
      svg.append(path)
    }
  }
  document.querySelector('.map').prepend(svg)
}

export function setupLauncher(){
  const $=s=>document.querySelector(s)
  let storage
  try{storage=localStorage}catch{}
  const {controller,fullscreen}=preferences(location.search,storage)
  const full=$('#startFullscreen')
  full.checked=fullscreen
  full.onchange=()=>{try{storage?.setItem('crysis.fullscreen',String(full.checked))}catch{}}
  $('#keys').onclick=()=>$('#keyHelp').showModal()
  const mode=$('#mode')
  const names={menu:'Main menu',island:'Island',village:'Village',resume:'Manual save',checkpoint:'Checkpoint'}
  const descriptions={
    menu:'Open the original Crysis menu. Choose Single Player for the campaign intro and difficulty settings. Browser saves and settings stay available on pause.',
    island:'Start on Island without the main menu or intro video. Manual saves and automatic checkpoints are separate.',
    village:'Explore Village in daylight. Use Esc to change the time of day. Saves last for this walk only.',
    resume:'Continue from your F5 save in this browser.',
    checkpoint:'Continue from the last automatic checkpoint in this browser.'
  }
  function update(){
    const id=mode.value
    $('#summary').textContent=descriptions[id]
    $('#zone').textContent=names[id]
    $('#launcher').classList.toggle('village',id==='village')
  }
  mode.onchange=update
  update()
  if(matchMedia('(min-width:901px)').matches)atlas()
  slots().then(found=>{
    if(!found)return
    for(const id of ['resume','checkpoint']){
      const option=mode.querySelector('[value='+id+']')
      if(!found[id]){
        option.disabled=true
        option.textContent=names[id]+' · Empty'
      }else{
        const date=new Date(found[id])
        if(Number.isFinite(+date))descriptions[id]+=' Saved '+date.toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})+'.'
      }
    }
    if(mode.selectedOptions[0]?.disabled)mode.value='island'
    update()
  }).catch(()=>{}) // Leave both options usable when the browser cannot enumerate databases.
  return {
    controller,
    async activate(){
      if(!full.checked || document.fullscreenElement)return
      try{await document.documentElement.requestFullscreen()}catch{
        // Folder permission can consume the gesture. The pause menu offers a second chance.
      }
    },
    transition(title,loading=false){
      $('#setup').hidden=true
      $('#launchPhase').textContent=title
      $('#launchPhase').hidden=false
      $('progress').hidden=!loading
      $('#launcher').setAttribute('aria-busy',String(loading))
    }
  }
}
