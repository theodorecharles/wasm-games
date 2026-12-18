// Opt-in local QA. Only sample the game worker for the current tab,
// only after an otherwise active host has stopped sending camera poses.
import {setTimeout as delay} from 'node:timers/promises';
import {join} from 'node:path';
import {writeFileSync} from 'node:fs';

async function sample(page,out,view) {
  const worker=page.workers().find(w=>w.url().endsWith('/factory-worker.mjs'));
  if(!worker) return;
  const cdp=await page.context().browser().newBrowserCDPSession();
  let sessionId,id=0;
  const send=method=>cdp.send('Target.sendMessageToTarget',{
    sessionId,message:JSON.stringify({id:++id,method})
  });
  const frames=[];
  try {
    const {targetInfos}=await cdp.send('Target.getTargets');
    const own=targetInfos.filter(t=>t.type==='worker' && t.url===worker.url());
    if(own.length!==1) return;
    ({sessionId}=await cdp.send('Target.attachToTarget',{targetId:own[0].targetId}));
    cdp.on('Target.receivedMessageFromTarget',event=>{
      if(event.sessionId!==sessionId) return;
      const msg=JSON.parse(event.message);
      if(msg.method==='Debugger.paused') {
        void send('Debugger.resume').catch(()=>{});
        const stack=msg.params.callFrames.slice(0,55).map(f=>[f.functionName,f.location.scriptId,f.location.columnNumber.toString(16)]);
        frames.push(stack);
        console.log('Stopped worker sample',stack.slice(0,5));
        writeFileSync(join(out,'worker-stall.json'),JSON.stringify({view,frames},null,2)+'\n',{mode:0o600});
      }
    });
    await send('Debugger.enable');
    for(const ms of [450,720,1100]) {
      await delay(ms);
      await send('Debugger.pause');
    }
    await delay(900);
  } finally {
    if(sessionId) await send('Debugger.disable').catch(()=>{});
    await cdp.detach().catch(()=>{});
  }
}

export function traceStall(page,out,views) {
  if(process.env.PORTAL2_TRACE_STALL!=='1') return async()=>{};
  let last,seenAt,pending;
  const timer=setInterval(()=>{
    const view=views.at(-1);
    if(!view || pending) return;
    if(last!==view) {last=view;seenAt=Date.now();return;}
    if(Date.now()-seenAt<11000) return;
    pending=(async()=>{
      const active=()=>page.evaluate(()=>!window.measures?.saving &&
        document.documentElement.dataset.shellEngineState==='gameplay').catch(()=>false);
      if(!await active() || views.at(-1)!==view) return;
      console.warn('No new client samples',view.map,view.elapsed);
      await sample(page,out,view).catch(e=>console.warn('Trace unavailable',e.message));
      if(await active() && views.at(-1)===view) await page.evaluate(()=>{
        if(window.measures) window.measures.error ||= 'Game stopped sending camera samples';
      }).catch(()=>{});
    })().finally(()=>{pending=null;seenAt=Date.now();});
  },500);
  return async()=>{clearInterval(timer);await pending;};
}
