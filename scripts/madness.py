#!/usr/bin/env python3
"""Prepare the two upstream racing engines for local use, without installing any game data."""
import argparse
import functools
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = {"mx": "motocross-madness-wasm", "mt": "monster-truck-madness-wasm"}
MT_FILES = ("index.html", "manifest.webmanifest", "sw.js", "LICENSE", "src", "styles",
            "icons", "assets/fonts", "assets/lang", "assets/start-background.webp", "assets/weatherArt")


def run(cwd, *cmd, **kwargs):
    subprocess.run(cmd, cwd=cwd, check=True, **kwargs)


def output(cwd, *cmd):
    return subprocess.check_output(cmd, cwd=cwd, text=True).strip()


def fetch(work, lock):
    source = work / "upstream"
    if not source.exists():
        work.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=work) as temp:
            tree = Path(temp) / "upstream"
            run(work, "git", "init", "-q", tree)
            run(tree, "git", "remote", "add", "origin", lock["repository"])
            run(tree, "git", "fetch", "--depth=1", "--no-tags", "--filter=blob:none",
                "origin", lock["commit"])
            run(tree, "git", "sparse-checkout", "set", "--no-cone", *lock["paths"])
            run(tree, "git", "checkout", "--detach", lock["commit"])
            tree.rename(source)
    if (output(source, "git", "remote", "get-url", "origin") != lock["repository"] or
            output(source, "git", "rev-parse", "HEAD") != lock["commit"]):
        raise SystemExit(f"Unexpected checkout at {source}. Kept it intact.")
    patch = work.parent / lock["patch"] if lock.get("patch") else None
    expected = patch.read_bytes() if patch else b""

    def changes():
        return subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--no-color", "--full-index",
             "--src-prefix=a/", "--dst-prefix=b/", "--diff-algorithm=myers", "HEAD"], cwd=source)

    if changes() not in (b"", expected):
        raise SystemExit(f"Unexpected local edits in {source}. Kept them intact.")
    current = output(source, "git", "sparse-checkout", "list").splitlines()
    missing = [p for p in lock["paths"] if p not in current]
    if missing:
        run(source, "git", "sparse-checkout", "add", *missing)
    if patch and not changes():
        run(source, "git", "apply", "--whitespace=error", str(patch.resolve()))
    if changes() != expected:
        raise SystemExit(f"Checkout in {source} does not match the source lock and patch")
    print(lock["project"], lock["commit"], flush=True)
    return source


def build_mx(work, source):
    target = "wasm32-unknown-unknown"
    if target not in output(source, "rustup", "target", "list", "--installed").split():
        run(source, "rustup", "target", "add", target)
    packages = tomllib.loads((source / "Cargo.lock").read_text())["package"]
    version = next(p["version"] for p in packages if p["name"] == "wasm-bindgen")
    tools = work / "toolchain"
    bindgen = tools / "bin/wasm-bindgen"
    if not bindgen.exists() or output(source, bindgen, "--version") != "wasm-bindgen " + version:
        run(source, "cargo", "install", "--locked", "--root", tools,
            "--version", "=" + version, "wasm-bindgen-cli")
    env = os.environ.copy()
    env["PATH"] = str(tools / "bin") + os.pathsep + env["PATH"]
    env["CARGO_TARGET_DIR"] = str(source / "target")
    run(source, "cargo", "metadata", "--locked", "--no-deps", "--format-version=1",
        stdout=subprocess.DEVNULL, env=env)
    run(source, "sh", "tools/build-web.sh", env=env)
    web = source / "web"
    module = web / "pkg/mm2-viewer_bg.wasm"
    version_info = json.loads((web / "version.json").read_text())
    digest = hashlib.sha256(module.read_bytes()).hexdigest()
    if (module.stat().st_size != version_info["engine"] or
            not version_info["version"].endswith("-" + digest[:12])):
        raise SystemExit("The web manifest does not match the Wasm build")
    run(source, "node", "-e",
        "new WebAssembly.Module(require('node:fs').readFileSync(process.argv[1]))", module)
    print(module.name, digest)
    # The upstream Pages workflow places the play page beside fonts and images.
    site = work / "site"
    shutil.copytree(web, site, dirs_exist_ok=True)
    for folder in ("fonts", "img"):
        shutil.copytree(source / "site" / folder, site / folder, dirs_exist_ok=True)
    for notice in ("LICENSE-MIT", "LICENSE-APACHE", "assets/fonts/LICENSE-OFL.txt"):
        shutil.copy2(source / notice, site)


def stage_mt(work, source):
    # Only these web resources are served. No repository, tests, trial or disc images.
    site = work / "site"
    site.mkdir(exist_ok=True)
    for name in MT_FILES:
        src, dest = source / name, site / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dest)
    if (site / "assets/trial").exists() or not (site / "src/app/main.js").is_file():
        raise SystemExit("Unexpected OpenMTM2 site contents")


def test(project, source):
    if project == "mt":
        env = os.environ.copy()
        env.pop("OPENMTM2_STOCK", None)
        run(source, "node", "--test", "--test-concurrency=6", "tests/", env=env)
    else:
        os.environ.setdefault("CARGO_PROFILE_TEST_DEBUG", "0")
        run(source, "cargo", "test", "--locked", "-p", "mm2-formats", "-p", "mm2-course",
            "-p", "mm2-physics", "-p", "mm2-settings", "-p", "mm2-dplay")
        run(source, "cargo", "test", "--locked", "-p", "mm2-viewer", "--no-default-features", "--lib")


class LocalMX(SimpleHTTPRequestHandler):
    def end_headers(self):
        # The offline play test uses local media and does not report playtime.
        self.send_header("Content-Security-Policy", "connect-src 'self' data: blob:")
        super().end_headers()


def serve(site, port, project):
    if not (site / "index.html").is_file():
        raise SystemExit("Run prepare first")
    handler = functools.partial(LocalMX if project == "mx" else SimpleHTTPRequestHandler, directory=site)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"http://127.0.0.1:{port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=PROJECTS)
    parser.add_argument("action", choices=("fetch", "prepare", "test", "serve"))
    args = parser.parse_args()
    os.environ.setdefault("CARGO_BUILD_JOBS", "6")
    os.environ.setdefault("CARGO_INCREMENTAL", "0")
    root = ROOT / PROJECTS[args.project]
    lock = json.loads((root / "source-lock.json").read_text())
    work = root / ".work"
    source = fetch(work, lock)
    if args.action == "test":
        test(args.project, source)
    if args.action == "prepare":
        if args.project == "mx":
            build_mx(work, source)
        else:
            stage_mt(work, source)
    if args.action == "serve":
        serve(work / "site", lock["port"], args.project)


if __name__ == "__main__":
    main()
