import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {mountArchives} from '../../../shared/lith-browser.mjs';

const data=process.env.WASM_GAME_DATA_ROOT;
if(!data || !process.argv[2]) throw new Error('Set WASM_GAME_DATA_ROOT and pass the private campaign build directory.');
const privateRoot=path.resolve(process.argv[2]);
const policy=JSON.parse(fs.readFileSync(new URL('../web/wasm-game-data.json',import.meta.url)));
const files=policy.files.filter(f=>f.required).map(f=>({...f,valid:true,sizes:[f.size]}));
const archiveNames=Object.fromEntries(files.map(f=>[f.key,f.name]));
export let traffic=0;
class LocalArchive {
  open(method,url,async) {
    assert.equal(method,'GET');
    assert.equal(async,false);
    this.file=files.find(f=>f.key===path.basename(url.pathname));
    assert.ok(this.file);
    assert.equal(url.searchParams.get('variant'),'nolf-wasm');
  }
  setRequestHeader(name,value) {
    assert.equal(name,'Range');
    [,this.first,this.last]=/^bytes=(\d+)-(\d+)$/.exec(value).map(Number);
  }
  overrideMimeType(){}
  getResponseHeader(name) {
    assert.equal(name,'Content-Range');
    return 'bytes '+this.first+'-'+this.last+'/'+this.file.size;
  }
  send(){
    const fd=fs.openSync(path.join(data,this.file.name),'r');
    try{
      assert.equal(fs.fstatSync(fd).size,this.file.size);
      const count=this.last-this.first+1;
      assert.ok(count>0 && count<=1048576);
      const bytes=Buffer.alloc(count);
      assert.equal(fs.readSync(fd,bytes,0,count,this.first),count);
      this.status=206;
      this.responseText=bytes.toString('latin1');
      traffic+=count;
    }finally{fs.closeSync(fd);}
  }
}

export async function mountCampaign(root=privateRoot) {
  const {default:create}=await import(pathToFileURL(path.join(root,'nolf-campaign.mjs')));
  const wasmBinary=fs.readFileSync(path.join(root,'nolf-campaign.wasm'));
  const module=await create({wasmBinary,noInitialRun:true});
  const host={XMLHttpRequest:LocalArchive,location:{href:'https://example.invalid/games/nolf/'}};
  await mountArchives({module,ctx:{variant:'nolf-wasm'},host,files,archiveNames,asset:name=>name,limit:64});
  return module;
}

