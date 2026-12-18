// Verify Portal 1 save creation, in-session quickload, and full cross-restart
// IndexedDB save restoration in Chrome against a local Portal runtime preview.
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { mkdir, realpath, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const require = createRequire(import.meta.url);
function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_CORE_PATH,
    'playwright-core',
    fileURLToPath(new URL('../../goldsource-wasm/node_modules/playwright-core', import.meta.url))
  ].filter(Boolean);
  for (const id of candidates) {
    try {
      if (id.startsWith('/') && !existsSync(id)) continue;
      return require(id);
    } catch {}
  }
  throw new Error('Could not resolve playwright-core; set PLAYWRIGHT_CORE_PATH');
}
const { chromium } = loadPlaywright();

const { values } = parseArgs({
  options: {
    url: { type: 'string' },
    out: { type: 'string' },
    map: { type: 'string' }
  }
});

const rawUrl = values.url || process.env.PORTAL_TEST_URL || 'http://127.0.0.1:32854/';
assert(values.out, 'Set --out to a new private output directory outside the repository');
const baseUrl = new URL(rawUrl);
assert(
  baseUrl.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(baseUrl.hostname) && baseUrl.pathname === '/',
  'Expected an HTTP loopback Portal preview root'
);
const map = values.map || 'testchmb_a_00';
assert(/^(?:testchmb_a_(?:0[0-9]|1[01345]|(?:0[89]|1[0134])_advanced)|escape_0[0-2])$/.test(map), `Unsupported Portal map: ${map}`);

const outDir = path.resolve(values.out);
const repoRoot = await realpath(fileURLToPath(new URL('../../', import.meta.url)));
const parentDir = await realpath(path.dirname(outDir));
assert(
  parentDir !== repoRoot && !parentDir.startsWith(repoRoot + path.sep),
  'Keep Chrome profiles, logs, and screenshots outside the repository'
);
await mkdir(outDir, { mode: 0o700 });
const profileDir = path.join(outDir, 'profile');
await mkdir(profileDir, { mode: 0o700 });

const executablePath = process.env.SOURCE_CHROME || '/opt/google/chrome/chrome';
const angleDiff = (a, b) => Math.abs(((a - b + 540) % 360) - 180);
const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const dist2 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

async function openSession(tag, extraArgs) {
  const context = await chromium.launchPersistentContext(profileDir, {
    executablePath,
    chromiumSandbox: true,
    headless: false,
    viewport: { width: 1280, height: 720 },
    deviceScaleFactor: 1.5,
    serviceWorkers: 'block',
    ignoreDefaultArgs: ['--mute-audio'],
    args: ['--no-first-run', '--no-default-browser-check', '--ozone-platform=x11', '--force-device-scale-factor=1.5']
  });
  const page = context.pages()[0];
  const errors = [];
  const logs = [];
  let lastMap = null;
  let lastPos = null;

  page.on('pageerror', e => errors.push(`pageerror: ${e.message}`));
  page.on('crash', () => errors.push('Chrome tab crashed'));
  page.on('response', r => {
    if (r.status() >= 400) errors.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`);
  });
  page.on('console', m => {
    const t = m.text();
    logs.push(t);
    if (t.startsWith('[hl2-map] ')) {
      const parts = t.trim().split(/\s+/);
      lastMap = parts[1].replace(/^maps\//, '').replace(/\.bsp$/, '');
      lastPos = parts.slice(2, 8).map(Number);
    }
    if (/abort\(|wasm trap|runtimeerror:|memory access out of bounds|host_error|webgl: context_lost|error in loading dynamic library/i.test(t)) {
      errors.push(`console: ${t.slice(0, 240)}`);
    }
  });

  const adapterUrl = new URL('game-adapter.js', baseUrl).href;
  const original = await (await page.request.get(adapterUrl)).text();
  const anchor = 'const status = module.callMain(engineArgs(context.variant, persistRoot, module));';
  assert.equal(original.split(anchor).length, 2, 'Unexpected Source adapter callMain anchor');
  const injected = original.replace(
    anchor,
    `window.__portalFS = module.FS; const status = module.callMain(engineArgs(context.variant, persistRoot, module).concat(${JSON.stringify(extraArgs)}));`
  );
  await page.route(adapterUrl + '*', r => r.fulfill({ body: injected, contentType: 'application/javascript' }));

  const cmd = async text => {
    const ok = await page.evaluate(s => window.WasmGameAdapter.execClientCmd(s), text);
    assert(ok, `Command rejected: ${text}`);
  };
  const state = () => page.evaluate(() => {
    const d = document.documentElement.dataset;
    const c = document.querySelector('#canvas');
    return {
      mode: d.shellEngineState || null,
      resolution: d.sourceResolution || null,
      detail: d.sourceDynamicDetail || null,
      fps: Number(d.sourceNativeFps) || 0,
      audio: Number(d.sourceAudioCallbacks) || 0,
      saveState: d.sourceSaveState || null,
      saveCommitted: Number(d.sourceSaveCommitted) || 0,
      lock: Boolean(c && document.pointerLockElement === c),
      focus: document.hasFocus() && !document.hidden,
      canvas: c ? [c.width, c.height] : [0, 0]
    };
  });
  const waitState = async (target, timeout = 75000) => {
    await page.waitForFunction(
      s => {
        const cur = document.documentElement.dataset.shellEngineState;
        if (cur === 'crashed') throw new Error('Source engine crashed');
        return cur === s;
      },
      target,
      { timeout }
    );
  };
  const getPos = async () => {
    lastPos = null;
    for (let attempt = 0; attempt < 15 && !lastPos; attempt++) {
      await cmd('getpos');
      for (let i = 0; i < 12 && !lastPos; i++) await page.waitForTimeout(40);
    }
    assert(lastPos && lastPos.length === 6 && lastPos.every(Number.isFinite), 'Missing valid getpos reading');
    return { map: lastMap, pos: lastPos.slice(0, 3), ang: lastPos.slice(3, 6) };
  };
  const saveDigests = () => page.evaluate(async () => {
    const fs = window.__portalFS;
    const dir = '/save/portal/save';
    const entries = fs.readdir(dir).filter(f => /\.(sav|tga)$/i.test(f)).sort();
    const out = {};
    for (const name of entries) {
      const bytes = fs.readFile(`${dir}/${name}`);
      const digest = await crypto.subtle.digest('SHA-256', new Uint8Array(bytes));
      out[name] = {
        size: bytes.length,
        sha256: Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('')
      };
    }
    return out;
  });
  const shot = name => page.screenshot({ path: path.join(outDir, `${tag}-${name}.jpg`), quality: 86, timeout: 7000 });

  await page.bringToFront();
  await page.goto(baseUrl.href, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#play:enabled', { timeout: 30000 });
  const nameField = page.locator('#player-name');
  if (await nameField.isVisible() && !(await nameField.inputValue()).trim()) await nameField.fill('Player');
  if (!await page.locator('#graphics-profile').isVisible()) await page.click('#advanced-settings summary');
  await page.selectOption('#graphics-profile', 'ultra');
  await page.selectOption('#fps-target', '120');
  await page.uncheck('#dynamic-quality');
  await page.click('#play');

  return { context, page, errors, logs, cmd, state, waitState, getPos, saveDigests, shot };
}

const report = {
  startedAt: new Date().toISOString(),
  url: baseUrl.href,
  map,
  passed: false
};

// Session 1: fresh profile, move, create named save + quicksave, in-session quickload, close Chrome.
let s1;
let savedPose;
let session1Digests;
try {
  s1 = await openSession('session1', ['-source-wasm-map-check', '+map', map]);
  await s1.waitState('gameplay');
  await s1.page.waitForTimeout(map === 'testchmb_a_00' ? 14700 : 2500);
  if (!(await s1.state()).lock) await s1.page.locator('#canvas').click({ timeout: 5000 });
  await s1.page.waitForTimeout(400);

  const startPose = await s1.getPos();
  assert.equal(startPose.map, map);
  let movedPose = startPose;
  for (const [key, ms] of [['w', 550], ['d', 550], ['a', 550]]) {
    await s1.page.keyboard.down(key);
    await s1.page.waitForTimeout(ms);
    await s1.page.keyboard.up(key);
    await s1.page.waitForTimeout(350);
    movedPose = await s1.getPos();
    if (dist2(startPose.pos, movedPose.pos) >= 12) break;
  }
  const walkDist = dist2(startPose.pos, movedPose.pos);
  assert(walkDist >= 12, `Insufficient initial walk distance: ${walkDist.toFixed(2)}`);

  // Create named save and quicksave, wait for IDBFS commits.
  const beforeCommit = (await s1.state()).saveCommitted;
  await s1.cmd('save portal_restore_check');
  await s1.page.waitForFunction(
    prev => document.documentElement.dataset.sourceSaveState === 'saved' && Number(document.documentElement.dataset.sourceSaveCommitted) > prev,
    beforeCommit,
    { timeout: 15000 }
  );
  const afterNamedCommit = (await s1.state()).saveCommitted;
  await s1.page.keyboard.press('F6', { delay: 90 });
  await s1.page.waitForFunction(
    prev => document.documentElement.dataset.sourceSaveState === 'saved' && Number(document.documentElement.dataset.sourceSaveCommitted) > prev,
    afterNamedCommit,
    { timeout: 15000 }
  );
  await s1.page.waitForTimeout(600);

  savedPose = await s1.getPos();
  const s1State = await s1.state();
  session1Digests = await s1.saveDigests();
  await s1.shot('saved');
  assert(session1Digests['portal_restore_check.sav']?.size > 512, 'Missing named save file');
  assert(session1Digests['quick.sav']?.size > 512, 'Missing quicksave file');

  // Turn away, move, and verify in-session F9 quickload.
  await s1.page.mouse.move(940, 360, { steps: 12 });
  await s1.page.waitForTimeout(250);
  const turnedPose = await s1.getPos();
  assert(angleDiff(turnedPose.ang[1], savedPose.ang[1]) > 5, 'Camera did not turn before F9 check');
  await s1.page.keyboard.press('F9', { delay: 90 });
  await s1.page.waitForTimeout(2000);
  await s1.waitState('gameplay');
  const s1RestoredPose = await s1.getPos();
  const s1Delta = dist3(savedPose.pos, s1RestoredPose.pos);
  const s1YawDelta = angleDiff(savedPose.ang[1], s1RestoredPose.ang[1]);
  assert(s1Delta < 2 && s1YawDelta < 1, `In-session F9 mismatch: delta=${s1Delta} yaw=${s1YawDelta}`);
  assert.deepEqual(s1.errors, [], `Session 1 errors: ${s1.errors.join('; ')}`);

  report.session1 = {
    walkDist: Number(walkDist.toFixed(2)),
    savedPose,
    inSessionRestore: { delta: Number(s1Delta.toFixed(4)), yawDelta: Number(s1YawDelta.toFixed(4)) },
    state: s1State,
    saves: session1Digests
  };
} finally {
  if (s1) {
    await writeFile(path.join(outDir, 'session1.log'), s1.logs.join('\n'));
    await s1.context.close().catch(() => {});
  }
}

// Session 2: reopen SAME Chrome profile, verify identical IDBFS save files, restore named save & quicksave.
let s2;
try {
  s2 = await openSession('session2', ['-source-wasm-map-check']);
  await s2.waitState('menu');
  await s2.page.waitForTimeout(1500);
  const session2Digests = await s2.saveDigests();
  for (const file of ['portal_restore_check.sav', 'quick.sav']) {
    assert.deepEqual(session2Digests[file], session1Digests[file], `Persisted save hash mismatch after restart for ${file}`);
  }

  // Restore named save after browser restart.
  await s2.cmd('load portal_restore_check');
  await s2.waitState('gameplay', 60000);
  await s2.page.waitForTimeout(1500);
  if (!(await s2.state()).lock) await s2.page.locator('#canvas').click({ timeout: 5000 });
  await s2.page.waitForTimeout(400);
  const namedRestored = await s2.getPos();
  const s2StateAfterNamed = await s2.state();
  await s2.shot('restored-named');
  const namedDelta = dist3(savedPose.pos, namedRestored.pos);
  const namedYawDelta = angleDiff(savedPose.ang[1], namedRestored.ang[1]);
  assert.equal(namedRestored.map, map);
  assert(namedDelta < 2 && namedYawDelta < 1, `Cross-restart named save mismatch: delta=${namedDelta} yaw=${namedYawDelta}`);
  assert(s2StateAfterNamed.resolution === '1920x1080' && s2StateAfterNamed.detail === 'full', `Unexpected render state: ${JSON.stringify(s2StateAfterNamed)}`);

  // Also check F9 quickload and Escape pause/resume after restart.
  await s2.page.mouse.move(920, 360, { steps: 10 });
  await s2.page.waitForTimeout(250);
  await s2.page.keyboard.press('F9', { delay: 90 });
  await s2.page.waitForTimeout(2000);
  await s2.waitState('gameplay');
  const quickRestored = await s2.getPos();
  const s2StateAfterQuick = await s2.state();
  const quickDelta = dist3(savedPose.pos, quickRestored.pos);
  const quickYawDelta = angleDiff(savedPose.ang[1], quickRestored.ang[1]);
  assert(quickDelta < 2 && quickYawDelta < 1, `Cross-restart F9 mismatch: delta=${quickDelta} yaw=${quickYawDelta}`);
  assert(s2StateAfterQuick.audio > s2StateAfterNamed.audio, 'Audio callbacks stopped advancing after restore');

  await s2.page.keyboard.press('Escape', { delay: 90 });
  await s2.page.waitForFunction(
    () => ['menu', 'paused'].includes(document.documentElement.dataset.shellEngineState),
    undefined,
    { timeout: 10000 }
  );
  await s2.page.waitForTimeout(500);
  await s2.shot('paused');
  await s2.page.keyboard.press('Escape', { delay: 90 });
  await s2.waitState('gameplay', 10000);
  await s2.page.waitForTimeout(300);
  await s2.shot('resumed');
  assert.deepEqual(s2.errors, [], `Session 2 errors: ${s2.errors.join('; ')}`);

  report.session2 = {
    persistedSavesMatched: true,
    namedRestore: { map: namedRestored.map, delta: Number(namedDelta.toFixed(4)), yawDelta: Number(namedYawDelta.toFixed(4)) },
    quickRestore: { map: quickRestored.map, delta: Number(quickDelta.toFixed(4)), yawDelta: Number(quickYawDelta.toFixed(4)) },
    audioDelta: s2StateAfterQuick.audio - s2StateAfterNamed.audio,
    state: s2StateAfterQuick
  };
  report.passed = true;
} finally {
  report.finishedAt = new Date().toISOString();
  if (s2) {
    await writeFile(path.join(outDir, 'session2.log'), s2.logs.join('\n'));
    await s2.context.close().catch(() => {});
  }
  await writeFile(path.join(outDir, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
  console.log(JSON.stringify({ passed: report.passed, outDir, session1: report.session1?.inSessionRestore, session2: report.session2 }, null, 2));
}
