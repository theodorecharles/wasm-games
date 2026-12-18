// A WORKERFS read normally creates a Blob and makes a synchronous browser
// round trip for every request. CE2 walks hundreds of thousands of tiny
// directory entries. Keep only a bounded number of read-only file pages.
export function cacheReads(fs,{pageSize=256*1024,maxPages=256}={}) {
  if(!Number.isSafeInteger(pageSize) || pageSize<=0 || !Number.isSafeInteger(maxPages) || maxPages<=0)
    throw RangeError('invalid page cache dimensions')
  const cache=new Map(),ids=new WeakMap()
  let unique=0
  const stats={reads:0,misses:0,bytes:0}
  fs.stream_ops.read=(stream,buffer,offset,length,position)=>{
    const file=stream.node.contents
    length=Math.min(length,file.size-position)
    if(length<=0)return 0
    if(!ids.has(file))ids.set(file,++unique)
    const id=ids.get(file)
    stats.reads++
    let done=0
    while(done<length){
      const at=position+done,start=at-at%pageSize
      const key=id+':'+start
      let page=cache.get(key)
      if(page)cache.delete(key)
      else {
        if(cache.size>=maxPages)cache.delete(cache.keys().next().value)
        page=new Uint8Array(fs.reader.readAsArrayBuffer(file.slice(start,start+pageSize)))
        if(page.length!==Math.min(pageSize,file.size-start))throw Error('Short read from game archive')
        stats.misses++;stats.bytes+=page.length
      }
      cache.set(key,page)
      const local=at-start,n=Math.min(length-done,page.length-local)
      buffer.set(page.subarray(local,local+n),offset+done)
      done+=n
    }
    return done
  }
  return stats
}
