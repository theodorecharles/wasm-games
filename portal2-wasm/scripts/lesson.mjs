// Controller for the private browser check. Inputs go through real Chrome
// devices. Observe the game camera and native scene outputs as a player would.
export function lessonDriver(page,door=false,chamber=false,vault=false,cube=null) {
  const cues=new Set();
  const path=[[-1420,4220],[-1420,4595],[-1010,4595],[-1010,4432],[-655,4432]];
  let transferred=false;
  let mx=960,my=540,busy=false,walking=false,lastUse=-Infinity,lastJump=-Infinity;
  let aimed=-Infinity,step='',started=0,entered=0,speech=0;
  const deg=180/Math.PI;
  const angle=n=>((n+540)%360)-180;
  async function walk(down) {
    if(walking===down) return;
    walking=down;
    await page.keyboard[down?'down':'up']('w');
  }
  async function steer(pose,pitch,yaw) {
    const dx=Math.round(angle(pose[4]-yaw)/0.066);
    const dy=Math.round((pitch-pose[3])/0.066);
    if(Math.abs(dx)+Math.abs(dy)<24) return false;
    mx+=dx;
    my+=dy;
    await page.mouse.move(mx,my,{steps:Math.max(1,Math.ceil(Math.max(Math.abs(dx),Math.abs(dy))/240))});
    return true;
  }
  const exit=[[-688,4100],[-688,3930],[-688,3600]];
  let phase='approach',since=0;
  async function puzzle(pose,t) {
    const [x,y,z]=pose;
    const set=value=>{phase=value;since=t;console.log('Puzzle',phase,t,pose);};
    const turn=async (pitch,yaw)=>{
      if(await steer(pose,pitch,yaw)) {
        aimed=t;
        if(Math.abs(angle(yaw-pose[4]))>24) await walk(false);
        return true;
      }
    };
    if(phase==='done') return;
    if(phase==='exit') {
      while(exit.length && Math.hypot(x-exit[0][0],y-exit[0][1])<42) exit.shift();
      if(!exit.length) {
        await walk(false);
        set('done');
        return;
      }
      const [tx,ty]=exit[0];
      if(!await turn(5,Math.atan2(ty-y,tx-x)*deg)) await walk(true);
      return;
    }
    const back=phase==='carry' || phase==='place';
    const [tx,ty,tz]=back?[-624,4432,2700]:[-496,4112,2693];
    const range=Math.hypot(tx-x,ty-y);
    const yaw=Math.atan2(ty-y,tx-x)*deg;
    if(phase==='approach' || phase==='carry') {
      if(range<(back?102:83)) {
        await walk(false);
        set(back?'place':'grab');
        return;
      }
      if(await turn(back?3:14,yaw)) return;
      // Let the dispenser finish its cycle and the announcer finish speaking.
      if(back || cues.has('completeprehub12') || t>=3780) await walk(true);
      return;
    }
    if(t-since<36) return;
    if(phase==='grab' || phase==='place') {
      if(await turn(back?20:Math.atan2(z-tz,range)*deg,yaw)) return;
      await cube(phase);
      console.log('Use',phase,'distance',range.toFixed(1));
      await page.keyboard.press('e',{delay:85});
      set(back?'dropped':'holding');
    } else if(phase==='holding') {
      await cube(phase);
      set('carry');
    } else if(phase==='dropped' && t-since>96) {
      await cube(phase);
      set('exit');
    }
  }
  return async ({scene,view})=>{
    if(scene) {
      console.log(scene);
      const cue=/^Campaign scene (start|complete) scenes\/npc\/announcer\/openingexercise(\d\d)\.vcd$/i.exec(scene);
      if(cue) cues.add(cue[1]+cue[2]);
      const speaker=/^Campaign scene (start|complete) scenes\/npc\/sphere03\/([\w]+)\.vcd$/i.exec(scene);
      if(speaker) cues.add(speaker[1]+speaker[2].toLowerCase());
      const announcer=/^Campaign scene (start|complete) scenes\/npc\/announcer\/([\w]+)\.vcd$/i.exec(scene);
      if(announcer) cues.add(announcer[1]+announcer[2].toLowerCase());
      return;
    }
    if(view && !vault && view.elapsed>480 && !cues.size) throw Error('No campaign dialogue output');
    if(busy || !view || (!vault && !cues.has('complete02'))) return;
    const {elapsed,pose}=view;
    busy=true;
    try {
      if(vault) {
        if(elapsed<90) return;
        const [x,y]=pose;
        if(elapsed%120<6) console.log('Vault',elapsed,pose,path.length);
        if(!transferred && x<-1190 && y<4220) {
          transferred=true;
          await walk(false);
          aimed=elapsed;
          return;
        }
        if(elapsed-aimed<25) {
          if(cube && transferred && !path.length && walking) {
            const [tx,ty,stop]=phase==='approach'?[-496,4112,83]:phase==='carry'?[-624,4432,102]:[0,0,0];
            if(stop && Math.hypot(tx-x,ty-y)<stop) await walk(false);
          }
          return;
        }
        // Follow the outer wall around the glass enclosure. Let the door's
        // own trigger and native portal pair handle the crossing.
        if(transferred) {
          while(path.length && Math.hypot(x-path[0][0],y-path[0][1])<46) path.shift();
          if(!path.length) {
            if(!cube) return await walk(false);
            if(walking && phase==='approach' && elapsed<3150) {
              await walk(false);
              aimed=elapsed;
              return;
            }
            return await puzzle(pose,elapsed);
          }
        }
        const [tx,ty]=transferred?path[0]:[-1137,4352];
        const dx=transferred?tx-x:Math.max(tx-x,20);
        const yaw=Math.atan2(ty-y,dx)*deg;
        if(await steer(pose,4,yaw)) {
          if(Math.abs(angle(yaw-pose[4]))>35) await walk(false);
          aimed=elapsed;
          return;
        }
        await walk(transferred || elapsed>1890);
        return;
      }
      // Keep the first 330 seconds identical to the ride benchmark. Once
      // the wall actually breaks, walk out and look down into the vault.
      if(chamber && elapsed>=19800 && cues.has('completeopeningwallhitthree01')) {
        const [x,y,z]=pose;
        if((elapsed-19800)%180<8) console.log('Chamber approach',elapsed,pose);
        if(z<2920 || x>=-1280) {
          await walk(false);
          if(elapsed-aimed>30 && await steer(pose,0,0)) aimed=elapsed;
          return;
        }
        if(elapsed-aimed<24) return;
        const yaw=Math.atan2(4400-y,-1232-x)*deg;
        if(await steer(pose,28,yaw)) {aimed=elapsed;return;}
        await walk(true);
        if(elapsed>19860 && x<-1390 && elapsed-lastJump>120) {
          lastJump=elapsed;
          await page.keyboard.press('Space',{delay:85});
        }
        return;
      }
      if(pose[0]>-7000) {
        if(!door || !cues.has('startopeninghello01')) return;
        if(cues.has('startintro_ride01')) {
          if(!entered) {
            entered=elapsed;
            await walk(false);
            await steer(pose,-8,10);
            return;
          }
          if(elapsed-entered<30) return;
          await walk(elapsed-entered<90 && pose[0]<-5820);
          if(cues.has('startintro_ride08') && !speech) speech=elapsed;
          const prompt=cues.has('completeintro_ride08') || (speech && elapsed-speech>=360);
          if(prompt && !cues.has('startopeningcloseenough01') && elapsed-lastJump>108) {
            console.log('Jump prompt',elapsed,pose);
            lastJump=elapsed;
            await page.keyboard.press('Space',{delay:85});
          }
          return;
        }
        if(elapsed-aimed<28) return;
        // The moving room has translated 512 units north of its BSP origin.
        const dx=-5967-pose[0],dy=1978-pose[1];
        if(await steer(pose,0,Math.atan2(dy,dx)*deg)) {aimed=elapsed;return;}
        if(Math.hypot(dx,dy)>60) {
          await walk(true);
          if(elapsed-lastJump>130) {
            lastJump=elapsed;
            await page.keyboard.press('Space',{delay:85});
          }
        } else {
          await walk(false);
          if(elapsed-lastUse>90) {
            lastUse=elapsed;
            console.log('Using door',elapsed,pose);
            await page.keyboard.press('e',{delay:85});
          }
        }
        return;
      }
      const next=cues.has('complete08')?'bed':cues.has('start06')?'listen':cues.has('complete05')?'art':
        cues.has('complete04')?'level':cues.has('complete03')?'down':'up';
      if(step!==next) {
        started=elapsed;
        step=next;
        console.log('Lesson',step,elapsed,pose);
      }
      if(elapsed-started<15) return;
      if(step==='listen') return await walk(false);
      if(elapsed-aimed<28) return;
      if(step==='up' || step==='down' || step==='level') {
        if(await steer(pose,step==='up'?-78:step==='down'?78:0,pose[4])) aimed=elapsed;
        return;
      }
      const art=step==='art';
      const [x,y,z]=art?[-8532,1649,96]:[-8628,1704,58];
      const dx=x-pose[0],dy=y-pose[1],distance=Math.hypot(dx,dy);
      const yaw=Math.atan2(dy,dx)*deg,pitch=Math.atan2(pose[2]-z,distance)*deg;
      if(await steer(pose,pitch,yaw)) {
        aimed=elapsed;
        if(Math.abs(angle(yaw-pose[4]))>30) await walk(false);
        return;
      }
      if(distance>(art?119:56)) {
        await walk(true);
        if(elapsed-started>150 && elapsed-lastJump>120) {
          lastJump=elapsed;
          await page.keyboard.press('Space',{delay:90});
        }
        return;
      }
      await walk(false);
      if(!art && elapsed-lastUse>90) {
        console.log('Using bed',elapsed,pose);
        lastUse=elapsed;
        await page.keyboard.press('e',{delay:90});
      }
    } finally {busy=false;}
  };
}
