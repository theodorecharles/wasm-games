// Choose a display for the new game window. Only move a mapped window
// after matching its PID to this test's own Chrome instance.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {setTimeout as delay} from 'node:timers/promises';
const hypr=(...args)=>execFileSync('hyprctl',args,{encoding:'utf8'}).trim();
const read=key=>JSON.parse(hypr('-j',key));
const dispatch=action=>assert.equal(hypr('dispatch','hl.dsp.'+action),'ok');

export function chooseDisplay(monitors) {
  const active=monitors.filter(m=>!m.disabled && m.dpmsStatus!==false && (!m.mirrorOf || m.mirrorOf==='none') &&
    /^[\w-]+$/.test(m.name) && m.width>0 && m.height>0 && m.scale>0);
  const largeExternal=m=>!/^(eDP|LVDS|DSI)/i.test(m.name) && m.width>=1920 && m.height>=1080;
  const preferred=active.filter(largeExternal);
  // The native drawing buffer can be larger than the logical desktop.
  // A scaled internal panel remains usable when the second screen is off.
  return (preferred.length?preferred:active)
    .sort((a,b)=>b.width*b.height-a.width*a.height || Number(!!b.focused)-Number(!!a.focused))[0];
}

export function selectDisplay() {
  const monitor=chooseDisplay(read('monitors'));
  assert(monitor,'No active display for the game window');
  return monitor;
}

export async function showOnDisplay(page,monitor) {
  const tools=await page.context().browser().newBrowserCDPSession();
  let pid;
  try {
    pid=(await tools.send('SystemInfo.getProcessInfo')).processInfo.find(p=>p.type==='browser').id;
  } finally {await tools.detach();}
  const own=()=>read('clients').find(c=>c.pid===pid && c.mapped && !c.hidden && /^0x[\da-f]+$/i.test(c.address));
  let win;
  for(let attempt=0;attempt<40 && !(win=own());attempt++) await delay(50);
  assert(win,'No visible window owned by the test process');
  const target='window="address:'+win.address+'"';
  if(win.monitor!==monitor.id) {
    assert(monitor.activeWorkspace.id>0);
    dispatch('window.move({workspace="'+monitor.activeWorkspace.id+'",follow=true,'+target+'})');
  }
  dispatch('focus({'+target+'})');
  dispatch('window.fullscreen({mode="fullscreen",action="set",'+target+'})');
  await page.bringToFront();
  for(let i=0;i<40;i++) {
    await delay(50);
    const current=own();
    if(current && i===14 && current.address===win.address) {
      // Chrome can apply a restored geometry after the first mapped event.
      dispatch('focus({'+target+'})');
      if(current.fullscreen!==2) dispatch('window.fullscreen({mode="fullscreen",action="set",'+target+'})');
      await page.bringToFront();
    }
    if(i===39) console.warn('Test window',pid,current?.size,current?.monitor,current?.fullscreen,
      read('activewindow').pid===pid,await page.evaluate(()=>[document.visibilityState,document.hasFocus()]));
    if(current?.monitor===monitor.id && current.fullscreen===2 &&
       current.size[0]>=monitor.width/monitor.scale-1 && current.size[1]>=monitor.height/monitor.scale-1 &&
       read('activewindow').pid===pid && await page.evaluate(()=>document.hasFocus() && document.visibilityState==='visible')) {
      console.log('Foreground Chrome',pid,monitor.name,current.size);
      return;
    }
  }
  throw Error('Full-screen test window is not in the foreground on the selected display');
}
