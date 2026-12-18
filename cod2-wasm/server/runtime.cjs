'use strict';

const path = require('node:path');
const {spawn} = require('node:child_process');
const {once} = require('node:events');

const VARIANT = 'cod2-mp';
const MAP = 'mp_toujane';
const GAME_PORT = 28960;
const ROSTER_FRESH_MS = 5000;

function dedicatedArgs(packageRoot, store) {
  // Only approved archives enter this process. All game writes go to tmpfs.
  const args = ['--die-with-parent', '--new-session', '--unshare-pid', '--unshare-ipc',
    '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64',
    '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', '/tmp/profile',
    '--dir', '/game', '--dir', '/game/main', '--dir', '/runtime', '--chdir', '/game',
    '--setenv', 'LD_LIBRARY_PATH', '/runtime:/usr/lib32', '--setenv', 'HOME', '/tmp/profile'];
  for (const name of ['cod2_lnxded', 'libSDL2-2.0.so.0']) {
    args.push('--ro-bind', path.join(packageRoot, name), '/runtime/' + name);
  }
  for (const policy of store.manifest.files) {
    if (!/^main\/(?:iw_|localized_english_iw)\d\d\.iwd$/.test(policy.path)) throw Error('Unexpected CoD2 archive policy.');
    args.push('--ro-bind', store.filePath(policy), '/game/' + policy.path);
  }
  return [...args, '/runtime/cod2_lnxded',
    '+set', 'dedicated', '1', '+set', 'net_ip', '127.0.0.1', '+set', 'net_port', String(GAME_PORT),
    '+set', 'fs_basepath', '/game', '+set', 'fs_homepath', '/tmp/profile',
    '+set', 'sv_maxclients', '8', '+set', 'g_gametype', 'dm', '+map', MAP];
}

function readRoster(accept) {
  let text = '';
  return chunk => {
    text += chunk.toString('ascii');
    let newline;
    while ((newline = text.indexOf('\n')) >= 0) {
      const frame = /^mp_toujane ([0-8]) ([0-8])$/.exec(text.slice(0, newline));
      text = text.slice(newline + 1);
      if (frame && Number(frame[1]) + Number(frame[2]) <= 8) accept(Number(frame[1]), Number(frame[2]));
    }
    if (text.length > 64) text = '?';
  };
}

function createRuntime({frameworkRoot, packageRoot, store, disconnect, launch = spawn, env = process.env}) {
  const {IdleServiceSupervisor, environmentOptions} = require(path.join(frameworkRoot, 'server/lifecycle.js'));
  let active = null;
  let closing = false;

  function release(handle) {
    clearTimeout(handle.timer);
    if (handle === active) {
      active = null;
      handle.resume?.();
      disconnect();
    }
  }

  async function start(_context, signal) {
    if (!(await store.status()).ready) throw Error('The owner archives did not pass validation.');
    signal.throwIfAborted();
    const child = launch('/usr/bin/bwrap', dedicatedArgs(packageRoot, store), {
      stdio: ['ignore', 'pipe', 'inherit'], env: {PATH: '/usr/bin', LANG: 'C', SDL_VIDEODRIVER: 'dummy'}
    });
    const handle = {child, bots: 0, timer: null, lastRosterAt: null};
    active = handle;
    // The native main function duplicates the inherited pipe onto fd 3 and
    // redirects game logs to stderr. A first frame proves map and bind readiness.
    handle.ready = new Promise(resolve => { handle.markReady = resolve; });
    child.once('error', () => { if (child.pid == null) release(handle); });
    child.once('exit', () => release(handle));
    child.stdout.on('data', readRoster((humans, bots) => {
      if (handle !== active || handle.stopping || signal.aborted) return;
      handle.lastRosterAt = Date.now();
      handle.bots = bots;
      if (lifecycle.status().humans !== humans) lifecycle.observeHumans(humans);
      handle.markReady();
      handle.resume?.();
      clearTimeout(handle.timer);
      handle.timer = setTimeout(() => {
        if (active === handle) lifecycle.sleep('native frames stopped').catch(() => {});
      }, 30000);
      handle.timer.unref?.();
    }));
    return handle;
  }

  async function waitUntilReady(handle, signal) {
    let deadline;
    const cancel = () => clearTimeout(deadline);
    signal.addEventListener('abort', cancel, {once: true});
    try {
      await Promise.race([handle.ready, new Promise((_, reject) => {
        deadline = setTimeout(() => reject(Error('No native match frame received.')), 45000);
      })]);
    } finally {
      cancel();
      signal.removeEventListener('abort', cancel);
    }
  }

  async function stop(handle) {
    handle.stopping = true;
    release(handle);
    const child = handle.child;
    if (child.pid == null || child.exitCode != null || child.signalCode != null) return;
    const exited = once(child, 'exit');
    const force = setTimeout(() => child.kill('SIGKILL'), 5000);
    try { child.kill('SIGTERM'); await exited; }
    finally { clearTimeout(force); }
  }

  const lifecycle = new IdleServiceSupervisor({
    ...environmentOptions(env), maps: [MAP], start, waitUntilReady, stop
  });

  function status() {
    const match = lifecycle.status();
    const rosterFresh = match.state === 'running' && active?.lastRosterAt != null &&
      Date.now() - active.lastRosterAt < ROSTER_FRESH_MS;
    return {...match, variant: VARIANT, map: MAP, bots: active?.bots || 0, rosterFresh};
  }

  function wake() {
    if (closing) return Promise.reject(Error('Service shutting down.'));
    const match = status();
    const handle = active;
    if (!handle || match.state !== 'running' || match.rosterFresh) return lifecycle.wake();

    // Keep the current players connected. Recheck after a valid frame or release
    // so the supervisor can serialize any replacement behind the existing stop.
    if (!handle.rejoin) {
      handle.rejoin = new Promise(resolve => { handle.resume = resolve; }).then(() => {
        handle.rejoin = handle.resume = null;
        return wake();
      });
    }
    return handle.rejoin;
  }

  return Object.freeze({
    wake, status,
    shutdown() { closing = true; return lifecycle.sleep('shutdown'); }
  });
}

module.exports = {createRuntime, dedicatedArgs, readRoster, GAME_PORT, VARIANT, MAP};
