#!/usr/bin/env node
// Chrome verification + 720p60 stereo audio/video capture harness for SimCity 2000 (PlayStation / emulation-wasm).
// ONLY invoke under codex-browser-lock / BROWSER_SLOT_GRANTED!

import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

process.env.PLAYWRIGHT_BROWSERS_PATH ||= '/home/ted/.local/state/wasm-game-recovery/chrome-tools';

const require = createRequire(import.meta.url);
const { chromium } = require('/usr/lib/node_modules/@playwright/cli/node_modules/playwright');

function arg(name, fallback = '') {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const baseUrl = arg('--base', 'http://127.0.0.1:28263');
const mediaId = arg('--media', 'a72f4be8a7f543a537b114497bdfc66a');
const outDir = path.resolve(arg('--out', '/tmp/ps1-simcity-chrome-verify'));
const headless = process.argv.includes('--headless');
const recordClip = !process.argv.includes('--no-record');

fs.mkdirSync(outDir, { recursive: true });
const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ps1-simcity-profile-'));
const targetUrl = `${baseUrl}/?game=ps1&media=${mediaId}`;

let context = null;
const report = {
  targetUrl,
  startedAt: new Date().toISOString(),
  steps: [],
  shots: [],
  errors: [],
  consoleLog: [],
  audio: null
};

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

async function openPs1() {
  context = await chromium.launchPersistentContext(profileDir, {
    executablePath: '/opt/google/chrome/chrome',
    headless,
    viewport: { width: 1280, height: 720 },
    args: [
      '--mute-audio',
      '--enable-gpu',
      '--use-gl=angle',
      '--use-angle=gl',
      '--autoplay-policy=no-user-gesture-required',
      '--window-size=1300,820'
    ]
  });
  await context.addInitScript(installStereoRecorderInit);
  const page = context.pages()[0] || await context.newPage();
  page.on('pageerror', err => report.errors.push(`pageerror: ${err.message}`));
  page.on('console', msg => {
    report.consoleLog.push(`${msg.type()}: ${msg.text().slice(0, 350)}`);
    if (report.consoleLog.length > 100) report.consoleLog.shift();
  });
  await page.goto(targetUrl, { waitUntil: 'domcontentloaded' });
  await page.locator('#play, [data-shell-play]').first().click({ timeout: 20000 });
  await page.waitForFunction(
    () => Number(document.documentElement.dataset.emulationFrameCount) > 15,
    null,
    { timeout: 60000 }
  );
  return page;
}

async function stats(page) {
  return page.evaluate(() => {
    const m = window.EmulationWasmModule;
    return {
      isolated: window.crossOriginIsolated,
      frames: m?._Emulation_BrowserFrameCount?.() || 0,
      coreFrames: m?._Emulation_BrowserCoreFrameCount?.() || 0,
      audio: m?._Emulation_BrowserAudioFrameCount?.() || 0,
      width: m?._Emulation_BrowserVideoWidth?.() || 0,
      height: m?._Emulation_BrowserVideoHeight?.() || 0,
      stateOp: m?._Emulation_BrowserStateOperationStatus?.() || 0,
      audioContext: m?.SDL2?.audioContext?.state || null,
      dataset: {
        videoState: document.documentElement.dataset.emulationVideoState,
        persistence: document.documentElement.dataset.emulationPersistence,
        scaleMode: document.documentElement.dataset.emulationScaleMode
      }
    };
  });
}

async function snap(page, label) {
  const index = String(report.shots.length + 1).padStart(2, '0');
  const file = path.join(outDir, `${index}-${label}.png`);
  const data = await page.locator('canvas').first().screenshot({ path: file, timeout: 10000 });
  const sha256 = crypto.createHash('sha256').update(data).digest('hex');
  const s = await stats(page);
  const entry = { label, file, sha256, ...s };
  report.shots.push(entry);
  console.log(`[shot ${index}] ${label}: ${s.width}x${s.height} frames=${s.frames} audio=${s.audio} stateOp=${s.stateOp}`);
  return entry;
}

async function tap(page, key, holdMs = 180, afterMs = 450) {
  await page.keyboard.down(key);
  await page.waitForTimeout(holdMs);
  await page.keyboard.up(key);
  await page.waitForTimeout(afterMs);
}

// Pixel-exact closed-loop cursor tracker for PlayStation SimCity 2000's white arrow pointer!
// Uses canvas.screenshot() -> 2D image decode so it works reliably on WebGL canvases.
async function findCursorPct(page) {
  const buf = await page.locator('canvas').first().screenshot({ timeout: 10000 });
  const b64 = buf.toString('base64');
  return page.evaluate(async (dataB64) => {
    const img = new Image();
    img.src = 'data:image/png;base64,' + dataB64;
    await img.decode();
    const w = 330, h = 240;
    const off = document.createElement('canvas');
    off.width = w; off.height = h;
    const ctx = off.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, w, h);
    const d = ctx.getImageData(0, 0, w, h).data;
    const isWhite = (x, y) => {
      if (x < 0 || y < 0 || x >= w || y >= h) return false;
      const i = (y * w + x) * 4;
      return d[i] >= 232 && d[i + 1] >= 232 && d[i + 2] >= 232;
    };
    // Find the white arrow cursor: dense >=16 white pixels inside an 8x8 patch below-right of tip,
    // excluding pure-white newspaper/dialog boxes by checking it isn't a huge solid white region.
    let best = null;
    let bestScore = 0;
    for (let y = 4; y < h - 12; y++) {
      for (let x = 4; x < w - 12; x++) {
        if (!isWhite(x, y)) continue;
        // Tip is top-left of arrow: pixel just above-left must NOT be white
        if (isWhite(x - 1, y - 1) || isWhite(x, y - 1)) continue;
        let cnt = 0;
        for (let dy = 0; dy < 10; dy++) {
          for (let dx = 0; dx < 9; dx++) {
            if (isWhite(x + dx, y + dy)) cnt++;
          }
        }
        // Arrow triangle has ~28-55 white pixels in a 9x10 box (not a thin 1px letter, not a solid 90px box)
        if (cnt >= 22 && cnt <= 65 && cnt > bestScore) {
          bestScore = cnt;
          best = { x: (x / w) * 100, y: (y / h) * 100, score: cnt };
        }
      }
    }
    return best;
  }, b64);
}

async function moveCursorTo(page, targetX, targetY, tolerance = 2.2) {
  for (let iter = 0; iter < 10; iter++) {
    const pos = await findCursorPct(page);
    if (!pos) break;
    const dx = targetX - pos.x;
    const dy = targetY - pos.y;
    if (Math.abs(dx) <= tolerance && Math.abs(dy) <= tolerance) {
      return pos;
    }
    if (Math.abs(dx) > tolerance) {
      const key = dx > 0 ? 'ArrowRight' : 'ArrowLeft';
      const dist = Math.abs(dx);
      const ms = dist > 18 ? Math.min(550, Math.round(dist * 12)) : Math.max(45, Math.round(dist * 22));
      await tap(page, key, ms, 120);
    }
    if (Math.abs(dy) > tolerance) {
      const key = dy > 0 ? 'ArrowDown' : 'ArrowUp';
      const dist = Math.abs(dy);
      const ms = dist > 18 ? Math.min(550, Math.round(dist * 12)) : Math.max(45, Math.round(dist * 22));
      await tap(page, key, ms, 120);
    }
  }
  return findCursorPct(page);
}

async function run() {
  const statusRes = await fetch(`${baseUrl}/game-data/status?variant=ps1`);
  assert.equal(statusRes.status, 200);
  const st = await statusRes.json();
  report.serverStatus = {
    ready: st.ready,
    fixedReady: st.fixedReady,
    firmwareValid: st.files?.find(f => f.key === 'firmware')?.valid,
    mediaEntries: st.mediaLibrary?.entries?.map(e => ({ id: e.id, label: e.label, fileCount: e.fileCount }))
  };
  assert.equal(st.ready, true, 'PS1 server must report ready=true');
  assert.equal(st.fixedReady, true, 'PS1 firmware must be valid');
  assert.ok(st.mediaLibrary?.entries?.some(e => e.id === mediaId), `Missing PS1 media ${mediaId}`);

  // 1. Cold boot with fresh browser profile (PS1 BIOS -> Maxis -> Title -> New City)
  let page = await openPs1();
  const bootStats = await stats(page);
  assert.equal(bootStats.isolated, true, 'PS1 threaded core requires crossOriginIsolated');
  assert.ok(bootStats.width > 0 && bootStats.height > 0);

  // Wait for Sony BIOS -> Maxis logo (~1220 frames), tap Enter to skip intro FMV,
  // wait for SimCity 2000 title screen wipe (~2050 frames), then tap Enter -> 5-button Main Menu!
  await page.waitForFunction(
    () => (window.EmulationWasmModule?._Emulation_BrowserFrameCount?.() || 0) >= 1220,
    null,
    { timeout: 30000 }
  );
  await snap(page, 'maxis-logo');
  await tap(page, 'Enter', 200, 1200);
  await tap(page, 'Enter', 200, 1200);
  await page.waitForFunction(
    () => (window.EmulationWasmModule?._Emulation_BrowserFrameCount?.() || 0) >= 2050,
    null,
    { timeout: 30000 }
  );
  await snap(page, 'title-screen');
  await tap(page, 'Enter', 220, 2200);
  await snap(page, 'main-menu');

  // Move white arrow cursor pixel-accurately onto "Start New City" (50%, 42%)!
  const posStart = await moveCursorTo(page, 50, 42, 2.0);
  console.log('cursor on Start New City:', posStart);
  await snap(page, 'cursor-on-start-new-city');
  await tap(page, 'KeyK', 200, 1500);
  await snap(page, 'terrain-generation-start');

  // Wait for Terrain Generation (Creating Hills -> Smoothing -> Reticulating Splines -> "Name Your City" dialog)
  await page.waitForTimeout(24000);
  await snap(page, 'name-your-city-dialog');
  // Cursor is already parked on OK -> click KeyK (Cross) to accept "New City"
  await tap(page, 'KeyK', 200, 1800);
  await snap(page, 'difficulty-year-dialog');
  // Cursor is already parked on OK (Easy $20,000, 1900) -> click KeyK (Cross) to launch into the live isometric city!
  await tap(page, 'KeyK', 200, 6800);
  await snap(page, 'new-city-newspaper');
  // Dismiss "The Journal / The Courier" founding newspaper with KeyK (Cross)
  await tap(page, 'KeyK', 200, 1500);
  const mapBefore = await snap(page, 'city-map-before-build');

  // Start clip recording during active city building + F5 save!
  const rawWebm = path.join(outDir, 'capture.webm');
  const rawWav = path.join(outDir, 'capture.wav');
  if (recordClip) {
    await page.evaluate(() => window.__stereoCap?.start());
    await page.screencast.start({ path: rawWebm, size: { width: 1280, height: 720 } });
    report.steps.push('recording-started');
  }

  // 1. Move cursor pixel-accurately to Road icon on bottom-left toolbar (28%, 88%).
  //    Hovering over the icon auto-opens its 5-item submenu (green border), so move straight UP
  //    to the top-most Road item (28%, 30%) and click Cross (KeyK) ONCE to equip Road!
  const posRoadIcon = await moveCursorTo(page, 28, 88, 2.5);
  console.log('cursor on Road icon:', posRoadIcon);
  await snap(page, 'cursor-on-road-icon');
  const posRoadItem = await moveCursorTo(page, 28, 30, 2.5);
  console.log('cursor on Road item:', posRoadItem);
  await snap(page, 'cursor-on-road-item');
  await tap(page, 'KeyK', 180, 600);
  await snap(page, 'road-tool-equipped');

  // 2. Equipping a tool auto-hides toolbars (revealing full "Feb 1900 $20,000" HUD!) and places
  //    the isometric build cursor at screen center (50%, 50%, over water).
  //    Move LEFT 520ms onto wide-open flat tan buildable land (x~24%, y~50%)!
  await tap(page, 'ArrowLeft', 520, 250);
  await snap(page, 'cursor-on-flat-land');

  // 3. Build a 6-tile paved asphalt road (hold Cross + drag Down 320ms -> release Cross!)
  await page.keyboard.down('KeyK');
  await page.waitForTimeout(160);
  await page.keyboard.down('ArrowDown');
  await page.waitForTimeout(320);
  await page.keyboard.up('ArrowDown');
  await page.waitForTimeout(160);
  await snap(page, 'road-drag-preview');
  await page.keyboard.up('KeyK');
  await page.waitForTimeout(700);
  await snap(page, 'road-built-1');

  // 4. Build an intersecting paved road left (hold Cross + drag Left 220ms -> release Cross!)
  await page.keyboard.down('KeyK');
  await page.waitForTimeout(160);
  await page.keyboard.down('ArrowLeft');
  await page.waitForTimeout(220);
  await page.keyboard.up('ArrowLeft');
  await page.waitForTimeout(160);
  await page.keyboard.up('KeyK');
  await page.waitForTimeout(700);
  await snap(page, 'road-built-2');

  // 5. Build a parallel road branch up (hold Cross + drag Up 320ms -> release Cross!)
  await page.keyboard.down('KeyK');
  await page.waitForTimeout(160);
  await page.keyboard.down('ArrowUp');
  await page.waitForTimeout(320);
  await page.keyboard.up('ArrowUp');
  await page.waitForTimeout(160);
  await page.keyboard.up('KeyK');
  await page.waitForTimeout(700);
  await snap(page, 'road-built-3');

  // 6. Close the paved road loop right (hold Cross + drag Right 220ms!)
  await page.keyboard.down('KeyK');
  await page.waitForTimeout(160);
  await page.keyboard.down('ArrowRight');
  await page.waitForTimeout(220);
  await page.keyboard.up('ArrowRight');
  await page.waitForTimeout(160);
  await page.keyboard.up('KeyK');
  await page.waitForTimeout(700);
  await snap(page, 'road-loop-complete');

  // 7. Re-open toolbars with Circle (KeyL), hover Residential Zone (20%, 16%) -> move to Light Residential (20%, 28%) -> Cross!
  await tap(page, 'KeyL', 180, 500);
  await snap(page, 'toolbars-reopened');
  const posResIcon = await moveCursorTo(page, 20, 16, 2.5);
  console.log('cursor on Residential icon:', posResIcon);
  await snap(page, 'cursor-on-res-icon');
  const posResItem = await moveCursorTo(page, 20, 28, 2.5);
  console.log('cursor on Light Residential item:', posResItem);
  await snap(page, 'res-submenu-selected');
  await tap(page, 'KeyK', 180, 600);

  // Move LEFT 500ms from center onto flat tan land beside our paved road loop, then zone a Light Residential block!
  await tap(page, 'ArrowLeft', 500, 250);
  await tap(page, 'ArrowUp', 120, 200);
  await page.keyboard.down('KeyK');
  await page.waitForTimeout(160);
  await page.keyboard.down('ArrowDown');
  await page.waitForTimeout(240);
  await page.keyboard.up('ArrowDown');
  await page.keyboard.down('ArrowRight');
  await page.waitForTimeout(220);
  await page.keyboard.up('ArrowRight');
  await page.waitForTimeout(160);
  await snap(page, 'res-drag-preview');
  await page.keyboard.up('KeyK');
  await page.waitForTimeout(1800);

  const mapAfter = await snap(page, 'city-map-after-build');
  assert.notEqual(mapBefore.sha256, mapAfter.sha256, 'PS1 SimCity 2000 must visibly respond to city-building input');
  assert.ok(mapAfter.frames > mapBefore.frames && mapAfter.audio > mapBefore.audio);

  // F5 quicksave -> wait for completion & IndexedDB save
  await tap(page, 'F5', 160, 200);
  await page.waitForFunction(
    () => window.EmulationWasmModule?._Emulation_BrowserStateOperationStatus?.() === 2 &&
          document.documentElement.dataset.emulationPersistence === 'saved',
    null,
    { timeout: 15000 }
  );
  await page.waitForTimeout(1000);
  await snap(page, 'after-f5-save');
  report.saved = true;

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

  // Full browser restart with same profile -> F9 restore -> verify state survives restart
  await context.close();
  context = null;
  page = await openPs1();
  await tap(page, 'F9', 160, 200);
  await page.waitForFunction(
    () => window.EmulationWasmModule?._Emulation_BrowserStateOperationStatus?.() === 3,
    null,
    { timeout: 15000 }
  );
  await page.waitForTimeout(1000);
  const restoredSnap = await snap(page, 'after-restart-f9-restore');
  await tap(page, 'ArrowLeft', 450, 400);
  const movedAfterRestore = await snap(page, 'after-restore-move');
  assert.ok(movedAfterRestore.frames > restoredSnap.frames && movedAfterRestore.audio > restoredSnap.audio);
  assert.deepEqual(report.errors, [], `Unexpected errors: ${report.errors.join('; ')}`);
  report.ok = true;
}

run().catch(err => {
  report.ok = false;
  report.failure = err.stack || err.message || String(err);
  process.exitCode = 1;
}).finally(async () => {
  if (context) await context.close().catch(() => {});
  fs.rmSync(profileDir, { recursive: true, force: true });
  fs.writeFileSync(path.join(outDir, 'report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(report.ok ? `PASS PS1 SimCity 2000 Chrome verification -> ${outDir}/report.json` : `FAIL: ${report.failure}`);
});
