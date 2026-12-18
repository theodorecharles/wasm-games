'use strict';

// Inspection tools stay in menu state. The private campaign worker enters
// gameplay only after a native client connects and acquires pointer lock.
globalThis.WasmGameAdapter = Object.freeze({
  readEngineState(context) { return context.shell.engineState(); },
  async start(context) {
    const {canvas,runtime} = context.elements;
    const url = path => context.framework.publicUrl('/'+path);
    const node = (tag, text, parent) => {
      const el = document.createElement(tag);
      el.textContent = text;
      parent.append(el);
      return el;
    };
    const action = (parent, text, handler) => {
      const button = node('button',text,parent);
      button.type='button';
      button.onclick=handler;
      return button;
    };
    const call = async (path, id, token) => {
      const headers={'X-Lab-Client':'portal2'};
      if (id) headers['X-Room']=id;
      if (token) headers['X-Member']=token;
      const response=await fetch(url(path), {method:path.startsWith('rooms/')?'POST':'GET',
        headers, cache:'no-store',signal:AbortSignal.timeout(8000)});
      if (response.ok && path.startsWith('world?')) return new Float32Array(await response.arrayBuffer());
      const value = await response.json();
      if (!response.ok) throw Object.assign(Error(value.error || 'Request failed'), {status:response.status});
      return value;
    };

    context.showRuntime('menu');
    const panel=node('section','',runtime);
    panel.dataset.shellCard='wide';
    panel.style.position='absolute';
    panel.style.maxHeight='94vh';
    panel.style.overflow='auto';
    panel.setAttribute('aria-label','Development tools');
    const title=node('h2','Single player',panel);
    const detail=node('p','Checking the local campaign…',panel);
    const results=node('p','',panel);
    results.setAttribute('role','status');
    const startCampaign=node('button','Choose Portal 2 folder',panel);
    startCampaign.type='button';
    startCampaign.hidden=true;
    const roomButton=action(panel,'Explore textured room',async()=>{
      roomButton.disabled=true;
      try {
        const {enterRoom}=await import(url('room-viewer.mjs'));
        enterRoom({runtime,panel,button:roomButton,url,detail});
      } catch(error) { roomButton.disabled=false;detail.textContent=error.message; }
    });
    roomButton.hidden=true;
    const map=node('select','',panel);
    map.setAttribute('aria-label','Campaign map');
    map.hidden=true;
    const inspect=action(panel,'Inspect opening map',async()=>{
      inspect.disabled=true;
      map.disabled=true;
      let tools;
      try {
        const selected=map.value||'sp_a1_intro1';
        const [{view},world]=await Promise.all([import(url('viewer.mjs')),call('world?map='+selected)]);
        tools=node('div','',runtime);
        tools.dataset.shellRuntimeControls='';
        const back=action(tools,'Back to inspection',()=>stop());
        const stop=view(canvas,world,()=>{
          tools.remove();panel.hidden=false;inspect.focus();
        });
        back.title='Escape';
        panel.hidden=true;
        canvas.focus();
      } catch(error) { tools?.remove();detail.textContent=error.message; }
      finally { inspect.disabled=false;map.disabled=false; }
    });
    map.onchange=()=>{inspect.textContent=map.selectedIndex===0?'Inspect opening map':'Inspect selected map';};
    inspect.disabled=true;
    const help=node('p','WASD to move · Drag to look · Q/E for height · R to reset · Esc to return',panel);
    help.hidden=true;
    const movies=node('div','',panel);
    node('h2','Co-op sessions',panel);
    const note=node('p','',panel);
    note.setAttribute('role','status');
    const lobby=node('div','',panel);
    const message=node('p','',panel);
    message.setAttribute('role','alert');
    const key='portal2.dev.coop';
    let member=null, busy=false, lastList='', timer;
    try {member=JSON.parse(sessionStorage.getItem(key));}catch{}
    function remember(next) {
      member=next;
      try {
        if(member) sessionStorage.setItem(key,JSON.stringify(member));
        else sessionStorage.removeItem(key);
      } catch { message.textContent='Refresh recovery unavailable in this tab.'; }
    }
    function renderRoom(room) {
      const role=member.role==='host'?'Hosting':'Joined';
      note.textContent=role+' · '+room.name+' · '+room.players+'/2 · '+
        (room.players===2?'Pair connected. Gameplay integration pending.':'Waiting for a partner…');
      if (lastList==='member') return;
      lobby.replaceChildren();
      action(lobby,member.role==='host'?'Close session':'Leave session',()=>update('leave'));
      lastList='member';
    }
    function renderList(rooms) {
      const stamp=JSON.stringify(rooms);
      if (lastList===stamp) return;
      note.textContent=rooms.length?'Choose an open campaign.':'No open sessions. Host one to invite a partner.';
      lobby.replaceChildren();
      action(lobby,'Host co-op',()=>update('host'));
      for(const room of rooms) action(lobby,'Join '+room.name+' · 1/2',()=>update('join',room.id));
      lastList=stamp;
    }
    async function update(op,id) {
      if (busy) return;
      busy=true;
      try {
        if (op) message.textContent='';
        if (op==='leave') {
          await call('rooms/leave',member.id,member.token);
          remember(null);
        }
        if (op==='join'||op==='host') {
          const result=await call('rooms/'+op,id);
          remember({id:result.room.id,role:result.role,token:result.token});
          renderRoom(result.room);
        } else if (member) {
          const result=await call('rooms/renew',member.id,member.token);
          renderRoom(result.room);
        } else renderList(await call('rooms'));
      } catch(error) {
        if (error.status===410) { remember(null);lastList='';lobby.replaceChildren();note.textContent=''; }
        message.textContent=error.message;
      } finally { busy=false; }
    }
    const poll=()=>{clearInterval(timer);timer=setInterval(()=>update(),2500);};
    poll();
    window.addEventListener('pagehide',()=>clearInterval(timer));
    window.addEventListener('pageshow',e=>{if(e.persisted){poll();void update();}});
    void update();
    try {
      const data=await call('solo');
      if(data.checked) {
        title.textContent='Single player · Map inspection';
        roomButton.hidden=!data.room;
        detail.textContent=data.maps+' campaign maps checked. '+(data.room?'Explore the opening room or inspect static maps. Campaign events are still in development.':'The viewer shows static geometry only.');
        if(data.campaign) {
          try {
            const [{installCampaign},layout]=await Promise.all([
              import(url('private/campaign.mjs')),call('private/campaign-inputs')]);
            title.textContent='Single player · Opening map';
            installCampaign({context,panel,button:startCampaign,description:detail,url,layout});
          } catch(error) {detail.textContent='Opening map unavailable. '+error.message;}
        }
        help.hidden=false;
        inspect.disabled=false;
        Promise.all([import(url('movie-viewer.mjs')),call('private/video-data')])
          .then(([{installViewer},items])=>installViewer({panel,controls:movies,runtime,url,items,node,action}))
          .catch(error=>{movies.textContent='Movie checks unavailable. '+error.message;});
        if(data.probes){
          results.textContent='Running WASM script and collision checks…';
          try {
            const {browserChecks}=await import(url('probes.mjs'));
            const {route,motion}=await browserChecks(url);
            results.textContent='WASM checks passed · '+route.length+' maps in script order · '+
              motion.steps+' physics steps · floor '+motion.floor.toFixed(1)+' · sphere center '+motion.final.toFixed(1);
            route.forEach((id,i)=>{node('option',(i+1)+' · '+id,map).value=id;});
            map.hidden=false;
          } catch(e){results.textContent='WASM check failed. '+e.message;}
        }
      } else detail.textContent='Waiting for the local Steam installation. Reload after it finishes.';
    } catch(error) { detail.textContent=error.message; }
  }
});
