"""Serve only the local platform probe and synthetic ranges. No game paths are mounted."""

import argparse
import json
import os
import queue
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import subprocess
from threading import Thread

HERE = Path(__file__).resolve().parent
SIZE = (1 << 33) + 65537
FILES = {
    '/': (HERE / 'index.html', 'text/html; charset=utf-8'),
    '/reads.mjs': (HERE / 'reads.mjs', 'text/javascript'),
    '/worker.mjs': (HERE / 'worker.mjs', 'text/javascript'),
    '/gpu.mjs': (HERE / 'gpu.mjs', 'text/javascript'),
    '/record.mjs': (HERE / 'record.mjs', 'text/javascript'),
    '/ui.mjs': (HERE / 'ui.mjs', 'text/javascript'),
    '/stream.wasm': (HERE.parent / '.work/stream.wasm', 'application/wasm'),
}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body=b'', mime='application/octet-stream', span=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Cache-Control', 'no-store')
        if span:
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Range', 'bytes ' + span + '/' + self.server.meta['size'])
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ('/result', '/clip') or not hasattr(self.server, 'result'):
            return self.reply(404)
        if self.headers.get('Origin') != f'http://127.0.0.1:{self.server.server_port}':
            return self.reply(403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if self.path == '/clip':
                if not getattr(self.server, 'clip', None) or not 0 < length <= 24 * 1024**2:
                    return self.reply(400)
                body = self.rfile.read(length)
                if len(body) != length or not body.startswith(bytes.fromhex('1a45dfa3')):
                    return self.reply(400)
                with self.server.clip.open('xb') as clip:
                    clip.write(body)
                return self.reply(204)
            if not 0 < length <= 4096:
                return self.reply(400)
            checks = json.loads(self.rfile.read(length))
            if set(checks) != {'runtime', 'archive', 'shared', 'gpu'}:
                return self.reply(400)
            for name, row in checks.items():
                if row['state'] not in ('Pass', 'Failed', 'Waiting') or not isinstance(row['detail'], str):
                    return self.reply(400)
        except (ValueError, KeyError, TypeError):
            return self.reply(400)
        self.reply(204)
        self.server.result.put(checks)

    def do_GET(self):
        if self.path in FILES:
            file, mime = FILES[self.path]
            return self.reply(200, file.read_bytes(), mime)
        if self.path == '/source.json':
            return self.reply(200, json.dumps(self.server.meta).encode(), 'application/json')
        if self.path != '/fixture':
            return self.reply(404)
        bounds = re.fullmatch(r'bytes=(\d{1,18})-(\d{1,18})', self.headers.get('Range', ''))
        if not bounds:
            return self.reply(416, span='*')
        start, end = map(int, bounds.groups())
        if self.server.chunks is not None:
            if (start, end) not in self.server.chunks:
                return self.reply(416, span='*')
            return self.reply(206, self.server.chunks[start, end], span=f'{start}-{end}')
        if not start <= end < SIZE or end - start >= 65536:
            return self.reply(416, span='*')
        data = bytes(n % 251 for n in range(start, end + 1))
        self.reply(206, data, span=f'{start}-{end}')


def chrome_test(server, executable, url, clip, vulkan):
    # This page performs its own tests. The process uses a new profile for each run.
    server.result = queue.Queue()
    server.clip = clip
    if clip and (clip.exists() or not clip.is_absolute() or not clip.parent.is_dir()
                 or clip.resolve().is_relative_to(HERE.parents[1])):
        raise SystemExit('Choose a new absolute clip path outside the source tree')
    with tempfile.TemporaryDirectory(prefix='stream-probe-') as temp:
        args = [executable, '--user-data-dir=' + temp, '--no-first-run',
                '--no-default-browser-check', '--start-maximized', '--app=' + url + ('#record' if clip else '#check')]
        if vulkan:
            args[1:1] = ['--enable-features=Vulkan,VulkanFromANGLE', '--use-angle=vulkan']
            if os.environ.get('DISPLAY'):
                args[1:1] = ['--ozone-platform=x11']
        with subprocess.Popen(args) as browser:
            try:
                checks = server.result.get(timeout=45)
                print(json.dumps(checks, indent=2), flush=True)
                if clip and not clip.is_file():
                    raise SystemExit('Missing Chrome test recording')
                if any(row['state'] != 'Pass' for row in checks.values()):
                    raise SystemExit('A Chrome platform check failed')
            except queue.Empty:
                raise SystemExit('No report received from the Chrome test')
            finally:
                if browser.poll() is None:
                    browser.terminate()
                browser.wait(timeout=10)
                # The renderer may be finishing profile writes after the parent exits.
                time.sleep(0.75)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    option = parser.add_mutually_exclusive_group()
    option.add_argument('--test', metavar='NODE')
    option.add_argument('--chrome', metavar='CHROME')
    parser.add_argument('--installed', action='store_true')
    parser.add_argument('--vulkan', action='store_true')
    parser.add_argument('--record', type=Path, metavar='CLIP')
    args = parser.parse_args()
    if args.record and not args.chrome:
        parser.error('--record requires --chrome')
    meta, chunks = {'size': str(SIZE), 'checksums': None}, None
    if args.installed:
        if not args.chrome:
            parser.error('--installed requires --chrome')
        from probe.archive import installed_sample
        meta, chunks = installed_sample()
    with ThreadingHTTPServer(('127.0.0.1', 0 if args.test or args.chrome else args.port), Handler) as server:
        server.meta, server.chunks = meta, chunks
        url = f'http://127.0.0.1:{server.server_port}/'
        if not args.test and not args.chrome:
            print(url, flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            if args.chrome:
                return chrome_test(server, args.chrome, url, args.record, args.vulkan)
            subprocess.run([args.test, HERE.parent / 'tests/stream.mjs', url], check=True, timeout=30)
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
