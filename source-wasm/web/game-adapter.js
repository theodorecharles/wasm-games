/* global WasmGameAdapter */
'use strict';

(function (global) {
  const STATE_CODES = Object.freeze({
    0: 'launcher',
    1: 'loading',
    2: 'menu',
    3: 'gameplay',
    4: 'paused',
    5: 'debrief',
    6: 'crashed'
  });

  const PROFILE_CVARS = Object.freeze({
    default: { mat_picmip: '0', r_rootlod: '0', mat_reducefillrate: '0' },
    quality: { mat_picmip: '-1', r_rootlod: '0', mat_reducefillrate: '0' },
    ultra: { mat_picmip: '-1', r_rootlod: '0', mat_reducefillrate: '0' },
    performance: { mat_picmip: '2', r_rootlod: '2', mat_reducefillrate: '1' }
  });
  const FPS_TARGETS = [30, 45, 60, 90, 120, 144, 165, 240];
  function graphicsProfile(values) {
    const profile = values?.qualityProfile ?? values?.profile;
    if (profile === 'ultra' && !ultraAvailable) return 'default';
    return Object.hasOwn(PROFILE_CVARS, profile) ? profile : 'default';
  }

  function requestedFps(values) {
    const target = Number(values?.targetFps);
    return FPS_TARGETS.includes(target) ? target : null;
  }

  const LAZY_MIN_BYTES = 16 * 1024 * 1024;
  const RANGE_CHUNK_BYTES = 1024 * 1024;
  const HEAP_GUARD_BYTES = 16;
  const KNOWN_OWNER_RECIPES = Object.freeze([
    'goty-2014-plus-legacy-shaders-v1',
    'steam-legacy-hl2-v1',
    'steam-legacy-loose-v1',
    'steam-portal-v1',
    'steam-portal-loose-v1',
    'steam-portal-legacy-shaders-v1',
    'steam-episodes-legacy-base-v1',
    'steam-lostcoast-legacy-base-v1'
  ]);
  const VARIANT_TITLES = Object.freeze({
    hl2: 'Half-Life 2',
    portal: 'Portal',
    episodic: 'Half-Life 2: Episode One',
    ep2: 'Half-Life 2: Episode Two',
    lostcoast: 'Half-Life 2: Lost Coast'
  });
  const SOURCE_VARIANTS = new Set(['hl2', 'episodic', 'ep2', 'lostcoast', 'portal']);
  const PREFETCH_PREFIXES = Object.freeze([
    'materials/debug/',
    'materials/console/',
    'materials/vgui/',
    'materials/engine/',
    'materials/dev/',
    'shaders/',
    'vgui/',
    'resource/',
    'hl2/resource/',
    'portal/resource/',
    'episodic/resource/',
    'ep2/resource/',
    'lostcoast/resource/',
    'platform/resource/'
  ]);

  const GRAPHICS_LOSS_MESSAGE = 'The graphics context was lost. Reload to restart the renderer.';
  const RESTORE_STOPPED_MESSAGE = 'Loading stopped at your request. Reload the game and choose a saved game to try again.';
  let engineState = 'launcher';
  let captureIntent = false;
  let started = false;
  let rendererRetired = false;
  let starting = null;
  let nativeModule = null;
  let persistAttached = false;
  let ownerRevision = '';
  let manifest = null;
  let ultraAvailable = false;
  let lastPreferences = null;
  let preferencesPending = true;
  let fpsPending = false;
  let lastPointer = { x: 0, y: 0, captured: false };
  let debugNativeStateReported = false;
  const workerBridges = new WeakMap();
  const lazyByPath = new Map();
  let publicUrl = value => value;

  function sanitizePlayerName(name) {
    const raw = String(name == null ? '' : name);
    const stripped = raw.replace(/[^\x20-\x7E]/g, '').replace(/[<>"`]/g, '').trim();
    return stripped.slice(0, 32) || 'Player';
  }

  function decodeEngineState(code) {
    return STATE_CODES[code] || 'crashed';
  }

  function nativeFn(mod, name) {
    if (!mod) return null;
    if (typeof mod[name] === 'function') return mod[name];
    const underscored = `_${name}`;
    if (typeof mod[underscored] === 'function') return mod[underscored];
    // cwrap creates a callable wrapper even when the native export is absent.
    // Optional diagnostics must not probe that wrapper and abort the runtime.
    return null;
  }

  function readNativeState(mod) {
    if (threadedSideRuntime(mod)) return workerBridges.get(mod)?.state || 'loading';
    const fn = nativeFn(mod, 'source_wasm_read_engine_state');
    if (!fn) return engineState === 'launcher' ? 'loading' : engineState;
    const raw = fn();
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.dataset.debugNativeState = String(raw);
      const phaseFn = nativeFn(mod, 'source_wasm_read_map_phase');
      if (phaseFn) {
        try {
          document.documentElement.dataset.debugNativeMapPhase = String(phaseFn());
        } catch (error) {
          document.documentElement.dataset.debugNativeMapPhase = `error:${String(error && error.message ? error.message : error)}`;
        }
      }
      const countFn = nativeFn(mod, 'source_wasm_read_map_phase_history_count');
      const historyFn = nativeFn(mod, 'source_wasm_read_map_phase_history');
      if (countFn && historyFn) {
        try {
          const traceCount = countFn();
          const trace = [];
          const first = Math.max(0, traceCount - 32);
          for (let i = first; i < traceCount; i += 1) {
            trace.push(historyFn(i));
          }
          document.documentElement.dataset.debugNativePhaseTrace = trace.join(',');
        } catch (_) {}
      }
    }
    if (!debugNativeStateReported && typeof console !== 'undefined') {
      debugNativeStateReported = true;
      console.log(`[source-wasm-debug] native state raw=${raw}`);
    }
    return decodeEngineState(raw);
  }

  function readNativeCaptureIntent(mod) {
    if (threadedSideRuntime(mod)) return workerBridges.get(mod)?.captureIntent === true;
    const fn = nativeFn(mod, 'source_wasm_read_capture_intent');
    if (!fn) return false;
    return !!fn();
  }

  function nativePause(mod) {
    if (threadedSideRuntime(mod)) return workerBridges.get(mod)?.pause() || false;
    const fn = nativeFn(mod, 'source_wasm_pause');
    if (fn) fn();
  }

  // SDL scancodes are physical bindings. Use the same event queue as the
  // real keyboard, without enabling a second native joystick mapping.
  const playBindings = {
    forward: 26, backward: 22, left: 4, right: 7, jump: 44, crouch: 224, // W S A D Space Ctrl
    reload: 21, weapon: 8, sprint: 225, melee: 30, scoreboard: 9 // R E Shift 1 F
  };
  const menuBindings = { forward: 82, backward: 81, left: 80, right: 79, jump: 40, crouch: 41 };
  let controllerMode = null, controllerX = 0, controllerY = 0, menuX = 640, menuY = 360;
  let controllerShell = null, controllerDevice = null;
  const held = new Map(), blocked = new Set();

  function releaseController(sendReleases = true) {
    for (const [name, [kind, code]] of held) {
      if (sendReleases && kind !== 'wheel') nativeModule?.sourceWasmControllerInput?.(kind, code, false, menuX, menuY);
      blocked.add(name);
    }
    held.clear();
    controllerX = controllerY = 0;
    controllerShell?.setControllerCursor?.(null);
    controllerShell = null;
    controllerMode = null;
  }

  function controllerFrame(detail, context) {
    const actions = detail?.actions;
    if (!actions) return;
    const device = detail.gamepad?.key ?? null;
    if (device !== controllerDevice) {
      blocked.clear();
      controllerDevice = device;
    }
    const send = nativeModule?.sourceWasmControllerInput;
    const mode = !started || typeof send !== 'function' ? null
      : engineState === 'gameplay' ? 'play' : ['menu', 'paused'].includes(engineState) ? 'menu' : null;
    if (controllerMode !== mode) {
      releaseController();
      controllerMode = mode;
    }
    for (const name of blocked) if (!(actions[name] >= 0.4)) blocked.delete(name);
    if (!mode) {
      // The shell polls during launcher and loading screens. A button held
      // there must be released before it can act on the first native frame.
      for (const name of Object.keys(actions)) if (actions[name] >= 0.4) blocked.add(name);
      return;
    }
    const menu = mode === 'menu';
    const elapsed = Math.min(100, Math.max(0, Number(detail.deltaMs) || 0));
    const { width, height } = displaySize;
    controllerX += (Number(actions.lookX) || 0) * elapsed * (menu ? 0.85 * width / baselineSize.width : 2.2);
    controllerY += (Number(actions.lookY) || 0) * elapsed * (menu ? 0.85 * height / baselineSize.height : 2.2);
    const dx = Math.trunc(controllerX), dy = Math.trunc(controllerY);
    controllerX -= dx;
    controllerY -= dy;
    if (dx || dy) {
      if (menu) {
        menuX = Math.max(0, Math.min(width - 1, menuX + dx));
        menuY = Math.max(0, Math.min(height - 1, menuY + dy));
        controllerShell = context?.shell;
        controllerShell?.setControllerCursor?.({ normalizedX: menuX / width, normalizedY: menuY / height });
      }
      send('motion', 0, false, menu ? menuX : width / 2, menu ? menuY : height / 2, dx, dy);
    }
    function bind(name, kind, code) {
      const down = actions[name] >= 0.4 && !blocked.has(name);
      if (held.has(name) === down) return;
      if ((down || kind !== 'wheel') && !send(kind, code, down, menuX, menuY)) return;
      if (down) held.set(name, [kind, code]);
      else held.delete(name);
    }
    for (const [name, scan] of Object.entries(menu ? menuBindings : playBindings)) bind(name, 'key', scan);
    bind('menu', 'key', 41);
    bind('attack', 'button', 1);
    bind('altAttack', 'button', 3);
    if (!menu) {
      bind('previousWeapon', 'wheel', 1);
      bind('nextWeapon', 'wheel', -1);
    }
  }

  function applyIdentity(mod, values) {
    const name = sanitizePlayerName(values && values.playerName);
    if (nativeFn(mod, 'source_wasm_set_player_name') && typeof mod.ccall === 'function') {
      try { mod.ccall('source_wasm_set_player_name', null, ['string'], [name]); } catch (_) {}
    }
    return name;
  }

  function applyGraphics(mod, values) {
    const profile = graphicsProfile(values);
    if (nativeFn(mod, 'source_wasm_set_cvar') && typeof mod.ccall === 'function') {
      for (const [name, value] of Object.entries(PROFILE_CVARS[profile])) {
        try { mod.ccall('source_wasm_set_cvar', null, ['string', 'string'], [name, value]); } catch (_) {}
      }
    }
    return profile;
  }

  function applyReadyPreferences(mod, state) {
    if (!['menu', 'gameplay', 'paused', 'debrief'].includes(state)) return;
    const fps = requestedFps(lastPreferences);
    if (threadedSideRuntime(mod)) {
      const values = lastPreferences || {};
      const bridge = workerBridges.get(mod);
      if (preferencesPending && bridge?.enqueue(2, `${sanitizePlayerName(values.playerName)}\n${graphicsProfile(values)}`)) {
        preferencesPending = false;
      }
      // fps_max is FCVAR_NOT_CONNECTED. The launch argument is authoritative
      // in play. Reapply only at a menu, after the engine has read its config.
      if (fpsPending && fps && state === 'menu' && bridge?.enqueue(1, `fps_max ${fps}`)) fpsPending = false;
      bridge?.quality?.flush();
      return;
    }
    if (!preferencesPending) return;
    applyIdentity(mod, lastPreferences || {});
    applyGraphics(mod, lastPreferences || {});
    if (fps && nativeFn(mod, 'source_wasm_set_cvar') && typeof mod.ccall === 'function') {
      mod.ccall('source_wasm_set_cvar', null, ['string', 'string'], ['fps_max', String(fps)]);
    }
    preferencesPending = false;
  }

  function loadFactory() {
    if (typeof global.createSourceEngineModule === 'function') {
      return Promise.resolve(global.createSourceEngineModule);
    }
    if (typeof document === 'undefined') {
      return Promise.reject(new Error('Source engine factory is missing'));
    }
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = assetUrl('source-engine.js');
      script.onload = () => {
        if (typeof global.createSourceEngineModule === 'function') resolve(global.createSourceEngineModule);
        else reject(new Error('Source engine factory is missing'));
      };
      script.onerror = () => reject(new Error('Source engine factory failed to load'));
      document.head.appendChild(script);
    });
  }

  // A test/build cache key is supplied as ?cb=... while iterating on the
  // native binary. Keep the JavaScript loader and its wasm companion on the
  // same key so a headed browser cannot silently execute an older build.
  function assetUrl(name) {
    const resource = publicUrl(`/${name}`);
    if (typeof location === 'undefined') return resource;
    const key = new URL(location.href).searchParams.get('cb');
    return key ? `${resource}?cb=${encodeURIComponent(key)}` : resource;
  }

  // The framework places the canvas. Only the Source game thread may
  // change its backing size once Emscripten has transferred the canvas.
  const baselineSize = Object.freeze({ width: 1280, height: 720 });
  let displaySize = baselineSize;
  let viewport = null;
  function viewportPixels(detail, menu = false) {
    const w = Number(detail?.requestedWidth ?? global.visualViewport?.width ?? global.innerWidth);
    const h = Number(detail?.requestedHeight ?? global.visualViewport?.height ?? global.innerHeight);
    if (!(Number.isFinite(w) && Number.isFinite(h) && w >= 2 && h >= 2)) return null;
    const ratio = Math.max(4 / 3, Math.min(32 / 9, w / h));
    const dpr = Number(global.devicePixelRatio);
    const factor = dpr > 0 && Number.isFinite(dpr) ? dpr : 1;
    const logical = Math.min(h, w / ratio);
    // Most VGUI dialogs use fixed pixel coordinates. Keep them readable
    // on dense displays and return to the physical buffer in play.
    const limit = menu ? Math.max(720, Math.min(1080, logical)) : 2160;
    const height = Math.max(480, Math.min(logical * factor, limit, 3840 / ratio));
    const even = value => Math.round(value / 2) * 2;
    return { width: even(height * ratio), height: even(height) };
  }

  function setDisplaySize(size) {
    menuX = Math.min(size.width - 1, Math.round(menuX * size.width / displaySize.width));
    menuY = Math.min(size.height - 1, Math.round(menuY * size.height / displaySize.height));
    displaySize = size;
  }

  function windowFollowsViewport(context) {
    return SOURCE_VARIANTS.has(context.variant) && context.config?.displayMode === 'dynamic' && context.config?.nativeManaged === true;
  }

  function createWindowResize(module, context, bridge) {
    if (!windowFollowsViewport(context)) return null;
    const canvas = module.canvas;
    const data = global.document?.documentElement?.dataset;
    let menu = false;
    let timer = 0, desired = viewportPixels(viewport) || displaySize, pending = null, ticks = 0;
    const same = (a, b) => a.width === b.width && a.height === b.height;
    function schedule(delay) {
      if (timer) global.clearTimeout(timer);
      timer = global.setTimeout(update, delay);
    }
    function showSize() {
      if (data) data.sourceResolution = displaySize.width + 'x' + displaySize.height;
      context.shell?.resize?.();
    }
    function update() {
      timer = 0;
      if (!bridge.active) return;
      if (pending) {
        if (same(canvas, pending)) {
          setDisplaySize(pending);
          pending = null;
          showSize();
        } else if (++ticks < 80) {
          return schedule(50);
        } else {
          context.log('[source-wasm] Video mode request timed out. Keeping the current resolution.');
          if (same(pending, desired)) desired = displaySize;
          pending = null;
        }
      }
      if (same(displaySize, desired)) return;
      if (bridge.state !== 'gameplay' && bridge.state !== 'menu' && bridge.state !== 'paused') return;
      const mode = 'mat_setvideomode ' + desired.width + ' ' + desired.height + ' 1';
      if (bridge.enqueue(1, mode)) {
        pending = desired;
        ticks = 0;
      }
      if (pending) schedule(80);
    }
    function request(detail) {
      const size = viewportPixels(detail, menu);
      if (!bridge.active || !size || same(size, desired)) return;
      desired = size;
      if (!pending) schedule(200);
    }
    // A DPR change can leave the CSS viewport unchanged, for example
    // when dragging a window between screens at different densities.
    let density;
    function watchDensity() {
      density?.removeEventListener?.('change', watchDensity);
      density = global.matchMedia?.('(resolution: ' + global.devicePixelRatio + 'dppx)');
      density?.addEventListener?.('change', watchDensity);
      request(viewport);
    }
    watchDensity();
    return {
      request,
      mounted: showSize,
      stateChanged() {
        const visible = bridge.state === 'menu' || bridge.state === 'paused';
        if (menu !== visible) {
          menu = visible;
          request(viewport);
        }
        if (bridge.active && !timer && !pending && !same(displaySize, desired)) schedule(200);
      },
      destroy() {
        density?.removeEventListener?.('change', watchDensity);
        if (data) delete data.sourceResolution;
        if (timer) global.clearTimeout(timer);
        timer = 0;
      }
    };
  }

  function ensureEngineCanvas() {
    if (typeof document === 'undefined') return undefined;
    let canvas = document.querySelector('#canvas')
      || document.querySelector('[data-shell-canvas]')
      || document.querySelector('canvas');
    if (!canvas) {
      canvas = document.createElement('canvas');
      const host = document.querySelector('[data-wasm-game], #runtime, main, #app, body') || document.body;
      if (host) host.appendChild(canvas);
    }
    canvas.id = 'canvas';
    // Match the native window before the game pthread takes canvas ownership.
    // The shell only sizes CSS; resizing HTMLCanvasElement after transfer throws.
    if (canvas.width !== displaySize.width) canvas.width = displaySize.width;
    if (canvas.height !== displaySize.height) canvas.height = displaySize.height;
    const runtime = document.querySelector('#runtime');
    if (runtime) runtime.hidden = false;
    return canvas;
  }

  async function createNativeModule(context, onAbort, onPrepared, preInit) {
    const factory = await loadFactory();
    const options = {
      noInitialRun: true,
      // Emscripten forwards this handler from pthreads only when it is
      // present while the worker pool is created, before the factory resolves.
      onAbort,
      onExit(status) {
        if (Number.isInteger(status) && status !== 0) onAbort(`Source exited with status ${status}.`);
      },
      preInit,
      preRun: [module => onPrepared?.(module)],
      print: (text) => {
        const line = String(text);
        // Native startup can report one font line per mounted VGUI object;
        // keep the browser console usable for actual engine diagnostics.
        if (typeof console !== 'undefined' && !line.startsWith('Found font:')) console.log(line);
        if (context && context.log) context.log(line);
      },
      printErr: (text) => {
        const line = String(text);
        // With keepRuntimeAlive the SDK can report an early native exit
        // without calling onExit, leaving the launcher waiting forever.
        const exit = /^program exited \(with status: (-?\d+)\), but keepRuntimeAlive\(\) is set/.exec(line);
        if (exit && (exit[1] !== '0' || engineState === 'loading')) onAbort(`Source exited with status ${exit[1]}.`);
        if (typeof console !== 'undefined' && !line.startsWith('Found font:')) console.error(line);
        if (context && context.log) context.log(line);
      },
      locateFile: (name) => assetUrl(name),
      canvas: ensureEngineCanvas()
    };
    const ready = factory(options);
    // The retained SDK exports its worker pool on the supplied object before
    // awaiting Wasm compilation. Errors during that wait precede preRun.
    // A factory returning a different object still uses the preRun fallback.
    if (threadedSideRuntime(options) && Object.getOwnPropertyDescriptor(options, 'PThread')?.value) {
      onPrepared?.(options);
    }
    return ready;
  }

  function ownerPathUrl(rel) {
    const path = publicUrl(`/owner/${String(rel || '').replace(/^\/+/, '').split('/').map(encodeURIComponent).join('/')}`);
    return ownerRevision ? path + '?rev=' + ownerRevision : path;
  }

  function ensureParent(FS, filePath) {
    const slash = filePath.lastIndexOf('/');
    const directory = slash > 0 ? filePath.slice(0, slash) : '/';
    if (typeof FS.mkdirTree === 'function') {
      try { FS.mkdirTree(directory); } catch (_) {}
    }
  }

  function liveHeapU8(mod) {
    if (mod && typeof mod.updateMemoryViews === 'function') {
      try { mod.updateMemoryViews(); } catch (_) {}
    }
    if (mod && mod.HEAPU8 && mod.HEAPU8.buffer) return mod.HEAPU8;
    return null;
  }

  function ownerReadTarget(module, buffer, offset) {
    if (!Number.isSafeInteger(offset) || offset < 0 || !buffer || buffer.BYTES_PER_ELEMENT !== 1) {
      throw new Error(`invalid owner-file destination ${offset}`);
    }
    // Decide before synchronous HTTP I/O: a native memory growth during the
    // read may detach this view. FS.readFile also supplies independent JS
    // buffers, where offset zero is valid and must never address native memory.
    const heap = module.HEAPU8;
    const heapOffset = heap && buffer.buffer === heap.buffer ? buffer.byteOffset + offset : null;
    return { module, buffer, offset, heapOffset };
  }

  function writeOwnerRead(target, bytes) {
    if (!bytes || !bytes.length) return 0;
    const native = target.heapOffset !== null;
    const offset = native ? target.heapOffset : target.offset;
    if (native && offset < HEAP_GUARD_BYTES) {
      throw new Error(`refusing heap write of ${bytes.length} bytes at ${offset}`);
    }
    const destination = native ? liveHeapU8(target.module) : target.buffer;
    if (!destination || typeof destination.set !== 'function') {
      throw new Error('no writable destination for owner-file read');
    }
    if (offset + bytes.length > destination.length) {
      throw new Error(`owner-file write ${offset}+${bytes.length} exceeds ${destination.length}`);
    }
    destination.set(bytes, offset);
    return bytes.length;
  }

  function absoluteOwnerUrl(url) {
    if (typeof location === 'undefined') return url;
    try { return new URL(url, location.href).href; } catch (_) { return url; }
  }

  function bytesFromBinaryString(text) {
    const out = new Uint8Array(text.length);
    for (let i = 0; i < text.length; i += 1) out[i] = text.charCodeAt(i) & 0xff;
    return out;
  }

  function checkedOwnerBytes(bytes, expected, url) {
    if (bytes.length !== expected) {
      throw new Error(`Owner-file byte count mismatch for ${url}: expected ${expected}, received ${bytes.length}.`);
    }
    return bytes;
  }

  function syncFetchFile(url, size) {
    const bytes = new Uint8Array(size);
    for (let start = 0; start < size; start += RANGE_CHUNK_BYTES) {
      const end = Math.min(start + RANGE_CHUNK_BYTES, size) - 1;
      bytes.set(syncFetchRange(url, start, end), start);
    }
    return bytes;
  }

  function syncFetchRange(url, start, end) {
    if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end)
      || start < 0 || end < start || end - start >= RANGE_CHUNK_BYTES) {
      throw new Error(`Invalid owner-file range ${start}-${end}.`);
    }
    if (typeof XMLHttpRequest !== 'function') {
      throw new Error(`Cannot fetch ${url} bytes ${start}-${end} (no XMLHttpRequest).`);
    }
    const installed = globalThis.WasmGameInstall?.readOwnerRange(url, start, end);
    if (installed instanceof Uint8Array) return checkedOwnerBytes(installed, end - start + 1, url);
    // Binary over sync XHR is only possible via responseText, whose decode the
    // browser content-sniffs (some byte patterns come back UTF-16 = corrupt).
    // Request base64 (pure ASCII, always lossless) and decode locally.
    const sep = url.includes('?') ? '&' : '?';
    if (typeof atob !== 'function') throw new Error('Base64 decoding is required for owner-file reads.');
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const xhr = new XMLHttpRequest();
        const retry = attempt ? `&retry=${attempt}` : '';
        xhr.open('GET', `${absoluteOwnerUrl(url)}${sep}b64=1&range=${start}-${end}${retry}`, false);
        // The URL bounds raw bytes; HTTP Range would instead address the
        // encoded representation and can truncate it at an intermediary.
        if (xhr.overrideMimeType) xhr.overrideMimeType('text/plain; charset=us-ascii');
        xhr.send(null);
        if (xhr.status !== 200) {
          throw new Error(`Downloading ${url} bytes ${start}-${end} failed with HTTP ${xhr.status}.`);
        }
        const encoded = String(xhr.responseText || '').replace(/\s+/g, '');
        if (encoded.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(encoded)) {
          throw new Error(`Invalid base64 owner-file response for ${url}.`);
        }
        return checkedOwnerBytes(bytesFromBinaryString(atob(encoded)), end - start + 1, url);
      } catch (error) {
        if (attempt === 2) throw error;
      }
    }
  }

  async function asyncFetchRange(url, start, end) {
    const response = await fetch(absoluteOwnerUrl(url), {
      headers: { Range: `bytes=${start}-${end}` },
      credentials: 'same-origin',
      cache: ownerRevision ? 'force-cache' : 'no-store'
    });
    if (!response.ok) throw new Error(`HTTP ${response.status} fetching ${url} bytes ${start}-${end}.`);
    return checkedOwnerBytes(new Uint8Array(await response.arrayBuffer()), end - start + 1, url);
  }

  async function fetchOwnerWithRetry(url) {
    for (let attempt = 0; ; attempt++) {
      try {
        const response = await fetch(url, { cache: attempt ? 'reload' : ownerRevision ? 'force-cache' : 'no-store', credentials: 'same-origin' });
        if (attempt >= 2 || response.ok || ![408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524].includes(response.status)) return response;
        if (response.body && typeof response.body.cancel === 'function') await response.body.cancel();
      } catch (error) {
        if (attempt >= 2) throw error;
      }
      await new Promise(resolve => setTimeout(resolve, 200 * (attempt + 1)));
    }
  }

  function createRangeLazyContents(url, size) {
    const chunks = [];
    const inflight = [];
    const chunkSize = RANGE_CHUNK_BYTES;
    return {
      url,
      length: size,
      byteLength: size,
      chunkSize,
      async prefetchChunk(index) {
        if (chunks[index]) return chunks[index];
        if (inflight[index]) return inflight[index];
        const from = index * chunkSize;
        if (from >= size) {
          chunks[index] = new Uint8Array(0);
          return chunks[index];
        }
        const to = Math.min(from + chunkSize, size) - 1;
        inflight[index] = asyncFetchRange(url, from, to).then(bytes => {
          chunks[index] = bytes;
          return bytes;
        }).finally(() => {
          inflight[index] = null;
        });
        return inflight[index];
      },
      ensureChunk(index) {
        if (chunks[index]) return chunks[index];
        const from = index * chunkSize;
        if (from >= size) return new Uint8Array(0);
        const to = Math.min(from + chunkSize, size) - 1;
        chunks[index] = syncFetchRange(url, from, to);
        return chunks[index];
      },
      subarray(start, end) {
        const from = Math.min(size, Math.max(0, start || 0));
        const to = Math.min(size, Math.max(from, end == null ? size : end));
        const out = new Uint8Array(Math.max(0, to - from));
        let written = 0;
        while (written < out.length) {
          const abs = from + written;
          const index = (abs / chunkSize) | 0;
          const chunk = this.ensureChunk(index);
          const offset = abs % chunkSize;
          const n = Math.min(chunk.length - offset, out.length - written);
          if (n <= 0) {
            throw new Error(`range-lazy read stalled for ${url} at chunk ${index}`);
          }
          out.set(chunk.subarray(offset, offset + n), written);
          written += n;
        }
        return out;
      }
    };
  }

  function mountLazyOwnerFile(module, dest, url, size, source) {
    const FS = module.FS;
    const parent = dest.slice(0, dest.lastIndexOf('/')) || '/game';
    const name = dest.slice(dest.lastIndexOf('/') + 1);
    try { FS.unlink(dest); } catch (_) {}
    const node = FS.createFile(parent, name, { isDevice: false }, true, true);
    node.contents = source;
    node.usedBytes = size;
    function readContents(start, end) {
      try { return node.contents.subarray(start, end); }
      catch (error) {
        if (typeof module.sourceWasmOwnerFailure === 'function') module.sourceWasmOwnerFailure(String(error && error.message || error));
        throw error;
      }
    }
    // Native caches may chmod, truncate, append to or mmap an owner file.
    // Keep ordinary MEMFS sizes and materialize a private copy before any
    // operation that requires mutable contiguous storage. HTTP owner data is
    // never modified; untouched nodes continue to fetch only on demand.
    function materialize(keep = node.usedBytes) {
      if (!source) return;
      const bytes = keep ? checkedOwnerBytes(readContents(0, keep), keep, url) : new Uint8Array(0);
      node.contents = bytes;
      node.usedBytes = keep;
      source = null;
      lazyByPath.delete(dest);
    }
    const nodeOps = Object.assign({}, node.node_ops);
    const setattr = nodeOps.setattr;
    if (typeof setattr === 'function') {
      nodeOps.setattr = function ownerSetattr(target, attr) {
        if (attr.size !== undefined && attr.size !== target.usedBytes) {
          materialize(Math.min(target.usedBytes, attr.size));
        }
        return setattr(target, attr);
      };
    }
    node.node_ops = nodeOps;
    const ops = Object.assign({}, node.stream_ops);
    ops.read = function ownerRead(stream, buffer, offset, length, position) {
      if (position < 0 || length <= 0 || position >= node.usedBytes) return 0;
      const target = ownerReadTarget(module, buffer, offset);
      const end = Math.min(position + length, node.usedBytes);
      return writeOwnerRead(target, readContents(position, end));
    };
    const write = ops.write;
    if (typeof write === 'function') {
      ops.write = function ownerWrite(stream, buffer, offset, length, position, canOwn) {
        if (!length) return 0;
        if (source) {
          // Snapshot native source bytes before synchronous I/O can invalidate
          // a heap view, then let MEMFS perform its normal write semantics.
          buffer = new Uint8Array(buffer.subarray(offset, offset + length));
          offset = 0;
          materialize();
        }
        return write(stream, buffer, offset, length, position, canOwn);
      };
    }
    for (const name of ['allocate', 'mmap', 'msync']) {
      const operation = ops[name];
      if (typeof operation !== 'function') continue;
      ops[name] = function ownerStorageOperation(...args) {
        materialize();
        return operation(...args);
      };
    }
    node.stream_ops = ops;
    return node;
  }

  function mountRangeLazyFile(module, dest, url, size) {
    const lazy = createRangeLazyContents(url, size);
    const node = mountLazyOwnerFile(module, dest, url, size, lazy);
    lazyByPath.set(dest, lazy);
    return node;
  }

  function mountLazyWholeFile(module, dest, url, size, initialBytes = null) {
    let cached = initialBytes;
    return mountLazyOwnerFile(module, dest, url, size, {
      length: size,
      subarray(start, end) {
        if (!cached) cached = syncFetchFile(url, size);
        return cached.subarray(start, end);
      }
    });
  }

  function writeOwnerBytes(FS, dest, bytes) {
    const parent = dest.slice(0, dest.lastIndexOf('/')) || '/game';
    const name = dest.slice(dest.lastIndexOf('/') + 1);
    if (typeof FS.createDataFile === 'function') {
      try { FS.unlink(dest); } catch (_) {}
      FS.createDataFile(parent, name, bytes, true, false, true);
    } else if (typeof FS.writeFile === 'function') {
      FS.writeFile(dest, bytes);
    } else {
      throw new Error('Emscripten FS cannot write owner data.');
    }
  }

  function blockedOwnerRel(rel) {
    const base = String(rel || '').split('/').pop() || '';
    return /glshaders\.cfg$/i.test(base) || /\.(dll|exe|so|dylib|asi)(?:$|[_-]\d+$)/i.test(base);
  }

  async function preloadOwnerFiles(files, startupFiles, onProgress, loaded = new Map()) {
    const sizes = new Map(files.map(row => [String(Array.isArray(row) ? row[0] : row.path), Number(Array.isArray(row) ? row[1] : row.size)]));
    const selected = new Map();
    for (const [rel, size] of sizes) {
      if (/gameinfo\.txt$|steam\.inf$|\.ttf$|\/resource\/(?:gameui|valve|hl2|portal|episodic|ep2|lostcoast|platform|vgui)_[^/]+\.txt$/i.test(rel)
          || /^(hl2|portal|episodic|ep2|lostcoast)\/cfg\//i.test(rel)) selected.set(rel, size);
    }
    if (startupFiles !== undefined) {
      if (!Array.isArray(startupFiles) || startupFiles.length > 8192) throw new Error('Invalid startup-file plan.');
      for (const row of startupFiles) {
        if (!Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'string'
            || sizes.get(row[0]) !== row[1] || !Number.isSafeInteger(row[1]) || row[1] < 0
            || row[1] >= LAZY_MIN_BYTES || blockedOwnerRel(row[0])
            || !/^(hl2|portal|episodic|ep2|lostcoast|platform)\//.test(row[0]) || row[0].split('/').some(part => !part || part.startsWith('.'))
            || row[0].includes('\\') || /^(hl2|portal|episodic|ep2|lostcoast)\/save\//i.test(row[0])) throw new Error('Startup-file plan differs from the owner index.');
        selected.set(row[0], row[1]);
      }
    }
    const rows = [...selected];
    if (rows.reduce((n, row) => n + row[1], 0) > 512 * 1024 * 1024) throw new Error('Startup-file plan exceeds the memory limit.');
    let next = 0, finished = 0, failed = false;
    await Promise.all(Array.from({ length: Math.min(8, rows.length) }, async () => {
      try { while (!failed && next < rows.length) {
        const [rel, size] = rows[next++], url = ownerPathUrl(rel);
        if (!loaded.has(rel)) {
          const response = await fetchOwnerWithRetry(url);
          if (!response.ok) throw new Error(`Downloading ${rel} failed with HTTP ${response.status}.`);
          loaded.set(rel, checkedOwnerBytes(new Uint8Array(await response.arrayBuffer()), size, url));
        }
        finished++;
        if (!failed && onProgress) onProgress({ index: finished - 1, total: rows.length, key: rel, url, phase: 'preload' });
      } } catch (error) { failed = true; throw error; }
    }));
    return loaded;
  }

  async function loadPolicyFiles(context, index) {
    const loaded = new Map();
    // Only the title's small validated metadata belongs in IndexedDB. Large
    // startup lists use the HTTP cache and map ranges stay demand-loaded.
    if (!context.dataClient?.load || !ownerRevision) return loaded;
    const sizes = new Map(index.files);
    const files = manifest.files.map(file => {
      const sha256 = index.policySha256?.[file.path];
      if (![context.variant + '/gameinfo.txt', context.variant + '/steam.inf'].includes(file.path) ||
          !/^[a-f0-9]{64}$/.test(sha256 || '') || file.size !== sizes.get(file.path) ||
          !Number.isSafeInteger(file.size) || file.size <= 0 || file.size > 1024 * 1024) {
        throw new Error('Owner metadata does not match the selected game.');
      }
      return { ...file, mountName: file.path, sha256 };
    });
    const set = context.framework.createOwnerDataSet({
      namespace: manifest.namespace,
      version: manifest.version + '-' + context.variant + '-' + ownerRevision,
      files
    });
    const result = await context.dataClient.load(set, { persist: false });
    for (const entry of result.entries) {
      const path = entry.mountName;
      loaded.set(path, checkedOwnerBytes(new Uint8Array(await entry.file.arrayBuffer()), sizes.get(path), path));
    }
    return loaded;
  }

  async function mountOwnerFilesFromHttp(module, onProgress, context) {
    const variant = context.variant;
    const FS = module && module.FS;
    if (!FS) throw new Error('An Emscripten FS instance is required to mount owner data.');
    if (typeof FS.mkdirTree === 'function') FS.mkdirTree('/game');
    const rangeOk = typeof XMLHttpRequest === 'function' && typeof FS.createFile === 'function';
    if (!rangeOk) throw new Error('This browser/runtime cannot mount the required owner files.');

    const index = await fetch(publicUrl('/owner-index'), { cache: 'no-store', credentials: 'same-origin' }).then((response) => {
      if (!response.ok) throw new Error(`Owner index failed with HTTP ${response.status}.`);
      return response.json();
    });
    if (!index || typeof index !== 'object' || !Array.isArray(index.files)) {
      throw new Error('Owner index has an invalid schema.');
    }
    if (index.schema !== 1 || !KNOWN_OWNER_RECIPES.includes(index.recipe)) {
      throw new Error('Owner index is not a pinned source-wasm recipe.');
    }
    if (index.recipe !== manifest.version || (index.variant && index.variant !== variant)) {
      throw new Error('Owner data recipe or variant does not match this game.');
    }
    if (index.revision !== undefined && !/^[a-f0-9]{64}$/.test(index.revision)) {
      throw new Error('Invalid owner data revision.');
    }
    ownerRevision = index.revision || '';
    await globalThis.WasmGameInstall?.openOwnerPack();
    const files = index.files;
    const policyFiles = await loadPolicyFiles(context, index);
    const preloaded = await preloadOwnerFiles(files, manifest.startupFiles, onProgress, policyFiles);
    const total = files.length;
    const exactPaths = new Set(files.map(row => String(Array.isArray(row) ? row[0] : (row.path || '')).replace(/^\/+/, '')));
    const mountedPaths = new Set();
    for (let i = 0; i < files.length; i += 1) {
      const row = files[i];
      const relative = String(Array.isArray(row) ? row[0] : (row.path || '')).replace(/^\/+/, '');
      if (!relative || blockedOwnerRel(relative)) continue;
      const folded = relative.toLowerCase();
      // Saves belong to this browser session. Never import another install's
      // saves through the writable-directory symlink.
      if (folded.startsWith(`${variant}/save/`)) continue;
      const writableConfig = folded.startsWith(`${variant}/cfg/`);
      const size = Number(Array.isArray(row) ? row[1] : row.size);
      if (!Number.isSafeInteger(size) || size < 0) throw new Error(`Owner index has an invalid size for ${relative}.`);
      if (onProgress && (i % 256 === 0 || i + 1 === total)) {
        onProgress({ index: i, total, key: relative, url: ownerPathUrl(relative) });
      }
      // Localization tables are UTF-16 text files read synchronously by the
      // native VGUI loader during menu construction. Keep these small tables
      // in the eager set so the browser filesystem presents the same complete
      // file to AddFile that native code expects (rather than a lazy/ranged
      // placeholder during the first menu frame).
      const eager = writableConfig || /gameinfo\.txt$|steam\.inf$|\.ttf$|\/resource\/(?:gameui|valve|hl2|portal|episodic|ep2|lostcoast|platform|vgui)_[^/]+\.txt$/i.test(relative);
      let eagerBytes = preloaded.get(relative) || null;
      const paths = folded !== relative && !exactPaths.has(folded)
        ? [relative, folded]
        : [relative];
      for (const mountedRelative of paths) {
        if (mountedPaths.has(mountedRelative)) continue;
        mountedPaths.add(mountedRelative);
        const dest = `/game/${mountedRelative}`;
        const url = ownerPathUrl(relative);
        ensureParent(FS, dest);
        // Restored cfg wins, including intentionally empty files. New defaults
        // must be ordinary writable MEMFS/IDBFS bytes, never lazy owner nodes:
        // IDBFS serializes node.contents directly.
        if (writableConfig && FS.analyzePath(dest).exists) continue;
        if (eager) {
          if (!eagerBytes) {
            const response = await fetch(url, { cache: 'no-store', credentials: 'same-origin' });
            if (!response.ok) throw new Error(`Downloading ${relative} failed with HTTP ${response.status}.`);
            eagerBytes = checkedOwnerBytes(new Uint8Array(await response.arrayBuffer()), size, url);
          }
          if (writableConfig) FS.writeFile(dest, eagerBytes);
          else writeOwnerBytes(FS, dest, eagerBytes);
          continue;
        }
        if (size >= LAZY_MIN_BYTES) mountRangeLazyFile(module, dest, url, size);
        else mountLazyWholeFile(module, dest, url, size, eagerBytes);
      }
    }
    return { root: '/game', mode: 'http-index', files: total };
  }

  function threadedSideRuntime(module) {
    return module && module.sourceWasmRuntime === 'pthread-side-module-v1';
  }

  function watchWorkerFailures(module, onFailure) {
    const pool = threadedSideRuntime(module) && module.PThread;
    if (!pool) return () => {};
    let active = true;
    const workers = new Map(), methods = [];
    function observe(worker) {
      if (!active || !worker || workers.has(worker) || typeof worker.addEventListener !== 'function') return;
      const listener = event => {
        if (active) onFailure(`Source worker failed: ${event.message || event.error?.message || 'Uncaught worker error'}`);
      };
      worker.addEventListener('error', listener);
      workers.set(worker, listener);
    }
    function observePool() {
      for (const worker of [...(pool.unusedWorkers || []), ...(pool.runningWorkers || []), ...Object.values(pool.pthreads || {})]) observe(worker);
    }
    // Keep SDK message/error handlers intact. The prepared pool and workers
    // allocated later need the same independent browser ErrorEvent listener.
    for (const name of ['allocateUnusedWorker', 'loadWasmModuleToWorker']) {
      const original = pool[name];
      if (typeof original !== 'function') continue;
      const wrapper = function (...args) {
        if (name === 'loadWasmModuleToWorker') observe(args[0]);
        const result = original.apply(this, args);
        observePool();
        return result;
      };
      pool[name] = wrapper;
      methods.push({ name, original, wrapper });
    }
    observePool();
    return () => {
      active = false;
      for (const [worker, listener] of workers) worker.removeEventListener('error', listener);
      workers.clear();
      for (const { name, original, wrapper } of methods) if (pool[name] === wrapper) pool[name] = original;
    };
  }

  function sharedLockHeap(module) {
    const heap = module.HEAP32;
    if (!heap || Object.prototype.toString.call(heap) !== '[object Int32Array]'
      || Object.prototype.toString.call(heap.buffer) !== '[object SharedArrayBuffer]'
      || typeof Atomics === 'undefined' || typeof Atomics.store !== 'function' || typeof Atomics.notify !== 'function') {
      throw new Error('Threaded Source runtime requires a shared Int32 heap and atomic notifications.');
    }
    return heap;
  }

  // SDL owns a module-local AudioContext, which the shell's global SDL
  // lookup cannot see. Never probe optional Emscripten abort getters.
  function outputContext(module) {
    return Object.getOwnPropertyDescriptor(module, 'SDL2')?.value?.audioContext;
  }

  function watchConfigWrites(FS, context) {
    const persistence = context.persistence;
    if (!persistence?.markDirty) return () => {};
    const roots = [persistence.root, '/game/' + context.variant].map(root => root + '/cfg/');
    const isConfig = path => typeof path === 'string' && roots.some(root => path.startsWith(root));
    const restore = [];
    // This SDK has no FS.trackingDelegate. Its main-thread filesystem handles
    // the game's proxied syscalls. Hook it only after hydration and seeding.
    for (const name of ['close', 'rename', 'unlink']) {
      const original = FS[name];
      if (typeof original !== 'function') continue;
      const wrapped = function (...args) {
        const first = args[0];
        const changed = name === 'close' ? !!(first?.flags & 3) && isConfig(first.path)
          : isConfig(first) || isConfig(args[1]);
        const result = original.apply(this, args);
        if (changed) persistence.markDirty();
        return result;
      };
      FS[name] = wrapped;
      restore.push(() => { if (FS[name] === wrapped) FS[name] = original; });
    }
    return () => restore.forEach(fn => fn());
  }

  function createPresentationQuality(module, context, bridge) {
    // These non-archived options are checked at draw time in viewrender.cpp
    // and c_baseentity.cpp. Keep texture residency, model LOD, the selected
    // launcher profile and all simulation settings independent of adaptation.
    const profiles = ['full', 'reflections-off', 'reduced-effects'];
    const commands = [
      'r_WaterDrawReflection 1\nr_drawmodeldecals 1',
      'r_WaterDrawReflection 0\nr_drawmodeldecals 1',
      'r_WaterDrawReflection 0\nr_drawmodeldecals 0'
    ];
    const data = global.document?.documentElement?.dataset;
    let controller = null, clock = null, desired = 0, sent = 0, enabled = false;
    function flush() {
      if (!bridge.active || !controller || desired === sent ||
          (bridge.state !== 'gameplay' && (desired !== 0 || !['menu', 'paused'].includes(bridge.state)))) return;
      if (!bridge.enqueue(1, commands[desired])) return;
      sent = desired;
      if (data) data.sourceDynamicDetail = profiles[sent];
      context.log('[source-wasm] Dynamic effects: ' + profiles[sent]);
    }
    function configure() {
      if (!controller) return;
      const next = lastPreferences?.dynamicQuality === true;
      controller.setTargetFps(requestedFps(lastPreferences) || 60);
      if (next !== enabled) {
        enabled = next;
        controller.setEnabled(enabled);
        controller.setProfile(0);
      }
    }
    function stateChanged() {
      if (!controller) return;
      controller.stop();
      if (data) delete data.sourceNativeFps;
      if (bridge.state === 'gameplay' && bridge.active) controller.start();
      else controller.setProfile(0);
    }
    module.sourceWasmFrameClock = buffer => {
      if (!bridge.active || clock || typeof context.framework.createQualityController !== 'function' ||
          Object.prototype.toString.call(buffer) !== '[object SharedArrayBuffer]' || buffer.byteLength !== 4) return false;
      clock = new Int32Array(buffer);
      controller = context.framework.createQualityController({
        profiles, enabled: false, sampleCount: 120, cooldown: 10000,
        getFrameCount: () => bridge.active && bridge.state === 'gameplay' ? Atomics.load(clock, 0) >>> 0 : null,
        onSample({ fps }) {
          if (data && bridge.active && bridge.state === 'gameplay') data.sourceNativeFps = fps.toFixed(1);
        },
        apply(profile) {
          const index = profiles.indexOf(profile);
          if (!bridge.active || index < 0 || index && (!enabled || bridge.state !== 'gameplay')) return;
          desired = index;
          flush();
        }
      });
      if (data) data.sourceDynamicDetail = profiles[0];
      configure();
      stateChanged();
      return true;
    };
    return {
      configure, stateChanged, flush,
      swaps: () => clock ? Atomics.load(clock, 0) >>> 0 : null,
      destroy() {
        controller?.stop();
        controller = clock = null;
        if (data) { delete data.sourceNativeFps; delete data.sourceDynamicDetail; }
      }
    };
  }

  // During single-player loads the engine paints individual progress changes
  // instead of a continuous animation. A long pause between completed SDL
  // swaps can merit help, but cannot prove a crash. Only the user can stop it.
  function createRestoreWatch(context, bridge, failRuntime) {
    const doc = global.document, data = doc?.documentElement?.dataset;
    const now = () => global.performance?.now?.() ?? Date.now();
    let accepted = null, watch = null;
    function clearPrompt(run) {
      run.panel?.remove();
      run.panel = null;
    }
    function reset() {
      if (!watch) return;
      watch.idle = 0;
      watch.last = null;
      clearPrompt(watch);
    }
    function end() {
      accepted = null;
      if (!watch) return;
      clearTimeout(watch.timer);
      doc.removeEventListener?.('visibilitychange', reset);
      global.removeEventListener?.('blur', reset);
      clearPrompt(watch);
      watch = null;
      if (data) {
        delete data.sourceRestoreState;
        delete data.sourceRestoreIdleMs;
        delete data.sourceRestoreSwaps;
      }
    }
    function observed(run) {
      if (watch !== run || !bridge.active || bridge.state !== 'loading') return false;
      const time = now(), count = bridge.quality.swaps();
      const visible = !run.runtime.hidden && !doc.hidden && doc.visibilityState !== 'hidden' && doc.hasFocus?.() !== false;
      const gap = time - run.last;
      // Sleep, debugger pauses, hidden tabs and long UI tasks are not worker evidence.
      if (!visible || count === null || count !== run.count || run.last === null ||
          gap < 0 || gap > 5000) reset();
      else run.idle += gap;
      run.last = visible ? time : null;
      run.count = count;
      const delayed = run.idle >= 60000;
      if (data) {
        data.sourceRestoreState = delayed ? 'delayed' : count === null ? 'no-clock' : visible ? 'loading' : 'background';
        data.sourceRestoreIdleMs = String(Math.floor(run.idle));
        data.sourceRestoreSwaps = count === null ? '' : String(count);
      }
      return delayed;
    }
    function canStop() {
      if (!bridge.saves.canStop()) return false;
      const manager = context.persistence;
      if (!manager) return true;
      const status = manager.status?.();
      return typeof manager.discard === 'function' && status?.attached > 0 &&
        status.mounts?.length === status.attached &&
        status.mounts.every(mount => mount.initialized && mount.supported && !mount.dirty && !mount.lastError);
    }
    function show(run) {
      if (!run.panel) {
        context.log('[source-wasm] Restore still loading after 60 visible seconds without a completed frame. SDL swaps: ' + run.count);
        const panel = doc.createElement('div');
        panel.id = 'source-restore-help';
        panel.setAttribute('role', 'region');
        panel.setAttribute('aria-label', 'Loading saved game');
        Object.assign(panel.style, { position: 'fixed', top: '16px', left: '50%', transform: 'translateX(-50%)',
          zIndex: '21', background: 'rgba(0,0,0,.92)', color: '#fff', padding: '12px 16px', borderRadius: '6px',
          width: 'min(420px, 82vw)', font: '15px/1.4 sans-serif', textAlign: 'center', cursor: 'default' });
        const label = doc.createElement('div');
        label.setAttribute('role', 'status');
        const wait = doc.createElement('button'), stop = doc.createElement('button');
        for (const button of [wait, stop]) {
          button.type = 'button';
          Object.assign(button.style, { margin: '10px 4px 0', padding: '6px 10px', cursor: 'pointer' });
        }
        wait.textContent = 'Keep waiting';
        stop.textContent = 'Stop loading';
        wait.addEventListener('click', event => {
          if (event.isTrusted && watch === run && run.panel === panel) reset();
        });
        stop.addEventListener('click', event => {
          // A queued click can outlive both the warning and the restore.
          // Re-read the atomic counter immediately before the deliberate stop.
          if (!event.isTrusted || watch !== run || run.panel !== panel || panel.isConnected === false || stop.disabled ||
              doc.pointerLockElement || !canStop() || !observed(run)) return;
          stop.disabled = true;
          failRuntime(RESTORE_STOPPED_MESSAGE);
        });
        panel.append(label,wait,stop);
        run.runtime.appendChild(panel);
        Object.assign(run,{panel,label,stop});
      }
      const locked = !!doc.pointerLockElement, safe = canStop();
      const help = locked ? 'Press Esc to release the mouse.' :
        !safe ? 'Stopping is unavailable until storage confirms your saves.' :
          'Stopping ends this session. Unsaved progress may be lost.';
      const text = 'Loading your save is taking longer than usual. ' + help;
      if (run.label.textContent !== text) run.label.textContent = text;
      run.stop.disabled = locked || !safe;
    }
    function stateChanged(previous) {
      const stamp = accepted;
      end();
      if (bridge.state !== 'loading' || !['menu','paused'].includes(previous) || stamp === null ||
          Date.now() < stamp || Date.now() - stamp > 5000) return;
      const runtime = doc?.getElementById?.('runtime');
      if (!runtime?.appendChild || !doc.createElement) return;
      const run = watch = {runtime, last:null, idle:0, count:null};
      doc.addEventListener?.('visibilitychange', reset);
      global.addEventListener?.('blur', reset);
      function poll() {
        if (watch !== run) return;
        if (observed(run)) show(run);
        run.timer = setTimeout(poll, 1000);
      }
      poll();
    }
    return {
      accepted(stamp) {
        if (bridge.active && ['menu','paused'].includes(bridge.state) && Number.isSafeInteger(stamp)) accepted = stamp;
      },
      stateChanged, destroy: end
    };
  }

  function createMenuCapture(module, context, bridge) {
    // The game pthread publishes only the enabled VGUI control under its
    // cursor. No screen layouts or guessed action coordinates live here.
    let target = null, generation = null, down = null, lastClick = null;
    let launch = false, deadline = 0, captured = false;
    let restoreKey = null;
    const menu = () => bridge.state === 'menu' || bridge.state === 'paused';
    const fresh = stamp => Date.now() >= stamp && Date.now() - stamp <= 500;
    const contains = (rect, point) => rect && point.inside && point.x >= rect.left && point.x < rect.right &&
      point.y >= rect.top && point.y < rect.bottom;
    function clearDeadline() {
      if (deadline) clearTimeout(deadline);
      deadline = 0;
    }
    function cancel() {
      clearDeadline();
      target = down = lastClick = restoreKey = null;
      if (!launch) return;
      launch = false;
      if (bridge.active && bridge.state !== 'gameplay') {
        bridge.captureIntent = captureIntent = false;
        // The framework owns both release and cancellation of late requests.
        context.setEngineState(bridge.state);
      }
    }
    function cancelPointer(event) {
      if (down && down.id === event.pointerId) down = null;
      if (event.type === 'pointercancel' && lastClick?.event.pointerId === event.pointerId) lastClick = null;
    }
    // RC10 remembers a trusted key for one state transition. A generic
    // menu-to-loading transition alone could be unrelated to a restore.
    // Arm intent only after GameUI accepts an actual selected save.
    function gameFocused(target) {
      const doc = global.document;
      const runtime = doc?.getElementById?.('runtime');
      const canvas = doc?.querySelector?.('#canvas');
      if (!canvas || canvas.hidden || runtime?.hidden || doc.hidden || doc.hasFocus?.() === false ||
          doc.pointerLockElement || global.navigator?.userActivation?.isActive === false) return false;
      const surface = node => !!node && !node.isContentEditable &&
        [canvas, runtime, doc.body, doc.documentElement].includes(node);
      return surface(target) && (!doc.activeElement || surface(doc.activeElement));
    }
    function clearRestoreKey() { restoreKey = null; }
    function newPointer() { lastClick = null; clearRestoreKey(); }
    function key(event) {
      if (event.key === 'Escape') return cancel();
      if (!event.isTrusted || event.repeat) return;
      lastClick = null;
      clearRestoreKey();
      if (!bridge.active || !menu() || launch || down || captured || event.key !== 'Enter' ||
          event.isComposing || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
          !gameFocused(event.target)) return;
      restoreKey = { target: event.target, stamp: Date.now(), accepted: false };
    }
    function acceptRestore(stamp) {
      if (!bridge.active || !menu() || launch || !restoreKey || restoreKey.accepted ||
          !Number.isSafeInteger(stamp) || stamp < restoreKey.stamp || !fresh(stamp) ||
          !fresh(restoreKey.stamp) || !gameFocused(restoreKey.target)) return false;
      restoreKey.accepted = true;
      return true;
    }
    function visibility() {
      if (global.document?.hidden) cancel();
    }
    // SDL converts absolute mouse positions to xrel/yrel even while the
    // pointer is free. Source then consumes those deltas as camera input.
    // The shell takes capture on pointerdown. Its compatibility mousedown
    // must not trigger the player's primary action. Always allow releases
    // through so buttons held during a lock change cannot get stuck.
    let lockStamp = -1;
    function notePointerLock(event) {
      const doc = global.document;
      const canvas = doc?.querySelector?.('#canvas');
      lockStamp = canvas && doc.pointerLockElement === canvas ? event.timeStamp : -1;
    }
    function filterGameMouse(event) {
      if (!bridge.active) return;
      const doc = global.document;
      const canvas = doc?.querySelector?.('#canvas');
      if (!canvas || event.target !== canvas) return;
      if (doc.pointerLockElement !== canvas) {
        if (bridge.state === 'gameplay') event.stopPropagation();
        return;
      }
      // Chrome can deliver an old recenter event after pointerlockchange.
      // Compare DOM event timestamps rather than dropping the first real
      // movement or imposing a delay on every capture.
      if (event.type === 'mousemove' && event.timeStamp < lockStamp) event.stopPropagation();
    }
    const listeners = [['pointercancel', cancelPointer], ['lostpointercapture', cancelPointer],
      ['pointerdown', newPointer], ['blur', cancel], ['keydown', key], ['visibilitychange', visibility]];
    if (SOURCE_VARIANTS.has(context.variant)) {
      listeners.push(['pointerlockchange', notePointerLock]);
      for (const type of ['mousemove', 'mouseenter', 'mouseleave', 'mousedown']) listeners.push([type, filterGameMouse]);
    }
    for (const [type, handler] of listeners) global.addEventListener?.(type, handler, true);
    module.sourceWasmMenuTarget = (serial, action, left, top, right, bottom, stamp) => {
      // Newer GameUI sends a tagged record on the same ordered menu channel.
      if (serial?.kind === 'loadAccepted') {
        bridge.restoreWatch.accepted(serial.stamp);
        return acceptRestore(serial.stamp);
      }
      if (!bridge.active || !menu() || !Number.isInteger(serial) || serial < 0 || serial > 0xffffffff ||
          (generation !== null && ((serial - generation) >>> 0) >= 0x80000000)) return false;
      generation = serial;
      target = null;
      if (!action) return action === 0;
      if (![1, 2, 3].includes(action) || ![left, top, right, bottom, stamp].every(Number.isSafeInteger) ||
          left < 0 || top < 0 || left >= right || top >= bottom ||
          right > displaySize.width || bottom > displaySize.height || !fresh(stamp)) return false;
      target = { serial, action, left, top, right, bottom, stamp };
      return true;
    };
    function button(detail, event) {
      clearRestoreKey();
      if (!bridge.active || !event?.isTrusted || event.isPrimary === false || detail.button !== 0 ||
          !detail.inside || global.document?.hidden || global.document?.hasFocus?.() === false) {
        down = null;
        return;
      }
      if (detail.pressed) {
        lastClick = null;
        down = menu() && !launch ? { id: event.pointerId, x: detail.x, y: detail.y, inside: true,
          target: contains(target, detail) && fresh(target.stamp) ? target : null } : null;
        return;
      }
      const press = down;
      down = null;
      if (!press || press.id !== event.pointerId || (!menu() && bridge.state !== 'loading')) return;
      // Resume may finish just after both DOM events. Only an authoritative
      // gameplay transition can consume this short-lived fallback.
      lastClick = { event, stamp: Date.now() };
      const rect = menu() ? target : press.target;
      if (!contains(rect, press) || !contains(rect, detail) || !fresh(rect.stamp) ||
          (press.target && (press.target.serial !== rect.serial || press.target.action !== rect.action))) return;
      lastClick = null;
      launch = bridge.captureIntent = captureIntent = true;
      if (menu()) {
        // A disabled or rejected command must not pin the mouse in VGUI.
        deadline = setTimeout(cancel, 1500);
      }
    }
    function stateChanged(nativeIntent, previous) {
      let options;
      // Quickload and level transitions go straight from play to loading.
      // Retain only the lock the game already owns. Dropping it here also sends
      // the restored cursor position to SDL as a large camera movement.
      if (SOURCE_VARIANTS.has(context.variant) && previous === 'gameplay' && bridge.state === 'loading' && captured) {
        const doc = global.document;
        const canvas = doc?.querySelector?.('#canvas');
        if (canvas && doc.pointerLockElement === canvas && !doc.hidden && doc.hasFocus?.() !== false) {
          launch = true;
        }
      }
      // No capture in VGUI, even if the command is refused. RC10 consumes
      // its own trusted Enter on the loading edge only if intent rises here.
      if (bridge.state === 'loading' && restoreKey?.accepted && fresh(restoreKey.stamp) &&
          gameFocused(restoreKey.target)) launch = true;
      clearRestoreKey();
      // Save Game hides VGUI before the engine unpauses. Carry only a
      // recent paired release across this one intermediate native state.
      // Cancel and overwrite dialogs stay in VGUI and never request capture.
      if (lastClick?.afterPause && (previous !== 'paused' || bridge.state !== 'gameplay' ||
          !nativeIntent || !gameFocused(lastClick.event.target))) lastClick = null;
      if (bridge.state === 'gameplay' && lastClick && fresh(lastClick.stamp) &&
          !global.document?.hidden && global.document?.hasFocus?.() !== false) {
        options = { capture: true, event: lastClick.event };
      }
      clearDeadline();
      target = null;
      if (bridge.state !== 'loading') {
        launch = false;
        down = null;
        if (previous === 'menu' && bridge.state === 'paused' && lastClick &&
            fresh(lastClick.stamp) && gameFocused(lastClick.event.target)) lastClick.afterPause = true;
        else lastClick = null;
      }
      bridge.captureIntent = nativeIntent || launch;
      return options;
    }
    return {
      button, stateChanged,
      captured(value) {
        if (captured && !value && launch) cancel();
        captured = value;
      },
      destroy() {
        cancel();
        for (const [type, handler] of listeners) global.removeEventListener?.(type, handler, true);
      }
    };
  }

  function installWorkerBridge(module, context, failRuntime) {
    if (!threadedSideRuntime(module)) return;
    const bytes = 32 + 16 * 512;
    const pending = new Map();
    let base = null, observedSequence = null, saves = null;
    const bridge = {
      active: true, state: 'loading', captureIntent: false,
      enqueue(type, text) {
        if (!bridge.active || base === null || ![1, 2].includes(type)) return false;
        const payload = new TextEncoder().encode(String(text));
        if (!payload.length || payload.length >= 504 || payload.includes(0)) return false;
        const heap = mailboxHeap();
        if (!heap) return false;
        const write = Atomics.load(heap, base + 4) >>> 0;
        const read = Atomics.load(heap, base + 5) >>> 0;
        if (((write - read) >>> 0) >= 16) return false;
        const slot = base + 8 + (write % 16) * 128;
        const output = new Uint8Array(heap.buffer, heap.byteOffset);
        output.set(payload, (slot + 2) * 4);
        heap[slot] = type;
        heap[slot + 1] = payload.length;
        const next = (write + 1) >>> 0;
        pending.set(next, type);
        // Publish only after the complete payload and header are visible.
        Atomics.store(heap, base + 4, next | 0);
        return true;
      },
      pause() {
        if (!bridge.active || base === null) return false;
        const heap = mailboxHeap();
        if (!heap) return false;
        Atomics.store(heap, base + 6, 1);
        return true;
      },
      destroy() {
        if (!bridge.active) return;
        bridge.active = false; pending.clear(); base = null;
        global.removeEventListener?.('wasm-game-framework-user-gesture', resumeAudio);
        bridge.restoreWatch.destroy();
        bridge.menuCapture.destroy();
        bridge.quality.destroy();
        bridge.display?.destroy();
        stopConfigWatch();
        saves?.destroy();
      }
    };
    bridge.menuCapture = createMenuCapture(module, context, bridge);
    bridge.quality = createPresentationQuality(module, context, bridge);
    bridge.display = createWindowResize(module, context, bridge);
    bridge.restoreWatch = createRestoreWatch(context, bridge, failRuntime);
    const stopConfigWatch = watchConfigWrites(module.FS, context);
    function resumeAudio() {
      if (!bridge.active) return;
      const audio = outputContext(module);
      if (!['suspended', 'interrupted'].includes(audio?.state)) return;
      const report = error => {
        if (bridge.active) context.log('[source-wasm] Audio resume failed: ' + String(error?.message || error));
      };
      try { Promise.resolve(audio.resume()).catch(report); } catch (error) { report(error); }
    }
    global.addEventListener?.('wasm-game-framework-user-gesture', resumeAudio);
    module.sourceWasmGraphicsLost = () => {
      if (!bridge.active) return;
      // The retained side modules cannot reconstruct their WebGL objects
      // under a replacement context. Stop this session and use the shell's
      // explicit Reload game action to start a new renderer and worker pool.
      // A damaged worker heap must not prevent the shell from releasing
      // capture and offering a fresh renderer.
      try { bridge.pause(); } catch (_) {}
      bridge.state = engineState = 'paused';
      bridge.captureIntent = captureIntent = false;
      context.setEngineState('paused');
      failRuntime(GRAPHICS_LOSS_MESSAGE);
    };
    function mailboxHeap() {
      const heap = sharedLockHeap(module);
      if (base === null || base + bytes / 4 > heap.length) return null;
      return heap;
    }
    workerBridges.set(module, bridge);
    saves = createNativeSavePersistence(module, context, bridge);
    bridge.saves = saves;
    module.sourceWasmBridgeReady = (address, size, version) => {
      if (!bridge.active) return false;
      const heap = sharedLockHeap(module);
      if (base !== null || version !== 1 || size !== bytes || !Number.isSafeInteger(address)
          || address < HEAP_GUARD_BYTES || address % 4 || address + bytes > heap.byteLength) {
        context.log('[source-wasm] Invalid native command mailbox registration.');
        return false;
      }
      const offset = address / 4;
      if ((Atomics.load(heap, offset) >>> 0) !== 0x53574231 || Atomics.load(heap, offset + 1) !== 1
          || Atomics.load(heap, offset + 2) !== 16 || Atomics.load(heap, offset + 3) !== 512
          || Atomics.load(heap, offset + 4) !== Atomics.load(heap, offset + 5)) {
        context.log('[source-wasm] Unsupported native command mailbox layout.');
        return false;
      }
      base = offset;
      applyReadyPreferences(module, bridge.state);
      return true;
    };
    module.sourceWasmState = (sequence, state, intent) => {
      if (!bridge.active || base === null || !Number.isInteger(sequence) || sequence < 0 || sequence > 0xffffffff
          || ![1, 2, 3, 4, 6].includes(state) || ![0, 1].includes(intent) || (intent && state !== 3)) return false;
      if (observedSequence !== null) {
        const delta = (sequence - observedSequence) >>> 0;
        if (!delta || delta >= 0x80000000) return false;
      }
      observedSequence = sequence;
      // Fatal reports must not send SDL key releases into a failed worker.
      // failRuntime clears controller state and closes the whole pool.
      if (state === 6) {
        failRuntime('The Source engine stopped unexpectedly.');
        return true;
      }
      const previous = bridge.state;
      if (controllerMode && previous !== STATE_CODES[state]) releaseController();
      bridge.state = STATE_CODES[state];
      if (previous !== bridge.state) {
        bridge.quality.stateChanged();
        bridge.display?.stateChanged();
        bridge.restoreWatch.stateChanged(previous);
      }
      const captureOptions = bridge.menuCapture.stateChanged(intent === 1, previous);
      engineState = bridge.state;
      captureIntent = bridge.captureIntent;
      applyReadyPreferences(module, bridge.state);
      context.setEngineState(bridge.state, captureOptions);
      return true;
    };
    module.sourceWasmCommandResult = (sequence, accepted) => {
      if (!bridge.active || !Number.isInteger(sequence) || !pending.has(sequence) || ![0, 1].includes(accepted)) return false;
      pending.delete(sequence);
      bridge.display?.stateChanged();
      if (!accepted) context.log(`[source-wasm] Native command ${sequence} was rejected.`);
      // A full ring may have deferred newer preference values. Retry only
      // when an acknowledgement frees capacity, never spin on the UI thread.
      applyReadyPreferences(module, bridge.state);
      return true;
    };
  }

  function createNativeSavePersistence(module, context, bridge) {
    const records = new Map();
    let active = true, latest = null, committed = null, inFlight = false, deadlineTimer = 0;
    let state = 'idle', lastError = '', panel = null, label = null, retryButton = null;
    let saveConfirmation = null;
    const timeoutMs = 60000;
    const newer = (a, b) => b === null || ((a - b) >>> 0) > 0 && ((a - b) >>> 0) < 0x80000000;
    const ready = record => record?.filename && record.core && (!record.thumbnail || record.image);
    const canRetry = () => active && state === 'error' && !inFlight && (latest === null || !!ready(records.get(latest)));
    function status() { return Object.freeze({ state, generation: latest, committedGeneration: committed, error: lastError, canRetry: canRetry() }); }
    function render() {
      if (typeof document === 'undefined') return;
      const data = document.documentElement?.dataset;
      if (data) {
        data.sourceSaveState = state;
        data.sourceSaveGeneration = latest === null ? '' : String(latest);
        data.sourceSaveCommitted = committed === null ? '' : String(committed);
        data.sourceSaveError = lastError;
        data.sourceSaveCanRetry = String(canRetry());
      }
      if (!panel && state !== 'idle' && typeof document.createElement === 'function') {
        const runtime = document.getElementById?.('runtime');
        if (runtime) {
          panel = document.createElement('div');
          panel.id = 'source-save-status';
          panel.setAttribute('role', 'status'); panel.setAttribute('aria-live', 'polite');
          Object.assign(panel.style, { position: 'fixed', right: '16px', bottom: '16px', zIndex: '20',
            color: '#fff', background: 'rgba(0,0,0,.85)', padding: '8px 12px', borderRadius: '4px', font: '14px sans-serif' });
          label = document.createElement('span');
          retryButton = document.createElement('button'); retryButton.type = 'button'; retryButton.textContent = 'Retry';
          retryButton.style.marginLeft = '12px'; retryButton.addEventListener('click', retry);
          panel.append(label, retryButton); runtime.appendChild(panel);
        }
      }
      if (panel) {
        // Only the notification expires. Keep the committed generation for
        // persistenceStatus(), and never dismiss a later save or retry.
        saveConfirmation?.cancel();
        saveConfirmation = null;
        label.textContent = state === 'saving' ? 'Saving…' : state === 'saved' ? 'Saved on this device' :
          state !== 'error' ? '' : !active ? 'Save failed' :
          inFlight ? 'Still waiting for device storage. Keep this tab open.' :
          latest === null ? 'Settings could not be saved' :
          !canRetry() ? 'The game has not finished saving. Try a new save in the game.' : 'Save failed';
        retryButton.hidden = !canRetry();
        panel.hidden = state === 'idle' || (!active && state === 'saved');
        panel.style.pointerEvents = canRetry() ? 'auto' : 'none';
        if (state === 'saved' && active && typeof panel.animate === 'function') {
          const reduced = global.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
          const fade = panel.animate([{ opacity: 1 }, { opacity: 0 }], { delay: 2200, duration: reduced ? 0 : 200 });
          saveConfirmation = fade;
          fade.onfinish = () => {
            if (saveConfirmation !== fade) return;
            panel.hidden = true;
            saveConfirmation = null;
          };
        }
      }
    }
    function clearDeadline() {
      if (deadlineTimer && typeof clearTimeout === 'function') clearTimeout(deadlineTimer);
      deadlineTimer = 0;
    }
    function fail(error) {
      if (!active) return;
      clearDeadline(); state = 'error'; lastError = String(error?.message || error);
      context.log(`[source-wasm] Save persistence failed: ${lastError}`);
      render();
    }
    function armDeadline() {
      clearDeadline();
      const generation = latest;
      deadlineTimer = setTimeout(() => {
        deadlineTimer = 0;
        if (active && latest === generation && state === 'saving') fail(new Error('Save completion timed out.'));
      }, timeoutMs);
    }
    function validateNativeFile(record) {
      const filename = `/game/${context.variant}/${record.filename}`;
      const stat = module.FS.stat(filename);
      if ((stat.mode & 0o170000) !== 0o100000 || stat.size < 1) throw new Error('Native save file is missing or empty.');
      if (record.thumbnail) {
        const image = module.FS.stat(filename.replace(/\.sav$/i, '.tga'));
        if ((image.mode & 0o170000) !== 0o100000 || image.size < 1) throw new Error('Native save thumbnail is missing or empty.');
      }
    }
    function flush(force = false) {
      if (!active || inFlight || latest === committed && !force) return;
      const generation = latest, record = records.get(generation);
      if (generation !== null && !ready(record)) return;
      try {
        if (generation !== null) validateNativeFile(record);
        if (typeof context.persistence?.save !== 'function') throw new Error('Browser save storage is unavailable.');
      } catch (error) { fail(error); return; }
      inFlight = true; state = 'saving'; lastError = ''; armDeadline(); render();
      Promise.resolve().then(() => context.persistence.save()).then(results => {
        if (!active) return;
        if (results !== true && (!Array.isArray(results) || !results.length || results.some(value => value !== true))) {
          throw new Error('Browser save storage did not confirm the write.');
        }
        committed = generation;
        if (latest === generation) {
          clearDeadline(); state = generation === null ? 'idle' : 'saved'; lastError = ''; render();
        }
      }).catch(error => {
        if (active && latest === generation) fail(error);
      }).finally(() => {
        inFlight = false;
        if (active && latest !== generation) flush();
        else if (active && state === 'error') render();
      });
    }
    function retry() {
      if (!canRetry()) return false;
      flush(true);
      return true;
    }
    module.sourceWasmSaveEvent = (generation, phase, thumbnail, filename) => {
      if (!active || !bridge.active || !Number.isInteger(generation) || generation <= 0 || generation > 0xffffffff
          || ![0, 1, 2].includes(phase)) return false;
      if (latest !== null && !newer(generation, latest) && generation !== latest && !records.has(generation)) return false;
      if (phase === 0 && (![0, 1].includes(thumbnail) || typeof filename !== 'string' || filename.length > 512
          || !/^save\/[^\\\x00-\x1f]+\.sav$/i.test(filename)
          || filename.split('/').some(part => !part || part === '.' || part === '..'))) return false;
      const record = records.get(generation) || {};
      if (phase === 0) {
        if (record.filename) return false;
        record.filename = filename; record.thumbnail = thumbnail === 1;
        if (newer(generation, latest)) {
          latest = generation; state = 'saving'; lastError = ''; armDeadline(); render();
        }
      } else if (phase === 1) record.core = true;
      else record.image = true;
      records.set(generation, record);
      while (records.size > 32) records.delete(records.keys().next().value);
      flush();
      return true;
    };
    // A startup retry creates a new controller. Remove the failed runtime's
    // status element and clear its diagnostic snapshot before accepting saves.
    if (typeof document !== 'undefined') document.getElementById?.('source-save-status')?.remove();
    render();
    return {
      status, retry,
      canStop() {
        // A screenshot or core completion from another pthread can precede
        // its begin notification, while the public save status still reads idle.
        return active && !inFlight && (state === 'idle' || state === 'saved') && latest === committed &&
          !Array.from(records.keys()).some(generation => newer(generation, committed));
      },
      externalError(error) { if (!inFlight) fail(error); },
      destroy() {
        if (!active) return;
        active = false; clearDeadline(); records.clear();
        if (state === 'saving') { state = 'error'; lastError = 'Runtime stopped before save confirmation.'; }
        render();
        retryButton?.removeEventListener('click', retry);
      }
    };
  }

  function installMountedMapHandler(module, context) {
    if (!threadedSideRuntime(module)) return;
    sharedLockHeap(module);
    // The worker requests this before FindMap normalizes the map name. All
    // owner files have already been mounted; acknowledge that work without
    // starting another network read while the native thread waits for us.
    module.downloadMap = (lockIndex, mapName) => {
      const heap = sharedLockHeap(module);
      if (!Number.isSafeInteger(lockIndex) || lockIndex < 0 || lockIndex >= heap.length) {
        context.log(`[source-wasm] Invalid map handoff lock index: ${String(lockIndex)}`);
        return false;
      }
      try {
        const match = /^(?:maps\/)?([a-z0-9_]+)(?:\.bsp)?$/i.exec(String(mapName || ''));
        if (!match) {
          context.log('[source-wasm] Invalid map name in native map handoff.');
          return false;
        }
        const filename = `/game/${context.variant}/maps/${match[1].toLowerCase()}.bsp`;
        const FS = module.FS;
        if (!FS.analyzePath(filename).exists || (FS.stat(filename).mode & 0o170000) !== 0o100000) {
          context.log(`[source-wasm] Requested map is not mounted: ${filename}`);
          return false;
        }
        return true;
      } catch (error) {
        context.log(`[source-wasm] Map lookup failed: ${String(error && error.message || error)}`);
        return false;
      } finally {
        // Missing/invalid maps must also release the waiter: native FindMap
        // will report the absent map using its normal error path.
        Atomics.store(heap, lockIndex, 0);
        Atomics.notify(heap, lockIndex);
      }
    };
  }

  function engineArgs(variant, persistRoot, module) {
    const fps = requestedFps(lastPreferences);
    const profile = graphicsProfile(lastPreferences);
    const args = [
      '-game', variant,
      '-insecure',
      '-multirun',
      '-windowed',
      '-noborder',
      '-w', String(displaySize.width),
      '-h', String(displaySize.height),
      '-novid',
      '-nojoy',
      '-noasync',
      '-nosound',
      '-nolog',
      '-NoQueuedPacketThread',
      '-basedir', '/game',
      '+sv_lan', '1',
      // Changing HDR on a live map can force an engine save and reload.
      // Request it only at launch. Source picks LDR on maps without HDR data.
      '+mat_hdr_level', profile === 'ultra' ? '2' : '0',
      '+mat_antialias', '0',
      '+mat_vsync', '0',
      '+fps_max', String(fps || 0),
      '+mem_max_heapsize', '1536',
      '+mem_min_heapsize', '256',
      '+fs_homepath', persistRoot || `/save/${variant}`
    ];
    // Use only reviewed numeric values as command-line tokens. The full
    // player name travels separately through the typed native cvar bridge.
    for (const [name, value] of Object.entries(PROFILE_CVARS[profile])) args.push('+' + name, value);
    if (typeof location !== 'undefined' && new URL(location.href).searchParams.get('autostart') === '1') {
      args.push('-source-wasm-autostart');
    }
    return threadedSideRuntime(module)
      ? args.filter(value => !['-nosound', '-noasync', '-NoQueuedPacketThread'].includes(value))
      : args;
  }

  function linkWritePaths(FS, persistRoot, variant) {
    if (!FS) return;
    const gameDir = `/game/${variant === 'hl2' ? 'hl2' : variant}`;
    if (typeof FS.mkdirTree === 'function') {
      FS.mkdirTree(persistRoot);
      FS.mkdirTree(`${persistRoot}/cfg`);
      FS.mkdirTree(`${persistRoot}/save`);
      FS.mkdirTree(gameDir);
    }
    if (typeof FS.symlink === 'function') {
      try { FS.symlink(`${persistRoot}/cfg`, `${gameDir}/cfg`); } catch (_) {}
      try { FS.symlink(`${persistRoot}/save`, `${gameDir}/save`); } catch (_) {}
    }
  }

  function requestDiagnosticMap(module, context) {
    if (typeof location === 'undefined' || typeof setTimeout !== 'function') return;
    const requestedMap = new URL(location.href).searchParams.get('source-wasm-map');
    if (!requestedMap || !/^[a-z0-9_]+$/i.test(requestedMap)) return;
    const readyFn = nativeFn(module, 'source_wasm_mod_ready');
    const startFn = nativeFn(module, 'source_wasm_start_map');
    if (!readyFn || !startFn || typeof module.ccall !== 'function') {
      context.log('[source-wasm] This build lacks safe map-start diagnostics. Start a game from the native menu.');
      return;
    }
    const startedAt = Date.now();
    const tryStart = () => {
      if (!started || nativeModule !== module) return;
      let ready;
      try { ready = readyFn() === 1; } catch (error) {
        context.log(`[source-wasm] Map readiness failed: ${String(error && error.message || error)}`);
        return;
      }
      if (!ready) {
        if (Date.now() - startedAt < 120000) setTimeout(tryStart, 100);
        else context.log('[source-wasm] Map request cancelled: game modules did not become ready.');
        return;
      }
      try { module.ccall('source_wasm_start_map', null, ['string'], [requestedMap]); }
      catch (error) { context.log(`[source-wasm] Map start failed: ${String(error && error.message || error)}`); }
    };
    setTimeout(tryStart, 100);
  }

  global.WasmGameAdapter = Object.freeze({
    async init(context) {
      publicUrl = context.framework.publicUrl;
      if (typeof publicUrl !== 'function') throw new Error('Framework public URL support is required.');
      const root = await fetch(publicUrl('/wasm-game-data.json'), { cache: 'no-store' }).then(response => {
        if (!response.ok) throw new Error(`Game-data policy failed with HTTP ${response.status}.`);
        return response.json();
      });
      manifest = root.variants[context.variant];
      if (!manifest) throw new Error(`No game-data policy exists for ${context.variant}.`);
      ultraAvailable = SOURCE_VARIANTS.has(context.variant) &&
        context.config?.profiles?.some(entry => entry.value === 'ultra') === true;
      lastPreferences = context.preferences?.values?.() || context.preferences || {};
      context.log('[source-wasm] Adapter ready.');
    },

    async start(context) {
      if (rendererRetired) return;
      if (started && nativeModule) {
        engineState = readNativeState(nativeModule);
        context.showRuntime(engineState);
        return;
      }
      if (starting) return starting;
      starting = (async () => {
        let module, persistenceMount, launchCanvas, mainInvoked = false, activeAttempt = true, abortError = null;
        let observedModule = null, stopWatchingWorkers = () => {}, rejectRuntimeFailure;
        const runtimeFailure = new Promise((_resolve, reject) => { rejectRuntimeFailure = reject; });
        let stopped = false;
        function stopThreadedRuntime() {
          if (stopped || !threadedSideRuntime(module)) return;
          stopped = true;
          const audio = Object.getOwnPropertyDescriptor(module, 'SDL2')?.value?.audio;
          if (audio?.silenceTimer !== undefined) clearInterval(audio.silenceTimer);
          if (audio?.scriptProcessorNode) {
            audio.scriptProcessorNode.onaudioprocess = null;
            try { audio.scriptProcessorNode.disconnect(); } catch (_) {}
          }
          try { outputContext(module)?.close?.()?.catch?.(() => {}); } catch (_) {}
          try { module.PThread?.terminateAllThreads?.(); } catch (_) {}
        }
        const failRuntime = reason => {
          if (!activeAttempt || abortError) return;
          abortError = new Error(`Native Source runtime aborted: ${String(reason)}`);
          stopWatchingWorkers();
          const bridge = module && workerBridges.get(module);
          if (controllerMode) {
            try { releaseController(false); } catch (_) { held.clear(); controllerMode = null; }
          }
          if (bridge) { bridge.state = 'crashed'; bridge.captureIntent = false; bridge.destroy(); }
          stopThreadedRuntime();
          engineState = 'crashed'; captureIntent = false; persistAttached = false;
          context.log(`[source-wasm] ${abortError.message}`);
          context.setEngineState('crashed', { message: reason === GRAPHICS_LOSS_MESSAGE || reason === RESTORE_STOPPED_MESSAGE
            ? reason : 'The Source engine stopped unexpectedly.' });
          rejectRuntimeFailure(abortError);
        };
        const observeRuntime = prepared => {
          if (!activeAttempt || prepared === observedModule) return;
          stopWatchingWorkers();
          module = observedModule = prepared;
          stopWatchingWorkers = watchWorkerFailures(prepared, failRuntime);
        };
        try {
          lastPreferences = context.preferences?.values?.() || lastPreferences;
          setDisplaySize(windowFollowsViewport(context) && viewportPixels(viewport) || baselineSize);
          fpsPending = requestedFps(lastPreferences) !== null;
          engineState = 'loading';
          context.setEngineState('loading');
          context.showLoading();
          const loadingTitle = `Starting ${VARIANT_TITLES[context.variant] || 'Source'}…`;
          context.setLoading(loadingTitle, '', 8);

          if (context.dataClient && typeof context.dataClient.status === 'function') {
            const state = await context.dataClient.status();
            if (state && state.ready === false) {
              const error = new Error('The container still needs its required game data.');
              error.code = 'CONTAINER_DATA_REQUIRED';
              throw error;
            }
          }

          // A failed worker can retire this attempt before compilation finishes.
          // Stop the abandoned factory before its preRun and runtime constructors.
          const preInit = () => { if (abortError) throw abortError; };
          module = await Promise.race([createNativeModule(context, failRuntime, observeRuntime, preInit), runtimeFailure]);
          if (abortError) throw abortError;
          if (!module || typeof module.callMain !== 'function') throw new Error('Source engine entry point is missing.');
          observeRuntime(module);
          module.sourceWasmOwnerFailure = reason => failRuntime(`Owner-file read failed: ${reason}`);
          launchCanvas = ensureEngineCanvas();
          module.canvas = launchCanvas;
          const persistRoot = context.persistence ? context.persistence.root : `/save/${context.variant}`;
          if (context.persistence) {
            persistenceMount = await context.persistence.attach(module.FS, {
              root: persistRoot,
              allowUnsupported: !(module.FS && module.FS.filesystems && module.FS.filesystems.IDBFS)
            });
          }
          linkWritePaths(module.FS, persistRoot, context.variant);

          await mountOwnerFilesFromHttp(module, detail => {
            const ratio = (detail.index + 1) / Math.max(1, detail.total);
            const progress = detail.phase === 'preload' ? 40 + Math.round(ratio * 25) : 65 + Math.round(ratio * 15);
            context.setLoading(loadingTitle, '', progress);
          }, context);

          if (abortError) throw abortError;
          installMountedMapHandler(module, context);
          installWorkerBridge(module, context, failRuntime);
          if (module.FS && typeof module.FS.chdir === 'function') module.FS.chdir('/game');
          mainInvoked = true;
          try {
            // In PROXY_TO_PTHREAD the synchronous return is pthread_create's
            // status. A failed start cannot subsequently publish native state.
            const status = module.callMain(engineArgs(context.variant, persistRoot, module));
            if (threadedSideRuntime(module) && Number.isInteger(status) && status !== 0) {
              throw new Error(`The Source game thread could not start (status ${status}). Reload to try again.`);
            }
          } catch (error) {
            // Emscripten uses literal strings for event-loop control flow.
            if (error !== 'unwind' && error !== 'SimulateInfiniteLoop') throw error;
          }

          if (abortError) throw abortError;
          engineState = readNativeState(module);
          nativeModule = module;
          workerBridges.get(module)?.display?.mounted();
          started = true;
          persistAttached = !!context.persistence;
          applyReadyPreferences(module, engineState);
          context.showRuntime(engineState);
          context.log('[source-wasm] Native runtime started.');
          requestDiagnosticMap(module, context);
        } catch (error) {
          activeAttempt = false;
          stopWatchingWorkers();
          if (module) workerBridges.get(module)?.destroy();
          stopThreadedRuntime();
          started = false;
          nativeModule = null;
          persistAttached = false;
          captureIntent = false;
          preferencesPending = true;
          lazyByPath.clear();
          debugNativeStateReported = false;
          if (mainInvoked && module && typeof module.pauseMainLoop === 'function') {
            try { module.pauseMainLoop(); } catch (_) {}
          }
          if (persistenceMount) {
            // A failed launch can leave incomplete save/config bytes. Discard
            // the mount before the shell enables retry. destroy() flushes it.
            try {
              if (typeof context.persistence?.discard === 'function') context.persistence.discard();
              else if (typeof context.persistence?.destroy === 'function') await context.persistence.destroy();
              else if (typeof persistenceMount.discard === 'function') persistenceMount.discard();
              else if (typeof persistenceMount.destroy === 'function') await persistenceMount.destroy();
            } catch (_) {}
          }
          engineState = 'crashed';
          // The SDK transfers this canvas before allocating the game pthread.
          // Once transferred, another Play on this document always fails with
          // Emscripten error 63. Keep the shell's explicit recovery action.
          // Rejecting here would make the bootstrap re-enable the same canvas.
          if (mainInvoked && threadedSideRuntime(module) && launchCanvas?.controlTransferredOffscreen === true) {
            rendererRetired = true;
            context.log(`[source-wasm] Startup failed after canvas transfer: ${String(error?.message || error)}`);
            context.setEngineState('crashed', {
              message: 'The game stopped during startup. Reload to start a fresh renderer.'
            });
            return;
          }
          context.setEngineState('crashed');
          throw error;
        }
      })().finally(() => { starting = null; });
      return starting;
    },

    readEngineState() {
      if (nativeModule) {
        engineState = readNativeState(nativeModule);
        applyReadyPreferences(nativeModule, engineState);
      }
      return engineState;
    },

    readCaptureIntent() {
      if (nativeModule) captureIntent = readNativeCaptureIntent(nativeModule);
      return !!captureIntent;
    },

    captureLost() {
      releaseController();
      if (nativeModule) nativePause(nativeModule);
    },

    contextLost(event) {
      event?.preventDefault?.();
      nativeModule?.sourceWasmGraphicsLost?.();
    },

    contextRestored() {
      // A restored surface has none of the previously uploaded resources.
      // Keep the reload prompt latched even if restoration beats the click.
      if (engineState !== 'crashed') nativeModule?.sourceWasmGraphicsLost?.();
    },

    controllerFrame,
    controllerChanged(detail) {
      if (detail.activeIndex == null || detail.selection === 'disabled') {
        releaseController();
        // Blur also publishes a null index. Preserve the release requirement
        // for the same connected pad across focus changes.
        if (detail.selection === 'disabled' || !detail.controllers?.some(pad => pad.key === controllerDevice)) {
          blocked.clear();
          controllerDevice = null;
        }
      }
    },

    inputCaptureChanged(captured) {
      if (threadedSideRuntime(nativeModule)) return workerBridges.get(nativeModule)?.menuCapture.captured(captured);
      if (!captured && nativeFn(nativeModule, 'source_wasm_set_capture_intent') && typeof nativeModule.ccall === 'function') {
        try { nativeModule.ccall('source_wasm_set_capture_intent', null, ['number'], [0]); } catch (_) {}
      }
    },

    resize(detail) {
      if (detail?.displayMode !== 'dynamic' || !viewportPixels(detail)) return;
      viewport = detail;
      workerBridges.get(nativeModule)?.display?.request(detail);
    },

    pointerMove(detail) {
      lastPointer = { x: detail.x, y: detail.y, captured: !!detail.captured };
      if (!detail.captured && Number.isFinite(detail.x) && Number.isFinite(detail.y)) {
        menuX = Math.round(detail.x);
        menuY = Math.round(detail.y);
        controllerShell?.setControllerCursor?.(null);
        controllerShell = null;
      }
      if (threadedSideRuntime(nativeModule)) return;
      if (!nativeFn(nativeModule, 'source_wasm_pointer') || typeof nativeModule.ccall !== 'function') return;
      try {
        nativeModule.ccall('source_wasm_pointer', null, ['number', 'number', 'number'], [
          detail.x, detail.y, detail.captured ? 1 : 0
        ]);
      } catch (_) {}
    },

    pointerButton(detail, event) {
      lastPointer = { x: detail.x, y: detail.y, captured: !!detail.captured };
      if (threadedSideRuntime(nativeModule)) return workerBridges.get(nativeModule)?.menuCapture.button(detail, event);
      if (!nativeFn(nativeModule, 'source_wasm_pointer_button') || typeof nativeModule.ccall !== 'function') return;
      try {
        nativeModule.ccall('source_wasm_pointer_button', null, ['number', 'number', 'number', 'number'], [
          detail.x, detail.y, detail.button || 0, detail.pressed ? 1 : 0
        ]);
      } catch (_) {}
    },

    execClientCmd(cmd) {
      if (threadedSideRuntime(nativeModule)) return !!cmd && (workerBridges.get(nativeModule)?.enqueue(1, String(cmd)) || false);
      if (!nativeFn(nativeModule, 'source_wasm_client_cmd') || typeof nativeModule.ccall !== 'function' || !cmd) return false;
      try {
        nativeModule.ccall('source_wasm_client_cmd', null, ['string'], [String(cmd)]);
        return true;
      } catch (_) {
        return false;
      }
    },

    preferencesChanged(values) {
      if (requestedFps(values) !== requestedFps(lastPreferences)) fpsPending = requestedFps(values) !== null;
      if (values?.playerName !== lastPreferences?.playerName || graphicsProfile(values) !== graphicsProfile(lastPreferences)) {
        preferencesPending = true;
      }
      lastPreferences = values || {};
      if (!nativeModule) return;
      workerBridges.get(nativeModule)?.quality.configure();
      applyReadyPreferences(nativeModule, readNativeState(nativeModule));
    },

    persistenceChanged(detail) {
      if (detail?.lastError) workerBridges.get(nativeModule)?.saves.externalError(detail.lastError);
    },

    persistenceStatus() {
      return workerBridges.get(nativeModule)?.saves.status() || null;
    },

    retryPersistence() {
      return workerBridges.get(nativeModule)?.saves.retry() || false;
    },

    persistAttached() {
      return persistAttached;
    },

    sanitizePlayerName
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);
