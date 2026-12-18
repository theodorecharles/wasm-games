/* global WasmGameFramework */
'use strict';

(() => {
  const states = ['launcher', 'menu', 'loading', 'gameplay', 'paused', 'debrief', 'crashed'];
  const archiveNames = {
    nolf:'NOLF.REZ', nolf2:'NOLF2.REZ', nolfgoty:'NOLFGOTY.REZ',
    nolfu003:'nolfu003.rez', nolfcres003:'NOLFCRES003.REZ'
  };
  const asset = name => WasmGameFramework.publicUrl('/' + name);
  const held = new Set();
  let engine, ctx;
  let savePtr = 0;
  let padMove = 0, padButtons = 0;
  let failed = false, pointerDown = false;
  let previous, lastFrame;
  let image, canvas2d;
  let dirty = false, notice, latched = 0, padLatch = 0;
  let targetFps = 60, nextFrame = 0;
  const movement = ['KeyW','KeyS','KeyD','KeyA'];

  function nativeState() {
    if (failed) return 'crashed';
    return engine ? (states[engine._lith_host_state()] || 'crashed') : 'launcher';
  }

  function fail(reason) {
    if (failed) return;
    failed = true;
    try { clearInput(); } catch (_) {}
    const message = String(reason?.message || reason || 'The viewer stopped unexpectedly.').slice(0,320);
    ctx.log(message);
    ctx.setEngineState('crashed',{message});
  }

  function guarded(callback) {
    return (...args) => {
      if (failed) return;
      try { return callback(...args); } catch (error) { fail(error); }
    };
  }

  function preferencesChanged(values) {
    targetFps = [30,60,120].includes(Number(values?.targetFps)) ? Number(values.targetFps) : 60;
    nextFrame = 0;
    engine?._lith_set_detail(values?.qualityProfile === 'fast' ? 1 : 0);
    dirty = true;
  }

  function configureKeys(context) {
    const doc = context.elements.form?.ownerDocument;
    const settings = doc?.getElementById('advanced-settings');
    if (!settings) return;
    const storageKey = 'nolf-wasm.viewer.keys.v1';
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey));
      if (Array.isArray(saved) && saved.length === 4 && new Set(saved).size === 4 &&
          saved.every(key => /^Key[A-Z]$/.test(key))) movement.splice(0,4,...saved);
    } catch (_) {}
    const selects = ['Forward','Back','Right','Left'].map((label,index) => {
      const row = doc.createElement('label');
      row.textContent = label+' ';
      const select = doc.createElement('select');
      for (const letter of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') select.add(new Option(letter,'Key'+letter));
      select.value = movement[index];
      select.addEventListener('change',() => {
        const previous = movement.indexOf(select.value);
        if (previous >= 0) selects[previous].value = movement[previous] = movement[index];
        movement[index] = select.value;
        try { localStorage.setItem(storageKey,JSON.stringify(movement)); }
        catch (_) { context.setStatus('Keyboard settings apply to this session only.',true); }
      });
      row.appendChild(select);
      settings.appendChild(row);
      return select;
    });
  }

  function clearInput() {
    latched = padLatch = 0;
    held.clear();
    padMove = padButtons = 0;
    pointerDown = false;
    engine?._lith_host_set_controls(0);
  }

  function syncControls() {
    if (nativeState() !== 'gameplay') return;
    let flags = padMove | latched | padLatch;
    for (const key of held) flags |= direction(key);
    if (held.has('ShiftLeft') || held.has('ShiftRight')) flags |= 512;
    engine._lith_host_set_controls(flags);
  }

  function direction(code) {
    const index = movement.indexOf(code);
    if (index >= 0) return 1 << index;
    return {ArrowUp:1,ArrowDown:2,ArrowRight:4,ArrowLeft:8}[code] || 0;
  }

  async function flush() {
    try { await ctx.persistence.save(); notice.clear(); }
    catch (error) { notice.error(error,flush); }
  }

  function change(action, event) {
    if (!engine || failed) return;
    const serial = engine._lith_host_save_serial();
    const errors = engine._lith_host_save_errors();
    action();
    dirty = true;
    const state = nativeState();
    if (state !== previous) {
      const isGesture = event?.type === 'keydown' && !event.repeat;
      previous = state;
      held.clear();
      latched = padLatch = padMove = 0;
      engine._lith_host_set_controls(0);
      ctx.setEngineState(state, state === 'gameplay' && isGesture ? {capture:true, event} : undefined);
    }
    if (serial !== engine._lith_host_save_serial()) {
      ctx.persistence.markDirty();
      void flush();
    } else if (errors !== engine._lith_host_save_errors()) {
      notice.error('The previous view was preserved.',guarded(() => change(() => engine._lith_host_save(savePtr))));
    }
  }

  function keydown(event) {
    if (!engine || failed || event.ctrlKey || event.metaKey || event.altKey ||
        event.isComposing || event.target !== ctx.elements.canvas) return;
    const playing = nativeState() === 'gameplay';
    const code = event.code;
    if (['Escape','Backspace','Enter','Space','F6','F9'].includes(code)) {
      event.preventDefault();
      if (event.repeat) return;
      if (code === 'Escape' || code === 'Backspace') change(() => engine._lith_host_back(), event);
      else if (code === 'F6') change(() => engine._lith_host_save(savePtr), event);
      else if (code === 'F9') change(() => engine._lith_host_load(savePtr), event);
      else if (!playing) change(() => engine._lith_host_confirm(), event);
      return;
    }
    if (!direction(code) && code !== 'ShiftLeft' && code !== 'ShiftRight') return;
    event.preventDefault();
    if (playing) {
      if (!held.has(code) && !event.repeat) latched |= direction(code);
      held.add(code);
      syncControls();
    } else if (direction(code) === 1) change(() => engine._lith_host_menu_move(-1));
    else if (direction(code) === 2) change(() => engine._lith_host_menu_move(1));
  }

  function controllerFrame({actions, deltaMs}) {
    if (!engine || failed || !actions) return;
    const playing = nativeState() === 'gameplay';
    const bit = (key, position) => actions[key] > .25 ? 1 << position : 0;
    const keys = bit('forward',0) | bit('backward',1) | bit('right',2) | bit('left',3) |
      bit('jump',4) | bit('crouch',5) | bit('menu',6) | bit('sprint',9);
    const edges = keys & ~padButtons;
    padButtons = keys;
    if (edges & 64 || !playing && (edges & 32)) change(() => engine._lith_host_back());
    else if (playing) {
      padLatch |= edges & 15;
      padMove = keys & 527;
      syncControls();
      const rate = Math.min(50, Math.max(0, deltaMs || 0)) * .0025;
      engine._lith_host_look((actions.lookX || 0)*rate, -(actions.lookY || 0)*rate);
    } else if (edges & 16) change(() => engine._lith_host_confirm());
    else if (edges & 3) change(() => engine._lith_host_menu_move(edges & 1 ? -1 : 1));
  }

  const frame = guarded(time => {
    if (!engine) return;
    if (time + 1 < nextFrame) { requestAnimationFrame(frame); return; }
    const period = 1000/targetFps;
    if (!nextFrame || time-nextFrame >= period) nextFrame = time;
    nextFrame += period;
    const elapsed = lastFrame === undefined ? 0 : Math.max(0, (time - lastFrame)/1000);
    lastFrame = time;
    if (nativeState() === 'gameplay') {
      engine._lith_host_tick(elapsed);
      if (elapsed && (latched || padLatch)) { latched = padLatch = 0; syncControls(); }
      dirty = true;
    }
    if (dirty) {
      engine._lith_present();
      const ptr = engine._lith_frame();
      image.data.set(engine.HEAPU8.subarray(ptr, ptr + image.data.length));
      canvas2d.putImageData(image, 0, 0);
      dirty = false;
    }
    requestAnimationFrame(frame);
  });

  async function start(context) {
    ctx = context;
    failed = false;
    lastFrame = undefined;
    ctx.showLoading();
    ctx.setLoading('Checking the GOTY archives…', '', 10);
    try {
      const status = await ctx.dataClient.status();
      const required = Object.keys(archiveNames).map(key => status.files.find(file => file.key === key));
      if (!status.ready || required.some(file => !file?.valid))
        throw new Error('Install the five required NOLF GOTY archives.');
      const [{default:createGame},runtime] = await Promise.all([
        import(asset('nolf-game.mjs')), import(asset('lith-browser.mjs'))
      ]);
      notice = runtime.saveNotice(ctx);
      const module = await createGame({
        noInitialRun:true, locateFile:asset, print:ctx.log, printErr:ctx.log,
        onAbort:fail
      });
      ctx.setLoading('Indexing NOLF archives…', '', 60);
      await runtime.mountArchives({module,ctx,files:required,status,archiveNames,asset,host:globalThis,limit:64});
      await ctx.persistence.attach(module.FS,{
        onError(error) { if (engine) notice.error(error,flush); },
        onStatus(status) { if (status.lastSavedAt && !status.dirty && !status.lastError) notice.clear(); }
      });
      const dir = module.stringToNewUTF8('/game');
      try {
        if (!module._lith_host_init(dir)) throw new Error('NOLF could not read the GOTY mission data.');
      } finally { module._free(dir); }
      savePtr = module.stringToNewUTF8(ctx.persistence.root + '/explore.view');
      module._lith_host_set_save_path(savePtr);
      const canvas = ctx.elements.canvas;
      canvas.width = module._lith_host_frame_width();
      canvas.height = module._lith_host_frame_height();
      canvas2d = canvas.getContext('2d', {alpha:false});
      if (!canvas2d) throw new Error('NOLF needs a two-dimensional presentation canvas.');
      image = canvas2d.createImageData(canvas.width,canvas.height);
      engine = module;
      preferencesChanged(ctx.preferences?.values?.());
      dirty = true;
      previous = nativeState();
      ctx.showRuntime(previous);
      canvas.focus();
      requestAnimationFrame(frame);
    } catch (error) {
      engine = null;
      failed = true;
      ctx.persistence.discard?.();
      throw error;
    }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    init(context) {
      configureKeys(context);
      context.elements.canvas.addEventListener('keydown', guarded(keydown));
      window.addEventListener('keyup', guarded(event => { if (held.delete(event.code)) syncControls(); }));
      window.addEventListener('blur', guarded(clearInput));
      window.addEventListener('pointercancel', () => { pointerDown = false; });
    },
    start,
    readEngineState: nativeState,
    readCaptureIntent: () => nativeState() === 'gameplay',
    preferencesChanged: guarded(preferencesChanged),
    pointerMove: guarded(detail => {
      if (!engine || failed) return;
      if (detail.captured && nativeState() === 'gameplay')
        engine._lith_host_look(detail.movementX * .004, -detail.movementY * .004);
      else if (detail.inside !== false && engine._lith_host_menu_point(detail.x,detail.y)) dirty = true;
    }),
    pointerButton: guarded(detail => {
      if (!engine || failed || detail.button !== 0) return;
      const hit = detail.inside !== false && engine._lith_host_menu_point(detail.x,detail.y);
      if (detail.pressed) pointerDown = Boolean(hit);
      else {
        if (pointerDown && hit) change(() => engine._lith_host_confirm());
        pointerDown = false;
      }
    }),
    controllerFrame: guarded(controllerFrame),
    controllerChanged: guarded(detail => {
      if (detail.activeIndex == null || detail.selection === 'disabled') {
        padLatch = padMove = padButtons = 0;
        syncControls();
      }
    }),
    captureLost: guarded(() => {
      clearInput();
      if (nativeState() === 'gameplay') change(() => engine._lith_host_back());
    })
  });
})();
