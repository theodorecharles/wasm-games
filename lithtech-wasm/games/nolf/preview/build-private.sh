#!/usr/bin/env bash
# Assemble a private, flat preview from sources and an existing CMake build.
# No build commands, module evaluation, serving, or writes to the web tree.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
  printf 'Usage: %s EMSCRIPTEN_OUTPUT NEW_DIRECTORY\n' "$0" >&2
  printf 'NEW_DIRECTORY must be ~/.local/state/wasm-game-recovery/nolf-preview-bundles/<label>\n' >&2
  exit 2
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
unset NODE_OPTIONS NODE_PATH
exec node --no-warnings --experimental-vm-modules --input-type=module - "$root" "$@" <<'JS'
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { createHash } from 'node:crypto';

const [root, input, requested] = process.argv.slice(2);
const state = path.join(os.homedir(), '.local/state/wasm-game-recovery');
const parent = path.join(state, 'nolf-preview-bundles');
const out = path.resolve(requested);
const build = path.resolve(input);
const preview = path.join(root, 'preview');
const site = path.join(out, 'site');
const cap = 500 * 1024 ** 2;
const files = new Map();
const modules = new Map();
const context = vm.createContext(Object.create(null));
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const check = (condition, message) => { if (!condition) throw new Error(message); };
const exists = name => fs.lstatSync(name, { throwIfNoEntry: false }) !== undefined;

function realDirectory(dir) {
  check(fs.realpathSync(dir) === dir && fs.lstatSync(dir).isDirectory(), 'Use a real directory without links.');
}

let total = 0;
function add(folder, name) {
  check(!files.has(name), 'Duplicate bundle name ' + name);
  const src = path.join(folder, name);
  check(fs.realpathSync(src) === src, 'Linked input ' + name);
  const info = fs.lstatSync(src);
  check(info.isFile() && info.size > 0, 'Expected a nonempty regular file ' + name);
  total += info.size;
  check(total <= cap, 'Preview exceeds the 500 MiB cap.');
  const bytes = fs.readFileSync(src);
  check(bytes.length === info.size, 'Input changed while reading ' + name);
  files.set(name, { src, bytes, sha: hash(bytes) });
}

function text(name) {
  return new TextDecoder('utf-8', { fatal: true }).decode(files.get(name).bytes);
}

function localModule(name) {
  check(/^[a-z][a-z0-9-]*\.mjs$/.test(name), 'Expected a flat local module filename.');
  if (!files.has(name)) add(preview, name);
  if (!modules.has(name)) {
    modules.set(name, new vm.SourceTextModule(text(name), { identifier: name, context }));
  }
  return modules.get(name);
}

function hasExport(name, symbol) {
  check(Object.getOwnPropertyNames(modules.get(name).namespace).includes(symbol),
    'Missing export ' + symbol + ' in ' + name);
}

async function validate() {
  const manifest = JSON.parse(text('wasm-game.json'));
  check(manifest.id === 'nolf-wasm' && manifest.runtimeStatus === 'development',
    'Expected the development preview manifest.');
  check(manifest.adapter === '/game-adapter.js', 'Unexpected preview adapter link.');
  for (const icon of [manifest.icon, manifest.background, ...(manifest.pwa?.icons || []).map(item => item.src)]) {
    check(icon === '/icon.svg', 'Unexpected icon or background link.');
  }
  const data = JSON.parse(text('wasm-game-data.json'));
  check(data.namespace === manifest.id && data.validator?.module === '/data-validator.mjs',
    'Unexpected data declaration or validator link.');

  // Parse and link without evaluating the adapter, program, or WASM module.
  const adapter = text('game-adapter.js');
  new vm.Script(adapter, { filename: 'game-adapter.js' });
  const imports = [...adapter.matchAll(/\bimport\s*\(\s*asset\s*\(\s*(['"])([^'"]+)\1\s*\)\s*\)/g)];
  check(imports.length === (adapter.match(/\bimport\s*\(/g) || []).length,
    'Use literal local asset names for adapter imports.');
  const links = new Set(imports.map(match => match[2]));
  for (const required of ['client.mjs', 'lith-browser.mjs', 'nolf-campaign.mjs']) {
    check(links.has(required), 'Missing adapter import ' + required);
  }
  for (const name of links) localModule(name);
  for (const name of files.keys()) if (name.endsWith('.mjs')) localModule(name);
  for (const [name, mod] of modules) {
    if (name !== 'nolf-campaign.mjs') {
      const source = text(name);
      const dynamic = [...source.matchAll(/\bimport\s*\(\s*(['"])\.\/([^'"]+)\1\s*\)/g)];
      check(dynamic.length === (source.match(/\bimport\s*\(/g) || []).length,
        'Use literal ./ imports in ' + name);
      for (const match of dynamic) localModule(match[2]);
    }
    if (mod.status !== 'unlinked') continue;
    await mod.link(specifier => {
      check(specifier.startsWith('./'), 'Use ./ for local module imports.');
      return localModule(specifier.slice(2));
    });
  }
  hasExport('client.mjs', 'createPreview');
  hasExport('lith-browser.mjs', 'mountArchives');
  hasExport('lith-browser.mjs', 'saveNotice');
  hasExport('nolf-campaign.mjs', 'default');
  hasExport('data-validator.mjs', data.validator.export);
  const wasm = [...text('nolf-campaign.mjs').matchAll(/(['"])([^'"\n]*\.wasm)\1/g)];
  check(wasm.length && wasm.every(match => match[2] === 'nolf-campaign.wasm'),
    'Emscripten glue must link nolf-campaign.wasm.');
  check(WebAssembly.validate(files.get('nolf-campaign.wasm').bytes), 'Invalid campaign WASM.');
}

async function assemble() {
  realDirectory(state);
  realDirectory(build);
  check(build.startsWith(state + path.sep) && build !== parent && !build.startsWith(parent + path.sep),
    'Use the private Emscripten output directory in the recovery workspace.');
  check(path.dirname(out) === parent && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$/.test(path.basename(out)),
    'Choose one new label under ' + parent);
  if (exists(parent)) realDirectory(parent);
  check(!exists(out), 'Output already exists. Choose a new label.');
  for (const name of ['game-adapter.js', 'wasm-game.json', 'client.mjs', 'controls.mjs', 'audio.mjs',
                      'checkpoints.mjs', 'dialogue.mjs', 'hud.mjs']) add(preview, name);
  for (const name of ['wasm-game-data.json', 'data-validator.mjs', 'icon.svg']) add(path.join(root, 'web'), name);
  add(path.resolve(root, '../../shared'), 'lith-browser.mjs');
  for (const name of ['nolf-campaign.mjs', 'nolf-campaign.wasm']) add(build, name);
  await validate();

  const names = [...files.keys()].sort();
  const receipt = names.map(name => files.get(name).sha + '  ' + name + '\n').join('');
  total += Buffer.byteLength(receipt);
  check(total <= cap, 'Preview exceeds the 500 MiB cap.');
  const free = fs.statfsSync(state, { bigint: true });
  check(free.bavail * free.bsize >= 250n * 1024n ** 3n + BigInt(total), 'Preserve 250 GiB free.');
  if (!exists(parent)) fs.mkdirSync(parent, { mode: 0o700 });
  realDirectory(parent);
  check((fs.statSync(parent).mode & 0o022) === 0, 'The bundle parent must not be writable by other users.');
  // Exclusive creation reserves this label. Never remove or replace an old bundle.
  fs.mkdirSync(out, { mode: 0o700 });
  fs.mkdirSync(site, { mode: 0o700 });
  for (const name of names) {
    const { src, bytes, sha } = files.get(name);
    check(fs.realpathSync(src) === src && hash(fs.readFileSync(src)) === sha, 'Input changed ' + name);
    const dest = path.join(site, name);
    fs.writeFileSync(dest, bytes, { flag: 'wx', mode: 0o600 });
    check(hash(fs.readFileSync(dest)) === sha, 'Bundle verification failed for ' + name);
  }
  // The receipt is written last. A partial directory without it is unusable.
  fs.writeFileSync(path.join(out, 'site.sha256'), receipt, { flag: 'wx', mode: 0o600 });
  console.log('Private preview', site);
  console.log('Files', names.length, 'manifest SHA256', hash(receipt));
}

try { await assemble(); }
catch (error) {
  console.error('Private preview stopped.', error.message);
  process.exitCode = 1;
}
JS
