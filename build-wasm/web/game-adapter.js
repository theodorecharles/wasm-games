(() => {
  'use strict';

  const delegates = Object.freeze({
    blood: '/adapters/blood.js',
    duke3d: '/adapters/duke3d.js'
  });
  let delegate = null;
  let delegatePromise = null;

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = globalThis.WasmGameFramework.publicUrl(source);
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load Build-family adapter ${source}.`));
      document.head.appendChild(script);
    });
  }

  async function loadDelegate(context) {
    if (delegate) return delegate;
    if (delegatePromise) return delegatePromise;
    const source = delegates[context.variant];
    if (!source) throw new Error(`Unsupported Build-engine variant: ${context.variant}.`);
    delegatePromise = (async () => {
      await loadScript(source);
      const selected = globalThis.WasmGameAdapter;
      if (!selected || selected === familyAdapter || typeof selected.start !== 'function') {
        throw new Error(`${source} did not register a native engine adapter.`);
      }
      delegate = selected;
      globalThis.WasmGameAdapter = familyAdapter;
      return delegate;
    })();
    try { return await delegatePromise; }
    catch (error) {
      delegatePromise = null;
      throw error;
    }
  }

  // Both Emscripten builds expose the same input and file APIs. Keep the
  // browser-side state with this engine instance, independent of its profile.
  function createSession(ctx) {
    const status = document.documentElement.dataset;
    let engine;
    let generation = 0;
    let reloading = false;
    let retrySave = false;
    let commit = Promise.resolve();

    async function save() {
      const current = ++generation;
      status.buildSaveGeneration = String(current);
      status.buildSaveState = 'saving';
      try {
        ctx.persistence.markDirty();
        const committed = await ctx.persistence.save();
        if (committed !== true && (!Array.isArray(committed) || !committed.length ||
            !committed.every(value => value === true))) {
          throw new Error('Persistent storage is unavailable.');
        }
        status.buildSaveCommitted = String(current);
        if (current === generation) status.buildSaveState = 'saved';
        return true;
      } catch (error) {
        if (current === generation) status.buildSaveState = 'error';
        ctx.log('Could not store this save on the device. ' + (error?.message || error));
        return false;
      }
    }

    function saveNow() {
      commit = save();
      return commit;
    }

    function observeSaves(FS) {
      // IDBFS reads and owner-data mounts must never trigger another sync.
      // Native Duke closes an .esv. Blood closes .sav on first save, then
      // writes a temporary .sav_tmp and renames it over the previous slot.
      function changed(path) {
        if (!path || !/\.(?:esv|sav|cfg)$/i.test(path)) return;
        const absolute = path.startsWith('/') ? path : FS.cwd() + '/' + path;
        if (!absolute.startsWith(ctx.persistence.root + '/')) return;
        if (/\.cfg$/i.test(path)) ctx.persistence.markDirty();
        else void saveNow();
      }
      const close = FS.close;
      FS.close = function (stream) {
        const path = (stream.flags & 3) ? stream.path : null;
        const result = close.call(this, stream);
        changed(path);
        return result;
      };
      for (const method of ['rename', 'unlink']) {
        const perform = FS[method];
        if (!perform) continue;
        FS[method] = function (...args) {
          const result = perform.apply(this, args);
          changed(args[method === 'rename' ? 1 : 0]);
          return result;
        };
      }
    }

    // Module.SDL2 is private to these builds, outside the framework's
    // global SDL2 audio probe. Resume inside the original user gesture.
    function resumeAudio() {
      const audio = engine?.SDL2?.audioContext;
      if (reloading || !audio || !['suspended', 'interrupted'].includes(audio.state) || document.hidden) return;
      void audio.resume().catch(error => ctx.log('Could not resume audio. ' + error.message));
    }

    let target = 0, dynamic = false, reduced = false;
    let baseline = null, slow = 0, healthy = 0;
    let quality = null, nativeSamples = false, animationOnly = false;

    function detail(value) {
      if (reduced !== value) engine._Build_WasmSetReducedDetail?.(value ? 1 : 0);
      reduced = value;
      status.buildReducedDetail = String(value);
      slow = healthy = 0;
    }

    function preferences(values = ctx.preferences?.values?.() || {}) {
      if (!engine || reloading) return;
      const fps = Number(values.targetFps || 60);
      if (fps !== target) {
        target = fps;
        engine._Build_WasmSetFpsTarget?.(target);
        status.buildTargetFps = String(target);
        baseline = null;
        delete status.buildMeasuredFps;
      }
      if (dynamic !== (values.dynamicQuality === true)) slow = healthy = 0;
      dynamic = values.dynamicQuality === true;
      if (!dynamic && reduced) {
        if (nativeSamples) quality.setProfile(0);
        else detail(false);
      }
      status.buildReducedDetail = String(reduced);
      if (!quality && !animationOnly && engine._Build_WasmPresentedFrames && ctx.framework?.createQualityController) {
        quality = ctx.framework.createQualityController({
          profiles: ['full', 'reduced'], targetFps: target, sampleCount: 60,
          // Older shells sample animation callbacks only. Never allow those
          // callbacks to change native quality or masquerade as engine FPS.
          enabled: false,
          getFrameCount() {
            if (reloading || document.hidden || delegate.readEngineState(ctx) !== 'gameplay') {
              delete status.buildMeasuredFps;
              return null;
            }
            if (!nativeSamples) {
              nativeSamples = true;
              baseline = null;
              quality.setEnabled(dynamic);
              status.buildFpsSource = 'framework-native';
            }
            return engine._Build_WasmPresentedFrames() >>> 0;
          },
          onSample({ fps }) {
            if (!nativeSamples) {
              // Earlier shells schedule their next callback after onSample.
              // Stop them from the next telemetry tick, outside that callback.
              animationOnly = true;
              return;
            }
            status.buildMeasuredFps = fps.toFixed(1);
          },
          apply(profile) { if (!reloading) detail(profile === 'reduced'); }
        });
      }
      quality?.setEnabled(nativeSamples && dynamic);
      quality?.setTargetFps(engine._Build_WasmFpsTarget?.() || target);
    }

    function stopSampling() {
      quality?.stop();
      baseline = null;
      slow = healthy = 0;
      delete status.buildMeasuredFps;
    }

    // Count actual videoNextPage presentations. RAF callbacks can continue
    // running well above a capped renderer's frame rate.
    function sample(state) {
      if (!engine?._Build_WasmPresentedFrames || reloading) return;
      if (animationOnly && quality) {
        quality.stop();
        quality = null;
      }
      const fps = engine._Build_WasmFpsTarget();
      if (status.buildTargetFps !== String(fps)) delete status.buildMeasuredFps;
      status.buildTargetFps = String(fps);
      if (document.hidden || state !== 'gameplay') {
        stopSampling();
        return;
      }
      if (quality) {
        quality.setTargetFps(fps || target);
        quality.start();
        if (nativeSamples) return;
      }
      // The pinned pre-counter shell still needs the native fallback.
      status.buildFpsSource = 'adapter-native';
      const frames = engine._Build_WasmPresentedFrames() >>> 0;
      const now = performance.now();
      if (!baseline || baseline.fps !== fps || frames < baseline.frames || now - baseline.now > 2500) {
        baseline = { now, frames, fps };
        slow = healthy = 0;
        delete status.buildMeasuredFps;
        return;
      }
      if (now - baseline.now < 1000) return;
      const measured = ((frames - baseline.frames) >>> 0) * 1000 / (now - baseline.now);
      status.buildMeasuredFps = measured.toFixed(1);
      baseline = { now, frames, fps };
      if (!dynamic) return;
      // Require sustained slowdown and a longer recovery. Restoring at
      // 96% of target is reachable with the frame cap still enabled.
      const ratio = measured / (fps || target);
      slow = ratio < 0.84 ? slow + 1 : 0;
      healthy = ratio >= 0.96 ? healthy + 1 : 0;
      if (!reduced && slow >= 3) detail(true);
      if (reduced && healthy >= 6) detail(false);
    }

    // Indexed like Build_WasmControllerFrame's native scan table. A held
    // physical key must survive release of its matching controller action.
    const scanBits = new Map([0x11, 0x1f, 0x1e, 0x20, 0x39, 0x1d, 0x13, 0x1c,
      0x2a, 0x0f, 0x01, 0xc8, 0xd0, 0xcb, 0xcd, 0x10].map((scan, bit) => [scan, 1 << bit]));
    const keyboard = new Set();
    const open = 0x12; // Both games use E, outside the native controller mask.
    let padKeys = 0, padOpen = false, blocked = false;
    let remainderX = 0, remainderY = 0;

    function keyEvent(scan, pressed) {
      if (pressed) keyboard.add(scan);
      else keyboard.delete(scan);
      if (scan === open ? padOpen : padKeys & scanBits.get(scan)) return;
      engine._Build_WasmKeyEvent(scan, pressed ? 1 : 0);
    }

    function sendController(keys, use, dx, dy, buttons) {
      if (!engine?._Build_WasmControllerFrame) return;
      if (padOpen !== use && !keyboard.has(open)) engine._Build_WasmKeyEvent(open, use ? 1 : 0);
      padOpen = use;
      engine._Build_WasmControllerFrame(keys, dx, dy, buttons);
      const released = padKeys & ~keys;
      if (released) {
        for (const scan of keyboard) {
          if (released & scanBits.get(scan)) engine._Build_WasmKeyEvent(scan, 1);
        }
      }
      padKeys = keys;
    }

    function controllerFrame(detail, menu) {
      const actions = detail.actions || {};
      const held = name => Number(actions[name]) > 0.4;
      let keys = 0, buttons = 0;
      if (menu) {
        engine?._Build_WasmMove?.(0, 0);
        if (held('forward') || held('up')) keys |= 1 << 11;
        if (held('backward') || held('down')) keys |= 1 << 12;
        if (held('left')) keys |= 1 << 13;
        if (held('right')) keys |= 1 << 14;
        if (held('jump') || held('attack')) keys |= 1 << 7;
        if (held('crouch') || held('menu')) keys |= 1 << 10;
        // Confirming a difficulty must not also activate gameplay actions.
        blocked = held('attack') || held('jump') || held('altAttack');
        remainderX = remainderY = 0;
        sendController(keys, false, 0, 0, 0);
        return;
      }
      if (!held('attack') && !held('jump') && !held('altAttack')) blocked = false;
      if (engine?._Build_WasmMove) {
        const axis = (plus, minus) => Math.round(32767 * Math.max(-1, Math.min(1,
          (Number(actions[plus]) || 0) - (Number(actions[minus]) || 0))));
        engine._Build_WasmMove(axis('forward', 'backward'), axis('left', 'right'));
      } else {
        if (held('forward')) keys |= 1 << 0;
        if (held('backward')) keys |= 1 << 1;
        if (held('left')) keys |= 1 << 2;
        if (held('right')) keys |= 1 << 3;
      }
      if (!blocked && held('jump')) keys |= 1 << 4;
      if (held('crouch')) keys |= 1 << 5;
      if (held('weapon')) keys |= 1 << 7; // Use inventory.
      if (held('sprint')) keys |= 1 << 8;
      if (held('scoreboard')) keys |= 1 << 9;
      if (held('menu')) keys |= 1 << 10;
      if (held('melee')) keys |= 1 << 15;
      if (!blocked && held('attack')) buttons |= 1;
      if (!blocked && held('altAttack')) buttons |= 2;
      if (held('previousWeapon')) buttons |= 16;
      if (held('nextWeapon')) buttons |= 32;
      // Carry subpixel movement across frames, including slow analog motion
      // on high refresh rate monitors. The framework already applies deadzones.
      const scale = Math.max(0, Math.min(50, detail.deltaMs ?? 16));
      const x = remainderX + Number(actions.lookX || 0) * scale;
      const y = remainderY + Number(actions.lookY || 0) * scale;
      remainderX = x - Math.round(x);
      remainderY = y - Math.round(y);
      // The framework's X button maps to Use. Neither game reloads with R.
      sendController(keys, held('reload'), Math.round(x), Math.round(y), buttons);
    }

    function releaseController() {
      blocked = false;
      remainderX = remainderY = 0;
      engine?._Build_WasmMove?.(0, 0);
      sendController(0, false, 0, 0, 0);
    }

    function releaseInput() {
      for (const key of keyboard) keyEvent(key, false);
      releaseController();
    }

    function attach(module) {
      if (engine === module) return;
      engine = module;
      observeSaves(engine.FS);
      window.addEventListener('wasm-game-framework-user-gesture', resumeAudio);
    }

    function recovery(state, message) {
      reloading = true;
      stopSampling();
      ctx.showLauncher();
      ctx.setEngineState(state);
      ctx.setStatus(message, true);
      ctx.elements.play.textContent = 'Reload game';
    }

    async function exit(restart) {
      // Native shutdown has already cancelled the loop and closed the
      // configuration files. Keep the persistence manager alive until sync.
      reloading = true;
      stopSampling();
      ctx.showLauncher();
      ctx.elements.play.disabled = true;
      ctx.setStatus('Saving settings…');
      retrySave = !(await saveNow());
      if (!retrySave && restart) return location.reload();
      ctx.elements.play.disabled = false;
      ctx.elements.play.textContent = retrySave ? 'Retry save and reload' : 'Reload game';
      ctx.setStatus(retrySave ? 'Saving failed. Free up space and retry.' : 'Settings saved.', retrySave);
    }

    async function reload() {
      // Context loss queues a flush without going through exit(). Reuse
      // the exit retry path if that write failed before allowing a reload.
      const saved = await commit;
      if (retrySave || saved === false) return exit(true);
      location.reload();
    }

    return { attach, keyEvent, controllerFrame, releaseController, releaseInput, saveNow, exit, preferences, sample,
      recovery, reload, get requiresReload() { return reloading; } };
  }

  const familyAdapter = Object.freeze({
    async init(context) { return (await loadDelegate(context)).init?.(context, createSession(context)); },
    async start(context) {
      const adapter = await loadDelegate(context);
      try { return await adapter.start(context); }
      catch (error) {
        adapter.startFailed?.(context, error);
        throw error;
      }
    },
    readEngineState(context) { return delegate?.readEngineState?.(context) || 'launcher'; },
    readCaptureIntent(context) { return delegate?.readCaptureIntent?.(context) === true; },
    resize(detail, context) { return delegate?.resize?.(detail, context); },
    captureLost(detail, context) { return delegate?.captureLost?.(detail, context); },
    inputCaptureChanged(captured, context) { return delegate?.inputCaptureChanged?.(captured, context); },
    pointerMove(detail, event, context) { return delegate?.pointerMove?.(detail, event, context); },
    pointerButton(detail, event, context) { return delegate?.pointerButton?.(detail, event, context); },
    controllerFrame(detail, context) { return delegate?.controllerFrame?.(detail, context); },
    controllerChanged(detail, context) { return delegate?.controllerChanged?.(detail, context); },
    preferencesChanged(values, context) { return delegate?.preferencesChanged?.(values, context); },
    contextLost(event, context) { return delegate?.contextLost?.(event, context); },
    contextRestored(event, context) { return delegate?.contextRestored?.(event, context); }
  });

  globalThis.WasmGameAdapter = familyAdapter;
})();
