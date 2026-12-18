// Add Crysis to a private copy of the live Windows 96 Steam installation.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {createRequire} from 'node:module'
import {createHash} from 'node:crypto'
import {readFileSync,writeFileSync,mkdirSync,copyFileSync} from 'node:fs'
import {join,dirname,resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
const dev=fileURLToPath(new URL('../../../',import.meta.url))
const desktop=join(dev,'windows-96')
const {gameReady,gameOptions}=createRequire(import.meta.url)(join(desktop,'src/utils/steam-library.js'))
const [base,release,imageId,mode]=process.argv.slice(2)
const refresh=mode==='--refresh'
assert(!mode || refresh)
assert.match(imageId,/^sha256:[a-f0-9]{64}$/)
const read=(root,name)=>JSON.parse(readFileSync(join(root,name)))
const put=(name,value)=>writeFileSync(join(out,name),JSON.stringify(value,null,2)+'\n',{flag:'wx'})
const sha=file=>createHash('sha256').update(readFileSync(file)).digest('hex')
const out=resolve(release,'preview')
mkdirSync(out)
for(const file of ['src/utils/steam-library.js','scripts/build-steam-packages.js','scripts/steam-source-bridge.js','scripts/steam-framework-bridge.js']){
  mkdirSync(dirname(join(out,file)),{recursive:true})
  copyFileSync(join(desktop,file),join(out,file))
}
mkdirSync(join(out,'public/steam'),{recursive:true})
mkdirSync(join(out,'deploy'))
// The package generator also writes the list of scoped workers for nginx.
writeFileSync(join(out,'deploy/router.conf'),'    # BEGIN scoped game worker\n    # END scoped game worker\n')
const library=read(base,'library.json')
const deployment=read(base,'deployment.json')
const inventory=read(base,'game-packages.json')
const id='crysis',path='/crysis/'
const old=structuredClone(inventory.packages.filter(p=>p.id!==id))
for(const entries of [library.games,deployment.ready,inventory.packages]){
  const matches=entries.filter(item=>item.id===id || item.path===path)
  assert.equal(matches.length,refresh?1:0,'Choose the current desktop baseline')
  if(refresh)assert.equal(matches[0].id,id)
}
function install(entries,entry){
  if(refresh)entries[entries.findIndex(item=>item.id===id)]=entry
  else entries.push(entry)
}
if(refresh){
  deployment.release=out.split('/').at(-2)
  deployment.browserGameplayVerified=false
}
const runtime=read(release,'site/wasm-game.json')
const files=read(release,'files.json')
for(const [name,length,digest] of files){
  const file=join(release,'site',name)
  assert.equal(sha(file),digest)
  assert.equal(readFileSync(file).length,length)
}
const manifestSha256=sha(join(release,'site/wasm-game.json'))
assert.equal(runtime.id,id)
assert.equal(runtime.runtimeStatus,'engine')
assert(runtime.runtimeReady)
const game={id,title:runtime.title,family:'crysis-wasm',variant:id,path,icon:path+runtime.icon,
  engine:runtime.engine,description:runtime.description+' Link the Game folder from your PC copy on first launch.',
  status:'Private preview',runtimeNote:'Requires a local PC installation.',runtimeStatus:runtime.runtimeStatus,
  launchable:true,options:gameOptions(runtime),provenance:{service:id,imageId,manifestSha256}}
install(library.games,game)
install(deployment.ready,{id,imageId,manifestSha256,launchOptions:1})
assert(gameReady(game,deployment))
install(inventory.packages,{id,variant:id,path,imageId,manifestSha256,files,singlePolicy:true})
put('public/steam/library.json',library)
put('public/steam/deployment.json',deployment)
put('measured.json',inventory)
for(const flags of refresh?[[]]:[[],['--check']])execFileSync(process.execPath,['scripts/build-steam-packages.js','measured.json',...flags],{
  cwd:out,stdio:'inherit',env:{...process.env,WASM_FRAMEWORK_DIR:join(dev,'wasm-game-framework')}
})
const packages=read(out,'public/steam/game-packages.json').packages
assert.deepEqual(packages.filter(row=>row.id!==id),old)
const item=packages.find(row=>row.id===id)
assert(item.files.some(([name])=>name===runtime.runtime.wasm))
put('receipt.json',{imageId,manifestSha256,revision:item.revision,unchanged:old.length,
  baseline:Object.fromEntries(['library.json','deployment.json','game-worker.js','game-packages.json'].map(name=>[name,sha(join(base,name))]))})
console.log('Preserved',old.length,'revisions. Crysis',item.revision)
