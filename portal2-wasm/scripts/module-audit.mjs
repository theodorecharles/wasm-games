import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {names} from '../native/runtime-modules.mjs';
import {vectorImports} from './vector-imports.mjs';

for(const role of process.argv.slice(2)){
  assert(names.includes(role));
  const base='.work/compile/native/'+role+'/'+role;
  const {objects,missing,failures,source,sdk}=JSON.parse(readFileSync('.work/compile/native/'+role+'/build.json'));
  assert(!missing.length && !Object.keys(failures).length);
  const bytes=readFileSync(base+'.wasm');
  const wasm=new WebAssembly.Module(bytes);
  assert(WebAssembly.Module.customSections(wasm,'dylink.0').length);
  assert(WebAssembly.Module.exports(wasm).some(e=>e.kind==='function' && e.name==='CreateInterface'));
  assert.deepEqual(vectorImports(bytes),[],role+' passes SIMD values through JavaScript');
  const imports=WebAssembly.Module.imports(wasm);
  const exports=new Set(WebAssembly.Module.exports(wasm).map(x=>x.name));
  const external=[...new Set(imports.map(x=>x.name).filter(name=>!exports.has(name)))].sort();
  assert(!external.some(n=>/^(?:Steam(?:API_|GameServer_|Client$)|GetHSteamPipe$|g_pSteamClientGameServer$|steamapicontext$)/.test(n)),
    role+' unexpectedly depends on desktop Steam');
  if(role==='engine') {
    for(const name of ['open','ready','read','seek','pause','volume','close','cache','resident'])
      assert(imports.some(i=>i.name==='p2_movie_'+name),name+' missing from movie bridge');
  }
  const receipt={role,source,sdk,objects:Object.keys(objects).length,bytes:bytes.length,
    sha256:createHash('sha256').update(bytes).digest('hex'),importCount:imports.length,external};
  console.log(receipt.role,'dynamic WASM',receipt.bytes,'bytes',receipt.objects,'objects',external.length,'external names');
  writeFileSync(base+'.imports.json',JSON.stringify({...receipt,imports},null,2)+'\n');
}
