import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, mkdirSync, writeFileSync, rmSync, symlinkSync, truncateSync} from 'node:fs';
import {join, dirname} from 'node:path';
import {tmpdir} from 'node:os';
import {campaignInputs,gameInputs} from '../scripts/game-input.mjs';
import {gameInputPattern,introScripts,secondMapScript,laterScripts} from '../native/runtime-modules.mjs';

test('the solo script allowlist is bounded and distinct from arbitrary scripts and co-op maps',()=>{
  const scripts=[...introScripts,secondMapScript,...laterScripts];
  assert.equal(new Set(scripts).size,scripts.length);
  assert(scripts.includes('scripts/vscripts/choreo/sphere_choreo_include.nut'));
  assert(scripts.includes('scripts/vscripts/choreo/glados_camera.nut'));
  for(const entry of scripts) {
    assert.match(entry,/^scripts\/vscripts\/[a-z0-9_]+\/[a-z0-9_]+\.nut$/);
    assert(!entry.includes('coop'));
    assert(!gameInputPattern.test(entry));
  }
});

function fixture(t) {
  const root=mkdtempSync(join(tmpdir(),'host-input-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  function write(name,content) {
    const path=join(root,name);
    mkdirSync(dirname(path),{recursive:true});
    writeFileSync(path,content);
    return path;
  }
  const list=path=>write('portal2/scripts/game_sounds_manifest.txt','"precache_file" "'+path+'"\n');
  return {root,write,list};
}

test('local campaign layout rejects duplicate and unrecognized files',t=>{
  const {root}=fixture(t);
  const archive='portal2/pak01_000.vpk';
  for(const list of [[],[archive,archive],['update/../../other'],['portal2/pak01_000.txt'],['portal2/cfg/config.cfg']])
    assert.throws(()=>campaignInputs(root,list),/Unexpected archive list/);
  for(const list of [[],['sp_intro.bsp','sp_intro.bsp'],['../sp_a1_intro1.bsp'],['mp_coop_start.bsp']])
    assert.throws(()=>campaignInputs(root,[archive],list),/Unexpected map list/);
});

test('host manifests can only reference known types inside the local installation',t=>{
  const {root,list}=fixture(t);
  for(const path of ['../outside.txt','/tmp/file.txt','scripts/../../file.txt','scripts/test.cfg','scripts/text.txt?x=1',
    'scripts/data.txt\n','scripts/external/file.txt','scripts/vscripts/other.txt','scripts/vscripts/choreo/glados.nut','scenes/debug.image']) {
    assert(!gameInputPattern.test(path));
    list(path);
    assert.throws(()=>gameInputs(root),/Unexpected game input/);
  }
});

test('a missing first-person model manifest or definition fails before launch',t=>{
  const {root,write}=fixture(t);
  for(const name of ['game_sounds_manifest','soundscapes_manifest','surfaceproperties_manifest'])
    write('portal2/scripts/'+name+'.txt','// test fixture');
  assert.throws(()=>gameInputs(root),/Missing local input scripts\/weapon_manifest\.txt/);
  write('portal2/scripts/weapon_manifest.txt','"file" "scripts/weapon_portalgun.txt"');
  assert.throws(()=>gameInputs(root),/Missing local input scripts\/weapon_portalgun\.txt/);
});

test('higher priority mounts are validated before use and never fall through to a stale file',t=>{
  const {root,write,list}=fixture(t);
  list('scripts/GAME_SOUNDS.txt');
  const base=write('portal2/scripts/game_sounds.txt','base');
  assert.throws(()=>gameInputs(root),/Missing local input scripts\/soundscapes_manifest/);
  const update=write('update/scripts/game_sounds.txt','');
  assert.throws(()=>gameInputs(root),/Invalid local input scripts\/game_sounds/);
  truncateSync(update,4194305);
  assert.throws(()=>gameInputs(root),/Invalid local input scripts\/game_sounds/);
  rmSync(update);
  symlinkSync(base,update);
  assert.throws(()=>gameInputs(root),/Invalid local input scripts\/game_sounds/);
  rmSync(update);
  write('update/scripts/game_sounds.txt','update');
  write('portal2/scripts/soundscapes_manifest.txt','"file" "../other.txt"');
  assert.throws(()=>gameInputs(root),/Unexpected game input/);
});
