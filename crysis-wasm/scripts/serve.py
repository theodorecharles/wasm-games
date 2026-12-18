#!/usr/bin/env python3
"""Loopback-only launcher. Never expose local assets or the build tree."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import copyfileobj
from stage import SOURCE

ROOT=Path(__file__).resolve().parents[1]
PORT=28274
FILES={
    '/shared-shell/wasm-game-framework.js':(ROOT.parent.parent/'wasm-game-framework/dist/wasm-game-framework.js','text/javascript'),
    '/wasm-game.json':('browser/wasm-game.json','application/json'),
    '/wasm-game-data.json':('browser/wasm-game-data.json','application/json'),
    '/framework.mjs':('browser/framework.mjs','text/javascript'),
    '/launcher.css':('browser/launcher.css','text/css'),
    '/launcher.mjs':('browser/launcher.mjs','text/javascript'),
    '/crysis.ico':(SOURCE/'Crysis/Launcher/Crysis.ico','image/x-icon'),
    '/game-adapter.js':('browser/game-adapter.js','text/javascript'),
    '/shared-shell/wasm-game-bootstrap.js':(ROOT.parent.parent/'wasm-game-framework/dist/wasm-game-bootstrap.js','text/javascript'),
    '/shared-shell/wasm-game-framework.css':(ROOT.parent.parent/'wasm-game-framework/dist/wasm-game-framework.css','text/css'),
    '/game-data/files/audio-index':('.work/runtime/audio-index.json','application/json'),
    '/codec.mjs':('.work/runtime/codec.mjs','text/javascript'),
    '/codec.wasm':('.work/runtime/codec.wasm','application/wasm'),
    '/sound-worker.mjs':('browser/sound-worker.mjs','text/javascript'),
    '/voice.mjs':('browser/voice.mjs','text/javascript'),
    '/mixer.mjs':('browser/mixer.mjs','text/javascript'),
    '/decode.mjs':('browser/decode.mjs','text/javascript'),
    '/sound-events.mjs':('browser/sound-events.mjs','text/javascript'),
    '/':('browser/index.html','text/html; charset=utf-8'),
    '/asset-cache.mjs':('browser/asset-cache.mjs','text/javascript'),
    '/installation.mjs':('browser/installation.mjs','text/javascript'),
    '/app.mjs':('browser/app.mjs','text/javascript'),
    '/loading.mjs':('browser/loading.mjs','text/javascript'),
    '/cinema.mjs':('browser/cinema.mjs','text/javascript'),
    '/sfd.mjs':('.work/runtime/sfd.mjs','text/javascript'),
    '/sfd.wasm':('.work/runtime/sfd.wasm','application/wasm'),
    '/movies.mjs':('browser/movies.mjs','text/javascript'),
    '/ce-ui.mjs':('.work/runtime/ce-ui.mjs','text/javascript'),
    '/ce-ui_bg.wasm':('.work/runtime/ce-ui_bg.wasm','application/wasm'),
    '/engine.mjs':('browser/engine.mjs','text/javascript'),
    '/crysis.mjs':('.work/runtime/crysis.mjs','text/javascript'),
    '/shader-compiler.mjs':('browser/shader-compiler.mjs','text/javascript'),
    '/hlsl.mjs':('.work/runtime/hlsl.mjs','text/javascript'),
    '/hlsl.wasm':('.work/runtime/hlsl.wasm','application/wasm'),
    '/crysis.wasm':('.work/runtime/crysis.wasm','application/wasm')
}
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get('Host')!=f'127.0.0.1:{PORT}' or self.path not in FILES:
            self.send_error(404)
            return
        rel,kind=FILES[self.path]
        file=ROOT/rel
        if not file.is_file():
            self.send_error(503)
            return
        with file.open('rb') as source:
            self.send_response(200)
            self.send_header('Content-Length',file.stat().st_size)
            self.send_header('Content-Type',kind)
            self.send_header('Cache-Control','no-store')
            self.send_header('Cross-Origin-Opener-Policy','same-origin')
            self.send_header('Cross-Origin-Embedder-Policy','require-corp')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.end_headers()
            copyfileobj(source,self.wfile)
if __name__=='__main__':
    with ThreadingHTTPServer(('127.0.0.1',PORT),Handler) as httpd:
        print(f'http://127.0.0.1:{PORT}/',flush=True)
        httpd.serve_forever()
