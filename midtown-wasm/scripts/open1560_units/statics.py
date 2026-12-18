"""Inventory Open1560's ordered static initializers and port literal globals.

Run directly with the pinned game.asm path for a TSV of every table slot.
This unit owns the literal storage. The startup coordinator in crt.py
orders the class registrations, constructor calls and dynamic expressions
without repeating the work performed here.
"""

import csv
import hashlib
import math
from pathlib import Path
import re
import struct
import sys


PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
VECTOR_SLOTS = {86, 323, *range(446, 453), 454, *range(484, 497), 532, 533, 535}
MATRIX_SLOTS = {
    376: (("hb", "TrainHermite"),),
    378: (("cb", "CatmullBasis"),),
    379: (("hb", "_Hermite"),),
    540: (("id", "Identity"), ("bb", "BezierBasis"), ("bt", "BezierTranspose")),
    541: (("hb", "HermiteBasis"), ("ht", "HermiteTranspose")),
}
OTHER_UNITS = {322, 439, 440, *range(515, 526), 534}


def _table(assembly):
    if hashlib.sha256(assembly.encode()).hexdigest() != PIN:
        raise ValueError("Expected pinned Open1560 assembly")
    first, body = assembly.split("\n___xc_a dd 0\n")
    body, _ = body.split("\n___xc_z dd 0\n")
    entries = body.splitlines()
    if len(entries) != 222 or len(set(entries)) != len(entries):
        raise ValueError("Unexpected initializer count or duplicate")
    symbols = []
    for entry in entries:
        label = re.fullmatch(r"    dd offset (_\$E[0-9]+)", entry)
        if not label:
            raise ValueError("Unexpected static initializer record")
        symbols.append(label[1])
    return first.count("\n") + 3, symbols


def _procedures(assembly):
    procedures = {}
    line, previous = 1, 0
    pattern = re.compile(r"^(\S+) PROC (?:PRIVATE|PUBLIC)\n(.*?)^\1 ENDP$", re.M | re.S)
    for proc in pattern.finditer(assembly):
        line += assembly.count("\n", previous, proc.start())
        previous = proc.start()
        procedures[proc[1]] = (line, proc[2])
    return procedures


def _number(value):
    if re.fullmatch(r"-?[0-9A-F]+[hr]", value):
        return int(value[:-1], 16)
    if re.fullmatch(r"-?[0-9]+", value):
        return int(value)
    raise ValueError(f"Expected a numeric data word, got {value!r}")


def _float(value):
    bits = _number(value)
    if not -(1 << 31) <= bits < 1 << 32:
        raise ValueError("Literal exceeds one dword")
    number, = struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))
    if not math.isfinite(number):
        raise ValueError("Unexpected non-finite vector component")
    return number.hex() + "f"


def _vectors(body):
    instructions = body.strip().splitlines()
    if not instructions or instructions.pop() != "    retn" or len(instructions) % 3 or not instructions:
        raise ValueError("Expected complete three-component stores")
    for i in range(0, len(instructions), 3):
        fields = []
        name = None
        for offset, instruction in zip(("", "+4", "+8"), instructions[i:i + 3]):
            match = re.fullmatch(r"mov dword ptr \[\?(\w+)@@3VVector3@@A(\+\d+)?\], (\S+)", instruction.strip())
            if not match or (match[2] or "") != offset or name not in (None, match[1]):
                raise ValueError("Unexpected static Vector3 store")
            name = match[1]
            fields.append(_float(match[3]))
        yield name, fields


def _matrix_data(assembly, array):
    marker = "\n?" + array + "@@3PAMA dd "
    _, tail = assembly.split(marker)
    words = tail.split("\n\n", 1)[0].split("\n    dd ")
    values = []
    for word in words:
        repeat = re.fullmatch(r"([1-9]\d?) dup \((\S+)\)", word)
        if repeat:
            values.extend([_float(repeat[2])] * int(repeat[1]))
        else:
            values.append(_float(word))
    if len(values) != 16:
        raise ValueError(f"Expected 16 components for {array}")
    return values


def _copies(body, slot):
    lines = body.splitlines()
    if lines[:2] != ["    push esi", "    push edi"] or lines[-3:] != [
            "    pop edi", "    pop esi", "    retn"]:
        raise ValueError("Unexpected matrix initializer prologue or epilogue")
    lines = lines[2:-3]
    for array, name in MATRIX_SLOTS[slot]:
        if lines[:4] != ["    mov ecx, 10h", f"    mov esi, offset ?{array}@@3PAMA",
                         f"    mov edi, offset ?{name}@@3VMatrix44@@A", "    rep movsd"]:
            raise ValueError("Expected a complete 64-byte matrix copy")
        lines = lines[4:]
        yield array, name
    if lines:
        raise ValueError("Unexpected additional matrix initializer")


def generate(assembly: str) -> str:
    _, entries = _table(assembly)
    procs = _procedures(assembly)
    lines = [
        "// Generated literal globals from the pinned GPL-3.0 Open1560 sources.",
        '#include "vector7/vector3.h"', '#include "vector7/matrix44.h"',
        '#include "agiworld/meshlight.h"', '#include "dyna7/dyna.h"', '#include "dyna7/gfx.h"',
        '#include "mmanim/boat.h"', '#include "mmanim/train.h"',
        '#include "mmcity/cullcity.h"', '#include "mmgame/game.h"',
        "#include <cstddef>", "#include <limits>",
        "static_assert(sizeof(f32) == 4 && std::numeric_limits<f32>::is_iec559);",
        "static_assert(sizeof(Vector3) == 12 && offsetof(Vector3, y) == 4 && offsetof(Vector3, z) == 8);",
        "static_assert(sizeof(Vector4) == 16 && sizeof(Matrix44) == 64);",
        "static_assert(offsetof(Matrix44, m1) == 16 && offsetof(Matrix44, m2) == 32 && offsetof(Matrix44, m3) == 48);",
    ]
    arrays = {}
    defined = set()
    storage = dict(re.findall(r"^\?(\w+)@@3V(?:Vector3|Matrix44)@@A ((?:db|dd) \d+ dup \(\?\))$", assembly, re.M))
    for entry in entries:
        slot = int(entry[3:])
        _, body = procs[entry]
        if slot in VECTOR_SLOTS:
            for name, fields in _vectors(body):
                if name in defined or storage.get(name) != "db 12 dup (?)":
                    raise ValueError(f"Invalid Vector3 storage for {name}")
                defined.add(name)
                lines.append(f"decltype({name}) {name} {{" + ", ".join(fields) + "};")
        elif slot in MATRIX_SLOTS:
            for array, name in _copies(body, slot):
                if name in defined or storage.get(name) not in ("db 64 dup (?)", "dd 16 dup (?)"):
                    raise ValueError(f"Invalid Matrix44 storage for {name}")
                defined.add(name)
                if array not in arrays:
                    arrays[array] = _matrix_data(assembly, array)
                    lines.append(f"decltype({array}) {array} {{" + ", ".join(arrays[array]) + "};")
                fields = arrays[array]
                # The source copies consecutive dwords directly to m0..m3.
                # Use the constexpr vector constructor, preserving bit patterns
                # and independent, mutable storage for each destination.
                rows = ["Vector4 {" + ", ".join(fields[i:i + 4]) + "}" for i in range(0, 16, 4)]
                lines.append(f"decltype({name}) {name} {{" + ", ".join(rows) + "};")
    if len(defined) != 58 or len(arrays) != 6:
        raise ValueError("Incomplete Open1560 constant storage")
    return "\n".join(lines) + "\n"


def _source_hints(root):
    # Existing source declarations are evidence to review, not proof of
    # inclusion, layout compatibility or linker reachability.
    hints = {}
    for path in sorted(root.glob("*/*.cpp")):
        for line_no, line in enumerate(path.read_text().splitlines(), 1):
            definition = re.match(r'^META_DEFINE(?:_CHILD)?\("(\w+)",', line)
            instance = re.match(r"^static const \w+ (\w+Inst);", line)
            if definition or instance:
                hints[(definition or instance)[1]] = f"{path.relative_to(root)}:{line_no}"
    return hints


def _symbols(body):
    matches = re.findall(r"\?[\w?@$]+|(?:sym|flt|dbl|dword|byte|asc)_[A-F0-9]+|__ftol", body)
    return " ".join(dict.fromkeys(matches))


def inventory(assembly, root):
    """Yield one row per non-null CRT record, preserving original call order."""
    table_line, entries = _table(assembly)
    procs = _procedures(assembly)
    hints = _source_hints(root)

    def location(name):
        return f"{name}:{procs[name][0]}" if name in procs else name

    for index, entry in enumerate(entries, 1):
        slot = int(entry[3:])
        _, body = procs[entry]
        helper = re.fullmatch(r"    call (sub_\w+)\n    jmp (sub_\w+)\n", body)
        cleanup, registration, init = "", "", entry
        dispose = ""
        if helper:
            init, registration = helper.groups()
            reg = re.fullmatch(r"    push offset (sub_\w+)\n    call _atexit\n    add esp, 4\n    retn\n",
                               procs[registration][1])
            if not reg:
                raise ValueError(f"Unknown exit registration for {entry}")
            cleanup = reg[1]
            dispose = procs[cleanup][1]
            body = procs[init][1]
        state, hint, parent, size, callbacks = "unported", "", "", "", ""
        if "call ??0MetaClass@@" in body:
            kind = "class registration"
            args = [line.split()[-1] for line in body.splitlines()]
            parent, declare, delete, new, raw_size, _, target, _, _ = args
            size = _number(raw_size)
            callbacks = " ".join(location(fn) for fn in (new, delete, declare))
            name = target[1:].split("MetaClass@@")[0]
            hint = hints.get(name, "")
            if hint:
                state = "review native registration"
        elif "First@HashTable" in body:
            kind = "hash chain"
        elif helper:
            kind = "cleanup only" if slot == 326 else "object lifetime"
        elif slot in VECTOR_SLOTS or slot == 534:
            kind = "literal vector"
            state = "generated storage"
        elif slot in MATRIX_SLOTS:
            kind, state = "literal matrix", "generated storage"
        elif slot == 537:
            kind, state, hint = "identity matrix", "existing constexpr", "vector7/matrix34.h:153"
        elif "offset ??_7" in body:
            kind = "metadata type"
            name = re.search(r"\[\?(\w+Inst)@@", body)[1]
            hint = hints.get(name, "")
            if hint:
                state = "review native type"
        elif slot in (375, 461):
            kind, state = "no memory writes", "no runtime stores"
        elif slot in (459, 559):
            kind = "normal packing" if slot == 459 else "CPU capabilities"
        elif slot == 515:
            kind = "object constructor"
        elif "fstp dword ptr" in body or slot == 270:
            kind = "scalar expression"
        else:
            raise ValueError(f"Unclassified initializer {entry}")
        if slot in OTHER_UNITS:
            state = "other unit"
        yield {
            "order": index, "tableLine": table_line + index - 1, "entry": location(entry),
            "kind": kind, "status": state, "initializer": location(init),
            "registration": location(registration), "cleanup": location(cleanup),
            "classBytes": size, "parent": parent, "newDeleteDeclare": callbacks,
            "initSymbols": _symbols(body), "cleanupSymbols": _symbols(dispose), "sourceHint": hint,
        }


def main(path):
    rows = list(inventory(path.read_bytes().decode(), path.parent))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: statics.py /path/to/code/midtown/game.asm")
    main(Path(sys.argv[1]))
