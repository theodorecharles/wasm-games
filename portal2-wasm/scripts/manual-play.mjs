// The player drives. Only this task's local Chrome profile exposes the
// save callback. The game already committed each copy to IndexedDB.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,statfsSync,writeFileSync} from 'node:fs';
import {basename,dirname,join} from 'node:path';
import {savedMap} from './save-map.mjs';
import {stageChamber} from './chamber-input.mjs';
import {showOnDisplay} from './foreground.mjs';

export function archiveSave(root,previousHash,{encoded,checkpoint,views,...metrics}) {
  const bytes=Buffer.from(encoded,'base64');
  const map=savedMap(bytes);
  assert.equal(createHash('sha256').update(bytes).digest('hex'),checkpoint.hash);
  assert.notEqual(previousHash,checkpoint.hash);
  assert.equal(bytes.length,checkpoint.size);
  assert(Number.isSafeInteger(checkpoint.saved) && /^[0-9]{13}$/.test(String(checkpoint.saved)));
  assert(['/userdata/save/browser.sav','/userdata/SAVE/browser.sav'].includes(checkpoint.path));
  const view=views.at(-1);
  assert.equal(map,view.map);
  assert(view.pose.length===6 && view.pose.every(Number.isFinite));
  const dir=join(root,'player-save-'+checkpoint.saved);
  mkdirSync(dir,{mode:0o700});
  const write=(name,data)=>writeFileSync(join(dir,name),data,{flag:'wx',mode:0o600});
  write('chamber.sav',bytes);
  assert(bytes.equals(readFileSync(join(dir,'chamber.sav'))));
  write('views.json',JSON.stringify(views));
  write('play.json',JSON.stringify(metrics));
  write('checkpoint.json',JSON.stringify({checkpoint,previousHash,savedView:view.pose,elapsed:view.elapsed,map:view.map},null,2));
  return basename(dir);
}

export async function manualPlay({page,game,out,display,wakeup=false}) {
  const from=process.env.PORTAL2_CHECKPOINT;
  const check=process.env.PORTAL2_CARRY_TEST==='1';
  const runtime=process.env.PORTAL2_SNAPSHOT ?? 'solo-'+basename(out).split('-').at(-1);
  const session='manual-solo-'+basename(out).split('-').at(-1);
  if(check) assert.equal(from,'player-save-1797127276224','Use the saved carry regression');
  const initial=await stageChamber(page,from,'solo');
  const airlock=process.env.PORTAL2_AIRLOCK_TEST==='1';
  if(airlock) assert.equal(initial.map,'sp_a1_intro7');
  let previousHash=initial.checkpoint.hash,testing=check || airlock || wakeup;
  const choose=page.waitForEvent('filechooser');
  await page.getByRole('button',{name:'Choose Portal 2 folder'}).click();
  await (await choose).setFiles(game,{timeout:25000});
  await page.getByText(/Local installation ready/).waitFor({timeout:20000});
  await page.getByRole('combobox',{name:'Game resolution'}).selectOption('1080');
  await page.exposeFunction('keepSoloSave',data=>{
    const disk=statfsSync(out);
    assert(disk.bavail*disk.bsize>250*1024**3,'Low disk space');
    const id=archiveSave(dirname(out),previousHash,{...data,session,runtime,automated:testing});
    previousHash=data.checkpoint.hash;
    console.log('Player save verified',id,data.views.at(-1).map,previousHash);
    return id;
  });
  await page.evaluate(async()=>{
    const {readSave}=await import(new URL('private/factories/game-saves.mjs',location.href));
    const note=document.createElement('div');
    note.style.cssText='margin-top:12px;font:15px system-ui;color:#b1e6fc;max-width:390px';
    let map,resolution,views=[],sounds=[],queue=Promise.resolve();
    window.measureCampaign=(data,audio)=>{
      if(data.error) {
        console.warn('Player error',JSON.stringify(views.at(-1)),data.error.slice(0,1300));
        if(window.airlock) window.airlock.failure=data.error.slice(0,512);
      }
      if(data.map) {map=data.map;console.warn('Player map',map);}
      if(data.resolution) resolution=data.resolution;
      if(data.view) {
        views.push({...data.view,map});
        if(window.airlock) window.airlock.view=views.at(-1);
        if(views.length>18000) views.splice(0,3000);
      }
      if(data.sound) {
        sounds.push({tick:views.at(-1)?.elapsed,sound:data.sound});
        if(sounds.length>16000) sounds.splice(0,2000);
      }
      if(!data.saved) return;
      const report={views:views.slice(),sounds:sounds.slice(),audio:{...audio},resolution};
      note.textContent='Verifying local backup…';
      queue=queue.then(async()=>{
        const {bytes,hash,path,saved}=await readSave('solo');
        if(saved!==data.saved) throw Error('A newer save replaced this one.');
        let raw='';
        for(let i=0;i<bytes.length;i+=8192) raw+=String.fromCharCode(...bytes.subarray(i,i+8192));
        const id=await window.keepSoloSave({...report,encoded:btoa(raw),checkpoint:{path,hash,saved,size:bytes.length}});
        note.textContent='Backup verified · '+id;
      }).catch(error=>{note.textContent='Backup failed. Stay here and report this. '+error.message;});
    };
    window.showPlayerNote=()=>{
      note.textContent='At the exit, press Esc and Save. Wait for “Backup verified”.';
      document.querySelector('section[aria-label="Opening campaign"] h2').parentElement.append(note);
    };
  });
  await page.getByRole('button',{name:/^Continue ·/}).click();
  await page.getByRole('heading',{name:'Game restored'}).waitFor({timeout:70000});
  await page.getByRole('slider',{name:'Volume'}).fill('60');
  await page.evaluate(()=>window.showPlayerNote());
  await showOnDisplay(page,display);
  if(wakeup) {
    const {testWakeup}=await import('./test-wakeup.mjs');
    await testWakeup(page,out,initial);
    return;
  }
  if(airlock) {
    const {testAirlock}=await import('./test-airlock.mjs');
    await testAirlock(page,out);
    testing=false;
  } else if(check) {
    const {testCarry}=await import('./test-carry.mjs');
    await testCarry(page,out);
    testing=false;
  }
  console.log('Ready for player',from);
}
