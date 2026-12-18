#!/usr/bin/env node
'use strict';

// Exercise the packaged Emscripten FS and SDL binding without calling DOSBox
// main. Only synthetic bytes are mounted. By default use a Map at the syncfs
// boundary. DOSBOX_TEST_INDEXEDDB=1 adds linked IDBFS with fake-indexeddb in
// this process, so neither test touches a browser profile.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const vm = require('node:vm');
const web = path.resolve(process.argv[2] || path.join(__dirname, '../web/dist'));
const framework = require(path.join(process.env.WASM_FRAMEWORK_DIR || path.resolve(__dirname, '../../..', 'wasm-game-framework'),
  'dist/wasm-game-framework.js'));
const loader = path.resolve(process.argv[3] || path.join(web, 'dosbox.js'));
const engine = require(loader);
const wasmBinary = fs.readFileSync(process.argv[4] || path.join(web, 'dosbox.wasm'));
const games = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game.json'), 'utf8'));
const policies = JSON.parse(fs.readFileSync(path.join(web, 'wasm-game-data.json'), 'utf8'));
const source = fs.readFileSync(path.join(web, 'game-adapter.js'), 'utf8');
const guest = '/dosbox-session';
const read = (FS, name) => FS.readFile(name, { encoding: 'utf8' });
const config = '.dosbox/dosbox-0.74-3.conf';
const homeConfig = '[joystick]\njoysticktype=auto\n[cpu]\ncycles=3000\n';

function element() {
  return { style: {}, children: [], addEventListener() {}, setAttribute(k, v) { this[k] = v; }, focus() {},
    appendChild(child) { this.children.push(child); } };
}

async function session(variant, stored, base) {
  const root = games.persistence.root.replace('{variant}', variant);
  const audio = { state: 'running', resume() { this.state = 'running'; } };
  const instance = await engine({ noInitialRun: true, wasmBinary, dosboxAudioContext: audio });
  audio.state = 'suspended';
  await instance.resumeDosBoxAudio();
  assert.equal(audio.state, 'running', 'loader must resume the same private SDL audio context');
  const { FS } = instance;
  const put = (name, bytes) => {
    FS.mkdirTree(path.posix.dirname(name));
    FS.writeFile(name, bytes);
  };
  const sync = FS.syncfs.bind(FS);
  let fail = false, restores = 0;
  FS.syncfs = (populate, complete) => {
    if (populate) {
      const error = ++restores === 1 ? new Error('restore interrupted') : null;
      // Fail one completion while the original IDBFS mount is still present.
      if (!stored) return sync(true, result => complete(result || error));
      if (error) return complete(error);
      for (const [name, bytes] of stored) put(root + '/' + name, bytes);
    } else {
      assert.equal(restores, 2, 'a failed restore cannot flush the incomplete drive');
      if (typeof fail === 'function') return fail(complete);
      if (fail) return complete(new Error('synthetic storage quota'));
      if (!stored) return sync(false, complete);
      const snapshot = new Map();
      const visit = dir => {
        for (const entry of FS.readdir(dir).filter(e => e !== '.' && e !== '..')) {
          const name = dir + '/' + entry;
          if (FS.isDir(FS.stat(name).mode)) visit(name);
          else snapshot.set(name.slice(root.length + 1), read(FS, name));
        }
      };
      visit(root);
      stored.clear();
      for (const entry of snapshot) stored.set(...entry);
    }
    complete();
  };
  let moduleOptions;
  const document = {
    createElement: element, addEventListener() {}, head: { appendChild(script) { script.onload(); } }
  };
  const sandbox = {
    document, addEventListener() {}, setTimeout() {}, WasmGameFramework: { publicUrl: p => p },
    fetch: async url => ({ ok: true, json: () => policies,
      text: () => fs.readFileSync(path.join(web, url), 'utf8') }),
    createDosBoxModule: async options => {
      moduleOptions = options;
      return {
        FS, ccall(name, _, types, args) {
          assert.equal(name, 'DOSBox_WasmSetHome');
          assert.equal(args[0], guest);
        },
        callMain() { throw 'unwind'; }, // Never execute a guest or the native loop.
        _DOSBox_WasmCanvasWidth: () => 640, _DOSBox_WasmCanvasHeight: () => 400
      };
    }
  };
  vm.runInNewContext(source, sandbox);
  const adapter = sandbox.WasmGameAdapter;
  const persistence = framework.createPersistenceManager({
    root, namespace: variant, intervalMs: 0, requestDurability: false,
    onStatus: detail => adapter.persistenceChanged(detail)
  });
  const runtime = element();
  const context = {
    variant, persistence, config: games.variants[variant], elements: { canvas: element(), runtime },
    framework: { ...framework, createOwnerDataSet: policy => policy },
    dataClient: { load: policy => policy.files.map(({ mountName }) => ({
      mountName, file: new File([base], mountName)
    })) },
    preferences: { values: () => ({}) }, shell: { resumeAudio() {}, setDisplay() {} },
    setEngineState() {}, showRuntime() {}, log() {}, setLoading() {}
  };
  await adapter.init(context);
  await assert.rejects(adapter.start(context), /restore interrupted/);
  assert.equal(adapter.readEngineState(), 'launcher');
  assert.equal(persistence.status().attached, 0);
  await adapter.start(context);
  assert.equal(restores, 2);
  assert.equal(persistence.status().attached, 1);
  assert.equal(adapter.readEngineState(), 'menu');
  const status = runtime.children[0].children.at(-1);
  return { FS, status, persistence, failSync(value) { fail = value; }, abort: () => moduleOptions.onAbort('fixture') };
}

async function checkGtaSwap(variant) {
  const swap = 'game/GTADOS/ASJHAMUU.SWP';
  const flags = 0x8242; // O_LARGEFILE | O_TRUNC | O_RDWR | O_CREAT
  const stored = new Map([['game/GTADOS/DIG.INI', 'device']]);
  const run = await session(variant, stored, 'base');
  const { FS, persistence, status } = run;
  const file = name => guest + '/' + name;
  const write = (stream, text) => FS.write(stream, Buffer.from(text), 0, text.length, 0);
  const open = FS.open(file(swap), flags);
  assert.equal(open.flags, 32834);
  if (variant !== 'gta') {
    assert.match(status.textContent, /Finish the save/, 'same path in another game must still warn');
    FS.close(open);
    await persistence.save();
    assert.equal(stored.get(swap), '');
    run.abort();
    return;
  }
  assert.ok(status.hidden, 'empty DOS extender swap alone must not show an unfinished DOS save');
  assert.equal(status['data-dos-empty-gta-swaps'], '1');
  for (const path of [
    'GTADOS/DIG.INI', 'GTADOS/STARTUP.INI', 'GTADOS/TEMP.INI', 'GTADATA/CONFIG.INI',
    'GTADATA/PLAYER_A.DAT', 'GTADATA/1.REP', 'GTADATA/REPLAY.REP', 'GTADOS/OTHER.LOG',
    'GTADOS/GTA.LOG', 'GTADOS/OTHERAAA.SWP', 'GTADOS/ASJHAMUU.SWP.BAK', 'GTADATA/ASJHAMUU.SWP'
  ]) {
    const name = 'game/' + path;
    const previous = stored.get(name);
    const stream = FS.open(file(name), flags);
    assert.match(status.textContent, /Finish the save/, name);
    write(stream, 'partial');
    await persistence.save();
    assert.equal(stored.get(name), previous, 'partial write must stay private');
    assert.equal(stored.has(swap), false, 'keep even a swap private until close');
    assert.match(status.textContent, /Finish the save/);
    const bytes = path.endsWith('.REP') ? '012345678901234567890123' : 'complete';
    write(stream, bytes);
    FS.close(stream);
    assert.equal(status.textContent, 'Saving…', 'sync in progress must stay visible');
    if (path === 'GTADOS/DIG.INI') {
      run.failSync(true);
      await assert.rejects(persistence.save(), /quota/);
      assert.match(status.textContent, /sync failed/);
      assert.equal(stored.get(name), previous);
      run.failSync(false);
    }
    await persistence.save();
    assert.equal(stored.get(name), bytes);
    assert.ok(status.hidden, 'the empty swap cannot keep an acknowledged save busy');
  }
  write(open, 'bytes');
  assert.equal(status['data-dos-empty-gta-swaps'], '0');
  assert.match(status.textContent, /Finish the save/, 'first byte makes a swap an ordinary pending write');
  FS.close(open);
  await persistence.save();
  assert.equal(stored.get(swap), 'bytes');
  const existing = FS.open(file(swap), flags);
  assert.match(status.textContent, /Finish the save/, 'do not exempt nonempty prior files');
  write(existing, 'bytes');
  FS.close(existing);
  await persistence.save();
  const lower = file('game/GTADOS/asjhamuu.swp');
  const other = FS.open(lower, 'w');
  assert.match(status.textContent, /Finish the save/, 'unrelated flags must warn');
  FS.close(other);
  await persistence.save();
  const alias = FS.open(lower, flags);
  assert.ok(status.hidden);
  FS.rename(lower, file('game/GTADOS/PROFILE.SAV'));
  assert.match(status.textContent, /Finish the save/, 'renamed file is a save again');
  write(alias, 'transfer');
  FS.close(alias);
  await persistence.save();
  assert.equal(stored.get('game/GTADOS/PROFILE.SAV'), 'transfer');
  run.abort();
  const next = await session(variant, stored, 'base');
  for (const name of ['GTADOS/DIG.INI', 'GTADOS/STARTUP.INI', 'GTADATA/CONFIG.INI',
                       'GTADATA/PLAYER_A.DAT', 'GTADATA/1.REP', 'GTADATA/REPLAY.REP']) {
    assert.equal(read(next.FS, file('game/' + name)), name.endsWith('.REP') ? '012345678901234567890123' : 'complete', name);
  }
  const bad = next.FS.open(lower, flags);
  assert.ok(next.status.hidden);
  bad.stream_ops = { ...bad.stream_ops, close() { throw new Error('synthetic close failure'); } };
  assert.throws(() => next.FS.close(bad), /synthetic close failure/);
  assert.match(next.status.textContent, /failed/, 'do not hide a real error even on an empty swap');
  await next.persistence.save();
  assert.equal(stored.get(swap), 'bytes');
  next.abort();
  console.log('GTA empty swap, real writes, settings, profile, 24-byte replays, lookalikes and close failure passed');
}

async function check(variant) {
  if (variant === 'gta' || variant === 'nfs') await checkGtaSwap(variant);
  const executable = policies.variants[variant].files.find(f => /\.(?:exe|bat)$/i.test(f.name));
  const immutable = 'game/' + (executable.mountName || executable.name);
  const save = variant === 'simcity2000' ? 'game/HAPPYLND.SC2' : 'game/SLOTS/NAME 1.SAV';
  const file = guest + '/' + save;
  const progress = 'prior progress in ' + variant;
  const stored = new Map([[immutable, 'old!'], [save, progress], [config, homeConfig]]);
  if (variant === 'gta') stored.set('game/GTADOS/DIG.INI', 'DEVICE Custom');
  const before = Array.from(stored);
  const first = await session(variant, stored, 'new!');
  const { FS, persistence, status } = first;
  assert.equal(read(FS, guest + '/' + immutable), 'new!', 'ignore same-size stale media');
  assert.equal(read(FS, file), progress);
  assert.equal(read(FS, guest + '/' + config), homeConfig);
  if (variant === 'gta') assert.equal(read(FS, guest + '/game/GTADOS/DIG.INI'), 'DEVICE Custom');
  assert.equal(read(FS, '/controller.conf'), '[joystick]\njoysticktype=none\n');
  assert.deepEqual(Array.from(stored), before, 'opening the new drive cannot rewrite legacy data');
  const stream = FS.open(file, 'w');
  const write = (text, position) => FS.write(stream, Buffer.from(text), 0, text.length, position);
  write('0000-city', 0);
  assert.match(status.textContent, /Saving/);
  await persistence.save(); // Forced pagehide/periodic sync during an unfinished header.
  assert.equal(stored.get(save), progress);
  const originalClose = stream.stream_ops;
  stream.stream_ops = { ...originalClose, close() { throw new Error('synthetic close failure'); } };
  assert.throws(() => FS.close(stream), /synthetic close failure/);
  assert.match(status.textContent, /failed/);
  await persistence.save();
  assert.equal(stored.get(save), progress);
  first.abort();
  const next = await session(variant, stored, 'new!');
  assert.equal(read(next.FS, file), progress, 'failed close survives restart');
  const out = next.FS.open(file, 'w');
  next.FS.write(out, Buffer.from('0000-city'), 0, 9, 0);
  next.FS.writeFile(guest + '/' + config, homeConfig + '# user preference');
  await next.persistence.save();
  assert.equal(stored.get(save), progress, 'unrelated config cannot flush incomplete saves');
  next.FS.write(out, Buffer.from('FORM'), 0, 4, 0);
  next.failSync(true);
  next.FS.close(out);
  await assert.rejects(next.persistence.save(), /quota/);
  assert.equal(stored.get(save), progress);
  assert.match(next.status.textContent, /sync failed/);
  next.failSync(false);
  await next.persistence.save();
  assert.equal(stored.get(save), 'FORM-city', 'successful close publishes the complete backpatched file');
  assert.ok(next.status.hidden);
  const temp = guest + '/game/RENAME.TMP';
  next.FS.writeFile(temp, 'temporary');
  next.FS.rename(temp, guest + '/game/FINAL.SAV');
  next.FS.writeFile(guest + '/' + immutable, 'ignore');
  await next.persistence.save();
  assert.equal(stored.get('game/FINAL.SAV'), 'temporary');
  assert.equal(stored.has('game/RENAME.TMP'), false);
  assert.ok(![...stored.keys()].some(name => name.includes('.pending-')));
  assert.equal(stored.get(immutable), 'old!', 'legacy media left intact for rollback');
  next.abort();
  // Fresh owner bytes on the next launch simulate a data-cache clear.
  const fresh = await session(variant, stored, 'next');
  assert.equal(read(fresh.FS, file), 'FORM-city');
  assert.equal(read(fresh.FS, guest + '/' + immutable), 'next');
  assert.equal(read(fresh.FS, guest + '/' + config), homeConfig + '# user preference');
  fresh.FS.unlink(guest + '/game/FINAL.SAV');
  await Promise.resolve();
  await fresh.persistence.save();
  assert.equal(stored.has('game/FINAL.SAV'), false);
  fresh.abort();
  console.log(variant + ': SDL resume, restore retry, legacy saves, config, close failure, quota retry, atomic replace and two restarts passed');
}

async function checkIndexedDB(variant) {
  const prior = require(path.resolve(process.env.DOSBOX_BASELINE_LOADER || loader));
  const root = games.persistence.root.replace('{variant}', variant);
  const save = variant === 'simcity2000' ? 'game/HAPPYLND.SC2' : 'game/SLOTS/MY FILE.SAV';
  const sound = 'game/GTADOS/DIG.INI';
  async function baseline() {
    const { FS } = await prior({ noInitialRun: true, wasmBinary });
    const persistence = framework.createPersistenceManager({
      root, namespace: variant, intervalMs: 0, requestDurability: false
    });
    await persistence.attach(FS, { root });
    return { FS, persistence };
  }
  const initial = await baseline();
  const put = (name, bytes) => {
    initial.FS.mkdirTree(path.posix.dirname(root + '/' + name));
    initial.FS.writeFile(root + '/' + name, bytes);
  };
  put(save, 'legacy ' + variant);
  put(config, homeConfig);
  if (variant === 'gta') put(sound, 'DEVICE custom');
  await initial.persistence.save();
  initial.persistence.discard();

  const next = await session(variant, null, 'new!');
  assert.equal(read(next.FS, guest + '/' + save), 'legacy ' + variant);
  assert.equal(read(next.FS, guest + '/' + config), homeConfig);
  if (variant === 'gta') assert.equal(read(next.FS, guest + '/' + sound), 'DEVICE custom');
  next.failSync(true);
  next.FS.writeFile(guest + '/' + save, 'updated ' + variant);
  await assert.rejects(next.persistence.save(), /quota/);
  assert.match(next.status.textContent, /sync failed/);
  next.failSync(false);
  await next.persistence.save();
  assert.ok(next.status.hidden);
  // Forward both callback and synchronous failures with the original object.
  // The callback-only form of FS.syncfs must still complete exactly once.
  const reason = { name: 'ErrnoError', errno: 44 };
  let calls = 0;
  next.failSync(done => queueMicrotask(() => { done(reason); done(null); }));
  const error = await new Promise(resolve => next.FS.syncfs(result => { calls++; resolve(result); }));
  assert.equal(error, reason);
  assert.equal(calls, 1);
  next.failSync(() => { throw reason; });
  await assert.rejects(next.persistence.save(), value => value === reason);
  assert.match(next.status.textContent, /sync failed/);
  next.failSync(false);
  await next.persistence.save();
  assert.ok(next.status.hidden);
  // Exercise the real interval between IDBFS collecting the local directory
  // and reading each entry after the asynchronous remote cursor exhausts.
  const temp = guest + '/game/SYNC.TMP';
  const moved = guest + '/game/MOVED.SAV';
  async function duringSync(change) {
    const flush = next.FS.syncfs;
    const errors = [];
    let applied = false;
    next.FS.syncfs = (populate, done) => {
      flush(populate, error => {
        if (error) errors.push(error);
        done(error);
      });
      if (!populate && !applied) {
        applied = true;
        change();
      }
    };
    try {
      await next.persistence.save();
      await next.persistence.save();
      assert.ok(applied);
      assert.deepEqual(errors, [], 'renaming an enumerated path must not race an active sync');
    } finally { next.FS.syncfs = flush; }
  }
  next.FS.writeFile(temp, 'original');
  await duringSync(() => next.FS.rename(temp, moved));
  assert.ok(!next.FS.analyzePath(root + '/game/SYNC.TMP').exists);
  assert.equal(read(next.FS, root + '/game/MOVED.SAV'), 'original');
  next.FS.writeFile(temp, 'new temp');
  await duringSync(() => next.FS.unlink(temp));
  assert.ok(!next.FS.analyzePath(root + '/game/SYNC.TMP').exists);
  next.FS.writeFile(temp, 'old temp');
  await duringSync(() => {
    next.FS.unlink(temp);
    queueMicrotask(() => next.FS.writeFile(temp, 'recreated'));
  });
  assert.equal(read(next.FS, root + '/game/SYNC.TMP'), 'recreated');
  let replacement;
  await duringSync(() => {
    next.FS.unlink(temp);
    queueMicrotask(() => {
      replacement = next.FS.open(temp, 'w');
      next.FS.write(replacement, Buffer.from('complete'), 0, 8, 0);
    });
  });
  assert.match(next.status.textContent, /Finish the save/);
  assert.equal(read(next.FS, root + '/game/SYNC.TMP'), 'recreated', 'retain the old version until close');
  next.FS.close(replacement);
  await next.persistence.save();
  const reopened = next.FS.open(temp, 'w');
  next.FS.write(reopened, Buffer.from('partial'), 0, 7, 0);
  await next.persistence.save();
  assert.equal(read(next.FS, root + '/game/SYNC.TMP'), 'complete', 'reopening must retain the last close');
  const open = next.FS.open(guest + '/' + save, 'w');
  next.FS.write(open, Buffer.from('partial'), 0, 7, 0);
  assert.match(next.status.textContent, /Finish the save/);
  await next.persistence.save();
  next.abort();
  next.FS.close(open);
  next.FS.close(reopened);
  assert.equal(next.persistence.status().attached, 0);

  const old = await baseline();
  assert.equal(read(old.FS, root + '/game/MOVED.SAV'), 'original');
  assert.equal(read(old.FS, root + '/game/SYNC.TMP'), 'complete');
  assert.equal(read(old.FS, root + '/' + save), 'updated ' + variant, 'retain the last complete save after abort');
  assert.equal(read(old.FS, root + '/' + config), homeConfig);
  if (variant === 'gta') assert.equal(read(old.FS, root + '/' + sound), 'DEVICE custom');
  old.persistence.discard();
  console.log(variant + ': linked IDBFS restore, quota retry, incomplete save, crash and prior loader restart passed');
}

// A failed TEMP file remains readable from MEMFS. Subsequent renames and
// second writers must not publish those partial bytes over the last save.
async function checkFailedReplacements(variant) {
  const run = await session(variant, null, 'base');
  const { FS, persistence, status } = run;
  const root = games.persistence.root.replace('{variant}', variant);
  const write = (stream, data) => FS.write(stream, Buffer.from(data), 0, data.length, 0);
  const errors = [];
  const finals = [];
  for (const [i, scenario] of [
    'close-rename', 'write-rename', 'close-overlap', 'write-overlap',
    'write-open-rename', 'write-after-rename', 'write-double-rename'
  ].entries()) {
    const base = '/game/RETRY' + i;
    const destination = guest + base + '.SAV';
    const temporary = guest + base + '.TMP';
    const saved = root + base + '.SAV';
    const preserve = 'complete earlier save ' + i;
    const fresh = 'complete rewrite ' + i;
    FS.writeFile(destination, preserve);
    await persistence.save();
    assert.equal(read(FS, saved), preserve);
    const overlap = scenario.endsWith('overlap');
    const path = overlap ? destination : temporary;
    const out = FS.open(path, 'w');
    write(out, 'part');
    const second = overlap && FS.open(path, 'r+');
    if (second) write(second, 'x');
    if (scenario === 'write-after-rename') FS.rename(path, destination);
    if (scenario.startsWith('close')) {
      out.stream_ops = { ...out.stream_ops, close() { throw new Error('simulated close'); } };
      assert.throws(() => FS.close(out), /simulated close/);
    } else {
      out.stream_ops = { ...out.stream_ops, write() { throw new Error('simulated write'); } };
      assert.throws(() => write(out, 'next'), /simulated write/);
      if (scenario === 'write-open-rename') FS.rename(path, destination);
      FS.close(out);
    }
    if (second) FS.close(second);
    else if (scenario === 'write-double-rename') {
      FS.rename(path, guest + base + '.BAK');
      FS.rename(guest + base + '.BAK', destination);
    } else if (!['write-open-rename', 'write-after-rename'].includes(scenario)) {
      FS.rename(path, destination);
    }
    await persistence.save();
    assert.equal(read(FS, destination), overlap ? 'xart' : 'part', 'guest observes native FS operations');
    const actual = read(FS, saved);
    if (actual !== preserve) errors.push(scenario + ' persisted ' + JSON.stringify(actual));
    if (!/failed/.test(status.textContent)) errors.push(scenario + ' suppressed its warning');
    finals.push({ scenario, destination, temporary, saved, preserve, fresh });
  }
  // Read the linked IndexedDB with a second fresh loader before attempting
  // any guest retry. Checking the live backing MEMFS alone is insufficient.
  const beforeRetry = await session(variant, null, 'restart');
  for (const { scenario, destination, preserve } of finals) {
    const durable = read(beforeRetry.FS, destination);
    if (durable !== preserve) errors.push(scenario + ' restarted with ' + JSON.stringify(durable));
  }
  beforeRetry.abort();
  for (const [i, { destination, temporary, saved, fresh }] of finals.entries()) {
    // A new truncate and write to the same path or a successful replacement
    // from a temporary file must each clear the failure.
    if (i % 2) {
      FS.writeFile(temporary, fresh);
      FS.rename(temporary, destination);
    } else {
      FS.writeFile(destination, fresh);
    }
    await persistence.save();
    await persistence.save(); // Account for a backing unlink deferred during sync.
    assert.equal(read(FS, saved), fresh);
  }
  if (!status.hidden) errors.push('stale warning after all complete replacements');
  // A delayed close on a replaced descriptor cannot taint the new node.
  const { destination, temporary, saved, fresh } = finals[0];
  const stale = FS.open(destination, 'w');
  write(stale, 'partial');
  FS.writeFile(temporary, fresh);
  FS.rename(temporary, destination);
  // The old descriptor now refers to an unlinked node. It must not
  // prevent later complete writes to the new file from reaching IDBFS.
  finals[0].fresh += ' later';
  FS.writeFile(destination, finals[0].fresh);
  await persistence.save();
  if (read(FS, saved) !== finals[0].fresh) errors.push('detached descriptor blocked a later complete rewrite');
  stale.stream_ops = { ...stale.stream_ops, close() { throw new Error('stale close'); } };
  assert.throws(() => FS.close(stale), /stale close/);
  await persistence.save();
  await persistence.save();
  if (read(FS, saved) !== finals[0].fresh) errors.push('last write missing after detached descriptor closed');
  if (!status.hidden) errors.push('stale descriptor marked a good replacement as failed');
  run.abort();
  const check = await session(variant, null, 'restart');
  for (const { destination, fresh, scenario } of finals) {
    if (read(check.FS, destination) !== fresh) errors.push(scenario + ' missing complete rewrite on restart');
  }
  check.abort();
  assert.deepEqual(errors, [], variant + ' failed-write recovery');
  console.log(variant + ': seven failed-write and close cases, renames, overlapping writers, retries and linked IDBFS restart passed');
}

(async () => {
  const linked = process.env.DOSBOX_TEST_INDEXEDDB === '1';
  if (linked) require('fake-indexeddb/auto');
  for (const variant of process.argv.length > 5 ? process.argv.slice(5) : Object.keys(games.variants)) {
    await check(variant);
    if (linked) {
      await checkIndexedDB(variant);
      await checkFailedReplacements(variant);
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
