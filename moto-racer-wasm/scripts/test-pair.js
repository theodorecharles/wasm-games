// Two independent guests in one visible Chrome window. Each uses its own
// game worker, audio mixer, controller, WebGL renderer and Play Link socket.
export function prepare(play, status) {
  const ready = new Map();
  const names = ['TED','BOB'];
  const clients = names.map((name, index) => {
    const frame=document.createElement('iframe');
    frame.title=name;
    frame.allow='autoplay';
    frame.src='/?stats&rider=' + (index+1);
    frame.style.cssText='border:0;width:50%;height:100%;position:fixed;top:0;left:'+index*50+'%;visibility:hidden';
    document.body.append(frame);
    return frame;
  });
  window.riderReady = (id,state) => {
    ready.set(id,state);
    if (ready.size===2) run([ready.get('1'),ready.get('2')],names);
  };
  status.textContent='Play Link · Speed Bay';
  play.textContent='Start both riders';
  play.onclick=()=>{
    for (const frame of clients) {
      frame.style.visibility='visible';
      frame.contentDocument.querySelector('#play').click();
    }
    document.querySelector('main').hidden=true;
    document.querySelector('nav').hidden=true;
  };
  Promise.all(clients.map(frame=>new Promise(resolve=>frame.onload=resolve))).then(()=>{
    play.disabled=false;
    play.focus();
  });
}

function run(players,names) {
  const out=document.createElement('canvas');
  out.width=1024; out.height=1232;
  const ctx=out.getContext('2d',{alpha:false});
  const paint=()=>{
    ctx.fillStyle='#080a11';
    ctx.fillRect(0,0,out.width,out.height);
    players.forEach(({canvas},i)=>{
      const y=i*616;
      const scale=Math.min(1024/canvas.width,576/canvas.height);
      const w=canvas.width*scale,h=canvas.height*scale;
      ctx.drawImage(canvas,(1024-w)/2,y+40+(576-h)/2,w,h);
      ctx.fillStyle=i===0?'#ffcc24':'#52deff';
      ctx.font='italic bold 24px sans-serif';
      ctx.fillText((i===0?'HOST   /   ':'GUEST   /   ') + names[i],20,y+29);
      ctx.fillStyle='#ddd';
      ctx.font='19px monospace';
      ctx.fillText(canvas.ownerDocument.querySelector('#stats').textContent,755,y+28);
    });
  };
  const painting=setInterval(paint,1000/30);
  const stream=out.captureStream(30);
  const {gain,audio,notify}=players[0];
  const tap=audio.createMediaStreamDestination();
  gain.connect(tap);
  players[1].gain.gain.value=0;
  stream.addTrack(tap.stream.getAudioTracks()[0]);
  const recorder=new MediaRecorder(stream,{mimeType:'video/webm;codecs=vp8,opus',videoBitsPerSecond:4550000});
  const chunks=[];
  recorder.ondataavailable=e=>{ if(e.data.size)chunks.push(e.data); };
  recorder.onstop=async()=>{
    clearInterval(painting);
    gain.disconnect(tap);
    stream.getTracks().forEach(t=>t.stop());
    const response=await fetch('/playtest.webm',{method:'POST',body:new Blob(chunks,{type:'video/webm'})});
    notify(response.ok?'Link test complete':'Capture could not be saved');
  };
  recorder.start(1000);
  const [host,guest]=players;
  function key(p,ms,code,duration=120) {
    const c=p.canvas;
    for (const [name,t] of [['keydown',ms],['keyup',ms+duration]]) {
      setTimeout(()=>c.dispatchEvent(new KeyboardEvent(name,{code,bubbles:true,cancelable:true})),t);
    }
  }
  function click(p,ms,x,y) {
    const c=p.canvas;
    for (const [name,t] of [['pointermove',ms],['pointerdown',ms+85],['pointerup',ms+210]]) {
      setTimeout(()=>{
        const r=c.getBoundingClientRect();
        c.dispatchEvent(new PointerEvent(name,{
           pointerId:1,button:0,clientX:r.left+x*r.width/640,clientY:r.top+y*r.height/480,bubbles:true
        }));
      },t);
    }
  }
  players.forEach((p,i)=>{
    key(p,1150,'Escape');
    key(p,3550,'Enter');
    for (let j=0;j<3;j++) {
      key(p,5700+235*j,'Backspace');
      key(p,6500+235*j,'Key'+names[i][j]);
    }
    key(p,7550,'Enter');
    key(p,9420,'ArrowLeft');
    key(p,9810,'ArrowRight');
    key(p,10300,'Enter');
  });
  click(host,12400,149,214);
  click(host,14600,365,439);
  click(guest,16500,149,214);
  click(guest,18900,175,165);
  click(guest,20200,451,410);
  click(guest,24000,413,466);
  click(host,27000,413,466);
  key(host,31100,'ArrowUp',16000);
  key(guest,34100,'ArrowUp',12800);
  key(host,39200,'ArrowLeft',170);
  key(guest,40400,'ArrowRight',125);
  key(guest,41200,'ArrowLeft',160);
  key(host,43800,'ArrowRight',150);
  setTimeout(()=>recorder.stop(),48500);
}
