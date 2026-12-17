#!/usr/bin/env node
// Compose the owner's episode or Lost Coast packs with the verified legacy HL2 dependency.
// Keep original installations and accepted runtime data untouched.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { openVpk } from './vpk-reader.mjs';
import { assertAllowedRel } from './source-data-policy.mjs';
import { CAMPAIGNS, campaignRecipe, dependencies } from './hl2-campaigns.js';

export { EPISODES, CAMPAIGNS } from './hl2-campaigns.js';
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const excluded = new Set(['bin', 'custom', 'download', 'downloads', 'save', 'screenshots', 'workshop']);
function allowed(rel) {
  if (rel.split('/').some(part => part.startsWith('.') || excluded.has(part.toLowerCase()))) return false;
  if (/\.(vpk|log|mdmp|dmp|dem|sav)$/i.test(rel)) return false;
  if (/\/(?:config|video|videodefaults)\.txt$/i.test(rel) || /\/cfg\/(?:config|autoexec|userconfig)\.cfg$/i.test(rel)) return false;
  try { assertAllowedRel(rel); return true; } catch { return false; }
}

export function prepareEpisodes({ game, steamRoot, hl2Root, destination }) {
  if (!Object.hasOwn(CAMPAIGNS, game)) throw new Error('Game must be episodic, ep2 or lostcoast');
  [steamRoot, hl2Root, destination] = [steamRoot, hl2Root, destination].map(value => path.resolve(value));
  for (const root of [steamRoot, hl2Root]) {
    if (fs.lstatSync(root).isSymbolicLink()) throw new Error('Owner root must not be a symlink');
    if (destination === root || destination.startsWith(root + path.sep)) throw new Error('Destination must be separate from owner inputs');
  }
  if (fs.existsSync(destination)) throw new Error('Destination already exists');
  const hl2ReceiptBytes = fs.readFileSync(path.join(hl2Root, '.source-wasm-owner.json'));
  const hl2 = JSON.parse(hl2ReceiptBytes);
  if (hl2.recipe !== 'steam-legacy-loose-v1' || hl2.appId !== 220 || hl2.buildId !== '12694556'
      || hl2.beta !== 'steam_legacy' || hl2.crcVerified !== true) throw new Error('Expected verified HL2 steam_legacy data');
  for (const [name, combos] of [['lightmappedgeneric_ps20b.vcs', 96], ['vertexlit_and_unlit_generic_ps20b.vcs', 6]]) {
    const bytes = fs.readFileSync(path.join(hl2Root, 'hl2/shaders/fxc', name));
    if (bytes.length < 28 || bytes.readUInt32LE(0) !== 6 || bytes.readUInt32LE(8) !== combos) throw new Error(`Incompatible shader combo ABI: ${name}`);
  }
  const inputs = dependencies(game).map(directory => {
    const config = CAMPAIGNS[directory];
    const contentAppId = config.contentAppId ?? config.appId;
    const manifest = fs.readFileSync(path.join(steamRoot, '..', '..', `appmanifest_${contentAppId}.acf`), 'utf8');
    if (!new RegExp(`"appid"\\s+"${contentAppId}"`).test(manifest)
        || !new RegExp(`"buildid"\\s+"${config.buildId}"`).test(manifest)) throw new Error(`Expected ${directory} build ${config.buildId}`);
    return { directory, ...config, appManifestSha256: sha(manifest) };
  });
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const staging = fs.mkdtempSync(path.join(path.dirname(destination), '.episodes-'));
  let published = false;
  const packs = [];
  const compatibility = [];
  function target(rel) { const file = path.join(staging, rel); fs.mkdirSync(path.dirname(file), { recursive: true }); return file; }
  function copyTree(root, rel) {
    if (!allowed(rel)) return;
    // Lost Coast ships its own background, campaign and benchmark maps.
    // Don't let GameUI discover HL2 chapters through the shared search path.
    if (game === 'lostcoast' && (rel === 'hl2/maps' || /^hl2\/cfg\/chapter.*\.cfg$/i.test(rel))) return;
    const file = path.join(root, rel), stat = fs.lstatSync(file);
    if (stat.isSymbolicLink()) throw new Error(`Symlink in owner input: ${rel}`);
    if (stat.isDirectory()) for (const name of fs.readdirSync(file).sort()) copyTree(root, `${rel}/${name}`);
    else if (stat.isFile()) fs.copyFileSync(file, target(rel), fs.constants.COPYFILE_FICLONE);
  }
  try {
    copyTree(hl2Root, 'hl2'); copyTree(hl2Root, 'platform');
    for (const input of inputs) {
      copyTree(steamRoot, input.directory);
      // Voice packs, when present, have higher priority than the main pack.
      for (const prefix of [input.pack, input.pack.replace(/_pak$/, '_sound_vo_english')]) {
        const rel = `${input.directory}/${prefix}_dir.vpk`, file = path.join(steamRoot, rel);
        if (!fs.existsSync(file) && prefix !== input.pack) continue;
        const archive = openVpk(file);
        let bytes = 0;
        try {
          for (const entry of archive.entries) {
            const data = archive.read(entry); // CRC verification includes excluded files.
            const output = `${input.directory}/${entry.path}`;
            if (entry.path.startsWith('shaders/')) throw new Error(`Unexpected campaign shader override: ${output}`);
            if (allowed(output)) fs.writeFileSync(target(output), data);
            bytes += data.length;
          }
          packs.push({ path: rel, entries: archive.entries.length, bytes, indexSha256: sha(fs.readFileSync(file)) });
          console.log(`${rel}: ${archive.entries.length} entries CRC verified`);
        } finally { archive.close(); }
      }
      // These episode depots use the shared HL2 steam.inf.
      for (const name of ['gameinfo.txt', 'cfg/chapter1.cfg']) {
        if (!fs.existsSync(path.join(staging, input.directory, name))) throw new Error(`Missing ${input.directory}/${name}`);
      }
      const map = fs.readFileSync(path.join(staging, input.directory, 'maps', `${input.startMap}.bsp`));
      if (map.length < 8 || map.toString('ascii', 0, 4) !== 'VBSP' || map.readUInt32LE(4) !== 20) throw new Error('Expected opening map BSP version 20');
    }
    // Newer episode menus name a dialog absent from the pinned GameUI. Keep
    // the visible action and route it through Source's existing confirmation.
    const menuRel = inputs[0].directory + '/resource/gamemenu.res';
    const menuFile = path.join(staging, menuRel);
    const menuBefore = fs.readFileSync(menuFile);
    let menu = menuBefore.toString('utf8');
    for (const [before, after] of [
      ['"#GameUI_GameMenu_ReturnToMainMenu"', '"RETURN TO MAIN MENU"'],
      ['"OpenMainMenuDialog"', '"Disconnect"']
    ]) {
      if (menu.split(before).length !== 2) throw new Error(`Unexpected episode menu anchor: ${before}`);
      menu = menu.replace(before, after);
    }
    fs.writeFileSync(menuFile, menu);
    compatibility.push({ path: menuRel, reason: 'return-to-menu-dialog', originalSha256: sha(menuBefore), sha256: sha(menu) });
    const receipt = { schema: 1, recipe: campaignRecipe(game), game, ...CAMPAIGNS[game], crcVerified: true,
      steamRoot, hl2Root, baseAppId: 220, baseBuildId: hl2.buildId, baseReceiptSha256: sha(hl2ReceiptBytes), inputs, packs, compatibility };
    fs.writeFileSync(path.join(staging, '.source-wasm-owner.json'), JSON.stringify(receipt, null, 2) + '\n');
    fs.renameSync(staging, destination); published = true;
    return { destination, game, recipe: receipt.recipe, inputs, packs };
  } finally { if (!published) fs.rmSync(staging, { recursive: true, force: true }); }
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [game, steamRoot, hl2Root, destination] = process.argv.slice(2);
  if (!destination) throw new Error('Usage: prepare-episodes-data.mjs episodic|ep2|lostcoast STEAM_ROOT VERIFIED_HL2_ROOT NEW_DESTINATION');
  console.log(JSON.stringify(prepareEpisodes({ game, steamRoot, hl2Root, destination }), null, 2));
}
