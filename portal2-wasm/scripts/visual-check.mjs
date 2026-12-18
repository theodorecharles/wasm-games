// Optional test for the two saved portal views. Decode small, fixed crops
// from the captured stills in the same order as the client poses. Nothing runs in the player.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';

export function idleChange(gray,pixels) {
  assert(Number.isInteger(pixels) && pixels>0 && gray.length%pixels===0,'Incomplete model crop');
  const frames=gray.length/pixels;
  assert(frames>=8,'Need eight idle samples');
  let peak=0;
  for(let offset=pixels;offset<gray.length;offset+=pixels) {
    let delta=0;
    for(let i=offset;i<offset+pixels;i++) delta+=Math.abs(gray[i]-gray[i-pixels]);
    peak=Math.max(peak,delta/pixels);
  }
  // A restored model restarting its first action reached 15 out of 255
  // in this view. Normal idle motion and JPEG noise stayed below one.
  return {frames,peak,steady:peak<5};
}

function decode(out,images,crop) {
  const [width,height]=crop;
  const gray=execFileSync('ffmpeg',['-v','error','-threads','1','-f','image2pipe','-c:v','mjpeg','-i','pipe:0',
    '-vf','scale=480:270,crop='+crop.join(':')+',format=gray','-f','rawvideo','pipe:1'],{
    input:Buffer.concat(images.map(({file})=>readFileSync(join(out,file))))
  });
  assert.equal(gray.length,width*height*images.length,'Incomplete capture');
  return gray;
}

export function checkIdle(out,samples) {
  const idle=samples.filter(s=>s.section==='idle').slice(2);
  assert(idle.length>=8 && idle.at(-1).view.elapsed-idle[0].view.elapsed>=42,'Short idle sample');
  for(const {view,file} of idle) {
    assert.match(file,/^idle-[0-9]+\.jpg$/);
    assert.deepEqual(view.pose,idle[0].view.pose,'Camera moved during the idle check');
  }
  return idleChange(decode(out,idle,[210,118,260,150]),210*118);
}

export function checkExitView(out,samples) {
  // At this angle, a patch just below the reticle is inside the ellipse
  // and clear of the player model. Without clipping it shows the near-black
  // back of the wall. Valid frames have lit details on the far side.
  const flight=samples.filter(({view,section})=>section==='flight' &&
    view.map==='sp_a1_intro6' && view.pose[2]<-200 && view.pose[2]>-355 && Math.abs(view.pose[3]-70)<2);
  assert(flight.length>=2,'Need two frames approaching the floor portal');
  for(const {file} of flight) assert.match(file,/^flight-[0-9]+\.jpg$/);
  const gray=decode(out,flight,[48,52,216,156]);
  return exitLight(gray);
}

export function exitLight(gray) {
  const size=48*52;
  assert(gray.length>=2*size && gray.length%size===0,'Incomplete portal crop');
  const lit=Array.from({length:gray.length/size},(_,i)=>{
    const crop=gray.subarray(i*size,(i+1)*size);
    return crop.filter(v=>v>=18).length/crop.length;
  });
  return {lit,visible:lit.filter(fraction=>fraction>0.35).length>=2};
}
