import {strict as assert} from 'node:assert';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {webcrypto} from 'node:crypto';
import {mountArchives} from './lith-browser.mjs';
const require = createRequire(import.meta.url);
const framework = require(resolve(process.env.WASM_FRAMEWORK_DIR || process.env.WASM_GAME_FRAMEWORK_ROOT ||
  new URL('../../../wasm-game-framework/',import.meta.url).pathname,'dist/wasm-game-framework.js'));
if (process.env.LITH_TEST_INDEXEDDB) createRequire(resolve('package.json'))('fake-indexeddb/auto');
let requests = 0, hash = 'a'.repeat(64), short = false;
const status = {namespace:'lith-test',version:'1'};
const files = [{key:'test',name:'TEST.REZ',valid:true,sizes:[3]}];
const errors = [];
const host = {crypto:webcrypto, indexedDB:{}, location:{href:'https://example.invalid/'},
  fetch:async () => ({ok:true,json:async () => ({...status,files:[{key:'test',size:3,sha256:hash}]})}),
  XMLHttpRequest:class {
    open(method,url,async) {
      assert.equal(method,'GET');
      assert.equal(async,false);
      assert.equal(url.pathname,'/game-data/files/test');
    }
    setRequestHeader(key,value) { assert.equal(value,'bytes=0-2'); }
    overrideMimeType() {}
    send() { requests++; this.status = 206; this.responseText = short ? 'ab' : 'abc'; }
    getResponseHeader() { return 'bytes 0-2/3'; }
  }};
let store, saved;
async function mount(quota = false) {
  const ctx = {log:message=>errors.push(message),variant:'suite',framework:{
    createDataCache(options) {
      const real = store = framework.createDataCache(options);
      return {...real,put(...args) {
        saved = quota ? Promise.reject(new Error('quota')) : real.put(...args);
        return saved;
      }};
    }
  }};
  const node = {};
  const module = {HEAPU8:new Uint8Array(3),FS:{mkdirTree(){},createDataFile(){},lookupPath(){return {node};}}};
  await mountArchives({module,ctx,host,status,files,limit:64,asset:name=>'/'+name,archiveNames:{test:'TEST.REZ'}});
  const count = node.stream_ops.read({},module.HEAPU8,0,3,0);
  assert.equal(count,3);
  assert.equal(Buffer.from(module.HEAPU8).toString(),'abc');
}
async function waitForWrite() {
  for (let i=0; !saved && i<100; i++) await new Promise(resolve=>setTimeout(resolve,2));
  assert.ok(saved);
  await saved.catch(()=>{});
  saved = null;
}
await mount(); await waitForWrite();
await mount();
assert.equal(requests,1,'warm read');
hash = 'b'.repeat(64);
await mount(); await waitForWrite();
assert.equal(requests,2,'invalidate on changed owner hash');
await store.put('test-0',Buffer.from('bad'),{start:0,hash:'invalid'});
await mount(); await waitForWrite();
assert.equal(requests,3,'recover a corrupt slot');
hash = 'c'.repeat(64);
await mount(true); await waitForWrite();
assert.match(errors.at(-1),/quota/);
host.indexedDB = null;
await mount();
assert.equal(requests,5,'read without IndexedDB');
short = true;
await assert.rejects(mount(),/Incomplete range/);
console.log('LithTech range cache passed cold, warm, changed hash, corruption, quota, unavailable and short reads.');
