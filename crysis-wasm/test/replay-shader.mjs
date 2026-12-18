// Reproduce a compiler error privately from a local browser test capture.
import {compiler} from '../browser/shader-compiler.mjs'
import createCompiler from '../.work/runtime/hlsl.mjs'
import {readFileSync} from 'node:fs'
const binary=readFileSync(new URL('../.work/runtime/hlsl.wasm',import.meta.url))
for(const file of process.argv.slice(2)){
  const {key,source}=JSON.parse(readFileSync(file,'utf8'))
  const [entry,profile]=key.split('.')
  const run=await compiler(createCompiler,binary)
  const result=run(new TextEncoder().encode(source),entry,profile)
  console.log(entry,profile,source.length,result.bytes?.length||0,
    result.error?.split('\n').filter(x=>/error|E[0-9]{4}/i.test(x)).slice(-2).join(' ')||'')
  if(!result.bytes)process.exitCode=1
}
