'use strict';
const dgram = require('node:dgram');
const crypto = require('node:crypto');

// Only the versioned integer summary goes into the authenticated match API.
// Older native builds and the first frames before a report have no summary.
function parseMatch(value) {
  if (typeof value !== 'string' || value.length > 191 || !/^1(?: (?:0|[1-9]\d{0,4})){18}$/.test(value))
    return null;
  const [version, phase, sessionPhase, operational, rulesValid, ruleFailure, blockers,
    activeHumans, activeParticipants, ready, required, joinedHumans, joinedBots, lastRejection,
    frozen, warmup, useReady, minimumHumans, threshold] = value.split(' ').map(Number);
  const names = ['inactive','warmup','countdown','gameon','suddenDeath','review','nextGame'];
  if (!names[phase] || !names[sessionPhase] || blockers >= 2048 ||
      Math.max(operational, rulesValid, frozen, warmup, useReady) > 1 ||
      Math.max(activeParticipants, ready, required, joinedHumans + joinedBots, minimumHumans) > 32 ||
      activeHumans > activeParticipants || ready > activeParticipants || threshold > 10000 ||
      Math.max(ruleFailure,lastRejection) > 1023) return null;
  return {version, phase:names[phase], sessionPhase:names[sessionPhase],
    operational:Boolean(operational), rulesValid:Boolean(rulesValid), ruleFailure,
    blockers, activeHumans, activeParticipants, ready, required, joinedHumans, joinedBots,
    lastRejection, frozen:Boolean(frozen), warmup:Boolean(warmup), useReady:Boolean(useReady),
    minimumHumans, thresholdBasisPoints:threshold};
}

function infoRequest(challenge) {
  const request = Buffer.alloc(14);
  request.writeUInt16LE(65535, 0);
  request.write('getInfo\0', 2, 'ascii');
  request.writeUInt32LE(challenge >>> 0, 10);
  return request;
}

// Matches the pinned native ProcessGetInfoMessage / WriteDeltaDict(NULL),
// including both dictionary terminators and the MAX_ASYNC_CLIENTS sentinel.
function parseInfo(packet, challenge) {
  let offset = 0;
  const need = count => { if (offset + count > packet.length) throw new Error('Truncated Quake 4 status.'); };
  const byte = () => { need(1); return packet[offset++]; };
  const short = () => { need(2); const value = packet.readUInt16LE(offset); offset += 2; return value; };
  const int = () => { need(4); const value = packet.readUInt32LE(offset); offset += 4; return value; };
  const string = () => {
    const end = packet.indexOf(0, offset);
    if (end < offset || end - offset > 2048) throw new Error('Invalid Quake 4 status string.');
    const value = packet.toString('utf8', offset, end);
    offset = end + 1;
    return value;
  };
  if (packet.length > 16384 || short() !== 65535 || string() !== 'infoResponse') throw new Error('Not Quake 4 status.');
  if (int() !== (challenge >>> 0)) throw new Error('Unsolicited Quake 4 status.');
  const protocol = int();
  if (protocol !== 131113) throw new Error('Managed Quake 4 requires protocol 2.41.');
  const info = Object.create(null);
  for (let count = 0; ; count++) {
    const key = string().toLowerCase();
    if (!key) break;
    if (count >= 128 || Object.hasOwn(info, key)) throw new Error('Invalid Quake 4 status dictionary.');
    info[key] = string();
  }
  if (string() !== '') throw new Error('Unexpected Quake 4 dictionary delta.');
  const players = new Set();
  for (;;) {
    const slot = byte();
    if (slot === 32) break;
    if (slot > 32 || players.has(slot)) throw new Error('Invalid Quake 4 player slot.');
    players.add(slot);
    short(); int(); string(); // Never publish names, addresses or raw player records.
  }
  int(); // Native GetOSMask follows MAX_ASYNC_CLIENTS in this protocol.
  if (offset !== packet.length) throw new Error('Trailing Quake 4 status bytes.');
  function count(key) {
    const value=info[key];
    if (!/^(0|[1-9][0-9]?)$/.test(value) || Number(value)>32) throw new Error('Missing native admission count.');
    return Number(value);
  }
  const humans=count('browserhumans'), bots=count('browserbots'), capacity=count('si_maxplayers');
  if (info.net_serverdedicated!=='1' || humans+bots>players.size || players.size>capacity)
    throw new Error('Unexpected native population.');
  const match=parseMatch(info.browsermatch);
  return {...(match ? {match} : {}), protocol:'2.41', map:info.si_map || '', gameType:info.si_gametype || '', capacity, humans, bots};
}

function queryStatus({port, timeoutMs = 1000}) {
  return new Promise((resolve, reject) => {
    const udp = dgram.createSocket('udp4');
    const challenge = crypto.randomBytes(4).readUInt32LE();
    let completed = false;
    const done = (error, value) => {
      if (completed) return;
      completed = true;
      clearTimeout(timer);
      try { udp.close(); } catch (_) { /* not yet open */ }
      error ? reject(error) : resolve(value);
    };
    const timer = setTimeout(() => done(new Error('Managed Quake 4 status timed out.')), timeoutMs);
    udp.on('error', error => done(error));
    udp.on('message', packet => {
      try { done(null, parseInfo(packet, challenge)); } catch (_) { /* unrelated or malformed packet */ }
    });
    udp.connect(port, '127.0.0.1', () => udp.send(infoRequest(challenge), error => { if (error) done(error); }));
  });
}
module.exports = {parseMatch, infoRequest, parseInfo, queryStatus};
