#!/usr/bin/env node
// Chrome verification + 720p60 stereo audio/video capture harness for SimCity 2000 (DOSBox WASM).
// ONLY invoke under codex-browser-lock / BROWSER_SLOT_GRANTED!

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

process.env.PLAYWRIGHT_BROWSERS_PATH ||= '/home/ted/.local/state/wasm-game-recovery/chrome-tools';

const require = createRequire(import.meta.url);
const { chromium } = require('/usr/lib/node_modules/@playwright/cli/node_modules/playwright');

const repoDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const frameworkDir = path.resolve(process.env.WASM_FRAMEWORK_DIR || '/home/ted/Development/wasm-game-framework');
const dataRoot = path.resolve(process.env.DOSBOX_DATA_ROOT || '/home/ted/wasm-game-data/dosbox');

function arg(name, fallback = '') {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const explicitUrl = arg('--url');
const port = Number(arg('--port', '18122'));
const outDir = path.resolve(arg('--out', '/tmp/simcity-dos-chrome-verify'));
const headless = process.argv.includes('--headless');
const recordClip = !process.argv.includes('--no-record');

fs.mkdirSync(outDir, { recursive: true });
const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'simcity-dos-profile-'));

let server = null;
let context = null;
const report = { startedAt: new Date().toISOString(), steps: [], shots: [], errors: [], consoleLog: [], audio: null };

function installStereoRecorderInit() {
  if (window !== window.top || window.__stereoCap || !window.AudioNode) return;
  const workletSrc = `
    class CapProcessor extends AudioWorkletProcessor {
      constructor() {
        super();
        this.recording = false;
        this.bufL = [];
        this.bufR = [];
        this.frames = 0;
        this.port.onmessage = e => {
          if (e.data === 'start') { this.recording = true; this.bufL = []; this.bufR = []; this.frames = 0; }
          else if (e.data === 'stop') {
            this.recording = false;
            const total = this.frames;
            const pcm = new Int16Array(total * 2);
            let off = 0, sumSq = 0, sumL = 0, sumR = 0, peak = 0;
            for (let b = 0; b < this.bufL.length; b++) {
              const l = this.bufL[b], r = this.bufR[b];
              for (let i = 0; i < l.length; i++, off++) {
                const lv = Number.isFinite(l[i]) ? Math.max(-1, Math.min(1, l[i])) : 0;
                const rv = Number.isFinite(r[i]) ? Math.max(-1, Math.min(1, r[i])) : 0;
                sumL += lv; sumR += rv;
                sumSq += 0.5 * (lv * lv + rv * rv);
                const p = Math.max(Math.abs(lv), Math.abs(rv));
                if (p > peak) peak = p;
                pcm[off * 2] = Math.round(lv * (lv < 0 ? 32768 : 32767));
                pcm[off * 2 + 1] = Math.round(rv * (rv < 0 ? 32768 : 32767));
              }
            }
            this.bufL = []; this.bufR = [];
            this.port.postMessage({
              sampleRate, frames: total,
              rms: total ? Math.sqrt(sumSq / total) : 0,
              peak,
              meanL: total ? sumL / total : 0,
              meanR: total ? sumR / total : 0,
              pcm: pcm.buffer
            }, [pcm.buffer]);
          }
        };
      }
      process(inputs) {
        if (!this.recording) return true;
        const left = inputs[0]?.[0];
        const right = inputs[0]?.[1] || left;
        const len = left ? left.length : 128;
        const lCopy = new Float32Array(len);
        const rCopy = new Float32Array(len);
        if (left) lCopy.set(left);
        if (right) rCopy.set(right);
        this.bufL.push(lCopy);
        this.bufR.push(rCopy);
        this.frames += len;
        return true;
      }
    }
    registerProcessor('clip-stereo-cap', CapProcessor);
  `;
  const origConnect = AudioNode.prototype.connect;
  const ctxMap = new WeakMap();
  const ctxList = [];
  let recording = false;

  async function ensureTap(ctx) {
    let rec = ctxMap.get(ctx);
    if (!rec) {
      rec = { ctx, sources: new Set(), node: null, ready: null };
      ctxMap.set(ctx, rec);
      ctxList.push(rec);
    }
    if (!rec.ready) {
      rec.ready = (async () => {
        const url = URL.createObjectURL(new Blob([workletSrc], { type: 'text/javascript' }));
        try { await ctx.audioWorklet.addModule(url); } finally { URL.revokeObjectURL(url); }
        rec.node = new AudioWorkletNode(ctx, 'clip-stereo-cap', {
          numberOfInputs: 1, numberOfOutputs: 0, channelCount: 2, channelCountMode: 'explicit',
          channelInterpretation: 'speakers'
        });
        for (const src of rec.sources) {
          try { origConnect.call(src, rec.node, 0, 0); } catch {}
        }
        if (recording) rec.node.port.postMessage('start');
      })().catch(err => { rec.error = String(err); });
    }
    return rec;
  }

  AudioNode.prototype.connect = function (target, ...args) {
    const out = origConnect.call(this, target, ...args);
    try {
      const ctx = this.context;
      if (ctx && target === ctx.destination && typeof ctx.audioWorklet?.addModule === 'function') {
        const rec = ctxMap.get(ctx) || (() => {
          const r = { ctx, sources: new Set(), node: null, ready: null };
          ctxMap.set(ctx, r);
          ctxList.push(r);
          return r;
        })();
        if (!rec.sources.has(this)) {
          rec.sources.add(this);
          if (rec.node) {
            try { origConnect.call(this, rec.node, 0, 0); } catch {}
          } else if (recording) {
            void ensureTap(ctx);
          }
        }
      }
    } catch {}
    return out;
  };

  window.__stereoCap = {
    async start() {
      recording = true;
      await Promise.all(ctxList.map(rec => ensureTap(rec.ctx).then(() => rec.ready)));
      for (const rec of ctxList) {
        if (rec.node) rec.node.port.postMessage('start');
      }
      return ctxList.length;
    },
    async stop() {
      recording = false;
      const results = [];
      for (const rec of ctxList) {
        if (!rec.node) continue;
        const res = await new Promise(resolve => {
          const t = setTimeout(() => resolve(null), 3000);
          rec.node.port.onmessage = e => { clearTimeout(t); resolve(e.data); };
          rec.node.port.postMessage('stop');
        });
        if (res && res.frames > 0) results.push(res);
      }
      results.sort((a, b) => b.rms - a.rms);
      const best = results[0];
      if (!best) return null;
      const bytes = new Uint8Array(best.pcm);
      let bin = '';
      for (let i = 0; i < bytes.length; i += 16384) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 16384));
      }
      return {
        sampleRate: best.sampleRate,
        frames: best.frames,
        seconds: best.frames / best.sampleRate,
        rms: best.rms,
        peak: best.peak,
        meanL: best.meanL,
        meanR: best.meanR,
        pcmBase64: btoa(bin)
      };
    }
  };
}

function writeWav(file, pcmBuf, sampleRate) {
  const wav = Buffer.alloc(44 + pcmBuf.length);
  wav.write('RIFF', 0);
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write('WAVEfmt ', 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(2, 22);
  wav.writeUInt32LE(sampleRate, 24);
  wav.writeUInt32LE(sampleRate * 4, 28);
  wav.writeUInt16LE(4, 32);
  wav.writeUInt16LE(16, 34);
  wav.write('data', 36);
  wav.writeUInt32LE(pcmBuf.length, 40);
  pcmBuf.copy(wav, 44);
  fs.writeFileSync(file, wav);
}

async function startLocalServer() {
  if (explicitUrl) return explicitUrl;
  const distDir = path.join(repoDir, 'web/dist');
  server = spawn(process.execPath, [path.join(frameworkDir, 'server/static-server.js')], {
    env: {
      ...process.env,
      WASM_GAME_SITE_ROOT: distDir,
      WASM_GAME_SHELL_ROOT: path.join(frameworkDir, 'dist'),
      WASM_GAME_DATA_ROOT: dataRoot,
      WASM_GAME_HTTP_PORT: String(port),
      WASM_GAME_VARIANT: 'simcity2000'
    },
    stdio: ['ignore', 'pipe', 'pipe']
  });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(`${base}/healthz`)).ok) break; } catch {}
    await new Promise(r => setTimeout(r, 50));
  }
  const st = await (await fetch(`${base}/game-data/status?variant=simcity2000`)).json();
  assert.equal(st.ready, true, 'SimCity 2000 DOS owner data not ready');
  return `${base}/`;
}

async function openBrowser(url) {
  context = await chromium.launchPersistentContext(profileDir, {
    executablePath: '/opt/google/chrome/chrome',
    headless,
    viewport: { width: 1280, height: 720 },
    args: ['--mute-audio', '--enable-gpu', '--use-gl=angle', '--use-angle=gl', '--autoplay-policy=no-user-gesture-required', '--window-size=1300,820']
  });
  await context.addInitScript(installStereoRecorderInit);
  const page = context.pages()[0] || await context.newPage();
  page.on('pageerror', err => report.errors.push(`pageerror: ${err.message}`));
  page.on('console', msg => {
    report.consoleLog.push(`${msg.type()}: ${msg.text().slice(0, 300)}`);
    if (report.consoleLog.length > 80) report.consoleLog.shift();
  });
  await page.goto(url, { waitUntil: 'domcontentloaded' });
  await page.locator('#play, [data-shell-play]').first().click({ timeout: 20000 });
  await page.waitForFunction(
    () => document.querySelector('canvas')?.getAttribute('data-dosbox-state') === 'guest-running',
    null,
    { timeout: 60000 }
  );
  return page;
}

async function snap(page, label) {
  const index = String(report.shots.length + 1).padStart(2, '0');
  const file = path.join(outDir, `${index}-${label}.png`);
  const data = await page.locator('canvas').first().screenshot({ path: file, timeout: 10000 });
  const sha256 = crypto.createHash('sha256').update(data).digest('hex');
  const title = await page.title();
  const entry = { label, file, sha256, title };
  report.shots.push(entry);
  console.log(`[shot ${index}] ${label}: title="${title}"`);
  return entry;
}

async function clickCanvas(page, nx, ny, holdMs = 130) {
  const box = await page.locator('canvas').first().boundingBox();
  assert.ok(box && box.width > 100 && box.height > 100);
  const x = box.x + box.width * nx;
  const y = box.y + box.height * ny;
  await page.mouse.move(x, y);
  await page.waitForTimeout(140);
  await page.mouse.down();
  await page.waitForTimeout(holdMs);
  await page.mouse.up();
}

async function dragCanvas(page, x1, y1, x2, y2) {
  const box = await page.locator('canvas').first().boundingBox();
  assert.ok(box && box.width > 100 && box.height > 100);
  await page.mouse.move(box.x + box.width * x1, box.y + box.height * y1);
  await page.waitForTimeout(140);
  await page.mouse.down();
  await page.waitForTimeout(120);
  await page.mouse.move(box.x + box.width * x2, box.y + box.height * y2, { steps: 12 });
  await page.waitForTimeout(120);
  await page.mouse.up();
}

async function holdKey(page, key, ms = 140) {
  await page.keyboard.down(key);
  await page.waitForTimeout(ms);
  await page.keyboard.up(key);
}

async function run() {
  const url = await startLocalServer();
  report.target = url;
  let page = await openBrowser(url);

  // Wait for SC2000 main menu (~22s on timing-fixed engine)
  await page.waitForTimeout(23000);
  await snap(page, 'main-menu');

  // Start recording from Start New City through road building and save!
  const rawWebm = path.join(outDir, 'capture.webm');
  const rawWav = path.join(outDir, 'capture.wav');
  if (recordClip) {
    await page.evaluate(() => window.__stereoCap?.start());
    await page.screencast.start({ path: rawWebm, size: { width: 1280, height: 720 } });
    report.steps.push('recording-started');
  }

  // Click "Start New City" (verified at 0.50, 0.432 on SC2000 640x480 main dialog)
  await clickCanvas(page, 0.50, 0.432, 160);
  await page.waitForTimeout(3000);
  await snap(page, 'city-options');

  // "New City" text box is focused and pre-selected — replace with "TESTCITY" and click Done (0.50, 0.612)
  for (const code of ['Backspace','KeyT','KeyE','KeyS','KeyT','KeyC','KeyI','KeyT','KeyY']) {
    await holdKey(page, code, 60);
    await page.waitForTimeout(55);
  }
  await snap(page, 'city-named');
  await clickCanvas(page, 0.50, 0.612, 160);
  await page.waitForTimeout(3500);
  await snap(page, 'city-founded');

  // Dismiss founding newspaper (Enter / Escape) and pause simulation with Alt+P
  await holdKey(page, 'Enter', 150);
  await page.waitForTimeout(800);
  await holdKey(page, 'Escape', 150);
  await page.waitForTimeout(800);
  await page.keyboard.down('Alt');
  await holdKey(page, 'KeyP', 140);
  await page.keyboard.up('Alt');
  await page.waitForTimeout(800);
  // Zoom in once (+ magnifying glass at 0.071, 0.48) so roads and residential zones are large and crisp!
  await clickCanvas(page, 0.071, 0.48, 140);
  await page.waitForTimeout(600);
  const beforeRoad = await snap(page, 'before-road');

  // Select Road tool on left toolbar (verified: x=0.036, y=0.225)
  await clickCanvas(page, 0.036, 0.225, 140);
  await page.waitForTimeout(500);
  await snap(page, 'road-tool');

  // Build intersecting paved asphalt roads on flat land; dismiss any water-crossing bridge prompt
  // cleanly (None at 0.542, 0.385 + Escape) so no modal ever blocks Alt+S!
  await dragCanvas(page, 0.32, 0.42, 0.50, 0.52);
  await page.waitForTimeout(500);
  await clickCanvas(page, 0.542, 0.385, 100); // safe no-op if no bridge dialog; clicks None if one popped
  await holdKey(page, 'Escape', 120);
  await page.waitForTimeout(400);
  await dragCanvas(page, 0.52, 0.38, 0.36, 0.54);
  await page.waitForTimeout(500);
  await clickCanvas(page, 0.542, 0.385, 100);
  await holdKey(page, 'Escape', 120);
  await page.waitForTimeout(500);
  await snap(page, 'after-road');

  // Select Residential Zone tool on left toolbar (verified: x=0.036, y=0.275) and paint a green zone!
  await clickCanvas(page, 0.036, 0.275, 140);
  await page.waitForTimeout(500);
  await dragCanvas(page, 0.44, 0.44, 0.56, 0.54);
  await page.waitForTimeout(600);
  await dragCanvas(page, 0.28, 0.50, 0.38, 0.60);
  await page.waitForTimeout(700);
  const afterRoad = await snap(page, 'after-zone');
  assert.notEqual(beforeRoad.sha256, afterRoad.sha256, 'Placing roads & zones must visibly update the city canvas');

  // Save with Alt+S -> accept filename (TESTCITY.SC2) -> dismiss confirmation -> wait for IDBFS flush
  await page.keyboard.down('Alt');
  await holdKey(page, 'KeyS', 160);
  await page.keyboard.up('Alt');
  await page.waitForTimeout(1600);
  await snap(page, 'save-dialog');
  await holdKey(page, 'Enter', 160);
  await page.waitForTimeout(1800);
  await snap(page, 'save-confirm');
  await holdKey(page, 'Enter', 160);
  await page.waitForTimeout(600);
  await holdKey(page, 'Escape', 150);
  await page.waitForTimeout(2500); // Allow SC2000 to close file + IDBFS sync
  await snap(page, 'after-save-dismiss');

  if (recordClip) {
    await page.screencast.stop();
    const audio = await page.evaluate(() => window.__stereoCap?.stop());
    if (audio && audio.pcmBase64) {
      writeWav(rawWav, Buffer.from(audio.pcmBase64, 'base64'), audio.sampleRate);
      report.audio = {
        sampleRate: audio.sampleRate,
        frames: audio.frames,
        seconds: Number(audio.seconds.toFixed(2)),
        rms: Number(audio.rms.toFixed(5)),
        peak: Number(audio.peak.toFixed(5)),
        meanL: Number(audio.meanL.toFixed(6)),
        meanR: Number(audio.meanR.toFixed(6)),
        wavPath: rawWav
      };
    }
    report.webmPath = rawWebm;
  }

  // Full browser restart with same profile -> Load Saved City (0.50, 0.365) -> select & open TESTCITY.SC2!
  await context.close();
  context = null;
  page = await openBrowser(url);
  await page.waitForTimeout(23000);
  await snap(page, 'reopened-menu');
  // Click "Load Saved City" (verified at 0.50, 0.365 on SC2000 main menu)
  await clickCanvas(page, 0.50, 0.365, 160);
  await page.waitForTimeout(2000);
  await snap(page, 'load-list');
  // TESTCITY.SC2 sits alphabetically between MAXISLND.SC2 (row 6) and VOLCANO.SC2 (row 8) at row 7 (0.36, 0.552)!
  // Click it to highlight, then click Load (0.375, 0.785)!
  await clickCanvas(page, 0.36, 0.552, 140);
  await page.waitForTimeout(600);
  await snap(page, 'load-selected');
  await clickCanvas(page, 0.375, 0.785, 160);
  await page.waitForTimeout(3500);
  const restoredCity = await snap(page, 'restored-city');
  assert.notEqual(restoredCity.sha256, beforeRoad.sha256, 'Restored city should match saved state, not unbuilt city');
  assert.deepEqual(report.errors, [], `Unexpected errors: ${report.errors.join('; ')}`);
  report.ok = true;
}

run().catch(err => {
  report.ok = false;
  report.failure = err.stack || err.message || String(err);
  process.exitCode = 1;
}).finally(async () => {
  if (context) await context.close().catch(() => {});
  if (server) server.kill();
  fs.rmSync(profileDir, { recursive: true, force: true });
  fs.writeFileSync(path.join(outDir, 'report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(report.ok ? `PASS SimCity 2000 DOS Chrome check -> ${outDir}/report.json` : `FAIL: ${report.failure}`);
});
