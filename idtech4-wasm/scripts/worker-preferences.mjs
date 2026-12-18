// Keep the native engine patches and pre-existing SABot source locks intact.
// Staging embeds this helper once in each prefixed dedicated worker.
function createNativePreferences(start) {
  let level = 2, player = '', ready = false, previous = null;
  const change = message => {
    const args = message.engineArguments || [];
    const spec = args.indexOf('com_machineSpec');
    if (spec > 0 && args[spec - 1] === '+set' && ['1', '2', '3'].includes(args[spec + 1])) {
      level = Number(args[spec + 1]);
    }
    if (message.playerName) player = message.playerName;
    if (!ready || failed || (previous?.level === level && previous.player === player)) return;
    runtime.idtech4PlayerName = player;
    if (!runtime._ID4WASM_BrowserPreferences?.(level)) {
      throw new Error('This game requires the matching native preferences build. Reload to update.');
    }
    previous = {level, player};
  };
  change(start);
  return {
    change,
    initialized() {
      ready = true;
      change({});
    }
  };
}

function bindGraphicsRecovery(canvas) {
  let flush, attached = 0, restoring = false, fatal = false;
  const changed = () => {
    const state = persistenceManager?.status?.();
    if (attached && state?.attached !== attached) throw new Error('Save storage was detached.');
    return state?.mounts.some(mount => mount.dirty || mount.lastError);
  };
  const save = async () => {
    // An interrupted startup can precede the first mount and native main.
    // Once mounted, a fulfilled save may still leave a newer revision dirty.
    for (let attempt = 0; attempt < 2; attempt++) {
      const result = await persistenceManager?.save();
      if (result === false || (Array.isArray(result) &&
          (result.length < attached || result.some(saved => saved !== true)))) {
        throw new Error('Save storage did not finish syncing.');
      }
      if (!changed()) return;
      if (fatal) break;
    }
    throw new Error('Save data changed during graphics recovery.');
  };
  const failedSave = error => {
    post('renderer-save-failed', error?.message || error);
    return false;
  };
  const lost = event => {
    event?.preventDefault?.();
    if (failed) return;
    failed = true;
    presentationClock?.stop();
    runtime?.d3ManagedNetwork?.closeAll();
    post('renderer-lost');
    attached = persistenceManager?.status?.().attached || 0;
    // Keep the existing restart gate closed through a single follow-up.
    flush = save().then(() => {
      if (changed()) throw new Error('Save data changed before confirmation.');
      post('renderer-saved');
      return true;
    }).catch(failedSave);
  };
  const restored = () => {
    if (!flush || restoring) return;
    restoring = true;
    void flush.then(saved => {
      if (!saved || fatal) return;
      // After confirmation the user may restart at any time. Never start
      // another write behind that open gate or discard a late revision.
      if (changed()) throw new Error('Save data changed while waiting for graphics.');
      post('renderer-restored');
    }).catch(failedSave);
  };
  canvas?.addEventListener?.('webglcontextlost', lost, {once: true});
  canvas?.addEventListener?.('webglcontextrestored', restored, {once: true});
  return {lost, restored, onFatal() { fatal = true; }};
}

export function stageWorkerPreferences(name, source) {
  const insert = (before, after) => {
    if (source.split(before).length !== 2) throw new Error(`${name}: unexpected worker integration point: ${before}`);
    source = source.replace(before, () => after);
  };
  insert('function post(type, text, extra) {', `function post(type, text, extra) {
  if (type === 'error') graphicsRecovery?.onFatal();`);
  insert('let presentationClock;', `${createNativePreferences.toString()}
${bindGraphicsRecovery.toString()}
let presentationClock, nativePreferences, graphicsRecovery;
self.onmessageerror = () => {
  failed = true;
  post('error', 'The game could not read a worker message. Reload to try again.');
};`);
  // Register on the genuine OffscreenCanvas before SDL installs its DOM shims.
  insert('started = true;', `started = true;
  nativePreferences = createNativePreferences(message);
  graphicsRecovery = bindGraphicsRecovery(message.canvas);`);
  insert('runtime.callMain(nativeArguments);', `if (failed) return;
          runtime.callMain(nativeArguments);
          nativePreferences.initialized();`);
  insert("if (message.type === 'preferences') {", `if (message.type === 'renderer-lost') return graphicsRecovery?.lost();
  if (message.type === 'renderer-restored') return graphicsRecovery?.restored();
  if (message.type === 'preferences') {
    nativePreferences?.change(message);`);
  return source;
}
