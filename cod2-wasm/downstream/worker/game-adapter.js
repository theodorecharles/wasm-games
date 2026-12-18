// Separate server readiness from the worker's native connection request.
// A status for a different map or variant cannot authorize a join.
const wakeCod2Server = async context => {
  const target = { variant: context.variant, map: 'mp_toujane' };
  for (const path of ['/status', '/wake']) {
    const endpoint = new URL(context.framework.publicUrl(path), location.href);
    if (endpoint.origin !== location.origin) throw new Error('Managed server must share the game origin');
  }
  const supervisor = context.framework.createWakeClient({
    statusUrl: '/status', wakeUrl: '/wake', timeout: 60000,
    matchesStatus: status => status.variant === target.variant && status.map === target.map &&
      status.rosterFresh !== false,
    onStatus: status => context.log('Managed server · ' + status.state)
  });
  return supervisor.ensureRunning(target);
};

// Wake on the first real presentation. Connection must also wait until the
// native profile chooser has closed. Recheck a server that may have idled out.
function createCod2Join(context, worker, current, fail) {
  let pending = false;
  let requested = false;
  let menuReady = false;
  let readyAt = 0;
  let server;
  function advance() {
    if (!current() || pending || requested) return;
    if (!server || (menuReady && Date.now() - readyAt >= 15000)) {
      pending = true;
      context.log('Checking managed server at ' + location.origin);
      wakeCod2Server(context).then(status => {
        server = status;
        readyAt = Date.now();
        pending = false;
        if (!current()) return;
        if (!menuReady) context.log('Server ready, waiting for the native player profile');
        advance();
      }).catch(error => { if (current()) fail(error); });
      return;
    }
    if (!menuReady) return;
    requested = true;
    context.log('Requesting a native connection to ' + server.map);
    worker.postMessage({ type: 'join-managed' });
  }
  return frame => {
    menuReady = frame.menuReady === true;
    advance();
  };
}

(function () {
  'use strict';

  const scan = value => 0x40000000 | value;
  const keys = {
    Enter: 13, Escape: 27, Tab: 9, Backspace: 8, Space: 32, Delete: 127,
    Home: scan(74), End: scan(77), PageUp: scan(75), PageDown: scan(78), Insert: scan(73),
    ArrowLeft: scan(80), ArrowRight: scan(79), ArrowUp: scan(82), ArrowDown: scan(81),
    ControlLeft: scan(224), ShiftLeft: scan(225), AltLeft: scan(226),
    ControlRight: scan(228), ShiftRight: scan(229), AltRight: scan(230),
    Backquote: 96, NumpadEnter: scan(88)
  };
  for (let i = 1; i <= 12; ++i) keys['F' + i] = scan(57 + i);
  const padKeys = new Set();
  // Snapshot held controls separately after a focus, device or menu change.
  // A stick still tilted on one axis must not block a fresh button press.
  const waitForRelease = new Set();
  let snapshotPad = true;
  let waitForLookCenter = false;
  let lookX = 0;
  let lookY = 0;
  const keyboard = new Map();
  const buttons = new Set();
  let state = 'launcher';
  let dataSet;
  let runtime;
  let canvas;
  let audio;
  let pointer = { x: 0, y: 0 };
  let pending;
  function videoOptions(preferences) {
    const profile = preferences?.qualityProfile;
    const width = profile === 'performance' ? 640 : profile === 'balanced' ? 800 : 1024;
    return { width, height: width * 3 / 4, targetFps: preferences?.targetFps === 30 ? 30 : 60 };
  }
  function monitorVideo(context, session) {
    if (!context.framework.createQualityController || typeof requestAnimationFrame !== 'function') return;
    session.monitor = context.framework.createQualityController({
      // GL4ES has no safe in-place device resize. Measure without auto-switching modes.
      profiles: [session.width + 'x' + session.height],
      enabled: false, targetFps: session.targetFps, sampleCount: 30,
      getFrameCount: () => runtime === session ? session.completed : null,
      onSample({ fps, targetFps, profile }) {
        if (runtime !== session) return;
        if (canvas.dataset) canvas.dataset.cod2NativeFps = fps.toFixed(1);
        if (!session.reported) {
          context.log('Native frames at ' + profile + ' · ' + fps.toFixed(1) + ' FPS · target ' + targetFps);
          session.reported = true;
        }
      }
    });
    session.monitor.start();
  }

  function send(type, a, b = 0, c = 0, d = 0) {
    if (runtime?.visible) runtime.worker.postMessage({ type: 'input', event: [type, a, b, c, d] });
  }
  const key = (symbol, pressed) => send(0, Number(pressed), symbol);
  const keyboardHolds = symbol => {
    for (const value of keyboard.values()) if (value === symbol) return true;
    return false;
  };
  function releaseController() {
    for (const symbol of padKeys) if (!keyboardHolds(symbol)) key(symbol, false);
    padKeys.clear();
    waitForRelease.clear();
    snapshotPad = true;
    waitForLookCenter = false;
    lookX = lookY = 0;
  }
  function releaseAll() {
    releaseController();
    for (const symbol of new Set(keyboard.values())) key(symbol, false);
    keyboard.clear();
    for (const button of buttons) send(2, 0, button, pointer.x, pointer.y);
    buttons.clear();
  }

  function listenToInput(signal) {
    const on = (target, name, callback) => target.addEventListener(name, callback, { signal });
    on(window, 'blur', releaseAll);
    if (window.document) on(window.document, 'visibilitychange', () => {
      if (window.document.hidden) {
        releaseAll();
        if (canvas.dataset) delete canvas.dataset.cod2NativeFps;
        runtime.monitor?.stop();
      } else runtime.monitor?.start();
    });
    on(window, 'pointercancel', releaseAll);
    // The shell receives uncaptured clicks only on the canvas. End drags
    // released outside it as well. button() ignores duplicate releases.
    on(window, 'pointerup', event => button(event.button, false));
    on(window, 'keydown', event => {
      if (!runtime?.visible || event.metaKey) return;
      // Ctrl is also a stance key. While playing, Ctrl+W/A/S/D belong to
      // the game. Keep browser shortcuts intact in menus and outside play.
      const moving = state === 'gameplay' && /^(?:Key[WASD]|Arrow(?:Up|Down|Left|Right)|Space)$/.test(event.code);
      if (event.ctrlKey && !moving && event.code !== 'ControlLeft' && event.code !== 'ControlRight') return;
      // Leave the original profile and multiplayer options accessible
      // until the player asks to join. Activation stays in the native UI.
      if (event.code === 'F8' && event.shiftKey && state === 'menu' && runtime.joinMatch) {
        event.preventDefault();
        if (!event.repeat) runtime.joinMatch();
        return;
      }
      const text = event.key.length === 1 ? event.key.charCodeAt(0) : 0;
      const symbol = keys[event.code] || (text > 0 && text < 127 ? event.key.toLowerCase().charCodeAt(0) : 0);
      if (!symbol) return;
      event.preventDefault();
      if (!keyboard.has(event.code)) {
        if (event.repeat) return;
        if (!padKeys.has(symbol) && !keyboardHolds(symbol)) key(symbol, true);
        keyboard.set(event.code, symbol);
      }
      if (text >= 32 && text <= 126 && !event.altKey && !event.ctrlKey) send(4, text);
    });
    on(window, 'keyup', event => {
      const symbol = keyboard.get(event.code);
      if (!symbol) return;
      keyboard.delete(event.code);
      if (!padKeys.has(symbol) && !keyboardHolds(symbol)) key(symbol, false);
      event.preventDefault();
    });
    on(canvas, 'wheel', event => {
      if (!runtime?.visible || !event.deltaY) return;
      event.preventDefault();
      send(3, -Math.sign(event.deltaY));
    });
    on(canvas, 'contextmenu', event => event.preventDefault());
    for (const type of ['pointerdown', 'pointerup']) {
      on(canvas, type, event => {
        if (state === 'gameplay' && document.pointerLockElement === canvas) button(event.button, type === 'pointerdown');
      });
    }
  }

  function button(index, pressed) {
    const which = Number(index) + 1;
    if (pressed) {
      if (buttons.has(which)) return;
      buttons.add(which);
    } else if (!buttons.delete(which)) return;
    send(2, Number(pressed), which, pointer.x, pointer.y);
  }

  function stop() {
    audio?.close();
    audio = null;
    if (!runtime) return;
    releaseAll();
    runtime.monitor?.stop();
    if (canvas.dataset) delete canvas.dataset.cod2NativeFps;
    clearTimeout(runtime.watchdog);
    runtime.listeners.abort();
    runtime.worker.terminate();
    runtime = null;
  }

  async function launch(context) {
    if (typeof Worker !== 'function' || typeof OffscreenCanvas !== 'function') {
      throw new Error('A browser with worker rendering and OffscreenCanvas is required.');
    }
    audio = createCod2Audio({ log: message => context.log(message) });
    audio.resume();
    pointer = { x: 0, y: 0 };
    if (state === 'crashed') context.setStatus?.('', false);
    state = 'loading';
    context.setEngineState(state);
    context.setLoading('Validating owner archives…', '', 0);
    const owner = await context.dataClient.load(dataSet, {
      onProgress({ index, total, phase, key }) {
        const complete = phase === 'cached' || phase === 'restored';
        const progress = Math.round(85 * ((index || 0) + Number(complete)) / Math.max(total || 0, 1));
        context.setLoading('Validating owner archives…', String(key || ''), progress);
      }
    });
    const archives = owner.entries.map(({ file, policy }) => {
      if (file.size !== policy.size || policy.path !== 'main/' + policy.name) {
        throw new Error('Unexpected validated owner archive ' + policy.key);
      }
      return { name: policy.name, data: file };
    });
    if (archives.length !== 28) throw new Error('The owner data set is incomplete');
    canvas = context.elements.canvas;
    const bitmapContext = canvas.getContext('bitmaprenderer');
    const drawing = bitmapContext ? null : canvas.getContext('2d');
    if (!bitmapContext && !drawing) throw new Error('No canvas presentation context is available');
    const page = new URL(location.href);
    const autoJoin = page.searchParams.get('join') === 'managed';
    const managed = autoJoin || page.pathname === '/cod2-mp/';
    const worker = new Worker(context.framework.publicUrl('/cod2-worker.js'), { name: 'cod2-client' });
    const listeners = new AbortController();
    const video = videoOptions(context.preferences?.values?.());
    runtime = { worker, listeners, visible: false, ...video, completed: null };
    listenToInput(listeners.signal);
    return new Promise((resolve, reject) => {
      function fail(reason) {
        if (runtime?.worker !== worker) return;
        const error = reason instanceof Error ? reason : new Error(String(reason || 'Native client stopped'));
        const wasVisible = runtime.visible;
        stop();
        state = 'crashed';
        context.log(error.message);
        context.setEngineState(state, { message: error.message });
        if (wasVisible) {
          context.showLauncher();
          context.setStatus(error.message, true);
        }
        reject(error);
      }
      function monitorStartup(stage) {
        clearTimeout(runtime.watchdog);
        runtime.watchdog = setTimeout(() => fail('Startup stalled for 120 seconds at ' + stage), 120000);
      }
      // The same worker survives Leave Game. Only callbacks for the
      // current attempt may send a join or close the client on failure.
      const newJoin = () => {
        if (!managed) return null;
        const attempt = createCod2Join(context, worker,
          () => join === attempt && runtime?.worker === worker && runtime.visible, fail);
        return attempt;
      };
      let join = newJoin();
      let joinRequested = autoJoin;
      let menuReady = false;
      if (join) runtime.joinMatch = () => {
        joinRequested = true;
        join({ menuReady });
      };
      monitorStartup('worker creation');
      worker.onerror = event => fail(event.message || 'The game worker stopped before reporting an error.');
      worker.onmessageerror = () => fail('Worker message could not be read');
      worker.onmessage = ({ data }) => {
        if (runtime?.worker !== worker) {
          data.bitmap?.close();
          return;
        }
        try {
          if (data.type === 'license-required') {
            stop();
            state = 'launcher';
            context.showLauncher();
            context.setStatus('Call of Duty 2 could not verify your license. Multiplayer requires an activated copy of the game.', true);
            // The prerequisite has been reported in the launcher's alert.
            // An early notification must also release the pending Play action.
            resolve();
            return;
          }
          if (data.type === 'disconnected') {
            joinRequested = menuReady = false;
            join = newJoin();
            releaseAll();
            context.log('Left the match. Press Shift + F8 from the main menu to rejoin.');
            return;
          }
          if (data.type === 'error') return fail(data.message);
          if (data.type === 'log') return context.log(data.text);
          if (data.type === 'audio') return audio.handle(data.packet);
          if (data.type === 'status') {
            if (!runtime.visible) {
              monitorStartup(data.text);
              context.setLoading(data.text, '', 90);
            }
            return;
          }
          if (data.type === 'video') return context.log('Native mode ' + data.width + ' × ' + data.height);
          if (data.type !== 'frame') return;
          const image = data.bitmap;
          if (!image?.width || !image?.height) throw new Error('Empty frame from client');
          if (canvas.width !== image.width) canvas.width = image.width;
          if (canvas.height !== image.height) canvas.height = image.height;
          if (bitmapContext) bitmapContext.transferFromImageBitmap(image);
          else {
            drawing.drawImage(image, 0, 0);
            image.close();
          }
          worker.postMessage({ type: 'presented' });
          // Never count loading, cinematic or inactive frames as gameplay samples.
          runtime.completed = data.active && Number.isSafeInteger(data.completedFrames) ? data.completedFrames : null;
          if (runtime.completed === null && canvas.dataset) delete canvas.dataset.cod2NativeFps;
          const next = data.active ? 'gameplay' : 'menu';
          if (!runtime.visible) {
            clearTimeout(runtime.watchdog);
            runtime.visible = true;
            state = next;
            context.showRuntime(state);
            monitorVideo(context, runtime);
            resolve();
          } else if (state !== next) {
            releaseAll();
            runtime.monitor?.stop();
            runtime.reported = false;
            runtime.monitor?.start();
            state = next;
            context.setEngineState(state);
          }
          menuReady = data.menuReady === true;
          if (joinRequested) join?.(data);
        } catch (error) {
          data.bitmap?.close();
          fail(error);
        }
      };
      worker.postMessage({ type: 'start', archives, managed, ...video });
    });
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      const response = await fetch(context.framework.publicUrl('/wasm-game-data.json'), { cache: 'no-store' });
      if (!response.ok) throw new Error('Archive policy request failed with HTTP ' + response.status);
      const policy = (await response.json()).variants[context.variant];
      if (!policy || policy.files.length !== 28) throw new Error('Missing CoD2 asset policy');
      dataSet = context.framework.createOwnerDataSet({
        namespace: policy.namespace, version: policy.version,
        files: policy.files.map(file => ({ ...file, mountName: file.name }))
      });
    },
    start(context) {
      if (runtime?.visible) return context.showRuntime(state);
      if (!pending) {
        pending = launch(context).catch(error => {
          stop();
          state = 'crashed';
          throw error;
        }).finally(() => { pending = null; });
      }
      return pending;
    },
    preferencesChanged(values, context) {
      if (!runtime) return;
      const next = videoOptions(values);
      if (runtime.targetFps !== next.targetFps) {
        runtime.targetFps = next.targetFps;
        runtime.worker.postMessage({ type: 'target-fps', targetFps: next.targetFps });
        runtime.monitor?.setTargetFps(next.targetFps);
        runtime.reported = false;
        if (canvas.dataset) delete canvas.dataset.cod2NativeFps;
      }
      if (next.width !== runtime.width && next.width !== runtime.deferredWidth) {
        context.log('New render size ' + next.width + ' × ' + next.height + ' applies at next launch.');
      }
      runtime.deferredWidth = next.width;
    },
    readEngineState: () => state,
    pointerMove(detail) {
      if (!runtime?.visible) return;
      // Absolute menu coordinates can jump by hundreds of pixels on the
      // first focus click. Only relative events should rotate the camera.
      if (state === 'gameplay' && !detail.captured) return;
      if (detail.captured) {
        if (state !== 'gameplay') return;
        send(1, pointer.x, pointer.y, Math.round(detail.movementX), Math.round(detail.movementY));
      } else {
        const x = Math.min(detail.targetWidth - 1, Math.max(0, Math.round(detail.x)));
        const y = Math.min(detail.targetHeight - 1, Math.max(0, Math.round(detail.y)));
        send(1, x, y, x - pointer.x, y - pointer.y);
        pointer = { x, y };
      }
    },
    pointerButton(detail) {
      if (!runtime?.visible || detail.pressed && !detail.inside) return;
      // The shell captures after pointerup. The first click is focus only.
      if (state === 'gameplay' && !detail.captured) return;
      if (!detail.captured) globalThis.WasmGameAdapter.pointerMove(detail);
      button(detail.button, detail.pressed);
    },
    captureLost() {
      releaseAll();
      if (state === 'gameplay') { key(27, true); key(27, false); }
    },
    controllerChanged(detail) {
      // The framework reports a null index before switching active devices.
      if (detail?.activeIndex == null) releaseController();
    },
    controllerFrame({ actions, deltaMs }) {
      if (!actions || !runtime?.visible) return releaseController();
      const menu = state === 'menu';
      const bindings = [
        [menu ? keys.ArrowUp : 119, actions.forward],
        [menu ? keys.ArrowDown : 115, actions.backward],
        [menu ? keys.ArrowLeft : 97, actions.left],
        [menu ? keys.ArrowRight : 100, actions.right],
        [menu ? 13 : 32, actions.jump],
        [27, menu ? Math.max(actions.menu || 0, actions.crouch || 0) : actions.menu],
        [9, menu ? 0 : actions.scoreboard]
      ];
      for (const [symbol, amount] of bindings) {
        const down = amount > 0.45;
        if (!down) waitForRelease.delete(symbol);
        else if (snapshotPad) waitForRelease.add(symbol);
        if (waitForRelease.has(symbol)) continue;
        if (padKeys.has(symbol) === down) continue;
        if (down) padKeys.add(symbol); else padKeys.delete(symbol);
        if (!keyboardHolds(symbol)) key(symbol, down);
      }
      const looking = Boolean(actions.lookX || actions.lookY);
      if (snapshotPad) waitForLookCenter = looking;
      snapshotPad = false;
      if (!looking) waitForLookCenter = false;
      if (menu || !looking || waitForLookCenter || !(deltaMs > 0)) return;
      // Preserve the old 60 Hz sensitivity, keep fractional native units and
      // cap a delayed sample so resuming a stalled tab cannot cause a jump.
      const step = 540 * Math.min(deltaMs, 50) / 1000;
      lookX += (actions.lookX || 0) * step;
      lookY += (actions.lookY || 0) * step;
      const dx = Math.round(lookX), dy = Math.round(lookY);
      lookX -= dx;
      lookY -= dy;
      if (dx || dy) send(1, pointer.x, pointer.y, dx, dy);
    }
  });
})();
