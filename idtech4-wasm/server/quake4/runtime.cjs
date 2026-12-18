'use strict';
// Managed Quake 4 only. The public server and transport outlive each match.
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const {spawn} = require('node:child_process');
const {setTimeout: delay} = require('node:timers/promises');
const {queryStatus} = require('./status.cjs');
const rotation = Object.freeze(['mp/q4dm1', 'mp/q4dm2']);
const sdk = Object.freeze({
  'pak0.pk4': '6103f5872c321dfce945dbdd773b53b52834838cc9553425f4e754aa6cb27995',
  'pak1.pk4': '4e5c9a55bad2dbebd6da94f897b1a86c9478b83d18db36472f2f82e4b76ce906',
  'mod.json': '0a2abb4d6c5cc59bf5d2cebb53c2824924b3cd6689bb1cc2b0b98c298ab894e2'
});
const expectedPolicy = '301fdbc2f086a306cc4369ea9a3ccd087bcdc6240fa0634d9e1770dcf937981d';
const digest = body => crypto.createHash('sha256').update(body).digest('hex');

function provision(options) {
  const {createProvisioningStore} = require(path.join(options.frameworkRoot,'server/provisioning.js'));
  const manifest = JSON.parse(fs.readFileSync(path.join(options.siteRoot,'wasm-game-data.json'),'utf8')).variants?.['quake4-mp'];
  if (!manifest || digest(JSON.stringify(manifest)) !== expectedPolicy)
    throw new Error('Unrecognized Quake 4 MP data policy.');
  return createProvisioningStore({manifest, dataRoot:options.dataRoot, validatorRoot:options.siteRoot});
}

function matchArgs(dir, port, map) {
  if (!rotation.includes(map) || !Number.isInteger(port) || port < 1 || port > 65535)
    throw new Error('Unsupported managed match.');
  const settings = {
    fs_basepath:dir, fs_cdpath:dir, fs_homepath:path.join(dir,'home'), fs_savepath:path.join(dir,'home'),
    fs_game:'baseoq4', fs_game_base:'q4base', com_nextGameModule:'game_mp',
    net_ip:'127.0.0.1', net_enableIPv6:'0', net_port:String(port), net_LANServer:'1',
    si_name:'Browser Quake 4', si_gameType:'DM', si_map:map, si_maxPlayers:'8',
    // Casual rules reject a nonzero ready threshold when warmup is disabled.
    // The SDK's default.cfg selects untimed, ten-point DM. Timed overtime
    // would invalidate that combination at the same rules commit.
    si_timeLimit:'0', si_fragLimit:'10', si_overtime:'0',
    g_matchProfile:'casual', si_minPlayers:'1', si_warmup:'0', si_useReady:'0', si_warmupReadyPercentage:'0',
    bot_enable:'1', bot_characters:'1', bot_minPlayers:'2'
  };
  return [...Object.entries(settings).flatMap(([key,value])=>['+set',key,value]), '+spawnServer', map];
}

async function approvedLink(source, target, expected) {
  const stat = await fsp.lstat(source);
  if (!stat.isFile()) throw new Error('Expected a regular installation file.');
  if (expected) {
    const hash = crypto.createHash('sha256');
    for await (const chunk of fs.createReadStream(source)) hash.update(chunk);
    if (hash.digest('hex') !== expected) throw new Error('Quake 4 SDK content differs.');
  }
  await fsp.symlink(source,target);
}

// Only policies with validated files are linked. Config, arbitrary archives,
// platform binaries in owner data and credentials never enter the match.
async function prepare(options, store, signal) {
  const install = await store.status();
  signal.throwIfAborted();
  if (!install.ready) throw Object.assign(new Error('Required Quake 4 content is missing.'),{statusCode:409});
  const workdir = await fsp.mkdtemp(path.join(os.tmpdir(),'q4-managed-'));
  try {
    for (const dir of ['home','q4base','baseoq4']) await fsp.mkdir(path.join(workdir,dir),{mode:0o700});
    for (const file of install.files) {
      if (!file.valid) continue;
      const policy=store.policyFor(file.key);
      if (!policy || policy.path!==file.path || !/^q4base\/[a-z0-9_]+\.pk4$/.test(file.path))
        throw new Error('Unexpected Quake 4 pack.');
      await approvedLink(store.filePath(policy),path.join(workdir,file.path));
    }
    for (const [file,hash] of Object.entries(sdk)) {
      signal.throwIfAborted();
      await approvedLink(path.join(options.siteRoot,'baseoq4',file),path.join(workdir,'baseoq4',file),hash);
    }
    // FindDLL resolves baseoq4 relative to /proc/<pid>/exe. The packaged
    // loader and executable share that root. No code enters the data mount.
    for (const file of ['openQ4-ded_x64','baseoq4/game-mp_x64.so']) {
      const item=await fsp.lstat(path.join(options.nativeRoot,file));
      if (!item.isFile()) throw new Error('Missing native module.');
    }
    signal.throwIfAborted();
    return workdir;
  } catch (error) {
    await fsp.rm(workdir,{recursive:true,force:true});
    throw error;
  }
}

async function terminate(handle, graceMs = 3000) {
  if (handle.ended) return;
  const exited = ms => new Promise(resolve=>{
    const timer = setTimeout(()=>resolve(false),ms);
    handle.closed.then(()=>{clearTimeout(timer); resolve(true);});
  });
  handle.proc.kill('SIGTERM');
  if (await exited(graceMs)) return;
  handle.proc.kill('SIGKILL');
  if (!await exited(graceMs)) throw new Error('Quake 4 dedicated process did not exit.');
}

function createManagedRuntime(options, testing = {}) {
  const {IdleServiceSupervisor,environmentOptions} = require(path.join(options.frameworkRoot,'server/lifecycle.js'));
  const env = options.environment || process.env;
  const store = testing.store || provision(options);
  const poll = testing.queryStatus || queryStatus;
  const wait = testing.delay || delay;
  const timeout = Number(env.Q4_START_TIMEOUT_MS || 60000);
  if (!Number.isSafeInteger(timeout) || timeout < 1000 || timeout > 180000) throw new Error('Invalid startup deadline.');
  const maps = env.Q4_MANAGED_MAP ? [env.Q4_MANAGED_MAP] : rotation;
  for (const map of maps) matchArgs('/tmp',options.port,map);
  const clean = testing.cleanup || (dir => fsp.rm(dir,{recursive:true,force:true}));
  let active = null;
  let closing = false;
  let peers = 0;

  async function start({map},signal) {
    const dir = await (testing.prepare || prepare)(options,store,signal);
    try {
      signal.throwIfAborted();
      const engine=path.join(options.nativeRoot,'openQ4-ded_x64');
      const loader=path.join(options.nativeRoot,'ld-linux-x86-64.so.2');
      const args=matchArgs(dir,options.port,map);
      const bundled=fs.existsSync(loader);
      if (bundled) args.unshift('--inhibit-cache','--library-path',path.join(options.nativeRoot,'lib'),engine);
      const proc = (testing.spawn || spawn)(bundled?loader:engine,args, {cwd:dir,stdio:'ignore',
          env:{HOME:path.join(dir,'home'),LANG:'C',PATH:'/usr/bin:/bin'}});
      const h = {dir,map,proc,ended:false,stopping:false,roster:null,failures:0,timer:null};
      active = h;
      h.closed = new Promise(resolve=>{
        const ended = () => {
          if (h.ended) return;
          h.ended=true;
          resolve();
          // Keep the opaque handle until the work directory is cleaned up.
          if (active===h && !h.stopping && lifecycle.status().state==='running')
            void lifecycle.sleep('dedicated process exited').catch(()=>{});
        };
        proc.once('exit',ended);
        proc.once('error',()=>{if (proc.pid==null) ended();});
        if (proc.exitCode!=null || proc.signalCode!=null) ended();
      });
      return h;
    } catch (error) {
      await clean(dir);
      throw error;
    }
  }

  async function stop(h) {
    h.stopping=true;
    clearTimeout(h.timer);
    options.onDisconnect?.();
    await terminate(h,testing.graceMs);
    await clean(h.dir);
    if (active===h) active=null;
  }

  const current = h => active===h && !h.ended && !h.stopping;
  async function refresh(h) {
    const roster=await poll({port:options.port,timeoutMs:700});
    if (!current(h)) return false;
    if (roster.protocol!=='2.41' || roster.map!==h.map || roster.gameType!=='DM' ||
        roster.capacity!==8 || !Number.isSafeInteger(roster.humans) || !Number.isSafeInteger(roster.bots) ||
        Math.min(roster.humans,roster.bots)<0 || roster.humans+roster.bots>roster.capacity)
      throw new Error('Managed server settings differ.');
    h.roster=roster;
    lifecycle.observeHumans(roster.humans);
    h.failures=0;
    return true;
  }

  function schedule(h) {
    if (!current(h)) return;
    h.timer=setTimeout(async ()=>{
      if (!current(h)) return;
      try { await refresh(h); }
      catch {
        if (current(h) && ++h.failures>=3) {
          await lifecycle.sleep('native readiness lost').catch(()=>{});
          return;
        }
      }
      schedule(h);
    },testing.pollMs || 1500);
    h.timer.unref?.();
  }

  async function ready(h,signal) {
    const deadline = Date.now()+timeout;
    while (current(h) && Date.now()<deadline) {
      signal.throwIfAborted();
      let accepted=false;
      try { accepted=await refresh(h); } catch {}
      signal.throwIfAborted();
      if (accepted && current(h)) {
        schedule(h);
        return;
      }
      if (current(h)) await wait(200,undefined,{signal});
    }
    throw new Error('Quake 4 did not become ready.');
  }

  const lifecycle=new IdleServiceSupervisor({...environmentOptions(env), maps, start, stop,
    waitUntilReady:ready, random:testing.random, onStatus:options.onStatus});
  return Object.freeze({
    wake() {
      if (closing) return Promise.reject(new Error('Quake 4 is shutting down.'));
      return lifecycle.wake();
    },
    sleep:reason=>lifecycle.sleep(reason),
    observePeers(n){peers=n;},
    status(){
      const status=lifecycle.status();
      const roster=status.state==='running' && active?.roster;
      return {...status,connect:roster?'127.0.0.1:28004':null, protocol:roster?roster.protocol:null,
        gameType:roster?'DM':null,capacity:8,browserPeers:peers,bots:roster?roster.bots:0,
        match:roster?.match || null,
        botTarget:roster?Math.max(0,2-status.humans):0};
    },
    shutdown(){closing=true;return lifecycle.sleep('shutdown');}
  });
}
module.exports={createManagedRuntime,provision,prepare,matchArgs,terminate,rotation,sdk};
