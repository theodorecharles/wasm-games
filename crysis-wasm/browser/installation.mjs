// package.py stamps the same build into this module, the live document
// and game-data/status. The loopback server has no Steam installation.
const packageBuild=''
export async function checkRelease(expected){
  if(!expected && !packageBuild)return
  const changed='Crysis was updated. Reload the launcher or choose Update in Windows 96 Steam.'
  if(packageBuild!==expected)throw Error(changed)
  let current
  try{
    const response=await fetch('./game-data/status',{cache:'no-store',signal:AbortSignal.timeout(10000)})
    if(!response.ok)throw Error()
    current=await response.json()
  }catch{
    throw Error('Could not reach the Crysis update service. Check the connection and reload the launcher.')
  }
  if(current?.build!==expected)throw Error(changed)
}

// Only the read-only directory handle goes into the launcher database.
// Resolve fresh File objects on each play so updates on disk are visible.
const required=['GameData.pak','ShaderCache.pak','Shaders.pak','Objects.pak',
  'Textures.pak','Animations.pak','Levels/island/level.pak','Levels/island/terraintexture.pak']

// Order follows the NextLevel links in the installed single-player missions.
// Use this list only to diagnose incomplete local installations. The game
// still decides which level to start and when to advance.
const campaign=['island','village','rescue','harbor','tank','mine','core','ice','sphere','ascension','fleet']
export function missingCampaignFiles(blobs){
  const files=new Set(blobs.filter(b=>b.data.size>0).map(b=>b.name.toLowerCase()))
  const missing=new Map()
  for(const level of campaign){
    for(const pack of ['level.pak','terraintexture.pak']){
      const path='Levels/'+level+'/'+pack
      if(files.has(path.toLowerCase()))continue
      missing.set(level,path)
      break
    }
  }
  return missing
}

function checkPart(part){
  if(!part || part==='.' || part==='..' || /[\\/\0]/.test(part))
    throw Error('Invalid file path in the selected folder.')
}
function checkRoot(name){
  if(name?.toLowerCase()!=='game')throw Error('Select the Game folder directly.')
}
function validate(blobs){
  const found=new Map()
  for(const {name,data} of blobs){
    const key=name.toLowerCase()
    if(found.has(key))throw Error('Duplicate game file: '+name)
    found.set(key,data.size)
  }
  const missing=required.filter(name=>!found.get(name.toLowerCase()))
  if(missing.length)throw Error('Missing or empty file: '+missing[0]+'. Check your Game folder.')
  return blobs
}
export function selectedFiles(files){
  return validate(Array.from(files,data=>{
    const [root,...parts]=data.webkitRelativePath.split('/')
    checkRoot(root)
    if(!parts.length)throw Error('Select the Game folder directly.')
    parts.forEach(checkPart)
    return {name:parts.join('/'),data}
  }))
}

export async function readDirectory(handle) {
  if(handle?.kind!=='directory')throw Error('Choose a directory containing the game.')
  checkRoot(handle.name)
  const read={mode:'read'}
  if(await handle.queryPermission(read)!=='granted' &&
     await handle.requestPermission(read)!=='granted')
    throw Error('Read access is needed to play. Link your Game folder again or use it once.')
  const entries=[]
  async function visit(folder,prefix){
    for await(const entry of folder.values()){
      checkPart(entry.name)
      const name=prefix+entry.name
      if(entry.kind==='directory')await visit(entry,name+'/')
      else if(entry.kind==='file')entries.push({name,entry})
    }
  }
  await visit(handle,'')
  const blobs=[]
  // Bound outstanding filesystem requests. The worker reads the contents
  // from disk on demand through WORKERFS, including multi-GB archives.
  for(let i=0;i<entries.length;i+=16){
    blobs.push(...await Promise.all(entries.slice(i,i+16).map(async({name,entry})=>
      ({name,data:await entry.getFile()}))))
  }
  return validate(blobs)
}

export async function linkedFolder(handle){
  const db=await new Promise((resolve,reject)=>{
    const open=indexedDB.open('crysis-local-install',1)
    open.onupgradeneeded=()=>open.result.createObjectStore('folders')
    open.onsuccess=()=>resolve(open.result)
    open.onerror=()=>reject(open.error)
  })
  try{
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction('folders',handle===undefined?'readonly':'readwrite')
      const store=tx.objectStore('folders')
      const request=handle===undefined?store.get('game'):handle===null?store.delete('game'):store.put(handle,'game')
      tx.oncomplete=()=>resolve(request.result)
      tx.onabort=()=>reject(tx.error || Error('Unable to store the Game folder link.'))
    })
  }finally{db.close()}
}

export function installControls({start,report,waiting,activate}){
  const actions=document.querySelector('#installation')
  const input=actions.querySelector('input[type=file]')
  const link=actions.querySelector('#link')
  const play=actions.querySelector('#play')
  const forget=actions.querySelector('#forget')
  const supports=typeof globalThis.showDirectoryPicker==='function'
  let saved,busy=false
  function refresh(){
    play.hidden=forget.hidden=!saved
    link.hidden=!supports
    link.textContent=saved?'Change folder':'Link Game folder'
    actions.classList.toggle('linked',!!saved)
    actions.classList.toggle('once',!supports)
    actions.querySelector('#folderName').textContent=saved?'Game folder linked':'Game files'
    actions.querySelector('#explain').textContent=saved?
      'Files stay on your device. Chrome may ask again for read access.':
      supports?'Link or drop the Game folder from your PC installation. Your files stay on this device.':
      'Choose the Game folder from your PC installation to start. Your files stay on this device.'
    for(const element of actions.querySelectorAll('button,input'))element.disabled=busy
    document.querySelector('#mode').disabled=busy
    actions.setAttribute('aria-busy',String(busy))
  }
  async function run(operation){
    if(!waiting() || busy)return
    busy=true
    refresh()
    report('')
    try{await operation()}
    catch(e){
      if(e.name==='NotAllowedError')report('Chrome needs read access. Link the Game folder again or use it once.',true)
      else if(e.name==='NotFoundError')report('A file moved or was removed. Select your Game folder again.',true)
      else if(e.name!=='AbortError')report(e.message || 'Could not open your Game folder.',true)
    }finally{
      busy=false
      input.value=''
      refresh()
    }
  }
  function check(folder){
    report('Checking the local game files…')
    return readDirectory(folder)
  }
  async function save(folder){
    const blobs=await check(folder)
    await linkedFolder(folder)
    saved=folder
    const missing=missingCampaignFiles(blobs)
    if(missing.size){
      report('Folder linked. The campaign is incomplete. Missing or empty file · '+missing.values().next().value+
        '. You can still play installed missions.',true)
    }else report('Game folder linked · '+blobs.length+' local files. Choose a start mode and press Play.')
  }
  async function playFiles(files){
    const blobs=await files
    if(document.querySelector('#mode').value==='village'){
      const missing=missingCampaignFiles(blobs).get('village')
      if(missing)throw Error('Missing '+missing+'. Choose another mission or check your Game folder.')
    }
    await activate()
    await start(blobs)
  }
  input.onchange=()=>run(()=>playFiles(selectedFiles(input.files)))
  link.onclick=()=>run(async()=>save(await showDirectoryPicker({mode:'read',id:'crysis-game'})))
  play.onclick=()=>run(()=>playFiles(check(saved)))
  forget.onclick=()=>run(async()=>{
    await linkedFolder(null)
    saved=null
    report('Folder link removed. Game files and saves are unchanged.')
  })
  if(supports){
    actions.ondragover=e=>{e.preventDefault();e.dataTransfer.dropEffect='link';actions.classList.add('dragging')}
    actions.ondragleave=e=>{if(!actions.contains(e.relatedTarget))actions.classList.remove('dragging')}
    actions.ondrop=e=>{
      actions.classList.remove('dragging')
      e.preventDefault()
      run(async()=>{
        const items=e.dataTransfer.items
        if(items.length!==1 || !items[0].getAsFileSystemHandle)throw Error('Drop one Game folder here.')
        await save(await items[0].getAsFileSystemHandle())
      })
    }
  }
  refresh()
  if(supports)run(async()=>{
    try{saved=await linkedFolder()}
    catch{report('Folder links are unavailable. You can still choose the folder for one launch.')}
  })
}
