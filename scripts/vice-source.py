#!/usr/bin/env python3
"""Build the source port of reVC or run it locally against an installed PC copy."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import runpy
import shutil
from urllib.parse import urlsplit

common = runpy.run_path(str(Path(__file__).with_name('gta-browser.py')))
ROOT = common['ROOT']
PROJECT = ROOT / 'gta-vice-city-wasm'
LOCK = json.loads((PROJECT / 'engine-lock.json').read_text())
ASSET_DIRS = {'data', 'models', 'anim', 'audio', 'text', 'txd', 'skins'}
EXTENSIONS = set('adf bmp cfg col dat dff dir gxt ide ifp img ipl mp3 raw scm sdt txd wav zon'.split())
SMALL = 4 * 1024 * 1024
REQUIRED = {'data/gta_vc.dat', 'data/main.scm', 'models/gta3.img', 'models/gta3.dir',
            'models/coll/generic.col', 'text/american.gxt', 'audio/sfx.raw', 'audio/sfx.sdt'}


def build(work, output):
    source = work / 'vice'
    common['checkout'](work, PROJECT, LOCK, source)
    run, git = common['run'], common['git']
    run(source, 'git', '-c', 'protocol.file.allow=never', 'submodule', 'update', '--init',
        '--depth=1', 'vendor/librw')
    rw = source / 'vendor/librw'
    if git(rw, 'rev-parse', 'HEAD').decode().strip() != LOCK['librw'] or git(rw, 'status', '--porcelain'):
        raise SystemExit('Unexpected librw revision or local changes.')
    run(work, 'emcmake', 'cmake', '-S', source, '-B', output, '-G', 'Ninja',
        '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', '-DREVC_AUDIO=OAL',
        '-DREVC_WITH_OPUS=OFF', '-DLIBRW_TOOLS=OFF', '-DLIBRW_INSTALL=OFF', '-DLIBRW_EXAMPLES=OFF',
        '-DCMAKE_EXE_LINKER_FLAGS=--emit-symbol-map')
    run(work, 'cmake', '--build', output, '--target', 'reVC', '--parallel', '8')
    common['verify'](output / 'src/reVC.wasm')


def inventory(assets, extras=None):
    found = {}
    for folder in assets.iterdir():
        if folder.name.lower() not in ASSET_DIRS or folder.is_symlink() or not folder.is_dir():
            continue
        for path in folder.rglob('*'):
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(assets):
                continue
            name = path.relative_to(assets).as_posix().lower()
            if path.suffix.lower()[1:] not in EXTENSIONS or any(p.startswith('.') for p in Path(name).parts):
                continue
            if name in found:
                raise SystemExit(f'Duplicate case-insensitive file name {name}')
            found[name] = path
    missing = REQUIRED - found.keys()
    if missing:
        raise SystemExit('Missing PC files — ' + ', '.join(sorted(missing)))
    if extras:
        for name in ('gamecontrollerdb.txt', 'neo/rimTweakingTable.dat', 'neo/carTweakingTable.dat',
                     'neo/worldTweakingTable.dat', 'neo/neo.txd'):
            path = extras / name
            if path.is_file() and path.resolve().is_relative_to(extras):
                found.setdefault(name.lower(), path)
    files = [found[n] for n in sorted(found)]
    entries = [dict(name=n, size=found[n].stat().st_size) for n in sorted(found)]
    return files, entries


def version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_asset(file, expected, start=0, length=None):
    if length is None:
        length = expected[2]
    with file.open('rb') as stream:
        stream.seek(start)
        data = stream.read(length)
        if len(data) != length or version(os.fstat(stream.fileno())) != expected:
            raise OSError('Game file changed during play')
        return data


class Client(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        if self.server.verbose:
            super().log_message(fmt, *args)

    def local(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        return (self.headers.get('Host') == expected and
                self.headers.get('Origin', 'http://' + expected) == 'http://' + expected and
                self.headers.get('Sec-Fetch-Site', 'none') in ('same-origin', 'none'))

    def headers_for(self, kind, length, extra=None):
        self.send_response(206 if extra else 200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                         "style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; "
                         "img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'")
        if extra:
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Range', extra)
        self.end_headers()

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        path = urlsplit(self.path).path
        server = self.server
        if path in server.static:
            file, kind = server.static[path]
            with file.open('rb') as f:
                self.headers_for(kind, file.stat().st_size)
                shutil.copyfileobj(f, self.wfile)
        elif path == '/manifest.json':
            self.headers_for('application/json', len(server.manifest))
            self.wfile.write(server.manifest)
        elif path == '/small.bin':
            # Packed offsets belong to the inventory used to launch this server.
            try:
                if any(version(f.stat()) != server.versions[f] for f in server.small_files):
                    return self.send_error(409, 'Game files changed. Restart the server.')
            except OSError:
                return self.send_error(409, 'Game files unavailable. Restart the server.')
            self.headers_for('application/octet-stream', server.small_bytes)
            for file in server.small_files:
                try:
                    data = read_asset(file, server.versions[file])
                except OSError:
                    # Headers are already on the wire. End the incomplete pack.
                    self.close_connection = True
                    return
                self.wfile.write(data)
        elif match := re.fullmatch(r'/file/([0-9]{1,6})', path):
            index = int(match[1])
            if index >= len(server.files) or server.entries[index]['size'] < SMALL:
                return self.send_error(404)
            interval = re.fullmatch(r'bytes=(\d{1,12})-(\d{1,12})', self.headers.get('Range', ''))
            if not interval:
                return self.send_error(416)
            start, end = map(int, interval.groups())
            size = server.entries[index]['size']
            if not (0 <= start <= end < size and end - start < SMALL):
                return self.send_error(416)
            file = server.files[index]
            try:
                data = read_asset(file, server.versions[file], start, end - start + 1)
            except OSError:
                return self.send_error(409, 'Game files unavailable. Restart the server.')
            self.headers_for('application/octet-stream', len(data), f'bytes {start}-{end}/{size}')
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local() or not self.server.verbose or self.path != '/events':
            return self.send_error(403)
        raw = self.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,4}', raw):
            return self.send_error(400)
        n = int(raw)
        if not 0 < n <= 8192:
            return self.send_error(413)
        print(repr(self.rfile.read(n).decode('utf8', errors='replace')), flush=True)
        self.headers_for('text/plain', 0)


def make_server(output, assets, verbose, port):
    files, entries = inventory(assets, output.parent / 'vice/gamefiles')
    page = PROJECT / 'web'
    server = ThreadingHTTPServer(('127.0.0.1', port), Client)
    try:
        server.verbose = verbose
        server.files, server.entries = files, entries
        server.versions = {f: version(f.stat()) for f in files}
        if any(server.versions[f][2] != e['size'] for f, e in zip(files, entries)):
            raise SystemExit('Game files changed during startup. Restart the server.')
        server.static = {'/': (page / 'index.html', 'text/html; charset=utf-8'),
                         '/client.js': (page / 'client.js', 'text/javascript'),
                         '/saves.mjs': (page / 'saves.mjs', 'text/javascript'),
                         '/blocks.js': (page / 'blocks.js', 'text/javascript'),
                         '/reVC.js': (output / 'src/reVC.js', 'text/javascript'),
                         '/reVC.wasm': (output / 'src/reVC.wasm', 'application/wasm')}
        for file, _ in server.static.values():
            if not file.is_file():
                raise SystemExit(f'Missing launch file {file.name}')
        server.small_files = [f for f, e in zip(files, entries) if e['size'] < SMALL]
        server.small_bytes = sum(e['size'] for e in entries if e['size'] < SMALL)
        server.manifest = json.dumps(dict(files=entries, threshold=SMALL, verbose=verbose)).encode()
        return server
    except BaseException:
        server.server_close()
        raise


def serve(output, assets, verbose):
    with make_server(output, assets, verbose, LOCK['port']) as server:
        print(f'http://127.0.0.1:{server.server_port}/ — {len(server.entries)} files, '
              f'{server.small_bytes / 2**20:.1f} MiB at startup', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['build', 'check', 'serve'])
    parser.add_argument('--workspace', type=Path, default=common['DEFAULT'])
    parser.add_argument('--assets', type=Path)
    parser.add_argument('--verbose', action='store_true', help='Log local requests and engine diagnostics')
    args = parser.parse_args()
    work = args.workspace.expanduser().resolve()
    if work.is_relative_to(ROOT):
        parser.error('Select a private workspace outside this repository.')
    os.umask(0o077)
    work.mkdir(exist_ok=True, parents=True)
    output = work / 'build-vice'
    if args.action == 'build':
        build(work, output)
        return
    if args.assets is None:
        parser.error('Pass --assets with the installed PC game folder.')
    assets = args.assets.expanduser().resolve(strict=True)
    if args.action == 'check':
        _, entries = inventory(assets)
        print(len(entries), 'files,', sum(e['size'] for e in entries), 'bytes')
    else:
        serve(output, assets, args.verbose)


if __name__ == '__main__':
    main()
