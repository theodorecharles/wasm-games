#!/usr/bin/env python3
"""Build and run one pinned GTA browser client in a private local workspace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = {'three': 'gta-iii-wasm', 'vc': 'gta-vice-city-wasm'}
DEFAULT = Path.home() / '.local/state/wasm-game-recovery/gta-next-20261213'


def run(cwd, *cmd):
    subprocess.run(cmd, cwd=cwd, check=True)


def git(source, *args):
    return subprocess.check_output(['git', *args], cwd=source)


def checkout(work, folder, lock, source):
    if not source.exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            new = Path(temp) / 'upstream'
            run(work, 'git', 'init', '--quiet', new)
            run(new, 'git', 'remote', 'add', 'origin', lock['repository'])
            run(new, 'git', 'fetch', '--no-tags', '--depth=1', 'origin', lock['commit'])
            run(new, 'git', 'checkout', '--detach', lock['commit'])
            new.rename(source)
    if (git(source, 'rev-parse', 'HEAD').decode().strip() != lock['commit'] or
            git(source, 'remote', 'get-url', 'origin').decode().strip() != lock['repository']):
        raise SystemExit('Unexpected existing checkout. Select a different private workspace.')
    patch = folder / lock['patch'] if lock.get('patch') else None
    expected = patch.read_bytes() if patch else b''

    def changes():
        return git(source, 'diff', '--no-ext-diff', '--no-color', '--abbrev=7', '--diff-algorithm=myers',
                   '--src-prefix=a/', '--dst-prefix=b/', 'HEAD')

    if patch and not changes():
        run(source, 'git', 'apply', '--whitespace=error', patch)
    if changes() != expected:
        raise SystemExit('Found local edits outside the patch. Kept them intact.')


def verify(path, digest=None):
    content = path.read_bytes()
    if not content.startswith(b'\0asm\1\0\0\0'):
        raise SystemExit('Missing WebAssembly module at ' + str(path))
    actual = hashlib.sha256(content).hexdigest()
    if digest and actual != digest:
        raise SystemExit('The module does not match the source lock.')
    print(path.name, len(content), actual, flush=True)


def build(game, work, source, lock):
    if game == 'three':
        run(work, 'emcmake', 'cmake', '-S', source, '-B', work/'build-three', '-G', 'Ninja',
            '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5')
        run(work, 'cmake', '--build', work/'build-three', '--target', 're3_wasm', '--parallel', '5')
    else:
        verify(source/lock['engine'], lock['sha256'])
        run(source, 'pnpm', 'install', '--ignore-scripts', '--frozen-lockfile')
        run(source, 'pnpm', 'run', 'build', '--base=/')
        verify(source / 'dist/engine' / Path(lock['engine']).name, lock['sha256'])


def check_city(source, assets):
    """Check the map records that differed in the PC installation used for testing."""
    paths = {p.relative_to(assets).as_posix().lower(): p
             for p in assets.rglob('*') if p.is_file() and not p.is_symlink()}

    def lines(path):
        for line in path.read_text(encoding='latin-1').splitlines():
            line = line.partition('#')[0].strip().lower()
            if line:
                yield line

    count = biggest = 0
    for name in ('data/default.dat', 'data/gta3.dat'):
        if name not in paths:
            raise SystemExit('Missing city manifest ' + name)
        for entry in lines(paths[name]):
            kind, *fields = entry.split()
            if kind not in ('ide', 'colfile'):
                continue
            key = ' '.join(fields[int(kind == 'colfile'):]).replace('\\', '/')
            if key not in paths:
                raise SystemExit('Missing city file ' + key)
            if kind == 'ide':
                timed = False
                for line in lines(paths[key]):
                    if line in ('tobj', 'end'):
                        timed = line == 'tobj'
                    elif timed:
                        count += 1
                continue
            with paths[key].open('rb') as stream:
                size = paths[key].stat().st_size
                while stream.tell() < size:
                    header = stream.read(8)
                    if len(header) != 8 or header[:4] != b'COLL':
                        raise SystemExit('Unsupported collision format in ' + key)
                    length, = struct.unpack_from('<I', header, 4)
                    if not 84 <= length <= 84 + 32767 * 100 or stream.tell() + length > size:
                        raise SystemExit('Invalid collision record length in ' + key)
                    biggest = max(biggest, length)
                    stream.seek(length, os.SEEK_CUR)
    config = (source / 'src/core/config.h').read_text()
    capacity = int(re.search(r'\bTIMEMODELSIZE\s*=\s*(\d+)', config)[1])
    print(f'City uses {count}/{capacity} timed models. Largest collision record is {biggest:,} bytes.')
    if count > capacity:
        raise SystemExit('Map needs more timed model slots than this build provides.')


def validate(game, source, assets):
    if not assets.is_dir() or assets.is_relative_to(ROOT) or assets.is_relative_to(source):
        raise SystemExit('Provide an installed data directory outside the source trees.')
    if game == 'three':
        run(source, sys.executable, 'scripts/validate_assets.py', assets)
        check_city(source, assets)
    else:
        run(source, 'node', '--input-type=module', '-e', """
            import {createHash} from 'node:crypto';
            import {readdirSync, readFileSync, statSync} from 'node:fs';
            import {join, relative} from 'node:path';
            import {indexInstall, planPackage, validateInstall} from './src/convert/plan.js';
            import {parseImgDir} from './src/convert/formats.js';
            const base = process.argv[1];
            const files = readdirSync(base, {recursive:true,withFileTypes:true})
              .filter(f => f.isFile()).map(f => relative(base, join(f.parentPath, f.name)));
            const index = indexInstall(files);
            if (!index) throw Error('Select the folder containing models/gta3.img');
            // Mirror the importer's size threshold and tested-version manifest.
            const {missing, mismatched} = await validateInstall(index, path => {
              const file = join(base, path);
              if (statSync(file).size > 32 * 1024 * 1024) return null;
              return createHash('sha256').update(readFileSync(file)).digest('hex');
            });
            if (missing.length) throw Error('Missing game files ' + missing.join(', '));
            if (mismatched.length) {
              console.warn(mismatched.length + ' files differ from the tested PC version.');
              console.warn('Examples include ' + mismatched.slice(0, 6).join(', '));
            }
            const packed = new Map();
            for (const name of ['models/gta3', 'anim/cuts']) {
              const dir = readFileSync(join(base, index.get(name + '.dir')));
              const size = statSync(join(base, index.get(name + '.img'))).size;
              for (const entry of parseImgDir(dir)) {
                if (entry.offset + entry.size > size)
                  throw Error('Incomplete IMG entry ' + entry.name);
                packed.set(name + '.img/' + entry.name, entry);
              }
            }
            const {files: planned, aliases} = planPackage(index, packed);
            console.log(planned.length + ' package entries, ' + aliases.size +
                        ' map collisions from IMG. Browser conversion still required.');
        """, assets)


class Local(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "connect-src 'self' blob: data:")
        self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', choices=PROJECTS)
    parser.add_argument('command', choices=['fetch', 'build', 'check', 'serve'])
    parser.add_argument('--workspace', type=Path, default=DEFAULT)
    parser.add_argument('--assets', type=Path, help='Check a local installation without serving it')
    args = parser.parse_args()
    work = args.workspace.resolve()
    if work.is_relative_to(ROOT):
        parser.error('Choose private storage outside this repository')
    work.mkdir(parents=True, exist_ok=True)
    source = work / args.game
    folder = ROOT / PROJECTS[args.game]
    lock = json.loads((folder / 'source-lock.json').read_text())
    checkout(work, folder, lock, source)
    print(lock['project'], lock['commit'], flush=True)
    if args.command == 'fetch':
        return
    if args.command == 'build':
        build(args.game, work, source, lock)
    verify(source / lock['engine'], lock.get('sha256'))
    if args.assets:
        validate(args.game, source, args.assets.resolve())
    site = source / lock['servedir']
    if args.game == 'vc':
        verify(site/'engine'/Path(lock['engine']).name, lock['sha256'])
        if '"/gta-vice-city-wasm/' in (site/'index.html').read_text():
            raise SystemExit('Rebuild Vice City with --base=/ for local serving.')
    if not (site/'index.html').is_file():
        raise SystemExit('Build the browser client before serving.')
    if any(p.is_symlink() for p in site.rglob('*')):
        raise SystemExit('This site contains symlinks. Inspect the staged output.')
    if args.command != 'serve':
        return
    os.chdir(site)
    with ThreadingHTTPServer(('127.0.0.1', lock['port']), Local) as server:
        print('http://127.0.0.1:%s/' % server.server_port, flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
