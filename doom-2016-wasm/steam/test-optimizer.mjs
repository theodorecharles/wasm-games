// Compile a small compute shader and compare the in-worker passes with the native tool.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const folder = process.argv[2];
assert(folder, 'Pass the output directory from build-optimizer.sh');
const {default: load} = await import(pathToFileURL(resolve(folder, 'inline.mjs')));
const module = await load();

const source = `#version 450
layout(local_size_x=1) in;
layout(set=0,binding=0) buffer B {uint value;} outData;
uint first(uint x){return x*3u+4u;}
void main(){outData.value=first(gl_GlobalInvocationID.x);}`;
const input = execFileSync('glslc', ['-fshader-stage=compute', '-', '-o', '-'], {input: source});
const native = execFileSync('spirv-opt', ['--strip-debug', '--eliminate-dead-branches', '--merge-return',
    '--inline-entry-points-exhaustive', '--eliminate-dead-functions', '--simplify-instructions',
    '--eliminate-dead-code-aggressive', '-', '-o', '-'], {input});
assert.notDeepEqual(native, input);
for (const size of [0, 19, 21, 1048580]) assert.equal(module._reserve_input(size), 0);
for (let i = 0; i < 3; i++) {
    const pos = module._reserve_input(input.length);
    assert(pos);
    module.HEAPU8.set(input, pos);
    const bytes = module._optimize();
    const out = module._result();
    assert.equal(bytes, native.length);
    assert.deepEqual(Buffer.from(module.HEAPU8.subarray(out, out + bytes)), native);
}
console.log('Three browser optimizer passes matched the native output.');
