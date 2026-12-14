#!/usr/bin/env python3
"""Prepare private, read-only install media outside the repository and public web root."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import zipfile

ROOT = Path(__file__).resolve().parents[3]


def data_track(archive, dest):
    with zipfile.ZipFile(archive) as disc:
        cue = next(p for p in disc.namelist() if p.lower().endswith(".cue"))
        if b"TRACK 01 MODE1/2352" not in disc.read(cue):
            raise ValueError("Expected a Mode 1 data track")
        first = next(p for p in disc.namelist() if p.lower().endswith(".bin"))
        with disc.open(first) as f, dest.open("xb") as out:
            while batch := f.read(2352 * 512):
                if len(batch) % 2352:
                    raise ValueError("Truncated data track")
                out.write(b"".join(batch[i + 16:i + 2064] for i in range(0, len(batch), 2352)))
    with dest.open("rb") as f:
        f.seek(16 * 2048 + 1)
        if f.read(5) != b"CD001":
            raise ValueError("Expected ISO 9660")


def prepare(output, discs, moto):
    if output.resolve().is_relative_to(ROOT):
        raise ValueError("Choose private storage outside the repository")
    output.mkdir(parents=True, exist_ok=True)
    inventory = {}

    def add(key, name, file):
        with file.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        inventory.setdefault(key, []).append(dict(
            name=name, path=file.relative_to(output).as_posix(), bytes=file.stat().st_size, sha256=digest))

    for key, name in (("mx1", "Motocross Madness (USA) (En,Fr,De)"), ("mx2", "Motocross Madness 2 (USA)"),
                      ("mt1", "Monster Truck Madness (USA)"), ("mt2", "Monster Truck Madness 2 (USA)")):
        dest = output / (key + ".iso")
        data_track(discs / (name + ".zip"), dest)
        add(key, dest.name, dest)
    package = runpy.run_path(str(ROOT / "moto-racer-wasm/scripts/serve-local.py"))["package"]
    files, encoded = package(moto / "web/site", moto / "game")
    entries = json.loads(encoded)
    for index, entry in enumerate(entries):
        src = files[entry["url"]]
        dest = output / f"mr-{index}.bin"
        # The release directory lives on the same disk as the existing install.
        os.link(src, dest)
        add("mr", entry["name"], dest)
    for index, name in enumerate(("motoracer.js", "motoracer.wasm"), start=len(entries)):
        dest = output / f"mr-{index}.bin"
        os.link(moto / "web/site" / name, dest)
        add("mr", name, dest)
    (output / "library.json").write_text(json.dumps(inventory, separators=(",", ":")))
    print({key: sum(f["bytes"] for f in items) for key, items in inventory.items()})


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("output", "discs", "moto"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    prepare(args.output.resolve(), args.discs.resolve(), args.moto.resolve())
