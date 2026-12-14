#!/usr/bin/env python3
"""Serve one local Moto Racer installation and optionally collect a canvas test."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import shutil
from urllib.parse import urlsplit

SITE_FILES = ("index.html", "app.js", "style.css", "game-worker.js", "motoracer.js",
              "motoracer.wasm", "MotoRacerRecomp-LICENSE.txt", "play-link.js", "link-io.js",
              "graphics.js","resolution.js")
DATA_EXTENSIONS = {".bkf", ".bpt", ".trk", ".dem"}
REQUIRED = ("game.EXE", "motoracer.ini", "data/bestscor.dat", "data/config.txt",
            *(f"{i:02d}.wav" for i in range(2, 14)))


def package(site, root):
    files = {"/" + name: site / name for name in SITE_FILES}
    files["/"] = files["/index.html"]
    names = list(REQUIRED)
    names.extend(sorted(p.relative_to(root).as_posix() for p in (root / "data").rglob("*")
                        if p.is_file() and p.suffix.lower() in DATA_EXTENSIONS))
    if "data/MENU.BKF" not in names or not any(name.endswith(".trk") for name in names):
        raise ValueError("Missing game menu or track data")
    manifest = []
    for i, name in enumerate(names):
        path = root / name
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Asset outside the game folder - {name}")
        stat = path.stat()
        url = f"/asset/{i}-{stat.st_size}-{stat.st_mtime_ns}"
        manifest.append(dict(name=name, size=stat.st_size, url=url))
        files[url] = path
    for path in files.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    return files, json.dumps(manifest).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("game", type=Path)
    parser.add_argument("--port", type=int, default=28268)
    parser.add_argument("--record-to", type=Path, help="Enable one opt-in test at /?ride=1 or /?pair=1")
    args = parser.parse_args()
    files, manifest = package(args.site.resolve(), args.game.resolve())
    record = args.record_to
    if record:
        if record.suffix != ".webm" or record.exists() or not record.parent.is_dir():
            parser.error("Choose a new .webm in an existing directory")
        files["/test-drive.js"] = Path(__file__).with_name("test-drive.js")
        files["/test-pair.js"] = Path(__file__).with_name("test-pair.js")
    address = f"127.0.0.1:{args.port}"
    origin = "http://" + address

    class Local(BaseHTTPRequestHandler):
        def headers_for(self, size, mime, cache=False):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()

        def do_GET(self):
            path = urlsplit(self.path).path
            if self.headers.get("Host") != address:
                return self.send_error(400)
            if path == "/manifest.json":
                self.headers_for(len(manifest), "application/json")
                return self.wfile.write(manifest)
            target = files.get(path)
            if not target:
                return self.send_error(404)
            asset = path.startswith("/asset/")
            mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self.headers_for(target.stat().st_size, mime, asset)
            with target.open("rb") as source:
                shutil.copyfileobj(source, self.wfile, length=256 * 1024)

        def do_POST(self):
            if not record or self.path != "/playtest.webm" or self.headers.get("Origin") != origin:
                return self.send_error(404)
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or not 5000 < int(length) <= 48000000:
                return self.send_error(413)
            data = self.rfile.read(int(length))
            if len(data) != int(length) or not data.startswith(b"\x1a\x45\xdf\xa3"):
                return self.send_error(400)
            try:
                with record.open("xb") as f:
                    f.write(data)
            except FileExistsError:
                return self.send_error(409)
            self.headers_for(0, "text/plain")

    with ThreadingHTTPServer(("127.0.0.1", args.port), Local) as server:
        print(f"Moto Racer at {origin}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
