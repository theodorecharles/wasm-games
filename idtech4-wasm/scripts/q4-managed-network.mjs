// One native client port, one binary WebSocket message per game datagram.
// The relay owns the UDP endpoint. Only the managed worker creates a bridge.
export function createQ4ManagedNetwork({pageUrl, WebSocket: Socket = globalThis.WebSocket, onError, onClose}) {
  const base = new URL(pageUrl);
  if (!['http:', 'https:'].includes(base.protocol) || base.username || base.password || typeof Socket !== 'function') {
    throw new Error('Quake 4 multiplayer requires HTTP(S) and WebSocket support.');
  }
  const endpoint = new URL('./api/quake4/relay', base);
  endpoint.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:';
  const maxPacket = 16384;
  const maxPackets = 128;
  const maxBytes = 1024 * 1024;
  let next = 1;
  let active = null;
  let stopped = false;

  function close(handle) {
    const peer = active;
    if (!peer || peer.handle !== handle) return;
    active = null;
    peer.outgoing.length = peer.incoming.length = 0;
    peer.outBytes = peer.inBytes = 0;
    const socket = peer.socket;
    if (!socket) return;
    socket.onopen = socket.onclose = socket.onerror = socket.onmessage = null;
    try { socket.close(); } catch (_) { /* already closed */ }
  }

  function fail(peer) {
    if (active !== peer) return;
    close(peer.handle);
    onError?.('Quake 4 multiplayer could not reach the managed relay.');
  }

  function connect(peer) {
    const socket = peer.socket = new Socket(endpoint.href);
    socket.binaryType = 'arraybuffer';
    socket.onopen = () => {
      if (active !== peer) return;
      try {
        for (const packet of peer.outgoing) socket.send(packet);
        peer.outgoing.length = peer.outBytes = 0;
      } catch (_) { fail(peer); }
    };
    socket.onmessage = ({data}) => {
      if (active !== peer || !(data instanceof ArrayBuffer) ||
          !data.byteLength || data.byteLength > maxPacket ||
          peer.incoming.length >= maxPackets || peer.inBytes + data.byteLength > maxBytes) return;
      peer.incoming.push(new Uint8Array(data));
      peer.inBytes += data.byteLength;
    };
    socket.onerror = () => fail(peer);
    socket.onclose = () => {
      if (active !== peer) return;
      close(peer.handle);
      onClose?.();
    };
  }

  return Object.freeze({
    open() {
      if (stopped || active) return 0;
      const handle = next;
      next = handle === 0x7fffffff ? 1 : handle + 1;
      active = {handle, socket: null, incoming: [], outgoing: [], inBytes: 0, outBytes: 0};
      return handle;
    },
    close,
    closeAll() {
      stopped = true;
      if (active) close(active.handle);
    },
    send(handle, bytes) {
      const peer = active;
      if (!peer || peer.handle !== handle || !(bytes instanceof Uint8Array) ||
          !bytes.byteLength || bytes.byteLength > maxPacket) return false;
      try {
        // A native port can be opened speculatively. Start the handshake only
        // when a datagram for the managed endpoint actually arrives.
        if (!peer.socket) connect(peer);
        const socket = peer.socket;
        if (socket.readyState === 0) {
          if (peer.outgoing.length >= maxPackets || peer.outBytes + bytes.byteLength > maxBytes) return false;
          peer.outgoing.push(new Uint8Array(bytes));
          peer.outBytes += bytes.byteLength;
          return true;
        }
        if (socket.readyState !== 1 || socket.bufferedAmount + bytes.byteLength > maxBytes) return false;
        // Copy before the native heap can grow or reuse the source region.
        socket.send(new Uint8Array(bytes));
        return true;
      } catch (_) {
        fail(peer);
        return false;
      }
    },
    receive(handle, bytes) {
      const peer = active;
      if (!peer || peer.handle !== handle || !(bytes instanceof Uint8Array) || !bytes.byteLength) return 0;
      while (peer.incoming.length) {
        const packet = peer.incoming.shift();
        peer.inBytes -= packet.byteLength;
        if (packet.byteLength > bytes.byteLength) continue;
        bytes.set(packet);
        return packet.byteLength;
      }
      return 0;
    }
  });
}

export function stageQ4ManagedNetwork(source) {
  const replace = (before, after) => {
    if (source.split(before).length !== 2) throw new Error('Unexpected Q4 worker integration point: ' + before);
    source = source.replace(before, () => after);
  };
  replace('function post(type, text, extra) {', `${createQ4ManagedNetwork.toString()}

function post(type, text, extra) {
  if (type === 'error' || type === 'renderer-lost') runtime?.q4ManagedNetwork?.closeAll();`);
  replace('onExit: status => {', `onExit: status => {
        runtime?.q4ManagedNetwork?.closeAll();`);
  const moduleSelection = "'+set', 'com_nextGameModule', multiplayer ? 'game_mp' : 'game_sp',";
  if (!source.includes(moduleSelection)) throw new Error('Missing Quake 4 module selector.');
  replace('self.Module = runtime = {', `const managed = multiplayer && message.managedMultiplayer === true;
    let network;
    if (managed) {
      const lost = text => {
        if (failed) return;
        failed = true;
        post('error', text);
      };
      network = createQ4ManagedNetwork({
        pageUrl: self.location.href,
        onError: lost,
        onClose: () => lost('The managed Quake 4 relay closed. Reload to reconnect.')
      });
      nativeArguments.push('+set', 'si_gameType', 'DM', '+set', 'net_serverDedicated', '0',
        '+connect', '127.0.0.1:28004');
    }
    self.Module = runtime = {
      ...(managed ? {q4ManagedNetwork: network} : {}),`);
  return source;
}

// Keep the managed launcher out of ordinary builds, including regular Quake 4
// multiplayer. These two functions execute in the generated page adapter.
function managedQuake4(ctx) {
  return ctx.variant === 'quake4-mp' && ctx.config.managedMultiplayer === true;
}

async function wakeQuake4(ctx) {
  ctx.setLoading('Starting Quake 4 multiplayer…', '', 85);
  const response = await fetch('/api/quake4/wake', {
    method: 'POST', mode: 'same-origin', credentials: 'same-origin', cache: 'no-store',
    redirect: 'error', headers: {'Content-Type': 'application/json'}, body: '{}',
    signal: AbortSignal.timeout(60000)
  });
  if (!response.ok) throw new Error(`Quake 4 match startup failed with HTTP ${response.status}.`);
  const match = await response.json();
  if (match?.state !== 'running' || match.protocol !== '2.41' || match.gameType !== 'DM' ||
      match.connect !== '127.0.0.1:28004' || typeof match.map !== 'string' || !match.map.trim()) {
    throw new Error('Quake 4 managed match is not ready or has an incompatible protocol.');
  }
  noteLifecycle('managed-match-ready', {map: match.map});
}

export function stageQ4ManagedAdapter(source) {
  const replace = (before, after) => {
    if (source.split(before).length !== 2) throw new Error('Unexpected Q4 adapter integration point: ' + before);
    source = source.replace(before, () => after);
  };
  const policy = '  function selectedPolicy(manifest, variant) {';
  const helpers = [managedQuake4, wakeQuake4].map(fn => fn.toString().replace(/^/gm, '  '));
  replace(policy, helpers.join('\n\n') + '\n\n' + policy);
  replace("if (ctx.variant === 'doom3-mp') {\n        // The managed launcher",
    "if (ctx.variant === 'doom3-mp' || managedQuake4(ctx)) {\n        // The managed launcher");
  replace('  let managedPlay = null;', '  let managedPlay = null;\n  let joinQuake4 = false;');
  replace("      noteLifecycle('start-requested');",
    "      joinQuake4 = managedQuake4(ctx);\n      noteLifecycle('start-requested');");
  const ready = "          noteLifecycle('managed-match-ready', {map: match.map});\n        }";
  replace(ready, ready + ' else if (joinQuake4) {\n          await wakeQuake4(ctx);\n        }');
  replace("...(ctx.variant === 'doom3-mp' ? {managedMultiplayer: true} : {}),",
    "...(ctx.variant === 'doom3-mp' || joinQuake4 ? {managedMultiplayer: true} : {}),");
  const clearLaunch = "          if (state !== 'loading') launchGesture = null;";
  replace(clearLaunch, `          // A pause report may race either the release or the native close command.
          const keepMenuClick = joinQuake4 && state === 'paused' && inputMode === 'menu' &&
            launchGesture?.pointerId != null && proofNow() <= launchGesture.expires;
          if (state !== 'loading' && !keepMenuClick) launchGesture = null;`);
  replace(`      if (!down && wasForwarded && button === 0 && event && (resumeAvailable ||
          (prey && state === 'paused'))) {`,
    `      // Managed Join and Ready can precede a fresh resumeAvailable report.
      // Reuse only a matched trusted click. The next native frame decides capture.
      const managedMenu = joinQuake4 && state === 'paused' && inputMode === 'menu';
      const canResume = managedMenu
        ? launchGesture?.event === event && event?.type === 'pointerup' && pageHasFocus()
        : resumeAvailable || (prey && state === 'paused');
      if (!down && wasForwarded && button === 0 && event && canResume) {`);
  const quicksave = '      // F5 must reach native quicksave without refreshing the entire game.';
  replace(quicksave, `      // The managed match binds F3 to Ready. Keep Find available outside play.
      if (joinQuake4 && nativeReady && state === 'gameplay' && inputMode === 'gameplay' &&
          event.code === 'F3' && !event.shiftKey && pageHasFocus() && !event.target?.isContentEditable &&
          !['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target?.tagName)) event.preventDefault();
` + quicksave);
  return source;
}
