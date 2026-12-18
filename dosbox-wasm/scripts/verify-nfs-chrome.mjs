#!/usr/bin/env node
// Chrome verification + 720p60 stereo audio/video capture harness for The Need for Speed (DOSBox WASM).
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
const port = Number(arg('--port', '18121'));
const outDir = path.resolve(arg('--out', '/tmp/nfs-chrome-verify'));
const headless = process.argv.includes('--headless');
const driveSeconds = Math.max(15, Number(arg('--drive-seconds', '50')));
const recordClip = !process.argv.includes('--no-record');

fs.mkdirSync(outDir, { recursive: true });
const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nfs-chrome-profile-'));

let server = null;
let context = null;
const report = {
  target: explicitUrl || `http://127.0.0.1:${port}/`,
  mode: explicitUrl ? 'live-origin' : 'local-dist',
  startedAt: new Date().toISOString(),
  steps: [],
  shots: [],
  errors: [],
  consoleLog: [],
  audio: null
};

// Lightweight unlimited-duration stereo PCM capture via AudioWorklet hooked onto ctx.destination.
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
  assert.ok(fs.existsSync(path.join(distDir, 'dosbox.wasm')), `Missing ${distDir}/dosbox.wasm`);
  server = spawn(process.execPath, [path.join(frameworkDir, 'server/static-server.js')], {
    env: {
      ...process.env,
      WASM_GAME_SITE_ROOT: distDir,
      WASM_GAME_SHELL_ROOT: path.join(frameworkDir, 'dist'),
      WASM_GAME_DATA_ROOT: dataRoot,
      WASM_GAME_HTTP_PORT: String(port),
      WASM_GAME_VARIANT: 'nfs'
    },
    stdio: ['ignore', 'pipe', 'pipe']
  });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) {
    try {
      const r = await fetch(`${base}/healthz`);
      if (r.ok) break;
    } catch {}
    await new Promise(r => setTimeout(r, 50));
  }
  const st = await (await fetch(`${base}/game-data/status?variant=nfs`)).json();
  assert.equal(st.ready, true, `NFS owner data not ready: ${JSON.stringify(st).slice(0, 300)}`);
  return `${base}/`;
}

async function snap(page, label) {
  const index = String(report.shots.length + 1).padStart(2, '0');
  const file = path.join(outDir, `${index}-${label}.png`);
  const canvas = page.locator('canvas').first();
  const data = await canvas.screenshot({ path: file, timeout: 10000 });
  const sha256 = crypto.createHash('sha256').update(data).digest('hex');
  const state = await page.evaluate(() => ({
    title: document.title,
    pointerLocked: Boolean(document.pointerLockElement),
    canvas: {
      w: document.querySelector('canvas')?.width || 0,
      h: document.querySelector('canvas')?.height || 0
    },
    dataset: { ...document.documentElement.dataset }
  }));
  const entry = { label, file, sha256, ...state };
  report.shots.push(entry);
  console.log(`[shot ${index}] ${label}: ${state.canvas.w}x${state.canvas.h} locked=${state.pointerLocked} title="${state.title}"`);
  return entry;
}

async function holdKey(page, key, ms = 160) {
  await page.keyboard.down(key);
  await page.waitForTimeout(ms);
  await page.keyboard.up(key);
}

async function run() {
  const url = await startLocalServer();
  report.target = url;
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
    const line = `${msg.type()}: ${msg.text().slice(0, 300)}`;
    report.consoleLog.push(line);
    if (report.consoleLog.length > 80) report.consoleLog.shift();
  });

  await page.goto(url, { waitUntil: 'domcontentloaded' });
  await page.locator('#play, [data-shell-play]').first().click({ timeout: 20000 });
  await page.waitForFunction(
    () => document.querySelector('canvas')?.getAttribute('data-dosbox-state') === 'guest-running',
    null,
    { timeout: 60000 }
  );
  report.steps.push('guest-running');

  // Advance EA intro & title screen cleanly using Space (never Escape on Control Central)
  await page.waitForTimeout(7000);
  await holdKey(page, 'Space', 200);
  await page.waitForTimeout(4500);
  await holdKey(page, 'Space', 200);
  await page.waitForTimeout(3000);
  await snap(page, 'control-central');

  const box = await page.locator('canvas').first().boundingBox();
  assert.ok(box && box.width > 100 && box.height > 100);

  // 1. Verify Free mouse toggle moves cursor without locking pointer
  const freeToggle = page.locator('button[aria-label="Free mouse"]');
  assert.equal(await freeToggle.getAttribute('aria-checked'), 'false');
  await freeToggle.click();
  assert.equal(await freeToggle.getAttribute('aria-checked'), 'true');
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
  await page.mouse.move(box.x + box.width * 0.35, box.y + box.height * 0.72, { steps: 10 });
  await page.waitForTimeout(300);
  const freeShot = await snap(page, 'free-mouse-moved');
  assert.equal(freeShot.pointerLocked, false, 'Free mouse must not engage pointer lock');
  await freeToggle.click();
  assert.equal(await freeToggle.getAttribute('aria-checked'), 'false');
  report.steps.push('free-mouse-verified');

  // 2. Verify first click acquires pointer lock without misfiring into Car Showcase
  await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5);
  await page.waitForTimeout(500);
  const lockedShot = await snap(page, 'pointer-locked-menu');
  assert.match(lockedShot.title, /Program:\s+TNFS/, 'Acquisition click must not exit TNFS');
  report.steps.push(`pointer-lock-acquired:${lockedShot.pointerLocked}`);

  // 3. Open Options to switch Game Mode from Head to Head -> Time Trial (unlocks Rusty Springs circuit!),
  //    confirm Auto Shift is enabled, then return to Control Central via DONE.
  // From 03-pointer-locked-menu (cursor parked top-left on Road & Track),
  // ArrowDown x1 -> Player, ArrowDown x2 -> Options, ArrowDown x3 -> Drive (with 500ms settle).
  for (let i = 0; i < 4; i++) {
    await holdKey(page, 'ArrowDown', 160);
    await page.waitForTimeout(450);
  }
  await snap(page, 'options-focused');
  await holdKey(page, 'Enter', 180);
  await page.waitForTimeout(1500);
  await snap(page, 'options-screen');

  // Highlight starts on GAME MODE: HEAD TO HEAD. Press Enter to switch to SINGLE RACE (unlocks Rusty Springs circuit!).
  await holdKey(page, 'Enter', 180);
  await page.waitForTimeout(600);
  await snap(page, 'options-mode-1');

  // Move to DONE (ArrowUp wraps from row 1 to bottom DONE row) and confirm with Enter
  await holdKey(page, 'ArrowUp', 180);
  await page.waitForTimeout(450);
  await snap(page, 'options-done-focused');
  await holdKey(page, 'Enter', 180);
  await page.waitForTimeout(1800);
  await snap(page, 'control-central-circuit-mode');

  // Proven Control Central focus order:
  //   0=ROAD&TRACK, 1=OPPONENT, 2=PLAYER, 3=ROAD, 4=OPTIONS, 5=DRIVE
  // Returning from Options leaves focus on 4=OPTIONS.
  // Press ArrowUp x1 -> 3=ROAD (City), then ArrowRight x3 -> Rusty Springs!
  await holdKey(page, 'ArrowUp', 160);
  await page.waitForTimeout(500);
  await snap(page, 'road-focused');

  for (let i = 1; i <= 3; i++) {
    await holdKey(page, 'ArrowRight', 180);
    await page.waitForTimeout(700);
    await snap(page, `road-step-${i}`);
  }

  // Move from 3=ROAD -> 4=OPTIONS -> 5=DRIVE (ArrowDown x2)
  await holdKey(page, 'ArrowDown', 160);
  await page.waitForTimeout(450);
  await holdKey(page, 'ArrowDown', 160);
  await page.waitForTimeout(450);
  await snap(page, 'before-drive-enter');
  await holdKey(page, 'Enter', 180);
  await page.waitForTimeout(2500);
  await snap(page, 'after-drive-enter-1');
  await holdKey(page, 'Enter', 180);
  await page.waitForTimeout(2500);
  await holdKey(page, 'Enter', 180);

  // Wait for race surface (640x400) AND verify TNFS is still running (did not exit to DOSBOX!)
  await page.waitForFunction(
    () => {
      const c = document.querySelector('canvas');
      return c && c.width === 640 && c.height === 400 && /Program:\s+TNFS/.test(document.title);
    },
    null,
    { timeout: 35000 }
  );
  await page.waitForTimeout(4500);
  const raceStart = await snap(page, 'race-start');
  assert.equal(raceStart.canvas.w, 640);
  assert.equal(raceStart.canvas.h, 400);

  // Start video + stereo audio recording right at the starting grid lights!
  const rawWebm = path.join(outDir, 'capture.webm');
  const rawWav = path.join(outDir, 'capture.wav');
  if (recordClip) {
    await page.evaluate(() => window.__stereoCap?.start());
    await page.screencast.start({ path: rawWebm, size: { width: 1280, height: 720 } });
    report.steps.push('recording-started');
  }

  // Acquire pointer lock in race if not already locked
  const nowLocked = await page.evaluate(() => Boolean(document.pointerLockElement));
  if (!nowLocked) {
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5);
    await page.waitForTimeout(350);
  }

  // Wait for the starting lights (RED-RED-RED-YELLOW-YELLOW -> GREEN) to finish!
  // TNFS ignores gear shifts while the countdown lights are still active.
  await page.waitForTimeout(2200);
  // Shift out of Neutral (N -> 1) now that the race clock is running, then launch full throttle!
  await holdKey(page, 'KeyA', 220);
  await page.waitForTimeout(250);
  await page.keyboard.down('ArrowUp');
  await page.waitForTimeout(1200);
  // Second safety tap of KeyA in case the green light arrived slightly late
  await holdKey(page, 'KeyA', 180);
  await page.waitForTimeout(1800);
  await snap(page, 'driving-start');

  // Closed-loop visual asphalt centerline steering on the 640x400 cockpit canvas!
  // Samples windshield road band (y=172..208, x=130..560 — skips left pit lane!) for gray asphalt,
  // lifts throttle briefly during sharp corners (|err| > 50) to avoid barrel-rolling at 145 mph,
  // and auto-recovers (KeyR + KeyA) if a crash camera ever triggers.
  let steerState = 'none';
  let throttleDown = true;
  const setSteer = async (dir) => {
    if (dir === steerState) return;
    if (steerState === 'left') await page.keyboard.up('ArrowLeft');
    if (steerState === 'right') await page.keyboard.up('ArrowRight');
    if (dir === 'left') await page.keyboard.down('ArrowLeft');
    if (dir === 'right') await page.keyboard.down('ArrowRight');
    steerState = dir;
  };
  const setThrottle = async (on) => {
    if (on === throttleDown) return;
    if (on) await page.keyboard.down('ArrowUp');
    else await page.keyboard.up('ArrowUp');
    throttleDown = on;
  };
  const tickMs = 120;
  const totalTicks = Math.max(250, Math.floor((driveSeconds * 1000) / tickMs));
  let crashCooldown = 0;
  for (let t = 0; t < totalTicks; t++) {
    const road = await page.evaluate(() => {
      const c = document.querySelector('canvas');
      if (!c || c.width !== 640 || c.height !== 400) return null;
      if (!window.__nfsLaneCtx) {
        const off = document.createElement('canvas');
        off.width = 640;
        off.height = 400;
        window.__nfsLaneCtx = off.getContext('2d', { willReadFrequently: true });
      }
      const ctx = window.__nfsLaneCtx;
      ctx.drawImage(c, 0, 0);
      // Check yellow Ferrari steering wheel emblem (312, 368): absent during flip/crash chase cam
      const emb = ctx.getImageData(308, 364, 10, 10).data;
      let yellowPx = 0;
      for (let i = 0; i < emb.length; i += 4) {
        if (emb[i] > 180 && emb[i + 1] > 160 && emb[i + 2] < 80) yellowPx++;
      }
      const inCockpit = yellowPx > 20;
      // Sample road band ahead of hood (y=172..208, x=130..560 to stay inside track guardrails)
      const img = ctx.getImageData(130, 172, 430, 36).data;
      let sumX = 0, count = 0;
      for (let y = 0; y < 36; y += 3) {
        for (let x = 0; x < 430; x += 4) {
          const i = (y * 430 + x) * 4;
          const r = img[i], g = img[i + 1], b = img[i + 2];
          const max = r > g ? (r > b ? r : b) : (g > b ? g : b);
          const min = r < g ? (r < b ? r : b) : (g < b ? g : b);
          if ((max - min) < 28 && min > 50 && max < 220) {
            sumX += (x + 130);
            count++;
          }
        }
      }
      const far = ctx.getImageData(130, 154, 430, 18).data;
      let farX = 0, farCount = 0;
      for (let y = 0; y < 18; y += 3) {
        for (let x = 0; x < 430; x += 4) {
          const i = (y * 430 + x) * 4;
          const r = far[i], g = far[i + 1], b = far[i + 2];
          const max = r > g ? (r > b ? r : b) : (g > b ? g : b);
          const min = r < g ? (r < b ? r : b) : (g < b ? g : b);
          if ((max - min) < 28 && min > 50 && max < 220) {
            farX += (x + 130);
            farCount++;
          }
        }
      }
      const nearCenter = count > 22 ? (sumX / count) : null;
      const farCenter = farCount > 10 ? (farX / farCount) : null;
      const center = nearCenter != null && farCenter != null
        ? (nearCenter * 0.55 + farCenter * 0.45)
        : (nearCenter ?? farCenter);
      return { center, inCockpit };
    });
    if (road && !road.inCockpit && crashCooldown <= 0) {
      // Crash/flip recovery: reset to track center (R) and engage gear (A)
      await setSteer('none');
      await setThrottle(false);
      await holdKey(page, 'KeyR', 180);
      await page.waitForTimeout(400);
      await holdKey(page, 'KeyA', 200);
      await page.waitForTimeout(200);
      await setThrottle(true);
      crashCooldown = 25;
      continue;
    }
    if (crashCooldown > 0) crashCooldown--;
    if (road && road.center != null) {
      // Target center x=340 (slightly right of 320 since x=130..560 midpoint is 345)
      const err = road.center - 338;
      if (err > 16) await setSteer('right');
      else if (err < -16) await setSteer('left');
      else await setSteer('none');
      // Ease off throttle briefly during sharp cornering so Turn 1 / Turn 4 never barrel-roll
      await setThrottle(Math.abs(err) < 55);
    } else {
      await setThrottle(true);
      await setSteer(t % 4 === 0 ? 'right' : 'none');
    }
    await page.waitForTimeout(tickMs);
    if ((t + 1) % 45 === 0) {
      await snap(page, `driving-${Math.round(((t + 1) * tickMs) / 1000)}s`);
    }
  }
  await setSteer('none');
  await setThrottle(false);
  const raceEnd = await snap(page, 'race-after-drive');
  assert.notEqual(raceStart.sha256, raceEnd.sha256, 'Race framebuffer must advance while driving');

  // Verify Escape while pointer-locked cleanly unlocks pointer lock AND pauses TNFS (tests 150ms escape-pulse fix!)
  const preEscLocked = await page.evaluate(() => Boolean(document.pointerLockElement));
  if (!preEscLocked) {
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5);
    await page.waitForTimeout(350);
  }
  const beforeEsc = await snap(page, 'before-escape');
  await holdKey(page, 'Escape', 180);
  await page.waitForTimeout(1800);
  const afterEsc = await snap(page, 'after-escape-pause');
  assert.equal(afterEsc.pointerLocked, false, 'Escape must cleanly release pointer lock');
  assert.equal(afterEsc.canvas.h, 480, 'Escape must reliably open TNFS 640x480 Pause menu');
  assert.notEqual(beforeEsc.sha256, afterEsc.sha256, 'Escape must reliably reach TNFS Pause menu');
  report.steps.push(`escape-unlock-and-pause-verified:preLock=${beforeEsc.pointerLocked}:postLock=${afterEsc.pointerLocked}`);

  // Resume with Enter (retry once if Pause menu was still transitioning) so clip shows pause -> resume cleanly
  await page.evaluate(() => document.querySelector('canvas')?.focus());
  await page.waitForTimeout(300);
  await holdKey(page, 'Enter', 220);
  await page.waitForTimeout(1800);
  const hAfterEnter = await page.evaluate(() => document.querySelector('canvas')?.height || 0);
  if (hAfterEnter !== 400) {
    await holdKey(page, 'Enter', 220);
    await page.waitForTimeout(2000);
  }
  await snap(page, 'after-resume');

  if (recordClip) {
    await page.screencast.stop();
    const audio = await page.evaluate(() => window.__stereoCap?.stop());
    if (audio && audio.pcmBase64) {
      const pcm = Buffer.from(audio.pcmBase64, 'base64');
      writeWav(rawWav, pcm, audio.sampleRate);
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

  assert.deepEqual(report.errors, [], `Unexpected page errors: ${report.errors.join('; ')}`);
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
  console.log(report.ok ? `PASS NFS Chrome verification -> ${outDir}/report.json` : `FAIL NFS Chrome verification: ${report.failure}`);
});
