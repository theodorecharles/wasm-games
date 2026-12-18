// Emscripten 4.0.23 emits env function imports even for weak C++ methods
// defined by a -Bsymbolic side module. Its default global-first JS resolver
// lets a server vtable call the client method of the same name. Keep external
// imports on the normal path, but resolve ambiguous self-imports locally.
import {readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const names=readFileSync('modules.txt','utf8').trim().split('\n');
const owners=new Set(),duplicates=new Set(),self=new Set();
for(const name of ['factories',...names]) {
  assert.match(name,/^[a-z0-9_]+$/);
  const module=new WebAssembly.Module(readFileSync(name+'.wasm'));
  const local=new Set();
  for (const item of WebAssembly.Module.exports(module)) {
    if(item.kind!=='function') continue;
    if(owners.has(item.name)) duplicates.add(item.name);
    owners.add(item.name);
    local.add(item.name);
  }
  for(const item of WebAssembly.Module.imports(module)) {
    if(item.module==='env' && item.kind==='function' && local.has(item.name)) self.add(item.name);
  }
}
const ambiguous=[...duplicates].filter(name=>self.has(name)).sort();
assert(ambiguous.includes('_ZN21CFlexSceneFileManager4InitEv'),'Review module boundaries after SDK changes');
let glue=readFileSync('factories.mjs','utf8');
function replace(before,after) {
  assert.equal(glue.split(before).length,2,'Review Emscripten loader change at '+before);
  glue=glue.replace(before,()=>after);
}
const anchor='var loadWebAssemblyModule = (binary, flags, libName, localScope, handle) => {';
replace(anchor,'const localMethods = new Set('+JSON.stringify(ambiguous)+');\n  '+anchor);
replace('if (prop in wasmImports && !wasmImports[prop].stub) {',
  'if (prop in wasmImports && !wasmImports[prop].stub && !localMethods.has(prop)) {');
replace('function resolveSymbol(sym) {',
  'function resolveSymbol(sym) {\n          if (localMethods.has(sym) && typeof moduleExports?.[sym] === "function") return moduleExports[sym];');
writeFileSync('factories.mjs',glue);
console.log('Bound',ambiguous.length,'duplicate methods to their implementing modules');
