#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname, '../web/game-adapter.js'), 'utf8');

async function exercise(variant, expectedScript, basePath = '/') {
  const calls = [];
  const child = {
    async init(context) { calls.push(['init', context.variant]); },
    async start(context) { calls.push(['start', context.variant]); return `started-${context.variant}`; },
    readEngineState(context) { calls.push(['state', context.variant]); return 'gameplay'; },
    readCaptureIntent(context) { calls.push(['intent', context.variant]); return true; },
    resize(detail, context) { calls.push(['resize', detail.width, context.variant]); },
    captureLost(detail, context) { calls.push(['captureLost', detail.reason, context.variant]); },
    inputCaptureChanged(captured, context) { calls.push(['capture', captured, context.variant]); },
    controllerFrame(detail, context) { calls.push(['controllerFrame', detail.actions.attack, context.variant]); },
    controllerChanged(detail, context) { calls.push(['controllerChanged', detail.activeIndex, context.variant]); },
    pointerMove(detail, event, context) { calls.push(['move', detail.x, event.type, context.variant]); },
    pointerButton(detail, event, context) { calls.push(['button', detail.button, event.type, context.variant]); },
    preferencesChanged(values, context) { calls.push(['preferences', values.profile, context.variant]); },
    contextLost(event, context) { calls.push(['contextLost', event.type, context.variant]); },
    contextRestored(event, context) { calls.push(['contextRestored', event.type, context.variant]); }
  };
  const sandbox = { console, WasmGameFramework: { publicUrl: value => basePath + value.slice(1) } };
  sandbox.globalThis = sandbox;
  sandbox.document = {
    createElement(type) { assert.equal(type, 'script'); return {}; },
    head: {
      appendChild(script) {
        assert.equal(script.src, basePath + expectedScript.slice(1));
        sandbox.WasmGameAdapter = child;
        queueMicrotask(script.onload);
      }
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(source, sandbox, { filename: 'game-adapter.js' });
  const family = sandbox.WasmGameAdapter;
  const context = { variant };
  await family.init(context);
  assert.equal(sandbox.WasmGameAdapter, family, 'family adapter must remain the public adapter');
  assert.equal(await family.start(context), `started-${variant}`);
  assert.equal(family.readEngineState(context), 'gameplay');
  assert.equal(family.readCaptureIntent(context), true);
  family.resize({ width: 800 }, context);
  family.captureLost({ reason: 'escape' }, context);
  family.inputCaptureChanged(true, context);
  family.controllerFrame({ actions: { attack: 1 } }, context);
  family.controllerChanged({ activeIndex: 2 }, context);
  family.pointerMove({ x: 3 }, { type: 'mousemove' }, context);
  family.pointerButton({ button: 0 }, { type: 'mousedown' }, context);
  family.preferencesChanged({ profile: 'high' }, context);
  family.contextLost({ type: 'webglcontextlost' }, context);
  family.contextRestored({ type: 'webglcontextrestored' }, context);
  assert.deepEqual(calls.map(call => call[0]), [
    'init', 'start', 'state', 'intent', 'resize', 'captureLost', 'capture', 'controllerFrame',
    'controllerChanged', 'move', 'button',
    'preferences', 'contextLost', 'contextRestored'
  ]);
}

async function exerciseDirectLaunch(variant) {
  const expansion = ['quake2-xatrix', 'quake2-rogue'].includes(variant);
  const play = { id: 'play' };
  const join = { id: 'join-deathmatch' };
  const listeners = {};
  const register = (name, callback, capture) => {
    assert.equal(capture, true);
    listeners[name] = callback;
  };
  let now = 1000;
  let pendingStart;
  let attempts = 0;
  const events = [];
  const ctx = {
    variant, elements: { play, form: { addEventListener: register },
      canvas: { ownerDocument: { addEventListener: register } } },
    showLoading() { events.push('loading'); },
    setEngineState(state, options) {
      assert.equal(state, 'loading');
      assert.equal(options.capture, true);
      events.push(options.event);
    }
  };
  const sandbox = {
    WasmGameFramework: { publicUrl: value => value },
    performance: { now: () => now },
    document: {
      createElement() { return {}; },
      head: { appendChild(script) {
        if (!attempts++) return script.onerror();
        sandbox.WasmGameAdapter = {
          start() { return new Promise(resolve => { pendingStart = resolve; }); },
          readEngineState() { return 'menu'; },
          readCaptureIntent() { return false; }
        };
        script.onload();
      } }
    }
  };
  vm.runInNewContext(source, sandbox, { filename: 'game-adapter.js' });
  const family = sandbox.WasmGameAdapter;
  await assert.rejects(family.init(ctx), /Could not load/);
  await family.init(ctx);
  assert.equal(attempts, 2);
  for (const [target, trusted, delay, expected] of [
    [play, true, 0, expansion], [join, false, 0, false],
    [join, true, 600, false], [join, true, 0, true]
  ]) {
    const event = { target, isTrusted: trusted };
    listeners.click(event);
    now += delay;
    const started = family.start(ctx);
    assert.deepEqual(events.splice(0), expected ? ['loading', event] : []);
    assert.equal(family.readCaptureIntent(ctx), expected);
    assert.equal(family.readEngineState(ctx), expected ? 'loading' : 'menu');
    if (target === join) listeners.keydown({ key: 'Escape' });
    if (target === join) assert.equal(family.readCaptureIntent(ctx), false);
    pendingStart();
    await started;
    assert.equal(family.readCaptureIntent(ctx), false);
  }
}

(async () => {
  await exercise('quake', '/adapters/quake.js');
  await exercise('quake2', '/adapters/quake2.js?v=20260821-expansions5');
  await exercise('quake2-xatrix', '/adapters/quake2.js?v=20260821-expansions5');
  await exercise('quake2-rogue', '/adapters/quake2.js?v=20260821-expansions5');
  await exercise('quake', '/adapters/quake.js', '/quake1/');
  for (const variant of ['quake2', 'quake2-xatrix', 'quake2-rogue']) {
    await exercise(variant, '/adapters/quake2.js?v=20260821-expansions5', `/${variant}/`);
  }
  for (const variant of ['quake', 'quake2', 'quake2-xatrix', 'quake2-rogue']) {
    await exerciseDirectLaunch(variant);
  }
  console.log('Verified family adapter dispatch, retry, trusted launch capture, and native hook delegation for all four variants.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
