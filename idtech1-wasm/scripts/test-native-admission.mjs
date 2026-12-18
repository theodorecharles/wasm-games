#!/usr/bin/env node
// Compile the exact reporting functions with synthetic slot tables. No game
// sources, native server, assets, port or browser are required.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const common = '#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n';
const cases = [
  {
    engine: 'chocolate', compiler: 'cc', language: 'c', standard: 'gnu11', report: 'NET_SV_ReportAdmission',
    slots: `
      #define MAXNETNODES 8
      typedef struct { int active, connected, drone; } Client;
      static Client clients[MAXNETNODES];
      static int ClientConnected(Client *client) { return client->active && client->connected; }
    `,
    exercise: `
      clients[0] = clients[1] = (Client){1,1,0};
      clients[2] = (Client){1,0,0}; // Pending.
      report();
      clients[2].connected = 1;
      report();
      clients[3] = (Client){1,1,1}; // Drone spectator.
      report();
      clients[2].connected = 0; // Disconnecting.
      report();
      clients[3].active = 0;
      report();
    `
  },
  {
    engine: 'zandronum', compiler: 'c++', language: 'c++', standard: 'c++14', report: 'SERVER_ReportAdmission',
    slots: `
      #define MAXPLAYERS 8
      enum { CLS_FREE, CLS_CONNECTED, CLS_AUTHENTICATED, CLS_SPAWNED_BUT_NEEDS_AUTHENTICATION, CLS_SPAWNED };
      static bool playeringame[MAXPLAYERS];
      static struct { bool bIsBot, bSpectating; } players[MAXPLAYERS];
      static struct { int State; } g_aClients[MAXPLAYERS];
    `,
    exercise: `
      playeringame[0] = playeringame[4] = true;
      players[0].bIsBot = players[4].bIsBot = true;
      playeringame[2] = true;
      g_aClients[2].State = CLS_AUTHENTICATED; // Snapshot still pending.
      g_aClients[3].State = CLS_CONNECTED;
      report();
      g_aClients[2].State = CLS_SPAWNED;
      report();
      players[3].bSpectating = playeringame[3] = true;
      g_aClients[3].State = CLS_SPAWNED;
      report();
      g_aClients[3].State = CLS_SPAWNED_BUT_NEEDS_AUTHENTICATION; // Retain on map change.
      report();
      g_aClients[2].State = CLS_FREE;
      report();
      playeringame[3] = false;
      report();
    `
  }
];

const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'idtech1-slot-test-'));
try {
  for (const sample of cases) {
    const { engine, compiler, language, standard, report, slots, exercise } = sample;
    const patch = fs.readFileSync(path.join(repo, 'patches', engine + '-admission.patch'), 'utf8');
    const added = patch.split('\n').filter(line => line.startsWith('+')).map(line => line.slice(1)).join('\n');
    const start = added.indexOf('static void ' + report + '(');
    const end = added.indexOf('\n}', start);
    assert.ok(start >= 0 && end > start && added.includes(report + '();'));
    const program = common + slots + added.slice(start, end + 2) +
      '\nint main(void) {\n' + report + '();\n' + exercise.replaceAll('report()', report + '()') +
      report + '();\nreturn 0;\n}\n';
    const executable = path.join(temp, engine);
    execFileSync(compiler, ['-Wall', '-Werror', '-std=' + standard, '-x', language, '-', '-o', executable],
      { input: program });
    for (const enabled of [false, true]) {
      const result = spawnSync(executable, [], { stdio: ['ignore', 'pipe', 'pipe', 'pipe'], encoding: 'utf8',
        env: { ...process.env, IDTECH1_ADMISSION_FD: enabled ? '3' : '' }, timeout: 3000 });
      assert.equal(result.status, 0, result.stderr || result.error?.message);
      assert.equal(result.stdout, '');
      assert.equal(result.stderr, '');
      assert.equal(result.output[3], enabled ? '0 0\n0 2\n1 2\n2 2\n1 2\n0 2\n' : '');
    }
    console.log('PASS', engine, 'native admission, spectators, bots, partial joins, departures and duplicate suppression');
  }
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
