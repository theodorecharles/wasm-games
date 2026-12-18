// Native REZ parsing is synchronous. Warm only a bounded set before main,
// never a complete >1 GiB archive. The save database remains independent.
const chunkSize = 1024 * 1024;
async function warmCache({ctx, host, files, status, asset}, cache) {
  if (!ctx.framework?.createDataCache || !host.indexedDB || !host.crypto?.subtle) return;
  const response = await host.fetch(asset('wasm-game-data.json'), {cache:'no-store', credentials:'same-origin'});
  if (!response.ok) return;
  const policy = await response.json();
  if (status.version !== policy.version || status.namespace !== policy.namespace) return;
  const hashes = files.map(file => {
    const rule = policy.files.find(entry => entry.key === file.key);
    if (rule?.size !== file.sizes[0] || !/^[0-9a-f]{64}$/.test(rule.sha256))
      throw new Error('Invalid archive policy for '+file.key);
    return rule.sha256;
  });
  const store = ctx.framework.createDataCache({namespace:status.namespace+'-ranges',
    version:['v1',status.version,ctx.variant,...hashes].join(':')});
  const digest = async bytes => Array.from(new Uint8Array(await host.crypto.subtle.digest('SHA-256',bytes)),
    n => n.toString(16).padStart(2,'0')).join('');
  const slots = new Map();
  for (const file of files) {
    const starts = new Set();
    const free = [];
    slots.set(file.key,{starts,free});
    const entries = await Promise.all(Array.from({length:4}, async (_,i) => {
      const key = file.key+'-'+i;
      const row = await store.get(key);
      if (row) {
        const {start,hash} = row.metadata;
        const size = file.sizes[0];
        if (Number.isSafeInteger(start) && start >= 0 && start < size && start % chunkSize === 0 &&
            row.file.size === Math.min(size-start,chunkSize)) {
          const bytes = new Uint8Array(await row.file.arrayBuffer());
          if (await digest(bytes) === hash) return {key,start,bytes};
        }
        await store.remove(key);
      }
      return {key};
    }));
    for (const {key,start,bytes} of entries) {
      if (!bytes || starts.has(start)) { free.push(key); continue; }
      starts.add(start);
      cache.set(file.key+':'+start,bytes);
    }
  }
  let disabled = false;
  return (file,start,bytes) => {
    const {starts,free} = slots.get(file.key);
    if (disabled || !free.length || starts.has(start)) return;
    starts.add(start);
    const key = free.shift();
    digest(bytes).then(hash => store.put(key,bytes,{start,hash})).catch(error => {
      if (!disabled) ctx.log('Archive caching unavailable: '+error.message);
      disabled = true;
    });
  };
}

export async function mountArchives(options) {
  const {module,ctx,files,archiveNames,asset,host,limit} = options;
  const variant = ctx.variant;
  const fs = module.FS;
  const cache = new Map();
  let persist;
  try { persist = await warmCache(options,cache); }
  catch (error) { ctx.log('Archive caching unavailable: '+error.message); cache.clear(); }
  function readChunk(file, start, size) {
    const key = file.key + ':' + start;
    if (cache.has(key)) {
      const bytes = cache.get(key);
      cache.delete(key);
      cache.set(key, bytes);
      return bytes;
    }
    const end = Math.min(start + chunkSize, size) - 1;
    const url = new URL(asset('game-data/files/' + encodeURIComponent(file.key)), host.location.href);
    if (variant) url.searchParams.set('variant', variant);
    // Synchronous XHR on the main thread cannot use an ArrayBuffer response.
    // A leading BOM overrides x-user-defined, even for a binary archive range.
    // Retry only short text behind verified headers. An overlapping byte can
    // itself complete another BOM. Never cache an unconfirmed reconstruction.
    const fail = () => new Error('Incomplete range for '+file.name+' at byte '+start);
    const count = end - start + 1;
    let bytes;
    for (let prefix = 0; prefix <= Math.min(start, 4); prefix++) {
      const first = start - prefix;
      const xhr = new host.XMLHttpRequest();
      xhr.open('GET', url, false);
      xhr.setRequestHeader('Range', 'bytes=' + first + '-' + end);
      xhr.overrideMimeType('text/plain; charset=x-user-defined');
      xhr.send();
      if (xhr.status !== 206 ||
          xhr.getResponseHeader('Content-Range') !== 'bytes '+first+'-'+end+'/'+size) throw fail();
      const text = xhr.responseText;
      if (typeof text !== 'string' || text.length > count + prefix) throw fail();
      if (text.length < count + prefix) continue;
      for (let at = 1; at <= prefix; at++) {
        const firstByte = text.charCodeAt(at) & 255, next = text.charCodeAt(at+1) & 255;
        if (!((firstByte === 0xfe && next === 0xff) || (firstByte === 0xff && next === 0xfe) ||
              (firstByte === 0xef && next === 0xbb && (text.charCodeAt(at+2) & 255) === 0xbf))) throw fail();
      }
      bytes = new Uint8Array(count);
      for (let i=0; i<count; i++) bytes[i] = text.charCodeAt(i+prefix) & 255;
      break;
    }
    if (!bytes) throw fail();
    cache.set(key, bytes);
    if (cache.size > limit) cache.delete(cache.keys().next().value);
    persist?.(file,start,bytes);
    return bytes;
  }
  fs.mkdirTree('/game');
  for (const file of files) {
    const name = archiveNames[file.key];
    const size = file.sizes?.[0];
    if (!name || !file.valid || !Number.isSafeInteger(size) || size <= 0 || file.sizes.length !== 1)
      throw new Error('Invalid retail archive '+file.name);
    fs.createDataFile('/game',name,new Uint8Array(),true,false);
    const node = fs.lookupPath('/game/'+name).node;
    node.usedBytes = size;
    node.stream_ops = {...node.stream_ops, read(stream, buffer, offset, length, position) {
      const count = Math.max(0,Math.min(length,size-position));
      const heapOffset = buffer.buffer === module.HEAPU8.buffer ? buffer.byteOffset+offset : null;
      for (let copied=0; copied<count;) {
        const at = position+copied;
        const start = Math.floor(at/chunkSize)*chunkSize;
        let bytes;
        try { bytes = readChunk(file,start,size); }
        catch (error) { options.onReadError?.(error); throw error; }
        const take = Math.min(count-copied,bytes.length-(at-start));
        const target = heapOffset === null ? buffer : module.HEAPU8;
        target.set(bytes.subarray(at-start,at-start+take),(heapOffset === null ? offset : heapOffset)+copied);
        copied += take;
      }
      return count;
    }};
  }
}

export function saveNotice(ctx) {
  let alert;
  function clear() { alert?.remove(); alert = null; }
  function error(reason,retry) {
    const message = 'Save failed. '+String(reason?.message || reason).slice(0,200);
    ctx.log(message);
    ctx.setStatus?.(message,true);
    const runtime = ctx.elements.runtime;
    if (!runtime?.ownerDocument) return;
    clear();
    alert = runtime.ownerDocument.createElement('div');
    alert.setAttribute('role','alert');
    alert.style.cssText = 'position:absolute;top:1rem;left:1rem;right:1rem;z-index:1000;background:#401412;color:white;padding:.75rem;pointer-events:auto;';
    alert.textContent = message+' ';
    const button = runtime.ownerDocument.createElement('button');
    button.type = 'button';
    button.textContent = 'Retry save';
    button.addEventListener('click', async () => {
      button.disabled = true;
      try { await retry(); }
      catch (cause) { error(cause,retry); }
    });
    alert.appendChild(button);
    runtime.appendChild(alert);
  }
  return {clear,error};
}

// Preserve the original IDBFS database names so older saves remain visible.
// FS.syncfs() visits every mount. Scope each manager to one mount instead.
export async function attachLegacySaves(ctx,engine) {
  const fs = engine.FS;
  const notice = saveNotice(ctx);
  const mounts = new Map();
  const errors = new Set();
  const retry = () => Promise.all([...errors].map(root => mounts.get(root).save()));
  for (const root of ['/game/Save','/game/Profiles','/game/Preferences']) {
    const local = Object.create(fs);
    local.syncfs = (populate,done) => engine.IDBFS.syncfs(fs.lookupPath(root).node.mount,populate,done);
    const mount = await ctx.persistence.attach(local,{
      root, intervalMs:0, requestDurability:mounts.size === 0,
      // Flush a campaign save at the end of this turn. Coalesce related
      // file closes and renames, but do not wait for the settings debounce.
      ...(root === '/game/Save' ? {debounceMs:0} : {}),
      onError(error) {
        if (!mounts.has(root)) return; // Hydration failures abort startup.
        errors.add(root);
        notice.error(error,retry);
      },
      onStatus(status) {
        if (!status.lastError && errors.delete(root) && !errors.size) notice.clear();
      }
    });
    mounts.set(root,mount);
  }
  function changed(path) {
    if (!path) return;
    if (!path.startsWith('/')) path = fs.cwd()+'/'+path;
    path = new URL(path,'file:///').pathname;
    if (path === '/game/display.cfg') path = '/game/Preferences/display.cfg';
    for (const [root,mount] of mounts)
      if (path.startsWith(root+'/')) mount.markDirty();
  }
  for (const name of ['close','rename','unlink','mkdir','rmdir']) {
    const original = fs[name];
    if (!original) continue;
    fs[name] = function(...args) {
      const first = args[0];
      const path = name !== 'close' ? first : first?.flags & 3 ? first.path : null;
      const result = original.apply(this,args);
      changed(path);
      if (name === 'rename') changed(args[1]);
      return result;
    };
  }
  if (!fs.analyzePath('/game/Preferences/display.cfg').exists) fs.writeFile('/game/Preferences/display.cfg','');
  fs.symlink('/game/Preferences/display.cfg','/game/display.cfg');
}
