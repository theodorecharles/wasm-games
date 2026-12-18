// Use the linked IDBFS implementation and framework manager, with an in-memory
// IndexedDB implementation. No native main, browser profile or game saves.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
require('fake-indexeddb/auto');
const root = path.resolve(process.argv[2] || path.join(__dirname,'../web'));
const previous = process.argv[3] && path.resolve(process.argv[3]);
const framework = require(path.resolve(process.env.WASM_GAME_FRAMEWORK_ROOT ||
  path.join(__dirname,'../../../../../wasm-game-framework'),'dist/wasm-game-framework.js'));
const previousFramework = process.argv[4] ?
  require(path.resolve(process.argv[4],'dist/wasm-game-framework.js')) : framework;
const errors = [];
let retry, visible;
const runtime = {ownerDocument:{createElement: () => ({
  style:{},appendChild(){},setAttribute(){},remove(){ visible = false; },
  addEventListener(type,fn){ if (type === 'click') retry = fn; }
})}, appendChild(){ visible = true; }};

async function start(site=root, retryRestore=false) {
  const create = require(path.join(site,'nolf2_engine.js'));
  const wasmBinary = fs.readFileSync(path.join(site,'nolf2_engine.wasm'));
  const {attachLegacySaves} = await import(pathToFileURL(path.join(site,'lith-browser.mjs')));
  const engine = await create({noInitialRun:true,wasmBinary});
  const shell = site === previous ? previousFramework : framework;
  const persistence = shell.createPersistenceManager({namespace:'test',debounceMs:5000});
  engine.FS.mkdirTree('/game');
  const restore = () => attachLegacySaves({elements:{runtime},persistence,log:message=>errors.push(message)},engine);
  if (retryRestore) {
    const sync = engine.IDBFS.syncfs;
    engine.IDBFS.syncfs = (mount,populate,done) => {
      assert.ok(populate,'Startup must not overwrite saves while restoring profiles');
      if (mount.mountpoint === '/game/Profiles') return done(new Error('restore failed'));
      return sync.call(engine.IDBFS,mount,populate,done);
    };
    await assert.rejects(restore(),/restore failed/);
    persistence.discard(); // Same cleanup as the launcher on a failed start.
    assert.equal(persistence.status().attached,0);
    engine.IDBFS.syncfs = sync;
  }
  // Reuse the module to cover IDBFS roots left mounted by a failed populate.
  await restore();
  return {engine,FS:engine.FS,persistence};
}
(async () => {
  const seed = await start(previous || root);
  seed.FS.writeFile('/game/Save/legacy.sav','legacy');
  seed.FS.writeFile('/game/Profiles/legacy.cfg','old settings');
  seed.FS.writeFile('/game/display.cfg','640x480');
  await seed.persistence.save();
  seed.persistence.discard();
  const {engine,FS,persistence} = await start(root,true);
  assert.equal(FS.readFile('/game/Save/legacy.sav',{encoding:'utf8'}),'legacy');
  assert.equal(FS.readFile('/game/Profiles/legacy.cfg',{encoding:'utf8'}),'old settings');
  assert.equal(FS.readFile('/game/display.cfg',{encoding:'utf8'}),'640x480');
  const paths = ['/game/Save','/game/Profiles','/game/Preferences'];
  assert.deepEqual(persistence.status().mounts.map(m=>m.root),paths);
  for (const root of paths) assert.ok(!FS.lookupPath(root).node.mount.opts.autoPersist);
  await persistence.save();
  // A quicksave must drain without an explicit test-side persistence.save()
  // or waiting for the 5 second profile debounce. Exercise an atomic rename.
  const sync = engine.IDBFS.syncfs;
  let flushed, attempts=0;
  const quicksave = new Promise(resolve=>{flushed=resolve;});
  engine.IDBFS.syncfs = (mount,populate,done) => {
    if (mount.mountpoint !== paths[0] || populate) return sync.call(engine.IDBFS,mount,populate,done);
    attempts++;
    return sync.call(engine.IDBFS,mount,populate,error=>{done(error);flushed(error);});
  };
  FS.writeFile('/game/Save/quick.tmp','quick');
  FS.rename('/game/Save/quick.tmp','/game/Save/quick.sav');
  const timeout = new Promise((_,reject)=>setTimeout(()=>reject(new Error('Quicksave was deferred')),1500).unref());
  assert.ifError(await Promise.race([quicksave,timeout]));
  assert.equal(attempts,1);
  engine.IDBFS.syncfs = sync;
  FS.writeFile('/game/Save/test.sav','first');
  assert.deepEqual(persistence.status().mounts.map(m=>m.dirty),[true,false,false]);
  FS.writeFile('/game/Profiles/test.cfg','Jump=E');
  FS.writeFile('/game/display.cfg','800x600');
  assert.deepEqual(persistence.status().mounts.map(m=>m.dirty),[true,true,true]);
  const original = engine.IDBFS.syncfs;
  let quota = true;
  engine.IDBFS.syncfs = (mount,populate,done) => {
    if (mount.mountpoint === paths[0] && !populate && quota) return done(new Error('quota'));
    return original.call(engine.IDBFS,mount,populate,done);
  };
  await assert.rejects(persistence.save(),/quota/);
  assert.ok(visible && retry);
  assert.match(errors.at(-1),/quota/);
  assert.equal(persistence.status().mounts[0].dirty,true);
  quota = false;
  await retry();
  assert.equal(visible,false);
  FS.rename('/game/Save/test.sav','/game/Save/restored.sav');
  assert.equal(persistence.status().mounts[0].dirty,true);
  await persistence.destroy();
  const restored = await start();
  assert.equal(restored.FS.readFile('/game/Save/quick.sav',{encoding:'utf8'}),'quick');
  assert.equal(restored.FS.analyzePath('/game/Save/quick.tmp').exists,false);
  for (const [name,value] of [['Save/restored.sav','first'],['Profiles/test.cfg','Jump=E'],['display.cfg','800x600']])
    assert.equal(restored.FS.readFile('/game/'+name,{encoding:'utf8'}),value);
  assert.equal(restored.FS.analyzePath('/game/Save/test.sav').exists,false);
  restored.persistence.discard();
  if (previous) {
    const rollback = await start(previous);
    assert.equal(rollback.FS.readFile('/game/Save/legacy.sav',{encoding:'utf8'}),'legacy');
    assert.equal(rollback.FS.readFile('/game/Save/quick.sav',{encoding:'utf8'}),'quick');
    assert.equal(rollback.FS.readFile('/game/Profiles/test.cfg',{encoding:'utf8'}),'Jump=E');
    assert.equal(rollback.FS.readFile('/game/display.cfg',{encoding:'utf8'}),'800x600');
    rollback.persistence.discard();
    console.log('NOLF2 original package restored saves, profiles and display after rollback.');
  }
  console.log('NOLF2 linked IDBFS passed failed restore, quicksave, profile, display alias, quota, retry, rename and restart.');
})().catch(error=>{ console.error(error);process.exitCode=1; });
