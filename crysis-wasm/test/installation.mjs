import assert from 'node:assert/strict'
import {readdirSync,statSync} from 'node:fs'
import {join} from 'node:path'
import {readDirectory,selectedFiles} from '../browser/installation.mjs'

const root=process.env.CRYSIS_GAME
const files=[]
function directory(path,relative='Game'){
  const entries=readdirSync(path,{withFileTypes:true}).map(entry=>{
    const child=join(path,entry.name),name=relative+'/'+entry.name
    if(entry.isDirectory())return directory(child,name)
    const data={size:statSync(child).size,webkitRelativePath:name}
    files.push(data)
    return {name:entry.name,kind:'file',getFile:async()=>data}
  })
  return {kind:'directory',name:relative.split('/').at(-1),values:()=>entries.values(),
    async queryPermission(options){assert.deepEqual(options,{mode:'read'});return 'granted'}}
}
const folder=directory(root)
const blobs=await readDirectory(folder)
assert.equal(blobs.length,files.length)
assert.deepEqual(blobs,selectedFiles(files))
assert(blobs.every(({name,data})=>data.webkitRelativePath==='Game/'+name))
const sample=files[0]
for(const path of ['Game','Game/../x','Game//abc','Parent/Game/GameData.pak','Game/a\\b']){
  assert.throws(()=>selectedFiles([...files,{...sample,webkitRelativePath:path}]))
}
assert.throws(()=>selectedFiles([...files,sample]),/Duplicate/)
assert.throws(()=>selectedFiles(files.filter(f=>!f.webkitRelativePath.endsWith('/level.pak'))),/level.pak/)
await assert.rejects(readDirectory({...folder,name:'Levels'}),/Game folder/)
await assert.rejects(readDirectory({...folder,kind:'file'}),/directory/)
let attempted=false
const ask={...folder,queryPermission:async()=>'prompt',requestPermission:async options=>{
  attempted=true
  assert.deepEqual(options,{mode:'read'})
  return 'granted'
}}
assert.deepEqual(await readDirectory(ask),blobs)
assert(attempted)
await assert.rejects(readDirectory({...ask,requestPermission:async()=>'denied',
  values(){throw Error('read without permission')}}),/Read access/)
console.log('PASS',blobs.length,'local files, folder and one-time selection, missing data, denied access and renewal')
