#!/usr/bin/env node
// Relink just the native browser/menu entry points. Use the original Ninja
// recipes so each engine retains its own SDK, game ABI, renderer and flags.
// All new outputs go into a private directory. The linked baseline, source
// trees, build dependency files and historical patch receipts stay intact.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
import {buildOptimizedQ4, q4Modules} from './build-q4-optimized.mjs';

assert.ok(process.argv[2] && process.argv[3], 'Supply the build work root and isolated output directory');
const scripts = path.dirname(fileURLToPath(import.meta.url));
const work = path.resolve(process.argv[2]);
const output = path.resolve(process.argv[3]);
const recovery = process.argv[4] === '--recovered';
const options = process.argv.slice(recovery ? 5 : 4);
const only = options[1];
assert.ok(!options.length || (options.length === 2 && options[0] === '--only' && only),
  'Expected [--recovered] [--only <engine>]');
const sdk = JSON.parse(fs.readFileSync(path.join(scripts, '../source-lock.json'))).buildTools.emscripten;
assert.ok(execFileSync('emcc', ['--version'], {encoding: 'utf8'}).split('\n')[0].includes(' ' + sdk + ' ('));
assert.match(output, /^[a-zA-Z0-9_./-]+$/, 'Use a simple build output path');
const targets = [
  recovery ? ['sabot', 'doom3-alpha-20260912/base-scoped', 'd3wasm', 'dhewm3-base']
    : ['base', 'd3wasm/build-wasm', 'd3wasm', 'dhewm3-base'],
  ['roe', recovery ? 'doom3-alpha-20260912/roe-scoped' : 'd3wasm/build-wasm-roe', 'd3wasm', 'dhewm3-roe'],
  ['prey', recovery ? 'prey-alpha-20260912/build' : 'prey-d3wasm/build/web-d3wasm', 'prey06', 'prey06'],
  ['q4', 'openq4/build/web-meson-' + sdk, 'openQ4-client_wasm32', 'openQ4-client_wasm32']
].filter(([engine]) => !only || only === engine);
assert.ok(targets.length, 'Unknown native build target');

fs.mkdirSync(output, {recursive: true});
const temporary = fs.mkdtempSync(path.join(output, '.native-'));
try {
  for (const [engine, baseline, name, destination] of targets) {
    const cwd = path.resolve(work, baseline);
    const files = execFileSync(process.execPath, [path.join(scripts, 'stage-capture-sources.mjs'), engine, work, temporary],
      {encoding: 'utf8'}).trim().split('\n');
    const commands = execFileSync(path.join(scripts, 'ninja'), ['-C', cwd, '-t', 'commands'],
      {encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}).split('\n');
    const links = commands.filter(line => line.includes(' -o ') && line.includes(name + '.js ') &&
      !line.includes(' -c ') && line.includes('em++'));
    assert.equal(links.length, 1, engine + ' linker');
    let link = links[0];
    const original = link.match(/ -o (\S+\.js) /)?.[1];
    assert.equal(path.basename(original), name + '.js');
    link = link.replace(' -o ' + original + ' ', ' -o ' + temporary + '/' + name + '.js ');
    const overlay = path.join(temporary, engine + '.json');
    fs.writeFileSync(overlay, JSON.stringify({version: 0, 'use-external-names': false, roots: files.map(file => ({
      type: 'file', name: path.resolve(work, file), 'external-contents': path.resolve(temporary, file)
    }))}));
    if (engine === 'q4') {
      buildOptimizedQ4({cwd, overlay, temporary, ninja:path.join(scripts,'ninja')});
      continue;
    }
    const compile = files.map(file => {
      const recipe = commands.filter(line => line.includes(' -c ') &&
        path.resolve(cwd, line.split(' -c ').at(-1)) === path.resolve(work, file));
      assert.equal(recipe.length, 1, file);
      const object = recipe[0].match(/ -o (\S+\.o) -c /)?.[1];
      assert.ok(object && link.includes(' ' + object + ' '), file);
      const next = path.join(temporary, engine + '-' + path.basename(file) + '.o');
      link = link.replace(' ' + object + ' ', ' ' + next + ' ');
      return recipe[0].replaceAll(object, next).replace(' -c ', ' -ivfsoverlay ' + overlay + ' -c ');
    });
    console.log(`Linking ${destination} with native capture and cinematic reporting`);
    execFileSync('bash', ['-e'], {cwd, input: [...compile, link].join('\n'), stdio: ['pipe', 'inherit', 'inherit']});
    for (const ext of ['js', 'wasm']) {
      fs.renameSync(path.join(temporary, name + '.' + ext), path.join(temporary, destination + '.' + ext));
    }
  }
  execFileSync(process.execPath, [path.join(scripts, 'test-native-capture.mjs'), temporary, ...targets.map(target => target[3])], {
    stdio: 'inherit', env: {...process.env, IDTECH4_REQUIRE_PREFERENCES: '1'}
  });
  if (targets.some(([engine]) => engine === 'q4')) {
    fs.mkdirSync(path.join(output,'baseoq4'), {recursive:true});
    for (const file of q4Modules) fs.renameSync(path.join(temporary,file), path.join(output,file));
  }
  for (const [, , , name] of targets) {
    for (const ext of ['js', 'wasm']) {
      fs.renameSync(path.join(temporary, name + '.' + ext), path.join(output, name + '.' + ext));
    }
  }
} finally {
  fs.rmSync(temporary, {recursive: true, force: true});
}
