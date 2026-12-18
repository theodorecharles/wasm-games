// Keep this bit order in sync with BrowserHost::Bindings. Mouse button
// numbering in the DOM is left, middle, right.
const keys=['KeyW','KeyS','KeyA','KeyD','Space','ControlLeft','KeyE'];
const mouse=[7,9,8];
export function attachControls(canvas,port) {
  const doc=canvas.ownerDocument;
  const win=doc.defaultView;
  const controller=new AbortController();
  const listen=(target,name,fn)=>target.addEventListener(name,fn,{signal:controller.signal});
  canvas.tabIndex=0;
  let buttons=0;
  const locked=()=>doc.pointerLockElement===canvas;
  function send(dx=0,dy=0) {
    port.postMessage({buttons,dx:Math.round(dx),dy:Math.round(dy)});
  }
  function button(bit,down) {
    const next=down?(buttons|(1<<bit)):(buttons&~(1<<bit));
    if(next===buttons) return;
    buttons=next;
    send();
  }
  function release() {
    buttons=0;
    send();
  }
  function key(e) {
    const bit=keys.indexOf(e.code);
    if(bit===-1 || (e.type==='keydown' && (e.altKey || e.metaKey || (doc.activeElement!==canvas && !locked())))) return;
    if(e.type==='keyup' && !(buttons&(1<<bit))) return;
    e.preventDefault();
    if(!e.repeat) button(bit,e.type==='keydown');
  }
  function click(e) {
    if(!locked() || mouse[e.button]===undefined) return;
    e.preventDefault();
    button(mouse[e.button],e.type==='mousedown');
  }
  listen(canvas,'click',()=>{
    canvas.focus({preventScroll:true});
    if(!locked()) canvas.requestPointerLock()?.catch(()=>release());
  });
  listen(canvas,'contextmenu',e=>e.preventDefault());
  listen(win,'keydown',key);
  listen(win,'keyup',key);
  listen(win,'mousedown',click);
  listen(win,'mouseup',click);
  listen(win,'mousemove',e=>{
    if(locked() && (e.movementX || e.movementY)) send(e.movementX,e.movementY);
  });
  listen(canvas,'blur',release);
  listen(win,'blur',release);
  listen(doc,'visibilitychange',()=>{if(doc.hidden) release();});
  listen(doc,'pointerlockchange',()=>{if(!locked()) release();});
  return ()=>{
    controller.abort();
    release();
    if(locked()) doc.exitPointerLock();
    port.close();
  };
}

// Merge motion within one frame. Keep both edges of short key taps, even
// when the main thread and game worker run at very different speeds.
export function inputPump(wasm,port,session) {
  const edges=[];
  let dx=0,dy=0,buttons=0;
  const clamp=n=>Math.max(-4096,Math.min(4096,n));
  port.onmessage=({data})=>{
    if(session && session.paused && data?.save===true) {session.save=true;return;}
    if(session && data?.quit===true) {session.quit=true;return;}
    if(session && typeof data?.pause==='boolean') {session.paused=data.pause;return;}
    if(!data || ![data.buttons,data.dx,data.dy].every(Number.isSafeInteger) ||
       data.buttons<0 || data.buttons>=1024) return;
    dx=clamp(dx+data.dx);
    dy=clamp(dy+data.dy);
    if(data.buttons!==buttons) {
      buttons=data.buttons;
      if(edges.length>=32) edges.length=0;
      edges.push(buttons);
    }
  };
  return ()=>{
    if(!dx && !dy && !edges.length) return;
    for(const state of edges)
      if(!wasm._game_input(state,0,0)) throw Error('Native button event failed');
    edges.length=0;
    if((dx || dy) && !wasm._game_input(buttons,dx,dy)) throw Error('Native motion event failed');
    dx=dy=0;
  };
}

export function playerView(wasm) {
  const at=wasm._game_view();
  if(!at) return null;
  const view=Array.from(new Float32Array(wasm.HEAPU8.buffer,at,6),n=>Math.round(n*100)/100);
  if(!view.every(Number.isFinite)) throw Error('Invalid game view');
  return view;
}
