// Loopback only. Replay the exact file ranges measured by the native check.
// The request supplies neither a path nor a range.
import {openSync,closeSync,readSync,fstatSync,constants,readFileSync,realpathSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {displayInputs,surfaceFiles} from '../native/runtime-modules.mjs';
const intro='portal2/maps/sp_a1_intro1.bsp';
const scripts='scripts/vscripts/transitions/sp_transition_list.nut';
const extras=['portal2/'+scripts,'update/'+scripts,'platform/resource/linux_fonts/DejaVuSans.ttf',
  ...surfaceFiles.map(s=>'portal2/scripts/'+s)];
const limit=64*1024*1024;
const shader=/^platform\/shaders\/(?:fxc|psh|vsh)\/[a-z0-9_]+\.vcs$/;

// Native checks have no graphics device. Chrome also needs the data read
// by material initialization. Record archive offsets, never file contents.
export function mergeRoomReads(layout,paths,spans,shaderSpans=[]) {
  // Accept only observed reads of individually validated compiled shaders.
  const additions=[];
  paths=paths.slice();
  spans=spans.slice();
  for(const [path,ranges] of shaderSpans) {
    if(typeof path!=='string' || !shader.test(path) || !Array.isArray(ranges) || !ranges.length)
      throw Error('Invalid renderer shader');
    additions.push({path,ranges:[]});
    paths.push(path);
    spans.push(ranges);
  }
  if(paths.length!==spans.length || new Set(paths).size!==paths.length)
    throw Error('Mismatched renderer inputs');
  let total=0;
  const merged=layout.concat(additions).map(({path,ranges})=>{
    const i=paths.indexOf(path);
    if(i===-1 && path!==intro) throw Error('Unknown room input');
    const pairs=i===-1 ? ranges.slice() : ranges.concat(spans[i]);
    const combined=[];
    for(const [start,end] of pairs.sort((a,b)=>a[0]-b[0])) {
      if(!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start<0 || start>=end || end>0x7fffffff)
        throw Error('Invalid renderer range');
      const last=combined.at(-1);
      if(last && start<=last[1]) last[1]=Math.max(last[1],end);
      else combined.push([start,end]);
    }
    total+=combined.reduce((sum,[start,end])=>sum+end-start,0);
    if(total>limit || combined.length>256) throw Error('Exceeded room input limits');
    return {path,ranges:combined};
  });
  if(paths.some(p=>!merged.some(row=>row.path===p))) throw Error('Unmeasured renderer archive');
  return merged;
}

export function roomBytes(game,file) {
  const root=realpathSync(game);
  const {layout,modelConfig,displayInputs:inputs}=JSON.parse(readFileSync(file,'utf8'));
  // An existing room preview may still use the original five-file mount.
  // Never let a measured index introduce a new path into the allowlist.
  const configured=inputs===undefined?(modelConfig===true?displayInputs.slice(0,5):[]):inputs;
  if(!Array.isArray(configured) || configured.length>displayInputs.length ||
     configured.some((path,i)=>path!==displayInputs[i])) throw Error('Invalid display input list');
  const looseFiles=[...extras,...configured];
  if(!Array.isArray(layout) || layout.length>128 || !layout.some(row=>row.path===intro))
    throw Error('Missing opening room index');
  const entries=[],parts=[],seen=new Set();
  let total=0;
  for(const [i,{path,ranges}] of [...layout,...looseFiles.map(path=>({path}))].entries()) {
    const loose=i>=layout.length;
    if(!loose && (typeof path!=='string' ||
       (path!==intro && !shader.test(path) && !/^(?:update|portal2(?:_dlc[12])?)\/pak01_(?:dir|[0-9]{3})\.vpk$/.test(path)) ||
       !Array.isArray(ranges) || ranges.length>256 || seen.has(path))) throw Error('Bad room file');
    const name=join(root,path);
    if(realpathSync(name)!==resolve(name)) throw Error('Unexpected owner link');
    const fd=openSync(name,constants.O_RDONLY|constants.O_NOFOLLOW);
    try {
      const stat=fstatSync(fd);
      if(!stat.isFile() || stat.size<1 || stat.size>0x7fffffff) throw Error('Invalid room file');
      const spans=[];
      let previous=0;
      for(const [start,end] of loose?[[0,stat.size]]:ranges) {
        if(!Number.isSafeInteger(start) || !Number.isSafeInteger(end) ||
            start<previous || end<=start || end>stat.size || end-start>limit-total)
          throw Error('Invalid room bounds');
        const chunk=Buffer.allocUnsafe(end-start);
        if(readSync(fd,chunk,0,chunk.length,start)!==chunk.length) throw Error('Short room read');
        spans.push([start,end,total]);
        previous=end;
        parts.push(chunk);
        total+=chunk.length;
      }
      seen.add(path);
      entries.push({path,size:stat.size,spans,loose});
    } finally {closeSync(fd);}
  }
  const header=Buffer.from(JSON.stringify(entries));
  const size=Buffer.alloc(4);
  size.writeUInt32LE(header.length);
  return Buffer.concat([size,header,...parts]);
}
