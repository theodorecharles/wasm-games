"""Check both Midtown worktrees and owner directories without modifying them."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PROC = re.compile(r"^(\S+)\s+PROC PUBLIC\b")
PUBLIC = re.compile(r"^PUBLIC\s+(\S+)")
COMMENT = re.compile(r"\s*//\s+(\S+)")


def git(root, *args):
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", root, *args],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )


def mm1_symbols(repo, output):
    """Map assembly exports to explicit C++ import annotations, without guessing."""
    root = repo / "code/midtown"
    imports = {}
    for path in sorted(root.rglob("*")):
        if path.suffix not in {".h", ".cpp", ".inl", ".hpp"}:
            continue
        prev = ""
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            comment = COMMENT.match(prev)
            if comment and "ARTS_IMPORT" in line:
                imports.setdefault(comment[1], []).append(f"{path.relative_to(repo)}:{number}")
            prev = line

    rows = []
    with (root / "game.asm").open(errors="replace") as source:
        for number, line in enumerate(source, 1):
            procedure = PROC.match(line)
            match = procedure or PUBLIC.match(line)
            if match:
                kind = "procedure" if procedure else "public-symbol"
                rows.append((kind, number, match[1], ",".join(imports.get(match[1], []))))

    if output:
        with output.open("w", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(["kind", "assemblyLine", "symbol", "importLocations"])
            writer.writerows(rows)
    return {
        "publicProcedures": sum(row[0] == "procedure" for row in rows),
        "otherPublicSymbols": sum(row[0] == "public-symbol" for row in rows),
        "matchedImportAnnotations": sum(bool(row[3]) for row in rows),
    }


def owner_files(directory):
    files = []
    if directory.is_dir():
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            files.append({
                "name": str(path.relative_to(directory)), "bytes": path.stat().st_size,
                "sha256": digest.hexdigest(),
            })
    return files


def mm2_subsystems(repo):
    """Count direct dependencies and empty translation units by source folder.

    A non-empty file without these markers still needs a real compile/link
    check before it can be considered portable.
    """
    result = {}
    for path in sorted((repo / "src").rglob("*")):
        if path.suffix not in {".cpp", ".h", ".hpp", ".inl"}:
            continue
        group = path.relative_to(repo / "src").parent
        tally = result.setdefault(str(group), {
            "files": 0, "cppFiles": 0, "includeOnlyCpp": 0, "directWindowsOrHookReferences": 0,
        })
        # Strip documentation so old addresses in comments cannot count as code.
        text = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(errors="replace"), flags=re.S)
        tally["files"] += 1
        if path.suffix == ".cpp":
            tally["cppFiles"] += 1
            if re.fullmatch(r"(?:\s*#include [^\n]+)*\s*", text):
                tally["includeOnlyCpp"] += 1
        if re.search(r'^\s*#\s*include\s*[<"](?:hooking|minwin|windows)\.h[>"]|'
                     r'\b(?:auto_hook|extern_var|hook::|mem::hook)\b', text, re.M | re.I):
            tally["directWindowsOrHookReferences"] += 1
    return result


def check(game, sources, data_root, symbols):
    config = json.loads((game / "game.json").read_text())
    spec, = json.loads((game / "sources.json").read_text())["repositories"]
    folder = Path(spec["repository"]).stem
    repo = sources / folder
    owner = data_root / config["data"]["relativePath"]
    result = {
        "id": config["id"], "repository": folder, "pin": spec["commit"],
        "worktree": "absent", "ownerFiles": owner_files(owner),
    }
    if not (repo / ".git").exists():
        return result
    head = git(repo, "rev-parse", "--verify", "HEAD")
    result["head"] = head.stdout.strip()
    if head.returncode or result["head"] != spec["commit"]:
        result["worktree"] = "unresolved-or-wrong-pin"
    elif git(repo, "diff", "--quiet", "--no-ext-diff", "HEAD", "--").returncode:
        result["worktree"] = "modified-or-incomplete"
    else:
        result["worktree"] = "matches-pin"
        if config["id"] == "midtown-madness":
            result["assembly"] = mm1_symbols(repo, symbols)
        else:
            result["windowsLoader"] = (repo / "loader/OpenMM2.cpp").is_file()
            result["archiveReader"] = (repo / "src/zipfile/zipfile.cpp").is_file()
            result["subsystems"] = mm2_subsystems(repo)
            result["sourceWasmTargets"] = [
                str(p.relative_to(repo)) for p in sorted(repo.rglob("CMakeLists.txt"))
                if re.search(r"\b(?:EMSCRIPTEN|emcc|wasm32)\b", p.read_text(), re.I)
            ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", required=True, type=Path, help="Parent of the two pinned source checkouts")
    parser.add_argument("--data-root", type=Path, default=Path(os.getenv("WASM_GAME_DATA_ROOT", Path.home() / "wasm-game-data")))
    parser.add_argument("--symbols", type=Path, help="Optional local TSV of Open1560 public assembly symbols")
    args = parser.parse_args()
    games = json.loads((PROJECT / "engine.json").read_text())["games"]
    results = [check(PROJECT / "games" / game, args.sources, args.data_root, args.symbols) for game in games]
    print(json.dumps(results, indent=2))
    # A clean result only proves that both pins and some data are present.
    return 0 if all(r["worktree"] == "matches-pin" and r["ownerFiles"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
