(function () {
  'use strict';

  const home = '/dosbox-session';
  const runtime = {
    module: null, manifest: null, started: false, state: 'launcher',
    heldKeys: new Set(), heldButtons: new Set(), pointerButtons: new Set(),
    keyboardHeld: new Map(), keyOwners: new Map(),
    wasd: false, keyboardControl: null, mouseX: 0, mouseY: 0, stickX: 0, stickY: 0,
    captureGesture: false, captured: false, captureLossPending: false, lastEscapeAt: 0,
    stopSurfaceWatch: null, surfaceUnlockUntil: 0,
    freeMouse: false, freePoint: null, waitForPadRelease: false, escapePulseTimer: null
  };
  const key = Object.freeze({
    enter: 13, escape: 27, backspace: 8, space: 32, tab: 9,
    a: 97, n: 110, p: 112, r: 114, s: 115, v: 118, x: 120, y: 121, z: 122,
    f5: 286, f6: 287, up: 273, down: 274, right: 275, left: 276, home: 278, end: 279,
    shift: 304, ctrl: 306, alt: 308
  });
  const wasdVariants = new Set(['jill1', 'jill2', 'jill3', 'jazz', 'duke1', 'duke2']);
  const wasdKeys = Object.freeze({ KeyW: key.up, KeyA: key.left, KeyS: key.down, KeyD: key.right });
  // Keep these as native key bindings. DOSBox cannot reliably distinguish a
  // setup prompt, a game menu and a running level in an arbitrary guest.
  const directions = { forward: key.up, backward: key.down, left: key.left, right: key.right };
  const navigation = { ...directions, reload: key.enter, menu: key.escape };
  const confirm = { previousWeapon: key.n, nextWeapon: key.y };
  const jill = { ...navigation, ...confirm, jump: key.shift, attack: key.alt, crouch: key.alt,
    weapon: key.enter, altAttack: key.v };
  const duke = { ...navigation, jump: key.ctrl, attack: key.alt, crouch: key.alt, weapon: key.enter };
  const controllerMaps = Object.freeze({
    jill1: jill, jill2: jill, jill3: jill,
    jazz: { ...navigation, ...confirm, jump: key.alt, attack: key.space, crouch: key.down,
      weapon: key.ctrl, sprint: key.shift, scoreboard: key.p },
    duke1: { ...duke, previousWeapon: key.r, nextWeapon: key.s },
    duke2: { ...duke, ...confirm },
    gta: {
      ...navigation, jump: key.space, attack: key.ctrl, weapon: key.enter, sprint: key.f5,
      previousWeapon: key.z, nextWeapon: key.x, scoreboard: key.tab, menu: key.f6
    },
    nfs: { ...navigation, jump: key.space, weapon: key.enter, scoreboard: key.tab, crouch: key.escape,
      attack: key.up, altAttack: key.down, previousWeapon: key.z, nextWeapon: key.a },
    simcity2000: { ...navigation, weapon: key.enter, previousWeapon: key.end, nextWeapon: key.home,
      sprint: key.shift, melee: key.ctrl }
  });

  const browserKeys = Object.freeze({
    Backspace: key.backspace, Tab: key.tab, Enter: key.enter, NumpadEnter: key.enter,
    Escape: key.escape, Space: key.space, ArrowUp: key.up, ArrowDown: key.down,
    ArrowLeft: key.left, ArrowRight: key.right, ShiftLeft: key.shift, ShiftRight: key.shift,
    ControlLeft: key.ctrl, ControlRight: key.ctrl, AltLeft: key.alt, AltRight: key.alt,
    F1: 282, F2: 283, F3: 284, F4: 285, F5: 286, F6: 287,
    F7: 288, F8: 289, F9: 290, F10: 291, F11: 292, F12: 293,
    Home: 278, End: 279, PageUp: 280, PageDown: 281, Insert: 277, Delete: 127,
    Minus: 45, Equal: 61, BracketLeft: 91, BracketRight: 93, Backslash: 92,
    Semicolon: 59, Quote: 39, Backquote: 96, Comma: 44, Period: 46, Slash: 47
  });

  function browserKey(event) {
    if (browserKeys[event.code] != null) return browserKeys[event.code];
    if (/^Key[A-Z]$/.test(event.code)) return event.code.charCodeAt(3) + 32;
    if (/^Digit[0-9]$/.test(event.code)) return event.code.charCodeAt(5);
    return 0;
  }

  async function sha256Hex(file) {
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  }

  async function loadManifest(context) {
    const response = await fetch(globalThis.WasmGameFramework.publicUrl('/wasm-game-data.json'), { cache: 'no-store', credentials: 'same-origin' });
    if (!response.ok) throw new Error(`DOS data policy failed with HTTP ${response.status}.`);
    const root = await response.json();
    const selected = root.variants?.[context.variant];
    if (!selected || !Array.isArray(selected.files) || !selected.files.length || !selected.executable ||
        !Array.isArray(selected.commands) || !selected.commands.length ||
        !selected.commands.every(command => typeof command === 'string' && command.trim()) ||
        !Array.isArray(selected.dosboxArguments) ||
        !selected.dosboxArguments.every(argument => typeof argument === 'string' && argument.trim())) {
      throw new Error(`DOS data policy has no ${context.variant} definition.`);
    }
    runtime.manifest = selected;
    return selected;
  }

  function ownerData(context) {
    const manifest = runtime.manifest;
    return context.framework.createOwnerDataSet({
      namespace: manifest.namespace,
      version: manifest.version,
      files: manifest.files.map(spec => ({
        key: spec.key,
        name: spec.name,
        names: spec.names,
        size: spec.size,
        mountName: spec.mountName || spec.name,
        async validate(file) {
          context.setLoading(`Preparing ${context.config.title}…`);
          if (await sha256Hex(file) !== spec.sha256) throw new Error(`${spec.name} failed SHA-256 verification.`);
        }
      }))
    });
  }

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = globalThis.WasmGameFramework.publicUrl(source);
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load ${source}.`));
      document.head.appendChild(script);
    });
  }

  async function loadEngine(context) {
    if (runtime.module) return runtime.module;
    await loadScript('/dosbox.js');
    if (typeof globalThis.createDosBoxModule !== 'function') throw new Error('DOSBox module factory was not exported.');
    runtime.module = await globalThis.createDosBoxModule({
      dosboxAudioContext: runtime.audio,
      canvas: context.elements.canvas,
      // The adapter owns game keys. SDL's fallback must not consume keys used
      // on HTML controls (including the movement/typing switch).
      keyboardListeningElement: context.elements.canvas,
      noInitialRun: true,
      locateFile: path => globalThis.WasmGameFramework.publicUrl(path),
      print: (...args) => context.log(`[DOSBox] ${args.join(' ')}`),
      printErr: (...args) => context.log(`[DOSBox] ${args.join(' ')}`),
      setStatus: message => { if (message) context.setLoading(`Preparing ${context.config.title}…`); },
      onAbort: reason => stopRuntime(context, reason)
    });
    return runtime.module;
  }

  function stopRuntime(context, reason) {
    if (runtime.state === 'crashed') return;
    runtime.state = 'crashed';
    runtime.stopSurfaceWatch?.();
    // An input export can trap between ticks without invoking onAbort.
    // Freeze the loop before exposing Reload or discarding the mounts.
    if (runtime.enteredMain) {
      try { runtime.module?.pauseMainLoop?.(); } catch (_) { /* already stopped */ }
    }
    context.elements.canvas.setAttribute('data-dosbox-state', runtime.state);
    if (runtime.escapePulseTimer) {
      clearTimeout(runtime.escapePulseTimer);
      runtime.escapePulseTimer = null;
    }
    context.persistence.discard?.();
    // An aborted Wasm runtime cannot consume queued releases.
    runtime.keyboardHeld.clear();
    runtime.keyOwners.clear();
    runtime.heldKeys.clear();
    runtime.heldButtons.clear();
    runtime.pointerButtons.clear();
    if (runtime.keyboardControl) runtime.keyboardControl.disabled = true;
    context.log(`DOSBox stopped: ${String(reason?.message || reason).slice(0, 320)}`);
    context.setEngineState('crashed', { message: 'DOSBox stopped. Reload to return to the launcher.' });
  }

  function resumeAudio(context) {
    if (runtime.state === 'crashed') return;
    const failed = error => context.log(`DOSBox audio resume failed: ${error?.message || error}`);
    try {
      // Start in the trusted Play gesture, before the first asynchronous fetch.
      // Once loaded, always resume the actual (possibly SDL-created) context.
      if (!runtime.audio && !runtime.module) {
        const Audio = globalThis.AudioContext || globalThis.webkitAudioContext;
        if (Audio) runtime.audio = new Audio();
      }
      const pending = runtime.module ? runtime.module.resumeDosBoxAudio?.() :
        runtime.audio?.state === 'suspended' && runtime.audio.resume();
      if (pending) Promise.resolve(pending).catch(failed);
    } catch (error) { failed(error); }
  }

  // The original IDBFS root contains both entire installs and user saves.
  // Keep that database and its paths intact for rollback. DOS sees a fresh
  // MEMFS drive, backed only by validated media and restored mutable entries.
  function mountPath(file, manifest) {
    const requested = (file.mountName || file.name).replaceAll('\\', '/');
    return manifest.preservePaths ? requested : requested.split('/').at(-1);
  }

  function restoreSaves(FS, context) {
    const media = new Map();
    for (const file of runtime.manifest.files) {
      const path = 'game/' + mountPath(file, runtime.manifest);
      media.set(path.toUpperCase(), path);
    }
    // Some installs ship editable samples, settings, player profiles and
    // replays. Never let an old EXE or artwork shadow validated game data.
    function mutable(relative) {
      return !media.has(relative.toUpperCase()) ||
        /(?:\.(?:ini|cfg|sc2|rpl|rep)|\/(?:player_a\.dat|soundcrd\.inf|jill\.dma|temp))$/i.test(relative);
    }
    function copy(relative) {
      const source = context.persistence.root + relative;
      for (const name of FS.readdir(source)) {
        if (name === '.' || name === '..') continue;
        const child = relative + '/' + name;
        const stat = FS.lstat(context.persistence.root + child);
        if (FS.isDir(stat.mode)) copy(child);
        else if (FS.isFile(stat.mode) && mutable(child.slice(1))) {
          const canonical = media.get(child.slice(1).toUpperCase()) || child.slice(1);
          const target = home + '/' + canonical;
          FS.mkdirTree(target.slice(0, target.lastIndexOf('/')));
          FS.writeFile(target, FS.readFile(context.persistence.root + child));
          FS.utime(target, stat.atime, stat.mtime);
        }
      }
    }
    copy('');
    return mutable;
  }

  function showSaveState() {
    if (!runtime.saveStatus) return;
    const text = runtime.copyFailed ? 'Save failed. Keep this tab open and save again.' :
      runtime.syncFailed ? 'Save sync failed. Keep this tab open while it retries.' :
      runtime.pendingSaves ? 'Saving… Finish the save in DOS before closing.' :
      runtime.syncPending ? 'Saving…' : '';
    runtime.saveStatus.textContent = text;
    runtime.saveStatus.hidden = !text;
  }

  function trackPersistentWrites(FS, context, mutable) {
    const { persistence } = context;
    const original = {};
    for (const method of ['open', 'write', 'close', 'rename', 'unlink']) original[method] = FS[method].bind(FS);
    const writes = new Map();
    const incomplete = new WeakSet();
    // A failed temporary save can still be renamed or closed through
    // another descriptor. Track its MEMFS node until a fresh rewrite.
    const interrupted = new WeakSet();
    const failed = new Set();
    const removed = new Set();
    const deferred = new Set();
    // A rename can happen before the writer closes. Keep the old durable
    // file until the destination was copied in full, including across A→B→C.
    const moved = new Map();
    let syncing = 0;
    // IDBFS enumerates the local paths, waits for the remote index, then
    // reads each file by name. Deleting an enumerated path during that gap
    // fails the transaction with ENOENT. Delay only the backing unlink.
    // DOS sees the change immediately. Its next sync persists the deletion.
    if (typeof FS.syncfs === 'function') {
      const sync = FS.syncfs.bind(FS);
      FS.syncfs = (populate, callback) => {
        if (typeof populate === 'function') { callback = populate; populate = false; }
        if (populate) return sync(true, callback);
        syncing++;
        let settled = false;
        function done(error) {
          if (settled) return;
          settled = true;
          if (!--syncing) {
            for (const path of deferred) forget(path);
            deferred.clear();
          }
          callback(error);
        }
        try { return sync(false, done); }
        catch (error) {
          if (settled) throw error;
          done(error);
        }
      };
    }
    const gtaSwap = (home + '/game/GTADOS/ASJHAMUU.SWP').toUpperCase();
    const emptySwaps = new WeakSet();
    let queued = false, sequence = 0, reportedSwap = false;
    function target(path) {
      if (!path?.startsWith(home + '/')) return null;
      const name = path.slice(home.length + 1);
      return mutable(name) ? persistence.root + '/' + name : null;
    }
    function update() {
      runtime.pendingWrites = writes.size;
      runtime.pendingSaves = writes.size;
      if (context.variant === 'gta') {
        // DOS/4GW keeps a fresh, empty swap file open for the session.
        // Exempt only that stream from the unfinished save message. All
        // writes, closes, durable copies and errors remain tracked.
        for (const [stream, path] of writes) {
          if (emptySwaps.has(stream) && path.toUpperCase() === gtaSwap && stream.node.usedBytes === 0)
            runtime.pendingSaves--;
        }
        const swaps = writes.size - runtime.pendingSaves;
        runtime.saveStatus?.setAttribute('data-dos-empty-gta-swaps', String(swaps));
        if (swaps && !reportedSwap) {
          reportedSwap = true;
          context.log('[DOSBox] Empty GTA swap open. Save tracking remains active.');
        }
      }
      runtime.copyFailed = failed.size > 0;
      showSaveState();
    }
    function scheduleSync() {
      persistence.markDirty();
      if (queued) return;
      queued = true;
      Promise.resolve().then(() => {
        queued = false;
        if (runtime.state === 'crashed') return;
        return persistence.save();
      }).catch(error => context.log(`DOSBox save sync failed: ${error.message || error}`));
    }
    function recordFailure(path, error) {
      failed.add(path);
      context.log(`DOSBox save failed: ${error.message || error}`);
      update();
    }
    function writerFailed(stream, path, error) {
      if (!target(path)) return update();
      if (stream.node) {
        // A replaced descriptor no longer owns the pathname.
        if (FS.analyzePath(path).object !== stream.node) return update();
        interrupted.add(stream.node);
      }
      recordFailure(path, error);
    }
    function promote(path) {
      const saved = target(path);
      if (!saved || runtime.state === 'crashed') return;
      let temporary;
      try {
        const bytes = FS.readFile(path);
        FS.mkdirTree(saved.slice(0, saved.lastIndexOf('/')));
        const previous = FS.analyzePath(saved).exists ? Number(FS.stat(saved).mtime) : 0;
        do { temporary = saved + '.pending-' + (++sequence); } while (FS.analyzePath(temporary).exists);
        FS.writeFile(temporary, bytes);
        if (FS.stat(temporary).size !== bytes.byteLength) throw new Error('Incomplete backing file');
        // IDBFS identifies changes by mtime, including saves in the same ms.
        const stamp = Math.max(Date.now(), previous + 1);
        FS.utime(temporary, stamp, stamp);
        original.rename(temporary, saved);
        failed.delete(path);
        scheduleSync();
        for (const [source, destination] of moved) {
          if (destination !== path) continue;
          moved.delete(source);
          if (!FS.analyzePath(source).exists) forget(source);
        }
      } catch (error) {
        if (temporary && FS.analyzePath(temporary).exists) original.unlink(temporary);
        recordFailure(path, error);
      }
    }
    function forget(path) {
      const saved = target(path);
      if (!saved || runtime.state === 'crashed') return;
      if (syncing) {
        deferred.add(path);
        return;
      }
      try {
        if (FS.analyzePath(saved).exists) {
          original.unlink(saved);
          scheduleSync();
        }
      } catch (error) { recordFailure(path, error); }
    }
    function remember(stream) {
      const path = stream.path;
      if (!target(path) || writes.has(stream)) return;
      writes.set(stream, path);
      // Recreating a moved name gives the new file independent ownership.
      moved.delete(path);
      // Some DOS programs unlink the destination immediately before opening
      // its replacement. Retain the last complete version until close.
      removed.delete(path);
      deferred.delete(path);
      update();
    }
    FS.open = (path, flags, ...args) => {
      // After stripping O_TRUNC, Emscripten reports O_LARGEFILE | O_RDWR |
      // O_CREAT (32834). Never exempt a pre-existing file with user bytes.
      const swap = context.variant === 'gta' && typeof path === 'string' && /ASJHAMUU\.SWP$/i.test(path) &&
        (!FS.analyzePath(path).exists || FS.stat(path).size === 0);
      const stream = original.open(path, flags, ...args);
      if (swap && stream.path.toUpperCase() === gtaSwap && stream.flags === 32834 &&
          stream.position === 0 && stream.node.usedBytes === 0) {
        emptySwaps.add(stream);
      }
      if (typeof flags === 'string' ? flags.startsWith('w') : flags & 512) {
        if (interrupted.has(stream.node) && ![...writes.keys()].some(other => other.node === stream.node))
          interrupted.delete(stream.node);
        remember(stream);
      }
      return stream;
    };
    FS.write = (stream, ...args) => {
      let result;
      try { result = original.write(stream, ...args); }
      catch (error) {
        incomplete.add(stream);
        writerFailed(stream, writes.get(stream) || stream.path, error);
        throw error;
      }
      // FS.write(stream, buffer, offset, length, ...) can return a short
      // count without throwing. Preserve that result for the caller but
      // require a clean rewrite before replacing a complete saved file.
      const path = writes.get(stream) || stream.path;
      if (result < args[2] && target(path)) {
        incomplete.add(stream);
        writerFailed(stream, path, new Error('Incomplete guest write'));
      }
      if (result > 0) {
        remember(stream);
        if (emptySwaps.delete(stream)) update();
      }
      return result;
    };
    FS.close = stream => {
      let result;
      try { result = original.close(stream); }
      catch (error) {
        const path = writes.get(stream);
        if (writes.delete(stream)) writerFailed(stream, path, error);
        throw error;
      }
      const path = writes.get(stream);
      if (writes.delete(stream)) {
        const another = [...writes].some(([other, name]) =>
          name === path && (!stream.node || other.node === stream.node));
        if (!incomplete.has(stream) && !interrupted.has(stream.node) && !another) {
          const current = FS.analyzePath(path);
          if (current.exists && (!stream.node || current.object === stream.node)) promote(path);
        }
        update();
      }
      return result;
    };
    FS.rename = (from, to) => {
      const entry = FS.analyzePath(from);
      const source = entry.path;
      const result = original.rename(from, to);
      if (!target(source)) return result;
      const destination = FS.analyzePath(to).path;
      removed.delete(destination);
      deferred.delete(destination);
      if (source !== destination && target(destination)) {
        moved.delete(destination);
        for (const [old, current] of moved) {
          if (current === source) moved.set(old, destination);
        }
        moved.set(source, destination);
      }
      let closed = true;
      for (const [stream, path] of writes) {
        if (path === source && (!stream.node || stream.node === entry.object)) {
          emptySwaps.delete(stream);
          writes.set(stream, destination);
          closed = false;
        }
      }
      if (interrupted.has(entry.object)) {
        failed.delete(source);
        failed.add(destination);
      } else {
        if (closed && target(destination)) promote(destination);
        else if (closed && source !== destination && !failed.has(destination)) forget(source);
      }
      update();
      return result;
    };
    FS.unlink = path => {
      const source = FS.analyzePath(path).path;
      const result = original.unlink(path);
      if (target(source)) {
        removed.add(source);
        Promise.resolve().then(() => {
          if (removed.delete(source) && !FS.analyzePath(source).exists) {
            // Abandon incomplete moves if their intended destination was
            // deleted. Retain the last complete source as a recovery copy.
            for (const [old, destination] of moved) if (destination === source) moved.delete(old);
            forget(source);
          }
        });
      }
      return result;
    };
  }

  function applyProfile(values, context) {
    // The DOS guest selects its own video mode and clock. The profile only
    // changes how that fixed-resolution image is scaled to the 4:3 viewport.
    context.shell.setDisplay({ pixelated: values.qualityProfile !== 'smooth' });
  }

  function makeDosDriveWritable(FS, root, manifest) {
    for (const spec of manifest.files) {
      const relative = mountPath(spec, manifest);
      FS.chmod(`${root}/${relative}`, 0o600);
    }
  }

  function nativeInput(method, first, second) {
    if (runtime.state !== 'guest-running') return;
    try { runtime.module[method](first, second); }
    catch (error) { stopRuntime(runtime.context, error); }
  }

  function nativeKey(code, pressed) {
    nativeInput('_DOSBox_WasmControllerKey', code, pressed ? 1 : 0);
  }

  function releaseNfsCapture(surfaceReturn = false) {
    const context = runtime.context;
    if (context?.variant !== 'nfs' || document.pointerLockElement !== context.elements.canvas ||
        typeof document.exitPointerLock !== 'function') return;
    // Bound suppression to the expected acknowledgement. If the browser ignores
    // the request a later user unlock still needs the Escape fallback.
    if (surfaceReturn) runtime.surfaceUnlockUntil = Date.now() + 750;
    else if (!runtime.freeMouse && runtime.stopSurfaceWatch && runtime.keyOwners.has(key.escape)) {
      // Escape, B and Menu request release even when the surface never changes.
      // Retry the browser operation once, never the DOS key. The watch function
      // identifies this lock and is retired on loss, crash or menu return.
      const lock = runtime.stopSurfaceWatch;
      const requested = runtime.lastEscapeAt;
      setTimeout(() => {
        if (runtime.stopSurfaceWatch !== lock || !runtime.captured || runtime.freeMouse ||
            runtime.state !== 'guest-running' || document.visibilityState === 'hidden' ||
            runtime.lastEscapeAt !== requested || Date.now() - requested > 750) return;
        // Use the same acknowledgement suppression as an automatic return.
        releaseNfsCapture(true);
      }, 250);
    }
    try { document.exitPointerLock(); }
    catch (_) {
      runtime.surfaceUnlockUntil = 0;
      context.log('Press Escape to unlock the mouse.');
    }
  }

  function watchNfsSurface(context) {
    if (runtime.stopSurfaceWatch || runtime.state !== 'guest-running' || typeof MutationObserver !== 'function') return;
    const canvas = context.elements.canvas;
    // The default race and menu have distinct native surfaces. Only react to
    // a stable return observed under one lock. Same-mode overlays still need
    // Escape, Menu or Free mouse. Never infer the shell state from a size.
    let timer = null, pending, armed = false;
    const observer = new MutationObserver(sample);
    function stop() {
      observer.disconnect();
      if (timer !== null) clearTimeout(timer);
      runtime.stopSurfaceWatch = null;
    }
    function sample() {
      const { width, height } = canvas;
      const mode = width + 'x' + height;
      if (timer !== null && pending === mode) return;
      if (timer !== null) clearTimeout(timer);
      pending = mode;
      timer = setTimeout(() => {
        timer = null;
        if (runtime.stopSurfaceWatch !== stop) return;
        if (runtime.freeMouse || !runtime.captured || document.pointerLockElement !== canvas) return stop();
        let confirmed;
        try {
          confirmed = canvas.width === width && canvas.height === height &&
              runtime.module._DOSBox_WasmCanvasWidth() === width && runtime.module._DOSBox_WasmCanvasHeight() === height;
        } catch (error) { stopRuntime(context, error); return; }
        const returned = armed && confirmed && mode === '640x480';
        armed = confirmed && mode === '640x400';
        if (returned) {
          stop();
          releaseNfsCapture(true);
        }
      }, 200);
    }
    runtime.stopSurfaceWatch = stop;
    observer.observe(canvas, { attributes: true, attributeFilter: ['width', 'height'] });
    sample();
  }

  function ownedKey(code, pressed, source) {
    const owners = runtime.keyOwners.get(code) || new Set();
    const wasDown = owners.size > 0;
    if (pressed) owners.add(source);
    else owners.delete(source);
    const isDown = owners.size > 0;
    if (isDown) runtime.keyOwners.set(code, owners);
    else runtime.keyOwners.delete(code);
    const escape = code === key.escape && !wasDown && isDown;
    if (escape) runtime.lastEscapeAt = Date.now();
    if (wasDown !== isDown) nativeKey(code, isDown);
    if (escape && source !== 'capture-loss') {
      const context = runtime.context;
      if (context?.variant === 'nfs' && document.pointerLockElement === context.elements.canvas &&
          typeof document.exitPointerLock === 'function') {
        // An immediate pointerlockchange releases keyboard/controller owners
        // before DOSBox's next 10 ms poll, collapsing Escape to a 0 ms pulse
        // that TNFS drops. Hold Escape for 150 ms (matching captureLost) while
        // unlocking pointer lock and releasing all driving keys immediately.
        owners.add('escape-pulse');
        if (runtime.escapePulseTimer) clearTimeout(runtime.escapePulseTimer);
        runtime.escapePulseTimer = setTimeout(() => {
          runtime.escapePulseTimer = null;
          if (runtime.state === 'guest-running') ownedKey(key.escape, false, 'escape-pulse');
        }, 150);
      }
      releaseNfsCapture();
    }
  }

  function releaseKeyboard() {
    for (const [physical, code] of runtime.keyboardHeld) ownedKey(code, false, physical);
    runtime.keyboardHeld.clear();
  }

  function keyboardEvent(event, pressed) {
    const original = browserKey(event);
    if (!original || runtime.state !== 'guest-running') return;
    // Consume repeats and unmatched releases too: falling through would send
    // them along SDL's second path, including its unconditional WASD remap.
    event.stopImmediatePropagation();
    event.preventDefault();
    if (pressed && event.repeat) return;
    if (pressed && event.code === 'Tab' && event.shiftKey && runtime.keyboardControl) {
      releaseKeyboard();
      runtime.keyboardControl.focus();
      return;
    }
    if (pressed) {
      if (runtime.keyboardHeld.has(event.code)) return;
      const code = runtime.wasd ? (wasdKeys[event.code] || original) : original;
      // Remember the translation at keydown, not at keyup. Both physical
      // aliases and the controller may independently own the same DOS key.
      runtime.keyboardHeld.set(event.code, code);
      ownedKey(code, true, event.code);
    } else {
      const code = runtime.keyboardHeld.get(event.code);
      if (code == null) return;
      runtime.keyboardHeld.delete(event.code);
      ownedKey(code, false, event.code);
    }
  }

  function addKeyboardControl(context) {
    const controls = document.createElement('div');
    controls.setAttribute('data-shell-runtime-controls', '');
    controls.style.flexDirection = 'column';
    controls.style.alignItems = 'flex-end';
    context.elements.runtime.appendChild(controls);
    runtime.saveStatus = document.createElement('span');
    runtime.saveStatus.setAttribute('role', 'status');
    Object.assign(runtime.saveStatus.style, {
      background: 'rgb(18 15 10 / 90%)', color: '#f4e4b2', font: '13px/1.4 sans-serif',
      padding: '0.35rem 0.5rem', maxWidth: 'min(20rem, 85vw)', pointerEvents: 'none'
    });
    showSaveState();
    if (!wasdVariants.has(context.variant)) {
      if (context.variant === 'nfs') {
        const back = document.createElement('button');
        back.type = 'button';
        back.textContent = 'Return to launcher';
        back.addEventListener('click', async () => {
          if (back.disabled || !globalThis.confirm('Return to the launcher? Unsaved progress will be lost.')) return;
          if (runtime.pendingWrites || runtime.copyFailed) return showSaveState();
          back.disabled = true;
          try {
            await context.persistence.save();
            globalThis.location.reload();
          } catch (_) { back.disabled = false; }
        });
        controls.appendChild(back);
        const mouse = document.createElement('button');
        mouse.type = 'button';
        mouse.setAttribute('role', 'switch');
        mouse.setAttribute('aria-label', 'Free mouse');
        mouse.title = 'Move the game cursor without locking the mouse. Move outside the game to reposition your mouse.';
        const updateMouse = () => {
          mouse.textContent = `Free mouse: ${runtime.freeMouse ? 'On' : 'Off'}`;
          mouse.setAttribute('aria-checked', String(runtime.freeMouse));
        };
        mouse.addEventListener('click', () => {
          if (runtime.state !== 'guest-running') return;
          releasePointer();
          runtime.freeMouse = !runtime.freeMouse;
          runtime.captureIntent = false;
          if (runtime.freeMouse) releaseNfsCapture();
          updateMouse();
          context.elements.canvas.focus();
        });
        updateMouse();
        controls.appendChild(mouse);
      }
      controls.appendChild(runtime.saveStatus);
      return;
    }
    const button = document.createElement('button');
    button.type = 'button';
    button.disabled = true;
    button.setAttribute('aria-describedby', 'dosbox-keyboard-help');
    button.title = 'On: W A S D move like arrow keys. Off: original letters for menus and save names. Arrow keys work in either mode.';
    const help = document.createElement('span');
    help.id = 'dosbox-keyboard-help';
    help.textContent = 'Off for menus & names · Shift+Tab: controls';
    Object.assign(help.style, {
      color: '#f4e4b2', background: 'rgb(18 15 10 / 76%)', padding: '0.25rem 0.4rem',
      font: '12px/1.4 sans-serif', maxWidth: 'min(19rem, 85vw)', textAlign: 'right',
      pointerEvents: 'none'
    });
    const update = () => {
      button.textContent = `WASD movement: ${runtime.wasd ? 'On' : 'Off'}`;
      button.setAttribute('aria-pressed', String(runtime.wasd));
    };
    button.addEventListener('click', () => {
      if (button.disabled) return;
      releaseKeyboard();
      runtime.wasd = !runtime.wasd;
      update();
      context.elements.canvas.focus();
    });
    button.addEventListener('keydown', event => {
      if (event.code !== 'Escape') return;
      event.preventDefault();
      context.elements.canvas.focus();
    });
    controls.appendChild(button);
    controls.appendChild(help);
    controls.appendChild(runtime.saveStatus);
    runtime.keyboardControl = button;
    update();
  }

  // DOM uses left/middle/right, whereas DOS mouse drivers use left/right/middle.
  const dosButton = [0, 2, 1];

  function releaseController() {
    for (const code of runtime.heldKeys) ownedKey(code, false, 'controller');
    for (const button of runtime.heldButtons) {
      if (!runtime.pointerButtons.has(button)) nativeInput('_DOSBox_WasmControllerButton', button, 0);
    }
    runtime.heldKeys.clear();
    runtime.heldButtons.clear();
    runtime.stickX = 0;
    runtime.stickY = 0;
  }

  function releasePointer() {
    for (const button of runtime.pointerButtons) nativeInput('_DOSBox_WasmControllerButton', button, 0);
    runtime.pointerButtons.clear();
    runtime.freePoint = null;
    runtime.captureGesture = false;
    runtime.mouseX = 0;
    runtime.mouseY = 0;
  }

  function releaseInput() {
    releaseKeyboard();
    releaseController();
    releasePointer();
  }

  function setHeld(held, code, value, send) {
    const wasDown = held.has(code);
    const isDown = wasDown ? value > 0.35 : value >= 0.55;
    if (wasDown === isDown) return;
    if (isDown) held.add(code);
    else held.delete(code);
    send(code, isDown);
  }

  function controllerFrame(detail, context) {
    if (runtime.state !== 'guest-running' || !detail?.actions || document.visibilityState === 'hidden' ||
        (runtime.keyboardControl && document.activeElement === runtime.keyboardControl)) return;
    const actions = detail.actions;
    const desired = new Map();
    for (const [action, code] of Object.entries(controllerMaps[context.variant])) {
      desired.set(code, Math.max(desired.get(code) || 0, Number(actions[action]) || 0));
    }
    // Unlock releases held keys. A still-held Menu/Back must not immediately
    // press Escape again on the next gamepad poll and undo the pause.
    if (runtime.waitForPadRelease) {
      if (desired.get(key.escape) > 0.35) desired.set(key.escape, 0);
      else runtime.waitForPadRelease = false;
    }
    for (const [code, intensity] of desired) {
      setHeld(runtime.heldKeys, code, intensity, (value, pressed) => ownedKey(value, pressed, 'controller'));
    }
    if (context.variant !== 'simcity2000') return;
    for (const [button, value] of [[0, Math.max(Number(actions.jump) || 0, Number(actions.attack) || 0)],
      [1, Math.max(Number(actions.crouch) || 0, Number(actions.altAttack) || 0)]]) {
      setHeld(runtime.heldButtons, button, value, (code, pressed) => {
        if (!runtime.pointerButtons.has(code)) nativeInput('_DOSBox_WasmControllerButton', code, pressed ? 1 : 0);
      });
    }
    const deltaMs = Math.max(0, Math.min(100, detail.deltaMs ?? 16.667));
    runtime.stickX += (Number(actions.lookX) || 0) * deltaMs * 0.5;
    runtime.stickY += (Number(actions.lookY) || 0) * deltaMs * 0.5;
    const dx = Math.trunc(runtime.stickX) || 0;
    const dy = Math.trunc(runtime.stickY) || 0;
    runtime.stickX -= dx;
    runtime.stickY -= dy;
    if (dx || dy) nativeInput('_DOSBox_WasmControllerMouse', dx, dy);
  }

  function progress(context, detail) {
    const message = `Preparing ${context.config.title}…`;
    if (detail.phase === 'checking-cache') context.setLoading(message);
    if (detail.phase === 'downloading') {
      const percent = detail.total ? Math.floor(detail.received * 100 / detail.total) : 0;
      context.setLoading(message, `${percent}%`);
    }
    if (detail.phase === 'restored') context.setLoading(message);
  }

  globalThis.WasmGameAdapter = Object.freeze({
    async init(context) {
      addKeyboardControl(context);
      // Mapped keys stop propagation before SDL's document listeners.
      const resume = () => { if (runtime.module) resumeAudio(context); };
      globalThis.addEventListener('wasm-game-framework-user-gesture', resume);
      for (const type of ['keydown', 'pointerdown', 'touchstart']) {
        globalThis.addEventListener(type, event => { if (event.isTrusted) resume(); }, true);
      }
      context.elements.canvas.addEventListener('contextmenu', event => event.preventDefault());
      // Explicitly queue browser key state into native DOSBox instead of
      // depending on generated SDL DOM-listener ordering.
      context.elements.canvas.addEventListener('keydown', event => keyboardEvent(event, true), true);
      context.elements.canvas.addEventListener('keyup', event => keyboardEvent(event, false), true);
      context.elements.canvas.addEventListener('blur', releaseInput);
      // Losing the browser window need not blur its active canvas element.
      globalThis.addEventListener('blur', releaseInput);
      if (context.variant === 'nfs') {
        const canvas = context.elements.canvas;
        // NFS consumes INT 33h relative motion and draws its own cursor.
        // Route framework motion once through the native queue; SDL's
        // parallel DOM path must not apply another delta or an absolute warp.
        canvas.addEventListener('mousemove', event => event.stopImmediatePropagation(), true);
        canvas.addEventListener('pointerdown', event => {
          runtime.captureGesture = !runtime.freeMouse && event.isTrusted && event.button === 0 && !document.pointerLockElement;
        }, true);
        for (const type of ['pointerleave', 'pointercancel']) canvas.addEventListener(type, () => {
          if (runtime.freeMouse) releasePointer();
        }, true);
        for (const type of ['mousedown', 'mouseup']) canvas.addEventListener(type, event => {
          event.stopImmediatePropagation();
          event.preventDefault();
          const pressed = type === 'mousedown';
          const acquireOnly = runtime.captureGesture;
          if (!pressed) runtime.captureGesture = false;
          const active = runtime.freeMouse ? !document.pointerLockElement : document.pointerLockElement === canvas;
          if (acquireOnly || runtime.state !== 'guest-running' || !active ||
              !Number.isInteger(event.button) || event.button < 0 || event.button > 2) return;
          const button = dosButton[event.button];
          if (runtime.pointerButtons.has(button) === pressed) return;
          if (pressed) runtime.pointerButtons.add(button);
          else runtime.pointerButtons.delete(button);
          nativeInput('_DOSBox_WasmControllerButton', button, pressed ? 1 : 0);
        }, true);
      } else if (context.variant === 'simcity2000') {
        // Keep SDL's scaled absolute pointer path. Ignore duplicate button
        // edges only while the pad already owns the same native button.
        for (const type of ['mousedown', 'mouseup']) context.elements.canvas.addEventListener(type, event => {
          const button = dosButton[event.button];
          if (runtime.state !== 'guest-running' || button == null) return;
          if (type === 'mousedown') runtime.pointerButtons.add(button);
          else runtime.pointerButtons.delete(button);
          if (runtime.heldButtons.has(button)) {
            event.stopImmediatePropagation();
            event.preventDefault();
          }
        }, true);
        globalThis.addEventListener('mouseup', event => {
          const button = dosButton[event.button];
          if (event.target !== context.elements.canvas && runtime.pointerButtons.delete(button) &&
              !runtime.heldButtons.has(button)) nativeInput('_DOSBox_WasmControllerButton', button, 0);
        }, true);
      }
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') releaseInput();
      });
    },

    async start(context) {
      if (runtime.state === 'crashed') throw new Error('DOSBox stopped. Reload this game to restart it.');
      if (runtime.started) return;
      runtime.started = true;
      runtime.context = context;
      runtime.state = 'loading';
      context.setEngineState('loading');
      try {
        resumeAudio(context);
        applyProfile(context.preferences.values(), context);
        await context.shell.resumeAudio();
        const preparing = `Preparing ${context.config.title}…`;
        context.setLoading(preparing, '', 5);
        // A failed init leaves the form disabled. Load the policy in the
        // retryable Play path, before requesting or mounting any game data.
        if (!runtime.manifest) await loadManifest(context);
        const prepared = await context.dataClient.load(ownerData(context), {
          onProgress: detail => progress(context, detail)
        });
        context.setLoading(preparing, '', 55);
        const module = await loadEngine(context);
        if (runtime.state === 'crashed') return;
        context.setLoading(preparing, '', 72);
        // Retrying a failed file download reuses this module. Mounting IDBFS
        // twice over the same save directory would fail before the retry.
        if (!runtime.persistenceAttached) {
          await context.persistence.attach(module.FS, { root: context.persistence.root });
          if (runtime.state === 'crashed') return;
          runtime.persistenceAttached = true;
        }
        // This is a synchronous native binding. A missing export or a
        // trapped instance cannot be repaired by retrying the download.
        try { module.ccall('DOSBox_WasmSetHome', null, ['string'], [home]); }
        catch (error) { stopRuntime(context, error); return; }
        if (runtime.state === 'crashed') return;
        const gameRoot = `${home}/game`;
        await context.framework.mountOwnerFiles(module, prepared, {
          root: gameRoot,
          mode: 'memfs', reuseExisting: false,
          preservePaths: runtime.manifest.preservePaths === true,
          onProgress(detail) {
            if (detail.phase === 'mounting' && detail.total) {
              context.setLoading(preparing, `${Math.floor(detail.copied * 100 / detail.total)}%`,
                72 + detail.copied * 20 / detail.total);
            }
          }
        });
        if (runtime.state === 'crashed') return;
        makeDosDriveWritable(module.FS, gameRoot, runtime.manifest);
        const mutable = restoreSaves(module.FS, context);
        let seedSound;
        if (context.variant === 'gta') {
          const soundConfig = `${gameRoot}/GTADOS/DIG.INI`;
          if (!module.FS.analyzePath(soundConfig).exists) {
            const response = await fetch(globalThis.WasmGameFramework.publicUrl('/gta-sound.ini'), { cache: 'no-store' });
            if (!response.ok) throw new Error(`GTA sound configuration failed with HTTP ${response.status}.`);
            const defaults = await response.text();
            if (runtime.state === 'crashed') return;
            seedSound = () => module.FS.writeFile(soundConfig, defaults);
          }
        }
        module.FS.chdir(gameRoot);
        context.setLoading(`Starting ${context.config.title}…`, '', 98);
        const commands = runtime.manifest.commands.map(command =>
          command.replaceAll('/game', gameRoot));
        const pointerArguments = [];
        if (context.variant === 'nfs' || context.variant === 'simcity2000') {
          const response = await fetch(globalThis.WasmGameFramework.publicUrl('/browser-pointer.conf'), { cache: 'no-store' });
          if (!response.ok) throw new Error(`DOS pointer configuration failed with HTTP ${response.status}.`);
          const pointerConfig = await response.text();
          if (runtime.state === 'crashed') return;
          module.FS.writeFile('/browser-pointer.conf', pointerConfig);
          pointerArguments.push('-conf', '/browser-pointer.conf');
        }
        // -userconf is parsed first. Override joystick auto-detection last
        // so only the shell's selected pad can reach the DOS keyboard/mouse.
        module.FS.writeFile('/controller.conf', '[joystick]\njoysticktype=none\n');
        trackPersistentWrites(module.FS, context, mutable);
        runtime.enteredMain = true;
        seedSound?.();
        try {
          const exitCode = module.callMain([
            ...runtime.manifest.dosboxArguments,
            '-userconf',
            ...pointerArguments, '-conf', '/controller.conf',
            ...commands.flatMap(command => ['-c', command])
          ]);
          if (typeof exitCode === 'number' && exitCode !== 0)
            throw new Error('DOSBox exited during startup with code ' + exitCode);
        } catch (error) {
          if (error !== 'unwind') throw error;
        }
        if (runtime.state === 'crashed') throw new Error('DOSBox stopped during startup. Reload this game to restart it.');
        const width = module._DOSBox_WasmCanvasWidth?.();
        const height = module._DOSBox_WasmCanvasHeight?.();
        if (!(width > 0 && height > 0)) throw new Error('DOSBox did not create a drawable video surface.');
        resumeAudio(context);
        setTimeout(() => {
          if (runtime.state !== 'guest-running') return;
          let slices, callbacks;
          try {
            slices = module._DOSBox_WasmMachineSlices?.() || 0;
            callbacks = module._DOSBox_WasmAudioCallbacks?.() || 0;
          } catch (error) { stopRuntime(context, error); return; }
          context.log(`[DOSBox] Browser loop diagnostics: ${slices} machine slices, ${callbacks} audio callbacks.`);
        }, 1000);
        runtime.state = 'guest-running';
        if (runtime.keyboardControl) runtime.keyboardControl.disabled = false;
        // A surface can be a DOS prompt, setup or a game. No native signal
        // distinguishes gameplay, so keep the shell in its interactive menu.
        context.elements.canvas.setAttribute('data-dosbox-state', runtime.state);
        context.showRuntime('menu');
        context.elements.canvas.focus();
      } catch (error) {
        // A rejected start means the bootstrap may offer Play again. Once
        // main was entered or Wasm aborted, retain its terminal Reload UI.
        if (runtime.enteredMain || runtime.state === 'crashed') {
          stopRuntime(context, error);
          return;
        }
        runtime.started = false;
        if (runtime.keyboardControl) runtime.keyboardControl.disabled = true;
        runtime.state = 'launcher';
        throw error;
      }
    },

    readEngineState() { return runtime.state === 'guest-running' ? 'menu' : runtime.state; },
    persistenceChanged(detail) {
      runtime.syncFailed = Boolean(detail.lastError);
      runtime.syncPending = detail.dirty;
      showSaveState();
    },
    readCaptureIntent() { return runtime.captureIntent === true; },
    pointerButton(detail, event, context) {
      // The framework consumes an intent edge inside the same pointerup.
      // No automatic lock on Play, a DOS dialog or a synthetic event.
      if (context.variant !== 'nfs' || runtime.state !== 'guest-running' || runtime.freeMouse || !event.isTrusted ||
          event.type !== 'pointerup' || detail.button !== 0 || !runtime.captureGesture) return;
      runtime.captureIntent = true;
      Promise.resolve().then(() => { runtime.captureIntent = false; });
    },
    preferencesChanged(values, context) { applyProfile(values, context); },
    pointerMove(detail, event, context) {
      if (context.variant !== 'nfs' || runtime.state !== 'guest-running') return;
      if (runtime.freeMouse) {
        if (document.pointerLockElement || detail?.captured || event?.pointerType !== 'mouse') return;
        // NFS integrates relative movement independently of the DOS cursor.
        // Re-enter at any position without warping or carrying an old drag.
        if (!detail?.inside || !Number.isFinite(event.clientX) || !Number.isFinite(event.clientY)) {
          releasePointer();
          return;
        }
        const previous = runtime.freePoint;
        runtime.freePoint = { x: event.clientX, y: event.clientY };
        if (!previous) return;
        runtime.mouseX += event.clientX - previous.x;
        runtime.mouseY += event.clientY - previous.y;
      } else {
        if (!runtime.captured || !detail?.captured) return;
        runtime.mouseX += Number.isFinite(detail.movementX) ? detail.movementX : 0;
        runtime.mouseY += Number.isFinite(detail.movementY) ? detail.movementY : 0;
      }
      const dx = Math.trunc(runtime.mouseX) || 0, dy = Math.trunc(runtime.mouseY) || 0;
      runtime.mouseX -= dx;
      runtime.mouseY -= dy;
      if (dx || dy) nativeInput('_DOSBox_WasmControllerMouse', dx, dy);
    },
    inputCaptureChanged(captured, context) {
      if (context.variant !== 'nfs') return;
      if (captured) {
        runtime.captured = true;
        runtime.captureLossPending = false;
        if (runtime.freeMouse) releaseNfsCapture();
        else watchNfsSurface(context);
        return;
      }
      if (!runtime.captured) return;
      runtime.waitForPadRelease ||= runtime.heldKeys.has(key.escape);
      runtime.stopSurfaceWatch?.();
      runtime.captureLossPending = !runtime.freeMouse && Date.now() >= runtime.surfaceUnlockUntil;
      runtime.surfaceUnlockUntil = 0;
      runtime.captured = false;
      releaseInput();
      // The shell only calls captureLost itself for explicit gameplay.
      globalThis.WasmGameAdapter.captureLost(null, context);
    },
    captureLost(_detail, context) {
      if (context.variant !== 'nfs' || runtime.state !== 'guest-running' || !runtime.captureLossPending) return;
      runtime.captureLossPending = false;
      // Chrome can consume Escape to unlock without delivering a key event.
      // Return to NFS's own pause/menu UI once, not once per loss callback.
      if (Date.now() - runtime.lastEscapeAt > 750) {
        runtime.lastEscapeAt = Date.now();
        ownedKey(key.escape, true, 'capture-loss');
        setTimeout(() => {
          if (runtime.state === 'guest-running') ownedKey(key.escape, false, 'capture-loss');
        }, 150);
      }
    },
    controllerFrame(detail, context) { controllerFrame(detail, context); },
    controllerChanged(detail) {
      if (!detail?.connected || detail.selection === 'disabled' || detail.activeIndex == null) {
        runtime.waitForPadRelease = false;
        releaseController();
      }
    }
  });
})();
