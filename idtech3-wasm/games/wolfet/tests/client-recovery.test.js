'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../web/js/client.js'), 'utf8');

function runtime() {
  const files = {};
  const FS = {
    mkdir() {},
    readFile(name) { return files[name]; },
    writeFile(name, data) { files[name] = data; },
    unlink(name) { delete files[name]; }
  };
  let binds = 'bind f +activate';
  let now = 0;
  const tracks = [];
  const elements = {};
  const document = {
    addEventListener() {},
    getElementById(id) {
      if (id === 'menu-music') return null;
      return elements[id] ||= { addEventListener() {}, focus() {} };
    }
  };
  const window = {
    addEventListener() {},
    MainLoop: { preMainLoop: [], postMainLoop: [] },
    WasmGameFramework: { publicUrl: route => '/games/wolfet' + route },
    ETJSBinds: {
      loadBinds: () => binds,
      saveBinds: text => { binds = text; },
      mergeAutoexec: require('../web/js/bind-store.js').mergeAutoexec
    },
    ETJSName: require('../web/js/player-name.js'),
    Module: { FS }
  };
  const expose = `
    window.test = {
      playMenuMusic, writeSafeEtconfig, writeAutoexec,
      startPacing: function () { playReady = true; installFramePacing(); },
      target: function (fps) { selectedFpsTarget = fps; }
    };
  })();`;
  vm.runInNewContext(source.replace(/\}\)\(\);\s*$/, expose), {
    window, document, performance: { now: () => now },
    Audio: class { constructor(url) { tracks.push(url); } play() {} },
    fetch() { throw new Error('Unexpected network access'); }
  });
  return { window, elements, tracks, files, FS, api: window.test, tick: ms => { now = ms; } };
}

test('menu music honors nested deployment prefixes', () => {
  const { tracks, api } = runtime();
  api.playMenuMusic();
  assert.deepEqual(tracks, ['/games/wolfet/sound/music/menu_server.wav']);
});

test('native bindings survive periodic settings cleanup and restore even if local storage fails', () => {
  const { files, window, FS, api } = runtime();
  const saved = '/home/legacy/etconfig.cfg';
  files[saved] = 'set r_mode 2\nbind f +zoom';
  api.writeSafeEtconfig(FS);
  assert.match(files[saved], /bind f \+zoom/);
  assert.doesNotMatch(files[saved], /r_mode/);
  window.ETJSBinds.saveBinds = () => { throw new Error('quota exceeded'); };
  files[saved] = 'bind b +activate';
  api.writeAutoexec(FS);
  assert.match(files[saved], /bind b \+activate/);
  assert.ok(files['/home/legacy/autoexec.cfg'].trim().endsWith('bind b +activate'));
});

test('invalid normalized player name rejects through the framework startup error path', async () => {
  const { elements, window } = runtime();
  const adapter = window.ETJSGameAdapter;
  adapter.init({
    shell: { engineState: () => 'launcher' },
    preferences: { values: () => ({ playerName: 'Valid', targetFps: 60, qualityProfile: '3' }) }
  });
  elements['player-name'].value = ' %; ';
  await assert.rejects(async () => adapter.start(), /player name/i);
});

test('main loop pacing respects chosen FPS, changing refresh rates and stalled frames', () => {
  const { tick, window, api } = runtime();
  api.startPacing();
  api.startPacing();
  const loop = window.MainLoop;
  assert.equal(loop.preMainLoop.length, 1);
  assert.equal(loop.postMainLoop.length, 1);
  const run = ms => {
    tick(ms);
    if (loop.preMainLoop.some(fn => fn() === false)) return 0;
    loop.postMainLoop.forEach(fn => fn());
    return 1;
  };
  let time = 0;
  for (const [fps, refresh] of [[30, 120], [60, 144], [120, 120], [120, 60]]) {
    api.target(fps);
    let passes = 0;
    for (let i = 0; i < refresh; i++) passes += run(time + i * 1000 / refresh);
    assert.equal(passes, Math.min(fps, refresh));
    time += 2000;
  }
  assert.equal(window.__etjsFramesRendered, 270);
  assert.equal(run(time), 1);
  assert.equal(run(time + 2), 0);
});
