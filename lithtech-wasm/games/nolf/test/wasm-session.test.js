'use strict';

// Exercise the production adapter and actual WASM with local ranges. This is
// The optional storage run exercises real IDBFS against fake-indexeddb.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const web = path.resolve(__dirname,'../web');
const data = process.env.WASM_GAME_DATA_ROOT;
const storage = Boolean(process.env.LITH_TEST_INDEXEDDB);
if (storage) require('fake-indexeddb/auto');
const framework = storage && require(path.resolve(process.env.WASM_GAME_FRAMEWORK_ROOT ||
  path.join(__dirname,'../../../../../wasm-game-framework'),'dist/wasm-game-framework.js'));
const source = fs.readFileSync(path.join(web,'game-adapter.js'),'utf8');
const files = require('../web/wasm-game-data.json').files.map(file => ({
  key:file.key, name:file.name, valid:true, sizes:[file.size]
}));
const wasmPath = path.join(web,'nolf-game.wasm');
const wasmUrl = pathToFileURL(wasmPath).href;
let traffic = 0, short = false;

class LocalRange {
  open(method,url,async) {
    assert.equal(method,'GET');
    assert.equal(async,false);
    assert.equal(url.searchParams.get('variant'),'nolf-wasm');
    assert.match(url.pathname,/^\/games\/nolf\/game-data\/files\//);
    this.file = files.find(file => file.key === path.basename(url.pathname));
    assert.ok(this.file);
  }
  overrideMimeType() {}
  setRequestHeader(name,value) {
    assert.equal(name,'Range');
    const match = /^bytes=(\d+)-(\d+)$/.exec(value);
    this.start = Number(match[1]);
    this.end = Number(match[2]);
  }
  send() {
    const filename = path.join(data,this.file.name);
    const fd = fs.openSync(filename,'r');
    try {
      const length = this.end - this.start + 1;
      assert.ok(length > 0 && length <= 1024*1024);
      const buf = Buffer.alloc(length);
      assert.equal(fs.readSync(fd,buf,0,length,this.start),length);
      this.responseText = buf.toString('latin1');
      this.status = short ? 200 : 206;
      traffic += length;
    } finally { fs.closeSync(fd); }
  }
  getResponseHeader(name) {
    assert.equal(name,'Content-Range');
    return 'bytes '+this.start+'-'+this.end+'/'+this.file.sizes[0];
  }
}

async function session(stored) {
  let frame, draw, saved, rejectSave = false, retry, alert, crash, frames = 0;
  const runtime = {ownerDocument:{createElement:()=>({
    style:{},appendChild(){},remove(){alert=null;},setAttribute(){},
    addEventListener(type,fn){if(type==='click') retry=fn;}
  })},appendChild(node){alert=node;}};
  const events = {};
  const canvas = {
    addEventListener(event,callback){ events[event] = callback; },
    focus(){},
    getContext() {
      return {
        createImageData(w,h){ return {data:new Uint8ClampedArray(w*h*4)}; },
        putImageData(image){ draw = image.data; }
      };
    }
  };
  const env = {
    URL, Uint8Array, window:canvas,
    location:{href:'https://example.invalid/games/nolf/'},
    XMLHttpRequest:LocalRange,
    WasmGameFramework:{publicUrl(url){
      if (url === '/lith-browser.mjs') return pathToFileURL(path.join(__dirname,'../../../shared/lith-browser.mjs')).href;
      return url.startsWith('/game-data/') ? '/games/nolf'+url : pathToFileURL(path.join(web,url)).href;
    }},
    requestAnimationFrame(callback){ frames++; frame = callback; }
  };
  vm.runInNewContext(source,env,{importModuleDynamically:vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER});
  const adapter = env.WasmGameAdapter;
  const savePath = '/save/nolf-wasm/explore.view';
  const manager = storage && framework.createPersistenceManager({namespace:'viewer',root:'/save/nolf-wasm',intervalMs:0});
  let output, dirty = false;
  const ctx = {
    variant:'nolf-wasm', elements:{canvas,runtime}, showLoading(){}, setLoading(){}, log(){},
    showRuntime(){}, setEngineState(state,detail){ if(state==='crashed') crash=detail.message; },
    dataClient:{status:async()=>({ready:true,files})},
    persistence:{
      root:'/save/nolf-wasm',
      async attach(FS,options){
        assert.ok(FS.filesystems.IDBFS);
        if (manager) {
          await manager.attach(FS,options);
          if (stored) assert.deepEqual(FS.readFile(savePath),stored);
        } else {
          FS.mkdirTree(this.root);
          if (stored) FS.writeFile(savePath, stored);
        }
        output = FS;
      },
      async destroy(){},
      markDirty(){ dirty = true; if (manager) manager.markDirty(); },
      async save(){
        assert.ok(dirty);
        if (rejectSave) throw new Error('quota');
        if (manager) await manager.save();
        saved = output.readFile(savePath);
        dirty = false;
      }
    }
  };
  const key = code => events.keydown({target:canvas, type:'keydown',code, preventDefault(){}});
  const render = time => { frame(time); return createHash('sha256').update(draw).digest('hex'); };
  await adapter.init(ctx);
  await adapter.start(ctx);
  assert.equal(adapter.readEngineState(),'menu');
  assert.equal(canvas.width,640);
  assert.equal(canvas.height,480);
  render(0);
  key('Enter');
  if (stored) {
    key('ArrowDown');
    key('Enter');
    assert.equal(adapter.readEngineState(),'gameplay');
    if (manager) manager.discard();
    return render(16);
  }
  const click = (x,y) => {
    adapter.pointerMove({x,y,inside:true});
    for (const pressed of [true,false]) adapter.pointerButton({x,y,inside:true,pressed,button:0});
  };
  click(570,450);
  assert.equal(adapter.readEngineState(),'menu');
  click(90,150);
  click(90,150);
  assert.equal(adapter.readEngineState(),'gameplay');
  const first = render(16);
  assert.ok(new Set(new Uint32Array(draw.buffer)).size > 1000, 'expected textured world');
  key('KeyW');
  events.keyup({code:'KeyW'});
  const moved = render(95);
  assert.notEqual(first,moved);
  assert.equal(render(115),moved,'quick tap moves once');
  key('KeyW'); events.blur();
  assert.equal(render(135),moved,'blur clears pending tap');
  adapter.controllerFrame({actions:{lookX:-1,forward:1}, deltaMs:25});
  const looked = render(150);
  assert.notEqual(looked,moved);
  adapter.controllerChanged({activeIndex:null});
  assert.equal(render(180),looked);
  rejectSave = true;
  key('F6');
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(alert.textContent,/quota/);
  assert.equal(saved,undefined);
  rejectSave = false;
  await retry();
  assert.equal(alert,null);
  assert.ok(saved?.length);
  // A native write failure must retain the previous valid file.
  output.mkdir(savePath+'.tmp');
  key('F6');
  assert.match(alert.textContent,/preserved/);
  assert.deepEqual(output.readFile(savePath),saved);
  output.rmdir(savePath+'.tmp');
  await retry();
  for (let i=0; alert && i<50; i++) await new Promise(resolve=>setTimeout(resolve,2));
  assert.equal(alert,null);
  adapter.captureLost();
  assert.equal(adapter.readEngineState(),'paused');
  key('Escape');
  assert.equal(adapter.readEngineState(),'gameplay');
  adapter.pointerMove({captured:true,movementX:160,movementY:30});
  assert.notEqual(render(200),looked);
  key('F9');
  assert.equal(render(220),looked);
  key('Escape');
  click(85,245); // main menu
  click(85,150); // single player
  click(85,180); // choose level
  click(85,180); // M01S02
  assert.equal(adapter.readEngineState(),'gameplay');
  assert.notEqual(render(240),looked);
  key('F9');
  assert.equal(render(260),looked,'cross-level bookmark');
  adapter.preferencesChanged({qualityProfile:'fast',targetFps:30});
  const fast = render(300);
  assert.notEqual(fast,looked,'lower native detail');
  adapter.pointerMove({captured:true,movementX:160,movementY:30});
  assert.equal(render(310),fast,'frame cap');
  assert.notEqual(render(340),fast);
  key('Escape');
  click(85,245);
  click(85,150);
  click(85,180);
  short=true;
  try { click(85,210); } finally { short=false; }
  assert.equal(adapter.readEngineState(),'crashed');
  assert.match(crash,/Incomplete range/);
  assert.ok(crash.length<=320);
  const before = frames;
  frame(380);
  assert.equal(frames,before,'crash stops RAF');
  if (manager) manager.discard();
  return {saved,looked};
}

async function main() {
  if (!data || !fs.existsSync(wasmPath)) {
    if (process.env.NOLF_REQUIRE_WASM) throw new Error('Build NOLF WASM and set WASM_GAME_DATA_ROOT.');
    console.log('NOLF WASM session skipped. Requires built module and WASM_GAME_DATA_ROOT.');
    return;
  }
  const previous = global.fetch;
  global.fetch = async url => {
    assert.equal(String(url),wasmUrl);
    return new Response(fs.readFileSync(wasmPath),{headers:{'Content-Type':'application/wasm'}});
  };
  try {
    const {saved,looked} = await session(null);
    assert.equal(await session(saved),looked);
    assert.ok(traffic < 256 * 1024 * 1024, 'viewer should not read all owner archives');
    console.log('NOLF WASM viewer passed. Restored frame '+looked+', two launches read '+traffic+' bytes.');
  } finally { global.fetch = previous; }
}

main().catch(error=>{console.error(error);process.exitCode=1;});
