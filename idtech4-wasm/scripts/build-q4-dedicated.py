#!/usr/bin/env python3
"""Build the pinned Linux x64 OpenQ4 server and MP module offline.

Usage: python3 -B scripts/build-q4-dedicated.py OUTPUT [--jobs 1|2]
Requires the prepared IDTECH4_WORK_ROOT (default .work), Python 3.11+,
the local Meson environment, Clang, GNU binutils, Ninja and patch.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LOCK = "a3df47379e909b8756fe4c9648632d833aaf37ce80881d75a01f939cb6123cb6"
EPOCH = 1797035170
ENGINE_PARTS = ("meson.build", "meson_options.txt", "src", "content", "subprojects", "tools/build")
ENGINE_TREE = "b62c17063c4ed97667397ea01d11440c2ef212f79c377946ef1cfd667359d616"
GAME_TREE = "412b9901f78eb9b1232a4339aaf870b3754cd435f9a961f6809c6c188b4b6e8b"
PROGRAMS = ("openQ4-ded_x64", "baseoq4/game-mp_x64.so")
# Delta, unmodified file and postimage. Apply each only to the private mirror.
PATCHES = {
    "prebuilt-linux.patch": (
        "meson.build",
        "b2e3f9b2805d6e07a78aa18b80fcd652eb17e32333fcd365994690d8d6bb9d3f",
        "05b2c8ac713f44da67f93d9d5a4f007ab9c2ab81ff8647c7218445b087592f04",
        "48d852c02978845cd59ffe83e20a536dd57f139d8a305dd9d363bb06ca75e9ad",
    ),
    "roster.patch": (
        "src/framework/async/AsyncServer.cpp",
        "e327c2c3cbf91b5d7c74d850b3ee921c9e059152185eb354a88288e8e079768e",
        "b4c8fdaa161f7ceb45fb8a5be92f7231e70629b86c722f84589d6b9289d94928",
        "da0914cebe0835208d5a2b9c88f7fea47dc00714fe9ae302432f66a6a6696fef",
    ),
    "reliable-MsgChannel-h.patch": (
        "src/framework/async/MsgChannel.h",
        "f70cc30e0e2de7fbe323c37ad33439e0d21c1538e05169c0d1b1f70d81f07264",
        "22af3c352d331eb03e07d4f7459d90d5d368d50ffa4bec54734619de4c4b1936",
        "d7af434ace542cc2d6e22c2d729d13a7198025f578fe60e94b598d61c1a2a619",
    ),
    "reliable-MsgChannel-cpp.patch": (
        "src/framework/async/MsgChannel.cpp",
        "94b3cc7d2c2c556e9e54d922660d265a5cb16d180d97486050c4448838e9d054",
        "1451ce70d02fb4aca46f2ec27c53adcc8de7145f8c97015776bd924d0330e111",
        "7886ba228cebd00b6e9f5f34cc6c5982b140f3ba4893e0bf921ef072b90a531c",
    ),
    "reliable-AsyncServer-cpp.patch": (
        "src/framework/async/AsyncServer.cpp",
        "6602a94793cf75f8e55835717c59634803b54e7ee2d18690aa52ad89ac399935",
        "da0914cebe0835208d5a2b9c88f7fea47dc00714fe9ae302432f66a6a6696fef",
        "c178077f13b2aa7265c7988a57634319c531b7447392065110b61dee870c23c5",
    ),
}


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), f"Expected a regular file: {path}")
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify(path, expected):
    require(digest(path) == expected, f"SHA-256 mismatch: {path}")


def tree_digest(root, parts):
    # Include the prepared source edits, which a Git revision alone cannot pin.
    result = hashlib.sha256()
    for name in parts:
        part = root / name
        require(not part.is_symlink(), f"Unexpected symlink: {part}")
        for path in sorted(part.rglob("*")) if part.is_dir() else (part,):
            rel = path.relative_to(root)
            if "__pycache__" in rel.parts or path.suffix == ".pyc":
                continue
            require(not path.is_symlink(), f"Unexpected symlink: {path}")
            if path.is_file():
                result.update(rel.as_posix().encode() + b"\0" + bytes.fromhex(digest(path)))
    return result.hexdigest()


def inputs(work, lock):
    engine, games = work / "openq4", work / "openq4-game"
    for path, key in ((engine, "openq4"), (games, "openq4Game")):
        revision = subprocess.check_output(
            ["git", "--no-optional-locks", "-C", path, "rev-parse", "--verify", "HEAD"], text=True)
        require(revision.strip() == lock[key]["commit"], f"Unexpected revision: {path}")
    require(tree_digest(games, ("src/game", "src/mpgame")) == GAME_TREE, "Unexpected GameLibs tree")
    packs = lock["openq4"]["runtimePacks"]
    assets = work / "openq4-assets" / packs["release"]
    for name in ("pak0.pk4", "pak1.pk4"):
        spec = packs["files"][name]
        verify(assets / name, spec["sha256"])
        require((assets / name).stat().st_size == spec["bytes"], f"Unexpected length: {name}")
    return engine, games, assets


def mirror(engine, source, env):
    # Meson populates .tmp/gamelibs_stage under its source root at configure
    # time. Use a fresh tree, including private writable copies of all engine patch
    # targets. Read the desktop metadata through a link without staging assets.
    for part in ENGINE_PARTS:
        src, dst = engine / part, source / part
        if src.is_dir():
            shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copyfile(src, dst)
    require(tree_digest(source, ENGINE_PARTS) == ENGINE_TREE, "Unexpected prepared OpenQ4 tree")
    (source / "assets").symlink_to(engine / "assets", target_is_directory=True)
    for name, (target, patch_hash, before, after) in PATCHES.items():
        patch = ROOT / "server/quake4" / name
        verify(patch, patch_hash)
        verify(source / target, before)
        subprocess.run(["patch", "--batch", "--fuzz=0", "--no-backup-if-mismatch",
                        "-p1", "-i", patch], cwd=source, env=env, check=True)
        verify(source / target, after)


def check_elf(path, module, env):
    def read(*options):
        return subprocess.check_output(["readelf", "--wide", *options, path], env=env, text=True)

    info = read("--file-header", "--dynamic", "--program-headers")
    require("ELF64" in info and "X86-64" in info and re.search(r"Type:\s+DYN", info), f"Wrong ELF: {path}")
    allowed = {"libm.so.6", "libc.so.6", "libstdc++.so.6", "libgcc_s.so.1"}
    needed = set(re.findall(r"\(NEEDED\).*?\[(.*?)\]", info))
    require(needed == allowed, f"Unexpected dependencies for {path.name}: {sorted(needed)}")
    if module:
        exports = re.findall(r"\bGLOBAL\s+DEFAULT\s+\d+\s+(\S+)", read("--dyn-syms"))
        require(exports == ["GetGameAPI"], f"Unexpected MP exports: {exports}")
    else:
        require("Requesting program interpreter: /lib64/ld-linux-x86-64.so.2" in info,
                "Unexpected program interpreter")


def build(work, output, jobs):
    lock_path = ROOT / "source-lock.json"
    verify(lock_path, LOCK)
    lock = json.loads(lock_path.read_text())
    engine, games, assets = inputs(work, lock)
    for path in (engine, games, assets):
        require(not output.is_relative_to(path.resolve()), f"Output inside a source tree: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".q4-ded-") as tmp:
        root = Path(tmp)
        source = root / "source"
        source.mkdir()
        # Preserve source-relative diagnostics for absolute GameLibs filenames.
        flags = shlex.quote(f"-ffile-prefix-map={source}=source")
        env = {
            "PATH": f"{work / 'build-tools/bin'}:/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp,
            "CC": "/usr/bin/clang", "CXX": "/usr/bin/clang++", "CFLAGS": flags, "CXXFLAGS": flags,
            "SOURCE_DATE_EPOCH": str(EPOCH), "TZ": "UTC", "LC_ALL": "C",
            "GIT_OPTIONAL_LOCKS": "0", "PYTHONDONTWRITEBYTECODE": "1", "CCACHE_DISABLE": "1",
            "OPENQ4_GAMELIBS_REPO": str(games), "OPENQ4_PREBUILT_PAK_DIR": str(assets),
        }
        mirror(engine, source, env)
        # Use only preinstalled tools and packaged dependencies. Building the
        # exact two targets avoids the default client and source pack targets.
        subprocess.run([work / "build-tools/bin/meson", "setup", "build", "source",
                        "--wrap-mode=nodownload", "-Dbuildtype=release", "-Doptimization=s",
                        "-Ddebug=false", "-Db_ndebug=true", "-Dplatform_backend=sdl3",
                        "-Dlinux_x11=auto", "-Dbuild_engine=true", "-Dbuild_games=true",
                        "-Dbuild_game_mp=true", "-Dbuild_game_sp=false", "-Dbuild_renderer_gl=false",
                        "-Dbuild_renderer_vk=false", "-Dq4wasm_client=false", "-Duse_pch=true"],
                       cwd=root, env=env, check=True)
        staged = source / ".tmp/gamelibs_stage"
        bot_file = staged / "src/mpgame/bots/Bot.cpp"
        bot_patch = ROOT / "server/quake4/bots.patch"
        verify(bot_patch, "b400e8c4d18206600e070e154f90aaccf03bac7c7eda4137be0c3b6e60a61223")
        verify(bot_file, "e613fc2c745dee4c146f79dbf76985f3b0fd9ba204a4f886e85937d4e908d726")
        require(bot_file.resolve() == bot_file and bot_file.stat().st_nlink == 1,
                "Unexpected shared bot source")
        subprocess.run(["patch", "--batch", "--fuzz=0", "--no-backup-if-mismatch",
                        "-p1", "-i", bot_patch], cwd=staged, env=env, check=True)
        verify(bot_file, "60339e79889e086b538c9f89b1f18d3d504936881934ef9cb4a5dbcadbf8dd97")
        game_file = staged / "src/mpgame/MultiplayerGame.cpp"
        game_patch = ROOT / "server/quake4/phase.patch"
        verify(game_patch, "4e8d4155dc7578ed3ae44c88eab68654c1e42e0817c180b92a79f725b03172b1")
        verify(game_file, "54e655ed67a88c1909da0205d0bb40fb45e2a944f9dcdcef27fec69ff5df793f")
        require(game_file.resolve() == game_file and game_file.stat().st_nlink == 1,
                "Unexpected shared GameLibs source")
        subprocess.run(["patch", "--batch", "--fuzz=0", "--no-backup-if-mismatch",
                        "-p1", "-i", game_patch], cwd=staged, env=env, check=True)
        verify(game_file, "973d8f38f0e364509b49ef9aae50eea5f016e90e18bfbed4dc16f93c292a85f9")
        live_patch = ROOT / "server/quake4/live-join.patch"
        verify(live_patch, "fe8c57023ba030dbc35f09aca4a3d8404a7e30d51537894cc8362866a0d3f6fb")
        subprocess.run(["patch", "--batch", "--fuzz=0", "--no-backup-if-mismatch",
                        "-p1", "-i", live_patch], cwd=staged, env=env, check=True)
        verify(game_file, "714604eecb678d0daca4cd32246a9c7a6b38d7ec273b305abd042e8d34a24edd")
        subprocess.run(["ninja", "-C", "build", "-j", str(jobs), PROGRAMS[0],
                        "stage-game-mp-x64.stamp"], cwd=root, env=env, check=True)

        stage = root / "result"
        (stage / "baseoq4").mkdir(parents=True)
        manifest = {
            "sourceLockSha256": LOCK, "sourceDateEpoch": EPOCH,
            "patches": {**{name: values[1] for name, values in PATCHES.items()},
                        "phase.patch": digest(game_patch), "bots.patch": digest(bot_patch),
                        "live-join.patch": digest(live_patch)},
            "programs": {},
        }
        for name in PROGRAMS:
            program = root / "build" / name
            check_elf(program, name == PROGRAMS[1], env)
            dest = stage / name
            shutil.copyfile(program, dest)
            dest.chmod(0o755)
            manifest["programs"][name] = {"sha256": digest(dest), "bytes": dest.stat().st_size}
        (stage / "build.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        stage.rename(output)
        print(json.dumps(manifest["programs"], sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", metavar="OUTPUT", type=Path, help="New or empty output directory")
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    require(not args.output.is_symlink() and (not args.output.exists() or
            (args.output.is_dir() and not any(args.output.iterdir()))), "OUTPUT must be new or empty")
    build(Path(os.environ.get("IDTECH4_WORK_ROOT", ROOT / ".work")).resolve(),
          args.output.resolve(), args.jobs)
