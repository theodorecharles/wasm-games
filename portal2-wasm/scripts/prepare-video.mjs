// Convert locally installed media in the game's search order, keeping
// only derivative WebM files in a private, disposable cache. Never edit Steam.
import {installation, steamApps} from './inspect.mjs';
import {mounts,profile} from './video-files.mjs';
import {createHash} from 'node:crypto';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {existsSync, mkdirSync, readFileSync, writeFileSync, renameSync, rmSync,
  statfsSync, readdirSync, lstatSync, createReadStream} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

process.umask(0o077);
const run=promisify(execFile);
const source=join(steamApps,'common/Portal 2');
const cache=fileURLToPath(new URL('../.work/media',import.meta.url));
const app=installation(steamApps);
assert.equal(app.status,'installed','Wait for Steam to finish app 620');
const root=join(cache,app.build+'-'+profile);
mkdirSync(root,{recursive:true,mode:0o700});
const jobs=[];
for(const mount of mounts){
  const dir=join(source,mount,'media');
  if(!existsSync(dir)) continue;
  for(const filename of readdirSync(dir).sort()){
    if(!filename.endsWith('.bik')) continue;
    assert(/^[a-z0-9_.-]+\.bik$/i.test(filename),filename);
    const file=join(dir,filename);
    assert(lstatSync(file).isFile());
    jobs.push({mount,filename,file});
  }
}
assert(jobs.length>0);
if(app.build==='27196539') assert.equal(jobs.length,59,'Incomplete media set');
const hash=async file=>{
  const sum=createHash('sha256');
  for await(const part of createReadStream(file)) sum.update(part);
  return sum.digest('hex');
};
function room(){
  const disk=statfsSync(root);
  assert(disk.bavail*disk.bsize>251*1024**3,'Keep 250 GiB free, plus room for this clip');
}
async function probe(file,count=false){
  const {stdout}=await run('ffprobe',['-v','error',...(count?['-count_frames']:[]),'-show_entries',
    'stream=codec_name,width,height,avg_frame_rate,nb_read_frames,duration,channels,sample_rate,id:format=duration,size',
    '-of','json',file]);
  return JSON.parse(stdout);
}
const encode=['-c:v','libvpx-vp9','-deadline','good','-cpu-used','4','-crf','20','-b:v','0',
  '-row-mt','1','-tile-columns','1','-threads:v','4','-g','48','-pix_fmt','yuv420p','-fps_mode','passthrough'];
function audio(tracks) {
  const shape=tracks.map(t=>t.channels).join(',');
  if(!shape) return ['-an'];
  assert(tracks.every(t=>t.codec_name==='binkaudio_dct'));
  if(shape==='2' || shape==='2,2') return ['-map','0:a','-c:a','libopus','-ar','48000','-b:a','160k'];
  assert.equal(shape,'2,1,1,2','Unrecognized Bink audio layout');
  assert(tracks.every((t,i)=>Number(t.id)===i));
  // Preserve front L/R, center, sub and surround L/R in one browser audio stream.
  return ['-filter_complex','[0:a:0][0:a:1][0:a:2][0:a:3]join=inputs=4:channel_layout=5.1:map=0.0-FL|0.1-FR|1.0-FC|2.0-LFE|3.0-BL|3.1-BR[audio]',
    '-map','[audio]','-c:a','libopus','-mapping_family','1','-b:a','384k','-ar','48000'];
}
function json(path,value) {
  const tmp=path+'.'+process.pid+'.tmp';
  writeFileSync(tmp,JSON.stringify(value,null,2)+'\n');
  renameSync(tmp,path);
}
const ff=(...args)=>run('nice',['-n','10','ffmpeg','-nostdin','-hide_banner','-nostats','-xerror',...args],
  {timeout:900000,maxBuffer:1024*1024});
async function convert({file,mount,filename}){
  room();
  const id=mount+'/'+filename.replace(/\.bik$/i,'.webm');
  const out=join(root,id), receipt=out+'.json', temp=out+'.'+process.pid+'.part.webm';
  const sourceSha=await hash(file);
  mkdirSync(join(root,mount),{recursive:true});
  if(existsSync(receipt) && existsSync(out)){
    const old=JSON.parse(readFileSync(receipt));
    if(old.profile===profile && old.id===id && old.mount===mount && old.path==='media/'+filename &&
        old.ssim>=0.95 && old.ssim<=1 && Math.abs(old.delta)<=0.06 &&
        lstatSync(out).isFile() && lstatSync(out).size===old.bytes &&
        sourceSha===old.sourceSha && old.sha256===await hash(out)) return old;
  }
  if(process.argv.includes('--verify')) throw Error('Missing or stale cache for '+id);
  const {streams:[video,...tracks],format}=await probe(file);
  assert.equal(video.codec_name,'binkvideo');
  const [num,den]=video.avg_frame_rate.split('/').map(Number);
  const frames=Math.round(Number(video.duration)*num/den);
  assert(frames>0 && num>0 && den>0);
  try{
    await ff('-loglevel','error','-n','-i',file,'-map','0:v:0',...encode,...audio(tracks),'-map_metadata','-1',
      '-fs','512M',temp);
    const {streams:[vp9,...opus],format:encoded}=await probe(temp,true);
    assert.equal(vp9.codec_name,'vp9');
    assert.equal(vp9.width,video.width);
    assert.equal(vp9.height,video.height);
    assert.equal(Number(vp9.nb_read_frames),frames,'Frame count mismatch for '+id);
    assert(opus.every(t=>t.codec_name==='opus' && Number(t.nb_read_frames)>0));
    assert.deepEqual(opus.map(t=>t.channels),tracks.length===4?[6]:tracks.map(t=>t.channels));
    const seconds=Number(video.duration);
    const delta=Number(encoded.duration)-seconds;
    assert(Math.abs(delta)<=0.06,'Unexpected timeline length for '+id);
    // Compare frames by ordinal, independently of the container time bases.
    const {stderr}=await ff('-i',file,'-i',temp,'-filter_complex_threads','2','-filter_complex',
      '[0:v]settb=AVTB,setpts=N*40000[a];[1:v]settb=AVTB,setpts=N*40000[b];[a][b]ssim',
      '-an','-f','null','-');
    const ssim=Number(stderr.match(/SSIM .*All:([0-9.]+)/)?.[1]);
    assert(ssim>=0.95,'Image comparison failed for '+id+' '+ssim);
    assert.equal(await hash(file),sourceSha);
    assert.deepEqual(installation(steamApps),app);
    const item={profile,id,mount,path:'media/'+filename,sourceSha,sha256:await hash(temp),
      width:video.width,height:video.height,frames,num,den,seconds,delta,ssim,
      audio:opus.map(t=>t.channels),originalBytes:Number(format.size),bytes:Number(encoded.size)};
    renameSync(temp,out);
    json(receipt,item);
    return item;
  }finally{rmSync(temp,{force:true});}
}
const records=new Map(), failed=[];
let index=0;
async function worker(){
  while(index<jobs.length){
    const job=jobs[index++];
    try{
      const item=await convert(job);
      records.set(item.id,item);
      console.log(records.size,job.filename,item.frames,item.ssim,item.delta.toFixed(3),item.bytes);
    }catch(err){
      failed.push(job.filename);
      console.error('FAILED',job.filename,err.message.slice(-600));
    }
  }
}
await Promise.all([worker(),worker()]);
assert.deepEqual(failed,[]);
assert.deepEqual(installation(steamApps),app);
const items=[...records.values()].sort((a,b)=>a.id.localeCompare(b.id));
const sum=key=>items.reduce((n,row)=>n+row[key],0);
const result={build:app.build,profile,count:items.length,frames:sum('frames'),bytes:sum('bytes'),
  originalBytes:sum('originalBytes'),minSSIM:Math.min(...items.map(r=>r.ssim)),
  maxDurationDelta:Math.max(...items.map(r=>Math.abs(r.delta)))};
if(!process.argv.includes('--verify')) json(join(cache,'manifest.json'),{...result,items});
else assert.deepEqual(JSON.parse(readFileSync(join(cache,'manifest.json'))),{...result,items});
console.log(result);
