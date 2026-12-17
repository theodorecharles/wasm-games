import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { openGameArchive } from '../src/owner-archive.js';
import { mountCampaignFiles } from '../src/campaign-files.js';

// Only generated fixtures. Keep all retail files outside the checkout.
function archive(game, files) {
  const bytes = execFileSync('python3', ['-c', [
    'import json, sys, io, zipfile, base64',
    'data = io.BytesIO()',
    'with zipfile.ZipFile(data, "w") as out:',
    '    for i, (name, payload) in enumerate(json.load(sys.stdin).items()):',
    '        out.writestr(name, base64.b64decode(payload), zipfile.ZIP_DEFLATED if i % 2 else zipfile.ZIP_STORED)',
    'sys.stdout.buffer.write(data.getvalue())'
  ].join('\n')], {
    input: JSON.stringify(Object.fromEntries(Object.entries(files).map(([name, data]) =>
      [name, Buffer.from(data).toString('base64')])))
  });
  const file = new Blob([bytes]);
  file.arrayBuffer = () => assert.fail('Read a slice, not the entire owner archive');
  return { mountName: game + '/owner-' + game + '.pk3', file };
}

function bsp(text) {
  const header = Buffer.alloc(124);
  header.writeUInt32LE(30);
  header.writeUInt32LE(header.length, 4);
  header.writeUInt32LE(text.length, 8);
  return Buffer.concat([header, Buffer.from(text, 'latin1'), Buffer.from('other lump')]);
}

const pickup = '{\n"classname" "ammo_9mmARclip"\n"label" "\xb4\xbb"\n}\n\0';
const portal = '{\n"message" "ambience/port_suckout1"\n}\n\0';
const config = 'pausable 1\r\nsv_allow_shaders 1\r\nsv_maxspeed 320\r\n';
const valve = archive('valve', {
  'spserver.cfg': config,
  'maps/c2a4f.bsp': bsp(pickup),
  'sound/ambience/port_suckout1.wav': 'portal',
  'sound/doors/doormove8.wav': 'door',
  'SOUND/COMMON/NPC_STEP1.WAV': 'base footstep',
  'sound/common/npc_step2.wav': 'base alternate',
  'sound/headcrab/hc_alert2.wav': 'alternate',
  'sound/headcrab/hc_run2.wav': 'original'
});
const gearbox = archive('gearbox', {
  'maps/of6a5.bsp': bsp(portal),
  'sound/gonome/gonome_step2.wav': 'original',
  'sound/common/npc_step1.wav': 'local footstep'
});
const bshift = archive('bshift', {});
const data = { entries: [valve, gearbox, bshift] };
const base = await openGameArchive(data, 'valve');
assert.equal(base.has('sound/common/npc_step1.wav'), true);
assert.equal(await base.read('missing'), null);
assert.equal(await openGameArchive(data, 'other'), null);
assert.equal(await openGameArchive({ entries: [] }, 'valve'), null);
await assert.rejects(openGameArchive({ entries: [{ ...valve, file: new Blob(['bad']) }] }, 'valve'));
assert.deepEqual(Buffer.from(await base.read('maps/c2a4f.bsp')), bsp(pickup));

async function mount(game, owner = data) {
  const writes = {};
  await mountCampaignFiles({
    mkdirTree(dir) { assert.ok(dir.startsWith('/rodir/' + game)); },
    writeFile(file, bytes) {
      assert.ok(file.startsWith('/rodir/' + game + '/'));
      writes[file.slice(('/rodir/' + game + '/').length)] = Buffer.from(bytes).toString('latin1');
    }
  }, '/rodir', owner, game);
  return writes;
}
const common = { 'spserver.cfg': 'pausable 1\r\nsv_maxspeed 320\r\n' };
assert.deepEqual(await mount('valve'), { ...common, 'maps/c2a4f.ent': pickup.replace('ARclip', 'AR') });
assert.deepEqual(await mount('gearbox'), {
  ...common, 'maps/of6a5.ent': portal.replace('suckout1', 'suckout1.wav'),
  'sound/gonome/gonome_step1.wav': 'local footstep'
});
assert.deepEqual(await mount('bshift'), { ...common, 'sound/tram/tr_door.wav': 'door' });
assert.deepEqual(await mount('cstrike'), {});
assert.deepEqual(await mount('valve', { entries: [] }), {});
for (const files of [
  { 'maps/c2a4f.bsp': bsp(pickup.repeat(2)) },
  { 'maps/c2a4f.bsp': bsp('unrelated') },
  { 'maps/c2a4f.bsp': bsp(pickup), 'maps/c2a4f.ent': 'existing correction' },
  { 'maps/c2a4f.bsp': bsp(pickup).subarray(0, 129) }
]) {
  assert.deepEqual(await mount('valve', { entries: [archive('valve', files)] }), {});
}
assert.equal(Buffer.from(await base.read('spserver.cfg')).toString(), config);
console.log('Campaign archive, entity, configuration and sound checks passed.');
