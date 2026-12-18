#!/usr/bin/env python3
"""Prepare trusted Episode One, Lost Coast or Portal recordings for the local Source harness."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import resource
import subprocess
import sys
import tarfile
import tempfile
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
PARSER = "1774b5c1097e31c5baff9dd0d824f725acba75f5"
TARBALL = "20846385b6535261ff30e31cb3d5911a565f358f1e4c120f2da4dd6814388eb1"
REFERENCE = "04b790ec5e2ec206316e4551f56d8d4e7fa1c31df9faaa04816ba1d0303f776f"
LIST = "9c7ca651768e8dcf1c2da7fc1b9cc070fbda27f11157c98b695ca3b11c46b3de"


def check_file(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Wrong input checksum for {path.name}")


def replace(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Unexpected parser source in {path.name}")
    path.write_text(text.replace(before, after))


def prepare_parser(dependency, scratch, *, coast=False, converter_source="convert.cpp"):
    """Patch a throwaway copy. There are no parser or protocol changes in the game."""
    check_file(dependency, TARBALL)
    with tarfile.open(dependency, "r:gz") as tar:
        tar.extractall(scratch, filter="data")
    root = scratch / f"demogobbler-{PARSER}"
    src = root / "src"
    # Both recordings use protocol 7, but E3 still has four-bit table IDs.
    if not coast:
        replace(src / "version_utils.c", "version->svc_update_stringtable_table_id_bits = 4;",
                "version->svc_update_stringtable_table_id_bits = version->network_protocol == 7 ? 5 : 4;")
    replace(src / "parser_netmessages.c", "args.user_data_fixed_size = ptr->user_data_size;",
            "args.user_data_fixed_size = ptr->user_data_fixed_size;")
    replace(src / "parser_stringtables.c", "value->userdata_length = dg_bitstream_read_uint(&args->stream, 14);",
            "value->userdata_length = dg_bitstream_read_uint(&args->stream, "
            "args->demver_data->network_protocol == 7 ? 12 : 14);")
    entities = src / "parser_packetentities.c"
    # Protocol 7 records gaps in object and property indices with a unary
    # prefix, followed by that many low bits. The later reader uses UBitVar.
    prefix = "static void parse_props_old("
    replace(entities, prefix, """static unsigned ep1_gap(dg_bitstream *stream) {
  unsigned n = 0;
  while (!dg_bitstream_read_bit(stream) && !stream->overflow) {
    if (++n > 14) { stream->overflow = true; return 0; }
  }
  return ((1u << n) - 1) + (n ? dg_bitstream_read_uint(stream, n) : 0);
}

""" + prefix)
    for stream, version in [("state->stream", "state"), ("&stream", "args")]:
        reader = f"dg_bitstream_read_ubitvar({stream})"
        replace(entities, reader, f"({version}->demver_data->network_protocol == 7 "
                f"? ep1_gap({stream}) : {reader})")
    # Report the exact end of each property group. Several transient effects
    # can share a bitstream. Only the last one may reach the end of that stream.
    replace(root / "include/demogobbler/stringtable_types.h",
            "const struct dg_bitstream* stream;", "struct dg_bitstream* stream;")
    replace(entities, "\n  parse_props(&state);\n", """
  parse_props(&state);
  if (state.error || stream.overflow) {
    result.error = true;
    result.error_message = state.error ? state.error_message : "Incomplete property group";
  } else {
    *args->stream = stream;
  }
""")
    replace(entities, 'state.error = true;\n      state.error_message = "Illegal entity index";',
            'result.error = true;\n      result.error_message = "Illegal entity index";')
    build = scratch / "build"
    subprocess.run(["cmake", "-DCMAKE_BUILD_TYPE=Release", "-DDEMOGOBBLER_TEST=OFF",
                    "-DDEMOGOBBLER_BENCH=OFF", "-S", root, "-B", build], check=True)
    subprocess.run(["cmake", "--build", build, "--target", "demogobbler", "-j", "4"], check=True)
    converter = scratch / "convert"
    subprocess.run(["c++", "-std=c++17", "-O2", "-I", root / "include", HERE / converter_source,
                    build / "src/libdemogobbler.a", "-o", converter], check=True)
    return converter


def inputs(folder, listing):
    check_file(listing, LIST)
    rows = []
    for line in listing.read_text().splitlines():
        if not line or line.startswith(";"):
            continue
        path, crc = line.rsplit(" ", 1)
        name = PureWindowsPath(path).name
        if name == "ep1_ending.sav":  # The archived save is separate from the demo sequence.
            continue
        file = folder / name
        if not name.endswith(".dem"):
            raise ValueError(f"Unexpected entry {name}")
        if file.exists():
            if file.stat().st_size > 32 * 1024 * 1024 or zlib.crc32(file.read_bytes()) != int(crc, 16):
                raise ValueError(f"Input size or CRC mismatch for {name}")
        rows.append({"name": name, "crc32": crc, "present": file.exists()})
    if len(rows) != 44 or not any(row["present"] for row in rows):
        raise ValueError("Expected the 44-entry list and at least one original recording")
    # The SFV lists the city before the Citadel. The hospital route passes
    # through 02b before 02a. Use the order of maps in the actual run.
    return rows[25:] + rows[:12] + rows[17:20] + rows[12:17] + rows[20:25]


def limit_import():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (1200 << 20, 1200 << 20))


def import_coast(argv):
    parser = argparse.ArgumentParser(prog="import.py --lostcoast",
                                     description="Convert the local Lost Coast E3 demo.")
    parser.add_argument("install", type=Path, help="lostcoast folder from the installed Half-Life 2")
    parser.add_argument("reference", type=Path, help="short local Lost Coast recording from this build")
    parser.add_argument("dependency", type=Path, help="pinned demogobbler .tar.gz")
    parser.add_argument("output", type=Path, help="unused private folder outside the checkout")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.exists() or output.is_relative_to(HERE.parents[2]):
        parser.error("Choose an unused output path outside the worktree")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        scratch = Path(temp)
        helper = HERE / "lostcoast.mjs"
        subprocess.run(["node", helper, "extract", args.install, args.reference, scratch], check=True)
        tool = prepare_parser(args.dependency, scratch, coast=True)
        stage = scratch / "converted"
        stage.mkdir()
        dest = stage / "e3_lc_2005_smooth.dem"
        subprocess.run([tool, scratch / "source.dem", scratch / "tables.dem", dest],
                       check=True, timeout=30, preexec_fn=limit_import)
        subprocess.run(["node", helper, "verify", dest], check=True)
        stage.rename(output)


# Original inbounds run, archived as 25 recordings. A save/load starts a
# second recording on the same map. The escape maps belong at the end.
PORTAL_ARCHIVE = "5fcd660ffb8f089c3c566949bb3f2bbfe570acaf3f920175f86fbeeb39504a6f"


def portal_route():
    maps = [f"testchmb_a_{i:02}" for i in range(16) if i != 12] + [f"escape_{i:02}" for i in range(3)]
    parts = {"testchmb_a_02": 2, "testchmb_a_10": 2, "testchmb_a_11": 2, "escape_01": 2, "escape_02": 4}
    return [name + (f"_{i}" if i else "") + ".dem" for name in maps for i in range(parts.get(name, 1))]


def import_portal(argv):
    parser = argparse.ArgumentParser(prog="import.py --portal", description="Prepare the Portal inbounds run.")
    parser.add_argument("archive", type=Path, help="original 19.59.94.zip")
    parser.add_argument("dependency", type=Path, help="pinned demogobbler .tar.gz")
    parser.add_argument("output", type=Path, help="new private folder outside the checkout")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.exists() or output.is_relative_to(HERE.parents[2]):
        parser.error("Choose an unused output path outside the worktree")
    os.umask(0o077)
    check_file(args.archive, PORTAL_ARCHIVE)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp, zipfile.ZipFile(args.archive) as archive:
        scratch = Path(temp)
        tool = prepare_parser(args.dependency, scratch, converter_source="portal.cpp")
        stage = scratch / "prepared"
        stage.mkdir()
        original = scratch / "original.dem"
        rows = []
        for name in portal_route():
            original.write_bytes(archive.read("Demos/" + name))
            dest = stage / name
            subprocess.run([tool, original, dest], check=True, timeout=30, preexec_fn=limit_import)
            rows.append({"name": name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})
        (stage / "recordings.json").write_text(json.dumps(rows, indent=2) + "\n")
        subprocess.run(["node", HERE / "portal.mjs", stage], check=True)
        stage.rename(output)


def main():
    if sys.argv[1:2] == ["--portal"]:
        return import_portal(sys.argv[2:])
    if sys.argv[1:2] == ["--lostcoast"]:
        return import_coast(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", type=Path, help="flat folder with the original .dem files")
    parser.add_argument("listing", type=Path, help="original ep1dq_demos_35m31s.sfv")
    parser.add_argument("reference", type=Path, help="scr3.dem from the archive's credit sequence")
    parser.add_argument("dependency", type=Path, help="pinned demogobbler .tar.gz")
    parser.add_argument("output", type=Path, help="new private folder outside the checkout")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or output.is_relative_to(HERE.parents[2]):
        parser.error("Choose an unused output path outside the worktree")
    os.umask(0o077)
    check_file(args.reference, REFERENCE)
    rows = inputs(args.recordings, args.listing)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        scratch = Path(temp)
        tool = prepare_parser(args.dependency, scratch)
        stage = scratch / "converted"
        stage.mkdir()
        for row in rows:
            name = row["name"]
            if not row["present"]:
                print("Missing", name)
                continue
            dest = stage / name
            subprocess.run([tool, args.recordings / name, args.reference, dest],
                           check=True, timeout=30, preexec_fn=limit_import)
            row["sha256"] = hashlib.sha256(dest.read_bytes()).hexdigest()
        (stage / "recordings.json").write_text(json.dumps(rows, indent=2) + "\n")
        subprocess.run(["node", HERE / "playlist.mjs", stage], check=True)
        stage.rename(output)


if __name__ == "__main__":
    main()
