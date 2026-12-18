// Run only while holding Ted's shared browser lock in a separate live terminal.
import { strict as assert } from 'node:assert';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readdirSync, readFileSync, statfsSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { createRequire } from 'node:module';
import { once } from 'node:events';
import {selectDisplay,showOnDisplay} from './foreground.mjs';
import {cases} from './campaign-cases.mjs';
import {lessonDriver} from './lesson.mjs';
import { campaignInputs } from './game-input.mjs';
import { mergeRoomReads } from './room-input.mjs';
import { preview, runtimeDirectory } from './preview.mjs';
import {createHash} from 'node:crypto';
import {displayInputs,names} from '../native/runtime-modules.mjs';
import {mapChecker,steamApps,installation} from './inspect.mjs';

const [, , name, label] = process.argv;
assert(/^[a-z][a-z0-9-]*$/.test(name || '') && label, 'Supply a run name and your live lock label');
const lock = join(homedir(), '.local/bin/codex-browser-lock');
let owner;
try { execFileSync(lock, ['status'], {encoding:'utf8'}); }
catch (e) {
  if (e.status !== 1 || !e.stdout.startsWith('BUSY: ')) throw e;
  owner = JSON.parse(e.stdout.slice(6));
}
assert.equal(owner?.owner, label, 'Acquire your own live browser lock first');
process.kill(owner.pid, 0);
const disk = statfsSync('.');
assert(disk.bavail * disk.bsize > 250 * 1024 ** 3, 'Insufficient disk headroom');
const out = resolve('.work/receipts', name + '-' + Date.now());
mkdirSync(out, {recursive:true,mode:0o700});
console.log(out);
const require = createRequire(import.meta.url);
process.env.PLAYWRIGHT_BROWSERS_PATH ??= join(homedir(), '.local/state/wasm-game-recovery/chrome-tools');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/usr/lib/node_modules/@playwright/cli/node_modules/playwright');
const wakeup=name==='campaign-wakeup';
const manual=wakeup || name==='manual-solo';
const replay=name==='campaign-replay';
const interactive=manual || Object.hasOwn(cases,name);
const runtimeHandoff=name==='factories-runtime' && process.env.PORTAL2_HANDOFF==='1';
const localPlayer=replay || interactive || runtimeHandoff || ['campaign-player','campaign-checkpoint'].includes(name);
const server = ['video-live','room-live'].includes(name) ? null :
  preview(undefined,{factories:name.startsWith('factories'),room:name.startsWith('room'),campaign:localPlayer}).listen(0,'127.0.0.1');
if(server) await once(server, 'listening');
const url = 'http://127.0.0.1:' + (server?.address().port??28272) + '/portal2/';
const captureVideo=process.env.PORTAL2_RECORD==='1';
const videoSize={width:1920,height:1080}, errors=[];
const display=selectDisplay();
let browser, current, recording, handoff=false;
async function beginVideo(page,file) {
  if(!captureVideo) return;
  await page.screencast.start({path:join(out,file),size:videoSize});
  recording=page;
}
async function endVideo() {
  if(!recording) return;
  await recording.screencast.stop();
  recording=null;
}
const shot = async (page,id)=>page.screenshot({path:join(out,id+'.jpg'),quality:80});
async function open(existing) {
  const page = current = existing || await (await browser.newContext({viewport:null,serviceWorkers:'block',acceptDownloads:false})).newPage();
  if (!existing) {
    assert.equal(page.url(),'about:blank');
    page.setDefaultTimeout(6500);
    page.on('pageerror',err=>errors.push(err.message));
    page.on('response',res=>{if(res.status()>=400 && res.status()!==410) errors.push([res.status(),res.url()]);});
    page.on('console',msg=>{
      if(['error','warning'].includes(msg.type())) console.log(msg.text().slice(0,msg.text().startsWith('Game verification error')?2400:180));
      if(msg.type()==='error' || /WebGL: INVALID|WebGL command|WebGL program \d+ link failure|GLSL translation error|shader compile log: ERROR|Reference Count for Material/.test(msg.text()))
        errors.push(msg.text().slice(0,180));
    });
  }
  if(!existing) await showOnDisplay(page,display);
  await page.goto(url);
  await page.locator('#play').click();
  if(localPlayer) await page.getByText('Choose Portal 2 folder',{exact:true}).waitFor();
  else await page.getByText(/campaign maps checked/).waitFor();
  await page.getByText(/WASM checks passed/).waitFor();
  return page;
}
try {
  const headless=false;
  const options={executablePath:'/opt/google/chrome/chrome',headless,ignoreDefaultArgs:['--mute-audio'],
    args:['--start-fullscreen','--window-position='+(display.x+100)+','+(display.y+60),
      ...(process.env.PORTAL2_FORCE_GL==='1'?['--enable-gpu','--use-gl=angle','--use-angle=gl']:[]),
      ...(process.env.PORTAL2_SOFTWARE_VIDEO==='1'?['--disable-accelerated-video-decode']:[])]};
  if(name==='factories-save') {
    const {checkSave}=await import('./chrome-save.mjs');
    await checkSave({chromium,options:{...options,viewport:null},display,url,game:join(steamApps,'common/Portal 2'),runtimeDirectory,out});
  } else {
  browser=await chromium.launch(options);
  const host = await open();
  const viewport=await host.evaluate(()=>({width:innerWidth,height:innerHeight}));
  console.log('Chrome',browser.version(), 'viewport',viewport,{headless});
  if(name.startsWith('room')) {
    const renderer=await host.evaluate(()=>{
      const gl=document.createElement('canvas').getContext('webgl2');
      if(!gl) throw Error('No WebGL 2 support');
      const info=gl.getExtension('WEBGL_debug_renderer_info');
      const name=gl.getParameter(info?.UNMASKED_RENDERER_WEBGL||gl.RENDERER);
      gl.getExtension('WEBGL_lose_context')?.loseContext();
      return name;
    });
    console.log('Graphics adapter',renderer);
  }
  console.log(await host.getByText(/WASM checks passed/).innerText());
  if(!interactive) await shot(host,'inspection');
  if(replay) {
    const {testReplay}=await import('./chrome-replay.mjs');
    const onStall=async()=>{
      const cdp=await browser.newBrowserCDPSession();
      try {
        const {targetInfos}=await cdp.send('Target.getTargets');
        for(const target of targetInfos.filter(t=>t.type==='worker')) {
          const {sessionId}=await cdp.send('Target.attachToTarget',{targetId:target.targetId});
          const frames=await new Promise(resolve=>{
            const timer=setTimeout(()=>resolve(null),4000);
            cdp.on('Target.receivedMessageFromTarget',ev=>{
              if(ev.sessionId!==sessionId) return;
              const m=JSON.parse(ev.message);
              if(m.method==='Debugger.paused') {
                clearTimeout(timer);
                resolve(m.params.callFrames.slice(0,25).map(f=>[f.functionName,f.url?.split('/').at(-1),f.location.lineNumber,f.location.columnNumber.toString(16)]));
              }
            });
            cdp.send('Target.sendMessageToTarget',{sessionId,message:JSON.stringify({id:1,method:'Debugger.enable'})}).then(()=>
              cdp.send('Target.sendMessageToTarget',{sessionId,message:JSON.stringify({id:2,method:'Debugger.pause'})})).catch(()=>resolve(null));
          });
          console.log('STALL_STACK',target.url.split('/').at(-1),frames);
          await cdp.send('Target.sendMessageToTarget',{sessionId,message:JSON.stringify({id:3,method:'Debugger.resume'})}).catch(()=>{});
        }
      } finally {await cdp.detach().catch(()=>{});}
    };
    await testReplay({page:host,game:join(steamApps,'common/Portal 2'),out,onStall});
    assert.deepEqual(errors,[]);
  } else if(manual) {
    const {manualPlay}=await import('./manual-play.mjs');
    await manualPlay({page:host,display,game:join(steamApps,'common/Portal 2'),out,wakeup});
    if(wakeup || process.env.PORTAL2_NO_HANDOFF==='1') assert.deepEqual(errors,[]);
    else handoff=true;
  } else if(interactive) {
    const {liveCheck}=await import('./live-check.mjs');
    await liveCheck({page:host,display,game:join(steamApps,'common/Portal 2'),name,out,errors});
    handoff=true;
  } else if(name.startsWith('factories')) {
    // Use real Chrome File objects. No test endpoint serves the owner files.
    const game=join(steamApps,'common/Portal 2');
    const mapDir=join(game,'portal2/maps');
    const maps=readdirSync(mapDir).filter(n=>/^sp_[a-z0-9_]+\.bsp$/.test(n)).sort();
    const check=mapChecker();
    assert.equal(maps.length,63);
    const quick=['factories-render','factories-host','factories-intro','factories-controls','factories-lesson','factories-door','factories-ride','factories-chamber','factories-vault'].includes(name);
    if(quick) maps.splice(1);
    const levels=maps.map(name=>join(mapDir,name));
    assert(levels.every(file=>check(file).bytes<256*1024*1024));
    const fixture=JSON.parse(readFileSync(join(runtimeDirectory,'archives-sample.json')));
    const local=campaignInputs(game,fixture.paths,maps);
    fixture.shaders=local.shaders;
    assert.equal(fixture.shaders.length,371);
    fixture.vault=name==='factories-vault';
    let previous;
    if(fixture.vault) {
      const {stageChamber}=await import('./chamber-input.mjs');
      previous=await stageChamber(host,process.env.PORTAL2_CHECKPOINT);
    }
    fixture.chamber=name==='factories-chamber';
    fixture.ride=fixture.chamber || name==='factories-ride';
    fixture.door=fixture.ride || name==='factories-door';
    fixture.lesson=fixture.vault || fixture.door || name==='factories-lesson';
    fixture.controls=fixture.lesson || name==='factories-controls';
    fixture.hostTest=fixture.controls || name==='factories-intro'?'intro':name==='factories-host';
    fixture.gamePaths=local.gamePaths;
    assert.equal(fixture.gamePaths.length,quick?116:117);
    for(const name of ['weapon_manifest','weapon_portalgun'])
      assert(fixture.gamePaths.includes('scripts/'+name+'.txt'));
    const inputs=local.files.map(([name])=>join(game,name));
    const picker=await host.evaluateHandle(()=>Object.assign(document.createElement('input'),{type:'file',multiple:true}));
    await picker.setInputFiles(inputs);
    if(process.env.PORTAL2_TRACE_STARTUP==='1') {
      fixture.trace=true;
      const debuggerSession=await browser.newBrowserCDPSession();
      debuggerSession.on('Target.receivedMessageFromTarget',event=>{
        const msg=JSON.parse(event.message);
        if(msg.method==='Debugger.paused') {
          console.log('Native worker paused',msg.params.callFrames.slice(0,22).map(frame=>
            [frame.functionName,frame.location.columnNumber.toString(16)]));
          void debuggerSession.send('Target.sendMessageToTarget',{sessionId:event.sessionId,
            message:JSON.stringify({id:3,method:'Debugger.resume'})}).catch(()=>{});
        }
      });
      host.once('worker',async worker=>{
        if(!worker.url().endsWith('/factory-worker.mjs')) return;
        try {
          const {targetInfos}=await debuggerSession.send('Target.getTargets');
          const target=targetInfos.find(t=>t.url===worker.url() && t.type==='worker');
          if(!target) return;
          const {sessionId}=await debuggerSession.send('Target.attachToTarget',{targetId:target.targetId});
          const send=(id,method)=>debuggerSession.send('Target.sendMessageToTarget',{sessionId,message:JSON.stringify({id,method})});
          await send(1,'Debugger.enable');
          const samples=fixture.hostTest==='intro'?[19000,27000,34000]:[4700];
          samples.forEach((ms,index)=>setTimeout(()=>send(10+index,'Debugger.pause').catch(()=>{}),ms).unref());
        } catch(err) {console.log('Worker trace failed',err.message);}
      });
    }
    if(fixture.chamber) await host.exposeFunction('keepCheckpoint',async(metadata,encoded)=>{
      const {writeFileSync}=await import('node:fs');
      const bytes=Buffer.from(encoded,'base64');
      assert.equal(createHash('sha256').update(bytes).digest('hex'),metadata.checkpoint.hash);
      assert(metadata.elapsed>=20400 && metadata.rideBenchmark.elapsed>=19800);
      writeFileSync(join(out,'chamber.sav'),bytes,{mode:0o600,flag:'wx'});
      writeFileSync(join(out,'checkpoint.json'),JSON.stringify(metadata,null,2)+'\n',{mode:0o600,flag:'wx'});
      console.log('Preserved checkpoint',metadata.checkpoint.size,metadata.rideBenchmark);
    });
    if(fixture.lesson) await host.exposeFunction('coach',lessonDriver(host,fixture.door,fixture.chamber,fixture.vault));
    if(fixture.controls) await host.exposeFunction('drivePlayer',async move=>{
      if(move==='up') await host.mouse.move(960,-960,{steps:12});
      if(move==='down') await host.mouse.move(960,2040,{steps:24});
      if(move==='walk') {
        await host.mouse.move(960,540,{steps:12});
        await host.keyboard.down('w');
      }
      if(move==='stop') await host.keyboard.up('w');
    });
    let recorder;
    if(fixture.hostTest==='intro') await host.exposeFunction('recordIntro',async()=>{
      recorder=beginVideo(host,'intro.webm');
      await recorder;
      if(fixture.controls) {
        await host.mouse.click(960,540);
        await host.waitForFunction(()=>document.pointerLockElement?.id==='campaign-screen');
      }
    });
    if(fixture.hostTest==='intro') {
      await host.evaluate(async capture=>{
        window.gameControls=await import(new URL('private/factories/game-controls.mjs',location.href));
        const {openGameAudio}=await import(new URL('private/factories/game-audio.mjs',location.href));
        const button=document.createElement('button');
        button.id='enable-audio';
        button.textContent='Start sound check';
        Object.assign(button.style,{position:'fixed',left:'0',top:'0',zIndex:'10001'});
        document.body.appendChild(button);
        button.onclick=()=>{
          window.soundCheck=openGameAudio().then(player=>{
            const {context,output}=player;
            // Match the previous listening level without changing desktop volume
            // or attenuating the separately recorded measurement.
            const listen=context.createGain();
            listen.gain.value=0.48;
            output.disconnect(context.destination);
            output.connect(listen).connect(context.destination);
            const probe=context.createAnalyser();
            output.connect(probe);
            const samples=new Float32Array(probe.fftSize);
            const stream=capture && context.createMediaStreamDestination();
            if(stream) output.connect(stream);
            const recording=stream && new MediaRecorder(stream.stream,{mimeType:'audio/webm;codecs=opus'});
            const chunks=[];
            if(recording) recording.ondataavailable=e=>chunks.push(e.data);
            const done=recording && new Promise((resolve,reject)=>{
              recording.onstop=resolve;
              recording.onerror=e=>reject(e.error);
            });
            let peak=0;
            function queue(pcm) {
              player.queue(pcm);
              probe.getFloatTimeDomainData(samples);
              for(const sample of samples) peak=Math.max(peak,Math.abs(sample));
            }
            async function finish() {
              if(recording) {
                recording.stop();
                await done;
                stream.stream.getTracks().forEach(track=>track.stop());
              }
              await player.close();
              const data=new Uint8Array(await new Blob(chunks).arrayBuffer());
              let raw='';
              for(let i=0;i<data.length;i+=8192) raw+=String.fromCharCode(...data.subarray(i,i+8192));
              return {stats:{...player.metrics,outputPeak:peak},webm:btoa(raw)};
            }
            return {queue,finish,start:()=>recording && recording.start(),close:()=>player.close()};
          });
          button.remove();
        };
      },captureVideo);
      await host.locator('#enable-audio').click();
      await host.evaluate(async()=>{window.audio=await window.soundCheck;});
    }
    const result=await picker.evaluate((input,fixture)=>new Promise((resolve,reject)=>{
      const worker=new Worker(new URL('private/factories/factory-worker.mjs',location.href),{type:'module'});
      let detach;
      const stop=()=>{clearTimeout(timer);detach?.();worker.terminate();};
      const timer=setTimeout(()=>{stop();reject(Error('Module check timeout'));},fixture.chamber?470000:fixture.ride?410000:fixture.door?240000:fixture.lesson?155000:fixture.controls?80000:fixture.hostTest==='intro'?60000:fixture.trace?8000:25000);
      worker.onerror=event=>{stop();reject(Error(event.message));};
      worker.onmessage=({data})=>{
        if(data.backup) {
          let text='';
          for(let i=0;i<data.bytes.length;i+=8192) text+=String.fromCharCode(...data.bytes.subarray(i,i+8192));
          void window.keepCheckpoint(data.backup,btoa(text)).catch(error=>{stop();reject(error);});
          return;
        }
        if(data.scene || data.view) {
          void window.coach(data).catch(error=>{stop();reject(error);});
          return;
        }
        if(data.move) {
          void window.drivePlayer(data.move).catch(error=>{stop();reject(error);});
          return;
        }
        if(data.pcm) {
          try {window.audio.queue(data.pcm);} catch(error) {stop();reject(error);}
          return;
        }
        if(data.intro==='started') {
          window.audio.start();
          void window.recordIntro().catch(error=>{stop();reject(error);});
          return;
        }
        stop();
        if(data.error) return reject(Error(data.error));
        if(fixture.hostTest) return resolve(data.result);
        const {alpha}=data.result.glyphs;
        const canvas=Object.assign(document.createElement('canvas'),{width:384,height:64});
        const ctx=canvas.getContext('2d');
        const pixels=ctx.createImageData(384,64);
        for(let i=0;i<alpha.length;i++) {
          pixels.data.fill(alpha[i],i*4,i*4+3);
          pixels.data[i*4+3]=255;
        }
        ctx.putImageData(pixels,0,0);
        delete data.result.glyphs.alpha;
        const png=canvas.toDataURL().split(',')[1];
        canvas.width=128;canvas.height=128;
        ctx.putImageData(new ImageData(data.result.rendering.pixels,128,128),0,0);
        delete data.result.rendering.pixels;
        const renderPng=canvas.toDataURL().split(',')[1];
        const views=data.result.rendering.views.map(view=>{
          canvas.width=view.width;canvas.height=view.height;
          ctx.putImageData(new ImageData(view.pixels,view.width,view.height),0,0);
          delete view.pixels;
          return canvas.toDataURL().split(',')[1];
        });
        const {display}=data.result;
        canvas.width=display.width;canvas.height=display.height;
        ctx.putImageData(new ImageData(display.pixels,display.width,display.height),0,0);
        delete display.pixels;
        const wallPng=canvas.toDataURL().split(',')[1];
        const nativePng=display.views.map(view=>{
          ctx.putImageData(new ImageData(view.image,display.width,display.height),0,0);
          delete view.image;
          return canvas.toDataURL().split(',')[1];
        });
        resolve({...data.result,png,renderPng,wallPng,nativePng,views});
      };
      let introCanvas,controls;
      const transfer=[];
      if(fixture.hostTest==='intro') {
        const target=document.createElement('canvas');
        target.width=640;
        target.height=360;
        Object.assign(target.style,{position:'fixed',inset:'0',width:'100vw',height:'100vh',zIndex:'10000'});
        document.body.appendChild(target);
        target.id='campaign-screen';
        introCanvas=target.transferControlToOffscreen();
        transfer.push(introCanvas);
        if(fixture.controls) {
          const {port1,port2}=new MessageChannel();
          detach=window.gameControls.attachControls(target,port1);
          controls=port2;
          transfer.push(controls);
        }
      }
      worker.postMessage({...fixture,inputs:[...input.files],introCanvas,controls},transfer);
    }),fixture);
    if(fixture.hostTest==='intro') {
      const {stats,webm}=await host.evaluate(()=>window.audio.finish());
      result.host.audio=stats;
      result.audioFile=webm;
      assert(recorder);
      await recorder;
      await endVideo();
    }
    const {writeFileSync}=await import('node:fs');
    if(fixture.hostTest) {
      assert(result.host.frames>=3);
      if(fixture.hostTest==='intro') {
        if(captureVideo) writeFileSync(join(out,'sound.webm'),Buffer.from(result.audioFile,'base64'));
        delete result.audioFile;
        console.log('Mixer and output',result.host.audio);
        assert(result.host.audio.frames>=44100*10 && result.host.audio.peak>0 && result.host.audio.outputPeak>0);
        assert(result.host.lastTick>=result.host.firstTick+780);
        assert.equal(result.host.images.length,fixture.vault?31:fixture.chamber?85:fixture.ride?77:fixture.door?47:fixture.lesson?29:fixture.controls?14:8);
        result.host.captures=result.host.images.map(({tick,png},index)=>{
          const bytes=Buffer.from(png,'base64');
          writeFileSync(join(out,'intro-'+index+'.png'),bytes);
          return {tick,bytes:bytes.length,sha256:createHash('sha256').update(bytes).digest('hex')};
        });
        delete result.host.images;
        // A loading card followed by a stuck white frame is not a rendered room.
        const late=result.host.captures.slice(5,8);
        assert(late.every(frame=>frame.bytes>64*1024));
        assert(new Set(late.map(frame=>frame.sha256)).size>=2);
        assert(result.host.intervalMs>0 && result.host.clientFrames>0);
        const {views,localReads,repeatBytes,busiestFiles,localReadMs,workerMs,rideBenchmark}=result.host;
        assert(localReads.reads>0 && localReads.hits>0 && localReadMs>0);
        writeFileSync(join(out,'io.json'),JSON.stringify({localReads,repeatBytes,busiestFiles,localReadMs,workerMs,rideBenchmark},null,2)+'\n');
        writeFileSync(join(out,'views.json'),JSON.stringify(views)+'\n');
        if(fixture.vault) {
          const scenes=result.messages.filter(s=>s.startsWith('Campaign scene '));
          writeFileSync(join(out,'scenes.json'),JSON.stringify(scenes,null,2)+'\n');
          assert.equal(result.host.checkpoint.hash,previous.checkpoint.hash);
          assert(views.some(v=>v.elapsed<120 && v.pose.every((n,i)=>Math.abs(previous.savedView[i]-n)<2)),'Chamber pose not restored');
          assert(views.some((v,i)=>i>0 && v.pose[1]<4220 && views[i-1].pose[1]>4300 && v.pose[0]<-1190),'Portal transfer missing');
          assert(views.some(v=>v.pose[0]>-812 && v.pose[1]>4300),'Chamber door not crossed');
          result.host.vault=true;
        } else if(fixture.lesson) {
          const scenes=result.messages.filter(s=>s.startsWith('Campaign scene '));
          writeFileSync(join(out,'scenes.json'),JSON.stringify(scenes,null,2)+'\n');
          const exercise=scenes.map(s=>/^Campaign scene complete scenes\/npc\/announcer\/openingexercise(\d+)\.vcd$/i.exec(s)?.[1]).filter(Boolean);
          assert.deepEqual([...new Set(exercise)],['01','02','03','04','05','06','07','08']);
          assert(views.some(v=>v.elapsed>1500 && v.pose[0]>-7000 && v.pose[0]<-4000),'Second wake-up');
          result.host.lesson=true;
          if(fixture.door) {
            assert(scenes.some(s=>/start .*\/intro_ride01\.vcd$/i.test(s)),'Door did not open');
            assert(scenes.some(s=>/start .*\/openingcloseenough01\.vcd$/i.test(s)),'Jump prompts incomplete');
            result.host.door=true;
            if(fixture.ride) {
              assert(views.some(v=>v.elapsed>10800 && v.pose[0]>-3000 && v.pose[2]>2000),'Ride has not reached the chamber level');
              assert(scenes.some(s=>/complete .*\/openingwallhitthree01\.vcd$/i.test(s)),'The wall did not open');
              result.host.ride=true;
              if(fixture.chamber) {
                console.log('Ride benchmark',result.host.rideBenchmark);
                assert(result.host.checkpoint,result.host.lastSaveFailure || 'No chamber checkpoint');
                result.host.chamber=true;
              }
            }
          }
        } else if(fixture.controls) {
          assert(views.some(v=>v.elapsed>810 && v.pose[3]<-35),'Look up');
          assert(views.some(v=>v.elapsed>1110 && v.pose[3]>35),'Look down');
          const start=views.find(v=>v.elapsed>=1395).pose;
          assert(views.some(v=>v.elapsed>1440 && Math.hypot(v.pose[0]-start[0],v.pose[1]-start[1])>8),'Walk');
        }
        delete result.host.views;
        result.host.controls=fixture.controls;
        console.log('Campaign client',result.host);
      }
      assert.equal(result.count,names.length);
      assert(result.messages.some(line=>/^Game audio catalog \d+ sounds, scene 1051 ms, cue sphere03\.openingnavigate04, index \d+$/i.test(line)));
      assert(result.messages.includes('Game host loaded'));
      assert(result.messages.includes('Game host unloaded'));
      assert(result.messages.includes('Game app systems stopped'));
      assert(!result.messages.some(line=>/Reference Count for Material|Leaking \d+ |Engine fatal:|FS:\s+Tried to Close NULL/i.test(line)));
      assert.deepEqual(errors,[]);
      const receipt={date:new Date().toISOString(),host:result.host,chrome:browser.version(),
        resolution:[640,360],audioDeviceFailed:result.messages.some(s=>s.includes('SDLAUDIO:') && s.includes('failed')),
        webAudioSignalVerified:result.host.audio?.outputPeak>0,
        map:fixture.hostTest==='intro'?'sp_a1_intro1':null,
        modules:result.count,archiveBytes:result.archives.bytes,campaignStarted:fixture.hostTest==='intro',campaignCompleted:false,deployed:false};
      writeFileSync(join(out,'host.json'),JSON.stringify(receipt,null,2)+'\n');
      console.log('Browser game host',receipt);
      if(fixture.chamber) {
        // Keep the native test checkpoint with the private QA recording.
        const encoded=await host.evaluate(async()=>{
          const {readSave}=await import(new URL('private/factories/game-saves.mjs',location.href));
          const {bytes}=await readSave('test');
          let data='';
          for(let i=0;i<bytes.length;i+=8192) data+=String.fromCharCode(...bytes.subarray(i,i+8192));
          return btoa(data);
        });
        const bytes=Buffer.from(encoded,'base64');
        assert.equal(createHash('sha256').update(bytes).digest('hex'),result.host.checkpoint.hash);
        assert(readFileSync(join(out,'chamber.sav')).equals(bytes));
        const restored=await picker.evaluate((input,fixture)=>new Promise((resolve,reject)=>{
          const worker=new Worker(new URL('private/factories/factory-worker.mjs',location.href),{type:'module'});
          const stop=()=>{clearTimeout(timer);worker.terminate();};
          const timer=setTimeout(()=>{stop();reject(Error('Chamber load timeout'));},90000);
          worker.onerror=e=>{stop();reject(Error(e.message));};
          worker.onmessage=({data})=>{
            stop();
            if(data.error) return reject(Error(data.error));
            resolve(data.result.host);
          };
          worker.postMessage({...fixture,lesson:false,door:false,ride:false,chamber:false,
            hostTest:'restore-chamber',inputs:[...input.files]});
        }),fixture);
        writeFileSync(join(out,'restored.json'),JSON.stringify(restored,null,2)+'\n');
        assert.deepEqual(restored.checkpoint,result.host.checkpoint);
        assert(restored.lastTick>=restored.firstTick+50);
        assert(restored.view.every((n,i)=>Math.abs(n-result.host.savedView[i])<1),'Restored view mismatch');
        assert.deepEqual(errors,[]);
      }
    } else {
      writeFileSync(join(out,'glyphs.png'),Buffer.from(result.png,'base64'));
      delete result.png;
      writeFileSync(join(out,'raster.png'),Buffer.from(result.renderPng,'base64'));
      delete result.renderPng;
      assert.equal(result.views.length,3);
      for(const [i,data] of result.views.entries()) writeFileSync(join(out,'room-'+i+'.png'),Buffer.from(data,'base64'));
      assert.equal(new Set(result.views).size,3);
      delete result.views;
      writeFileSync(join(out,'native-wall.png'),Buffer.from(result.wallPng,'base64'));
      delete result.wallPng;
      assert.equal(result.nativePng.length,6);
      for(const [i,image] of result.nativePng.entries())
        writeFileSync(join(out,i?'native-room-'+i+'.png':'native-room.png'),Buffer.from(image,'base64'));
      console.log('View summaries',result.display.views);
      assert.equal(new Set(result.nativePng.slice(0,3)).size,3);
      for(let i=0;i<3;i++)
        assert(result.nativePng[i]===result.nativePng[i+3],'Rendering changed on camera revisit '+i);
      delete result.nativePng;
      assert(!result.messages.some(s=>/shader compile log: ERROR|couldn't load (vertex|pixel) shader|GLSL translation error|Reference Count for Material|Binding uncached material/i.test(s)));
      const {views:nativeViews,...frame}=result.display;
      assert.deepEqual(nativeViews.map(v=>v.turn),[0,115,230,0,115,230]);
      for(const v of nativeViews) {
        assert.equal(v.count,result.maps[0].room.triangles);
        assert.equal(v.clipped,0,'Clipped lighting channel at '+v.turn);
        assert(v.colors>1024 && v.missing<640*360*.01,JSON.stringify(v));
      }
      assert(result.messages.some(line=>/^Room model lighting [1-4] local light slots, 16 sources$/.test(line)));
      assert(result.messages.includes('Started input system'));
      assert(result.messages.includes('Localized 2472 menu tokens across 3 files, Unicode and substitutions passed'));
      assert(result.messages.includes('Started VGUI and material surface'));
      assert(result.messages.includes('Engine startup completed'));
      assert(result.messages.includes('Engine mod and window initialized'));
      assert(result.messages.includes('Game app systems started'));
      assert(result.messages.includes('Game app systems stopped'));
      assert(result.messages.includes('Game audio catalog 5862 sounds, scene 1051 ms, cue sphere03.openingnavigate04, index 2193'));
      assert(result.messages.includes('Room HDR mode 1, lightmap scale 16.000'));
      assert(result.messages.includes('MDL cache 9 models, 8 rigid, 32665 vertices, 8 GPU meshes'));
      assert(!result.messages.some(s=>s.includes('Failed to open model substitution file')));
      assert(result.messages.includes('Room lightmaps 191 lit, 71 directional, 10 sort IDs'));
      assert.deepEqual(frame,{width:640,height:360,wall:640*360,swaps:[[0,255,0,255],[255,0,255,255]]});
      assert.match(result.rendering.version,/WebGL 2/);
      assert.equal(result.rendering.coverage,4608);
      const {spans,shaderSpans}=result;
      assert.deepEqual(shaderSpans.map(([path])=>path),result.rendering.shaders.used);
      assert(shaderSpans.length && shaderSpans.every(([path])=>fixture.shaders.includes(path)));
      delete result.spans;
      delete result.shaderSpans;
      const expected=JSON.parse(readFileSync(join(runtimeDirectory,'glyphs.json')));
      assert.deepEqual(result.glyphs,expected);
      console.log({...result,maps:result.maps.length,opening:result.maps[0]});
      assert.equal(result.count,names.length);
      assert.equal(result.classes,236);
      const native=JSON.parse(readFileSync(join(runtimeDirectory,(quick?'opening':'all-maps')+'.json')));
      assert.deepEqual(result.physics,native.physics);
      assert.deepEqual(result.maps[0].room,native.maps[0].room);
      assert.deepEqual(result.maps.map(m=>m.collision),native.maps.map(m=>m.collision));
      assert.equal(result.archives.entries,fixture.entries.length);
      assert.equal(result.archives.files,fixture.paths.length);
      assert(result.archives.bytes>0 && result.archives.bytes<result.archives.available);
      assert(result.archives.largest<=1024*1024);
      assert(!result.messages.some(line=>line.includes("doesn't point to an existing ConVar")));
      assert.deepEqual(result.maps.map(row=>row.name),maps);
      assert.equal(result.maps[0].records,598);
      assert.equal(result.maps.reduce((n,row)=>n+row.records,0),quick?598:39403);
      assert(result.maps.every(row=>row.starts>0 && row.unregistered===0 && row.engineRead>0 && row.engineRead<row.bytes));
      assert.equal(result.messages.filter(line=>line.startsWith('Input binding ')).length,6);
      assert(result.messages.includes('Resolved VBik001 in engine.wasm'));
      assert.deepEqual(result.results.map(row=>row.bytes),[19001,16864]);
      assert.deepEqual(errors,[]);
      const linked=readFileSync('.work/compile/launcher/linked.sha256','utf8').trim().split('\n');
      assert.equal(readFileSync('.work/compile/launcher/needs.txt','utf8'),'');
      assert.equal(linked.length,names.length);
      const hash=path=>createHash('sha256').update(readFileSync(path)).digest('hex');
      const modules=names.map((role,i)=>{
        const base='native/'+role+'/'+role;
        const {objects,source,sdk,sha256,bytes}=JSON.parse(readFileSync('.work/compile/'+base+'.imports.json'));
        assert.equal(linked[i],sha256+'  '+base+'.wasm');
        assert.equal(hash('.work/compile/'+base+'.wasm'),sha256);
        assert.equal(hash(join(runtimeDirectory,role+'.wasm')),sha256);
        assert.equal(native.hashes[role],sha256);
        return {role,objects,source,sdk,sha256,bytes};
      });
      assert.equal(hash(join(runtimeDirectory,'factories.wasm')),native.hashes.factories);
      assert.equal(native.archives.entries,quick?fixture.entries.length:31296);
      const steam=installation(steamApps);
      assert.equal(steam.status,'installed');
      const chrome={build:browser.version(),viewport:[viewport.width,viewport.height],headless,
        archives:result.archives,physics:result.physics,display:result.display,rendering:result.rendering};
      assert(result.messages.includes('Material system resolved 126 shaders'));
      assert(result.messages.includes('SDL presented 640x360 through ShaderAPI with four correct corners'));
      assert(result.messages.includes('Selected 640x360 mode'));
      assert(!result.messages.some(line=>line.includes('non-existent write path')));
      const source=JSON.parse(readFileSync(join(runtimeDirectory,'room-base.json')));
      assert.deepEqual(source.hashes,native.hashes);
      const layout=mergeRoomReads(source.layout,fixture.paths,spans,shaderSpans);
      writeFileSync(join(runtimeDirectory,'room-index.json'),JSON.stringify({...source,layout,modelConfig:true,displayInputs,names})+'\n',{mode:0o600});
      const receipt={date:new Date().toISOString(),steam,quick,modules,strictUnresolved:0,node:native,
        chrome,status:'development only',gameplay:false,deployed:false};
      writeFileSync(join(out,'factories.json'),JSON.stringify(result,null,2)+'\n');
      writeFileSync(join(out,'result.json'),JSON.stringify(receipt,null,2)+'\n');
    }
    await picker.dispose();
    if(runtimeHandoff && process.env.PORTAL2_HANDOFF_CASE==='manual-solo') {
      const {manualPlay}=await import('./manual-play.mjs');
      await manualPlay({page:host,display,game,out});
      handoff=true;
    } else if(runtimeHandoff) {
      const {liveCheck}=await import('./live-check.mjs');
      const handoffCase=process.env.PORTAL2_HANDOFF_CASE||'campaign-arrival';
      assert(Object.hasOwn(cases,handoffCase),'Unrecognized handoff route');
      await liveCheck({page:host,display,game,name:handoffCase,out,errors});
      handoff=true;
    }
  } else if(localPlayer) {
    const save=name==='campaign-checkpoint';
    const {writeFileSync}=await import('node:fs');
    const screen=host.getByLabel('Portal 2 opening',{exact:true});
    const click=label=>host.getByRole('button',{name:label,exact:true}).click();
    const waitState=state=>host.waitForFunction(value=>document.documentElement.dataset.shellEngineState===value,state);
    const choose=host.waitForEvent('filechooser');
    await click('Choose Portal 2 folder');
    await (await choose).setFiles(join(steamApps,'common/Portal 2'),{timeout:20000});
    await host.getByText(/Local installation ready/).waitFor({timeout:20000});
    await shot(host,'ready');
    const start=Date.now();
    await click(save?'Test second map':'Play opening');
    await host.getByRole('button',{name:'Start playing'}).waitFor({timeout:70000});
    const loadMs=Date.now()-start;
    await shot(host,'loaded');
    await beginVideo(host,'player.webm');
    await click('Start playing');
    await waitState('gameplay');
    const active=()=>host.waitForFunction(()=>document.pointerLockElement?.tagName==='CANVAS');
    await active();
    await host.waitForFunction(tick=>Number(document.querySelector('canvas[data-tick]')?.dataset.tick)>tick,save?420:855,{timeout:32000});
    await host.mouse.move(1090,190,{steps:9});
    await host.keyboard.press('w',{delay:410});
    await shot(host,'walk');
    await host.keyboard.press('Escape');
    await waitState('paused');
    await host.waitForTimeout(200);
    const paused=Number(await screen.getAttribute('data-tick'));
    await click('Save');
    if(save) await host.getByText(/Saved on this device at/).waitFor();
    else await host.getByText(/does not allow saving yet/).waitFor();
    await shot(host,'paused');
    await host.waitForTimeout(1350);
    assert.equal(Number(await screen.getAttribute('data-tick')),paused);
    await click('Resume');
    await waitState('gameplay');
    await active();
    await host.waitForFunction(from=>Number(document.querySelector('canvas[data-tick]')?.dataset.tick)>from+45,paused);
    const resumed=Number(await screen.getAttribute('data-tick'));
    await host.keyboard.press('Escape');
    await waitState('paused');
    await click('Back to inspection');
    await waitState('menu');
    await host.getByRole('button',{name:'Play opening'}).waitFor();
    await endVideo();
    assert.equal(await screen.count(),0);
    assert.equal(await host.evaluate(()=>!!document.pointerLockElement),false);
    await shot(host,'exit');
    assert.deepEqual(errors,[]);
    if(save) {
      await host.getByRole('button',{name:/^Continue ·/}).click();
      await host.getByRole('heading',{name:'Game restored'}).waitFor({timeout:70000});
      await click('Start playing');
      await waitState('gameplay');
      await active();
      await host.waitForFunction(from=>Number(document.querySelector('canvas[data-tick]')?.dataset.tick)>from+45,paused);
      await shot(host,'restored');
      await host.keyboard.press('Escape');
      await waitState('paused');
      await click('Back to inspection');
      await waitState('menu');
      assert.deepEqual(errors,[]);
    }
    const report={loadMs,paused,resumed,chrome:browser.version(),map:save?'sp_a1_intro2':'sp_a1_intro1',
      save:save?'restored':'blocked by map',deployed:false};
    writeFileSync(join(out,'player.json'),JSON.stringify(report,null,2)+'\n');
    console.log('Local player passed',report);
  } else if(name==='room-smoke') {
    await host.getByText('Explore textured room').click();
    await host.waitForFunction(()=>{
      const data=document.querySelector('canvas[data-pose]')?.dataset.pose;
      return data && JSON.parse(data).frames>=8;
    },null,{timeout:12000});
    await shot(host,'start');
    await host.getByText('Back to inspection',{exact:true}).click();
    assert.deepEqual(errors,[]);
  } else if(name.startsWith('room')) {
    const {checkRoom,inspectRecording}=await import('./chrome-room.mjs');
    await beginVideo(host,'room.webm');
    await checkRoom(host,out);
    await endVideo();
    if(captureVideo) inspectRecording(out);
    assert.deepEqual(errors,[]);
  } else if(name.startsWith('video-all')) {
    const {scanMovies}=await import('./chrome-movies.mjs');
    await scanMovies(host,out);
    assert.deepEqual(errors,[]);
  } else if(name.startsWith('video')) {
    const {checkMovies}=await import('./chrome-movies.mjs');
    await beginVideo(host,'movies.webm');
    await checkMovies(host,out);
    await endVideo();
    assert.deepEqual(errors,[]);
    console.log('PASS browser movie checks');
  } else {
  await beginVideo(host,'geometry.webm');
  await host.getByText('Inspect opening map').click();
  await host.getByText('Back to inspection').waitFor();
  await host.waitForTimeout(450);
  const initial=await shot(host,'start');
  for (const key of ['ArrowRight','w','e','ArrowDown']) {
    await host.keyboard.down(key);
    await host.waitForTimeout(520);
    await host.keyboard.up(key);
  }
  assert(!(await shot(host,'move')).equals(initial),'Camera input did not change the rendered frame');
  await host.keyboard.press('r');
  await host.waitForTimeout(400);
  assert((await shot(host,'reset')).equals(initial),'Reset did not restore the opening view');
  await host.keyboard.press('Escape');
  await host.getByText('Inspect opening map').waitFor();
  await host.getByLabel('Campaign map').selectOption('sp_a1_intro2');
  await host.waitForTimeout(500);
  const loaded=host.waitForResponse(r=>r.url().endsWith('/world?map=sp_a1_intro2'));
  await host.getByText('Inspect selected map').click();
  assert((await loaded).ok());
  await host.getByText('Back to inspection').waitFor();
  await host.waitForTimeout(400);
  await host.keyboard.down('ArrowDown');
  await host.waitForTimeout(480);
  await host.keyboard.up('ArrowDown');
  assert(!(await shot(host,'second')).equals(initial),'The second scene still shows the first spawn');
  await host.waitForTimeout(350);
  await host.keyboard.press('Escape');
  await host.getByText('Inspect selected map').waitFor();
  await endVideo();
  await host.getByText('Host co-op').click();
  await host.getByText(/Hosting .*1\/2/).waitFor();
  const partner = await open();
  await shot(partner,'listed');
  await partner.getByText(/^Join Campaign/).click();
  await partner.getByText(/Joined .*2\/2/).waitFor();
  await host.getByText(/Hosting .*2\/2/).waitFor();
  await shot(partner,'joined');
  await open(partner);
  await partner.getByText(/Joined .*2\/2/).waitFor();
  const observer=await open();
  await observer.getByText(/No open sessions/).waitFor();
  await partner.getByText('Leave session').click();
  await observer.getByText(/^Join Campaign/).waitFor();
  await observer.getByText(/^Join Campaign/).click();
  await observer.getByText(/Joined .*2\/2/).waitFor();
  await host.getByText('Close session').click();
  await observer.getByText(/Session closed/).waitFor();
  await observer.getByText('Host co-op').waitFor();
  assert.deepEqual(errors,[]);
  console.log('PASS opening world, motion, reset, second map, exit, host, list, join, renew after reload, capacity, replacement and close');
  }
  }
} catch (err) {
  if (!manual && (interactive || runtimeHandoff) && current && !current.isClosed()) {
    console.error('Live check:',err.message);
    await current.evaluate(()=>{
      window.stopObservingPause?.();
      delete window.stopObservingPause;
      delete window.measureCampaign;
    }).catch(()=>{});
    await current.keyboard.up('w').catch(()=>{});
    handoff=await current.evaluate(()=>!!document.querySelector('canvas[aria-label="Portal 2 opening"]') && !window.measures?.error).catch(()=>false);
  }
  if (!handoff && current && !current.isClosed()) {
    console.log((await current.locator('body').innerText()).slice(-600),errors);
    await shot(current,'failure').catch(()=>{});
  }
  throw err;
} finally {
  if (recording) await recording.screencast.stop().catch(()=>{});
  if(handoff && browser?.isConnected() && !current.isClosed()) {
    console.log('HANDOFF: interactive player, no more automated input');
    await Promise.race([once(browser,'disconnected'),once(current,'close')]);
  }
  await browser?.close();
  server?.close();
  server?.closeAllConnections();
}
