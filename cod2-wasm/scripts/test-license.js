'use strict';

// Exercise the result code and UI transitions in memory. No client, game
// data, browser, activation input or network service is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const packaged = process.argv[2];
const base = packaged || path.join(__dirname, '../downstream/worker');
const read = name => fs.readFileSync(path.join(base, name), 'utf8');

function workerMessages(expression) {
  const output = [];
  const scope = vm.createContext({
    self: { addEventListener() {}, postMessage: event => output.push(structuredClone(event)) },
    performance
  });
  vm.runInContext(read('cod2-worker.js'), scope);
  vm.runInContext(expression, scope);
  return output;
}

const code = 'EXE_ERR_INVALID_CD_KEY';
const message = { type: 'license-required' };
assert.deepEqual(workerMessages("output('[cod2-wasm] engine error 1: " + code + "'); fatal('aborted'); output('late diagnostic')"), [message]);
assert.deepEqual(workerMessages("fatal(new Error('" + code + "'))"), [message]);
assert.deepEqual(workerMessages("output('nonfatal text " + code + "'); output('still running')"),
  [{ type: 'log', text: 'still running' }]);
assert.deepEqual(workerMessages("fatal('Graphics initialization failed')"),
  [{ type: 'error', message: 'Graphics initialization failed' }]);
assert.equal(workerMessages("fatal('EXE_ERR_INVALID_CD_KEY_OTHER')")[0].type, 'error');

async function checkRestoration() {
  const scope = vm.createContext({self:{addEventListener(){},postMessage(){ assert.fail('Preferences exposed'); }}, performance});
  vm.runInContext(read('cod2-worker.js'), scope);
  const mounts = [], dirs = [];
  const backend = {};
  const disk = {
    filesystems:{ IDBFS:backend },
    mkdirTree(name) { dirs.push(name); },
    mount(type, options, name) {
      assert.equal(type, backend);
      assert.equal(options.autoPersist, true);
      assert.ok(dirs.includes(name));
      mounts.push(name);
    },
    syncfs(populate, done) {
      assert.equal(populate, true);
      assert.deepEqual(mounts, ['/profiles/cod2-mp', '/home/web_user/.cod2']);
      done(null);
    }
  };
  assert.equal(await scope.restorePlayerFiles(disk), '/profiles/cod2-mp');
  await assert.rejects(scope.restorePlayerFiles({...disk, syncfs(_, done){ done(new Error('storage unavailable')); }}),
    /storage unavailable/);
}

async function checkLauncher() {
  await checkRestoration();
  const streams = [], alerts = [];
  const location = new URL('http://127.0.0.1:28266/?game=cod2-mp&join=managed');
  const canvas = new EventTarget();
  Object.assign(canvas, { width: 640, height: 480, getContext: () => ({ transferFromImageBitmap() {} }) });
  let receiver, joins = 0, wakes = 0;
  class Worker {
    postMessage(data) {
      if (data.type === 'presented') return;
      if (data.type === 'join-managed') { joins++; return; }
      assert.equal(data.type, 'start');
      assert.ok(data.managed);
      receiver = value => this.onmessage({ data: value });
    }
    terminate() { streams.push('stopped'); }
  }
  const scope = vm.createContext({
    Worker, OffscreenCanvas: class {}, AbortController, setTimeout, clearTimeout,
    window: new EventTarget(), URL, location
  });
  const audio = packaged ? '' : read('cod2-audio.js') + '\n;\n';
  vm.runInContext(audio + read('game-adapter.js'), scope);
  const adapter = scope.WasmGameAdapter;
  const context = {
    variant: 'cod2-mp', elements: { canvas },
    framework: {
      publicUrl: value => value,
      createWakeClient: () => ({ ensureRunning: () => new Promise(() => {}) })
    },
    dataClient: { load: async () => ({
      entries: Array.from({ length: 28 }, (_, i) => ({
        file: { size: 1 }, policy: { name: String(i), path: 'main/' + i, size: 1 }
      }))
    }) },
    setEngineState(state) { streams.push(state); },
    showRuntime(state) { streams.push(state); },
    showLauncher() { streams.push('launcher'); },
    setStatus(text, error) { assert.equal(error, true); alerts.push(text); },
    log(text) { assert.ok(!text.includes(code)); }, setLoading() {}
  };
  // Before first presentation and after a native menu transition.
  for (const visible of [false, true]) {
    streams.length = 0;
    const launch = adapter.start(context);
    await new Promise(resolve => setImmediate(resolve));
    if (visible) {
      receiver({ type: 'frame', bitmap: { width: 640, height: 480 } });
      await launch;
      assert.equal(adapter.readEngineState(), 'menu');
    }
    receiver(message);
    receiver({ type: 'error', message: 'late event after stop' });
    await launch;
    assert.equal(adapter.readEngineState(), 'launcher');
    assert.deepEqual(streams, visible ? ['loading', 'menu', 'stopped', 'launcher'] :
      ['loading', 'stopped', 'launcher']);
    assert.match(alerts.at(-1), /license.*multiplayer.*activated copy/i);
    assert.doesNotMatch(alerts.at(-1), /EXE_|unexpected|crash|enter|upload|key/i);
  }
  assert.equal(alerts.length, 2);

  // The public client must leave the player in the menu until an explicit
  // shortcut. A request during profile selection waits for native readiness.
  location.href = 'https://desktop.example.invalid/cod2-mp/?wgGame=cod2-mp';
  context.framework.createWakeClient = () => ({ ensureRunning: async target => {
    assert.equal(target.map, 'mp_toujane');
    wakes++;
    return target;
  } });
  const launch = adapter.start(context);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  await tick();
  const frame = menuReady => receiver({type:'frame', bitmap:{width:640,height:480}, menuReady});
  frame(false);
  await launch;
  assert.equal(wakes, 0);
  const shortcut = () => scope.window.dispatchEvent(Object.assign(new Event('keydown'), {
    key:'F8', code:'F8', shiftKey:true
  }));
  shortcut();
  await tick();
  assert.equal(wakes, 1);
  assert.equal(joins, 0);
  frame(true);
  shortcut();
  await tick();
  assert.equal(joins, 1);
  assert.equal(wakes, 1);
  receiver({type:'disconnected'});
  frame(true);
  await tick();
  assert.equal(joins, 1, 'Leave Game must not autojoin');
  shortcut();
  await tick();
  assert.equal(wakes, 2);
  assert.equal(joins, 2, 'rejoin must not require a page reload');
  // Resolving an old readiness check after Leave Game must neither join a
  // match nor interrupt a healthy menu. Ignore failures for the old attempt too.
  for (const reject of [false, true]) {
    receiver({type:'disconnected'});
    frame(true);
    let finish, matches;
    const status = {variant:'cod2-mp', map:'mp_toujane', state:'running'};
    context.framework.createWakeClient = options => {
      matches = options.matchesStatus;
      return {ensureRunning: () => new Promise((ok,err) => {
        finish = () => reject ? err(new Error('old request')) : ok(status);
      })};
    };
    shortcut();
    await tick();
    receiver({type:'disconnected'});
    frame(true);
    finish();
    await tick();
    assert.equal(joins,2);
    assert.equal(adapter.readEngineState(),'menu');
    assert.equal(matches({...status,rosterFresh:false}),false);
    assert.equal(matches({...status,rosterFresh:true}),true);
  }
  receiver(message);
}

checkLauncher().then(() => console.log('Managed join, license prerequisite, launcher return, retry and unrelated errors passed'))
  .catch(error => { console.error(error); process.exitCode = 1; });
