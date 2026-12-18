"""Recover the remaining constructor-free Open1560 data definitions.

AIMAP and MMCURRPLAYER also occupy BSS, but are constructed and destroyed
by slots 19 and 110 of the CRT inventory. They are not plain zero storage.
"""
from hashlib import sha256
import re
import struct


_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _position_flag(source: str) -> str:
    # ARTS_STANDALONE uses a one-byte bool for b32, while the original
    # position routines use full dword loads and stores.
    old = "ARTS_IMPORT extern b32 DontClearPositions;"
    if source.count(old) != 1:
        raise ValueError("Unexpected DontClearPositions declaration")
    return source.replace(old, "ARTS_IMPORT extern i32 DontClearPositions;")


PORTS = {
    "mmcity/positions.h": ("3a389d659f4dc81023a75ced803412c715601b4e9da7a5e9c3d0d680f5671a9f", _position_flag),
}

_BSS = {
    "BangerProjectile": "3PAVmmBangerData@@A",
    "DontClearPositions": "3HA",
    "EggFriction": "3MA",
    "IsSnowing": "3HA",
    "LocPlayerName": "3PADA",
    "MakeTableStats": "3PAVStream@@A",
    "TexBytesPaged": "3HA",
    "TexsPaged": "3HA",
    "TextureSuffix": "3PADA",
    "mmBangerDataManager::Instance": "1PAV1@A",
    "mmBangerManager::Instance": "1PAV1@A",
    "mmShardManager::NumInstances": "1HA",
}


def _data(assembly: str, name: str, suffix: str) -> str:
    symbol = "?" + "@".join(reversed(name.split("::"))) + "@@" + suffix
    prefix = f"\nPUBLIC {symbol}\n{symbol} "
    start = assembly.find(prefix)
    if start < 0:
        raise ValueError(f"Missing Open1560 data label {name}")
    start += len(prefix)
    return assembly[start:assembly.index("\n\n", start)]


def _floats(source: str, count: int) -> list[str]:
    values = source.splitlines()
    if len(values) != count:
        raise ValueError("Unexpected Open1560 float count")
    result = []
    for line in values:
        word = re.fullmatch(r"\s*dd 0([0-9A-F]{8})r", line)
        if not word:
            raise ValueError("Expected a MASM real4 literal")
        value, = struct.unpack(">f", bytes.fromhex(word[1]))
        result.append(value.hex() + "f")
    return result


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _PIN:
        raise ValueError("Unexpected Open1560 constants source")
    lines = [_HEADERS]
    # Match the standalone type declared by the supplied interface.cpp.
    # This is independent BSS, outside any packed class or stored record.
    if _data(assembly, "JoinViaZone", "3HA") != "dd ?":
        raise ValueError("Unexpected launch flag storage")
    lines.append("b32 JoinViaZone = false;")
    # The window helpers own their OS actions. Only their two current
    # handle slots are stored here, matching the original zeroed BSS.
    for name in ("sym_705990", "sym_6A6EC0", "sym_7058B4"):
        if assembly.count(f"\n{name} dd ?\n") != 1:
            raise ValueError("Unexpected watcher storage " + name)
        lines.append(f'extern "C" {{ void* volatile {name} = nullptr; }}')
    for name, suffix in _BSS.items():
        storage = _data(assembly, name, suffix)
        array = name == "LocPlayerName"
        if storage != ("db 20 dup (?)" if array else "dd ?"):
            raise ValueError(f"Unexpected storage for {name}")
        owner, _, member = name.partition("::")
        if member:
            # Protected members must be defined in their own class scope.
            ctype = owner + "*" if member == "Instance" else "i32"
        else:
            ctype = f"decltype({name})"
            lines.append(f"static_assert(sizeof({name}) == {20 if array else 4});")
        lines.append(f"{ctype} {name} {{}};")
    scale, = _floats(_data(assembly, "BoneScale", "3MA"), 1)
    quad = _floats(_data(assembly, "agiMeshSet::DefaultQuad", "2PAUagiMeshCardVertex@@A"), 16)
    lines.extend([f"f32 BoneScale = {scale};", "agiMeshCardVertex agiMeshSet::DefaultQuad[4] {"])
    for i in range(0, 16, 4):
        lines.append("    {" + ", ".join(quad[i:i+4]) + "},")
    lines.append("};")
    return "\n".join(lines) + "\n"


_HEADERS = '''// Generated from the pinned Open1560 assembly and class declarations.
#include <cfloat>
#include "agi/texdef.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshrend.h"
#include "agiworld/texsort.h"
#include "mmbangers/banger.h"
#include "mmbangers/data.h"
#include "mmcar/carsimcheap.h"
#include "mmcar/shard.h"
#include "mmcity/cullcity.h"
#include "mmcity/positions.h"
#include "mmdyna/bndtmpl2.h"
#include "mmgame/game.h"
#include <cstddef>
#include <limits>

static_assert(sizeof(void*) == 4 && sizeof(i32) == 4);
static_assert(sizeof(f32) == 4 && std::numeric_limits<f32>::is_iec559);
static_assert(sizeof(agiMeshCardVertex) == 16 && offsetof(agiMeshCardVertex, tu) == 8);
static_assert(sizeof(agiMeshSet::DefaultQuad) == 64);
'''
