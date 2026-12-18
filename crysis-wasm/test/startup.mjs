// Exercise static initialization and game startup up to the browser-only device boundary.
import initialize from '../.work/runtime/crysis.mjs'
import {resolve} from 'node:path'
import {compiler} from '../browser/shader-compiler.mjs'
import createCompiler from '../.work/runtime/hlsl.mjs'
import {readFileSync,writeFileSync} from 'node:fs'
const root=resolve(process.argv[2])
const info=(...args)=>console.log(...args)
const compileShader=await compiler(createCompiler,readFileSync(new URL('../.work/runtime/hlsl.wasm',import.meta.url)))
const m=await initialize({compileShader,print:info,printErr:info,onAbort:reason=>console.error('Aborted',reason)})
const {FS,NODEFS}=m
console.log('CryEngine module instantiated')
FS.mkdir('/crysis')
FS.mkdir('/crysis/Game')
FS.mount(NODEFS,{root},'/crysis/Game')
const fail=()=>{throw new FS.ErrnoError(69)}
const first=FS.lookupPath('/crysis/Game').node
const ops=first.node_ops
for(const name of ['setattr','mknod','rename','unlink','rmdir','symlink'])ops[name]=fail
first.stream_ops.write=fail
const open=first.stream_ops.open
first.stream_ops.open=function(stream){
  if(stream.flags & 3)fail()
  return open.call(this,stream)
}
FS.chdir('/crysis')
let status
try {
  status=m._ce_initialize()
  console.log('ce_initialize',status)
  if(status!==1)process.exitCode=1
} finally {
  console.log('Virtual root',FS.readdir('/crysis'))
  for(const file of FS.readdir('/crysis'))if(/\.log$/i.test(file)){
    writeFileSync('.work/'+file,FS.readFile('/crysis/'+file))
    console.log(FS.readFile('/crysis/'+file,{encoding:'utf8'}).slice(-1450))
  }
}
