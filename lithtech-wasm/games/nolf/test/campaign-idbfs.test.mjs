// Real Emscripten IDBFS + framework, backed by a process-local database.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {mountCampaign, traffic} from './campaign-fixture.mjs';
import {createCheckpoints} from '../preview/checkpoints.mjs';

const require = createRequire(import.meta.url);
require('fake-indexeddb/auto');
const root = process.env.WASM_GAME_FRAMEWORK_ROOT ||
  fileURLToPath(new URL('../../../../../wasm-game-framework/', import.meta.url));
const {createPersistenceManager} = require(path.resolve(root, 'dist/wasm-game-framework.js'));
const bookmark = Uint8Array.of(23, 18, 17, 35, 2);
const saveRoot = '/save/nolf-wasm';
const viewFile = saveRoot + '/explore.view';

async function open() {
  const module = await mountCampaign();
  const manager = createPersistenceManager({root:saveRoot, namespace:'nolf-wasm', intervalMs:0});
  const persistence = await manager.attach(module.FS);
  assert.equal(persistence.status().supported, true);
  assert.equal(module._nolf_campaign_init(), 25);
  const slots = createCheckpoints({module, persistence});
  return {module, slots, persistence, manager};
}

const first = await open();
assert.ok(!first.slots.available());
first.module.FS.writeFile(viewFile, bookmark);
assert.equal(first.module._nolf_campaign_start(1), 1);
let expected;
for (let i = 0; i < 70; i++) {
  assert.equal(first.module._nolf_campaign_tick(.1), 1);
  first.module._nolf_campaign_events();
  if (i !== 19 && i !== 39 && i !== 69) continue;
  expected = {
    mission:first.module._nolf_campaign_mission(), level:first.module._nolf_campaign_level(),
    yaw:first.module._nolf_campaign_yaw(), pitch:first.module._nolf_campaign_pitch()
  };
  assert.equal(await first.slots.save(expected), true);
  assert.equal(first.persistence.status().dirty, false);
}
const pointer = first.module._nolf_campaign_checkpoint();
const snapshot = first.module.HEAPU8.slice(pointer, pointer + first.module._nolf_campaign_checkpoint_size());
await first.manager.destroy();

const next = await open();
assert.ok(next.slots.available());
assert.deepEqual(next.module.FS.readFile(viewFile), bookmark);
assert.equal(next.module.FS.readdir(saveRoot).filter(file => file.endsWith('.bin')).length, 2);
assert.deepEqual(next.slots.restore(), expected);
assert.equal(next.module._nolf_campaign_camera_active(), 1);
assert.equal(next.module._nolf_campaign_pending_dialogue(), 1);
const restored = next.module._nolf_campaign_checkpoint();
assert.deepEqual(next.module.HEAPU8.slice(restored, restored + next.module._nolf_campaign_checkpoint_size()), snapshot);
await next.manager.destroy();
console.log('IDBFS populated two independent WASM instances, reused two campaign slots and preserved the viewer bookmark.');
console.log('Restored ' + snapshot.length + ' bytes of live camera and dialogue state. Range traffic ' + traffic + ' bytes.');
