(function () {
  'use strict';

  const games = Object.freeze({
    doom: Object.freeze({
      label: 'Doom / Ultimate Doom', script: 'crispy-doom.js', factory: 'createCrispyDoom'
    }),
    doom2: Object.freeze({
      label: 'Doom II', script: 'crispy-doom.js', factory: 'createCrispyDoom'
    }),
    tnt: Object.freeze({
      label: 'Final Doom: TNT', script: 'crispy-doom.js', factory: 'createCrispyDoom'
    }),
    plutonia: Object.freeze({
      label: 'Final Doom: Plutonia', script: 'crispy-doom.js', factory: 'createCrispyDoom'
    }),
    heretic: Object.freeze({
      label: 'Heretic', script: 'crispy-heretic.js', factory: 'createCrispyHeretic'
    }),
    hexen: Object.freeze({
      label: 'Hexen', script: 'crispy-hexen.js', factory: 'createCrispyHexen'
    }),
    chex: Object.freeze({
      label: 'Chex Quest', script: 'crispy-doom.js', factory: 'createCrispyDoom'
    })
  });

  const profiles = Object.freeze({
    original: Object.freeze({
      label: 'Original', engine: 'crispy', displayMode: '4:3', pixelated: true,
      note: 'Chocolate-like 320×200 rendering, 35 Hz timing, and a contained 4:3 presentation.',
      config: Object.freeze([
        'crispy_hires 0', 'crispy_uncapped 0', 'crispy_vsync 0',
        'crispy_widescreen 0', 'crispy_smoothscaling 0',
        'crispy_freelook 0', 'crispy_mouselook 0'
      ])
    }),
    smooth: Object.freeze({
      label: 'Smooth', engine: 'crispy', displayMode: '4:3', pixelated: false,
      note: 'Crispy high-resolution rendering with uncapped interpolation in a contained 4:3 presentation.',
      config: Object.freeze([
        'crispy_hires 1', 'crispy_uncapped 1', 'crispy_vsync 0',
        'crispy_fpslimit 0', 'crispy_widescreen 0',
        'crispy_smoothscaling 1', 'crispy_freelook 0',
        'crispy_mouselook 0'
      ])
    }),
    modernized: Object.freeze({
      label: 'Modernized', engine: 'dsda', displayMode: 'dynamic', pixelated: false,
      note: 'DSDA-Doom and Zandronum resize with the window and support a selectable ceiling up to 120 FPS.',
      config: Object.freeze([])
    })
  });

  const modernProfileVersion = 2;
  const modernSessionKeys = Object.freeze(new Set([
    'videomode', 'screen_resolution', 'custom_resolution',
    'use_fullscreen', 'exclusive_fullscreen', 'render_vsync',
    'uncapped_framerate', 'dsda_fps_limit', 'dsda_background_fps_limit',
    'integer_scaling', 'render_screen_multiply', 'render_aspect',
    'aspect_ratio_correction'
  ]));

  const runtime = {
    context: null,
    module: null,
    profile: 'smooth',
    started: false,
    ready: false,
    recovering: false,
    graphicsRecovery: null,
    engineScript: '',
    state: 'menu',
    pollTimer: 0,
    diagnosticsInstalled: false,
    interactionInstalled: false,
    dataManifest: null,
    dataValidator: null,
    dataNamespace: '',
    dataVersion: '',
    lastEscapeAt: -Infinity,
    joinGesture: null,
    joinDeadline: 0,
    menuPress: null,
    menuLaunchUntil: 0,
    nativeMenuOpen: false,
    lastFpsPreference: null,
    wakeRequest: null,
    launchId: 0,
    persistence: null,
    controllerHeld: new Set(),
    controllerButtons: new Set(),
    physicalKeys: new Set(),
    physicalButtons: new Set(),
    controllerWheels: new Map(),
    controllerMenu: null,
    previousActions: null,
    blockedActions: new Set(),
    controllerLookX: 0,
    controllerTurn: 0,
    controllerTurnElapsed: 0,
    frameSampleAt: null,
    frameSampleCount: 0,
    qualityController: null,
    qualityScale: 1,
    launchMode: 'single',
    deathmatchButton: null
  };

  const controllerKeys = Object.freeze({
    backspace: 8, tab: 9, enter: 13, escape: 27, space: 32,
    ctrl: 1073742048, shift: 1073742049,
    right: 1073741903, left: 1073741904, down: 1073741905, up: 1073741906
  });

  const physicalKeyCodes = new Map(Object.entries({
    KeyW: 119, KeyS: 115, KeyA: 97, KeyD: 100, KeyQ: 113, KeyE: 101, Digit1: 49,
    ControlLeft: controllerKeys.ctrl, ShiftLeft: controllerKeys.shift,
    Backspace: controllerKeys.backspace, Tab: controllerKeys.tab, Space: controllerKeys.space,
    Enter: controllerKeys.enter, Escape: controllerKeys.escape, ArrowUp: controllerKeys.up,
    ArrowDown: controllerKeys.down, ArrowLeft: controllerKeys.left, ArrowRight: controllerKeys.right
  }));

  function gameFor(context) {
    const game = games[context.variant];
    if (!game) throw new Error(`Unsupported id Tech 1 variant: ${context.variant}`);
    return game;
  }

  function installLaunchButtons(context) {
    const form = context.elements.form;
    const play = context.elements.play;
    if (!form || !play || runtime.deathmatchButton) return;

    play.textContent = 'New Game';
    play.addEventListener('click', () => {
      runtime.launchMode = 'single';
      runtime.joinGesture = null;
    });
    const deathmatch = document.createElement('button');
    deathmatch.id = 'join-deathmatch';
    deathmatch.type = 'button';
    deathmatch.textContent = 'Join Deathmatch';
    deathmatch.hidden = play.hidden;
    deathmatch.disabled = play.disabled;
    deathmatch.addEventListener('click', event => {
      if (deathmatch.disabled || runtime.started) return;
      runtime.launchMode = 'deathmatch';
      // showLoading() runs synchronously inside requestSubmit. Raising intent
      // now keeps the framework canvas visible under the loading overlay.
      runtime.joinGesture = event?.isTrusted ? event : null;
      try { form.requestSubmit(play); }
      finally {
        // A validation failure must not leak this mode to the next New Game.
        if (!runtime.started) {
          runtime.joinGesture = null;
          runtime.launchMode = 'single';
        }
      }
    });
    play.insertAdjacentElement('afterend', deathmatch);
    const mirror = () => {
      deathmatch.hidden = play.hidden;
      deathmatch.disabled = play.disabled || runtime.started;
    };
    if (typeof MutationObserver === 'function') {
      new MutationObserver(mirror).observe(play, { attributes: true, attributeFilter: ['disabled', 'hidden'] });
    }
    runtime.deathmatchButton = deathmatch;
  }

  function matchWarp(variant, map) {
    // Mirror server/classic-match.js. Hexen MAP01-03 map to warps 1-3.
    // Return only validated digits, never arbitrary server text in argv.
    if (typeof map !== 'string') return null;
    if (['doom', 'heretic', 'chex'].includes(variant)) {
      if (!/^E1M[123]$/.test(map) || (variant === 'chex' && map === 'E1M3')) return null;
      return ['-warp', '1', map[3]];
    }
    if (['doom2', 'tnt', 'plutonia', 'hexen'].includes(variant) && /^MAP0[123]$/.test(map))
      return ['-warp', map[4]];
    return null;
  }

  function playerName(context) {
    // Crispy uses a 30-byte lobby buffer including the terminator. Keep
    // whitespace inside names but exclude native config and cvar delimiters.
    const name = String(context.preferences.values().playerName || '')
      .replace(/[^a-zA-Z0-9 ._'-]/g, '').replace(/\s+/g, ' ')
      .trim().replace(/^-+/, '').trim().slice(0, 29).trim();
    const client = Number(new URLSearchParams(location.search).get('client'));
    if ((!name || name === 'Player') && Number.isInteger(client) && client > 0 && client <= 255) return `Browser${client}`;
    return name || 'Player';
  }

  function websocketUrl(pathname) {
    const url = new URL(WasmGameFramework.publicUrl(pathname || '/ws/classic'), location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return url.href;
  }

  function bindEmscriptenCanvas(context) {
    // Emscripten 6.0.6's packaged SDL2 video driver still addresses the
    // native window as "#canvas" even when Module.canvas names a different
    // element. Keep the framework-owned element, but expose the selector SDL
    // uses for window sizing, event registration, and presentation.
    context.elements.canvas.id = 'canvas';
  }

  function availableProfiles(context) {
    return new Set((context.config.profiles || []).map(profile => String(profile.value)));
  }

  function normalizedProfile(context, requested) {
    const key = String(requested || 'smooth');
    return profiles[key] && availableProfiles(context).has(key) ? key : 'smooth';
  }

  function applyProfile(context, requested, announce) {
    const key = normalizedProfile(context, requested);
    const profile = profiles[key];
    runtime.profile = key;
    // Original/Smooth have pointer-free classic menus. DSDA uses the browser
    // cursor; Zandronum renders its own menu cursor into the framebuffer.
    context.shell.setMenuCursor(key === 'modernized'
      ? (runtime.launchMode === 'deathmatch' ? 'native' : 'browser') : 'none');
    if (context.elements.graphicsProfile.value !== key) context.elements.graphicsProfile.value = key;
    context.elements.fpsRow.hidden = key !== 'modernized';
    context.elements.dynamicRow.hidden = key !== 'modernized' || context.config.dynamicQuality === false;
    context.elements.description.textContent = profile.note;
    context.elements.description.hidden = false;
    context.shell.setDisplay({ displayMode: profile.displayMode, pixelated: profile.pixelated });
    document.documentElement.dataset.doomProfile = key;
    return profile;
  }

  function renderScale() {
    const value = Number(new URLSearchParams(location.search).get('renderScale'));
    return Number.isFinite(value) && value > 0 ? Math.min(2, Math.max(0.5, value)) : 1;
  }

  function fpsLimit(context) {
    const value = Number(context.preferences.values().targetFps);
    return [60, 90, 120].includes(value) ? value : 120;
  }

  function modernDisplay(requestedWidth, requestedHeight) {
    const cssWidth = Math.max(1, requestedWidth || Math.floor(window.visualViewport?.width || window.innerWidth));
    const cssHeight = Math.max(1, requestedHeight || Math.floor(window.visualViewport?.height || window.innerHeight));
    // Apply quality to the effective native ceiling so large displays still
    // respond to each step. Enforce both minimum dimensions at one scale.
    const zandronum = runtime.launchMode === 'deathmatch';
    const maximum = Math.min((zandronum ? 5760 : 8192) / cssWidth, (zandronum ? 3600 : 8192) / cssHeight);
    const minimum = Math.max(320 / cssWidth, 200 / cssHeight);
    const scale = Math.min(maximum, Math.max(minimum, Math.min(renderScale(), maximum) * runtime.qualityScale));
    return Object.freeze({
      width: Math.max(320, Math.round(cssWidth * scale)),
      height: Math.max(200, Math.round(cssHeight * scale)),
      scale
    });
  }

  function stopQuality() {
    runtime.qualityController?.stop();
    runtime.qualityController = null;
    runtime.qualityScale = 1;
  }

  function updateQuality(context, values) {
    if (runtime.recovering) return;
    const module = runtime.module;
    const requested = Number(values.targetFps);
    const desired = [60, 90, 120].includes(requested) ? requested : fpsLimit(context);
    // A live FPS choice also applies with adaptive resolution switched off.
    // Avoid overriding a native menu change on unrelated preference updates.
    if (runtime.ready && runtime.profile === 'modernized' && desired !== runtime.lastFpsPreference &&
        typeof module?._I_BrowserSetTargetFPS === 'function') {
      if (Number(module._I_BrowserTargetFPS?.()) !== desired) {
        module._I_BrowserSetTargetFPS(desired);
        runtime.frameSampleAt = null;
        delete document.documentElement.dataset.doomFps;
      }
      runtime.lastFpsPreference = desired;
    }
    if (!runtime.ready || runtime.profile !== 'modernized' || !values.dynamicQuality ||
        context.config.dynamicQuality === false || !module?._I_BrowserResizeViewport ||
        !module._I_BrowserFrameCount || !context.framework.createQualityController) {
      const resize = runtime.qualityScale !== 1;
      stopQuality();
      if (resize && runtime.ready && !runtime.recovering) context.shell.resize();
      return;
    }
    // Older clients lack the live setter. Respect the effective native ceiling.
    const limit = Number(module._I_BrowserTargetFPS?.());
    const targetFps = limit > 0 ? Math.min(limit, desired) : desired;
    if (!runtime.qualityController) {
      runtime.qualityController = context.framework.createQualityController({
        profiles: [1, 0.875, 0.75, 0.625, 0.5],
        enabled: true, targetFps,
        getFrameCount() {
          if (!runtime.ready || runtime.recovering || runtime.module !== module ||
              runtime.state !== 'gameplay' || module._I_BrowserRuntimeState?.() !== 1) return null;
          return module._I_BrowserFrameCount();
        },
        apply(scale) {
          if (!runtime.ready || runtime.recovering || runtime.module !== module) return;
          runtime.qualityScale = scale;
          context.shell.resize();
        }
      });
    }
    runtime.qualityController.setTargetFps(targetFps);
    if (!runtime.recovering) runtime.qualityController.start();
  }

  function classicConfig() {
    return [
      'fullscreen 0',
      'aspect_ratio_correct 1',
      'use_mouse 1',
      'grabmouse 1',
      'novert 1',
      'mouse_sensitivity 5',
      'mouse_acceleration 1.0',
      // Crispy config files use DOS scan codes, not SDL/ASCII key symbols.
      'key_up 17',
      'key_down 31',
      'key_strafeleft 30',
      'key_straferight 32',
      'key_left 16',
      'key_right 18',
      'key_use 57',
      'mouseb_fire 0',
      'fsynth_chorus_active 0',
      'fsynth_reverb_active 0'
    ].join('\n') + '\n';
  }

  function writeClassicConfig(FS, configPath, encoder) {
    let existing;
    try { existing = FS.readFile(configPath, { encoding: 'utf8' }); } catch (_) {
      FS.writeFile(configPath, encoder.encode(classicConfig()));
      return;
    }
    const legacyKeys = { key_up: [119, 17], key_down: [115, 31],
      key_strafeleft: [97, 30], key_straferight: [100, 32],
      key_left: [113, 16], key_right: [101, 18], key_use: [32, 57] };
    // Only migrate the exact seven-key fingerprint shipped by this adapter.
    // A customized layout is not ours to reinterpret. Keep a recoverable copy
    // and preserve every unrelated setting and the original formatting.
    const matches = Object.entries(legacyKeys).map(([name, [oldValue, newValue]]) => ({
      pattern: new RegExp(`(^[ \\t]*${name}[ \\t]+)${oldValue}([ \\t]*\\r?$)`, 'm'), newValue
    }));
    if (!matches.every(({ pattern }) => pattern.test(existing))) return;
    writeInitialFile(FS, `${configPath}.pre-scancode-fix`, encoder.encode(existing));
    const migrated = matches.reduce((text, { pattern, newValue }) =>
      text.replace(pattern, (_, prefix, suffix) => `${prefix}${newValue}${suffix}`), existing);
    FS.writeFile(configPath, encoder.encode(migrated));
  }

  function modernConfig(display, targetFps) {
    return [
      'videomode                  "Software"',
      `screen_resolution          "${display.width}x${display.height}"`,
      `custom_resolution          "${display.width}x${display.height}"`,
      'use_fullscreen             0',
      'exclusive_fullscreen       0',
      'render_vsync               0',
      'uncapped_framerate         1',
      `dsda_fps_limit             ${targetFps}`,
      'dsda_background_fps_limit  60',
      'integer_scaling            0',
      'render_screen_multiply     1',
      'render_aspect              0',
      'aspect_ratio_correction    1',
      'render_stretch_hud         1',
      'render_stretchsky          0',
      'render_linearsky           1',
      'fake_contrast_mode         2',
      'boom_translucent_sprites   1',
      'palette_onbonus            0',
      'movement_vertmouse         0',
      'allow_freelook             0',
      'use_mouse                  1',
      'use_game_controller        0',
      'mouse_sensitivity_horiz   10',
      'dsda_mouse_acceleration    0',
      'mouse_stutter_correction   1',
      'autorun                    1',
      'snd_samplerate         48000',
      'snd_samplecount           128',
      'snd_channels              32',
      'dsda_parallel_sfx_limit    1',
      'dsda_parallel_sfx_window   1',
      'snd_midiplayer          "opl"',
      'mus_fluidsynth_chorus      0',
      'mus_fluidsynth_reverb      0',
      'mus_portmidi_chorus_level  0',
      'mus_portmidi_reverb_level  0',
      'input_forward              119 -1 -1',
      'input_backward             115 -1 -1',
      'input_strafeleft            97 -1 -1',
      'input_straferight          100 -1 -1',
      'input_turnleft             113 -1 -1',
      'input_turnright            101 -1 -1',
      'input_use                   32 -1 -1',
      'input_fire                 157 0 -1'
    ].join('\n') + '\n';
  }

  function dataPolicy(definition) {
    return Object.freeze({
      ...definition,
      key: definition.key,
      name: definition.name,
      names: [definition.name, ...(definition.names || []), definition.path].filter(Boolean),
      mountName: definition.name,
      required: definition.required !== false
    });
  }

  async function loadDataManifest(context) {
    const response = await fetch(WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store', credentials: 'same-origin' });
    if (!response.ok) throw new Error(`Owner-data manifest failed with HTTP ${response.status}.`);
    const root = await response.json();
    const selected = root.variants?.[context.variant];
    if (!selected || !Array.isArray(selected.files)) {
      throw new Error(`Owner-data manifest has no ${context.variant} policy.`);
    }
    const rootValidator = root.validator && typeof root.validator === 'object' ? root.validator : null;
    const localValidator = selected.validator && typeof selected.validator === 'object' ? selected.validator : null;
    runtime.dataValidator = selected.validator === false ? null : rootValidator || localValidator
      ? Object.freeze({
        ...(rootValidator || {}),
        ...(localValidator || {}),
        policy: Object.freeze({ ...((rootValidator && rootValidator.policy) || {}), ...((localValidator && localValidator.policy) || {}) })
      })
      : null;
    runtime.dataManifest = Object.freeze({ ...selected, files: Object.freeze(selected.files.map(Object.freeze)) });
    runtime.dataNamespace = String(selected.namespace || `${root.namespace}-${context.variant}`);
    runtime.dataVersion = String(selected.version || root.version);
    const iwad = runtime.dataManifest.files.find(file => file.key === 'iwad');
    if (!iwad) throw new Error(`Owner-data manifest has no ${context.variant} IWAD policy.`);
    return runtime.dataManifest;
  }

  function selectedIwad() {
    const iwad = runtime.dataManifest?.files.find(file => file.key === 'iwad');
    if (!iwad) throw new Error('The selected IWAD policy has not loaded.');
    return iwad;
  }

  function createOwnerData(context) {
    if (!runtime.dataManifest || !runtime.dataNamespace || !runtime.dataVersion) {
      throw new Error('The owner-data policy has not loaded.');
    }
    return context.framework.createOwnerDataSet({
      namespace: runtime.dataNamespace,
      version: runtime.dataVersion,
      validator: runtime.dataValidator,
      files: runtime.dataManifest.files.map(dataPolicy)
    });
  }

  function dataProgress(context, game, detail) {
    if (detail.phase === 'checking-cache') {
      context.setLoading(`Preparing ${game.label}…`, '', 4);
    } else if (detail.phase === 'downloading') {
      const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
      context.setLoading(`Preparing ${game.label}…`, `${percent}%`, 8 + percent * 0.42);
    } else if (detail.phase === 'validated') {
      context.setLoading(`Preparing ${game.label}…`, '', 53);
    } else if (detail.phase === 'restored') {
      context.setLoading(`Preparing ${game.label}…`, '', 54);
    } else if (detail.phase === 'cached') {
      context.setLoading(`Preparing ${game.label}…`, '', 55);
    }
  }

  function ensureDirectory(FS, path) {
    if (typeof FS.mkdirTree === 'function') return FS.mkdirTree(path);
    let current = '';
    for (const part of path.split('/').filter(Boolean)) {
      current += `/${part}`;
      try { FS.mkdir(current); } catch (error) {
        try { FS.stat(current); } catch (_) { throw error; }
      }
    }
  }

  function fileExists(FS, path) {
    try {
      FS.stat(path);
      return true;
    } catch (_) {
      return false;
    }
  }

  function writeInitialFile(FS, path, bytes) {
    if (!fileExists(FS, path)) FS.writeFile(path, bytes);
  }

  function configLineKey(line) {
    return String(line || '').trim().split(/\s+/, 1)[0];
  }

  function writeClassicExtra(FS, path, profile, name, encoder) {
    const session = [...profile.config];
    if (name) session.push(`player_name "${name}"`);
    // Extra config also contains user bindings and sound preferences. Only
    // regenerate options controlled by the selected launch profile.
    const keys = new Set(session.map(configLineKey));
    const saved = fileExists(FS, path) ? FS.readFile(path, { encoding: 'utf8' }) : '';
    const retained = saved.split('\n').filter(line => !keys.has(configLineKey(line)));
    FS.writeFile(path, encoder.encode([...session, ...retained].join('\n').replace(/\n+$/, '') + '\n'));
  }

  function writeModernConfig(FS, path, generated, encoder) {
    const versionPath = `${path}.wasm-profile-version`;
    if (!fileExists(FS, path) || typeof FS.readFile !== 'function') {
      FS.writeFile(path, encoder.encode(generated));
      FS.writeFile(versionPath, encoder.encode(`${modernProfileVersion}\n`));
      return;
    }

    let installedVersion = 0;
    if (fileExists(FS, versionPath)) {
      installedVersion = Number.parseInt(String(FS.readFile(versionPath, { encoding: 'utf8' })), 10) || 0;
    }
    const migrateProfile = installedVersion < modernProfileVersion;
    const required = new Map();
    for (const line of generated.trimEnd().split('\n')) {
      const key = configLineKey(line);
      if (migrateProfile || modernSessionKeys.has(key)) required.set(key, line);
    }
    const current = String(FS.readFile(path, { encoding: 'utf8' }));
    const lines = current.split('\n');
    const seen = new Set();
    for (let index = 0; index < lines.length; index += 1) {
      // v2 installed mouse-only fire. Restore the DSDA Ctrl fallback only
      // on that exact old default. Preserve remapped and multi-profile rows.
      if (/^\s*input_fire\s+0\s+0\s+-1\s*$/.test(lines[index])) {
        lines[index] = 'input_fire                 157 0 -1';
      }
      const key = configLineKey(lines[index]);
      if (!required.has(key)) continue;
      lines[index] = required.get(key);
      seen.add(key);
    }
    for (const [key, line] of required) if (!seen.has(key)) lines.push(line);
    FS.writeFile(path, encoder.encode(`${lines.join('\n').replace(/\n+$/, '')}\n`));
    if (migrateProfile) FS.writeFile(versionPath, encoder.encode(`${modernProfileVersion}\n`));
  }

  function trackPersistentWrites(FS, mount) {
    if (!mount || typeof FS.write !== 'function') return;
    const persistent = path => typeof path === 'string' &&
      (path === mount.root || path.startsWith(`${mount.root}/`));
    const originalWrite = FS.write.bind(FS);
    FS.write = (stream, ...args) => {
      const written = originalWrite(stream, ...args);
      const path = String(stream?.path || (stream?.node && typeof FS.getPath === 'function' ? FS.getPath(stream.node) : '') || '');
      if (written > 0 && persistent(path)) mount.markDirty();
      return written;
    };
    // Atomic saves may only rename a temporary file into the mount. Deleting
    // a save or truncating a file also changes IDBFS without a byte write.
    for (const operation of ['rename', 'unlink', 'rmdir', 'truncate']) {
      if (typeof FS[operation] !== 'function') continue;
      const original = FS[operation].bind(FS);
      FS[operation] = (...args) => {
        const result = original(...args);
        if (persistent(args[0]) || (operation === 'rename' && persistent(args[1]))) mount.markDirty();
        return result;
      };
    }
  }

  async function fetchBytes(path, description, signal) {
    const response = await fetch(WasmGameFramework.publicUrl(path), { credentials: 'same-origin', signal });
    if (!response.ok) throw new Error(`${description} failed with HTTP ${response.status}.`);
    return new Uint8Array(await response.arrayBuffer());
  }

  // These pre-main operations cannot all accept an AbortSignal. A cancelled
  // Join must return to the launcher even when one of them never settles.
  // Observe late rejection without letting it affect a replacement launch.
  function prepareJoin(operation, signal, mayLeave = () => true) {
    if (!signal) return operation;
    return new Promise((resolve, reject) => {
      const cancel = () => { if (mayLeave()) reject(signal.reason); };
      const settle = callback => value => {
        signal.removeEventListener('abort', cancel);
        callback(value);
      };
      if (signal.aborted) cancel();
      else signal.addEventListener('abort', cancel, { once: true });
      Promise.resolve(operation).then(settle(resolve), settle(reject));
    });
  }

  async function loadScript(path, factoryName, signal) {
    if (typeof globalThis[factoryName] === 'function') return;
    const script = document.createElement('script');
    try {
      await prepareJoin(new Promise((resolve, reject) => {
        script.src = WasmGameFramework.publicUrl(path);
        script.onload = resolve;
        script.onerror = () => reject(new Error(`Could not load ${path}.`));
        document.head.appendChild(script);
      }), signal);
    } finally {
      script.onload = script.onerror = null;
      if (signal?.aborted) script.remove();
    }
  }

  function engineState() {
    if (runtime.state === 'crashed') return 'crashed';
    const module = runtime.module;
    if (!runtime.ready || !module || typeof module._I_BrowserRuntimeState !== 'function') return runtime.state;
    const next = module._I_BrowserWaitingLaunch?.() ? 'menu'
      : ['menu', 'gameplay', 'paused', 'debrief'][module._I_BrowserRuntimeState()] || 'menu';
    // The classic lobby and the modern client's connecting screen report
    // menu before the first snapshot. Never extend this across a real match.
    if (runtime.joinGesture && next === 'menu' && performance.now() < runtime.joinDeadline) return 'loading';
    runtime.joinGesture = null;
    // The SDL queue can be a tick behind the browser's trusted release.
    if (next === 'menu' && performance.now() < runtime.menuLaunchUntil) return 'loading';
    runtime.menuLaunchUntil = 0;
    return next;
  }

  function cancelMenuGesture() {
    runtime.menuPress = null;
    runtime.menuLaunchUntil = 0;
  }

  function pointerButton(detail, event) {
    const press = runtime.menuPress;
    cancelMenuGesture();
    const module = runtime.module;
    if (!runtime.ready || runtime.recovering || runtime.profile !== 'modernized' ||
        runtime.joinGesture || !event?.isTrusted || event.isPrimary === false ||
        detail.button !== 0 || !detail.inside || !Number.isFinite(detail.x) || !Number.isFinite(detail.y) ||
        typeof module?._I_BrowserMenuCaptureTarget !== 'function') return;
    const now = performance.now();
    if (!detail.pressed && (!press || event.pointerId !== press.pointerId || now > press.until)) return;
    // Native code uses the actual menu layout and skill/load eligibility.
    // SDL alone dispatches the action. Never synthesize a second click.
    const target = module._I_BrowserMenuCaptureTarget(Math.floor(detail.x), Math.floor(detail.y));
    if (detail.pressed) {
      if (target) runtime.menuPress = {
        target, pointerId: event.pointerId, until: now + 2000,
        launches: module._I_BrowserMenuLaunchCount?.()
      };
    } else if (target === press.target ||
        (press.launches !== undefined && module._I_BrowserMenuLaunchCount() !== press.launches)) {
      // DSDA can consume the press and dismiss the menu before pointerup.
      runtime.menuLaunchUntil = now + 1500;
    }
  }

  function saveNativePreferences(context, deferSync = false) {
    const module = runtime.module;
    if (!runtime.ready || runtime.recovering || !runtime.persistence ||
        typeof module?._I_BrowserSaveDefaults !== 'function') return;
    try {
      // Crispy returns void. DSDA and Zandronum report write failures.
      if (module._I_BrowserSaveDefaults() === 0) {
        context.log('Could not write native preferences.');
        return;
      }
      runtime.persistence.markDirty();
      if (!deferSync) runtime.persistence.save().catch(error => context.log(error));
    } catch (error) { context.log(error); }
  }

  function observeNativeMenu(context, flush = false) {
    if (!runtime.ready || runtime.recovering ||
        typeof runtime.module?._I_BrowserMenuActive !== 'function') return;
    // Attract loops and a pending multiplayer snapshot also report "menu".
    // Observe actual menu visibility so closing settings at the title screen
    // persists changes even though the public game state stays unchanged.
    const open = Boolean(runtime.module._I_BrowserMenuActive());
    if ((runtime.nativeMenuOpen && !open) || (open && flush)) saveNativePreferences(context);
    runtime.nativeMenuOpen = open;
  }

  function controllerKey(code, pressed) {
    if (typeof runtime.module?._I_BrowserControllerKey !== 'function') return;
    const next = Boolean(pressed);
    if (runtime.controllerHeld.has(code) === next) return;
    if (next) runtime.controllerHeld.add(code);
    else runtime.controllerHeld.delete(code);
    if (!runtime.physicalKeys.has(code)) runtime.module._I_BrowserControllerKey(code, next ? 1 : 0);
  }

  function controllerButton(button, pressed) {
    if (typeof runtime.module?._I_BrowserControllerButton !== 'function') return;
    const next = Boolean(pressed);
    if (runtime.controllerButtons.has(button) === next) return;
    if (next) runtime.controllerButtons.add(button);
    else runtime.controllerButtons.delete(button);
    if (!runtime.physicalButtons.has(button)) runtime.module._I_BrowserControllerButton(button, next ? 1 : 0);
  }

  function controllerWheel(y, pressed) {
    if (typeof runtime.module?._I_BrowserControllerWheel !== 'function') return;
    const next = Boolean(pressed);
    if (runtime.controllerWheels.get(y) === next) return;
    runtime.controllerWheels.set(y, next);
    if (next) runtime.module._I_BrowserControllerWheel(y);
  }

  function releaseController() {
    for (const code of runtime.controllerHeld) controllerKey(code, false);
    for (const button of runtime.controllerButtons) controllerButton(button, false);
    runtime.controllerWheels.clear();
    runtime.controllerLookX = 0;
    runtime.controllerTurn = 0;
    runtime.controllerTurnElapsed = 0;
  }

  function resetController() {
    releaseController();
    runtime.controllerMenu = null;
    runtime.previousActions = null;
    runtime.blockedActions.clear();
  }

  function cancelJoin() {
    if (!runtime.joinGesture) return;
    runtime.joinGesture = null;
    if (runtime.state === 'loading') runtime.context.setEngineState('loading');
  }

  async function selectMatch(metadata, request, FS) {
    // Cover both the response headers and a stalled JSON body. A separate
    // deadline applies even if the earlier pointer-capture lease has expired.
    request.signal.throwIfAborted();
    const timeout = window.setTimeout(() => request.abort(new Error(
      'The deathmatch server did not respond in time. Please try again.')), 45000);
    // IDBFS has restored a private, unmodified mount. A framework interval
    // or pagehide during the lobby wait must not mirror that old snapshot
    // back to storage. Resume normal synchronization before any writes.
    const syncfs = FS.syncfs;
    try {
      if (syncfs) FS.syncfs = (populate, done) => populate ? syncfs.call(FS, true, done) : done();
      const response = await fetch(WasmGameFramework.publicUrl('/wake'), {
        method: 'POST', credentials: 'same-origin', signal: request.signal,
        headers: { 'content-type': 'application/json' }, body: JSON.stringify(metadata)
      });
      const selected = await response.json();
      request.signal.throwIfAborted();
      if (!response.ok) throw new Error(selected.error || `Server selection failed with HTTP ${response.status}.`);
      return selected;
    } catch (error) {
      throw request.signal.reason || error;
    } finally {
      window.clearTimeout(timeout);
      if (runtime.wakeRequest === request) runtime.wakeRequest = null;
      if (syncfs) FS.syncfs = syncfs;
    }
  }

  function installBrowserInputBridge() {
    // Every engine already receives physical keys/buttons/wheel through SDL.
    // Reinjecting those events makes Escape cancel itself and one click skip
    // menus. SDL 2 also owns physical relative motion for Crispy and DSDA.
    // Only Zandronum needs this motion seam: its SDL 1.2 relative-state shim
    // is empty. Controller input remains independent through the hooks above.
    // Observe physical ownership without forwarding the event. After an SDL
    // keyup, a still-held pad control must be reasserted on the next frame.
    document.addEventListener('keydown', event => {
      const code = physicalKeyCodes.get(event.code);
      if (runtime.ready && code) runtime.physicalKeys.add(code);
    }, true);
    document.addEventListener('keyup', event => {
      const code = physicalKeyCodes.get(event.code);
      if (runtime.physicalKeys.delete(code)) runtime.controllerHeld.delete(code);
    }, true);
    document.addEventListener('mousedown', event => {
      if (runtime.ready && event.target === runtime.context.elements.canvas) {
        runtime.physicalButtons.add(event.button + 1);
      }
    }, true);
    document.addEventListener('mouseup', event => {
      if (runtime.physicalButtons.delete(event.button + 1)) runtime.controllerButtons.delete(event.button + 1);
    }, true);
    document.addEventListener('pointermove', event => {
      if (!runtime.ready || runtime.recovering || runtime.profile !== 'modernized' || runtime.launchMode !== 'deathmatch') return;
      const canvas = runtime.context?.elements.canvas;
      if (!canvas || document.pointerLockElement !== canvas) return;
      const dx = Math.trunc(Number(event.movementX) || 0);
      const dy = Math.trunc(Number(event.movementY) || 0);
      if (dx || dy) runtime.module?._I_BrowserControllerMouse?.(dx, dy);
    });
    const blur = () => {
      cancelJoin();
      cancelMenuGesture();
      runtime.physicalKeys.clear();
      runtime.physicalButtons.clear();
      resetController();
    };
    window.addEventListener('blur', blur);
    document.addEventListener('pointercancel', cancelMenuGesture, true);
    document.addEventListener('lostpointercapture', () => { runtime.menuPress = null; }, true);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) return;
      blur();
      observeNativeMenu(runtime.context, true);
    });
    document.addEventListener('pointerlockchange', () => {
      if (document.pointerLockElement !== runtime.context?.elements.canvas) releaseController();
    });
  }

  function controllerFrame(detail) {
    if (!runtime.ready || runtime.recovering || !detail?.actions) return;
    let actions = detail.actions;
    const state = engineState();
    if (state === 'loading' || state === 'crashed') return;
    const menu = state !== 'gameplay';
    const active = value => Number(value) >= 0.4;
    if (runtime.controllerMenu !== menu) {
      // A held Start or trigger must not dismiss or select the new menu.
      for (const name of ['menu', 'attack', 'altAttack', 'crouch', 'jump', 'reload',
        'forward', 'backward', 'left', 'right']) {
        if (active(runtime.previousActions?.[name])) runtime.blockedActions.add(name);
      }
      releaseController();
      runtime.controllerMenu = menu;
    }
    runtime.previousActions = actions;
    if (runtime.blockedActions.size) {
      actions = { ...actions };
      for (const name of runtime.blockedActions) {
        if (!active(actions[name])) runtime.blockedActions.delete(name);
        else actions[name] = 0;
      }
    }

    if (menu) {
      controllerKey(controllerKeys.up, active(actions.forward));
      controllerKey(controllerKeys.down, active(actions.backward));
      controllerKey(controllerKeys.left, active(actions.left));
      controllerKey(controllerKeys.right, active(actions.right));
      controllerKey(controllerKeys.enter, active(actions.jump) || active(actions.attack));
      controllerKey(controllerKeys.backspace, active(actions.reload));
      controllerKey(controllerKeys.escape, active(actions.menu) || active(actions.crouch) || active(actions.altAttack));
      return;
    }

    controllerKey(119, active(actions.forward));
    controllerKey(115, active(actions.backward));
    controllerKey(97, active(actions.left));
    controllerKey(100, active(actions.right));
    const dsda = runtime.profile === 'modernized' && runtime.launchMode !== 'deathmatch';
    controllerKey(controllerKeys.space, active(actions.jump) || active(actions.reload) ||
      (dsda && active(actions.altAttack)));
    controllerKey(controllerKeys.shift, active(actions.sprint));
    controllerKey(controllerKeys.tab, active(actions.scoreboard));
    controllerKey(controllerKeys.escape, active(actions.menu));
    controllerKey(49, active(actions.melee));
    if (dsda) {
      // DSDA samples SDL_GetMouseState on each button event, which ignores
      // controller-pushed clicks. Its native Ctrl binding works independently.
      controllerKey(controllerKeys.ctrl, active(actions.attack));
    } else {
      controllerButton(1, active(actions.attack));
      controllerButton(3, active(actions.altAttack));
    }
    controllerWheel(1, active(actions.nextWeapon) || active(actions.weapon));
    controllerWheel(-1, active(actions.previousWeapon));

    const deltaMs = Math.max(0, Math.min(100, Number(detail.deltaMs) || 16.667));
    if (runtime.profile !== 'modernized' || runtime.launchMode !== 'deathmatch') {
      // Crispy and DSDA poll SDL_GetRelativeMouseState. SDL_PushEvent of
      // SDL_MOUSEMOTION does not change that state. Send native Q/E instead
      // and modulate held turns at 35 Hz for proportional stick response.
      const turn = Math.max(-1, Math.min(1, Number(actions.lookX) || 0));
      if (!turn || Math.sign(turn) !== runtime.controllerTurn) {
        runtime.controllerTurn = Math.sign(turn);
        runtime.controllerLookX = 0;
        runtime.controllerTurnElapsed = 0;
        controllerKey(113, turn < 0);
        controllerKey(101, turn > 0);
      } else {
        runtime.controllerTurnElapsed += deltaMs;
        const tic = 1000 / 35;
        while (runtime.controllerTurnElapsed >= tic) {
          runtime.controllerTurnElapsed -= tic;
          runtime.controllerLookX += Math.abs(turn);
          const pressed = runtime.controllerLookX >= 1;
          if (pressed) runtime.controllerLookX -= 1;
          controllerKey(113, pressed && turn < 0);
          controllerKey(101, pressed && turn > 0);
        }
      }
      return;
    }
    runtime.controllerLookX += (Number(actions.lookX) || 0) * deltaMs * 0.55;
    const dx = Math.trunc(runtime.controllerLookX);
    runtime.controllerLookX -= dx;
    if (dx && typeof runtime.module?._I_BrowserControllerMouse === 'function') {
      // Doom-family profiles intentionally keep vertical look disabled.
      runtime.module._I_BrowserControllerMouse(dx, 0);
    }
  }

  function beginStatePolling(context) {
    if (runtime.pollTimer) window.clearInterval(runtime.pollTimer);
    runtime.pollTimer = window.setInterval(() => {
      const next = engineState();
      observeNativeMenu(context);
      if (next !== runtime.state) {
        const leavingMenu = runtime.state === 'menu' && next === 'gameplay';
        runtime.state = next;
        context.setEngineState(next);
        // Crispy otherwise writes keyboard bindings and mixer settings only
        // on native shutdown, which a browser tab close cannot guarantee.
        if (leavingMenu && !runtime.module?._I_BrowserMenuActive) saveNativePreferences(context);
      }
      if (!runtime.ready || runtime.recovering) return;
      const module = runtime.module;
      if (typeof module?._I_BrowserFrameCount === 'function') {
        const frameCount = Number(module._I_BrowserFrameCount()) || 0;
        const sampledAt = performance.now();
        document.documentElement.dataset.doomFrames = String(frameCount);
        if (runtime.frameSampleAt == null) {
          runtime.frameSampleAt = sampledAt;
          runtime.frameSampleCount = frameCount;
        } else if (sampledAt - runtime.frameSampleAt >= 500) {
          const measuredFps = (frameCount - runtime.frameSampleCount) * 1000 /
            (sampledAt - runtime.frameSampleAt);
          document.documentElement.dataset.doomFps = Math.max(0, measuredFps).toFixed(1);
          runtime.frameSampleAt = sampledAt;
          runtime.frameSampleCount = frameCount;
        }
      }
      if (typeof module?._I_BrowserTargetFPS === 'function') {
        document.documentElement.dataset.doomTargetFps = String(module._I_BrowserTargetFPS());
      }
      if (typeof module?._I_BrowserAudioDeviceCount === 'function') {
        document.documentElement.dataset.doomAudioDevices =
          String(module._I_BrowserAudioDeviceCount());
      }
      if (typeof module?._I_BrowserAudioCallbackCount === 'function') {
        document.documentElement.dataset.doomAudioCallbacks =
          String(module._I_BrowserAudioCallbackCount());
      }
      if (typeof module?._I_BrowserScreenWidth === 'function') {
        document.documentElement.dataset.doomBackbuffer = [
          module._I_BrowserScreenWidth(), module._I_BrowserScreenHeight()
        ].join('x');
      }
      if (typeof module?._I_BrowserPlayerX === 'function') {
        document.documentElement.dataset.doomPlayer = [
          module._I_BrowserPlayerX(),
          module._I_BrowserPlayerY(),
          module._I_BrowserPlayerAngle() >>> 0,
          typeof module._I_BrowserViewPitch === 'function' ? module._I_BrowserViewPitch() >>> 0 : 0
        ].join(',');
      }
      if (typeof module?._I_BrowserAttackDown === 'function') {
        document.documentElement.dataset.doomAttackDown =
          String(module._I_BrowserAttackDown());
      }
      if (typeof module?._I_BrowserResizeMouseResets === 'function') {
        document.documentElement.dataset.doomResizeMouseResets = String(module._I_BrowserResizeMouseResets());
      }
      if (typeof module?._I_BrowserNetGame === 'function') {
        document.documentElement.dataset.doomNetgame = String(module._I_BrowserNetGame());
      }
      if (typeof module?._I_BrowserLobbyPlayers === 'function') {
        document.documentElement.dataset.doomLobbyPlayers = String(module._I_BrowserLobbyPlayers());
      }
      if (typeof module?._I_BrowserLobbyController === 'function') {
        document.documentElement.dataset.doomLobbyController = String(module._I_BrowserLobbyController());
      }
      if (typeof module?._I_BrowserWaitingLaunch === 'function') {
        document.documentElement.dataset.doomWaitingLaunch = String(module._I_BrowserWaitingLaunch());
      }
      if (typeof module?._I_BrowserPlayerCount === 'function') {
        document.documentElement.dataset.doomPlayers = String(module._I_BrowserPlayerCount());
      }
      if (typeof module?._I_BrowserConsolePlayer === 'function') {
        document.documentElement.dataset.doomConsolePlayer = String(module._I_BrowserConsolePlayer());
      }
    }, 100);
  }

  function synchronizeEngineState(context) {
    const next = engineState();
    runtime.state = next;
    if (next !== context.shell.engineState()) context.setEngineState(next);
    return next;
  }

  function reportTrap(context, error, filename) {
    // Emscripten's handleException can rethrow a raw WebAssembly trap without
    // calling onAbort. Only handle traps attributed to the selected loader.
    if (!runtime.module || !runtime.persistence || !runtime.engineScript ||
        !(error instanceof WebAssembly.RuntimeError)) return;
    if (filename === runtime.engineScript ||
        (typeof error.stack === 'string' && error.stack.includes(runtime.engineScript + ':'))) {
      failRuntime(context, error);
    }
  }

  // A lost WebGL context invalidates all SDL renderer objects. These loaders
  // have no resource reconstruction hook and can have pending Asyncify work.
  // A fresh document is the only safe place to create the next native module.
  const restartKey = () => 'idtech1:restart:' +
    new URL(WasmGameFramework.publicUrl('/'), location.href).pathname;

  function consumeRestart(context) {
    let request;
    try {
      const key = restartKey();
      const saved = window.sessionStorage?.getItem(key);
      if (!saved) return;
      // Consume before validating. No replay after failure or another reload.
      window.sessionStorage.removeItem(key);
      request = JSON.parse(saved);
    } catch (_) { return; }
    const valid = () => request?.variant === context.variant && request.profile === runtime.profile &&
      request.mode === 'single' && Number.isSafeInteger(request.time) &&
      Date.now() >= request.time && Date.now() - request.time <= 30000;
    if (!valid() || performance.getEntriesByType?.('navigation')?.[0]?.type !== 'reload') return;
    // The shell has already checked access. Wait for its initial data check
    // and the bootstrap continuation that applies the final launcher gates.
    window.addEventListener('wasm-game-framework-data-status', event => {
      if (event.detail?.ready !== true) return;
      window.setTimeout(() => {
        const { form, play, launcher } = context.elements;
        if (!valid() || document.hidden || runtime.started || runtime.launchMode !== 'single' ||
            context.shell.engineState() !== 'launcher' || !launcher || launcher.hidden ||
            !play || play.disabled || play.hidden || !form?.requestSubmit ||
            context.preferences.values().qualityProfile !== request.profile) return;
        // Use the ordinary submit handler. Never select or overwrite a slot.
        form.requestSubmit(play);
      }, 0);
    }, { once: true });
  }

  function stopModuleAudio(module, context) {
    // Only the stopped module's SDL2 output is ours. Never stop the host mixer.
    const sdl = module?.SDL2;
    const output = sdl?.audio;
    if (!output) return;
    try { output.stopOutput?.(); } catch (error) { context.log(error); }
    if (output.silenceTimer !== undefined) window.clearInterval(output.silenceTimer);
    if (output.scriptProcessorNode) {
      try {
        output.scriptProcessorNode.onaudioprocess = null;
        output.scriptProcessorNode.disconnect();
      } catch (error) { context.log(error); }
    }
    if (!sdl.capture && sdl.audioContext?.state !== 'closed') {
      try { sdl.audioContext?.close?.()?.catch(error => context.log(error)); }
      catch (error) { context.log(error); }
    }
  }

  function stopModule(module, context) {
    // New loaders can permanently stop Asyncify wakes, native event delivery
    // and SDL1 audio without disposing of the pending IDBFS snapshot. Older
    // cached loaders can only pause the main loop and detach SDL2 output.
    let stopped = false;
    if (typeof module?.idTech1StopRuntime === 'function') {
      try {
        module.idTech1StopRuntime(error => context.log(error));
        stopped = true;
      } catch (error) { context.log(error); }
    }
    if (!stopped) {
      try { module?.pauseMainLoop?.(); } catch (error) { context.log(error); }
    }
    stopModuleAudio(module, context);
  }

  function failRuntime(context, error, graphics = false) {
    endRuntime(context, error, graphics, false);
  }

  function endRuntime(context, error, graphics, cleanExit) {
    if (runtime.recovering || runtime.state === 'crashed') return;
    const mount = runtime.persistence;
    const message = cleanExit ? 'Game closed.' : error?.message || String(error);
    runtime.recovering = Boolean(mount);
    runtime.ready = false;
    const recovery = graphics && mount ? { restored: false, refresh: null } : null;
    runtime.graphicsRecovery = recovery;
    runtime.state = recovery ? 'paused' : 'loading';
    stopQuality();
    runtime.joinGesture = null;
    cancelMenuGesture();
    if (runtime.pollTimer) window.clearInterval(runtime.pollTimer);
    runtime.pollTimer = 0;
    // MainLoop.pause cannot cancel every Asyncify continuation. Never re-enter
    // a failed module from a browser callback or restart its stale renderer.
    const module = runtime.module;
    runtime.module = null;
    runtime.engineScript = '';
    stopModule(module, context);
    context.log(error?.stack || message);

    // Bootstrap discards every IDBFS mount when it displays the reload button.
    // Keep the loading panel and mount alive while the last write is pending.
    const controls = [];
    let watchdog;
    let leaving = false;
    function clearControls() {
      if (watchdog !== undefined) window.clearTimeout(watchdog);
      for (const button of controls.splice(0)) button.remove();
    }
    // Recreate the document rather than starting over with SDL's old
    // canvas and callbacks. Do not automatically rejoin or load a save.
    function returnToLauncher(skipped) {
      clearControls();
      leaving = true;
      try { window.sessionStorage.removeItem(restartKey()); } catch (_) {}
      document.documentElement.dataset.doomRuntime = 'exited';
      context.setLoading('Game closed', 'Returning to the launcher…');
      function offerReturn() {
        clearControls();
        context.setLoading('Game closed', 'Reload this page to return to the launcher.');
        action('Return to launcher', event => {
          if (!event?.isTrusted) return;
          if (!skipped && mount.status?.().dirty) {
            leaving = false;
            void flush();
          } else returnToLauncher(skipped);
        });
      }
      try {
        location.reload();
      } catch (failure) {
        context.log(failure);
        offerReturn();
        return;
      }
      // Do not start another pagehide copy after the final commit.
      context.persistence.discard?.();
      // A cancelled navigation need not throw. Leave a visible way back.
      watchdog = window.setTimeout(offerReturn, 2500);
    }
    function finish(skipped = false) {
      if (runtime.state === 'crashed' || leaving) return;
      clearControls();
      if (cleanExit && mount) return returnToLauncher(skipped);
      if (recovery && !skipped) {
        recovery.refresh = offerRestart;
        offerRestart();
        return;
      }
      runtime.graphicsRecovery = null;
      runtime.state = 'crashed';
      document.documentElement.dataset.doomRuntime = 'crashed';
      context.setEngineState('crashed', {
        message: skipped ? 'Recent changes may not have been saved. ' + message : message
      });
    }
    if (!mount) return finish();
    document.documentElement.dataset.doomRuntime = cleanExit ? 'exiting' : 'recovering';
    context.showLoading();
    if (recovery) {
      context.setEngineState('paused');
      context.elements.loadingStatus.setAttribute('role', 'alert');
      if (context.elements.loadingProgress) context.elements.loadingProgress.hidden = true;
      const title = context.elements.loadingTitle;
      if (title) {
        title.textContent = 'Game paused';
        title.tabIndex = -1;
        title.focus?.();
      }
    }
    function action(label, run) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.addEventListener('click', event => {
        if (controls.includes(button)) run(event);
      });
      controls.push(button);
      context.elements.console.before(button);
    }
    function offerRestart() {
      clearControls();
      const single = runtime.launchMode === 'single';
      context.elements.loadingStatus.setAttribute('role', 'alert');
      context.setLoading(recovery.restored ? 'Graphics restored' : 'Graphics context lost',
        single ? (recovery.restored
          ? 'Restart at the game menu to load your last save. Unsaved progress will be lost.'
          : 'Waiting for graphics to recover. You can also return to the launcher.')
          : 'Return to the launcher to choose a new match. Your previous connection cannot be resumed.');
      function leave(event, restart) {
        if (!event?.isTrusted || (restart && (!single || !recovery.restored))) return;
        // A suspended native callback can finish a write while the user reads
        // this panel. Require another confirmed commit before leaving.
        if (mount.status?.().dirty) {
          void flush();
          return;
        }
        if (!restart) {
          try { window.sessionStorage.removeItem(restartKey()); } catch (_) {}
        } else {
          try {
            window.sessionStorage.setItem(restartKey(), JSON.stringify({
              variant: context.variant, profile: runtime.profile, mode: 'single', time: Date.now()
            }));
          } catch (_) {
            context.setLoading('Restart unavailable', 'Return to the launcher and start the game there.');
            return;
          }
        }
        clearControls();
        runtime.graphicsRecovery = null;
        try {
          location.reload();
        } catch (failure) {
          if (restart) {
            try { window.sessionStorage.removeItem(restartKey()); } catch (_) {}
          }
          context.log(failure);
          runtime.graphicsRecovery = recovery;
          offerRestart();
          context.setLoading('Reload unavailable', 'Reload this page to return to the launcher.');
          return;
        }
        // The final clean snapshot is committed. Do not let a pagehide copy
        // from this stopped module race the next document's restore.
        context.persistence.discard?.();
      }
      if (single && recovery.restored) action('Restart engine', event => leave(event, true));
      action('Return to launcher', event => leave(event, false));
    }
    function offerSkip(detail) {
      context.elements.loadingStatus.setAttribute('role', 'alert');
      context.setLoading('Save pending', detail);
      action('Continue without saving', event => {
        if (!cleanExit || event?.isTrusted) finish(true);
      });
    }
    async function flush() {
      clearControls();
      if (recovery) recovery.refresh = null;
      context.setLoading(cleanExit ? 'Closing game' : recovery ? 'Graphics context lost' : 'Game interrupted', 'Saving local files before reload…');
      watchdog = window.setTimeout(() => {
        offerSkip('Storage is still busy. You can wait or risk losing recent changes.');
      }, 10000);
      try {
        // A write can land while IDBFS is copying. Allow one catch-up pass,
        // then offer a manual retry instead of looping on a busy filesystem.
        for (let pass = 0; pass < 2; ++pass) {
          const synced = await mount.save();
          if (runtime.state === 'crashed' || leaving) return;
          if (!synced) throw new Error('Local storage is unavailable.');
          if (!mount.status?.().dirty) return finish();
        }
        throw new Error('Local files are still changing.');
      } catch (failure) {
        if (runtime.state === 'crashed' || leaving) return;
        clearControls();
        context.log(failure);
        action('Retry save', flush);
        offerSkip('Could not save local files. Check storage space and retry to keep recent changes.');
      }
    }
    void flush();
  }

  async function start(context) {
    if (runtime.started) throw new Error('This engine is already running; reload before selecting another title.');
    runtime.context = context;
    const game = gameFor(context);
    const iwad = selectedIwad();
    const profile = applyProfile(context, context.preferences.values().qualityProfile, true);
    const deathmatch = runtime.launchMode === 'deathmatch';
    const modern = profile.engine === 'dsda';
    const modernDeathmatch = modern && deathmatch;
    const display = modern ? modernDisplay() : null;

    runtime.started = true;
    cancelMenuGesture();
    runtime.nativeMenuOpen = false;
    runtime.lastFpsPreference = null;
    const launchId = ++runtime.launchId;
    runtime.state = 'loading';
    runtime.lastEscapeAt = -Infinity;
    document.documentElement.dataset.doomRuntime = 'loading';
    // Escape cancels the whole join, including preparation before /wake.
    const request = deathmatch ? new AbortController() : null;
    runtime.wakeRequest = request;
    let startupTimer, restoring = false, mainStarted = false;
    try {
      if (deathmatch && runtime.joinGesture) {
        // Request lock before yielding the trusted Join event. Never wait
        // for the network or the bots' countdown to finish before asking.
        context.setEngineState('loading', { capture: true, event: runtime.joinGesture });
        // Native lobby polling starts only after downloads and server wake.
        // A stalled request must not keep the launcher pointer locked forever.
        startupTimer = window.setTimeout(cancelJoin, 45000);
      }
      await prepareJoin(context.shell.resumeAudio(), request?.signal);
      request?.signal.throwIfAborted();
      context.setLoading(`Preparing ${game.label}…`, '', 2);
      const ownerData = createOwnerData(context);
      // The initial status request has no signal. At the first progress
      // event the framework takes over cancellation and must be allowed
      // to finish draining its reader and releasing its cache handles.
      let checkingStatus = true;
      const preparedData = await prepareJoin(context.dataClient.load(ownerData, {
        signal: request?.signal,
        onProgress(detail) {
          checkingStatus = false;
          if (runtime.launchId === launchId && !request?.signal.aborted) dataProgress(context, game, detail);
        }
      }), request?.signal, () => checkingStatus);

      request?.signal.throwIfAborted();
      const scriptName = modernDeathmatch ? 'zandronum.js' : modern ? 'dsda-doom.js' : game.script;
      const factoryName = modernDeathmatch ? 'createZandronum' : modern ? 'createDsdaDoom' : game.factory;
      context.setLoading(`Loading ${profile.label} engine…`, '', 58);
      context.log(`Loading ${scriptName}.`);
      await loadScript(`/dist/${scriptName}`, factoryName, request?.signal);
      request?.signal.throwIfAborted();

      const support = modern
        ? await fetchBytes(modernDeathmatch ? '/dist/zandronum.pk3' : '/dist/dsda-doom.wad',
          `Loading the ${modernDeathmatch ? 'Zandronum' : 'Modernized'} engine`, request?.signal)
        : null;
      request?.signal.throwIfAborted();
      const chexPatch = context.variant === 'chex'
        ? await fetchBytes('/dist/chex.deh', 'Loading the Chex compatibility patch', request?.signal)
        : null;
      request?.signal.throwIfAborted();
      const moduleOptions = {
        noInitialRun: true,
        canvas: context.elements.canvas,
        print(value) {
          context.log(value);
          console.log(`[idtech1] ${value}`);
        },
        printErr(value) {
          context.log(`ERROR: ${value}`);
          console.error(`[idtech1] ${value}`);
        },
        setStatus(value) {
          if (runtime.launchId === launchId && !request?.signal.aborted && value && !runtime.recovering)
            context.setLoading(`Loading ${game.label} engine…`, '', 68);
        },
        onExit(status) {
          if (runtime.launchId !== launchId || !runtime.engineScript || !runtime.persistence ||
              runtime.recovering || runtime.state === 'crashed') return;
          document.documentElement.dataset.doomExitStatus = String(status);
          if (status === 0) endRuntime(context, null, false, true);
          else failRuntime(context, new Error(`Game exited with status ${status}.`));
        },
        onAbort(reason) {
          if (runtime.launchId !== launchId) return;
          if (request && !runtime.engineScript) request.abort(new Error(`ABORT: ${reason}`));
          else failRuntime(context, `ABORT: ${reason}`);
        }
      };
      const factory = globalThis[factoryName];
      if (typeof factory !== 'function') throw new Error(`${factoryName} was not exported.`);
      runtime.module = await prepareJoin(factory(moduleOptions), request?.signal);
      request?.signal.throwIfAborted();

      context.setLoading(`Preparing ${game.label}…`, '', 72);
      await prepareJoin(context.framework.mountOwnerFiles(runtime.module, preparedData, {
        root: '/iwads',
        mode: 'memfs',
        onProgress(detail) {
          if (runtime.launchId === launchId && !request?.signal.aborted && detail.total) {
            const percent = Math.floor(detail.copied * 100 / detail.total);
            context.setLoading(`Preparing ${game.label}…`, `${percent}%`, 72 + percent * 0.18);
          }
        }
      }), request?.signal);

      request?.signal.throwIfAborted();
      const FS = runtime.module.FS;
      // The manager tracks attaching mounts too. Discard a cancelled one
      // before retry, even if its initial syncfs callback has yet to run.
      restoring = true;
      runtime.persistence = await prepareJoin(
        context.persistence.attach(FS, { root: context.persistence.root }), request?.signal);
      restoring = false;

      let multiplayerServer = null, warp = null;
      if (deathmatch) {
        context.setLoading(`Waking ${game.label} deathmatch…`,
          modernDeathmatch ? 'Starting Zandronum with bots.' : 'Starting Classic with two native bots.', 92);
        // Select the exact room only once WASM, owner files and saves are
        // ready. A slow download must not consume the native lobby window.
        // Even a running service needs an explicit engine and IWAD check.
        const metadata = {
          engine: modernDeathmatch ? 'zandronum' : 'classic',
          variant: context.variant, profile: runtime.profile
        };
        const selected = await selectMatch(metadata, request, FS);
        request.signal.throwIfAborted();
        if (runtime.recovering) return;
        warp = matchWarp(context.variant, selected.map);
        if (selected.variant !== context.variant || selected.mode !== (modernDeathmatch ? 'modernized' : 'classic') ||
            !['running', 'ready'].includes(selected.state) || !warp) {
          throw new Error('The server did not select the requested deathmatch. Please try again.');
        }
        multiplayerServer = selected;
        document.documentElement.dataset.doomServerMap = selected.map;
        document.documentElement.dataset.doomServerState = String(selected.state);
        document.documentElement.dataset.doomServerPeers = String(selected.peers || 0);
      }

      trackPersistentWrites(FS, runtime.persistence);
      if (modernDeathmatch) ensureDirectory(FS, '/home/web_user/.config');
      const encoder = new TextEncoder();
      const iwadPath = `/iwads/${iwad.name}`;
      let args;
      if (modernDeathmatch) {
        FS.writeFile('/zandronum.pk3', support);
        args = [
          '-iwad', iwadPath,
          '-config', `${runtime.persistence.root}/zandronum.ini`,
          '-connect', String(multiplayerServer.connect || '127.0.0.1:10666'),
          '-wss', websocketUrl(multiplayerServer.wsPath),
          '-width', String(display.width), '-height', String(display.height),
          '+cl_startasspectator', '0', '+name', playerName(context),
          '+cl_capfps', '0', '+vid_maxfps', String(fpsLimit(context)),
          '+vid_renderer', '0', '+fullscreen', '0'
        ];
        // The modern server sends the map in its connection snapshot.
        context.log(`Joining Zandronum on ${multiplayerServer.map}. Bot count adjusts as players join.`);
      } else if (modern) {
        FS.writeFile('/dsda-doom.wad', support);
        const configPath = `${runtime.persistence.root}/dsda-doom.cfg`;
        writeModernConfig(FS, configPath, modernConfig(display, fpsLimit(context)), encoder);
        args = ['-iwad', iwadPath, '-config', configPath, '-save', runtime.persistence.root];
        context.log(`Modernized display: ${display.width}x${display.height} at ${display.scale.toFixed(2)}× render scale.`);
      } else {
        const configPath = `${runtime.persistence.root}/default.cfg`;
        writeClassicConfig(FS, configPath, encoder);
        const extraPath = `${runtime.persistence.root}/crispy.cfg`;
        writeClassicExtra(FS, extraPath, profile, deathmatch ? playerName(context) : null, encoder);
        args = [
          '-iwad', iwadPath,
          '-config', configPath,
          '-extraconfig', extraPath,
          '-savedir', runtime.persistence.root,
          '-window', '-nofullscreen', '-width', '960', '-height', '720'
        ];
        if (deathmatch) {
          args.push(
            '-connect', String(multiplayerServer.connect || '1'),
            '-wss', websocketUrl(multiplayerServer.wsPath),
            '-nodes', '0', '-deathmatch',
            ...warp
          );
          context.log(`Joining Classic on ${multiplayerServer.map}. Two native bots are ready. The roster closes ${Number(multiplayerServer.lobbyGraceMs || 8000) / 1000} seconds after the first player joins.`);
        }
      }
      if (chexPatch) FS.writeFile('/iwads/chex.deh', chexPatch);

      context.log(`${profile.label}: W/S move, A/D strafe, Q/E turn, Space uses, and the mouse turns/fires.`);
      context.setLoading(`Starting ${game.label}…`, profile.note, 96);
      runtime.joinDeadline = performance.now() + 30000;
      runtime.state = runtime.joinGesture ? 'loading' : 'menu';
      context.showRuntime(runtime.state);
      runtime.engineScript = new URL(WasmGameFramework.publicUrl('/dist/' + scriptName), location.href).href;
      const mainResult = runtime.module.callMain(args);
      mainStarted = true;
      if (mainResult && typeof mainResult.catch === 'function') {
        mainResult.catch(error => {
          if (runtime.launchId === launchId) failRuntime(context, error);
        });
      }
      if (runtime.recovering) return;
      context.shell.resize();
      if (runtime.recovering) return;
      await context.shell.resumeAudio();
      if (runtime.recovering) return;
      if (runtime.state === 'crashed') throw new Error('Native game startup failed. Check the loading console.');
      runtime.ready = true;
      // Join may already have captured the pointer before SDL existed.
      if (context.shell.inputCaptured?.()) runtime.module._I_BrowserSetInputCaptured?.(1);
      runtime.state = engineState();
      observeNativeMenu(context);
      context.setEngineState(runtime.state);
      updateQuality(context, context.preferences.values());
      document.documentElement.dataset.doomRuntime = 'ready';
      context.elements.canvas.focus({ preventScroll: true });
      beginStatePolling(context);
    } catch (error) {
      if (runtime.recovering) return;
      // Once the native loop has started, a failed resize or audio setup is
      // a runtime failure too. Retain the mount and the save/retry panel.
      if (runtime.engineScript && runtime.persistence && (mainStarted || error instanceof WebAssembly.RuntimeError)) {
        failRuntime(context, error);
        return;
      }
      const enteredMain = Boolean(runtime.engineScript);
      runtime.engineScript = '';
      ++runtime.launchId;
      stopQuality();
      runtime.joinGesture = null;
      cancelMenuGesture();
      runtime.ready = false;
      runtime.started = false;
      runtime.state = 'launcher';
      if (runtime.pollTimer) window.clearInterval(runtime.pollTimer);
      runtime.pollTimer = 0;
      if (enteredMain) stopModule(runtime.module, context);
      runtime.module = null;
      if (runtime.persistence || (restoring && request?.signal.aborted)) {
        runtime.persistence = null;
        try {
          // No native writes to flush before main. Detach the unused mount
          // so a failed join cannot write stale saves on retry or pagehide.
          if (!enteredMain && context.persistence.discard) context.persistence.discard();
          else await context.persistence.destroy();
        } catch (failure) { context.log(failure); }
      }
      runtime.launchMode = 'single';
      document.documentElement.dataset.doomRuntime = 'failed';
      context.setEngineState('launcher');
      context.log(error?.stack || error);
      console.error('[idtech1 start]', error);
      throw error;
    } finally {
      if (runtime.wakeRequest === request) runtime.wakeRequest = null;
      if (startupTimer !== undefined) window.clearTimeout(startupTimer);
    }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      runtime.context = context;
      const capability = context.framework.requireCapabilities({ wasm: true, indexedDb: true });
      if (!capability.supported) throw new Error(`This browser is missing: ${capability.missing.join(', ')}.`);
      bindEmscriptenCanvas(context);
      installLaunchButtons(context);
      await loadDataManifest(context);
      const queryProfile = new URLSearchParams(location.search).get('profile');
      if (queryProfile && profiles[queryProfile] && availableProfiles(context).has(queryProfile)) {
        context.elements.graphicsProfile.value = queryProfile;
      }
      applyProfile(context, context.elements.graphicsProfile.value, false);
      consumeRestart(context);
      if (!runtime.diagnosticsInstalled) {
        window.addEventListener('error', event => {
          context.log(`BROWSER ERROR: ${event.message}`);
          reportTrap(context, event.error, event.filename);
        });
        window.addEventListener('unhandledrejection', event => {
          context.log(`BROWSER REJECTION: ${event.reason?.stack || event.reason}`);
          reportTrap(context, event.reason);
        });
        runtime.diagnosticsInstalled = true;
      }
      if (!runtime.interactionInstalled) {
        installBrowserInputBridge();
        // The framework owns trusted keyboard resume for every engine.
        // Do not turn an unrelated keyup into a second capture request.
        document.addEventListener('keydown', event => {
          cancelMenuGesture();
          if (event.key === 'Escape' && !event.repeat) {
            runtime.lastEscapeAt = performance.now();
            runtime.wakeRequest?.abort(new Error('Deathmatch launch cancelled.'));
            cancelJoin();
          }
        }, true);
        runtime.interactionInstalled = true;
      }
    },
    start,
    readEngineState() {
      return engineState();
    },
    readCaptureIntent() {
      return runtime.joinGesture !== null || performance.now() < runtime.menuLaunchUntil;
    },
    pointerButton,
    resize(detail) {
      if (!runtime.engineScript || runtime.recovering || runtime.state === 'crashed' || runtime.profile !== 'modernized' ||
          typeof runtime.module?._I_BrowserResizeViewport !== 'function') return;
      const display = modernDisplay(detail.requestedWidth, detail.requestedHeight);
      runtime.module._I_BrowserResizeViewport(display.width, display.height);
    },
    captureLost(_detail, context) {
      if (!runtime.ready || runtime.recovering) return;
      cancelMenuGesture();
      if (performance.now() - runtime.lastEscapeAt > 750 &&
          typeof runtime.module?._I_BrowserOpenMenu === 'function') runtime.module._I_BrowserOpenMenu();
      synchronizeEngineState(context);
      observeNativeMenu(context);
      runtime.persistence?.save().catch(error => context.log(error));
    },
    inputCaptureChanged(captured, context) {
      if (runtime.ready && !runtime.recovering && typeof runtime.module?._I_BrowserSetInputCaptured === 'function') {
        runtime.module._I_BrowserSetInputCaptured(captured ? 1 : 0);
      }
      if (captured && !runtime.recovering) context.shell.resumeAudio();
    },
    controllerFrame(detail) {
      controllerFrame(detail);
    },
    controllerChanged(detail) {
      if (!detail?.connected || detail.selection === 'disabled' || detail.activeIndex == null) resetController();
    },
    preferencesChanged(values, context) {
      if (!runtime.started) applyProfile(context, values.qualityProfile, true);
      else updateQuality(context, values);
    },
    contextLost(_event, context) {
      // All three engines create their renderer in callMain, before the
      // second audio await sets ready. None can rebuild lost WebGL objects.
      const recovery = runtime.graphicsRecovery;
      if (recovery?.restored) {
        recovery.restored = false;
        recovery.refresh?.();
      }
      if (!runtime.engineScript || !runtime.persistence || runtime.recovering) return;
      // Use the last known menu state. Write preferences before detaching
      // the module and let the final flush include them in the same snapshot.
      const menuOpen = runtime.module?._I_BrowserMenuActive ? runtime.nativeMenuOpen : runtime.state === 'menu';
      if (menuOpen) saveNativePreferences(context, true);
      failRuntime(context, 'Graphics context lost. Reload to recreate the renderer.', true);
    },
    contextRestored() {
      const recovery = runtime.graphicsRecovery;
      if (!recovery || recovery.restored) return;
      recovery.restored = true;
      recovery.refresh?.();
    }
  });
})();
