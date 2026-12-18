"""Give the pinned client import table the same data symbols as its Wasm objects."""
import argparse
from pathlib import Path
import re
import subprocess


def write_imports(nm, object_list, native_table, output):
    objects = object_list.read_text().splitlines()
    listing = subprocess.check_output([nm, "-P", "--defined-only", *objects], text=True)
    data = set()
    functions = set()
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) != 4:
            continue
        name, kind, _, _ = fields
        if kind in {"B", "C", "D", "G", "R", "S", "V"}:
            data.add(name)
        elif kind in {"T", "W"}:
            functions.add(name)

    def declare(match):
        name = match.group(1)
        if name in data and name not in functions:
            return f"extern unsigned char {name}[];"
        return match.group(0)

    table = re.sub(r"^extern void (\w+)\(void\);$", declare, native_table.read_text(),
                   flags=re.MULTILINE)
    output.write_text(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nm")
    parser.add_argument("objects", type=Path)
    parser.add_argument("native_table", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_imports(args.nm, args.objects, args.native_table, args.output)
