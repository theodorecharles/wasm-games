'use strict';
// Synthetic fixtures only. Read the checked-in delegates and replay just the
// bootstrap and CD glue in a temporary directory, without launching an engine.
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
function musicSource(game) {
  const script = fs.readFileSync(path.join(root, 'games', game, 'web/game-adapter.js'), 'utf8');
  const start = script.indexOf('function selectDisc(');
  const stop = script.indexOf('let musicFiles =');
  assert.ok(start >= 0 && stop > start);
  return script.slice(start,stop);
}
const one = musicSource('quake');
const two = musicSource('quake2');
assert.equal(one.slice(0,one.indexOf('// Quake')),two.slice(0,two.indexOf('// Quake')));
const source = one + two.slice(two.indexOf('async function mountDisc'));
const {selectDisc, quakeDisc, mountDisc} = vm.runInNewContext(source+'\n({selectDisc, quakeDisc, mountDisc})');
function nativeSource(game, relative, patches) {
  const tmp = fs.mkdtempSync(path.join(require('node:os').tmpdir(),'id2-music-'));
  try {
    for (const patch of patches)
      execFileSync('git',['apply','--include='+relative,path.join(root,'games',game,'patches',patch)],{cwd:tmp});
    return fs.readFileSync(path.join(tmp,relative),'utf8');
  } finally {
    fs.rmSync(tmp,{recursive:true});
  }
}
const bootstrap = nativeSource('quake2','web/pre.js',['browser.patch','browser-music.patch']);
const bridge = nativeSource('quake','WinQuake/cd_emscripten.c',['browser-music.patch']);
const body = bridge.split('float gain), {')[1].split('});')[0];
// Combined soundtrack numbering from Yamagi's client/sound/ogg.c.
const nativeMapping = {
  'quake2':[2,3,4,5,6,7,8,9,10,11],
  'quake2-xatrix':[9,13,14,7,16,2,15,3,4,18],
  'quake2-rogue':[12,13,14,15,16,17,18,19,20,21]
};
const nativeMusic = new Function('Module','operation','track','loop','gain',body);
function stubFile(name, codec='vorbis') {
  // Only a synthetic identification header. Never a decodable audio track.
  const bytes = new Uint8Array(40);
  bytes.set(Buffer.from('OggS'));
  bytes[26]=1; bytes[27]=7; bytes[28]=1;
  bytes.set(Buffer.from(codec),29);
  return {name,size:bytes.length,async arrayBuffer(){return bytes.slice().buffer;}};
}
function fakeHost() {
  const events = () => {
    const listeners = new Map();
    return {
      addEventListener(k,f) {listeners.set(k,f);},
      removeEventListener(k,f) {if(listeners.get(k)===f)listeners.delete(k);},
      emit(k,event={}){listeners.get(k)?.(event);},
      count(){return listeners.size;},
    };
  };
  let token = 0;
  const revoked = [], players = [], doc = events();
  const host = {...events(), document:doc,
    URL: {createObjectURL(){return 'blob:fixture'+ ++token;},revokeObjectURL(url){revoked.push(url);}},
    Audio: class {
      constructor(){players.push(this);this.start=0;this.paused=true;}
      play(){
        ++this.start;
        if (host.blocked) return Promise.reject({name:'NotAllowedError'});
        this.paused=false;
      }
      pause(){this.paused=true;}
      load(){}
      removeAttribute(attr){assert.equal(attr,'src');this.src='';}
    }
  };
  return {host,doc,players,revoked};
}
test('disc and combined numbering match the native Yamagi function exactly', () => {
  const expected=nativeMapping;
  const all=Array.from({length:20},(_,i)=>stubFile('Track'+String(i+2).padStart(2,'0')+'.ogg'));
  for(const variant of Object.keys(expected)){
    const combined=selectDisc(all, variant, true);
    const single=selectDisc(all, variant, false);
    assert.equal(combined.size,10);
    for(let i=2;i<=11;i++){
      assert.equal(combined.get(i),all[expected[variant][i-2]-2]);
      assert.equal(single.get(i),all[i-2]);
    }
  }
});
test('safe filenames, duplicates, unsupported encodings and memory bound', () => {
  const files=['track02.MP3','03.ogg','track04.flac','05.wav','track01.ogg','../../06.ogg','07.ogg.exe','08.opus','12.ogg'];
  assert.deepEqual(Array.from(selectDisc(files.map(n=>stubFile(n)),'quake',false).keys()),[2,3,4,5]);
  assert.deepEqual(Array.from(selectDisc(files.map(n=>stubFile(n)),'quake2',false).keys()),[3]);
  assert.throws(()=>selectDisc([stubFile('02.ogg'),stubFile('track02.OGG')],'quake2',false),/one file/);
  assert.throws(()=>selectDisc([{name:'02.ogg',size:161*1024*1024}],'quake2',false),/160 MiB/);
  assert.equal(quakeDisc(new Map(),()=>{}),null);
});
test('Quake II uses read-only MEMFS paths and skips unsupported/expired streams', async () => {
  const reads=[], chmods=[], logs=[];
  const FS={mkdirTree(p){reads.push(p);},writeFile(p,data,opt){assert.ok(opt.canOwn);reads.push(p);},
    chmod(p,n){chmods.push([p,n]);},unlink(){}};
  await mountDisc(FS,new Map(),'rogue',()=>{});
  assert.deepEqual(reads,[]);
  const files=[stubFile('Track12.ogg'),stubFile('Track13.ogg','Opus'),stubFile('Track14.ogg')];
  files[2].arrayBuffer=async()=>{throw new Error('stale');};
  await mountDisc(FS,selectDisc(files,'quake2-rogue',true),'rogue',e=>logs.push(e));
  assert.deepEqual(reads,['/data/rogue/music','/data/rogue/music/02.ogg']);
  assert.deepEqual(chmods,[['/data/rogue/music/02.ogg',0o444],['/data/rogue/music',0o555]]);
  assert.equal(logs.length,2);
  await mountDisc(FS,selectDisc([stubFile('11.ogg')],'quake2',false),'../save',()=>{});
  assert.equal(reads.at(-1),'/data/baseq2/music/11.ogg');
});
test('Quake native bridge honors numeric cues, level, pause, hidden tabs, stop and cleanup', () => {
  const {host,doc,players,revoked} = fakeHost();
  const tracks = selectDisc([stubFile('02.wav'),stubFile('11.mp3')],'quake',false);
  const mod = {quakeDisc:quakeDisc(tracks,assert.fail,host)};
  const op = (...args)=>nativeMusic(mod,...args);
  op(4,0,0,0.25);
  op(1,2,1);
  const a=players[0];
  assert.ok(a.loop && !a.paused && a.volume === 0.25);
  op(1,2,1);assert.equal(players.length,1);
  op(2);assert.ok(a.paused);
  doc.hidden=true;op(3);assert.ok(a.paused);
  doc.hidden=false;doc.emit('visibilitychange');assert.ok(!a.paused);
  op(4,0,0,3);assert.equal(a.volume,1);
  op(1,11,0);assert.equal(revoked.length,1);assert.ok(a.paused && !players[1].loop);
  op(1,9,1);assert.equal(revoked.length,2);assert.ok(players[1].paused);
  op(1,2,1);op(0);assert.equal(revoked.length,3);
  op(5);op(5);assert.equal(tracks.size,0);
  assert.equal(doc.count()+host.count(),0);
  nativeMusic({},1,2,1,0.5);
});
test('blocked playback retries only on trusted interaction, page exit releases handles', async () => {
  const {host,doc,players,revoked}=fakeHost();
  host.blocked=true;
  const disc=quakeDisc(new Map([[2,stubFile('02.ogg')]]),assert.fail,host);
  disc.play(2,true);
  await Promise.resolve();
  host.blocked=false;
  doc.emit('pointerdown',{isTrusted:false});assert.equal(players[0].start,1);
  doc.emit('keydown',{isTrusted:true});assert.ok(!players[0].paused);
  host.emit('pagehide',{persisted:true});assert.ok(players[0].paused && !revoked.length);
  host.emit('pageshow');assert.ok(!players[0].paused);
  host.emit('pagehide');assert.equal(revoked.length,1);
  assert.equal(doc.count()+host.count(),0);
});
test('music picker opts in, can remap packs, clears state and supplies independent snapshots', () => {
  let box;
  function element(tag) {
    return {tag,files:[],children:[],style:{},append(...c){this.children.push(...c);},
      setAttribute(){},addEventListener(k,f){this[k]=f;},set value(x){if(!x)this.files=[];}};
  }
  const musicPicker = vm.runInNewContext(source+'\nmusicPicker',{document:{createElement:element}});
  const files=musicPicker({elements:{play:{insertAdjacentElement(pos,el){assert.equal(pos,'beforebegin');box=el;}}}},'quake2-rogue');
  const picker=box.children[1].children[0], combined=box.children[2].children[0];
  assert.equal(files().size,0);
  picker.files=[stubFile('Track12.ogg')];picker.change();
  assert.equal(files().size,0);
  combined.checked=true;combined.change();
  const mounted=files();assert.ok(mounted.has(2));
  box.children.at(-1).click();assert.equal(files().size,0);assert.equal(mounted.size,1);
});
test('patched Quake II pre-run preserves exact owner lists and seals each music directory', async () => {
  const script=bootstrap;
  class Header {
    constructor(size) { this.size=size; }
    slice(a,b) {
      assert.equal(a,0);assert.equal(b,4);
      return {arrayBuffer: async()=>new Uint8Array([80,65,67,75]).buffer};
    }
  }
  for (const expansion of ['', 'rogue', 'xatrix']) {
    const roots = [], locks = [], writes = [];
    const FS = {
      mkdirTree() {},
      chmod(path, mode){locks.push([path,mode]);},
      writeFile(path){
        assert.ok(locks.every(([dir])=>!path.startsWith(dir+'/')));
        writes.push(path);
      }
    };
    const entries = [183997730,12992754,45055].map((size,i)=>({
      file:new Header(size),policy:{key:'pak'+i+'.pak'},mountName:'pak'+i+'.pak'
    }));
    if (expansion) entries.push({file:new Header(expansion==='rogue'?109117652:93310499),
       policy:{key:expansion+'-pak0.pak'},mountName:'pak0.pak'});
    const track = stubFile('09.ogg');
    const Module={quake2Expansion:expansion, quake2OwnerData:{entries}, quake2InstallMusic(fs){
      return mountDisc(fs,new Map([[9,track]]),expansion,assert.fail);
    }};
    const framework={async mountOwnerFiles(fs, list, options) {
      assert.equal(fs,FS);assert.equal(options.mode,'memfs');
      assert.ok(list.every(item=>entries.includes(item)));
      assert.deepEqual(list.map(x=>x.mountName).join(','),options.root==='/data/baseq2'?'pak0.pak,pak1.pak,pak2.pak':'pak0.pak');
      roots.push(options.root);
    }};
    await new Promise((resolve,reject)=>{
      vm.runInNewContext(script,{Module,Blob:Header,FS,WasmGameFramework:framework,
        addRunDependency(){},removeRunDependency:resolve,abort:reject});
      Module.preRun[0]();
    });
    const gameRoot='/data/'+(expansion||'baseq2');
    assert.deepEqual(roots,expansion?['/data/baseq2',gameRoot]:['/data/baseq2']);
    assert.deepEqual(writes,[gameRoot+'/music/09.ogg']);
    assert.deepEqual(locks[0],[writes[0],0o444]);
    assert.deepEqual(locks[1],[gameRoot+'/music',0o555]);
    assert.deepEqual(locks.at(-1),['/data',0o555]);
    assert.ok(!Module.quake2AssetFailed);
  }
});
