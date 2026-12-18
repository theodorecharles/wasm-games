// Compare 20 ms power envelopes in memory. No captured audio or game
// file leaves the machine. Persist only the match score and time per cue.
import {openVpk} from '../../source-wasm/scripts/vpk-reader.mjs';
import {execFileSync} from 'node:child_process';
import {join} from 'node:path';

export function matchEnvelope(levels,reference) {
  const n=reference.length;
  const mean=reference.reduce((a,b)=>a+b,0)/n;
  const centered=reference.map(v=>v-mean);
  const norm=centered.reduce((s,v)=>s+v*v,0);
  let score=0,start=-1;
  for(let i=0;i<=levels.length-n;i++) {
    let sum=0,ss=0,xy=0;
    for(let k=0;k<n;k++) {
      const x=levels[i+k];
      sum+=x;
      ss+=x*x;
      xy+=x*centered[k];
    }
    const cov=xy/Math.sqrt(norm*Math.max(0,ss-sum*sum/n));
    if(Number.isFinite(cov) && cov>score) {score=cov;start=i;}
  }
  return {time:start<0?null:start/50,score:Number(score.toFixed(3))};
}

function mixedChannels(events) {
  const channels=new Map();
  for(const {sound,t} of events) {
    const m=/^mix (\S+) peak (\d+) skipped (\d+) frames (\d+) channel (-?\d+)$/.exec(sound);
    if(!m || !Number.isFinite(t)) continue;
    const [,path,peak,skipped,frames,id]=m;
    if(!Number(peak) || Number(skipped)>=Number(frames)) continue;
    const key=id+'/'+path;
    if(!channels.has(key)) channels.set(key,{path,t,peak:0});
    channels.get(key).peak=Math.max(channels.get(key).peak,Number(peak));
  }
  return [...channels.values()];
}

// Require the two doors to actually close and reopen on each trip. An
// earlier arrival must not satisfy the start of the next journey.
export function elevatorTrips(events) {
  const rides=[];
  let ride;
  for(const {path,t} of mixedChannels(events)) {
    if(/plats\/elevator_(?:door|tube)_close/.test(path)) ride={closing:t};
    else if(!ride) continue;
    else if(/plats\/elevator_depart/.test(path)) ride.departure ??= t;
    else if(ride.departure!=null && /plats\/elevator_arrive_\d/.test(path)) ride.arrival ??= t;
    else if(ride.arrival!=null && /plats\/elevator_(?:door|tube)_open/.test(path)) {
      rides.push({...ride,opening:t});
      ride=undefined;
    }
  }
  return rides;
}

export function soundContributions(events) {
  const played=mixedChannels(events);
  const effects={};
  for(const [label,pattern] of Object.entries({
    footsteps:/player\/footsteps\//,
    button:/buttons\/portal_button_down/,
    pedestal:/buttons\/button_synth_positive/,
    opening:/plats\/elevator_(?:tube|door)_open/,
    closing:/plats\/elevator_(?:tube|door)_close/,
    departure:/plats\/elevator_depart/,
    arrival:/plats\/elevator_arrive/
  })) {
    const group=played.filter(v=>pattern.test(v.path));
    effects[label]={channels:group.length,peak:Math.max(0,...group.map(v=>v.peak)),
      first:group.at(0)?.t??null,last:group.at(-1)?.t??null};
  }
  return effects;
}

export function speechMatches(game,levels,ids=['09','10','11','12']) {
  const packs=['update','portal2_dlc2','portal2_dlc1','portal2']
    .map(m=>openVpk(join(game,m,'pak01_dir.vpk')));
  return ids.map(id=>{
    const cue=/^[0-9]{2}$/.test(id)?'prehub'+id:id;
    if(!/^(?:prehub|testchamber)[0-9]{2}$/.test(cue)) throw Error('Unrecognized announcer cue');
    const path='sound/vo/announcer/'+cue+'.wav';
    for(const pack of packs) {
      const entry=pack.entries.find(e=>e.path===path);
      if(!entry) continue;
      const data=execFileSync('ffmpeg',['-v','error','-i','pipe:0','-ac','1','-ar','44100',
        '-f','s16le','pipe:1'],{input:pack.read(entry),maxBuffer:4*1024*1024});
      const env=[];
      for(let i=0;i+1764<=data.length;i+=1764) {
        let squares=0;
        for(let j=0;j<1764;j+=2) squares+=data.readInt16LE(i+j)**2;
        env.push(Math.sqrt(squares/882));
      }
      return {cue,...matchEnvelope(levels,env)};
    }
    throw Error('Missing speech reference '+path);
  });
}
