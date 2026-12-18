#!/usr/bin/env node
// Exercise the supervisor's actual HTTP handler and relay lifecycle hooks.
// No listening socket, game server, browser or owner media are required.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';

const source = fs.readFileSync(new URL('../server/supervisor.cjs', import.meta.url), 'utf8');
for (const variant of ['doom3-mp', 'suite', 'doom3', 'roe']) {
  let handler, relay, wakes = 0, state = 'sleeping';
  const managed = ['doom3-mp', 'suite'].includes(variant);
  const runtime = {
    status: () => ({state}),
    async wake() { wakes++; state = 'running'; }
  };
  const modules = {
    'node:http': {createServer(callback) { handler = callback; return {listen() {}}; }},
    'node:path': path,
    'node:crypto': {},
    'node:child_process': {spawn() { return {once() {}}; }},
    'ws': {},
    './managed-datagram-relay.cjs': {attachManagedDatagramRelay(_, options) {
      relay = options;
      return {stats: () => ({peers: 0})};
    }},
    './runtime.cjs': {createManagedRuntime: () => runtime},
    '/opt/wasm-game-framework/server/password-auth.js': {createPasswordGate: () => ({
      handle: () => false, require: () => true, authenticated: () => true
    })}
  };
  vm.runInNewContext(source, {
    URL,
    require: id => { assert.ok(Object.hasOwn(modules, id), id); return modules[id]; },
    process: {env: {WASM_GAME_VARIANT: variant, WASM_GAME_SESSION_SECRET: 'fixture'}, on() {}}
  });
  const request = async (url, method = 'GET') => {
    const response = {writeHead(code) { this.status = code; }, end() {}};
    await handler({url, method, headers: {}, async *[Symbol.asyncIterator]() {}}, response);
    return response.status;
  };
  assert.equal(await request('/health'), 200);
  assert.equal(await request('/api/doom3/status'), managed ? 200 : 404);
  assert.equal(await request('/api/doom3/wake'), managed ? 405 : 404);
  assert.equal(relay.authorize({}), managed);
  for (state of ['starting', 'stopping', 'failed', 'sleeping']) {
    await assert.rejects(async () => relay.ensureDedicated(), /Play/);
    assert.equal(wakes, 0);
  }
  assert.equal(await request('/api/doom3/wake', 'POST'), managed ? 200 : 404);
  if (managed) {
    await relay.ensureDedicated();
    state = 'sleeping';
    await assert.rejects(async () => relay.ensureDedicated(), /Play/);
  }
  assert.equal(wakes, managed ? 1 : 0);
}
console.log('Doom 3 dedicated startup requires explicit Play. HTTP polls and relay sockets stay passive.');
