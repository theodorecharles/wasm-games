// Development only. Use the native Lost Coast pack or a prepared HL2
// stress-test overlay. Ordinary HL2 and episode installs omit this map.

const boundary = /^\[hl2-bench\] (start|end) (\d+) ([\d.]+)(?: ([\d.]+))?$/;
const round = n => Math.round(n * 100) / 100;

export function benchmarkScore(start, end, timestamps, results, width, height) {
  if (!start || !end || end.frame <= start.frame || end.seconds <= start.seconds)
    throw Error('Missing or invalid Source video stress test markers');
  const frames = end.frame - start.frame, duration = end.seconds - start.seconds;
  const fps = frames / duration;
  const fields = Object.fromEntries(Array.from(results.matchAll(/"([^"\r\n]+)"\s+"([^"\r\n]*)"/g), m => [m[1], m[2]]));
  if (Number(fields.width) !== width || Number(fields.height) !== height)
    throw Error('The native render dimensions differ from the requested size');
  if (![fps, end.fps, Number(fields.framerate)].every(v => Number.isFinite(v) && v > 0 && Math.abs(v - fps) < .05))
    throw Error('The Source reported score and frame clock disagree');
  if (timestamps.length !== frames || frames < 3) throw Error('Missing engine swap samples');
  const gaps = timestamps.slice(1).map((t, i) => t - timestamps[i]).sort((a,b) => a - b);
  if (gaps.some(v => !Number.isFinite(v) || v <= 0)) throw Error('Invalid engine swap timing');
  const percentile = p => round(gaps[Math.ceil(gaps.length * p) - 1]);
  return {
    width, height, frames, seconds: round(duration), fps: round(fps),
    frameTimeMs: { median: percentile(.5), p95: percentile(.95), p99: percentile(.99), longest: round(gaps.at(-1)) },
    over33ms: gaps.filter(v => v > 1000/30).length, over50ms: gaps.filter(v => v > 50).length,
    options: Object.fromEntries(['AASamples','AnisoLevel','SkipMipLevels','DXLevel','MotionBlur',
      'Trilinear','RenderToTextureShadows','RealtimeWaterReflection','WaterReflectEntities'].filter(k => k in fields).map(k => [k, Number(fields[k])]))
  };
}

// Test-only. Compare the actual slots and thumbnails, excluding transient
// per-map restore files. An autosave can rotate slots without changing count.
export async function campaignSlots(FS, dir) {
  const files = FS.readdir(dir).filter(name => /\.(sav|tga)$/i.test(name)).sort();
  return JSON.stringify(await Promise.all(files.map(async name => {
    const data = FS.readFile(dir + '/' + name);
    const digest = await crypto.subtle.digest('SHA-256', new Uint8Array(data));
    return [name, Array.from(new Uint8Array(digest))];
  })));
}

// The caller supplies a fresh, foreground Playwright page. No benchmark
// switches or filesystem handles are installed on the normal game page.
export async function runVideoTest(page, root, {
  width = 3840, height = 2160, fps = 120, profile = 'ultra', onProgress = () => {}
} = {}) {
  const base = new URL(root);
  if (base.protocol !== 'http:' || !['localhost','127.0.0.1','[::1]'].includes(base.hostname) ||
      base.username || base.password || base.pathname !== '/' || base.search || base.hash)
    throw Error('Use a private loopback HL2 preview at the origin root');
  if (![width, height].every(Number.isInteger) || width < 640 || width > 3840 ||
      height < 480 || height > 2160 || width % 2 || height % 2 ||
      ![30,45,60,90,120,144,165,240].includes(fps) ||
      !['default','quality','ultra','performance'].includes(profile))
    throw Error('Invalid video test configuration');

  const url = name => new URL(name, base).href;
  const read = async name => {
    const response = await page.request.get(url(name));
    if (!response.ok()) throw Error('Unable to read ' + name);
    return response.text();
  };
  const replace = (source, key, code) => {
    if (source.split(key).length !== 2) throw Error('Unexpected Source build at ' + key);
    return source.replace(key, () => code);
  };
  const route = (name, body) => page.context().route(url(name) + '*', r => r.fulfill({
    body, contentType: 'application/javascript; charset=utf-8', headers: {
      'cross-origin-opener-policy': 'same-origin', 'cross-origin-embedder-policy': 'require-corp',
      'cache-control': 'no-store'
    }
  }));
  const manifest = JSON.parse(await read('wasm-game.json'));
  const variant = manifest.defaultVariant;
  if (!['hl2', 'episodic', 'ep2', 'lostcoast'].includes(variant) || !manifest.profiles?.some(p => p.value === profile))
    throw Error('The requested Half-Life 2 profile is unavailable');
  let engine = await read('source-engine.js');
  engine = replace(engine, 'let frameClock;', 'let frameClock, benchClock, benchW, benchH;');
  engine = replace(engine, 'Atomics.add(frameClock, 0, 1);', `
    if (!benchClock) {
      benchClock = new Float64Array(new SharedArrayBuffer(65536 * 8));
      postMessage({cmd: 'callHandler', handler: 'sourceWasmBenchClock', args: [benchClock.buffer]});
    }
    const gl = GL.currentContext?.GLctx;
    if (gl && (benchW !== gl.drawingBufferWidth || benchH !== gl.drawingBufferHeight)) {
      benchW = gl.drawingBufferWidth;
      benchH = gl.drawingBufferHeight;
      postMessage({cmd: 'callHandler', handler: 'sourceWasmBenchBuffer',
        args: [benchW, benchH, ...gl.getParameter(gl.VIEWPORT)]});
    }
    benchClock[Atomics.load(frameClock, 0)] = performance.timeOrigin + performance.now();
    Atomics.add(frameClock, 0, 1);`);
  let adapter = await read('game-adapter.js');
  // Lock only the test resolution, leaving the framework's visible surface
  // fitted to the real display even when rendering above desktop resolution.
  const sizeFunction = 'function viewportPixels(detail, menu = false) {';
  adapter = replace(adapter, sizeFunction,
    `${sizeFunction} return {width:${width}, height:${height}};\n`);
  const mount = 'installMountedMapHandler(module, context);';
  adapter = replace(adapter, mount, `
    if (context.variant !== ${JSON.stringify(variant)}) throw Error('Stress test game changed');
    if (!module.FS.stat('/game/${variant === 'lostcoast' ? 'lostcoast' : 'hl2'}/maps/test_hardware.bsp').size)
      throw Error('The Lost Coast stress map is missing');
    const bench = window.__sourceVideoTest = {hidden: false};
    bench.slots = () => (${campaignSlots})(module.FS, persistRoot + '/save');
    bench.originalSlots = bench.slots();
    module.sourceWasmBenchClock = value => { bench.clock = new Float64Array(value); };
    module.sourceWasmBenchBuffer = (...values) => { bench.buffer = values; };
    bench.results = () => {
      try { return module.FS.readFile('/game/' + context.variant + '/results/results.txt', { encoding: 'utf8' }); }
      catch { return ''; }
    };
    window.addEventListener('blur', () => { bench.hidden = true; });
    document.addEventListener('visibilitychange', () => { if (document.hidden) bench.hidden = true; });
    ${mount}`);
  adapter = replace(adapter, 'module.callMain(engineArgs(context.variant, persistRoot, module))',
    "module.callMain(engineArgs(context.variant, persistRoot, module).concat(['+map','test_hardware']))");
  await route('source-engine.js', engine);
  await route('game-adapter.js', adapter);
  let start, end, error;
  page.on('pageerror', e => { error = e; });
  page.on('console', entry => {
    const line = entry.text();
    const match = line.match(boundary);
    if (match) {
      const marker = { frame: Number(match[2]), seconds: Number(match[3]), fps: Number(match[4]), time: Date.now() };
      if (match[1] === 'start') start = marker;
      else end = marker;
    }
    if (/abort\(|wasm trap|host_error|runtimeerror:|program exited \(with status|webgl: context_lost/i.test(line))
      error = new Error(line.slice(0, 240));
  });
  await page.goto(base.href, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#play:enabled', { timeout: 30000 });
  const player = page.locator('#player-name');
  if (await player.isVisible() && !(await player.inputValue()).trim()) await player.fill('Player');
  if (!await page.locator('#graphics-profile').isVisible()) await page.click('#advanced-settings summary');
  await page.selectOption('#graphics-profile', profile);
  await page.selectOption('#fps-target', String(fps));
  await page.uncheck('#dynamic-quality');
  await page.click('#play');
  let last = '', lastReport = 0;
  const requested = Date.now(), timeout = requested + 300000;
  while (Date.now() < timeout) {
    if (error) throw error;
    const state = await page.evaluate(() => {
      const d = document.documentElement.dataset;
      return { mode: d.shellEngineState, fps: d.sourceNativeFps, detail: d.sourceDynamicDetail,
        size: d.sourceResolution, buffer: window.__sourceVideoTest?.buffer, focus: document.hasFocus() };
    });
    if (state.mode !== last || Date.now() - lastReport > 10000) {
      onProgress(state);
      last = state.mode;
      lastReport = Date.now();
    }
    if (state.mode === 'crashed') throw Error('The Source engine stopped during the stress test');
    if (state.mode === 'launcher' && Date.now() - requested > 10000)
      throw Error('The launcher did not start the stress test');
    if (start && (!state.focus || state.detail !== 'full' ||
        state.buffer?.join(',') !== [width,height,0,0,width,height].join(',')))
      throw Error('Focus, drawing buffer, viewport or detail changed during the test');
    if (start && end && state.mode === 'menu') break;
    await page.waitForTimeout(250);
  }
  if (!start || !end || error) throw error || Error('The native benchmark did not finish');
  await page.waitForFunction(() => window.__sourceVideoTest.results(), undefined, { timeout: 8000 });
  const data = await page.evaluate(async () => {
    const test = window.__sourceVideoTest;
    if (await test.originalSlots !== await test.slots())
      throw Error('The video stress test changed a campaign save or thumbnail');
    return { times: Array.from(test.clock).filter(t => t > 0), results: test.results(), hidden: test.hidden };
  });
  if (data.hidden) throw Error('Run the entire test in a focused foreground tab');
  const first = data.times.findIndex(t => t >= start.time);
  const after = data.times.findIndex(t => t >= end.time);
  const frameCount = end.frame - start.frame;
  if (first < 0 || after < 0 || Math.abs(after - first - frameCount) > 2 ||
      Math.abs((end.time - start.time)/1000 - (end.seconds - start.seconds)) > .25)
    throw Error('The browser swap clock disagrees with the native benchmark interval');
  return { variant, profile, cap: fps, ...benchmarkScore(start, end, data.times.slice(first, first + frameCount), data.results, width, height) };
}
