#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const workRoot = process.env.IDTECH4_WORK_ROOT || path.join(root, '.work');
const source = fs.readFileSync(process.env.PRESENT_ALPHA_SOURCE || path.join(workRoot, 'prey-d3wasm/neo/renderer/tr_backend.cpp'), 'utf8');
const start = source.indexOf('const void\tRB_SwapBuffers(');
const end = source.indexOf('\n}', start) + 2;
assert(start >= 0 && end > start);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'present-alpha-'));
try {
  fs.writeFileSync(path.join(dir, 'present-alpha-production.h'), source.slice(start, end));
  for (const define of ['PREYWASM_CLIENT', 'WEBGL']) {
    const exe = path.join(dir, define);
    const build = spawnSync(process.env.CXX || 'c++', ['-std=c++17', '-O1', '-D' + define, '-I', dir, path.join(root, 'tests/present-alpha.cpp'), '-o', exe], { encoding: 'utf8' });
    assert.equal(build.status, 0, build.stderr);
    const run = spawnSync(exe, [], { encoding: 'utf8' });
    const result = JSON.parse(run.stdout);
    assert.equal(result.cases, 64);
    if (process.env.PRESENT_ALPHA_EXPECT_FAILURE === '1') assert(result.failures > 0, 'Old presentation must expose its alpha/state failure');
    else assert.equal(result.failures, 0, run.stdout);
    console.log(JSON.stringify({ define, ...result }));
  }
} finally { fs.rmSync(dir, { recursive: true, force: true }); }
