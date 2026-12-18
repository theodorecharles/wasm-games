// Keep the same origin and profile. Shut down Chrome and the entire
// first WASM runtime before opening the second copy of the game.
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {showOnDisplay} from './foreground.mjs';
import {campaignInputs} from './game-input.mjs';

export async function checkSave({chromium,options,display,url,game,runtimeDirectory,out}) {
  const profile=mkdtempSync(join(out,'profile-'));
  const {paths}=JSON.parse(readFileSync(join(runtimeDirectory,'archives-sample.json')));
  const {files,...layout}=campaignInputs(game,paths,['sp_a1_intro2.bsp']);
  async function run(hostTest) {
    const context=await chromium.launchPersistentContext(profile,{...options,serviceWorkers:'block',acceptDownloads:false});
    try {
      const page=context.pages()[0] || await context.newPage();
      await showOnDisplay(page,display);
      const errors=[];
      page.on('pageerror',e=>errors.push(e.message));
      page.on('console',m=>{if(m.type()==='warning' || m.type()==='error') console.log(m.text().slice(0,210));});
      await page.goto(url);
      const input=await page.evaluateHandle(()=>Object.assign(document.createElement('input'),{type:'file',multiple:true}));
      await input.setInputFiles(files.map(([name])=>join(game,name)));
      const result=await input.evaluate((input,fixture)=>new Promise((resolve,reject)=>{
        const worker=new Worker(new URL('private/factories/factory-worker.mjs',location.href),{type:'module'});
        const timeout=setTimeout(()=>{worker.terminate();reject(Error('Checkpoint load timed out'));},70000);
        worker.onerror=e=>{clearTimeout(timeout);worker.terminate();reject(Error(e.message));};
        worker.onmessage=({data})=>{
          clearTimeout(timeout);
          worker.terminate();
          if(data.error) reject(Error(data.error));
          else resolve(data.result);
        };
        worker.postMessage({...fixture,inputs:[...input.files],entries:[]});
      }),{...layout,hostTest});
      assert.deepEqual(errors,[]);
      assert(result.messages.includes('Game host unloaded'));
      assert(result.messages.includes('Game app systems stopped'));
      assert(!result.messages.some(line=>/Engine fatal:|Reference Count for Material|Leaking \d+ /.test(line)));
      console.log(hostTest,result.host);
      return result.host;
    } finally {
      await context.close();
    }
  }
  try {
    const saved=await run('save');
    assert(Math.abs(saved.before[4]-saved.view[4])>15,'Camera did not turn before save');
    const restored=await run('restore');
    assert.deepEqual(restored.checkpoint,saved.checkpoint);
    assert(saved.view.every((v,i)=>Math.abs(v-restored.view[i])<2),'Restored player pose changed');
    writeFileSync(join(out,'save.json'),JSON.stringify({map:'sp_a1_intro2',saved,restored},null,2)+'\n');
  } finally {
    rmSync(profile,{recursive:true,force:true});
  }
}
