import { mountArchives as corrected } from './lith-browser.mjs';
import assert from 'node:assert/strict';
const MiB = 1048576;
let requests=0,checks=0;
function bom(b) {
  if (b[0]===254 && b[1]===255) return 'utf-16be';
  if (b[0]===255 && b[1]===254) return 'utf-16le';
  if (b[0]===239 && b[1]===187 && b[2]===191) return 'utf-8';
}
function decode(b) {
  const encoding=bom(b);
  if (encoding) return new TextDecoder(encoding).decode(b);
  const a=Buffer.allocUnsafe(b.length*2);
  for(let i=0;i<b.length;i++) {
    a[2*i]=b[i];a[2*i+1]=b[i]<128?0:0xf7;
  }
  return a.toString('utf16le');
}
async function mount(api, read, size, disturb=()=>{}, key='sample', limit=4) {
  const errors=[],log=[],node={};
  const module={HEAPU8:new Uint8Array(1024),FS:{mkdirTree(){},createDataFile(){},lookupPath(){return {node}}}};
  const host={location:{href:'https://example.invalid/'}, XMLHttpRequest:class {
    open(method,url,async) {
      assert.equal(method,'GET'); assert.equal(async,false);
      assert.equal(url.pathname,'/game-data/files/'+key);
      assert.equal(url.searchParams.get('variant'),'nolf-wasm');
    }
    setRequestHeader(name,value) {
      assert.equal(name,'Range');
      [,this.first,this.last]=/^bytes=(\d+)-(\d+)$/.exec(value).map(Number);
    }
    overrideMimeType(value){assert.equal(value,'text/plain; charset=x-user-defined')}
    getResponseHeader(name){assert.equal(name,'Content-Range');return this.header}
    send(){
      requests++;
      assert.ok(this.first>=0 && this.first<=this.last && this.last<size);
      assert.ok(this.last-this.first+1<=MiB+4);
      this.status=206;
      this.header='bytes '+this.first+'-'+this.last+'/'+size;
      this.responseText=decode(read(this.first,this.last-this.first+1));
      log.push([this.first,this.last]); disturb(this,log.length,module);
    }
  }};
  await api({module,ctx:{variant:'nolf-wasm'},host,files:[{key,name:key+'.REZ',sizes:[size],valid:true}],
    archiveNames:{[key]:key+'.REZ'},asset:path=>path,limit,onReadError:e=>errors.push(e)});
  return {module,log,errors,load(start,count,buffer=Buffer.alloc(count),offset=0) {
    const n=node.stream_ops.read({},buffer,offset,count,start);
    assert.equal(n,Math.max(0,Math.min(count,size-start)));
    return buffer.subarray(offset,offset+n);
  }};
}
const chunk=(prefix,size=MiB+271)=> {
  const b=Buffer.allocUnsafe(size);
  for(let i=0;i<size;i++) b[i]=(i*197+7)&255;
  const off=prefix.at;
  Buffer.from(prefix.hex,'hex').copy(b,off);
  return (start,count)=>b.subarray(start,start+count);
};
const fixtures=[
  ['feff',0],['fffe',0],['efbbbf',0],['fffeff',1],
  ['fefffeff',2],['fffefffeff',3]
];
for(const [hex,preceding] of fixtures){
  const read=chunk({hex,at:MiB-preceding});
  const c=await mount(corrected,read,MiB+271);
  const dst=Buffer.alloc(278,77);
  assert.deepEqual(c.load(MiB,271,dst,3),read(MiB,271));
  assert.ok([...dst.subarray(0,3),...dst.subarray(-4)].every(x=>x===77));
  assert.equal(c.log.length,preceding+2);
  const n=c.log.length;
  assert.deepEqual(c.load(MiB+1,271),read(MiB+1,270));
  assert.equal(c.log.length,n);assert.equal(c.errors.length,0);
  assert.deepEqual(c.load(MiB-33,292),read(MiB-33,292));
  checks++;
}
for (const [at,hex,size,n] of [[0,'feff',21,1],[0,'fffe',21,1],[0,'efbbbf',21,1],[MiB-4,'fffefffefffe',MiB+271,5]]) {
  const c=await mount(corrected,chunk({hex,at},size),size);
  assert.throws(()=>c.load(at?MiB:0,4),/Incomplete range/);
  assert.equal(c.log.length,n);assert.equal(c.errors.length,1);checks++;
}
const failureModes=[
  x=>{x.status=200},x=>{x.status=416},x=>{x.header=null},
  x=>{x.header=x.header.replace('1048576','1048577')+'x'},x=>{x.header=x.header.slice(0,-1)+'0'},
  x=>{x.responseText='x'.repeat(300)},x=>{x.responseText=null},
  ()=>{throw Error('read failed')}
];
for(const fail of failureModes) for(const nth of [1,2,3]) {
  const read=chunk({at:MiB-1,hex:'fffeff'});
  const c=await mount(corrected,read,MiB+271,(x,n)=>{if(n===nth) fail(x)});
  const dst=Buffer.alloc(271,12);
  assert.throws(()=>c.load(MiB,271,dst),/Incomplete range|read failed/);
  assert.equal(c.log.length,nth);assert.equal(c.errors.length,1);
  assert.ok(dst.every(x=>x===12));assert.deepEqual(c.load(MiB,271),read(MiB,271));checks++;
}
for(const hex of ['ff01','00ff','efbbbe','ffefbbbf']) {
  const read=chunk({at:MiB,hex});
  const c=await mount(corrected,read,MiB+271,(x,n)=>{if(n===1)x.responseText=x.responseText.slice(1)});
  assert.throws(()=>c.load(MiB,271),/Incomplete range/);
  assert.equal(c.log.length,2);assert.equal(c.errors.length,1);checks++;
}
for(const hex of ['feff','efbbbf','fffe']) {
  const read=chunk({at:MiB,hex},MiB+hex.length/2);
  const c=await mount(corrected,read,MiB+hex.length/2);
  assert.deepEqual(c.load(MiB,9),read(MiB,9));checks++;
}
{
  const read=chunk({at:MiB,hex:'fffe'});
  const c=await mount(corrected,read,MiB+271,(x,n,m)=>{if(n===2){const old=m.HEAPU8;m.HEAPU8=new Uint8Array(2048);m.HEAPU8.set(old)}},'sample',1);
  const old=c.module.HEAPU8;
  c.load(MiB-34,300,old.subarray(116),5);
  assert.deepEqual(Buffer.from(c.module.HEAPU8.subarray(121,421)),read(MiB-34,300));
  assert.deepEqual(c.load(178,10),read(178,10));assert.deepEqual(c.load(MiB+120,11),read(MiB+120,11));
  assert.equal(c.log.length,6);checks++;
}
console.log('synthetic cases',checks,'requests',requests);
