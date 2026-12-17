#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

// The campaigns use the icon staged directly from the local game installation.
export function runtimeIcon(game) {
  if (game === 'episodic' || game === 'ep2' || game === 'lostcoast') return null;
  const entry = {
    hl2: ['HL2', '#ffac48'], portal: ['P', '#67d8ff']
  }[game];
  if (!entry) throw new Error('Unknown Source icon');
  const [label, accent] = entry;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512" role="img" aria-label="${label}">
  <rect width="512" height="512" rx="88" fill="#12151b"/>
  <circle cx="256" cy="256" r="201" fill="none" stroke="${accent}" stroke-width="22" stroke-dasharray="830 40 360 40" transform="rotate(-33 256 256)"/>
  <text x="256" y="${label.length === 3 ? 309 : 333}" text-anchor="middle" font-family="sans-serif" font-size="${label.length === 3 ? 148 : 208}" font-weight="bold" fill="#f5f7fa">${label}</text>
</svg>\n`;
}

export function runtimeManifest(input, game = 'hl2') {
  if (!['hl2', 'portal', 'episodic', 'ep2', 'lostcoast'].includes(game) || !input?.variants?.[game] || input.preferencesNamespace !== 'source-wasm'
      || input.syncBackbuffer !== false || input.pointerWidth !== 1280 || input.pointerHeight !== 720) {
    throw new Error('Expected a reviewed Source game manifest and canvas contract.');
  }
  const title = input.variants[game].title;
  const shortName = { hl2: 'HL2', portal: 'Portal', episodic: 'HL2: EP1', ep2: 'HL2: EP2', lostcoast: 'Lost Coast' }[game];
  // Both episodes share the episodic native build. Portal still has a fixed backbuffer.
  const windowed = game !== 'portal';
  const episode = game === 'episodic' || game === 'ep2';
  const artKey = episode ? 'episode' : game === 'lostcoast' ? game : null;
  const description = game === 'portal'
    ? 'Portal in your browser. Saves stay on this device.'
    : game === 'lostcoast' ? 'Explore the coast of St. Olga or run the Video Stress Test. Saves stay on this device.'
    : 'Playable preview. Some rendering and animation issues remain.';
  const artwork = artKey ? { icon: '/' + artKey + '-icon.png', background: '/' + artKey + '-background.png' }
    : game === 'portal' ? { icon: '/portal-icon.png', background: '/portal-icon.png' } : {};
  const pwa = {
    ...input.variants[game].pwa,
    id: '/', startUrl: '/', scope: '/', name: title, shortName, description,
    ...(artKey ? { icons: [
      { src: artwork.icon, sizes: '512x512', type: 'image/png', purpose: 'any' }
    ] } : {}),
    ...(game === 'portal' ? { themeColor: '#36a9cf', icons: [
      { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any' },
      { src: '/portal-icon.png', sizes: '48x48', type: 'image/png', purpose: 'any' }
    ] } : {})
  };
  return {
    ...structuredClone(input),
    ...(windowed ? { displayMode: 'dynamic', nativeManaged: true,
      pointerWidth: null, pointerHeight: null } : {}),
    id: game, title, description,
    ...artwork,
    ...(game === 'portal' ? { theme: { ...input.theme, accent: '#36a9cf', accentStrong: '#77d5f3' } } : {}),
    runtimeReady: true, runtimeStatus: 'engine', defaultVariant: game,
    identity: true, graphics: true, advanced: true, fps: true, dynamicQuality: true, defaultDynamicQuality: false,
    profiles: [
      { value: 'default', label: 'Default' },
      { value: 'quality', label: 'High texture quality' },
      ...(windowed ? [{ value: 'ultra', label: 'Ultra · 16× filtering, full reflections, no motion blur' }] : []),
      { value: 'performance', label: 'Reduced texture and model detail' }
    ],
    defaultFps: 60, fpsTargets: [30, 45, 60, 90, 120, 144, 165, 240],
    controller: { mode: 'wasdMouse', label: 'Gamepad · Left stick to move, right stick to look' },
    pwa,
    variants: {
      [game]: { ...structuredClone(input.variants[game]), title, description, ...artwork, pwa: structuredClone(pwa),
        ...(episode ? { provisioningText:
          'Install ' + (game === 'ep2' ? 'Episodes One and Two' : 'Episode One') +
          ' with the shared Half-Life 2 steam_legacy data in this container.' } : {}) }
    }
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [input, output, game = 'hl2', iconOutput] = process.argv.slice(2);
  if (!input || !output || path.resolve(input) === path.resolve(output)) {
    throw new Error('Usage: generate-runtime-manifest.mjs REVIEWED_MANIFEST PRIVATE_OUTPUT [hl2|portal|episodic|ep2|lostcoast] [PRIVATE_ICON_SVG]');
  }
  const manifest = runtimeManifest(JSON.parse(fs.readFileSync(input, 'utf8')), game);
  fs.writeFileSync(output, JSON.stringify(manifest, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
  if (iconOutput) {
    const svg = runtimeIcon(game);
    if (svg) fs.writeFileSync(iconOutput, svg, { flag: 'wx', mode: 0o600 });
    else console.log('Campaigns use PNG files from scripts/stage-episode-art.mjs.');
  }
}
