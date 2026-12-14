// Extend the active desktop without regenerating previous packages or their revisions.
'use strict';
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const [release, previous, desktop] = process.argv.slice(2).map(p => path.resolve(p));
const {gamePath, gameOptions, gameReady} = require(path.join(desktop, 'src/utils/steam-library.js'));
const steam = path.join(release, 'steam');
const get = file => JSON.parse(fs.readFileSync(file));
const sha = data => crypto.createHash('sha256').update(JSON.stringify(data)).digest('hex');
const lib = get(path.join(previous, 'library.json'));
const deployed = get(path.join(previous, 'deployment.json'));
const inventory = get(path.join(previous, 'game-packages.json'));
const worker = fs.readFileSync(path.join(previous, 'game-worker.js'), 'utf8');
const marker = /^const RELEASE = (\{.*\})\[PATH\];$/m;
const original = JSON.parse(worker.match(marker)[1]);
const registry = {...original};
const newGames = get(path.join(release, 'inventory.json'));
const occupied = new Set(lib.games.map(g => g.id));
assert.equal(newGames.length, 5);
for (const {id, key, files, imageId} of newGames) {
    const doc = get(path.join(release, 'games', id, 'wasm-game.json'));
    const scope = gamePath(id);
    assert(!occupied.has(id) && !registry[scope] && doc.id === id);
    occupied.add(id);
    assert(files.length < 2000 && new Set(files.map(row => row[0])).size === files.length);
    for (const [name, size, digest] of files) {
        assert(/^(?:[\w-]+\/)*[\w-][\w.-]*\.[\w-]+$/.test(name), name);
        assert(!/^(?:auth|api|game-data|owner|private|server|ws)\/|^service-worker\.js$/.test(name));
        assert(size > 0 && /^[0-9a-f]{64}$/.test(digest));
    }
    const hashes = new Map(files.map(([n,,hash]) => [n, hash]));
    for (const file of ['wasm-game.json','wasm-game-data.json','game-adapter.js','game.ico']) assert(hashes.has(file));
    const manifestSha256 = hashes.get('wasm-game.json');
    const family = {'mt':'monster-truck-madness-wasm','mx':'motocross-madness-wasm','mr':'moto-racer-wasm'}[key.slice(0,2)];
    const game = {id, family, path:scope, variant:id, title:doc.title, description:doc.description, engine:doc.engine,
        icon:scope+'game.ico', runtimeStatus:'engine', runtimeNote:doc.description, launchable:true, status:'Preview',
        options:gameOptions(doc), provenance:{service:id, imageId, manifestSha256}};
    const item = {id, path:scope, variant:id, imageId, manifestSha256, source:false, files, singlePolicy:true};
    item.revision = sha(item);
    lib.games.push(game);
    inventory.packages.push(item);
    deployed.ready.push({id, imageId, manifestSha256, launchOptions:1});
    registry[scope] = {revision:item.revision, variant:id, source:false, legacy:false, singlePolicy:true, assets:files.map(f=>f[0])};
    assert(gameReady(game, deployed));
}
assert.equal(inventory.packages.length, Object.keys(registry).length);
assert.equal(deployed.ready.length, lib.games.filter(game=>gameReady(game, deployed)).length);
deployed.release = path.basename(release);
deployed.browserGameplayVerified = false;
fs.mkdirSync(steam, {recursive:true});
for (const [file, data] of Object.entries({'library.json':lib, 'deployment.json':deployed, 'game-packages.json':inventory}))
    fs.writeFileSync(path.join(steam,file), JSON.stringify(data) + '\n');
fs.writeFileSync(path.join(steam,'game-worker.js'), worker.replace(marker, () => 'const RELEASE = '+JSON.stringify(registry)+'[PATH];'));
console.log('Ready in Steam', deployed.ready.length);
