import assert from 'node:assert/strict';
import {join} from 'node:path';
import {chamberDriver} from './chamber-driver.mjs';

export async function testAirlock(page,out) {
  const start=page.getByRole('button',{name:'Start playing'});
  const image=id=>page.screenshot({path:join(out,id+'.jpg'),quality:86});
  const guide=chamberDriver(page,image,await start.boundingBox(),null,'core-airlock');
  await page.evaluate(()=>{window.airlock={};});
  await start.click();
  await page.waitForFunction(()=>document.pointerLockElement?.tagName==='CANVAS');
  let tick=-1,arrived=false;
  const limit=Date.now()+65000;
  try {
    while(Date.now()<limit) {
      const {view,failure,locked}=await page.evaluate(()=>({...window.airlock,locked:!!document.pointerLockElement}));
      assert(!failure,failure);
      assert(locked,'Game paused during the airlock test');
      if(view && view.elapsed>tick) {
        tick=view.elapsed;
        if(view.map==='sp_a1_wakeup' && view.pose[0]!==0) {arrived=true;break;}
        if(view.map==='sp_a1_intro7') await guide(view);
      }
      await page.waitForTimeout(27);
    }
  } finally {
    await page.keyboard.up('w');
    await page.evaluate(()=>{delete window.airlock;});
  }
  assert(arrived,'Did not reach sp_a1_wakeup');
  await page.waitForTimeout(2400);
  await image('wakeup');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Save',exact:true}).click();
  await page.getByText(/^Backup verified · player-save-/).waitFor({timeout:10000});
}
