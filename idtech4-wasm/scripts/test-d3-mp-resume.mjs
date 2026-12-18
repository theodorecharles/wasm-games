#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync, spawnSync} from 'node:child_process';

const root = fileURLToPath(new URL('../', import.meta.url));
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(root, '.work'));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'd3-mp-resume-'));
try {
  for (const [engine, folder] of [['base', 'd3wasm'], ['sabot', 'd3wasm-sabot']]) {
    if (engine === 'sabot' && !fs.existsSync(path.join(work, folder))) continue;
    execFileSync(process.execPath, [path.join(root, 'scripts/stage-capture-sources.mjs'), engine, work, temp]);
    for (const [index, src] of [work, temp].entries()) {
      const source = fs.readFileSync(path.join(src, folder, 'neo/sys/linux/main.cpp'), 'utf8');
      const state = source.match(/static int D3WASM_CurrentBrowserState\(\)[\s\S]*?static void D3WASM_ReportBrowserState\(\)[\s\S]*?\n\}/);
      const keyboard = source.match(/extern "C" EMSCRIPTEN_KEEPALIVE void D3WASM_BrowserKey\([\s\S]*?\n\}/);
      assert.ok(state && keyboard);
      fs.writeFileSync(path.join(temp, 'browser-menu.h'), state[0] + '\n' + keyboard[0]);
      const exe = path.join(temp, 'resume');
      execFileSync('c++', ['-std=c++17', '-I', temp, path.join(root, 'tests/d3-mp-resume.cpp'), '-o', exe]);
      const result = spawnSync(exe, {encoding: 'utf8'});
      assert.equal(result.status, index ? 0 : 17, result.stderr);
    }
    console.log(engine + ': reproduced unresponsive MP Escape, then passed gameDraw, chat, repeat, console, cinematic and ordinary menu cases');
  }
} finally {
  fs.rmSync(temp, {recursive: true, force: true});
}
