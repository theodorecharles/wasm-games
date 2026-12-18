"""Convert the pinned English Windows STRINGTABLE resources to a C++ table."""
import json
from pathlib import Path
import re
import sys


def resource_strings(root, group, name):
    header = (root / group / (name + ".h")).read_text(encoding="cp1252")
    ids = dict(re.findall(r"^#define[ \t]+(\w+)[ \t]+(\d+)\b", header, re.MULTILINE))
    rc = (root / group / "Lang" / "EN" / (name + ".rc")).read_text(encoding="cp1252")
    blocks = re.findall(r"^STRINGTABLE[^\n]*\n\s*BEGIN\s*\n(.*?)^END\s*$",
                        rc, re.MULTILINE | re.DOTALL)
    if not blocks:
        raise ValueError(f"No STRINGTABLE blocks in {name}")
    entry = re.compile(r'\s*(\w+)\s+"((?:[^"\n]|"")*)"[ \t]*(?:\n|$)')
    for block in blocks:
        pos = 0
        while block[pos:].strip():
            match = entry.match(block, pos)
            if not match:
                raise ValueError(f"Unrecognized resource in {name} near {block[pos:pos+60]!r}")
            symbol, raw = match.groups()
            yield int(ids[symbol]), raw.replace('""', '"').replace(r"\n", "\n")
            pos = match.end()


def generate(root, dest):
    strings = {}
    for group, name in (("Shared", "ClientResShared"), ("TO2", "ClientRes")):
        for number, value in resource_strings(root, group, name):
            if number in strings and strings[number] != value:
                raise ValueError(f"Conflicting resource {number}")
            strings[number] = value
    with dest.open("w", encoding="utf-8") as output:
        print("struct CresString { int id; const char *s; };", file=output)
        print("static const CresString kCresStrings[] = {", file=output)
        for number, value in sorted(strings.items()):
            print("    { %d, %s }," % (number, json.dumps(value, ensure_ascii=False)), file=output)
        print("    { 0, 0 }\n};", file=output)


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
