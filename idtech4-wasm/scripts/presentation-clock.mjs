// Staged into the dedicated game worker. Limit rendered frames without
// modifying the simulation's native fixed timestep or the page's own RAF.
export function createPresentationClock(initial, loop, report, now = () => performance.now(), counter) {
  let fps, period, next, sampleStart, frames, busy;
  let completed = 0;
  let stopped = false;

  function configure(value) {
    const target = [30, 60, 120].includes(value) ? value : 60;
    if (target === fps) return;
    fps = target;
    period = 1000 / target;
    next = sampleStart = null;
    frames = busy = 0;
  }

  function frame(callback, timestamp) {
    if (stopped) return;
    const start = now();
    if (next === null || start - next > period * 4) next = start;
    next += period;
    // Never queue catch-up frames after a slow draw or loading a map.
    if (next <= start) next = start + period;
    // Count successful native callbacks, including the first frame and slow
    // draws excluded from the utilization window below. Never reset this
    // total on target changes. A thrown callback did not finish a frame.
    if (callback(timestamp) === false) return;
    const end = now();
    completed++;
    if (counter) Atomics.store(counter, 0, completed);
    else if (counter === null && (completed === 1 || completed % (fps / 30) === 0)) {
      // Non-isolated origins cannot share a counter. Bound updates to about
      // 30 messages per second, always reporting an absolute total.
      report({ type: 'frame-count', completed });
    }
    if (sampleStart === null || end - sampleStart > 2500 || end - start > 500) {
      sampleStart = end;
      frames = busy = 0;
      return;
    }
    frames++;
    busy += end - start;
    if (end - sampleStart >= 1000) {
      report({ type: 'frame-stats', targetFps: fps, frames, completed, elapsedMs: end - sampleStart, busyMs: busy });
      sampleStart = end;
      frames = busy = 0;
    }
  }

  configure(initial);
  if (loop) {
    // The shipped, pinned Emscripten 6.0.6 engines use this scheduler for
    // main-loop timing mode RAF. Capture its worker-specific fallback too.
    const request = loop.requestAnimationFrame.bind(loop);
    loop.requestAnimationFrame = callback => {
      const tick = timestamp => {
        if (stopped) return;
        if (next !== null && now() + 1 < next) return request(tick);
        frame(callback, timestamp);
      };
      return request(tick);
    };
  }
  function timer(callback) {
    // Prey drives native frames with a worker timer. Deduct time spent in
    // the renderer instead of waiting another full frame after each draw.
    const delay = next === null ? period : Math.max(0, next - now());
    return setTimeout(() => frame(callback), delay);
  }
  return { configure, timer, stop() { stopped = true; } };
}

export function stagePresentationClock(name, source) {
  const timer = name === 'prey-worker.js';
  const insert = (before, after) => {
    if (source.split(before).length !== 2) throw new Error(`${name}: unexpected frame loop: ${before}`);
    source = source.replace(before, () => after);
  };
  insert('let started = false;', `${createPresentationClock.toString()}
let presentationClock;
let requestedFps;
let started = false;`);
  insert('runtime.callMain(nativeArguments);', `if (requestedFps || message.targetFps) {
            presentationClock = createPresentationClock(requestedFps || message.targetFps, ${timer ? 'null' : 'MainLoop'},
              value => self.postMessage(value), undefined, message.frameCounter || null);
          }
          runtime.callMain(nativeArguments);`);
  insert("if (message.type === 'persist') {", `if (message.type === 'preferences') {
    if (message.targetFps) {
      requestedFps = message.targetFps;
      presentationClock?.configure(requestedFps);
    }
    return;
  }
  if (message.type === 'persist') {`);
  if (timer) {
    insert("if (failed || !runtime) return;\n    call('PREYWASM_BrowserFrame');",
      "if (failed || !runtime) return false;\n    call('PREYWASM_BrowserFrame');");
    insert('setTimeout(() => {\n    frameScheduled = false;', 'const run = () => {\n    frameScheduled = false;');
    insert('  }, 16);', '  };\n  if (presentationClock) presentationClock.timer(run);\n  else setTimeout(run, 16);');
  }
  return source;
}
