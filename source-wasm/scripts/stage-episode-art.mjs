#!/usr/bin/env node
// Stage the original icon and Steam library background in a private runtime.
// No image assets are bundled in the checkout.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { CAMPAIGNS } from './hl2-campaigns.js';

export function iconFrame(icns) {
  if (icns.length < 8 || icns.toString('ascii', 0, 4) !== 'icns' || icns.readUInt32BE(4) !== icns.length)
    throw Error('Expected a complete game.icns');
  for (let offset = 8; offset + 8 <= icns.length;) {
    const size = icns.readUInt32BE(offset + 4);
    if (size < 8 || size > icns.length - offset) throw Error('Invalid ICNS chunk length');
    if (icns.toString('ascii', offset, offset + 4) === 'ic09') return icns.subarray(offset + 8, offset + size);
    offset += size;
  }
  throw Error('No 512px icon in game.icns');
}

function png(bytes, type) {
  // Use explicit formats for the JPEG 2000 icon and the library JPEG.
  return execFileSync('magick', [type + ':-', '-strip', 'png:-'], {input: bytes, maxBuffer: 16 * 1024 * 1024});
}

export function stageEpisodeArt(game, install, libraryCache, site) {
  const portal = game === 'portal';
  if (!portal && !Object.hasOwn(CAMPAIGNS, game)) throw Error('Expected episodic, ep2, lostcoast or portal');
  const root = fs.realpathSync(site);
  const repo = fileURLToPath(new URL('../../', import.meta.url));
  if ((root + path.sep).startsWith(repo)) throw Error('Choose a private runtime outside the checkout');
  const key = portal || game === 'lostcoast' ? game : 'episode';
  const icon = path.join(root, key + '-icon.png');
  const background = path.join(root, key + '-background.png');
  if (fs.existsSync(icon) || fs.existsSync(background)) throw Error('Game artwork already exists');
  const frame = iconFrame(fs.readFileSync(path.join(install, portal ? 'portal' : 'hl2', 'resource/game.icns')));
  const app = String(portal ? 400 : CAMPAIGNS[game].appId);
  const hero = fs.readFileSync(path.join(libraryCache, app, 'library_hero.jpg'));
  const original = png(frame, frame.toString('hex', 0, 8) === '89504e470d0a1a0a' ? 'png' : 'jp2');
  if (original.readUInt32BE(16) !== 512 || original.readUInt32BE(20) !== 512)
    throw Error('Expected a 512×512 game icon');
  const image = png(hero, 'jpeg');
  const create = { flag: 'wx', mode: 0o600 };
  fs.writeFileSync(icon, original, create);
  try { fs.writeFileSync(background, image, create); }
  catch (error) { fs.unlinkSync(icon); throw error; }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  if (args.length !== 4) throw Error('Usage: stage-episode-art.mjs episodic|ep2|lostcoast|portal STEAM_INSTALL STEAM_LIBRARYCACHE PRIVATE_SITE');
  stageEpisodeArt(...args);
}
