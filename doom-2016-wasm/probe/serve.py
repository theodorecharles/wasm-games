"""Loopback Chrome probe. No game files, storage mounts or directory serving."""
import argparse
import json
import re
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
LENGTH = (1 << 32) + 65537
SOURCES = {'/': ('index.html', 'text/html'), '/probe.js': ('probe.js', 'text/javascript'),
           '/worker.js': ('worker.js', 'text/javascript')}


def fixture(start, end):
    # Calculate a tiny window without making a 4 GiB file.
    return bytes(i % 251 for i in range(start, end + 1))


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content=b'', mime='text/plain', **headers):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
        for name, value in headers.items():
            self.send_header(name.replace('_', '-'), value)
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path in SOURCES:
            name, mime = SOURCES[self.path]
            return self.send(200, (HERE / name).read_bytes(), mime + '; charset=utf-8')
        if self.path == '/memory.wasm':
            return self.send(200, self.server.wasm, 'application/wasm')
        if self.path != '/fixture':
            return self.send(404)
        match = re.fullmatch(r'bytes=([0-9]{1,12})-([0-9]{1,12})', self.headers.get('Range', ''))
        if match:
            start, end = map(int, match.groups())
            end = min(end, LENGTH - 1)
            if 0 <= start <= end and end - start < 65536:
                return self.send(206, fixture(start, end), 'application/octet-stream',
                                 Content_Range=f'bytes {start}-{end}/{LENGTH}', Accept_Ranges='bytes')
        self.send(416, Content_Range=f'bytes */{LENGTH}')

    def do_POST(self):
        port = self.server.server_port
        if self.path != '/report' or self.headers.get('Origin') != f'http://127.0.0.1:{port}':
            return self.send(403)
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 16384:
            return self.send(413)
        try:
            result = json.loads(self.rfile.read(length))
        except ValueError:
            return self.send(400)
        print(json.dumps(result), flush=True)
        self.send(204)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=28282)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'probe.wasm'
        subprocess.run(['wasm-as', HERE / 'memory.wat', '--enable-memory64', '-o', binary], check=True)
        with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
            server.wasm = binary.read_bytes()
            print(f'http://127.0.0.1:{server.server_port}/', flush=True)
            server.serve_forever()
