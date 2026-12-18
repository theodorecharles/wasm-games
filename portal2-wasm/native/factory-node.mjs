import {closeSync,lstatSync,openSync,readFileSync,readdirSync,readSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import createModule from './factories.mjs';
import {surfaceFiles,names} from './runtime-modules.mjs';
import {verify} from './factory-run.mjs';
const all=process.env.PORTAL2_ALL_MAPS==='1';
let capture=true;
const ranges=new Map();
function reader(fd,path) {
  if(path) ranges.set(path,[]);
  return (at,length)=>{
    if(path && capture && length) ranges.get(path).push([at,at+length]);
    const data=Buffer.allocUnsafe(length);
    if(readSync(fd,data,0,length,at)!==length) throw Error('Short owner file read');
    return data;
  };
}
function *levels() {
  const list=all ? readdirSync('/maps').filter(n=>/^sp_[a-z0-9_]+\.bsp$/.test(n)).sort() : ['sp_a1_intro1.bsp'];
  assert.equal(list.length,all?63:1);
  for(const name of list) {
    const path='/maps/'+name;
    const stat=lstatSync(path);
    assert(stat.isFile() && stat.size>1036 && stat.size<=256*1024*1024,name);
    const fd=openSync(path,'r');
    try {yield {name,size:stat.size,read:reader(fd,name==='sp_a1_intro1.bsp'?'portal2/maps/'+name:null)};}
    finally {closeSync(fd);}
  }
}
const wasm=await createModule();
const full=process.env.PORTAL2_ALL_ARCHIVES==='1';
const {paths,entries}=JSON.parse(readFileSync('archives-'+(full?'full':'sample')+'.json'));
const handles=[];
const files=paths.map(path=>{
  const local='/packs/'+path;
  const fd=openSync(local,'r');
  handles.push(fd);
  return {path,size:lstatSync(local).size,read:reader(fd,path)};
});
let report;
try {
  report=await verify(wasm,readFileSync('/base.nut'),readFileSync('/update.nut'),levels(),{files,entries,record:value=>{capture=value;}},
    readFileSync('/menu.ttf'),surfaceFiles.map(name=>readFileSync('/surfaces/'+name)));
} finally { for(const fd of handles) closeSync(fd); }
writeFileSync('glyphs.raw',report.glyphs.alpha);
delete report.glyphs.alpha;
writeFileSync('glyphs.json',JSON.stringify(report.glyphs)+'\n');
console.log(report.glyphs,report.archives,report.physics);
assert(report.archives.bytes>0 && report.archives.largest<=1024*1024);
if(full) assert.equal(report.archives.entries,31296);
const {maps}=report;
const records=maps.reduce((sum,row)=>sum+row.records,0);
const missing=maps.filter(row=>row.unregistered || !row.starts);
console.log(report.count,'modules,',report.classes,'matching classes,',maps.length,'maps,',records,'entity records');
console.log(maps[0]);
if(missing.length) console.log('Maps needing review',missing.slice(0,5));
assert.equal(report.classes,236);
assert.equal(maps[0].records,598);
assert(maps.every(row=>row.engineRead>0 && row.engineRead<row.bytes));
if(all) assert.equal(records,39403);
assert.equal(missing.length,0);
report.hashes=Object.fromEntries(['factories',...names].map(name=>
  [name,createHash('sha256').update(readFileSync(name+'.wasm')).digest('hex')]));
// Store offsets only. The local preview reads its own Steam files on demand.
const layout=[];
for (const [path,pairs] of ranges) {
  const sorted=[];
  for(const [start,end] of pairs.sort((a,b)=>a[0]-b[0])) {
    const last=sorted.at(-1);
    if(last && start<=last[1]) last[1]=Math.max(end,last[1]);
    else sorted.push([start,end]);
  }
  layout.push({path,ranges:sorted});
}
writeFileSync('room-base.json',JSON.stringify({layout,hashes:report.hashes})+'\n');
writeFileSync(all?'all-maps.json':'opening.json',JSON.stringify(report,null,2)+'\n');
process.exit(0);
