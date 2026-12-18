// Freeze the game worker, WASM binaries, map index and matching player UI.
// This is a local development copy only. Never include Steam data or saves.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {lstatSync,mkdirSync,readFileSync,statfsSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {names} from '../native/runtime-modules.mjs';

const receipt=process.argv[2];
const match=/^factories-runtime-([0-9]{13})$/.exec(receipt);
assert(match,'Supply the full runtime receipt name');
const directory='solo-'+match[1];
const out=join('.work/compile',directory);
const json=file=>JSON.parse(readFileSync(file,'utf8'));
const report=json(join('.work/receipts',receipt,'result.json'));
assert(!report.quick && report.strictUnresolved===0 && report.steam.status==='installed');
assert.equal(report.node.maps.length,63);
assert.equal(report.chrome.physics.totals.hit,63);
assert.deepEqual(report.modules.map(m=>m.role),names);
const disk=statfsSync('.');
assert(disk.bavail*disk.bsize>251*1024**3,'Insufficient disk space');
const candidate='.work/compile/candidate';
const hashes=report.node.hashes;
assert.deepEqual(json(join(candidate,'room-index.json')).hashes,hashes);
const candidateMaps=json(join(candidate,'all-maps.json'));
assert.deepEqual(candidateMaps.maps,report.node.maps);
assert.deepEqual(candidateMaps.hashes,hashes);
const list=['all-maps.json','room-index.json','archives-sample.json','factories.mjs','campaign.mjs',
  ...['factories',...names].map(n=>n+'.wasm'),
  ...['factory-run','runtime-modules','mount-files','factory-worker','room-worker',
    'game-audio','game-controls','game-saves'].map(n=>n+'.mjs')];
function read(file) {
  const path=join(file==='campaign.mjs'?'web':candidate,file);
  assert(lstatSync(path).isFile());
  const data=readFileSync(path);
  if(file.endsWith('.wasm')) {
    assert.equal(createHash('sha256').update(data).digest('hex'),hashes[file.slice(0,-5)],file);
  } else if(file.endsWith('.mjs') && file!=='campaign.mjs' && file!=='factories.mjs') {
    assert(data.equals(readFileSync(join('native',file))),'Rebuild or sync '+file);
  }
  return [file,data];
}
const files=list.map(read);
mkdirSync(out,{mode:0o700});
for(const [file,data] of files) writeFileSync(join(out,file),data,{mode:0o400,flag:'wx'});
console.log(directory);
