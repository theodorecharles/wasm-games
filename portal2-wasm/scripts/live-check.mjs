// Exercise the same interactive player the owner will inherit after the
// check. Chrome is launched with a fresh context. No recording is needed.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {validateSave} from '../native/game-saves.mjs';
import {writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {showOnDisplay} from './foreground.mjs';
import {cases,checkpoints,atCheckpoint} from './campaign-cases.mjs';
import {stageChamber} from './chamber-input.mjs';
import {checkIdle,checkExitView} from './visual-check.mjs';
import {verifyPit} from './crossing-check.mjs';
import {traceStall} from './worker-stall.mjs';
import {chamberDriver} from './chamber-driver.mjs';
import {lessonDriver} from './lesson.mjs';
import {elevatorTrips,speechMatches,soundContributions} from './voice-check.mjs';

// Chrome can expose the pointer lock one frame before dispatching its
// change event. Only start measuring after the player has also resumed.
const isPlaying=()=>document.pointerLockElement?.tagName==='CANVAS' &&
  document.documentElement.dataset.shellEngineState==='gameplay';

// The engine counts host frames. Samples arrive every six simulation
// ticks, so report the gap between maps separately from the pace in each.
export function frameStats(views) {
  const spans=[];
  let previous,first,current;
  for(const view of views) {
    if(!previous || view.map!==previous.map) {
      first=view;
      current={map:view.map,gapMs:previous?view.ms-previous.ms:null,frames:0,durationMs:0,fps:null,maxHeap:0};
      spans.push(current);
    }
    current.frames=view.frames-first.frames;
    current.durationMs=view.ms-first.ms;
    if(current.durationMs>0) current.fps=Math.round(current.frames*10000/current.durationMs)/10;
    current.maxHeap=Math.max(current.maxHeap,view.heap);
    previous=view;
  }
  return spans;
}

async function keepExit(page,out,view,previousHash) {
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Save',exact:true}).click();
  const status=page.getByRole('status').filter({hasText:/Saved on this device at|previous checkpoint|save failed|does not allow/});
  await status.waitFor();
  assert.match(await status.innerText(),/Saved on this device at/);
  const {encoded,...checkpoint}=await page.evaluate(async()=>{
    const {readSave}=await import(new URL('private/factories/game-saves.mjs',location.href));
    const {bytes,hash,saved,path}=await readSave('solo');
    let data='';
    for(let i=0;i<bytes.length;i+=8192) data+=String.fromCharCode(...bytes.subarray(i,i+8192));
    return {encoded:btoa(data),size:bytes.length,hash,saved,path};
  });
  const bytes=Buffer.from(encoded,'base64');
  validateSave(bytes);
  assert.equal(checkpoint.size,bytes.length);
  assert.equal(createHash('sha256').update(bytes).digest('hex'),checkpoint.hash);
  assert.notEqual(checkpoint.hash,previousHash,'Continue did not replace the initial save');
  const report={checkpoint,previousHash,savedView:view.pose,elapsed:view.elapsed,map:view.map};
  writeFileSync(join(out,'chamber.sav'),bytes,{mode:0o600,flag:'wx'});
  writeFileSync(join(out,'checkpoint.json'),JSON.stringify(report,null,2)+'\n',{mode:0o600,flag:'wx'});
  console.log('Saved exit',checkpoint.hash,view.pose);
  const resume=page.getByRole('button',{name:'Resume'});
  const rect=await resume.boundingBox();
  await resume.click();
  await page.waitForFunction(isPlaying);
  return rect;
}

export async function liveCheck({page,display,game,out,name,errors}) {
  const plan=cases[name];
  assert(plan && process.env.PORTAL2_CHECKPOINT?.startsWith(plan.from+'-'),'Expected a '+plan?.from+' checkpoint');
  const initial=await stageChamber(page,process.env.PORTAL2_CHECKPOINT,'solo');
  const choose=page.waitForEvent('filechooser');
  await page.getByRole('button',{name:'Choose Portal 2 folder'}).click();
  await (await choose).setFiles(game,{timeout:20000});
  await page.getByText(/Local installation ready/).waitFor({timeout:20000});
  const selector=page.getByRole('combobox',{name:'Game resolution'});
  const initialHeight=Number(await selector.inputValue());
  const expectedHeight=await page.evaluate(()=>innerWidth>=1920 && innerHeight>=1080?1080:720);
  assert.equal(initialHeight,expectedHeight,'Unexpected default rendering resolution');
  const height=Number(process.env.PORTAL2_HEIGHT||initialHeight);
  if(height!==initialHeight) await selector.selectOption(String(height));
  console.log('Resolution height',{initialHeight,height});
  const second=name==='campaign-second';
  const third=name==='campaign-third';
  const ledge=name==='campaign-ledge';
  const double=name==='campaign-double';
  const {maps:route,ticks:target,cube,drive,lines}=plan;
  const arrival=!plan.vault;
  const lift=plan.firstExit || plan.secondExit;
  const stopOnArrival=route.length>1 && drive!==route.at(-1);
  let active=plan.vault;
  let saved=false;
  const inspect=async id=>{
    // The player pose alone cannot tell whether the cube is in hand.
    if(process.env.PORTAL2_INSPECT_CUBE==='1') await page.screenshot({path:join(out,id+'.jpg'),quality:78});
  };
  const motion=process.env.PORTAL2_MOTION==='1';
  let capturing=false;
  const samples=[];
  async function sampleMotion(view) {
    if(!motion || capturing) return;
    const section=name==='campaign-optics'?
      (view.elapsed>235 && view.elapsed<416?'walk':view.elapsed>480 && view.elapsed<655?'idle':
       view.elapsed>940 && view.elapsed<1060?'near':view.elapsed>=1060 && view.elapsed<1220?'cross':null):
      view.map!=='sp_a1_intro6'?null:view.elapsed>1090 && view.elapsed<1260?'walk':
      view.pose[3]>64 && view.pose[0]>120 && view.pose[0]<178?'aim':
      (plan.from==='campaign-shaft' || view.elapsed>1900) && (view.pose[3]>64 && view.pose[0]<120 || view.pose[3]<-15 && view.pose[2]>190)?'flight':null;
    if(!section || samples.filter(s=>s.section===section).length>=16) return;
    capturing=true;
    try {
      const file=section+'-'+view.elapsed+'.jpg';
      samples.push({section,file,view});
      await page.screenshot({path:join(out,file),quality:88});
    } finally {capturing=false;}
  }
  const driver=lessonDriver(page,false,false,true,cube?inspect:null);
  const guides=new Map();
  const views=[],scenes=[];
  async function checkpoint() {
    const view=views.at(-1);
    assert(atCheckpoint(name,view),'Invalid save location for '+name);
    await page.evaluate(()=>{window.measures.saving=true;});
    try {
      const button=await keepExit(page,out,view,initial.checkpoint.hash);
      saved=true;
      if(plan.endOnSave) await page.evaluate(()=>{window.measures.completed=true;});
      return button;
    }
    finally {await page.evaluate(()=>{window.measures.saving=false;});}
  }
  await page.exposeFunction('guide',async data=>{
    if(data.view) {
      views.push(data.view);
      if(motion) void sampleMotion(data.view).catch(e=>console.warn('Motion sample',e.message));
    }
    if(data.scene) scenes.push({tick:views.at(-1)?.elapsed,line:data.scene});
    if(active) await driver(data);
    if(data.view) await guides.get(data.view.map)?.(data.view);
  });
  await page.evaluate(()=>{
    const metrics=window.measures={rms:[],tick:0,sounds:[],maps:[],levels:[]};
    // Distinguish loss of focus during local QA from a stopped engine.
    const events=new AbortController();
    window.stopObservingPause=()=>events.abort();
    const pause=reason=>{
      if(!metrics.saving && !metrics.completed) metrics.pause={tick:metrics.tick,reason};
    };
    window.addEventListener('blur',()=>pause('window lost focus'),{signal:events.signal});
    window.addEventListener('keydown',e=>{if(e.code==='Escape') pause('Escape');},{signal:events.signal});
    document.addEventListener('visibilitychange',()=>{if(document.hidden) pause('tab hidden');},{signal:events.signal});
    let sum=0,count=0;
    window.measureCampaign=({view,scene,pcm,error,map,sound,resolution},audio)=>{
      if(resolution) metrics.resolution=resolution;
      if(map) {
        metrics.maps.push({map,tick:metrics.tick});
        console.warn('Active map',map,metrics.tick);
      }
      if(sound && /^(start|mix) /.test(sound)) {
        if(sound.startsWith('start ') && sound.includes('/portal_invalid_surface_'))
          metrics.error ||= 'Portal placement rejected at tick '+metrics.tick;
        if(metrics.sounds.length>=8192) metrics.error='Audio event log full';
        else metrics.sounds.push({t:metrics.rms.length/50,sound});
      }
      if(error) {
        const start=error.search(/^\w*Error:/m);
        metrics.error=error.slice(Math.max(0,start)).slice(0,2400);
      }
      if(pcm) {
        // Discard samples immediately. Store one scalar for each 20 ms interval.
        for(let i=0;i<pcm.length;i+=2) {
          sum+=(pcm[i]**2+pcm[i+1]**2)/2;
          if(++count===882) {
            metrics.rms.push(Math.sqrt(sum/count));
            sum=count=0;
          }
        }
      }
      if(view || scene) {
        if(view) {
          metrics.tick=view.elapsed;
          view.map=metrics.maps.at(-1)?.map;
          metrics.pose=view.pose;
        }
        metrics.audio={...audio};
        void window.guide({view,scene}).catch(e=>metrics.error=e.message);
      }
    };
  });
  await page.getByRole('button',{name:/^Continue ·/}).click();
  await page.getByRole('heading',{name:'Game restored'}).waitFor({timeout:70000});
  const volume=page.getByRole('slider',{name:'Volume'});
  await volume.fill('48');
  // Chrome may restore its previous window size during a long map load.
  // Check the task window again before requesting pointer lock.
  const fullscreen=await page.evaluate(({width,height})=>document.hasFocus() &&
    innerWidth>=width-2 && innerHeight>=height-2,{
    width:display.width/display.scale,height:display.height/display.scale
  });
  if(!fullscreen) await showOnDisplay(page,display);
  const start=page.getByRole('button',{name:'Start playing'});
  for(let attempt=0;attempt<2;attempt++) {
    if(drive) {
      const rect=await start.boundingBox();
      if(plan.approach) guides.set(route[0],chamberDriver(page,inspect,rect,checkpoint,plan.approach));
      guides.set(drive,chamberDriver(page,inspect,rect,checkpoint,name));
    }
    await start.click();
    const locked=await page.waitForFunction(isPlaying,null,{timeout:3000})
      .then(()=>true,()=>false);
    if(locked) break;
    if(attempt || !await start.isVisible()) throw Error('Could not enable pointer control');
    await showOnDisplay(page,display);
  }
  console.log('Running interactive campaign',await page.evaluate(()=>document.pointerLockElement.getBoundingClientRect().toJSON()));
  const stopTrace=traceStall(page,out,views);
  try {
    if(lift) {
      const result=await page.waitForFunction(({arrival,target,third})=>{
        const {pose,tick,error}=window.measures;
        if(error || document.documentElement.dataset.shellEngineState==='paused') return 'stop';
        if(third && pose && tick>=90 && Math.abs(pose[0]+320)<48 && pose[1]>680 && pose[1]<870) return 'exit';
        if(!third && pose && tick>(arrival?90:4280) && Math.abs(pose[0]+688)<55 && pose[1]<3650 && pose[1]>3510) return 'exit';
        return tick>(arrival?240:target-1200)?'stop':false;
      },{arrival,target,third},{timeout:130000});
      active=false;
      if(await result.jsonValue()==='exit') {
        await page.keyboard.up('w');
        await page.waitForTimeout(900);
        if(!arrival) {
          assert(atCheckpoint(name,views.at(-1)),'Invalid save location for '+name);
          await keepExit(page,out,views.at(-1),initial.checkpoint.hash);
          saved=true;
        }
        await page.waitForTimeout(300);
        const {pose}=views.at(-1);
        // The exit checkpoint faces down the hall.
        if(Math.abs(pose[4]-(third?90:-90))>6) console.warn('Exit orientation',pose);
        await page.keyboard.down('w');
        await page.waitForFunction(third=>{
          const {pose,error}=window.measures;
          return error || (third?pose[1]>1224:pose[1]<3135) || document.documentElement.dataset.shellEngineState==='paused';
        },third,{timeout:9500});
        await page.keyboard.up('w');
        console.log('Elevator',views.at(-1));
      }
    }
    await page.waitForFunction(({target,stopOnArrival,destination})=>{
      const {maps,tick,error,saving}=window.measures;
      if(saving && !error) return false;
      const next=maps.find(item=>item.map===destination);
      return error || window.measures.completed || tick>=target || (stopOnArrival && next && tick>=next.tick+400) ||
        document.documentElement.dataset.shellEngineState==='paused';
    },{target,stopOnArrival,destination:route.at(-1)},{timeout:Math.ceil(target*1000/60)+40000});
  } catch(error) {
    // Keep the sound and map history even when a later input or save fails.
    await page.evaluate(message=>{window.measures.error ||= message;},error.message).catch(()=>{});
  } finally {
    await stopTrace();
    guides.clear();
    active=false;
    if(!page.isClosed()) await page.keyboard.up('w');
  }
  const {rms,...stats}=await page.evaluate(()=>{
    delete window.measureCampaign;
    window.stopObservingPause?.();
    delete window.stopObservingPause;
    const stats=window.measures;
    if(!stats.completed && !stats.saving && document.documentElement.dataset.shellEngineState==='paused')
      stats.error ||= 'Game paused at tick '+stats.tick+' ('+
        (stats.pause?.tick===stats.tick?stats.pause.reason:'pointer lock released')+')';
    for(let i=0;i<stats.rms.length;i+=50) {
      const vals=stats.rms.slice(i,i+50);
      stats.levels.push(Math.round(Math.max(...vals)));
    }
    delete window.measures;
    return stats;
  });
  if(motion) writeFileSync(join(out,'motion.json'),JSON.stringify(samples)+'\n',{mode:0o600});
  const matches=lines?speechMatches(game,rms,lines):[];
  const restored=views.some(v=>v.elapsed<120 && v.pose.every((n,i)=>Math.abs(initial.savedView[i]-n)<2));
  const transfer=views.some((v,i)=>i>0 && v.pose[1]<4220 && views[i-1].pose[1]>4300 && v.pose[0]<-1190);
  const door=views.some(v=>v.pose[0]>-812 && v.pose[1]>4300);
  const throughExit=views.some(v=>v.pose[0]>-778 && v.pose[1]<3690 && v.pose[1]>3400);
  const first=views[0],last=views.at(-1);
  const fps=last?.ms>first?.ms?Math.round((last.frames-first.frames)*10000/(last.ms-first.ms))/10:0;
  const maxHeap=Math.max(...views.map(v=>v.heap));
  const windows=views.filter(v=>v.elapsed>=1060);
  const firstWindow=windows[0];
  const initialFps=firstWindow && firstWindow.ms>first.ms ?
    Math.round((firstWindow.frames-first.frames)*10000/(firstWindow.ms-first.ms))/10:0;
  const effects=soundContributions(stats.sounds);
  const trips=elevatorTrips(stats.sounds);
  const report={name,runtime:process.env.PORTAL2_SNAPSHOT||'candidate',checkpoint:initial.checkpoint.hash,
    initialHeight,fps,maxHeap,initialFps,segments:frameStats(views),effects,trips,...stats,matches,scenes,restored,saved,errors,deployed:false};
  if(!arrival) Object.assign(report,{transfer,door,throughExit});
  writeFileSync(join(out,'views.json'),JSON.stringify(views)+'\n');
  console.log('Measured',stats.tick,stats.maps,stats.resolution,fps,'FPS',stats.audio,matches,{restored,trips});
  try {
    check();
    report.success=true;
  } catch(error) {
    report.success=false;
    report.failure=error.message;
    throw error;
  } finally {
    writeFileSync(join(out,'live.json'),JSON.stringify(report,null,2)+'\n');
  }
  function check() {
    assert(!stats.error,stats.error);
    if(name==='campaign-optics' && motion) {
      report.idle=checkIdle(out,samples);
      assert(report.idle.steady,'Abrupt model motion while standing still');
    }
    assert.equal(stats.resolution,(height*16/9)+'x'+height);
    assert.deepEqual(stats.maps.map(m=>m.map),route);
    if(Object.hasOwn(checkpoints,name)) assert(saved,'Missing expected save');
    if(route.length>1) {
      for(let i=1;i<route.length;i++)
        assert(views.some(v=>v.map===route[i] && v.elapsed>stats.maps[i].tick+300),'Incomplete arrival on '+route[i]);
      if(third) {
        assert(views.some(v=>v.map===route[1] && v.pose[2]<-220 && v.pose[1]>1900),'Did not reach the pickup');
        assert(views.some(v=>v.map===route[1] && v.pose[1]>2195 && v.pose[2]>-265),'Did not reach the ledge');
      }
    } else if(!plan.endOnSave) assert(stats.tick>=target,'Player paused before test ended');
    if(name==='campaign-optics') assert(views.some(v=>v.pose[1]<-706 && v.pose[2]>155),'Failed optical test crossing');
    verifyPit(name,views,stats.sounds);
    if(name==='campaign-fling' || plan.from==='campaign-shaft') {
      if(motion) {
        report.portal=checkExitView(out,samples);
        assert(report.portal.visible,'Dark exit view inside the floor portal');
      }
      const pit=views.findIndex(v=>v.map===drive && Math.abs(v.pose[0])<128 && v.pose[2]<-232);
      assert(pit>=0 && views.slice(pit+1).some(v=>v.pose[0]<-228 && v.pose[2]>276),'Missed the momentum transfer');
      assert(views.slice(pit+1).some(v=>v.pose[0]>207 && v.pose[2]>165),'Missed the far platform');
    }
    if(double) {
      assert(views.some(v=>v.map===route[0] && v.pose[1]>-345 && v.pose[1]<-205 && v.pose[2]>144),'Missed high platform');
      assert(views.some(v=>v.map===route[0] && v.pose[2]<-40),'Missed lower cube');
      assert(views.some(v=>v.map===route[0] && v.pose[0]>780 && v.pose[2]>225),'Missed ceiling transfer');
      assert(effects.button.channels>=2,'Missing floor button sounds');
    }
    if(ledge) assert(views.some(v=>v.map==='sp_a1_intro3' && v.pose[0]<-615 && v.pose[1]>2500),'Did not reach the gap');
    console.log('Channel contributions',effects);
    if(route.length>1) assert.equal(trips.length,route.length-1,'Incomplete elevator sound sequence');
    if(plan.switches) assert(effects.pedestal.channels>=plan.switches,'Missing pedestal sounds');
    assert(restored,'Checkpoint did not restore the saved pose');
    assert(effects.footsteps.channels>=(arrival && !second?1:8),'Missing footstep audio');
    if(plan.button!==false && (plan.switches || plan.endOnSave || (cube && !arrival))) assert(effects.button.peak>0,'Missing button effect');
    if(!arrival) assert(transfer && door,'Expected the portal and chamber door');
    for(const {cue,time,score} of matches) {
      const event=stats.sounds.find(s=>s.sound.startsWith('start vo/announcer/'+cue+'.wav '));
      assert(event && score>0.55 && Math.abs(time-event.t)<0.6,'Check dialogue '+cue+' against the mixer');
    }
    if(cube && !arrival) assert(throughExit,'The player did not reach the far side of the exit');
    assert.deepEqual(errors,[]);
  }
}
