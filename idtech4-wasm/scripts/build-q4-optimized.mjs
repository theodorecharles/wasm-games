// Keep the pinned OpenQ4 sources, generated headers and original SDK recipes
// intact. Build the optimized client and both loadable modules side by side.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {execFileSync} from 'node:child_process';

import {optimizeUniforms} from './q4-uniforms.mjs';
import {optimizeKeys, optimizeSampler} from './q4-render-keys.mjs';
import {optimizeRenderer} from './q4-renderer.mjs';
import {optimizeFramebuffer} from './q4-framebuffer.mjs';

const processes = ['openQ4-client_wasm32.js', 'content/baseoq4/game-sp_wasm32.so', 'content/baseoq4/game-mp_wasm32.so'];
export const q4Modules = ['baseoq4/game-sp_wasm32.wasm', 'baseoq4/game-mp_wasm32.wasm'];

function replaceOnce(source, marker, value) {
  assert.equal(source.split(marker).length, 2, 'Unexpected OpenQ4 integration point: ' + marker);
  return source.replace(marker, () => value);
}

// Rewrite the original Meson compile and link rules, excluding regeneration,
// packaging, asset copies and scripts which write into the baseline.
export function optimizedPlan(source, overlay) {
  assert.match(overlay, /^[a-zA-Z0-9_./-]+$/);
  let compiles = 0, links = 0, overlays = 0;
  const managedMP = process.env.ID4_Q4_MANAGED_MP === '1';
  const blocks = [];
  for (let block of source.split('\n\n')) {
    if (block.startsWith('build ')) {
      const rule = block.match(/^build [^:]+: (c_COMPILER|cpp_COMPILER|STATIC_LINKER|cpp_LINKER|cpp_LINKER_RSP) /)?.[1];
      if (!rule) continue;
      if (rule.endsWith('_COMPILER')) {
        const capture = /^build .*: cpp_COMPILER \.\.\/\.\.\/src\/(framework\/(?:Session_menu|DeclMatType)|sys\/linux\/main)\.cpp(?:\s|$)/.test(block);
        const transport = managedMP && /^build .*: cpp_COMPILER \.\.\/\.\.\/src\/(?:framework\/async\/AsyncClient|sys\/posix\/posix_net)\.cpp(?:\s|$)/.test(block);
        const prompt = managedMP && /^build .*: cpp_COMPILER \S*\/openq4\/\.tmp\/gamelibs_stage\/src\/mpgame\/MultiplayerGame\.cpp(?:\s|$)/.test(block);
        block = replaceOnce(block, '-O0 -g ', '-O2 -g0 ' + (capture || transport || prompt ? '-ivfsoverlay ' + overlay + ' ' : ''));
        compiles++;
        if (capture || transport || prompt) overlays++;
      } else if (rule.startsWith('cpp_LINKER')) {
        // Keep global names, assertion checks and the original GL transform.
        block = replaceOnce(block, ' LINK_ARGS = ', ' LINK_ARGS = -O2 -g2 -sASSERTIONS=1 ');
        links++;
      }
    } else if (/^(default |rule (SHSYM|CUSTOM_COMMAND|REGENERATE_BUILD))/.test(block)) continue;
    blocks.push(block);
  }
  assert.deepEqual({compiles,links,overlays}, {compiles:802, links:3, overlays:managedMP ? 6 : 3});
  const plan = blocks.join('\n\n') + '\n';
  assert.doesNotMatch(plan, /-ffast-math|-Ofast|: CUSTOM_COMMAND |: REGENERATE_BUILD /);
  return plan;
}

export function optimizeSamplerAssignments(source) {
  // The SDK transformer embeds this runtime verbatim. Repeated material passes
  // write identical unit numbers. Preserve real writes and GL validation while
  // avoiding a synchronous getUniform per sampler for unchanged scalar units.
  source = replaceOnce(source, `  function dirtyUniform(location) {
    const owner = location && locations.get(location);
    if (owner && owner.program === currentProgram) record(owner.program).uniformsDirty = true;
  }`, `  function dirtyUniform(location, value) {
    const owner = location && locations.get(location);
    if (!owner || owner.program !== currentProgram) return;
    const state = record(owner.program);
    if (state.uniformsDirty) return;
    // Native material passes rebind the same sampler units each time. Retain
    // GL's own validation and assignment. A matching scalar cannot change a
    // known unit. Arrays, unknown names and changed values still use readback.
    if (state.slots && Number.isInteger(value)) {
      for (const slot of state.slots) {
        if (slot.name === owner.name && slot.unit === value) return;
      }
    }
    state.uniformsDirty = true;
  }`);
  return replaceOnce(source, 'gl.uniform1i(location,value); dirtyUniform(location);',
    'gl.uniform1i(location,value); dirtyUniform(location,value);');
}

// Apply once to the final link, after the pinned legacy GL transform.
// The wrappers fail closed if the generated SDK no longer matches.
export function optimizeQ4Glue(source) {
  const sampled = optimizeUniforms(optimizeSamplerAssignments(source));
  const result = optimizeFramebuffer(optimizeRenderer(sampled));
  return process.env.ID4_Q4_MANAGED_MP === '1' ? optimizeSampler(optimizeKeys(result)) : result;
}

export function buildOptimizedQ4({cwd, overlay, temporary, ninja}) {
  const jobs = Number(process.env.JOBS || 4);
  assert(Number.isSafeInteger(jobs) && jobs > 0);
  // Meson uses relative paths to ../../src, so retain the same build depth.
  const dir = fs.mkdtempSync(path.join(path.dirname(cwd), '.id4-optimized-'));
  try {
    const plan = optimizedPlan(fs.readFileSync(path.join(cwd,'build.ninja'),'utf8'), overlay);
    fs.writeFileSync(path.join(dir,'build.ninja'), plan);
    for (const header of ['openq4_paks_generated.h','openq4_savegame_compat_generated.h','openq4_version_generated.h']) {
      fs.copyFileSync(path.join(cwd, header), path.join(dir, header));
    }
    execFileSync(ninja, ['-C', dir, '-j', String(jobs), ...processes], {stdio:'inherit'});
    const glue = optimizeQ4Glue(fs.readFileSync(path.join(dir, processes[0]), 'utf8'));
    fs.writeFileSync(path.join(temporary, processes[0]), glue);
    fs.copyFileSync(path.join(dir,'openQ4-client_wasm32.wasm'),path.join(temporary,'openQ4-client_wasm32.wasm'));
    fs.mkdirSync(path.join(temporary,'baseoq4'), {recursive:true});
    for (const [i, name] of q4Modules.entries()) {
      const bytes = fs.readFileSync(path.join(dir,processes[i+1]));
      assert(WebAssembly.validate(bytes), name);
      fs.writeFileSync(path.join(temporary, name), bytes);
    }
  } finally {
    fs.rmSync(dir, {recursive:true, force:true});
  }
}
