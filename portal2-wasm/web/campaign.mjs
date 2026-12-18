// This module is available only in the isolated owner lab. The selected
// files go directly to the engine worker, never to a server.
import {openGameAudio} from './factories/game-audio.mjs';
import {savedAt} from './factories/game-saves.mjs';
import {attachControls} from './factories/game-controls.mjs';

export function installCampaign({context,panel,button,description,url,layout}) {
  const picker=document.createElement('input');
  picker.type='file';
  picker.webkitdirectory=true;
  picker.multiple=true;
  picker.hidden=true;
  picker.setAttribute('aria-label','Local Portal 2 installation');
  const second=document.createElement('button'),load=document.createElement('button');
  for(const item of [second,load]) {item.type='button';item.hidden=true;}
  second.textContent='Test second map';
  const size=document.createElement('select');
  size.setAttribute('aria-label','Game resolution');
  size.style.cssText='font:inherit;background:#16252e;color:white;border:1px solid #49606c;padding:9px 12px';
  for(const height of [720,1080,540,360]) {
    size.add(new Option((height*16/9)+' × '+height,String(height)));
  }
  size.value=innerWidth>=1920 && innerHeight>=1080?'1080':'720';
  const quality=document.createElement('label');
  quality.style.cssText='display:inline-flex;align-items:center;gap:10px;color:#d7e5eb';
  quality.append('Game resolution',size);
  button.after(load,second,picker,quality);
  const {files,...fixture}=layout;
  const needed=new Map(files);
  let inputs;
  const note=layout.mapCount+' local maps. Pause to save in this browser.';
  async function refresh() {
    try {
      const saved=await savedAt();
      load.hidden=!saved || !inputs;
      if(saved) load.textContent='Continue · '+new Date(saved).toLocaleString();
    } catch(error) {load.hidden=true;description.textContent='Could not read local saves. '+error.message;}
  }
  description.textContent='Select the Portal 2 folder under steamapps/common. Files stay on this device. '+note;
  picker.onchange=()=>{
    try {
      const chosen=new Map();
      for(const file of picker.files) {
        const name=file.webkitRelativePath.split('/').slice(1).join('/');
        if(!needed.has(name)) continue;
        if(needed.get(name)!==file.size || chosen.has(name)) throw Error('Check the installed version of '+name);
        chosen.set(name,file);
      }
      inputs=files.map(([name])=>{
        const file=chosen.get(name);
        if(!file) throw Error('The selected folder is missing '+name+'. Choose the Steam installation.');
        return file;
      });
      second.hidden=false;
      button.textContent='Play opening';
      void refresh();
      description.textContent='Local installation ready. '+note;
    } catch(error) {
      description.textContent=error.message;
    } finally {
      picker.value='';
      button.focus();
    }
  };
  const buttons=[button,second,load,size];
  button.onclick=()=>inputs?launch(0):picker.click();
  second.onclick=()=>launch(1);
  load.onclick=()=>launch(2);
  async function launch(mode) {
    if(!inputs || button.disabled) return;
    for(const item of buttons) item.disabled=true;
    try {
      const player=await openGameAudio();
      try {
        enterCampaign({context,panel,button,url,player,fixture,inputs,mode,height:Number(size.value),onExit:error=>{
          for(const item of buttons) item.disabled=false;
          if(error) description.textContent=error;
          void refresh();
        }});
      } catch(error) {
        await player.close();
        throw error;
      }
    } catch(error) {
      description.textContent=error.message;
      for(const item of buttons) item.disabled=false;
    }
  }
  button.hidden=false;
}

function enterCampaign({context,panel,button,url,player,fixture,inputs,mode,height,onExit}) {
  const stage=document.createElement('section');
  stage.setAttribute('aria-label','Opening campaign');
  stage.style.cssText='position:absolute;inset:0;z-index:10;display:grid;place-items:center;background:#080e12;color:#fff';
  const screen=document.createElement('canvas');
  if(![360,540,720,1080].includes(height)) throw Error('Unknown game resolution');
  screen.width=height*16/9;
  screen.height=height;
  screen.setAttribute('aria-label','Portal 2 opening');
  screen.style.cssText='position:absolute;inset:0;width:100%;height:100%;object-fit:contain;outline:none';
  const overlay=document.createElement('section');
  overlay.style.cssText='position:relative;background:#10191ff2;padding:28px 32px 30px;border-top:3px solid #67c9ef;max-width:min(610px,92%);max-height:95%;overflow:auto;box-sizing:border-box;font:16px/1.45 system-ui,sans-serif;box-shadow:0 12px 70px #0006';
  const chapter=document.createElement('div');
  chapter.style.cssText='color:#86dafe;font:600 12px system-ui;letter-spacing:.18em;text-transform:uppercase';
  chapter.textContent='Chapter 1';
  const heading=document.createElement('h2');
  heading.style.cssText='margin:6px 0 14px;font:600 clamp(22px,3vw,32px)/1.2 system-ui;color:white';
  heading.textContent=mode===2?'Restoring save…':'Loading the map…';
  const help=document.createElement('p');
  help.style.cssText='font:15px/1.7 system-ui;color:#cfdae0;max-width:460px;margin:0 0 20px';
  help.textContent='WASD move · Mouse look · Space jump · E use · Esc pause';
  const volume=document.createElement('input');
  volume.type='range';
  volume.min='0';
  volume.max='100';
  volume.value='75';
  const adjust=()=>player.output.gain.setTargetAtTime(Number(volume.value)/100,player.context.currentTime,0.015);
  volume.oninput=adjust;
  adjust();
  const label=document.createElement('label');
  label.style.cssText='display:flex;gap:16px;align-items:center;font-size:15px';
  volume.style.cssText='accent-color:#73d9ff;max-width:65%;flex:1;margin:0;cursor:pointer';
  label.append('Volume ',volume);
  const row=document.createElement('div');
  row.style.cssText='margin-top:26px;display:flex;flex-wrap:wrap;gap:10px';
  const resume=document.createElement('button'),back=document.createElement('button');
  const save=document.createElement('button');
  save.textContent='Save';
  save.hidden=true;
  const status=document.createElement('div');
  status.setAttribute('role','status');
  status.style.cssText='font-size:14px;color:#8adfff';
  status.hidden=true;
  resume.textContent='Start playing';
  resume.hidden=true;
  back.textContent='Back to inspection';
  for(const item of [resume,save,back]) {
    item.type='button';
    item.style.cssText='padding:12px 18px;font:600 15px system-ui;color:#e4eef5;background:#22313b;border:1px solid #49606c;cursor:pointer;outline-offset:3px';
  }
  resume.style.cssText+=';color:#0b191e;background:#84dbff;border-color:#92e5ff';
  row.append(resume,save,back);
  overlay.append(chapter,heading,help,label,row,status);
  stage.append(screen,overlay);
  const canvas=screen.transferControlToOffscreen();
  // Optional local QA observer. The player never supplies this callback.
  const diagnostics=typeof window.measureCampaign==='function';
  const replay=diagnostics ? window.measureCampaign.replay : undefined;
  if(replay) save.hidden=true;
  const worker=new Worker(url('private/factories/factory-worker.mjs'),{type:'module'});
  const {port1,port2}=new MessageChannel();
  const events=new AbortController();
  const {signal}=events;
  const detach=attachControls(screen,port1);
  let ready=false,done=false,playing=false;
  // A level change can hold the game worker inside a single frame for
  // several seconds. Keep the menu on the UI thread and leave a way to
  // exit even if the worker never confirms a pending save.
  const busy=document.createElement('div');
  busy.hidden=true;
  busy.setAttribute('role','status');
  busy.style.cssText='position:absolute;bottom:5%;padding:10px 18px;background:#081115e8;border-left:3px solid #84dbff;font:16px system-ui;pointer-events:none';
  stage.append(busy);
  let saveDeadline,slow,long;
  function resetProgress() {
    clearTimeout(slow);
    clearTimeout(long);
    busy.hidden=true;
    if(!playing || done) return;
    slow=setTimeout(()=>{
      busy.textContent='Waiting for the game…';
      busy.hidden=false;
    },2200);
    long=setTimeout(()=>{
      busy.textContent='Still waiting for the game. Press Esc for the pause menu.';
    },12000);
  }
  const startup=setTimeout(()=>stop('Campaign startup timed out.'),75000);
  function stop(error) {
    if(done) return;
    done=true;
    resetProgress();
    clearTimeout(saveDeadline);
    events.abort();
    clearTimeout(startup);
    if(ready && !error) {
      port1.postMessage({quit:true});
      const timeout=setTimeout(()=>worker.terminate(),3000);
      worker.onmessage=({data})=>{
        if(data.result || data.error) {
          clearTimeout(timeout);
          worker.terminate();
        }
      };
    } else worker.terminate();
    detach();
    void player.close();
    stage.remove();
    panel.hidden=false;
    button.disabled=false;
    button.focus();
    context.setEngineState('menu');
    onExit(error);
  }
  function pause() {
    if(done || !playing) return;
    playing=false;
    resetProgress();
    port1.postMessage({pause:true});
    hideCursorLock();
    void player.context.suspend();
    context.setEngineState('paused');
    heading.textContent='Paused';
    resume.textContent='Resume';
    save.hidden=!!replay;
    status.hidden=true;
    overlay.hidden=false;
    resume.focus();
  }
  function hideCursorLock() {
    if(document.pointerLockElement===screen) document.exitPointerLock();
  }
  document.addEventListener('pointerlockchange',()=>{
    if(document.pointerLockElement!==screen) {pause();return;}
    if(!ready || done) {hideCursorLock();return;}
    playing=true;
    resetProgress();
    overlay.hidden=true;
    screen.focus();
    context.setEngineState('gameplay');
    port1.postMessage({pause:false});
  },{signal});
  document.addEventListener('pointerlockerror',()=>{
    if(!playing) heading.textContent='Click to enable mouse control';
  },{signal});
  document.addEventListener('visibilitychange',()=>{if(document.hidden) pause();},{signal});
  window.addEventListener('blur',pause,{signal});
  window.addEventListener('pagehide',()=>stop(),{signal});
  window.addEventListener('keydown',e=>{if(e.code==='Escape') pause();},{signal});
  resume.onclick=()=>{
    void player.context.resume().catch(error=>stop(error.message));
    screen.requestPointerLock()?.catch(()=>{heading.textContent='Click to enable mouse control';});
  };
  save.onclick=()=>{
    if(!ready || playing || done || save.disabled) return;
    save.disabled=resume.disabled=back.disabled=true;
    status.hidden=false;
    status.style.marginTop='16px';
    status.textContent='Saving…';
    saveDeadline=setTimeout(()=>{
      status.textContent='Save still pending. You can wait or go back. The latest progress may be lost if you leave.';
      back.disabled=false;
    },12000);
    port1.postMessage({save:true});
  };
  back.onclick=()=>stop();
  worker.onerror=event=>stop(event.message || 'The campaign worker stopped.');
  worker.onmessage=({data})=>{
    if(done) return;
    if(diagnostics) window.measureCampaign?.(data,player.metrics,player);
    if(data.error) return stop(data.error.split('\n').find(s=>/^\w*Error:/.test(s)) || 'Game startup failed.');
    if(data.result) return stop();
    if(data.saved || data.saveError) {
      clearTimeout(saveDeadline);
      status.textContent=data.saveError || 'Saved on this device at '+new Date(data.saved).toLocaleTimeString()+'.';
      save.disabled=resume.disabled=back.disabled=false;
      return;
    }
    if(data.map) {
      screen.dataset.map=data.map;
      chapter.textContent='Map · '+data.map;
      return;
    }
    if(data.playing) {
      clearTimeout(startup);
      ready=true;
      heading.textContent=mode===2?'Game restored':'The Courtesy Call';
      resume.hidden=false;
      context.setEngineState('paused');
      resume.focus();
    } else if(data.pcm && playing) {
      try {player.queue(data.pcm);} catch(error) {stop(error.message);}
    } else if(data.tick!==undefined) {
      if(screen.dataset.tick!==String(data.tick)) resetProgress();
      screen.dataset.tick=data.tick;
      screen.dataset.frames=data.frames;
    }
  };
  panel.hidden=true;
  context.elements.runtime.append(stage);
  context.setEngineState('loading');
  try {
    worker.postMessage({...fixture,inputs,mode,replay,lesson:diagnostics,hostTest:'play',introCanvas:canvas,controls:port2},[canvas,port2]);
  } catch(error) {stop(error.message);}
}
