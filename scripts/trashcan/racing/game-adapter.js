// Choose personal files before starting an engine. Steam owns the worker for this path.
const { id, title, media, keys } = await (await fetch('./wasm-game.json')).json();
const pref = 'w96.source.' + id;
const picker = document.createElement('dialog');
picker.style.cssText = 'background:#c0c0c0;color:#111;border:3px outset #eee;padding:3px;width:min(420px,92vw);font:15px/1.5 system-ui;box-shadow:4px 4px 0 #0006;text-align:left';
picker.innerHTML = `
<style>
  #w96-media::backdrop{background:#008080}
  #w96-media button{background:#c0c0c0;color:#111;border:2px outset white;border-radius:0;padding:6px 12px;font:inherit;cursor:pointer}
  #w96-media button:active{border-style:inset}
  #w96-media button:disabled{opacity:.55}
</style>
<header style="background:#000080;color:white;display:flex;align-items:center;padding:4px 8px;gap:9px"><img src="./game.ico" width="24" height="24" alt=""><strong></strong></header>
<div style="padding:16px">
<div role="status" style="min-height:3em;white-space:normal"></div>
<progress style="display:block;width:100%;margin-top:12px" hidden></progress>
<div style="margin-top:15px;display:flex;flex-wrap:wrap;justify-content:end;gap:8px">
<button type="button" id="w96-local">Use local files</button>
<button type="button" id="w96-remote">Use Trashcan</button>
</div></div>`;
picker.id = 'w96-media';
picker.querySelector('strong').textContent = title;
const info = picker.querySelector('[role=status]');
const progress = picker.querySelector('progress');
const local = picker.querySelector('#w96-local');
const remote = picker.querySelector('#w96-remote');
document.body.append(picker);
picker.addEventListener('cancel', event => event.preventDefault());
const isMoto = id === 'moto-racer';
const first = id === 'motocross-madness' || id === 'monster-truck-madness';
const prompt = isMoto ? 'Use Trashcan over Tailscale, or choose a Moto Racer installation folder that includes your private motoracer.js and motoracer.wasm build.' :
    'Choose your own game files or load your library over Tailscale.' +
    (first ? ' This edition uses the original tracks in the sequel’s engine and needs both games.' : '');
function show(message, busy = false) {
    info.textContent = message;
    local.disabled = remote.disabled = busy;
    progress.style.display = busy ? 'block' : 'none';
    if (!picker.open) picker.showModal();
}
const indexURL = new URL('library.json', media);
async function importLibrary() {
    show('Looking for your private library on Trashcan…', true);
    const index = await fetch(indexURL, { cache:'no-store', credentials:'omit', signal:AbortSignal.timeout(12000) });
    if (!index.ok) throw Error('Trashcan could not open this library.');
    const inventory = await index.json();
    const wanted = keys.flatMap(k => inventory[k]);
    if (!wanted.length || !wanted.every(f => f && /^[a-z0-9.-]+$/.test(f.path) &&
        /^[a-f0-9]{64}$/.test(f.sha256) && Number.isSafeInteger(f.bytes) && f.bytes > 0)) {
        throw Error('Invalid library index.');
    }
    const total = wanted.reduce((bytes, f) => bytes + f.bytes, 0);
    const dir = await (await navigator.storage.getDirectory()).getDirectoryHandle('w96-personal-racing', {create:true});
    const result = new Map();
    let done = 0;
    progress.max = total;
    for (const entry of wanted) {
        const handle = await dir.getFileHandle(entry.sha256, {create:true});
        const update = () => {
            progress.value = done;
            info.textContent = 'Opening ' + title + ' · ' + Math.floor(done / 1048576) + ' of ' + Math.ceil(total / 1048576) + ' MiB';
        };
        update();
        let file = await handle.getFile();
        if (file.size !== entry.bytes) {
            const response = await fetch(new URL(entry.path, indexURL), {credentials:'omit', cache:'no-store'});
            if (!response.ok || Number(response.headers.get('content-length')) !== entry.bytes) {
                throw Error('Could not load ' + entry.name);
            }
            const sink = await handle.createWritable();
            let count = 0;
            try {
                for await (const block of response.body) {
                    await sink.write(block);
                    count += block.length;
                    done += block.length;
                    update();
                }
                if (count !== entry.bytes) throw Error('Incomplete file. Try again.');
                await sink.close();
            } catch (e) {
                await sink.abort().catch(() => {});
                throw e;
            }
            file = await handle.getFile();
        } else done += file.size;
        result.set(entry.name, new File([file], entry.name));
    }
    return result;
}
async function choose() {
    const previous = new URLSearchParams(location.search).has('choose') ? null : localStorage.getItem(pref);
    const input = document.createElement('input');
    input.type = 'file';
    input.webkitdirectory = true;
    return new Promise(resolve => {
        function accept(files, source) {
            localStorage.setItem(pref, source);
            picker.close();
            resolve(files);
        }
        local.onclick = () => isMoto ? input.click() : accept(null, 'local');
        input.onchange = () => {
            const data = new Map();
            for (const file of input.files) {
                const rel = file.webkitRelativePath.split('/').slice(1).join('/');
                data.set(rel.toLowerCase(), file);
            }
            if (!data.has('game.exe') || !data.has('data/menu.bkf')) return show('Select the folder containing game.exe and data/MENU.BKF.');
            if (!data.has('motoracer.js') || !data.has('motoracer.wasm')) return show('Add the matching motoracer.js and motoracer.wasm files next to game.exe, then select the folder again.');
            accept(data, 'local');
        };
        remote.onclick = async () => {
            try {
                const selected = await navigator.locks.request('w96.racing.media', importLibrary);
                accept(selected, 'trashcan');
            } catch (error) {
                console.warn('Could not open the personal library', error);
                show('Check your Tailscale connection and available disk space, then retry or choose local files.');
            }
        };
        if (previous === 'trashcan') remote.click();
        else if (previous === 'local' && !isMoto) accept(null, 'local');
        else show(prompt);
    });
}
export const files = await choose();

export async function installTrucks(assets) {
    if (!files) return;
    const {openMedia} = await import('./src/install/media/media-source.js');
    const {inspectSource} = await import('./src/install/inspect-source.js');
    const {installed, manifest} = await assets.call('installStatus');
    const originals = ['GAME.POD', 'TRUCK.POD', 'STARTUP.POD', 'UI.POD'];
    const needed = originals.filter(name => !manifest?.archives.some(a => a.source === 'manual' && a.name === name));
    if (installed && (!first || !needed.length)) return;
    show('Preparing the truck and track library…', true);
    progress.removeAttribute('value');
    try {
        if (!installed) {
            const disc = await openMedia(files.get('mt2.iso'), 'mt2.iso');
            const game = await inspectSource(disc);
            if (!game.ok || game.edition !== 'full') throw Error('The full Monster Truck Madness 2 disc is required.');
            const unpack = entries => (entries || []).map(({name, file}) => ({name, file}));
            await assets.call('install', {
                edition:game.edition, exeVersion:game.exeVersion, podIni:game.podIni, files:unpack(game.files),
                videos:unpack(game.videos), weatherArt:unpack(game.weatherArt), maskArt:unpack(game.maskArt),
            });
        }
        if (first && needed.length) {
            const disc = await openMedia(files.get('mt1.iso'), 'mt1.iso');
            const pods = await Promise.all(needed.map(async name => {
                const data = await disc.getFile('SYSTEM/' + name);
                if (!data) throw Error('Missing ' + name);
                return new File([data], name);
            }));
            const report = await assets.call('addPods', {files:pods});
            if (report.failed?.length) throw Error('Unable to mount ' + report.failed.length + ' PODs.');
        }
        picker.close();
    } catch (error) {
        localStorage.removeItem(pref);
        show('Could not prepare the track library. Reload to try again. ' + error.message);
        throw error;
    }
}
