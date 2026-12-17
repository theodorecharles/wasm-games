import { openGameArchive } from './owner-archive.js';

// Legacy maps and model events reference these absent samples. Prefer the
// exact file from either archive. Fill gaps with sounds already in the game.
const alternatives = {
  valve: {
    'headcrab/hc_run2.wav': 'headcrab/hc_alert2.wav',
    'ambience/explode.wav': 'weapons/explode3.wav',
    'debris/beamstart13.wav': 'debris/beamstart14.wav'
  },
  bshift: {
    'tram/tr_door.wav': 'doors/doormove8.wav',
    'ambience/videogame.wav': 'buttons/blip2.wav',
    'debris/debris1.wav': 'weapons/debris1.wav'
  },
  gearbox: {
    'ambience/wood2.wav': 'debris/wood2.wav',
    'gonome/gonome_step1.wav': 'common/npc_step1.wav',
    'gonome/gonome_step2.wav': 'common/npc_step2.wav'
  }
};

// Xash supports a separate .ent file containing the map's entity text.
// Replace only the exact ASCII token and preserve every other byte.
function entityPatch(bsp, before, after) {
  if (!bsp || bsp.length < 124) return null;
  const header = new DataView(bsp.buffer, bsp.byteOffset, bsp.byteLength);
  const start = header.getUint32(4, true);
  const size = header.getUint32(8, true);
  if (header.getUint32(0, true) !== 30 || start < 124 || start + size > bsp.length) return null;
  const entities = bsp.subarray(start, start + size);
  const text = new TextDecoder('windows-1252').decode(entities);
  const pos = text.indexOf(before);
  if (pos < 0 || pos !== text.lastIndexOf(before)) return null;
  const result = new Uint8Array(size + after.length - before.length);
  result.set(entities.subarray(0, pos));
  result.set(new TextEncoder().encode(after), pos);
  result.set(entities.subarray(pos + before.length), pos + after.length);
  return result;
}

export async function mountCampaignFiles(FS, root, ownerData, game) {
  if (!Object.hasOwn(alternatives, game)) return;
  const base = await openGameArchive(ownerData, 'valve');
  const local = game === 'valve' ? base : await openGameArchive(ownerData, game);
  if (!base || !local) return;
  const has = path => local.has(path) || base.has(path);
  const read = path => (local.has(path) ? local : base).read(path);
  const write = (path, bytes) => {
    const file = `${root}/${game}/${path}`;
    FS.mkdirTree(file.slice(0, file.lastIndexOf('/')));
    FS.writeFile(file, bytes);
  };
  // This legacy server setting is absent from Xash. Keep the rest of the
  // single-player settings intact, including movement and pause behavior.
  const config = await read('spserver.cfg');
  if (config) {
    const original = new TextDecoder().decode(config);
    const changed = original.replace(/^[ \t]*sv_allow_shaders[ \t]+[01][ \t]*\r?\n?/gm, '');
    if (original !== changed) write('spserver.cfg', new TextEncoder().encode(changed));
  }
  const patch = async (map, before, after) => {
    const target = `maps/${map}.ent`;
    if (has(target)) return;
    const bytes = entityPatch(await local.read(`maps/${map}.bsp`), before, after);
    if (bytes) write(target, bytes);
  };
  if (game === 'valve') {
    await patch('c2a4f', '"classname" "ammo_9mmARclip"', '"classname" "ammo_9mmAR"');
  } else if (game === 'gearbox' && has('sound/ambience/port_suckout1.wav')) {
    await patch('of6a5', '"message" "ambience/port_suckout1"', '"message" "ambience/port_suckout1.wav"');
  }
  for (const [name, replacement] of Object.entries(alternatives[game])) {
    if (has('sound/' + name)) continue;
    const wave = await read('sound/' + replacement);
    if (wave) write('sound/' + name, wave);
  }
}
