#!/usr/bin/env node
// Exercise the exact SDK runtime against a synthetic GL sink. No GL context,
// game startup or asset reads. Optionally verify emitted glue and modules.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {optimizeSampler} from './q4-render-keys.mjs';
import {optimizeUniforms} from './q4-uniforms.mjs';
import {optimizedPlan, optimizeSamplerAssignments, optimizeQ4Glue, q4Modules} from './build-q4-optimized.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const work = process.env.IDTECH4_WORK_ROOT || path.join(root, '.work');
const q4 = path.join(work, 'openq4');
const version = JSON.parse(fs.readFileSync(path.join(root,'source-lock.json'))).buildTools.emscripten;
const source = fs.readFileSync(path.join(q4,'build','web-meson-'+version,'build.ninja'),'utf8');
const plan = optimizedPlan(source, '/fixture/q4.json');
assert.equal(plan.split('-O2 -g0 ').length-1, 802);
assert.equal(plan.split('-O2 -g2 -sASSERTIONS=1 ').length-1, 3);
const managedMP = process.env.ID4_Q4_MANAGED_MP === '1';
assert.equal(plan.split('-ivfsoverlay /fixture/q4.json').length-1, managedMP ? 6 : 3);
const prompt = plan.split('\n\n').filter(rule => rule.startsWith('build ') &&
  rule.includes('/openq4/.tmp/gamelibs_stage/src/mpgame/MultiplayerGame.cpp '));
assert.equal(prompt.length, 1);
assert.equal(prompt[0].includes('-ivfsoverlay /fixture/q4.json'), managedMP);
for (const file of ['framework/async/AsyncClient.cpp','sys/posix/posix_net.cpp']) {
  const targets = plan.split('\n\n').filter(rule => rule.startsWith('build ') &&
    rule.includes(': cpp_COMPILER ../../src/' + file));
  assert.equal(targets.length, 1);
  assert.equal(targets[0].includes('-ivfsoverlay /fixture/q4.json'), managedMP);
}
const material = plan.split('\n\n').filter(rule => rule.startsWith('build ') &&
  rule.includes(': cpp_COMPILER ../../src/framework/DeclMatType.cpp'));
assert.equal(material.length, 1);
assert(material[0].includes('-ivfsoverlay /fixture/q4.json'));
assert.match(plan, /-sLEGACY_GL_EMULATION=1/);
assert.match(plan, /-ffp-contract=off/);
assert.throws(() => optimizedPlan(plan, '/fixture/q4.json'));
assert.throws(() => optimizedPlan(source.replace('-O0 -g ', '-Ofast '), '/fixture/q4.json'));
const sdk = fs.readFileSync(path.join(q4,'tools/build/emscripten_border_runtime.mjs'),'utf8');
const prior = optimizeSamplerAssignments(sdk);
const standard = optimizeUniforms(prior);
const patched = managedMP ? optimizeSampler(standard) : standard;
assert.throws(() => optimizeUniforms(patched));
assert.throws(() => optimizeSamplerAssignments(patched));
assert.throws(() => optimizeSamplerAssignments(sdk + sdk));

async function exercise(text) {
  const {createBorderRuntime} = await import('data:text/javascript;base64,' + Buffer.from(text).toString('base64'));
  let reads = 0, writes = 0, draws = 0, generation = 0;
  const uploads = [], values = new Map();
  const gl = {
    getParameter() { return 8; },
    getProgramParameter(p, type) { return type === 0x8b82 ? true : 6; },
    getActiveUniform(p, i) { return {name:'image'+i, type:0x8b5e, size:1}; },
    getUniformLocation(p, name) { return {name, generation}; },
    uniform1i(location, value) {
      writes++;
      if (location.generation === generation) values.set(location.name, value);
    },
    uniform1iv(location, buffer, start) { this.uniform1i(location, buffer[start]); },
    getUniform(p, location) { reads++; return values.get(location.name) ?? 0; },
    uniform4fv(loc, value) { uploads.push([loc.name,...value]); },
    linkProgram() { generation++; values.clear(); },
    drawElements() { draws++; },
    activeTexture() {}, bindTexture() {}, useProgram() {}
  };
  const api = createBorderRuntime(gl);
  const program = {};
  api.linkProgram(program);
  api.useProgram(program);
  const locations = Array.from({length:6}, (_, i) => {
    const tex = {};
    api.activeTexture(0x84c0+i);
    api.bindTexture(0x0de1,tex);
    api.setTextureSampler(tex,[1,0,i,1],[0,0,0,1]);
    return api.getUniformLocation(program,'image'+i);
  });
  const draw = () => api.drawElements(4,6,0x1405,0);
  for (let index=0; index<1000; index++) {
    locations.forEach((loc,unit) => api.uniform1i(loc,unit));
    draw();
  }
  const repeated = reads;
  api.uniform1i(locations[1],5);
  api.uniform1i(locations[0],0);
  draw();
  assert.deepEqual(uploads.at(-1), ['q4bsInfo_image1',1,0,5,1]);
  api.uniform1iv(locations[1],new Int32Array([77,2]),1,1);
  draw();
  assert.deepEqual(uploads.at(-1), ['q4bsInfo_image1',1,0,2,1]);
  api.linkProgram(program);
  api.uniform1i(locations[1],5);
  draw();
  return {repeated, uploads, writes, draws};
}
const old = await exercise(sdk);
const next = await exercise(patched);
assert.equal(old.repeated,6000);
assert.equal(next.repeated,0);
assert.deepEqual({...old, repeated:0},next);

if (process.argv[2]) {
  const directory = process.argv[2];
  const glue = fs.readFileSync(path.join(directory,'openQ4-client_wasm32.js'),'utf8');
  assert(glue.includes(patched.replace(/^export /gm,'')));
  assert.equal(glue.includes('let node = children.get(key);'), managedMP);
  assert.match(glue,/\bvar\s+WORKERFS\s*=\s*\{/);
  assert.match(glue,/\bvar\s+MainLoop\s*=\s*\{/);
  assert(glue.includes('var q4FramebufferQueries ='));
  assert(glue.includes('this.q4SyncEnvColors = function()'));
  assert(!glue.includes('this.computeKey2 = function()'));
  assert.throws(() => optimizeQ4Glue(glue));
  for (const file of q4Modules) {
    const mod = new WebAssembly.Module(fs.readFileSync(path.join(directory,file)));
    assert(WebAssembly.Module.exports(mod).some(item => item.name === 'GetGameAPI'));
  }
}
console.log('OpenQ4 optimized build plan, six sampler slots, changed units, arrays and relinking passed.');
