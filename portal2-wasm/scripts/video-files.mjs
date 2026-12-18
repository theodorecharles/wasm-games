// Private preview only. Export no paths supplied by a URL or by a receipt.
// A clip becomes visible only after the converter publishes its receipt.
import {lstatSync,readdirSync,readFileSync,createReadStream} from 'node:fs';
import {pipeline} from 'node:stream';
import {join} from 'node:path';

export const profile='vp9-crf20-opus-v1';
export const mounts=['portal2','portal2_dlc1','portal2_dlc2','update'];
const stat=path=>lstatSync(path,{throwIfNoEntry:false});
export function videoFiles(cache,build) {
  const files=new Map();
  if(!/^\d+$/.test(build) || !stat(cache)?.isDirectory()) return files;
  const root=join(cache,build+'-'+profile);
  if(!stat(root)?.isDirectory()) return files;
  for(const mount of mounts) {
    const dir=join(root,mount);
    if(!stat(dir)?.isDirectory()) continue;
    for (const name of readdirSync(dir).sort()){
      if(!/^[\w-]+\.webm\.json$/i.test(name)) continue;
      const path=join(dir,name);
      const stamp=stat(path);
      if(!stamp?.isFile() || stamp.size>4096) continue;
      const row=JSON.parse(readFileSync(path));
      const stem=name.slice(0,-10);
      const file=join(dir,stem+'.webm');
      const media=stat(file);
      const {id,width,height,num,den,frames,audio,bytes}=row;
      if(row.profile!==profile || row.mount!==mount || row.path!=='media/'+stem+'.bik' ||
         id!==mount+'/'+stem+'.webm' || !media?.isFile() || bytes!==media.size ||
         ![width,height,num,den,frames,bytes].every(n=>Number.isSafeInteger(n)&&n>0) ||
         !Array.isArray(audio) || !audio.every(n=>[2,6].includes(n)) ||
         !(row.ssim>=0.95 && row.ssim<=1)) continue;
      files.set(id,{file,meta:{id,path:row.path,mount,width,height,num,den,frames,audio,bytes}});
    }
  }
  return files;
}

// Single byte ranges, including suffix and open-ended requests.
export function byteRange(range,size){
  if(range===undefined) return [0,size-1];
  const m=/^bytes=(\d*)-(\d*)$/.exec(range);
  if(!m || !m[1]&&!m[2]) return null;
  const start=m[1]?Number(m[1]):Math.max(0,size-Number(m[2]));
  const end=m[1]&&m[2]?Math.min(Number(m[2]),size-1):size-1;
  if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start>end) return null;
  return [start,end];
}
export function streamMovie(req,res,clip){
  const size=clip.meta.bytes;
  const info=stat(clip.file);
  if(!info?.isFile()||info.size!==size) {res.writeHead(404);res.end();return;}
  const range=byteRange(req.headers.range,size);
  const headers={'Cache-Control':'private, no-store','Accept-Ranges':'bytes',
    'Cross-Origin-Resource-Policy':'same-origin','X-Content-Type-Options':'nosniff'};
  if(!range) {
    res.writeHead(416,{...headers,'Content-Range':'bytes */'+size});
    res.end();
    return;
  }
  const [start,end]=range;
  const partial=req.headers.range!==undefined;
  if(partial) headers['Content-Range']='bytes '+start+'-'+end+'/'+size;
  res.writeHead(partial?206:200,{...headers,'Content-Type':'video/webm','Content-Length':end-start+1});
  if(req.method==='HEAD') return res.end();
  pipeline(createReadStream(clip.file,{start,end}),res,err=>{
    if(err && !res.destroyed) res.destroy(err);
  });
}
