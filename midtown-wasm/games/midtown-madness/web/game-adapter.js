// Open1560 drives the SDL canvas and the complete single-player menu loop.
(() => {
  'use strict';
  const base = new URL('.', document.currentScript.src);
  const url = path => new URL(path, base).href;
  let ctx, runtime, saves, session, state = 'launcher';
  function issue(message) {
    if (state === 'crashed') return;
    state = 'crashed';
    ctx.setStatus(message, true);
    ctx.setEngineState(state);
  }
  function pointerInput(canvas) {
    // Keep button edges on separate frames. The original widgets inspect
    // the final button state once per frame, even on very short clicks.
    const pending = [];
    let held = 0, x = 0.5, y = 0.5;
    function add(buttons) {
      const edge = buttons !== held;
      held = buttons;
      const sample = [x, y, buttons];
      if (!edge && pending.length) pending[pending.length - 1] = sample;
      else pending.push(sample);
      if (pending.length > 32) pending.splice(0, pending.length - 1);
    }
    function update(event) {
      if (!event.isPrimary) return;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      x = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
      y = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
      if (event.type === 'pointerdown') {
        canvas.focus({preventScroll:true});
        canvas.setPointerCapture(event.pointerId);
      }
      add(event.buttons & 7);
    }
    function reset() {
      pending.length = 0;
      if (held) add(0);
      else pending.push([x, y, 0]);
    }
    for (const type of ['pointerdown','pointermove','pointerup']) canvas.addEventListener(type, update);
    canvas.addEventListener('pointercancel', reset);
    canvas.addEventListener('lostpointercapture', () => { if (held) reset(); });
    window.addEventListener('blur', reset);
    return () => pending.shift();
  }
  function preferencesChanged(values) {
    if (runtime) runtime.mm1TargetFps = [30, 60, 120].includes(values.targetFps) ? values.targetFps : 60;
  }
  function frame(driving) {
    if (state === 'crashed') return;
    const next = driving ? 'gameplay' : 'menu';
    if (state === next) return;
    state = next;
    ctx.showRuntime(state);
    ctx.elements.canvas.focus({preventScroll:true});
    saves.markDirty();
  }
  async function archives(FS) {
    const response = await fetch(url('wasm-game-data.json'));
    if (!response.ok) throw Error('The Chicago archive list is unavailable.');
    const {files} = await response.json();
    const paths = {core:'CORE.AR', patch:'1560.ar', audio:'AUDIO.AR', ui:'UI.AR'};
    if (files.length !== 4 || new Set(files.map(f=>f.key)).size !== 4 ||
        files.some(f=>paths[f.key] !== f.name)) throw Error('Unexpected Chicago archive list.');
    FS.mkdir('/archives');
    // Steam already caches the downloads. Read and validate one at a time
    // to bound temporary memory and keep assets outside the driver mount.
    await ctx.dataClient.load({async load(read) {
      for (const [i, file] of files.entries()) {
        ctx.setLoading('Loading Chicago…', file.name, 10 + i * 18);
        const blob = await read(file);
        if (blob.size !== file.size) throw Error(file.name + ' is incomplete. Update Midtown Madness.');
        const data = new Uint8Array(await blob.arrayBuffer());
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
        if (Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('') !== file.sha256)
          throw Error(file.name + ' has changed. Update Midtown Madness.');
        FS.writeFile('/archives/' + file.name, data, {canOwn:true, mode:0o444});
      }
    }});
  }
  async function done(code) {
    if (state === 'crashed' || state === 'debrief') return;
    if (code) return issue('Midtown Madness exited with code ' + code);
    state = 'debrief';
    ctx.setEngineState(state);
    try {
      if (await saves.save()) location.reload();
      else issue('Unable to save driver progress. Check browser storage.');
    } catch (error) { issue(error.message); }
  }
  function trap(error) {
    if (error instanceof WebAssembly.RuntimeError && /midtown\.(wasm|mjs)/.test(error.stack || ''))
      issue('Midtown Madness stopped. Reload to return to the driver menu.');
  }
  async function launch(context) {
    ctx = context;
    state = 'loading';
    ctx.showLoading();
    ctx.setLoading('Starting Midtown Madness…', '', 5);
    const canvas = ctx.elements.canvas;
    const {default:create} = await import(url('midtown.mjs'));
    runtime = await create({
      noInitialRun:true, noExitRuntime:true, canvas, locateFile:url, print:ctx.log, printErr:ctx.log,
      mm1ReadPointer:pointerInput(canvas), mm1OnFrame:frame, mm1Done:done, onExit:done,
      onAbort() { issue('Open1560 stopped. Reload Midtown Madness to restart.'); },
    });
    preferencesChanged(ctx.preferences.values());
    const FS = runtime.FS;
    await archives(FS);
    ctx.setLoading('Restoring driver profiles…', '', 90);
    saves = await ctx.persistence.attach(FS);
    FS.chdir(ctx.persistence.root);
    if (!FS.analyzePath('players').exists) FS.mkdir('players');
    canvas.setAttribute('aria-label','Midtown Madness · Chicago');
    canvas.addEventListener('contextmenu',event=>event.preventDefault());
    // The engine switches from 640x480 menus to a widescreen city.
    // Track its back buffer without ever rescaling the software renderer.
    let aspect;
    const fitGame = () => {
      if (!canvas.width || !canvas.height || aspect === canvas.width / canvas.height) return;
      aspect = canvas.width / canvas.height;
      ctx.shell.setDisplay({displayMode:null, aspect, fit:'contain'});
    };
    new MutationObserver(fitGame).observe(canvas, {attributes:true, attributeFilter:['width','height']});
    fitGame();
    ctx.showRuntime('loading');
    canvas.focus();
    // Asyncify resumes the engine after the launch promise resolves.
    window.addEventListener('error', event=>trap(event.error));
    window.addEventListener('unhandledrejection', event=>trap(event.reason));
    runtime.callMain(['-mousemode','2','-adir','/archives','-archives','1560.ar|AUDIO.AR|CORE.AR|UI.AR','-sync']);
  }
  globalThis.WasmGameAdapter = Object.freeze({
    start(context) { return session ||= launch(context); },
    readEngineState() { return state; },
    preferencesChanged,
    resize() { /* The SDL software renderer owns the original display modes. */ },
    contextLost() { if (runtime) issue('The display was lost. Reload to return to the driver menu.'); }
  });
})();
