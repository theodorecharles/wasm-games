// Local Playwright checks. Use a dedicated test profile. F6 replaces its
// quicksave. The launcher never accepts a URL parameter for this mode.
export const episodeMaps = Object.freeze({
  lostcoast: Object.freeze(['d2_lostcoast']),
  episodic: Object.freeze([
    'ep1_citadel_00', 'ep1_citadel_01', 'ep1_citadel_02', 'ep1_citadel_02b', 'ep1_citadel_03', 'ep1_citadel_04',
    'ep1_c17_00', 'ep1_c17_00a', 'ep1_c17_01', 'ep1_c17_01a', 'ep1_c17_02', 'ep1_c17_02a', 'ep1_c17_02b',
    'ep1_c17_05', 'ep1_c17_06'
  ]),
  ep2: Object.freeze([
    'ep2_outland_01', 'ep2_outland_01a', 'ep2_outland_02', 'ep2_outland_03', 'ep2_outland_04',
    'ep2_outland_05', 'ep2_outland_06', 'ep2_outland_06a', 'ep2_outland_07', 'ep2_outland_08',
    'ep2_outland_09', 'ep2_outland_10', 'ep2_outland_10a', 'ep2_outland_11', 'ep2_outland_11a',
    'ep2_outland_11b', 'ep2_outland_12', 'ep2_outland_12a'
  ])
});

const distance = (a, b) => Math.hypot(...a.position.map((n, i) => n - b.position[i]));
// Walking must move the player across the map. Falling at spawn alone
// can change the vertical coordinate even if the keyboard isn't working.
const walkingDistance = (a, b) => Math.hypot(a.position[0] - b.position[0], a.position[1] - b.position[1]);
const viewDelta = (a, b) => Math.max(...a.angles.map((v, i) => {
  const difference = Math.abs(v - b.angles[i]) % 360;
  return Math.min(difference, 360 - difference);
}));

export function checkMapSamples(map, loaded, moved, restored) {
  const samples = [loaded, moved, restored];
  for (const s of samples) {
    if (s?.map !== map || s.mode !== 'gameplay' || !s.lock || !s.focus || s.detail !== 'full' ||
        s.size !== loaded.size || !s.size || s.size !== s.buffer ||
        ![s.position, s.angles].every(v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite)))
      throw Error('Unexpected map, input, display or camera state on ' + map);
  }
  for (const key of ['audio', 'swaps']) {
    if (!samples.every(s => Number.isSafeInteger(s[key]) && s[key] > 0) ||
        moved[key] <= loaded[key] || restored[key] <= moved[key])
      throw Error(key + ' stopped on ' + map);
  }
  if (moved.save !== 'saved' || !moved.generation || moved.generation === loaded.generation)
    throw Error('No committed quicksave on ' + map);
  if (restored.save !== 'saved' || restored.generation !== moved.generation)
    throw Error('Quicksave changed during restore on ' + map);
  if (!samples.every(s => Number.isSafeInteger(s.loads) && s.loads >= 0) ||
      moved.loads !== loaded.loads || restored.loads <= moved.loads)
    throw Error('Missing or unexpected level load on ' + map);
  const movement = walkingDistance(loaded, moved), restoreDelta = distance(loaded, restored);
  if (movement < 8) throw Error('No significant movement on ' + map);
  if (restoreDelta > 2) throw Error('Quicksave returned to a different position on ' + map);
  const restoreAngle = viewDelta(loaded, restored);
  if (restoreAngle > 2) throw Error('Quicksave returned to a different view on ' + map);
  return { map, movement, restoreDelta, restoreAngle, loaded, moved, restored };
}

/** Supply a fresh, focused page with service workers blocked, one game at a time.
 * resumeFirst loads the profile's quicksave instead of jumping to the first map.
 * onSample may save screenshots externally before the next input.
 */
export async function runEpisodeChecks(page, root, {
  variant, maps, resumeFirst = false, onSample = () => {}, onResult = () => {}
} = {}) {
  const url = new URL(root);
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname) ||
      url.username || url.password || url.pathname !== '/' || url.hash || url.search)
    throw Error('Expected the root of a loopback episode preview');
  if (!Object.hasOwn(episodeMaps, variant) || !Array.isArray(maps) || !maps.length ||
      maps.some(m => !episodeMaps[variant].includes(m))) throw Error('Expected campaign maps for one episode');
  const levels = maps.slice();
  const adapter = new URL('game-adapter.js', url).href;
  const response = await page.request.get(adapter);
  if (!response.ok()) throw Error('Cannot read local adapter');
  const source = await response.text();
  const start = 'const status = module.callMain(engineArgs(context.variant, persistRoot, module));';
  if (source.split(start).length !== 2) throw Error('Unexpected Source adapter');
  const args = ['-source-wasm-map-check', ...(resumeFirst ? ['+load', 'quick'] : ['+map', levels[0]])];
  const instrumented = source.replace(start, `
    if (context.variant !== ${JSON.stringify(variant)}) throw Error('Wrong episode');
    window.episodeSwaps = () => workerBridges.get(module)?.quality.swaps();
    const status = module.callMain(engineArgs(context.variant, persistRoot, module).concat(${JSON.stringify(args)}));`);
  await page.route(adapter + '*', r => r.fulfill({body: instrumented, contentType: 'application/javascript'}));

  let failure, sample;
  const fail = message => { failure ??= Error(message); };
  page.on('pageerror', e => fail(e.message));
  page.on('crash', () => fail('Game tab crashed'));
  page.on('console', entry => {
    const line = entry.text().trim();
    if (/abort\(|wasm trap|host_error|runtimeerror:|webgl: context_lost|error in loading dynamic library/i.test(line))
      fail(line.slice(0, 240));
    if (line.startsWith('[hl2-map] ')) {
      const [, level, ...coords] = line.split(/\s+/);
      sample = {map: level.replace(/^maps\//, '').replace(/\.bsp$/, ''),
        position: coords.slice(0, 3).map(Number), angles: coords.slice(3).map(Number)};
    }
  });
  await page.addInitScript(() => {
    window.episodeLoads = 0;
    window.addEventListener('wasm-game-framework-engine-state', () => {
      if (document.documentElement.dataset.shellEngineState === 'loading') window.episodeLoads++;
    });
  });
  const state = () => page.evaluate(() => {
    const d = document.documentElement.dataset, c = document.querySelector('#canvas');
    return {mode: d.shellEngineState, loads: window.episodeLoads, focus: document.hasFocus() && !document.hidden,
      lock: !!c && document.pointerLockElement === c, detail: d.sourceDynamicDetail,
      size: d.sourceResolution, buffer: c && c.width + 'x' + c.height, save: d.sourceSaveState,
      generation: d.sourceSaveCommitted, audio: Number(d.sourceAudioCallbacks), swaps: window.episodeSwaps?.()};
  });
  const until = async (test, error, timeout = 60000) => {
    const deadline = Date.now() + timeout;
    do {
      const s = await state();
      if (failure) throw failure;
      if (s.mode === 'crashed' || !s.focus || s.save === 'error') throw Error(error + ' — ' + JSON.stringify(s));
      if (test(s)) return s;
      await page.waitForTimeout(100);
    } while (Date.now() < deadline);
    throw Error(error);
  };
  const command = async text => {
    if (!await page.evaluate(value => window.WasmGameAdapter.execClientCmd(value), text))
      throw Error('Source command queue is full');
  };
  const read = async (map, label) => {
    sample = null;
    await command('getpos');
    const current = await until(() => sample, 'Missing getpos result on ' + map, 4000);
    if (sample.map !== map) throw Error('Expected ' + map + ', received ' + sample.map);
    const result = {...current, ...sample};
    await onSample(label, result);
    return result;
  };
  await page.goto(url.href, {waitUntil: 'domcontentloaded'});
  await page.waitForSelector('#play:enabled', {timeout: 30000});
  const player = page.locator('#player-name');
  if (await player.isVisible() && !(await player.inputValue()).trim()) await player.fill('Player');
  if (!await page.locator('#graphics-profile').isVisible()) await page.click('#advanced-settings summary');
  await page.selectOption('#graphics-profile', 'ultra');
  await page.selectOption('#fps-target', '120');
  await page.uncheck('#dynamic-quality');
  await page.click('#play');
  const results = [];
  for (const [index, map] of levels.entries()) {
    const previous = index ? (await state()).loads : -1;
    if (index) await command('map ' + map);
    await until(s => s.mode === 'gameplay' && s.loads > previous, 'Load failed on ' + map);
    // The two opening sequences take control of the camera. A quicksave
    // taken after the introductory scene skips this wait.
    const direct = index > 0 || !resumeFirst;
    const intro = {ep1_citadel_00: 150000, ep2_outland_01: 13500};
    await page.waitForTimeout(direct && intro[map] || 2300);
    let beforeCapture;
    if (!(await state()).lock) {
      beforeCapture = await read(map, 'uncaptured');
      await page.locator('#canvas').click();
    }
    await until(s => s.lock && s.audio > 0 && s.swaps > 0, 'Missing input, audio or frames on ' + map, 5000);
    if (beforeCapture) await page.waitForTimeout(350);
    const loaded = await read(map, 'loaded');
    if (beforeCapture && viewDelta(beforeCapture, loaded) > 2)
      throw Error('Camera moved when capturing the pointer on ' + map);
    await page.keyboard.press('F6');
    await until(s => s.save === 'saved' && s.generation && s.generation !== loaded.generation,
      'No save commit on ' + map, 10000);
    let moved;
    for (const key of ['w', 'd', 's', 'a']) {
      await page.keyboard.down(key);
      try { await page.waitForTimeout(600); } finally { await page.keyboard.up(key); }
      await page.waitForTimeout(300);
      moved = await read(map, 'move-' + key);
      if (walkingDistance(loaded, moved) >= 8) break;
    }
    await page.keyboard.press('F9');
    await until(s => s.mode === 'gameplay' && s.loads > moved.loads, 'Quickload failed on ' + map);
    await page.waitForTimeout(1000);
    const restored = await read(map, 'restored');
    const result = checkMapSamples(map, loaded, moved, restored);
    if (failure) throw failure;
    results.push(result);
    await onResult(result);
  }
  return results;
}
