import {strict as assert} from 'node:assert';
import {join} from 'node:path';
import {writeFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';

// Check the actual recording, including the loading and reentry frames.
export function inspectRecording(out) {
  const data=execFileSync('ffmpeg',['-loglevel','error','-i',join(out,'room.webm'),
    '-vf','scale=8:8:flags=area','-pix_fmt','rgb24','-f','rawvideo','-']);
  const colors=[[255,0,255],[0,255,0],[255,0,0],[0,0,255],[255,255,0]];
  const flashes=[];
  let visible=0,black=0;
  assert(data.length>192 && data.length%192===0);
  for(let i=0;i<data.length;i+=192) {
    let test=0,lit=0,empty=0;
    for(let j=i;j<i+192;j+=3) {
      const [r,g,b]=data.subarray(j,j+3);
      if(colors.some(([x,y,z])=>Math.abs(x-r)+Math.abs(y-g)+Math.abs(z-b)<45)) test++;
      if(r+g+b>180) lit++;
      if(r+g+b<9) empty++;
    }
    if(empty>32) black++;
    if(test>36) flashes.push(i/192);
    if(lit>30) visible++;
  }
  const report={frames:data.length/192,visible,black,flashes};
  writeFileSync(join(out,'frames.json'),JSON.stringify(report)+'\n');
  assert.deepEqual(flashes,[],'Startup test colors appeared on screen');
  assert(black<report.frames*.025,'Missing illuminated surfaces during motion');
  assert(visible>report.frames/3,'Room barely visible in recording');
}

export async function checkRoom(page,out) {
  const log=[],begin=Date.now();
  const room=page.locator('canvas[data-pose]');
  async function note(name) {
    const pose=JSON.parse(await room.getAttribute('data-pose'));
    console.log(name,JSON.stringify(pose));
    log.push({name,elapsed:Date.now()-begin,...pose});
    await page.screenshot({path:join(out,name+'.jpg'),quality:88});
    return pose;
  }
  async function hold(key,ms) {
    await page.keyboard.down(key);
    try {await page.waitForTimeout(ms);} finally {await page.keyboard.up(key);}
  }
  async function until(condition) {
    await page.waitForFunction(([field,min])=>{
      const data=document.querySelector('canvas[data-pose]')?.dataset.pose;
      return data && JSON.parse(data)[field]>=min;
    },condition,{timeout:6000});
  }
  await page.getByText('Explore textured room').click();
  await room.waitFor({timeout:18000});
  await page.waitForTimeout(650);
  const start=await note('start');
  await hold('w',500);
  const moved=await note('forward');
  await hold('ArrowLeft',1100);
  await note('door');
  await page.keyboard.down('c');
  await page.waitForTimeout(440);
  const down=await note('crouch');
  await page.keyboard.up('c');
  await hold('ArrowLeft',1050);
  const up=await note('bed');
  await page.keyboard.press('Space');
  await until(['z',start.z+12]);
  const jumped=await note('jump');
  await until(['ground',1]);
  await page.keyboard.press('r');
  await page.waitForTimeout(500);
  const reset=await note('reset');
  await page.keyboard.down('a');
  try {await until(['contacts',12]);} finally {await page.keyboard.up('a');}
  const blocked=await note('boundary');
  await page.mouse.move(850,360);
  await page.mouse.down();
  await page.mouse.move(1275,510,{steps:12});
  await page.mouse.up();
  await until(['pitch',21]);
  const turned=await note('drag');
  await page.keyboard.press('Escape');
  await page.getByText('Explore textured room').click();
  await room.waitFor({timeout:18000});
  await until(['ground',1]);
  const reopened=await note('reopened');
  await page.getByText('Back to inspection',{exact:true}).click();
  await room.waitFor({state:'detached'});
  const fps=(turned.frames-start.frames)*1000/(log.find(v=>v.name==='drag').elapsed-log[0].elapsed);
  console.log('Recorded rate',fps.toFixed(1),'room frames/second');
  writeFileSync(join(out,'walk.json'),JSON.stringify(log,null,2)+'\n');
  assert(log.every(p=>p.triangles===36028),'Expected Source material draws on every frame');
  assert(start.ground && Math.abs(start.z-28)<1);
  assert(moved.x>start.x+2);
  assert(down.crouch && down.eye<start.eye-20);
  assert(!up.crouch && Math.abs(up.eye-start.eye)<1);
  assert(jumped.z>start.z+5);
  assert(Math.abs(blocked.y-1790)<1 && blocked.contacts>=12);
  assert(turned.yaw<reset.yaw-55 && turned.pitch>=21);
  assert(reopened.contacts===0 && Math.abs(reopened.x-start.x)<.1 && Math.abs(reopened.y-start.y)<.1);
  assert(Math.abs(reset.x-start.x)<.1 && Math.abs(reset.y-start.y)<.1 && Math.abs(reset.yaw-start.yaw)<.1);
}
