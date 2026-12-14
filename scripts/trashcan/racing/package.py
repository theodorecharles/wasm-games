#!/usr/bin/env python3
"""Stage five original browser clients with Windows 96 Steam metadata."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GAMES = {
    "mt1": ("monster-truck-madness", "Monster Truck Madness", "OpenMTM2",
            "Choose Wildfoot and A Crazy Eight. Original tracks and trucks run in the sequel’s engine. Both discs are required."),
    "mt2": ("monster-truck-madness-2", "Monster Truck Madness 2", "OpenMTM2",
            "Drive Bear Foot on Farm Road 29. Requires the full second game and WebGL 2."),
    "mx1": ("motocross-madness", "Motocross Madness", "OpenMCM2",
            "Select National and use the left arrow for the original tracks marked MM1. Requires both games and WebGPU."),
    "mx2": ("motocross-madness-2", "Motocross Madness 2", "OpenMCM2",
            "Start a National on Chanos with three riders. Requires the second game and WebGPU."),
    "mr": ("moto-racer", "Moto Racer", "MotoRacerRecomp",
           "Ride Speed Bay in Play Solo or join a two-rider Play Link race. Requires the installed PC files."),
}


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n")


def replace(path, before, after):
    data = path.read_text()
    if data.count(before) != 1:
        raise ValueError(f"Check {path.name} near {before[:55]}")
    path.write_text(data.replace(before, after))


def copy_three(source, site):
    if json.loads((source / "package.json").read_text())["version"] != "0.169.0":
        raise ValueError("Use Three.js 0.169.0")
    prefix = "examples/jsm/"
    root = site / "vendor/three"
    queue = [source / "build/three.module.js", source / "LICENSE"]
    for js in (site / "src").rglob("*.js"):
        queue.extend(source / prefix / dep for dep in re.findall(r"""['"]three/addons/([^'"]+)['"]""", js.read_text()))
    seen = set()
    while queue:
        path = queue.pop().resolve()
        if path in seen:
            continue
        seen.add(path)
        dest = root / path.relative_to(source.resolve())
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(path, dest)
        if path.suffix == ".js":
            queue.extend(path.parent / name for name in re.findall(r"""(?:from\s*|import\s*)['"](\.[^'"]+\.js)['"]""", path.read_text()))
    html = site / "index.html"
    html.write_text(html.read_text().replace("https://cdn.jsdelivr.net/npm/three@0.169.0/", "./vendor/three/"))


def trucks(site, key, three):
    copy_three(three, site)
    # The Steam worker and the upstream offline cache must not compete for one scope.
    main = site / "src/app/main.js"
    replace(main, "context.offline = createOffline(context);", "context.offline = createOffline(context, {secure:false});")
    replace(main, "  const { installed, manifest }", """  const {installTrucks} = await import('../../game-adapter.js');
  await installTrucks(context.assets);
  const { installed, manifest }""")
    replace(site / "src/shared/opfs.js", "return navigator.storage.getDirectory();",
            "return (await navigator.storage.getDirectory()).getDirectoryHandle('w96-" + key + "', {create:true});")
    # Pause the startup timer while the user chooses their library.
    replace(main, "  const {installTrucks} =", "  globalThis.openmtm2Started?.();\n  const {installTrucks} =")


def bikes(site, key):
    html = site / "index.html"
    src = html.read_text()
    first = src.index('// Keeps this page and the engine')
    last = src.index('const $ =', first)
    src = src[:first] + src[last:]
    src = src.replace('../img/', './img/').replace('../fonts/', './fonts/')
    src = src.replace('../tools/#paint', 'https://crspytopgn.github.io/openmcm2/tools/#paint')
    html.write_text(src)
    replace(html, 'let kept = await fs.keptGame().catch(() => null);',
            """const { files: personal } = await import('./game-adapter.js');
let kept = personal ? await fromFile(personal.get('mx2.iso')) : await fs.keptGame().catch(() => null);""")
    if key == "mx1":
        replace(html, 'let keptMM1 = await fs.keptMM1().catch(() => null);',
                'let keptMM1 = personal ? null : await fs.keptMM1().catch(() => null);')
        replace(html, 'const mm1Count = ', """if (personal) {
  keptMM1 = mm1Files(await iso.allEntries(personal.get('mx1.iso')));
  if (!keptMM1) throw Error('The original track library is missing.');
}
const mm1Count = """)
    else:
        replace(html, 'let keptMM1 = await fs.keptMM1().catch(() => null);',
                'let keptMM1 = personal ? null : await fs.keptMM1().catch(() => null);')


def moto(site, moto_dir, inventory):
    files = json.loads((inventory / "library.json").read_text())["mr"]
    private = ("motoracer.js", "motoracer.wasm")
    hashes = {f["name"]: f["sha256"] for f in files if f["name"] in private}
    for name in private:
        if hashes.get(name) != hashlib.sha256((moto_dir / "web/site" / name).read_bytes()).hexdigest():
            raise ValueError("Private runtime mismatch " + name)
    write(site / "manifest.json", [dict(name=f["name"], size=f["bytes"]) for f in files if f["name"] not in private])
    page = site / "app.js"
    page.write_text("import {files as gameFiles} from './game-adapter.js';\n" + page.read_text())
    replace(page, "worker.postMessage({shared:", "worker.postMessage({gameFiles,shared:")
    for name in ("game-worker.js", "link-io.js"):
        replace(page, "new Worker('/" + name + "')", "new Worker('./" + name + "')")
    worker = site / "game-worker.js"
    replace(worker, "importScripts('play-link.js','motoracer.js');", """importScripts('play-link.js');
const runtimeHashes = """ + json.dumps(hashes) + """;
async function loadRuntime(files, name) {
  const file = files.get(name);
  if (!file) throw Error('Missing private build file ' + name);
  const buffer = await file.arrayBuffer();
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', buffer));
  if (Array.from(hash, b => b.toString(16).padStart(2,'0')).join('') !== runtimeHashes[name])
    throw Error('Build mismatch for ' + name + '. Select the matching private build.');
  return buffer;
}""")
    replace(worker, '  const app = await createMotoRacer({', """  const glue = await loadRuntime(gameFiles, 'motoracer.js');
  const url = URL.createObjectURL(new Blob([glue], {type:'text/javascript'}));
  try { importScripts(url); } finally { URL.revokeObjectURL(url); }
  const app = await createMotoRacer({
    wasmBinary: new Uint8Array(await loadRuntime(gameFiles, 'motoracer.wasm')),""")
    replace(worker, "async function start({shared,", "async function start({gameFiles, shared,")
    replace(worker, "async function install(app, saved)", "async function install(app, saved, gameFiles)")
    replace(worker, "await install(app, saved);", "await install(app, saved, gameFiles);")
    replace(worker, "fetch('/manifest.json')", "fetch('./manifest.json')")
    replace(worker, "const {name, size, url} = entries.shift();\n      const response = await fetch(url);",
            """const {name, size} = entries.shift();
      const file = gameFiles.get(name) || gameFiles.get(name.toLowerCase());
      if (!file) throw Error('Missing ' + name + ' in the selected folder');
      const response = new Response(file);""")
    replace(worker, "'ws://' + location.hostname + ':' + (Number(location.port) + 1)",
            "new URL('./link',location.href).href.replace(/^http/, 'ws')")
    replace(page, "Open the game with the local Moto Racer server.", "Open Moto Racer in its own secure window.")
    relay = site.parent.parent / "relay"
    relay.mkdir(exist_ok=True, parents=True)
    shutil.copy2(ROOT / "moto-racer-wasm/scripts/link-server.cjs", relay)
    shutil.copy2(HERE / "check.cjs", relay)
    shutil.copy2(HERE / "relay.sh", relay.parent)
    shutil.copytree(moto_dir / "node_modules/ws", relay / "node_modules/ws", dirs_exist_ok=True)
    (relay / "start.cjs").write_text(
        "require('./link-server.cjs').createService({port:33463,origin:'https://games.tedcharles.net'});\n")


def build(args):
    if args.out.resolve().is_relative_to(ROOT) or not args.media_url.endswith("/") or urlparse(args.media_url).scheme != 'https':
        raise ValueError("Use a staging directory outside the checkout and a private HTTPS endpoint")
    out = args.out.resolve()
    engines = {
        "mx": ROOT / "motocross-madness-wasm/.work/site",
        "mt": ROOT / "monster-truck-madness-wasm/.work/site",
        "mr": args.moto / "web/site",
    }
    catalog = []
    for key, (game, title, engine, note) in GAMES.items():
        site = out / "games" / game
        base = engines[key[:2]]
        if site.exists():
            raise FileExistsError(site)
        shutil.copytree(base, site, ignore=shutil.ignore_patterns("sw.js", "trial", "test-*", "motoracer.js", "motoracer.wasm"))
        if key.startswith("mt"):
            trucks(site, key, args.three)
        elif key.startswith("mx"):
            bikes(site, key)
        else:
            moto(site, args.moto, args.assets / "media")
        icon = args.assets / "icons" / (key + ".ico")
        if not icon.read_bytes().startswith(b"\0\0\1\0"):
            raise ValueError(f"Invalid application icon {key}")
        shutil.copy2(icon, site / "game.ico")
        shutil.copy2(HERE / "game-adapter.js", site)
        shell = args.previous.parent.parent / "bundle/framework/dist"
        shutil.copytree(shell, site / "shared-shell", ignore=shutil.ignore_patterns("*.html"))
        keys = [key[:2] + "2", key] if key.endswith("1") else [key]
        desc = dict(id=game, title=title, engine=engine, description=note, adapter="./game-adapter.js",
                    icon="game.ico", runtimeStatus="engine", runtimeReady=True, media=args.media_url,
                    keys=keys, identity=False, graphics=False, defaultDynamicQuality=False, fullscreen=False)
        write(site / "wasm-game.json", desc)
        write(site / "wasm-game-data.json", dict(namespace=game, files=[]))
        write(site / "auth/status", dict(required=False, authenticated=True))
        write(site / "game-data/status", dict(ready=True, namespace=game, variant="default", variants=["default"], files=[]))
        files = []
        for f in sorted(site.rglob("*")):
            if f.is_symlink():
                raise ValueError("Unexpected symbolic link")
            if f.is_file():
                name = f.relative_to(site).as_posix()
                if f.suffix.lower() in (".iso", ".zip", ".pod", ".exe", ".ar", ".trk", ".dxn"):
                    raise ValueError("Unexpected retail file " + name)
                if f.suffix and f.stat().st_size and name != "index.html":
                    files.append((name, f.stat().st_size, hashlib.sha256(f.read_bytes()).hexdigest()))
        html = hashlib.sha256((site / "index.html").read_bytes()).hexdigest()
        digest = hashlib.sha256(json.dumps([html, files]).encode()).hexdigest()
        catalog.append(dict(key=key, id=game, files=files, imageId="sha256:" + digest))
        print(game, len(files), sum(f[1] for f in files))
    write(out / "inventory.json", catalog)
    subprocess.run(["node", HERE / "steam.cjs", out, args.previous, args.desktop], check=True)


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("out", "assets", "moto", "three", "previous", "desktop"):
        p.add_argument(arg, type=Path)
    p.add_argument("media_url")
    build(p.parse_args())
