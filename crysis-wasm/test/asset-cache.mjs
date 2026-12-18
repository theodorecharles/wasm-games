import assert from 'node:assert/strict'
import {cacheReads} from '../browser/asset-cache.mjs'
const fs={stream_ops:{},reader:{readAsArrayBuffer:b=>b.buffer}}
const stats=cacheReads(fs,{pageSize:32,maxPages:3})
function stream(n,add){return {node:{contents:Uint8Array.from({length:n},(_,i)=>i+add)}}}
for(const source of [stream(600,0),stream(800,124)]) {
  const a=source.node.contents
  Object.defineProperty(a,'size',{value:a.length})
  for(const i of [0,5,31,32,80,700,300,0,29,800,1000])for(const n of [1,4,8,34,128,0,511]){
    const expected=a.slice(i,i+n)
    const b=new Uint8Array(n+6)
    assert.equal(fs.stream_ops.read(source,b,3,n,i),expected.length)
    assert.deepEqual(b.slice(3,3+expected.length),expected)
    assert(b.slice(3+expected.length).every(x=>!x))
  }
}
const f=stream(200,20)
Object.defineProperty(f.node.contents,'size',{value:200})
const before=stats.misses
for(let i=0;i<1000;++i)fs.stream_ops.read(f,new Uint8Array(4),0,4,i%16)
assert.equal(stats.misses-before,1)
console.log('PASS cross-page, eviction, file identity, EOF, 1,000 small reads in one page')
