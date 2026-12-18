// Verify a two-client Counter-Strike 1.6 multiplayer session with YaPB bots
// in Chrome against a local GoldSrc signaling gateway + dedicated CS host.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, realpath, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright-core';

const { values } = parseArgs({
  options: {
    url: { type: 'string' },
    out: { type: 'string' },
    bots: { type: 'string' },
    map: { type: 'string' },
    'rcon-origin': { type: 'string' },
    'rcon-user': { type: 'string' },
    'rcon-password': { type: 'string' },
    record: { type: 'boolean' }
  }
});

const rawUrl = values.url || process.env.GOLDSOURCE_TEST_URL;
assert(rawUrl, 'Set --url or GOLDSOURCE_TEST_URL to a local GoldSrc origin (e.g. http://127.0.0.1:4288/)');
assert(values.out, 'Set --out to a new private output directory outside the repository');

const baseUrl = new URL(rawUrl);
assert(
  baseUrl.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(baseUrl.hostname),
  'Expected an HTTP loopback GoldSrc test origin'
);
baseUrl.searchParams.set('game', 'counter-strike');

const expectedBots = Number(values.bots ?? 4);
const expectedMap = values.map || 'de_dust2';
assert(Number.isInteger(expectedBots) && expectedBots >= 0 && expectedBots <= 15, '--bots must be 0..15');

const outDir = path.resolve(values.out);
const repoRoot = await realpath(fileURLToPath(new URL('../../', import.meta.url)));
const parentDir = await realpath(path.dirname(outDir));
assert(
  parentDir !== repoRoot && !parentDir.startsWith(repoRoot + path.sep),
  'Keep Chrome profiles, logs, and screenshots outside the repository'
);
await mkdir(outDir, { mode: 0o700 });

const rconOrigin = values['rcon-origin'] || process.env.CS_RCON_ORIGIN || '';
const rconUser = values['rcon-user'] || process.env.CS_RCON_USER || 'proof';
const rconPassword = values['rcon-password'] || process.env.CS_RCON_PASSWORD || '';

async function sendRcon(command) {
  if (!rconOrigin || !rconPassword) return false;
  const { salt } = await (await fetch(`${rconOrigin}/v1/auth`, { signal: AbortSignal.timeout(5000) })).json();
  const auth = await fetch(`${rconOrigin}/v1/auth`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username: rconUser,
      passwordHash: createHash('sha512').update(rconPassword + salt).digest('hex')
    }),
    signal: AbortSignal.timeout(5000)
  });
  assert.equal(auth.status, 200, 'RCON auth failed');
  const { token } = await auth.json();
  const res = await fetch(`${rconOrigin}/v1/rcon`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ command }),
    signal: AbortSignal.timeout(5000)
  });
  assert.equal(res.status, 204, `RCON ${command} failed with ${res.status}`);
  return true;
}

function parseStatus(logText) {
  const mapMatches = [...logText.matchAll(/map:\s+(\S+)\s+at\s+(-?\d+)\s+x,\s+(-?\d+)\s+y,\s+(-?\d+)\s+z/g)];
  const playersMatches = [...logText.matchAll(/players:\s+(\d+)\s+active\s+\((\d+)\s+max\)/g)];
  const lastHeaderIdx = logText.lastIndexOf('# score ping dev  playtime name');
  const rosterBlock = lastHeaderIdx >= 0 ? logText.slice(lastHeaderIdx).split('\n').slice(1, 25) : [];
  const bots = [];
  const humans = [];
  for (const rawLine of rosterBlock) {
    const line = rawLine.replace(/^\[[^\]]+\]\s*/, '');
    if (!line.trim()) continue;
    const botMatch = line.match(/^\s*(\d+)\s+(-?\d+)\s+Bot\s+\S+\s+\S+\s+(.+?)\s*$/);
    if (botMatch) {
      bots.push(botMatch[3].trim());
      continue;
    }
    const humanMatch = line.match(/^\s*(\d+)\s+(-?\d+)\s+\d+\s+\S+\s+[\d.]+\s+(.+?)\s*$/);
    if (humanMatch) {
      humans.push(humanMatch[3].trim());
      continue;
    }
    if (/^(?:hostname:|version:|map:|players:)/.test(line)) break;
  }
  const mapMatch = mapMatches.at(-1);
  const playersMatch = playersMatches.at(-1);
  return {
    map: mapMatch?.[1] || null,
    origin: mapMatch ? [Number(mapMatch[2]), Number(mapMatch[3]), Number(mapMatch[4])] : null,
    activeHumans: playersMatch ? Number(playersMatch[1]) : 0,
    maxPlayers: playersMatch ? Number(playersMatch[2]) : 0,
    bots,
    humans
  };
}

function parseViewpos(logText) {
  const orgMatches = [...logText.matchAll(/\borg \(([^)]+)\)/g)];
  const angMatches = [...logText.matchAll(/\bang \(([^)]+)\)/g)];
  const org = orgMatches.at(-1)?.[1]?.trim().split(/\s+/).map(Number) || null;
  const ang = angMatches.at(-1)?.[1]?.trim().split(/\s+/).map(Number) || null;
  return {
    org: org?.length === 3 && org.every(Number.isFinite) ? org : null,
    ang: ang?.length === 3 && ang.every(Number.isFinite) ? ang : null
  };
}

const executablePath = process.env.GOLDSOURCE_CHROME || '/opt/google/chrome/chrome';

async function launchClient(tag, playerName) {
  const profileDir = path.join(outDir, `profile-${tag}`);
  await mkdir(profileDir, { mode: 0o700 });
  const context = await chromium.launchPersistentContext(profileDir, {
    executablePath,
    chromiumSandbox: true,
    headless: false,
    viewport: { width: 1280, height: 720 },
    serviceWorkers: 'block',
    ignoreDefaultArgs: ['--mute-audio'],
    args: ['--no-first-run', '--no-default-browser-check', '--ozone-platform=x11']
  });
  const page = context.pages()[0];
  const errors = [];
  const consoleLines = [];
  page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
  page.on('crash', () => errors.push('Chrome tab crashed'));
  page.on('response', res => {
    if (res.status() >= 400) errors.push(`HTTP ${res.status()} ${new URL(res.url()).pathname}`);
  });
  page.on('console', msg => {
    const text = msg.text();
    consoleLines.push(text);
    if (/abort\(|wasm trap|runtimeerror:|memory access out of bounds|host_error|sys_error/i.test(text)) {
      errors.push(`console: ${text.slice(0, 240)}`);
    }
  });
  if (values.record && tag === 'alpha') {
    await page.addInitScript(() => {
      const orig = AudioContext.prototype.createScriptProcessor;
      AudioContext.prototype.createScriptProcessor = function (...args) {
        const node = orig.apply(this, args);
        if (args[1] === 0) window.__csAudioNode = node;
        return node;
      };
    });
  }

  const history = () => page.evaluate(() => window.__goldsourceEngineHistory?.join('\n') ?? '');
  const clearHistory = () => page.evaluate(() => { window.__goldsourceEngineHistory = []; });
  const exec = cmd => page.evaluate(s => window.WasmGameAdapter.executeCommand(s), cmd);
  const state = () => page.evaluate(() => {
    const d = document.documentElement.dataset;
    const c = document.querySelector('#canvas');
    const contexts = window.__csXash?.em?.Module?.goldsourceAudioContexts?.() || [];
    return {
      engineState: d.goldsourceState || null,
      shellState: d.shellEngineState || null,
      identity: d.goldsourceIdentity || null,
      captured: d.shellInputCaptured === 'true',
      pointerLock: Boolean(c && document.pointerLockElement === c),
      focused: document.hasFocus() && !document.hidden,
      canvas: c ? [c.width, c.height] : [0, 0],
      fps: d.goldsourceRenderedFps || null,
      audioStates: [...new Set(contexts.map(a => a?.state).filter(Boolean))],
      frames: window.__csXash?.em?.Module?.goldsourceFrameCount ?? 0,
      netSent: window.__csXash?.diagSent ?? 0,
      netRecv: window.__csXash?.diagRecv ?? 0
    };
  });
  const shot = label => page.screenshot({ path: path.join(outDir, `${tag}-${label}.jpg`), quality: 86, timeout: 7000 });

  async function waitForState(target, timeout = 90000) {
    await page.waitForFunction(
      expected => {
        const s = document.documentElement.dataset.goldsourceState;
        if (s === 'crashed') throw new Error('Engine crashed');
        return s === expected;
      },
      target,
      { timeout }
    );
  }

  async function queryStatus() {
    await page.bringToFront();
    await page.waitForTimeout(150);
    await clearHistory();
    await exec('status');
    await exec('viewpos');
    await page.waitForFunction(
      () => {
        const lines = window.__goldsourceEngineHistory || [];
        return lines.some(l => l.includes('players:')) && lines.some(l => l.includes('org ('));
      },
      undefined,
      { timeout: 10000 }
    );
    await page.waitForTimeout(350);
    const log = await history();
    return { ...parseStatus(log), viewpos: parseViewpos(log), raw: log };
  }

  async function startRecording() {
    if (!values.record || tag !== 'alpha') return null;
    return page.evaluate(() => {
      const c = document.querySelector('#canvas');
      const stream = c.captureStream(30);
      const audio = window.__csAudioNode;
      if (audio) {
        const tap = audio.context.createMediaStreamDestination();
        audio.connect(tap);
        window.__csDisconnectAudio = () => { try { audio.disconnect(tap); } catch {} };
        const track = tap.stream.getAudioTracks()[0];
        if (track) stream.addTrack(track);
      }
      const rec = window.__csRecorder = new MediaRecorder(stream, {
        mimeType: 'video/webm;codecs=vp8,opus',
        videoBitsPerSecond: 5000000
      });
      const chunks = [];
      window.__csClipReady = new Promise((resolve, reject) => {
        rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
        rec.onstop = () => {
          stream.getTracks().forEach(t => t.stop());
          window.__csDisconnectAudio?.();
          window.__csClip = new Blob(chunks, { type: 'video/webm' });
          resolve(window.__csClip.size);
        };
        rec.onerror = reject;
      });
      rec.start(500);
      return { width: c.width, height: c.height, tracks: stream.getTracks().map(t => t.kind) };
    });
  }

  async function stopRecording(filename = 'cs-multiplayer.webm') {
    if (!values.record || tag !== 'alpha') return 0;
    const size = await page.evaluate(() => {
      if (!window.__csRecorder) return 0;
      window.__csRecorder.stop();
      return window.__csClipReady;
    });
    if (!size) return 0;
    const chunks = [];
    for (let offset = 0; offset < size; offset += 512 * 1024) {
      const b64 = await page.evaluate(off => new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(r.result.split(',')[1]);
        r.onerror = reject;
        r.readAsDataURL(window.__csClip.slice(off, off + 512 * 1024));
      }), offset);
      chunks.push(Buffer.from(b64, 'base64'));
    }
    await writeFile(path.join(outDir, filename), Buffer.concat(chunks), { mode: 0o600 });
    return size;
  }

  await page.bringToFront();
  await page.goto(baseUrl.href, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#play:enabled', { timeout: 30000 });
  const nameField = page.locator('#player-name');
  if (await nameField.isVisible()) await nameField.fill(playerName);
  await page.click('#play');
  await waitForState('menu', 90000);
  await page.waitForTimeout(800);
  await shot('menu');

  // Press Enter on the managed Join Game menu item.
  await page.keyboard.press('Enter', { delay: 80 });
  await waitForState('gameplay', 60000);
  await page.waitForTimeout(1500);
  await shot('joined');

  // Select Terrorist team (1) + player model (1 or 2).
  await page.keyboard.press('1', { delay: 80 });
  await page.waitForTimeout(550);
  await page.keyboard.press(tag === 'alpha' ? '1' : '2', { delay: 80 });
  await page.waitForTimeout(900);

  async function ensureGameplay() {
    await page.bringToFront();
    await page.waitForTimeout(200);
    const cur = await state();
    if (cur.engineState === 'paused') {
      await page.keyboard.press('Enter', { delay: 80 });
      await waitForState('gameplay', 10000);
      await page.waitForTimeout(350);
    }
  }

  return { tag, playerName, context, page, errors, consoleLines, history, clearHistory, exec, state, shot, waitForState, queryStatus, ensureGameplay, startRecording, stopRecording };
}

const report = {
  startedAt: new Date().toISOString(),
  url: baseUrl.href,
  expectedMap,
  expectedBots,
  passed: false
};

let alpha = null;
let beta = null;

try {
  // Launch Alpha first so its WebRTC signaling completes before Beta connects.
  alpha = await launchClient('alpha', 'CSAlpha');
  const alphaInitial = await alpha.queryStatus();
  report.alphaInitial = {
    map: alphaInitial.map,
    activeHumans: alphaInitial.activeHumans,
    bots: alphaInitial.bots,
    humans: alphaInitial.humans
  };
  assert.equal(alphaInitial.map, expectedMap, `Expected map ${expectedMap}, got ${alphaInitial.map}`);
  assert(alphaInitial.bots.length >= expectedBots, `Expected >= ${expectedBots} YaPB bots, got ${alphaInitial.bots.length}`);
  assert(alphaInitial.humans.includes('CSAlpha'), `Missing CSAlpha in status: ${JSON.stringify(alphaInitial.humans)}`);

  beta = await launchClient('beta', 'CSBeta');

  // If RCON is configured for an isolated test server, restart round so both humans spawn live side-by-side.
  if (await sendRcon('mp_freezetime 0')) {
    await sendRcon('sv_restart 1');
    await alpha.page.waitForTimeout(2500);
  } else {
    await alpha.page.waitForTimeout(1500);
  }

  // Verify both clients appear together on the same server alongside YaPB bots.
  // Resume to gameplay before capturing first-person screenshots because switching
  // Chrome windows triggers captureLost -> pause menu on the backgrounded client.
  await alpha.ensureGameplay();
  const alphaRoster = await alpha.queryStatus();
  await alpha.shot('spawned');
  await beta.ensureGameplay();
  const betaRoster = await beta.queryStatus();
  await beta.shot('spawned');
  report.rosterAlpha = {
    map: alphaRoster.map,
    activeHumans: alphaRoster.activeHumans,
    botsCount: alphaRoster.bots.length,
    humans: alphaRoster.humans,
    origin: alphaRoster.origin,
    viewpos: alphaRoster.viewpos
  };
  report.rosterBeta = {
    map: betaRoster.map,
    activeHumans: betaRoster.activeHumans,
    botsCount: betaRoster.bots.length,
    humans: betaRoster.humans,
    origin: betaRoster.origin,
    viewpos: betaRoster.viewpos
  };
  for (const [label, r] of [['alpha', alphaRoster], ['beta', betaRoster]]) {
    assert.equal(r.map, expectedMap, `${label} wrong map ${r.map}`);
    assert(r.activeHumans >= 2, `${label} expected >= 2 active humans, got ${r.activeHumans}`);
    assert(r.bots.length >= expectedBots, `${label} expected >= ${expectedBots} bots, got ${r.bots.length}`);
    assert(r.humans.includes('CSAlpha') && r.humans.includes('CSBeta'),
      `${label} missing both humans in roster: ${JSON.stringify(r.humans)}`);
  }

  // Test Beta pointer lock, mouse look, and WASD movement first (while recording isn't paused on Alpha).
  await beta.ensureGameplay();
  const betaPreState = await beta.state();
  await beta.page.locator('#canvas').click({ timeout: 5000 });
  await beta.page.waitForTimeout(350);
  const betaLockedState = await beta.state();
  assert(betaLockedState.pointerLock, 'Beta failed to acquire pointer lock');

  const betaBeforeMove = await beta.queryStatus();
  await beta.exec('say "Beta moving on de_dust2"');
  await beta.page.mouse.move(720, 360, { steps: 10 });
  await beta.page.waitForTimeout(150);
  await beta.page.keyboard.down('w');
  await beta.page.waitForTimeout(900);
  await beta.page.keyboard.up('w');
  await beta.page.waitForTimeout(250);
  const betaAfterMove = await beta.queryStatus();
  const betaDist = Math.hypot(
    betaAfterMove.viewpos.org[0] - betaBeforeMove.viewpos.org[0],
    betaAfterMove.viewpos.org[1] - betaBeforeMove.viewpos.org[1]
  );
  await beta.shot('moved');
  report.betaMovement = {
    before: betaBeforeMove.viewpos,
    after: betaAfterMove.viewpos,
    horizontalDist: Number(betaDist.toFixed(2)),
    framesAdvanced: (await beta.state()).frames - betaPreState.frames,
    locked: betaLockedState.pointerLock,
    canvas: betaLockedState.canvas,
    audioStates: betaLockedState.audioStates
  };
  assert(betaDist > 8, `Beta did not move enough (${betaDist.toFixed(2)} units)`);

  // Foreground Alpha, resume to gameplay, acquire pointer lock, start clean foreground WebM recording,
  // move/look/fire/show live TAB scoreboard with both humans + bots, pause/resume, disconnect.
  await alpha.ensureGameplay();
  const alphaPreState = await alpha.state();
  await alpha.page.locator('#canvas').click({ timeout: 5000 });
  await alpha.page.waitForTimeout(350);
  const alphaLockedState = await alpha.state();
  assert(alphaLockedState.pointerLock, 'Alpha failed to acquire pointer lock');
  assert(alphaLockedState.canvas[0] > 0 && alphaLockedState.canvas[1] > 0, 'Alpha empty canvas');

  report.recording = await alpha.startRecording();
  const alphaBeforeMove = await alpha.queryStatus();
  await alpha.exec('say "Alpha and Beta live on de_dust2"');
  await alpha.page.waitForTimeout(500);
  await alpha.page.mouse.move(780, 360, { steps: 15 });
  await alpha.page.waitForTimeout(300);
  await alpha.page.keyboard.down('w');
  await alpha.page.waitForTimeout(1800);
  await alpha.page.keyboard.up('w');
  await alpha.page.mouse.move(620, 360, { steps: 15 });
  await alpha.page.waitForTimeout(250);
  await alpha.page.mouse.click(620, 360, { delay: 110 });
  await alpha.page.waitForTimeout(350);
  await alpha.page.mouse.click(620, 360, { delay: 110 });
  await alpha.page.waitForTimeout(450);
  await alpha.page.keyboard.down('d');
  await alpha.page.waitForTimeout(1000);
  await alpha.page.keyboard.up('d');
  await alpha.page.waitForTimeout(300);
  await alpha.page.keyboard.down('w');
  await alpha.page.waitForTimeout(1600);
  await alpha.page.keyboard.up('w');
  await alpha.page.waitForTimeout(350);
  // Hold Tab briefly to display live scoreboard with both human players + YaPB bots.
  await alpha.page.keyboard.down('Tab');
  await alpha.page.waitForTimeout(1500);
  await alpha.shot('scoreboard');
  await alpha.page.keyboard.up('Tab');
  await alpha.page.waitForTimeout(500);

  const alphaAfterMove = await alpha.queryStatus();
  const alphaDist = Math.hypot(
    alphaAfterMove.viewpos.org[0] - alphaBeforeMove.viewpos.org[0],
    alphaAfterMove.viewpos.org[1] - alphaBeforeMove.viewpos.org[1]
  );
  await alpha.shot('moved');
  report.alphaMovement = {
    before: alphaBeforeMove.viewpos,
    after: alphaAfterMove.viewpos,
    horizontalDist: Number(alphaDist.toFixed(2)),
    framesAdvanced: (await alpha.state()).frames - alphaPreState.frames,
    locked: alphaLockedState.pointerLock,
    canvas: alphaLockedState.canvas,
    audioStates: alphaLockedState.audioStates
  };
  assert(alphaDist > 8, `Alpha did not move enough (${alphaDist.toFixed(2)} units)`);

  // Confirm Beta is still live in Alpha's roster after both players moved and active WebRTC traffic flowed.
  assert(alphaAfterMove.humans.includes('CSAlpha') && alphaAfterMove.humans.includes('CSBeta'),
    `Post-movement roster missing a human: ${JSON.stringify(alphaAfterMove.humans)}`);
  const alphaPostNet = await alpha.state();
  const betaPostNet = await beta.state();
  report.webrtcTraffic = {
    alphaSent: alphaPostNet.netSent,
    alphaRecv: alphaPostNet.netRecv,
    betaSent: betaPostNet.netSent,
    betaRecv: betaPostNet.netRecv
  };
  assert(alphaPostNet.netSent > 50 && alphaPostNet.netRecv > 50, 'Insufficient Alpha WebRTC packet traffic');
  assert(betaPostNet.netSent > 50 && betaPostNet.netRecv > 50, 'Insufficient Beta WebRTC packet traffic');

  // Verify Alpha Escape pause menu -> Resume -> clean Disconnect on both clients.
  await alpha.page.keyboard.press('Escape', { delay: 80 });
  await alpha.waitForState('paused', 10000);
  await alpha.page.waitForTimeout(900);
  await alpha.shot('paused');
  await alpha.page.keyboard.press('Enter', { delay: 80 });
  await alpha.waitForState('gameplay', 10000);
  await alpha.page.waitForTimeout(900);
  await alpha.shot('resumed');
  report.pauseResumeVerified = true;

  if (values.record) report.recordingBytes = await alpha.stopRecording();
  await alpha.exec('disconnect');
  await alpha.waitForState('menu', 15000);
  await alpha.shot('disconnected');
  await beta.page.bringToFront();
  await beta.page.waitForTimeout(200);
  await beta.exec('disconnect');
  await beta.waitForState('menu', 15000);
  report.disconnectVerified = true;

  report.alphaErrors = alpha.errors;
  report.betaErrors = beta.errors;
  assert.deepEqual(alpha.errors, [], `Alpha errors: ${alpha.errors.join('; ')}`);
  assert.deepEqual(beta.errors, [], `Beta errors: ${beta.errors.join('; ')}`);
  report.passed = true;
} finally {
  report.finishedAt = new Date().toISOString();
  if (alpha) {
    await writeFile(path.join(outDir, 'alpha.log'), await alpha.history().catch(() => ''));
    await alpha.context.close().catch(() => {});
  }
  if (beta) {
    await writeFile(path.join(outDir, 'beta.log'), await beta.history().catch(() => ''));
    await beta.context.close().catch(() => {});
  }
  await writeFile(path.join(outDir, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
  console.log(JSON.stringify({ passed: report.passed, outDir, alphaMovement: report.alphaMovement, betaMovement: report.betaMovement, chatVerified: report.chatVerified }, null, 2));
}
