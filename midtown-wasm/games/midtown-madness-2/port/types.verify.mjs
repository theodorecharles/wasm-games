// Check supplied named registrations and WAV layers in memory. No platform
// audio device, scene, simulation or browser is created.
import {openAsBlob} from 'node:fs';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const dir=pathToFileURL(process.argv[2]+'/');
const {createSound,registerType,soundProfile}=await import(new URL('sound.mjs',dir));
const {openArchive}=await import(new URL('archive.mjs',dir));
const {vehicleMeshEntries}=await import(new URL('vehiclemesh.mjs',dir));
const archive=async name=>openArchive(await openAsBlob(process.argv[3]+'/'+name+'.AR'));
const models=vehicleMeshEntries((await archive('MM2CORE')).files);
const banks=[await archive('MM2AUD'),await archive('MM2AUDEX')];
const record=await banks[0].read('aud/cardata/shared/vehtypes.csv');
const ids=banks[0].files.flatMap(f=>{
  const match=/^aud\/cardata\/player\/(vp[a-z0-9_-]+)\.csv$/i.exec(f.name);
  return match?[match[1].toLowerCase()]:[];
});
const summary={profiles:0,selectableModels:models.size,matched:0,heavy:0,emergency:0,
  distinctWaves:0,emergencyBank:0,alternateProfiles:0,samplerLoops:0};
const names=new Set();
for(const model of ids) {
  const meta=await soundProfile(banks,model);
  assert(meta?.signal&&meta.type);
  assert.deepEqual(meta.type,await registerType(record,model));
  assert.equal(meta.type.heavy,['vpbus','vpddbus','vpcentury'].includes(model));
  assert.equal(meta.type.emergency,['vpcop','vpsemi'].includes(model));
  assert.equal(meta.type.alwaysNitro,false);
  if(meta.type.heavy)++summary.heavy;
  if(meta.type.emergency)++summary.emergency;
  ++summary.profiles;
  if(models.has(model))++summary.matched;
  const path=meta.signal.files[0].path.toLowerCase();
  names.add(path);
  if(path.includes('/sirens/')) {
    assert(meta.type.emergency);
    ++summary.emergencyBank;
  }
  if(meta.signal.files.length>1)++summary.alternateProfiles;
  function param(){return {value:1,setTargetAtTime(v){this.value=v;}};}
  const sources=[];
  const channel=()=>({connect(){},disconnect(){}});
  const host={destination:{},audioContext:{
    state:'running',currentTime:0,
    createBuffer(n,size,rate){return {n,size,rate,getChannelData(){return new Float32Array(size);}};},
    createGain(){return {...channel(),gain:param()};},
    createBufferSource(){
      const source={...channel(),playbackRate:param(),start(){this.live=true;},stop(){this.live=false;}};
      sources.push(source);
      return source;
    }
  }};
  const sound=await createSound(banks,model,host);
  assert(sound.hasSignal);
  assert.equal(sources.length,0);
  sound.update({});
  const count=sources.length;
  sound.update({horn:true});
  assert.equal(sources.length,count+1);
  const signal=sources[count];
  assert(signal.live&&signal.loop);
  assert.equal(signal.buffer.rate,22050);
  if(signal.loopEnd>signal.loopStart)++summary.samplerLoops;
  sound.update({});
  assert(!signal.live);
  sound.dispose();
  assert(sources.every(s=>!s.live));
}
summary.distinctWaves=names.size;
assert.equal(summary.profiles,21);
assert.equal(summary.matched,20);
assert.equal(summary.emergencyBank,1);
console.log(JSON.stringify(summary,null,2));
