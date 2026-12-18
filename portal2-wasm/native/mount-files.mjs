// A synchronous browser file read crosses a process boundary. Batch the
// many small reads of nearby lump headers without copying entire packs.
// Small reads use aligned windows (16 MiB total by default). Keep repeated
// bulk reads separately, keyed by their exact range. Large one-off data
// streams should never evict hot headers. Both budgets span all game files.
export function windowReader(bytes,windowSize=65536,capacity=256,{observe,bulkLimit=48*1024*1024}={}) {
  if(!Number.isSafeInteger(windowSize) || windowSize<1 || !Number.isSafeInteger(capacity) || capacity<1 ||
     !Number.isSafeInteger(bulkLimit) || bulkLimit<0)
    throw Error('Invalid read window');
  const windows=new Map(),bulk=new Map(),ids=new WeakMap();
  let next=0,retained=0;
  const stats={reads:0,bytes:0,hits:0};
  function load(file,start,length) {
    const begin=observe && performance.now();
    const data=bytes(file.slice(start,start+length));
    if(observe) observe(file,start,length,performance.now()-begin);
    if(!(data instanceof Uint8Array) || data.byteLength!==length) throw Error('Short local file read');
    stats.reads++;
    stats.bytes+=length;
    return data;
  }
  function read(file,at,n) {
    if(!Number.isSafeInteger(at) || at<0 || !Number.isSafeInteger(n) || n<0 || at+n>file.size)
      throw Error('Invalid local file read');
    if(!n) return new Uint8Array();
    if(!ids.has(file)) ids.set(file,++next);
    if(n>=windowSize) {
      if(n>bulkLimit) return load(file,at,n);
      const key=ids.get(file)+'/'+at+'/'+n;
      let data=bulk.get(key);
      if(data) {
        bulk.delete(key);
        stats.hits++;
      } else {
        while(retained+n>bulkLimit) {
          const oldest=bulk.keys().next().value;
          retained-=bulk.get(oldest).byteLength;
          bulk.delete(oldest);
        }
        data=load(file,at,n);
        // A slice supplied by a custom reader may share a larger buffer.
        if(data.buffer.byteLength!==n) data=new Uint8Array(data);
        retained+=n;
      }
      bulk.set(key,data);
      return data;
    }
    const start=at-at%windowSize,offset=at-start;
    const key=ids.get(file)+'/'+start;
    let block=windows.get(key);
    if(block) {
      windows.delete(key);
      stats.hits++;
    } else {
      if(windows.size===capacity) windows.delete(windows.keys().next().value);
      block=load(file,start,Math.min(file.size-start,windowSize));
    }
    windows.set(key,block);
    if(offset+n<=block.length) return block.subarray(offset,offset+n);
    const result=new Uint8Array(n);
    result.set(block.subarray(offset));
    const lead=block.length-offset;
    result.set(read(file,at+lead,n-lead),lead);
    return result;
  }
  return {read,stats};
}

// Read-only, seekable MEMFS nodes. The bytes stay in the owner's files and
// only a requested window is copied into the caller's WASM buffer.
export function mountFiles(FS,files) {
  const stats={files:0,available:0,reads:0,bytes:0,largest:0};
  const deny=()=>{throw new FS.ErrnoError(63);};
  const paths=new Set();
  for(const {path,size,read} of files) {
    const valid=/^(?:portal2(?:_dlc[12])?|update)\/pak01_(?:dir|[0-9]{3})\.vpk$/.test(path) ||
      /^portal2\/maps\/sp_[a-z0-9_]+\.bsp$/.test(path);
    const shader=/^platform\/shaders\/(fxc|psh|vsh)\/[a-z0-9_]+\.vcs$/.test(path);
    if(!(valid || shader) ||
       !Number.isSafeInteger(size) || size<=0 || size>=0x80000000 || typeof read!=='function' || paths.has(path))
      throw Error('Invalid owner archive');
    paths.add(path);
    const dir=path.slice(0,path.lastIndexOf('/')),file=path.slice(dir.length+1);
    FS.mkdirTree('/'+dir);
    const node=FS.createFile('/'+dir,file,null,true,false);
    node.usedBytes=size;
    node.node_ops={...node.node_ops,setattr:deny};
    node.stream_ops={...node.stream_ops,write:deny,allocate:deny,mmap:deny,msync:deny,
      read(stream,buffer,offset,length,position) {
        if(!Number.isSafeInteger(position) || position<0) throw new FS.ErrnoError(28);
        let n=Math.max(0,Math.min(length,size-position));
        for(let i=0;i<n;) {
          const part=Math.min(n-i,1024*1024);
          const data=read(position+i,part);
          if(!(data instanceof Uint8Array) || data.byteLength!==part) throw new FS.ErrnoError(29);
          buffer.set(data,offset+i);
          stats.reads++;
          stats.bytes+=part;
          stats.largest=Math.max(stats.largest,part);
          i+=part;
        }
        return n;
      }
    };
    stats.files++;
    stats.available+=size;
  }
  return stats;
}
