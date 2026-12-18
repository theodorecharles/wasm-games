// Local-only lab. No static directory, upload route, credentials or external listener.
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { readFileSync, existsSync, lstatSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve, join } from 'node:path';
import { campaignInputs } from './game-input.mjs';
import { roomBytes } from './room-input.mjs';
import { Rooms } from '../coop/rooms.mjs';
import { soloReport, installation, steamApps } from './inspect.mjs';
import { openingWorld, readMap } from './world.mjs';
import { worldSolids } from './physics.mjs';
import { videoFiles, streamMovie } from './video-files.mjs';
import {names} from '../native/runtime-modules.mjs';

const require = createRequire(import.meta.url);
const root = fileURLToPath(new URL('..', import.meta.url));
const fw = resolve(process.env.WASM_FRAMEWORK_DIR || join(root, '../../wasm-game-framework'));
const { publicDocument } = require(join(fw,'server/public-path.js'));
const { createPwaManifest, createSiteServiceWorkerSource } = require(join(fw,'server/pwa.js'));
const shellRoot=join(fw,'dist'), siteRoot=join(root,'web');
const basePath = '/portal2/';
const cfg=JSON.parse(readFileSync(join(siteRoot,'wasm-game.json')));
const files = new Map([
  ['wasm-game.json','application/json'], ['game-adapter.js','text/javascript'],
  ['viewer.mjs','text/javascript'], ['room-viewer.mjs','text/javascript'], ['mark.svg','image/svg+xml'],
  ['probes.mjs','text/javascript'],
  ['web-video.mjs','text/javascript'], ['movie-viewer.mjs','text/javascript'],
  ['shared-shell/wasm-game-framework.js','text/javascript'],
  ['shared-shell/wasm-game-bootstrap.js','text/javascript'],
  ['shared-shell/wasm-game-framework.css','text/css']
]);
const probes=new Map([
  ['private/collision.wasm','physics/collision.wasm'],['private/collision.mjs','physics/collision.mjs'],
  ['private/script-check.wasm','script-check.wasm'],['private/script-check.mjs','script-check.mjs']
].map(([name,part])=>[name,join(root,'.work',part)]));
const player=['movie-check.wasm','movie-check.mjs'].map(name=>['private/'+name,join(root,'.work',name)]);
const workers=['movie-worker.wasm','movie-worker.mjs'].map(name=>['private/'+name,join(root,'.work',name)]);
const modules=new Map([...probes,...player,...workers]);
function transitions() {
  for(const mount of ['update','portal2_dlc2','portal2_dlc1','portal2']){
    const file=join(steamApps,'common/Portal 2',mount,'scripts/vscripts/transitions/sp_transition_list.nut');
    const info=lstatSync(file,{throwIfNoEntry:false});
    if (info?.isFile() && info.size>0 && info.size<=1024*1024) return file;
  }
}

// Candidate builds can be tested without replacing the running preview.
const snapshot=process.env.PORTAL2_SNAPSHOT;
if(snapshot && (!/^solo-[0-9]{13}$/.test(snapshot) || process.env.PORTAL2_CANDIDATE==='1'))
  throw Error('Choose one pinned solo runtime or a candidate build');
export const runtimeDirectory=join(root,'.work/compile',snapshot || (process.env.PORTAL2_CANDIDATE==='1'?'candidate':'factories'));

export function preview(rooms = new Rooms(),{factories=false,room=false,campaign=false}={}) {
  const factoryFiles=new Map();
  if(factories || campaign) {
    for(const name of ['factories.mjs','factory-run.mjs','runtime-modules.mjs','mount-files.mjs',
        'factory-worker.mjs','game-audio.mjs','game-controls.mjs','game-saves.mjs','factories.wasm',...names.map(n=>n+'.wasm')]) {
      factoryFiles.set('private/factories/'+name,join(runtimeDirectory,name));
    }
  }
  const archiveIndex=join(runtimeDirectory,'archives-sample.json');
  const hasCampaign=()=>campaign && existsSync(archiveIndex) && [...factoryFiles.values()].every(file=>existsSync(file));
  if(campaign) factoryFiles.set('private/campaign.mjs',join(snapshot?runtimeDirectory:siteRoot,'campaign.mjs'));
  const roomFiles=new Map();
  const compiled=runtimeDirectory;
  const roomIndex=join(compiled,'room-index.json');
  if(room) {
    const recorded=existsSync(roomIndex)?JSON.parse(readFileSync(roomIndex,'utf8')).names:names;
    const runtime=recorded===undefined?names.filter(n=>n!=='matchmaking'):recorded;
    if(!Array.isArray(runtime) || !runtime.length || runtime.some(n=>!names.includes(n)) ||
       new Set(runtime).size!==runtime.length) throw Error('Invalid room module list');
    for(const name of ['factories.mjs','factory-run.mjs','runtime-modules.mjs','mount-files.mjs',
        'room-worker.mjs','factories.wasm',...runtime.map(n=>n+'.wasm')])
      roomFiles.set('private/room/'+name,join(compiled,name));
  }
  const hasRoom=()=>room && existsSync(roomIndex) && [...roomFiles.values()].every(file=>existsSync(file));
  const media=new Map();
  function catalog(){
    const app=installation(steamApps);
    media.clear();
    if(app.status==='installed' && player.every(([,file])=>existsSync(file))){
      for(const [id,clip] of videoFiles(join(root,'.work/media'),app.build)) media.set(id,clip);
    }
    return [...media.values()].map(clip=>clip.meta);
  }
  return createServer(async (req, res) => {
    res.setHeader('Cross-Origin-Opener-Policy','same-origin');
    res.setHeader('Cross-Origin-Embedder-Policy','require-corp');
    const send=(code,type,body)=> {
      res.writeHead(code, {'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Cross-Origin-Resource-Policy':'same-origin','X-Frame-Options':'DENY'});
      res.end(body);
    };
    const json=(code,body)=>send(code,'application/json',JSON.stringify(body));
    const host='127.0.0.1:'+req.socket.localPort;
    if (req.headers.host !== host || (req.headers.origin && req.headers.origin !== 'http://'+host))
      return json(403,{error:'Local preview only.'});
    let url;
    try {url=new URL(req.url,'http://'+host);} catch {return json(400,{});}
    if (url.origin!=='http://'+host) return json(403,{});
    if (!url.pathname.startsWith(basePath)) return json(404,{});
    const path=url.pathname.slice(basePath.length);
    try {
      if (req.method==='POST' && path.startsWith('rooms/')) {
        if (req.headers.origin !== 'http://'+host || req.headers['x-lab-client']!=='portal2') return json(403,{});
        const action=path.slice(6);
        if (!['host','join','leave','renew'].includes(action)) return json(404,{});
        const result=rooms.act(action,{id:req.headers['x-room'],token:req.headers['x-member']});
        const {status,...body}=result;
        return json(status,body);
      }
      if (!['GET','HEAD'].includes(req.method)) return json(405,{});
      if (path.startsWith('private/')) {
        if (req.headers['sec-fetch-site']!=='same-origin') return json(403,{});
        if (roomFiles.has(path) && hasRoom())
          return send(200,path.endsWith('.wasm')?'application/wasm':'text/javascript',readFileSync(roomFiles.get(path)));
        if (factoryFiles.has(path)) return send(200,path.endsWith('.wasm')?'application/wasm':'text/javascript',
          readFileSync(factoryFiles.get(path)));
        if (modules.has(path)) return send(200,path.endsWith('.wasm')?'application/wasm':'text/javascript',
          readFileSync(modules.get(path)));
        if (path.startsWith('private/media/')) {
          const clip=media.get(path.slice('private/media/'.length));
          if(!clip || installation(steamApps).status!=='installed') return json(404,{});
          return streamMovie(req,res,clip);
        }
        if (req.headers['x-lab-client']!=='portal2' || installation(steamApps).status!=='installed')
          return json(403,{});
        if (path==='private/campaign-inputs' && hasCampaign()) {
          const {paths}=JSON.parse(readFileSync(archiveIndex,'utf8'));
          const list=join(runtimeDirectory,'all-maps.json');
          const campaign=existsSync(list);
          const maps=campaign ? JSON.parse(readFileSync(list,'utf8')).maps.map(level=>level.name)
            : ['sp_a1_intro1.bsp','sp_a1_intro2.bsp'];
          if(campaign && (maps.length!==63 || maps[0]!=='sp_a1_intro1.bsp' || maps[1]!=='sp_a1_intro2.bsp'))
            throw Error('Unexpected campaign manifest');
          return json(200,{...campaignInputs(join(steamApps,'common/Portal 2'),paths,maps,{campaign}),mapCount:maps.length});
        }
        if (path==='private/room-data' && hasRoom())
          return send(200,'application/octet-stream',roomBytes(join(steamApps,'common/Portal 2'),roomIndex));
        if (path==='private/video-data') return json(200,catalog());
        if (path==='private/transitions')
          return send(200,'application/octet-stream',readFileSync(transitions()));
        if (path==='private/surface') return send(200,'application/octet-stream',
          readMap(steamApps,'sp_a1_intro1.bsp',lump=>worldSolids(lump(29))[0]));
        return json(404,{});
      }
      if (files.has(path)) {
        const file=path.startsWith('shared-shell/') ? join(shellRoot,path.slice(13)) : join(siteRoot,path);
        return send(200,files.get(path),readFileSync(file));
      }
      switch(path) {
        case '': return send(200,'text/html; charset=utf-8',publicDocument(readFileSync(join(shellRoot,'index.html'),'utf8'),basePath));
        case 'wasm-game-config.js': return send(200,'text/javascript','globalThis.WASM_GAME_BASE_PATH="/portal2/";globalThis.WASM_GAME_VARIANT="portal2";');
        case 'app.webmanifest': return json(200,createPwaManifest({selected:cfg,url,basePath}));
        case 'service-worker.js': return send(200,'text/javascript',await createSiteServiceWorkerSource({
          version:require(join(fw,'package.json')).version,basePath,siteRoot,shellRoot,variant:cfg.id
        }));
        case 'auth/status': return json(200,{required:false,authenticated:true});
        case 'game-data/status': return json(200,{configured:false,ready:true,files:[]});
        case 'rooms': return json(200,rooms.list());
        case 'solo': {
          const result=soloReport();
          const ready=result.checked && [...probes.values()].every(file=>existsSync(file)) && !!transitions();
          return json(200,{checked:result.checked,status:result.steam.status,maps:Object.keys(result.maps||{}).length,probes:ready,room:ready && hasRoom(),campaign:ready && hasCampaign()});
        }
        case 'world': {
          if (req.headers['x-lab-client']!=='portal2') return json(403,{});
          const map=url.searchParams.get('map')||'sp_a1_intro1';
          if (!/^sp_[a-z0-9_]+$/.test(map)) return json(400,{});
          const {camera,positions}=openingWorld(steamApps,map+'.bsp');
          const data=new Float32Array(5+positions.length);
          data.set(camera);data.set(positions,5);
          return send(200,'application/octet-stream',Buffer.from(data.buffer));
        }
        default: return json(404,{});
      }
    } catch(error) {
      console.error(error.message);
      return json(503,{error:'Local input check failed. See the preview terminal.'});
    }
  });
}

if (fileURLToPath(import.meta.url)===resolve(process.argv[1])) {
  const server=preview(undefined,{room:true,campaign:process.env.PORTAL2_CAMPAIGN==='1'});
  server.listen(Number(process.env.PORT || 28272),'127.0.0.1',() => {
    console.log('Development preview at http://127.0.0.1:'+server.address().port+basePath);
  });
}
