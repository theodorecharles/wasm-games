import test from 'node:test';
import assert from 'node:assert/strict';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {mkdirSync,mkdtempSync,rmSync,symlinkSync,writeFileSync} from 'node:fs';
import {once} from 'node:events';
import {createServer} from 'node:http';
import {indexMovies} from '../web/web-video.mjs';
import {byteRange,profile,streamMovie,videoFiles} from '../scripts/video-files.mjs';

test('movie resolution keeps overrides and absolute mount-qualified paths separate',()=>{
  const base={mount:'portal2',path:'media/movie.bik'};
  const dlc={mount:'portal2_dlc2',path:'media/movie.bik'};
  const resolve=indexMovies([base,dlc]);
  for(const input of ['movie','media/Movie.BIK','.\\media\\movie.bik','portal2_dlc2/media/movie.bik'])
    assert.equal(resolve(input),dlc);
  for(const input of ['portal2/media/movie.bik','/foo/Portal 2/portal2/media/movie.bik'])
    assert.equal(resolve(input),base);
  for(const input of ['missing','../../portal2/media/movie.bik','media/movie.bik\0','https://example.com/movie',null])
    assert.equal(resolve(input),undefined);
});

test('media ranges include both endpoints and reject invalid requests',()=>{
  assert.deepEqual(byteRange(undefined,9),[0,8]);
  assert.deepEqual(byteRange('bytes=3-',9),[3,8]);
  assert.deepEqual(byteRange('bytes=2-5',9),[2,5]);
  assert.deepEqual(byteRange('bytes=-2',9),[7,8]);
  assert.deepEqual(byteRange('bytes=8-99',9),[8,8]);
  assert.deepEqual(byteRange('bytes=-10',9),[0,8]);
  for(const value of ['bytes=-','bytes=-0','bytes=7-1','bytes=9-','bytes=0-1,3-4','bytes=0-2junk','units=1-2'])
    assert.equal(byteRange(value,9),null);
});

test('media preview accepts only completed regular files for the active build and handles byte ranges',async t=>{
  const root=mkdtempSync(join(tmpdir(),'portal2-test-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const dir=join(root,'42-'+profile,'portal2');
  mkdirSync(dir,{recursive:true});
  const add=(name,patch={})=>{
    const id='portal2/'+name+'.webm';
    const row={id,mount:'portal2',profile,path:'media/'+name+'.bik',width:1,height:1,num:24,den:1,
      frames:1,audio:[],ssim:0.99,bytes:9,...patch};
    writeFileSync(join(dir,name+'.webm.json'),JSON.stringify(row));
    return join(dir,name+'.webm');
  };
  const file=add('clip');
  writeFileSync(file,'123456789');
  writeFileSync(add('partial',{bytes:88}),'123');
  writeFileSync(add('wrong',{id:'../other.webm'}),'123456789');
  writeFileSync(add('failed',{ssim:0.81}),'123456789');
  symlinkSync(file,add('link'));
  add('absent');
  assert.equal(videoFiles(root,'43').size,0);
  const catalog=videoFiles(root,'42');
  assert.deepEqual([...catalog.keys()],['portal2/clip.webm']);
  const clip=catalog.get('portal2/clip.webm');
  const server=createServer((req,res)=>streamMovie(req,res,clip)).listen(0,'127.0.0.1');
  await once(server,'listening');
  t.after(()=>{server.closeAllConnections();server.close();});
  const url='http://127.0.0.1:'+server.address().port;
  const head=await fetch(url,{method:'HEAD'});
  assert.equal(head.status,200);
  assert.equal(head.headers.get('content-length'),'9');
  assert.equal(await head.text(),'');
  const part=await fetch(url,{headers:{range:'bytes=2-5'}});
  assert.equal(part.status,206);
  assert.equal(part.headers.get('content-range'),'bytes 2-5/9');
  assert.equal(part.headers.get('content-type'),'video/webm');
  assert.equal(part.headers.get('cross-origin-resource-policy'),'same-origin');
  assert.equal(await part.text(),'3456');
  const invalid=await fetch(url,{headers:{range:'bytes=99-'}});
  assert.equal(invalid.status,416);
  assert.equal(invalid.headers.get('content-range'),'bytes */9');
  assert.equal(await (await fetch(url)).text(),'123456789');
  writeFileSync(file,'short');
  assert.equal((await fetch(url)).status,404);
});
