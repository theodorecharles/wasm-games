import test from 'node:test';
import assert from 'node:assert/strict';
import {vectorImports} from '../scripts/vector-imports.mjs';

function fixture(param,result) {
  // One imported global followed by a function with one parameter and result.
  const bytes=Uint8Array.from([0,97,115,109,1,0,0,0,
    1,6,1,0x60,1,param,1,result,
    2,18,2,3,101,110,118,1,103,3,0x7f,0,3,101,110,118,1,102,0,0]);
  assert(WebAssembly.validate(bytes));
  return bytes;
}

test('detects v128 parameters and results that cannot cross a JavaScript import',()=>{
  assert.deepEqual(vectorImports(fixture(0x7f,0x7d)),[]);
  assert.deepEqual(vectorImports(fixture(0x7b,0x7f)),['f']);
  assert.deepEqual(vectorImports(fixture(0x7d,0x7b)),['f']);
  assert.throws(()=>vectorImports(fixture(0x7d,0x7b).slice(0,-2)));
});
