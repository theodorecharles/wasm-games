// Only used by the local campaign test. Supply recordings via prepare-replay.py.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,appendFileSync} from 'node:fs';
import {join} from 'node:path';

const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
const reference='eea4c4d25dcf33282440ebf26218a6aa87aaa2e255d63d73b567a8f3a2b137d7';

export function readReplay(folder,id) {
  const catalog=readFileSync(join(folder,'recordings.json'));
  assert.equal(digest(catalog),reference,'Unexpected demo manifest');
  assert(Number.isInteger(id) && id>=1 && id<=107,'Expected a solo demo from 1 to 107');
  const row=JSON.parse(catalog)[id-1];
  const bytes=readFileSync(join(folder,row.file));
  assert.equal(digest(bytes),row.sha256,'Unexpected demo data');
  return {row,bytes};
}

export async function testReplay({page,game,out,onStall}) {
  const {row,bytes}=readReplay(process.env.PORTAL2_DEMOS,Number(process.env.PORTAL2_REPLAY));
  const record=process.env.PORTAL2_REPLAY_VIDEO==='1';
  console.log('Playing',row.file,row.map,row.ticks);
  const choice=page.waitForEvent('filechooser');
  await page.getByRole('button',{name:'Choose Portal 2 folder'}).click();
  await (await choice).setFiles(game,{timeout:25000});
  await page.getByText(/Local installation ready/).waitFor({timeout:25000});
  await page.getByRole('combobox',{name:'Game resolution'}).selectOption(process.env.PORTAL2_HEIGHT || '1080');
  if(record) await page.exposeFunction('capturePart',part=>appendFileSync(join(out,'replay.webm'),Buffer.from(part,'base64')));
  await page.evaluate(({encoded,record})=>{
    const state=window.replayLog={views:[],sounds:[],ticks:[],maps:[],ready:false,start:null};
    let writer,pending=Promise.resolve();
    const time=()=>Math.round(performance.now());
    window.measureCampaign=(data,audio,player)=>{
      if(data.map) state.maps.push(data.map);
      if(data.view) state.views.push(data.view);
      if(data.sound) state.sounds.push([time(),data.sound]);
      if(data.resolution) state.resolution=data.resolution;
      if(data.error) {state.error=data.error; console.warn(data.error);}
      if(data.playing) {
        state.ready=true;
        if(record) {
          const sink=player.context.createMediaStreamDestination();
          player.output.connect(sink);
          const canvas=document.querySelector('canvas[aria-label="Portal 2 opening"]');
          const stream=canvas.captureStream(60);
          stream.addTrack(sink.stream.getAudioTracks()[0]);
          writer=new MediaRecorder(stream,{mimeType:'video/webm;codecs=vp8,opus',videoBitsPerSecond:6500000,audioBitsPerSecond:160000});
          writer.ondataavailable=({data})=>{
            pending=pending.then(async()=>{
              const raw=new Uint8Array(await data.arrayBuffer());
              let part='';
              for(let j=0;j<raw.length;j+=16384) part+=String.fromCharCode(...raw.subarray(j,j+16384));
              await window.capturePart(btoa(part));
            });
          };
        }
        window.startReplayCapture=()=>{
          state.start=time();
          if(writer) writer.start(1200);
        };
      }
      if(data.tick!==undefined) state.ticks.push({ms:time(),tick:data.tick,frames:data.frames});
      if(data.replayEnd) {
        state.end={ms:time(),...data.replayEnd};
        state.audio={...audio};
        if(writer) {
          writer.onstop=()=>pending.then(()=>{state.complete=true;});
          writer.stop();
        } else state.complete=true;
      }
    };
    window.measureCampaign.replay=Uint8Array.from(atob(encoded),ch=>ch.charCodeAt(0));
  },{encoded:bytes.toString('base64'),record});
  const snapshot=async name=>page.screenshot({path:join(out,name+'.jpg'),quality:82});
  const collect=async()=>{
    const state=await page.evaluate(()=>window.replayLog);
    writeFileSync(join(out,'progress.json'),JSON.stringify({row,...state}));
    assert(!state.error,state.error);
    return state;
  };
  await page.getByRole('button',{name:'Play opening'}).click();
  await page.waitForFunction(()=>window.replayLog?.ready || window.replayLog?.error,null,{timeout:75000});
  await collect();
  await page.evaluate(()=>window.startReplayCapture());
  await page.getByRole('button',{name:'Start playing'}).click();
  const started=Date.now();
  let state,last=-1,changed=started,i=0;
  do {
    await page.waitForFunction(()=>window.replayLog?.complete || window.replayLog?.error,null,
      {timeout:i?5000:950}).catch(err=>{if(err.name!=='TimeoutError') throw err;});
    state=await collect();
    const tick=state.ticks.at(-1)?.tick??-1;
    if(!state.complete) await snapshot('frame-'+String(i).padStart(3,'0'));
    console.log(i++,state.maps.at(-1),tick,'of',row.ticks,'views',state.views.length,'audio cues',state.sounds.length);
    if(tick!==last) {last=tick;changed=Date.now();}
    if(onStall && Date.now()-changed>=15000) {await onStall(); onStall=null;}
    assert(Date.now()-changed<28000,'Replay tick stalled');
    assert(Date.now()-started<45000+row.ticks*40,'Playback timeout');
  } while(!state.complete);
  assert.equal(state.maps.at(-1),row.map);
  assert(Math.abs(state.end.lastTick-row.ticks)<=8,'Replay ended early or after its last tick');
  assert(state.end.ms-state.start>=row.ticks*1000/60-850,'Unexpected playback speed');
  assert(state.views.length>1 && state.views.some(view=>view.pose.some((v,i)=>Math.abs(v-state.views[0].pose[i])>0.1)),'Camera did not move');
  console.log('Verified replay',row.file,state.end,state.resolution,state.audio);
}
