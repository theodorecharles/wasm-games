// Keep the framework canvas available for the ordinary map and movie tools.
export function enterRoom({runtime,panel,button,url,detail}) {
  const stage=document.createElement('div');
  stage.style.cssText='position:absolute;inset:0;z-index:8;display:grid;place-items:center;background:#090d10';
  const canvas=document.createElement('canvas');
  canvas.width=1920;
  canvas.height=1080;
  canvas.tabIndex=0;
  canvas.setAttribute('aria-label','Opening room inspection');
  canvas.style.cssText='visibility:hidden;width:100%;height:100%;object-fit:contain;cursor:grab;outline:none;touch-action:none';
  const footer=document.createElement('div');
  footer.style.cssText='position:absolute;bottom:18px;left:20px;right:20px;display:flex;align-items:center;gap:16px;justify-content:center;pointer-events:none';
  const hint=document.createElement('span');
  hint.style.cssText='background:#101519dc;padding:10px 15px;color:white;font-size:14px;border-radius:4px';
  hint.textContent='Loading the opening room from Steam…';
  hint.setAttribute('role','status');
  const back=document.createElement('button');
  back.type='button';
  back.textContent='Back to inspection';
  back.style.pointerEvents='auto';
  footer.append(hint,back);
  stage.append(canvas,footer);
  const worker=new Worker(url('private/room/room-worker.mjs'),{type:'module'});
  const controls=new AbortController(),signal=controls.signal;
  let ready=false,done=false,keys=0,drag=null;
  const timeout=setTimeout(()=>stop('Room startup timed out.'),25000);
  const codes={KeyW:1,KeyS:2,KeyA:4,KeyD:8,KeyC:16,Space:32,ArrowLeft:128,
    ArrowRight:256,ArrowUp:512,ArrowDown:1024};
  function stop(reason) {
    if(done) return;
    done=true;
    clearTimeout(timeout);
    controls.abort();
    if(!ready || reason) worker.terminate();
    else {
      worker.postMessage({quit:true});
      setTimeout(()=>worker.terminate(),1500);
    }
    stage.remove();
    panel.hidden=false;
    button.disabled=false;
    button.focus();
    if(reason) detail.textContent=reason;
  }
  worker.onmessage=({data})=>{
    if(data.closed) return worker.terminate();
    if(data.error) {console.error(data.detail);return stop(data.error);}
    if(data.pose && !done) {
      canvas.dataset.pose=JSON.stringify(data.pose);
      if(!ready) {
        clearTimeout(timeout);
        ready=true;
        // Keep the native display self-test hidden until the room has drawn.
        canvas.style.visibility='visible';
        hint.textContent='Room inspection   ·   WASD move   ·   Drag or arrows to look   ·   C crouch   ·   Space jump   ·   R reset   ·   Esc exit';
        canvas.focus({preventScroll:true});
      }
    }
  };
  worker.onerror=event=>stop(event.message || 'Room worker failed.');
  back.addEventListener('click',()=>stop(),{signal});
  for(const type of ['keydown','keyup']) window.addEventListener(type,event=>{
    if(event.metaKey || event.altKey || event.ctrlKey) return;
    if(event.code==='Escape') {
      event.preventDefault();event.stopImmediatePropagation();
      return stop();
    }
    if(!(event.code in codes) && event.code!=='KeyR') return;
    if(event.target===back && event.code==='Space') return;
    event.preventDefault();event.stopImmediatePropagation();
    if(event.repeat) return;
    const down=event.type==='keydown';
    if(down) keys|=codes[event.code];else keys&=~codes[event.code];
    worker.postMessage({keys,reset:down && event.code==='KeyR'});
  },{signal,capture:true});
  window.addEventListener('blur',()=>{keys=0;drag=null;worker.postMessage({keys});},{signal});
  window.addEventListener('pagehide',()=>stop(),{signal});
  canvas.addEventListener('pointerdown',event=>{
    canvas.setPointerCapture(event.pointerId);
    canvas.style.cursor='grabbing';
    drag=event.pointerId;
  },{signal});
  canvas.addEventListener('pointermove',event=>{
    if(drag===event.pointerId) worker.postMessage({keys,dx:event.movementX,dy:event.movementY});
  },{signal});
  canvas.addEventListener('lostpointercapture',()=>{drag=null;canvas.style.cursor='grab';},{signal});
  try {
    const surface=canvas.transferControlToOffscreen();
    panel.hidden=true;
    runtime.append(stage);
    worker.postMessage({canvas:surface},[surface]);
  } catch(error) {stop(error.message);}
}
