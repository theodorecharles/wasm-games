// Compile the installed loose scripts and trace actual solo campaign requests
// in a private, isolated VM. Do not run arbitrary scripts from a web request.
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, lstatSync } from 'node:fs';
import { join } from 'node:path';
import { soloReport, steamApps, installation } from './inspect.mjs';
import init from '../.work/script-check.mjs';
import {trace} from '../web/probes.mjs';

const report = soloReport();
assert(report.checked, 'Wait for the local Steam install to finish');
const vm = await init();
assert.equal(vm._vm_smoke(), 16);
const limit = 1024*1024;
const input = vm._malloc(limit+1);
assert(input, 'Insufficient interpreter memory');
function load(file) {
  const info = lstatSync(file);
  assert(info.isFile() && info.size && info.size <= limit, 'Expected a regular script up to 1 MiB');
  const buf = readFileSync(file);
  assert.equal(buf.length, info.size);
  vm.HEAPU8.set(buf,input);
  vm.HEAPU8[input + buf.length] = 0;
  return buf.length;
}
try {
  const byMount = {}, files = new Map();
  for (const mount of ['portal2','portal2_dlc1','portal2_dlc2','update']) {
    const dir = join(steamApps, 'common/Portal 2',mount,'scripts/vscripts');
    if (!lstatSync(dir,{throwIfNoEntry:false})) continue;
    const scripts = readdirSync(dir,{recursive:true}).filter(f=>f.endsWith('.nut')).sort();
    for (const name of scripts) {
      const file = join(dir,name);
      const line = vm._check_script(input, load(file));
      assert.equal(line,0, mount + '/' + name + ' failed at line ' + line);
      files.set(name,{file,mount});
    }
    byMount[mount]=scripts.length;
  }
  const transition = files.get('transitions/sp_transition_list.nut');
  assert(transition, 'Missing campaign transitions');
  const route=trace(vm,readFileSync(transition.file));
  for (const id of route) {
    assert(/^sp_[a-z0-9_]+$/.test(id) && report.maps[id+'.bsp'],'Unavailable destination ' + id);
  }
  assert.deepEqual(installation(steamApps),report.steam,'Steam changed while checking scripts');
  console.log(JSON.stringify({
    build:report.steam.build,compiled:byMount,distinct:files.size,transitionSource:transition.mount,
    from:route[0],second:route[1],through:route.at(-1),destinations:route.length,
    outsideTrace:Object.keys(report.maps).filter(file=>!route.includes(file.slice(0,-4))),
    ...process.argv.includes('--route') ? {route} : {},
    scope:'Script requests with simulated entity bindings. No engine map loads.'
  },null,2));
} finally {
  vm._free(input);
}
