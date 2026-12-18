// Live solo regression. Restore an existing normal checkpoint, carry the
// core through the ruins and operate the socket using normal input.
import assert from 'node:assert/strict';
import {join} from 'node:path';
import {writeFileSync} from 'node:fs';
import {chamberDriver} from './chamber-driver.mjs';

const walk=(x,y,range=46,pitch=6,patience=450)=>({x,y,range,pitch,patience,hop:true,wait:12});
const look=(name,x,y,pitch)=>({name,x,y,pitch,look:true});
const route=()=>[
  walk(6970,1190,52,8,520),walk(7490,1204,75),walk(8138,1240,54),
  look('control-room',8384,1130,7),
  walk(8320,1248,54,9,610),walk(8560,1240),walk(8880,1184,53),
  walk(9112,1220,53),walk(9300,1040),walk(9536,792,54),
  walk(9800,872),walk(10240,1224,72),walk(10536,1324,72),walk(10812,1346,45),
  look('shaft',10816,1088,27),walk(10816,996,28,20),walk(10956,1004,28,28),
  walk(10960,1330,42,38),walk(10730,1320,55,22,600),walk(10640,1200,50,16),
  walk(10450,1100,48,17),walk(10180,1215,52,15),walk(9740,1215,48,18),
  walk(9695,1335,42,18),walk(9350,1340,48,14),walk(8985,1340,40,8),
  walk(8970,1116,28,24),
  {name:'socket',x:8960,y:1024,pitch:40,wait:120},
  look('docked',8960,1024,40)
];

export async function testWakeup(page,out,initial) {
  assert.equal(initial.map,'sp_a1_wakeup');
  const start=page.getByRole('button',{name:'Start playing'});
  const image=id=>page.screenshot({path:join(out,id+'.jpg'),quality:87,timeout:3000});
  const steps=route();
  const guide=chamberDriver(page,image,await start.boundingBox(),null,'wakeup',steps);
  await page.evaluate(()=>{window.airlock={};});
  await start.click();
  await page.waitForFunction(()=>document.pointerLockElement?.tagName==='CANVAS');
  const views=[];
  let last=-1,t0=Date.now(),changed=t0,capture=0,arrival=null;
  let lifted=false,watching=false;
  const limit=t0+290000;
  try {
    while(Date.now()<limit) {
      const {view,failure,locked}=await page.evaluate(()=>({...window.airlock,locked:!!document.pointerLockElement}));
      assert(!failure,failure);
      assert(locked,'Unexpected pause or return to menu');
      if(view && view.elapsed>last) {
        last=view.elapsed;
        changed=Date.now();
        views.push(view);
        if(last>=capture) {
          capture=last+330;
          await image('live-'+String(last).padStart(5,'0'));
          console.log('Live',view.map,view.tick,view.pose.map(Math.round));
          writeFileSync(join(out,'views.json'),JSON.stringify(views));
        }
        const [x,y,z]=view.pose;
        if(view.map==='sp_a2_intro') {
          if(x!==0 && !arrival) arrival=view;
          if(arrival && view.elapsed-arrival.elapsed>=210) break;
        } else if(view.map==='sp_a1_wakeup') {
          if(z<0 && x<9190) watching=true;
          if(watching && z>302 && x<9240 && x>8800) lifted=true;
          await guide(view);
        }
      }
      assert(Date.now()-changed<38000,'No new player views');
      await page.waitForTimeout(28);
    }
  } finally {
    await page.keyboard.up('w').catch(()=>{});
    writeFileSync(join(out,'views.json'),JSON.stringify(views));
    await page.evaluate(()=>{delete window.airlock;}).catch(()=>{});
  }
  assert(lifted && arrival,'Wake-up ride or level change incomplete');
  await image('arrival');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Save',exact:true}).click();
  await page.getByText(/^Backup verified · player-save-/).waitFor({timeout:15000});
  console.log('Verified live transition and saved sp_a2_intro');
}
