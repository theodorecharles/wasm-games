/* global WasmGameFramework */
'use strict';

(() => {
  const archiveNames = Object.freeze({
    nolf: 'NOLF.REZ', nolf2: 'NOLF2.REZ', nolfgoty: 'NOLFGOTY.REZ',
    nolfu003: 'nolfu003.rez', nolfcres003: 'NOLFCRES003.REZ'
  });
  const menus = new Set(['menu', 'paused', 'debrief']);
  const asset = name => WasmGameFramework.publicUrl('/' + name);
  let session;
  const keyStorage = 'nolf-wasm.viewer.keys.v1';
  const defaults = ['KeyW', 'KeyS', 'KeyD', 'KeyA'];
  // Letter codes only. E activates and C descends. Leave menu, save and modifier keys alone.
  const letters = Array.from('ABDFGHIJKLMNOPQRSTUVWXYZ', letter => 'Key' + letter);
  let bindings, settingsPanel;

  function readBindings() {
    let saved;
    try { saved = JSON.parse(globalThis.localStorage.getItem(keyStorage)); } catch (_) {}
    if (!Array.isArray(saved) || saved.length !== defaults.length) return defaults.slice();
    // Keep nonconflicting legacy directions even if the viewer previously used E or C.
    const unique = saved.map((code, i) => letters.includes(code) && saved.indexOf(code) === i ? code : null);
    return unique.map((code, i) => {
      if (code) return code;
      const replacement = [defaults[i], ...defaults].find(key => !unique.includes(key));
      unique[i] = replacement;
      return replacement;
    });
  }

  function init(ctx) {
    bindings ??= readBindings();
    const doc = ctx.elements?.form?.ownerDocument;
    const settings = doc?.getElementById('advanced-settings');
    if (!settings || settings === settingsPanel) return;
    settingsPanel = settings;
    const selects = ['Forward', 'Back', 'Right', 'Left'].map((label, i) => {
      const row = doc.createElement('label');
      row.textContent = label + ' ';
      const select = doc.createElement('select');
      for (const code of letters) {
        const option = doc.createElement('option');
        option.value = code;
        option.textContent = code.slice(3);
        select.appendChild(option);
      }
      select.value = bindings[i];
      select.addEventListener('change', () => {
        const code = select.value;
        if (!letters.includes(code) || session) {
          select.value = bindings[i];
          return;
        }
        const other = bindings.indexOf(code);
        if (other >= 0) selects[other].value = bindings[other] = bindings[i];
        bindings[i] = code;
        try { globalThis.localStorage.setItem(keyStorage, JSON.stringify(bindings)); }
        catch (_) { ctx.setStatus?.('Keyboard settings apply to this session only.', true); }
      });
      row.appendChild(select);
      settings.appendChild(row);
      return select;
    });
  }

  function stop(run, reason) {
    if (session !== run || run.error) return;
    run.error = reason instanceof Error ? reason : new Error(String(reason || 'The development preview stopped.'));
    const client = run.client;
    run.client = null;
    try { client?.dispose(); } catch (error) { run.ctx.log(String(error)); }
    run.notice?.clear();
    run.ctx.persistence.discard?.();
    if (run.running) {
      const message = run.error.message.slice(0, 320);
      run.ctx.log(message);
      run.ctx.setEngineState('crashed', { message });
    }
  }

  function check(run) {
    if (run.error) throw run.error;
  }

  function call(name, detail) {
    const run = session;
    if (!run?.client) return;
    try { return run.client[name](detail); }
    catch (error) { stop(run, error); }
  }

  function readEngineState() {
    const state = call('state');
    if (session?.error) return 'crashed';
    return state || (session ? 'loading' : 'launcher');
  }

  function menuPointer(name, detail) {
    if (!detail.captured && menus.has(readEngineState())) call(name, detail);
  }

  async function start(ctx) {
    if (session) throw new Error('The preview is already starting or running.');
    const run = { ctx, client: null, notice: null, error: null, running: false };
    session = run;
    const abort = reason => stop(run, reason);
    try {
      ctx.showLoading();
      ctx.setLoading('Checking the GOTY archives…', '', 10);
      const status = await ctx.dataClient.status();
      const files = Object.keys(archiveNames).map(key => status.files?.find(entry => entry.key === key));
      if (!status.ready || files.some(file => !file?.valid)) {
        throw new Error('Install the five required NOLF GOTY archives.');
      }
      const [{ default: createCampaign }, runtime, { createPreview }] = await Promise.all([
        import(asset('nolf-campaign.mjs')), import(asset('lith-browser.mjs')), import(asset('client.mjs'))
      ]);
      run.notice = runtime.saveNotice(ctx);
      const module = await createCampaign({
        noInitialRun: true, locateFile: asset, print: ctx.log, printErr: ctx.log, onAbort: abort
      });
      check(run);
      ctx.setLoading('Indexing NOLF archives…', '', 55);
      await runtime.mountArchives({
        module, ctx, files, status, archiveNames, asset, host: globalThis, limit: 64, onReadError: abort
      });
      check(run);
      ctx.setLoading('Restoring saved progress…', '', 80);
      // A failed initial population must abort this launch, never flush an empty filesystem.
      const persistence = await ctx.persistence.attach(module.FS, {
        onError(error) {
          if (run.client) run.notice.error(error, () => run.client?.retrySave());
        },
        onStatus(status) {
          if (run.client && status.lastSavedAt && !status.dirty && !status.lastError) run.notice.clear();
        }
      });
      check(run);
      // A single mount reports a boolean save result. The manager returns an array.
      const client = createPreview({ module, ctx, host: globalThis, notice: run.notice,
        persistence, bindings: (bindings ?? readBindings()).slice() });
      if (run.error) {
        client.dispose();
        throw run.error;
      }
      run.client = client;
      await client.start();
      check(run);
      run.running = true;
    } catch (error) {
      stop(run, error);
      session = null;
      throw run.error;
    }
  }

  globalThis.WasmGameAdapter = Object.freeze({
    init,
    start,
    readEngineState,
    readCaptureIntent() { return call('captureIntent') === true; },
    preferencesChanged(values) { call('preferencesChanged', values); },
    pointerMove(detail) { menuPointer('pointerMove', detail); },
    pointerButton(detail) { menuPointer('pointerButton', detail); },
    captureLost() { call('captureLost'); },
    // Controls consume the framework CustomEvents. These callbacks update prompts only.
    controllerFrame(detail) { call('controllerFrame', detail); },
    controllerChanged(detail) { call('controllerChanged', detail); }
  });
})();
