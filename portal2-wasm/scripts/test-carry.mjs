import {join} from 'node:path';
import assert from 'node:assert/strict';

// Leave the player paused for a human handoff. The source save remains
// untouched even if Chrome closes. The new save is marked as a test.
export async function testCarry(page,out) {
  const image=name=>page.screenshot({path:join(out,name+'.jpg'),quality:86});
  const start=page.getByRole('button',{name:'Start playing'});
  const rect=await start.boundingBox();
  let x=rect.x+rect.width/2;
  const y=rect.y+rect.height/2;
  const turn=async yaw=>{
    x-=yaw/0.066;
    await page.mouse.move(x,y,{steps:18});
    await page.waitForTimeout(720);
  };
  await start.click();
  await page.waitForFunction(()=>document.pointerLockElement?.tagName==='CANVAS');
  await page.waitForTimeout(1650);
  await image('restored');
  await turn(125);
  await image('wall');
  await page.waitForTimeout(8500);
  await turn(-125);
  await image('after-idle');
  await turn(-59);
  await page.keyboard.down('w');
  try {await page.waitForTimeout(810);} finally {await page.keyboard.up('w');}
  await page.waitForTimeout(800);
  await image('walk');
  assert(await page.evaluate(()=>document.pointerLockElement?.tagName==='CANVAS'),'Player already paused');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Save',exact:true}).click();
  await page.getByText(/^Backup verified · player-save-/).waitFor({timeout:10000});
  await image('paused');
}
