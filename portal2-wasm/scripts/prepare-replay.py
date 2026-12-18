#!/usr/bin/env python3
"""Prepare a pinned Portal 2 solo recording for the local Chrome campaign test."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ARCHIVE = "55e37727a9d973eb01dc64bcf91e864de3977d7cdb71c0803245422d4c611dc0"
PREFIX = "2026-10-01_12-27-33/fullgame_1-20-47-867"
TOOLS = HERE.parents[1] / "source-wasm/scripts/episode-demos/import.py"


def camera_and_inputs(data):
    """Compare the recorded camera, tick clock and user inputs independent of the converter."""
    if data[:8] != b'HL2DEMO\0' or struct.unpack_from("<ii", data, 8) != (4, 2001):
        raise ValueError("Expected Portal 2 demo 4/2001")
    pos = 1072
    while pos < len(data):
        start = pos
        kind = data[pos]
        if kind == 7:
            return
        tick = struct.unpack_from('<i', data, pos+1)[0]
        pos += 6
        if kind in (1, 2):
            pos += 160
            if kind == 2 and tick >= 0:
                yield data[start:pos]
        elif kind in (5, 8):
            pos += 4
        elif kind not in (3, 4, 6, 9):
            raise ValueError("Unknown demo record")
        if kind != 3:
            length = struct.unpack_from('<I', data, pos)[0]
            pos += 4 + length
        if kind == 5:
            yield data[start:pos]
    raise ValueError("Missing stop record")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dependency", type=Path, help="pinned demogobbler archive")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or output.is_relative_to(HERE.parents[1]):
        parser.error("Choose a new private output folder outside the worktree")
    os.umask(0o077)
    helper = runpy.run_path(str(TOOLS))
    helper["check_file"](args.archive, ARCHIVE)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp, zipfile.ZipFile(args.archive) as archive:
        scratch = Path(temp)
        tool = helper["prepare_parser"](args.dependency, scratch, converter_source=HERE / "prepare-replay.cpp")
        target = scratch / "prepared"
        target.mkdir()
        rows = []
        original = scratch / "input.dem"
        for index in range(1, 108):
            source = PREFIX + ("" if index == 1 else f"_{index}") + ".dem"
            original.write_bytes(archive.read(source))
            dest = target / f"solo-{index:03d}.dem"
            result = subprocess.run([tool, original, dest], capture_output=True, check=True,
                                    text=True, timeout=30, preexec_fn=helper["limit_import"])
            name, ticks, packets, inputs, tail, removed = result.stdout.split()
            data = dest.read_bytes()
            if list(camera_and_inputs(original.read_bytes())) != list(camera_and_inputs(data)):
                raise ValueError(f"Recorded movement changed in {source}")
            rows.append(dict(file=dest.name, map=name, ticks=int(ticks), packets=int(packets),
                             inputs=int(inputs), sha256=hashlib.sha256(data).hexdigest()))
        if len({r['map'] for r in rows}) != 62 or sum(r['inputs'] for r in rows) != 286863:
            raise ValueError("Incomplete campaign recording")
        (target / 'recordings.json').write_text(json.dumps(rows, indent=2) + '\n')
        target.rename(output)
        print("Verified camera frames and inputs for", len(rows), "recordings on 62 campaign maps")


if __name__ == '__main__':
    main()
