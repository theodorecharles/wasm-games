"""Reflection only for the five Open1560 engine and car sound classes.

Keep their existing external constructors and destructors. The standalone
asNode is smaller than the original debug node, including in the embedded
engine objects. Reflect the current C++ offsets after checking the original
field names, types, registration order and nested object boundaries.
"""

import re

if __package__:
    from .statics import _number, _procedures, _table
else:
    from statics import _number, _procedures, _table


# CRT slot, original size, pinned header hash, members in storage order.
# Offsets refer to the supplied source layout with 0x20-byte asNode.
LAYOUT = {
    "mmOpponentCarAudio": (46, 0xE0, "da634aa2c15079ae73500905a91cfadfd57e5b8ea279ab7eccf220517f61cef0", (
        (0x68, "EngineAudioOpponent", "m_EngineAudio"),
        (0xDC, "u8", "m_bFlags"),
    )),
    "mmPlayerCarAudio": (55, 0x100, "93e037407d9463ccf275dfd58e86f7c02ead31f5f918bb6ae6a6fb795da7358c", (
        (0x28, "EngineAudio", "m_EngineAudio"),
        (0xCE, "u8", "m_bFlags"),
        (0xE4, "f32", "m_fHornVolume"),
        (0xFC, "char*", "m_pcHornWaveName"),
    )),
    "mmNetworkCarAudio": (58, 0xD4, "8a4b593ba1ae9624646064aef0c4a9b03b59a86a099716749fca9f8360494eaf", (
        (0x50, "f32", "m_fHornVolume"),
        (0x63, "u8", "m_bFlags"),
        (0x70, "EngineAudioOpponent", "m_EngineAudio"),
    )),
    "EngineAudioOpponent": (59, 0x54, "042eb25f7717dda1b488dfaad263871503ababb4178d773c7fe367681dbe46f5", (
        (0x20, "f32", "m_fVolumeMultiplier"),
        (0x24, "f32", "m_fPitchMultiplier"),
        (0x2C, "f32", "m_fMinPitch"),
        (0x30, "f32", "m_fMinVolume"),
        (0x34, "f32", "m_fMaxPitch"),
        (0x38, "f32", "m_fMaxVolume"),
        (0x48, "i16", "m_iSoundIndex"),
        (0x4C, "char*", "m_pcEngineWave"),
    )),
    "EngineAudio": (60, 0x90, "68b60b10aebb38da5868e34c2af0ca8dcf09a6e58ebbad88e7f94712c2b9f5b0", (
        (0x20, "f32", "m_fVolumeMultiplier[2]"),
        (0x28, "f32", "m_fPitchMultiplier[2]"),
        (0x3C, "f32", "m_fMinPitch[2]"),
        (0x44, "f32", "m_fMinVolume[2]"),
        (0x4C, "f32", "m_fMaxPitch[2]"),
        (0x54, "f32", "m_fMaxVolume[2]"),
        (0x6C, "f32", "m_fClutchVolume"),
        (0x84, "char*", "m_pcHighRpmWave"),
        (0x88, "char*", "m_pcLowRpmWave"),
        (0x8C, "char*", "m_pcClutchWave"),
    )),
}

TYPES = {"Float": "f32", "SignedShort": "i16", "UnsignedChar": "u8", "String": "char*"}
SIZES = {**{name: info[1] for name, info in LAYOUT.items()}, "f32": 4, "i32": 4, "char*": 4, "i16": 2, "u8": 1}
HEADERS = {name: f"mmcar/{name.removeprefix('mm').lower()}.h" for name in LAYOUT}


# Nonserialized state accessed by the corresponding car update methods.
RUNTIME = {
    "EngineAudio": (
        (0x30, "f32", "MaxRPM"),
        (0x34, "f32", "PreviousRPM"),
        (0x38, "f32", "field_38"),
        (0x5C, "f32", "DefaultMinVolume[2]"),
        (0x64, "f32", "DefaultMaxVolume[2]"),
        (0x70, "i16", "Gear"),
        (0x72, "i16", "PreviousGear"),
        (0x74, "i32", "Echo"),
        (0x78, "AudSound*", "RpmSounds[2]"),
        (0x80, "AudSound*", "Clutch"),
    ),
    "mmPlayerCarAudio": (
        (0x20, "mmSurfaceAudio*", "Surface"),
        (0x24, "mmImpactAudio*", "Impact"),
        (0xBC, "mmCarSim*", "Car"),
        (0xC0, "i16", "Echo"),
        (0xC4, "i32", "SirenMode"),
        (0xC8, "i32", "PreviousSirenMode"),
        (0xCC, "i16", "SirenPhase"),
        (0xD0, "f32", "SirenVolume"),
        (0xD4, "f32", "Speed"),
        (0xD8, "f32", "SirenTime"),
        (0xDC, "f32", "SirenTime2"),
        (0xE0, "f32", "SirenTime3"),
        (0xE8, "AudSound*", "Horn"),
        (0xEC, "AudSound*", "Reverse"),
        (0xF0, "AudSound*", "BrakeStop"),
        (0xF4, "AudSound*", "BrakeStart"),
        (0xF8, "AudSound*", "Siren"),
    ),
    "EngineAudioOpponent": (
        (0x28, "f32", "MaxRPM"),
        (0x3C, "f32", "Volume"),
        (0x40, "f32", "Doppler"),
        (0x44, "f32", "Pan"),
        (0x4A, "i16", "AddOnIndex"),
        (0x50, "AudSound*", "Sound"),
    ),
    "mmOpponentCarAudio": (
        (0x20, "f32", "DistanceToPlayer2"),
        (0x24, "f32", "PreviousDistance"),
        (0x28, "f32", "DistanceDelta"),
        (0x2C, "f32", "Distance"),
        (0x30, "f32", "Volume"),
        (0x34, "f32", "Doppler"),
        (0x38, "f32", "Pan"),
        (0x3C, "f32", "AmpRange2"),
        (0x40, "f32", "MaxDistance2"),
        (0x44, "f32", "InvMaxDistance2"),
        (0x48, "f32", "MaxAmp"),
        (0x4C, "f32", "ReverseVolume"),
        (0x50, "f32", "field_50"),
        (0x54, "f32", "Speed"),
        (0x58, "f32", "MinAmpSpeed"),
        (0x5C, "f32", "AmpSlope"),
        (0x60, "mmOpponentSurfaceAudio*", "Surface"),
        (0x64, "mmOpponentImpactAudio*", "Impact"),
        (0xBC, "Vector3*", "Position"),
        (0xD8, "AudSound*", "Reverse"),
    ),
    "mmNetworkCarAudio": (
        (0x20, "f32", "DistanceToPlayer2"),
        (0x24, "f32", "PreviousDistance"),
        (0x28, "f32", "DistanceDelta"),
        (0x2C, "f32", "Distance"),
        (0x30, "f32", "Volume"),
        (0x34, "f32", "Doppler"),
        (0x38, "f32", "Pan"),
        (0x3C, "f32", "ReverseVolume"),
        (0x40, "f32", "field_40"),
        (0x44, "f32", "SirenTime"),
        (0x48, "f32", "SirenTime3"),
        (0x4C, "f32", "SirenTime2"),
        (0x54, "f32", "SirenVolume"),
        (0x58, "i32", "IndexNumber"),
        (0x5C, "i32", "SirenMode"),
        (0x60, "i16", "SirenPhase"),
        (0x62, "u8", "SirenActive"),
        (0x64, "mmCarSim*", "Car"),
        (0x68, "mmOpponentSurfaceAudio*", "Surface"),
        (0x6C, "mmOpponentImpactAudio*", "Impact"),
        (0xC4, "Vector3*", "Position"),
        (0xC8, "AudSound*", "Horn"),
        (0xCC, "AudSound*", "Siren"),
        (0xD0, "AudSound*", "Reverse"),
    ),
}
FORWARD = {
    "EngineAudio": "class AudSound;",
    "mmPlayerCarAudio": "class AudSound;\nclass mmSurfaceAudio;\nstruct mmImpactAudio;",
    "mmOpponentCarAudio": "struct mmOpponentSurfaceAudio;\nclass Vector3;",
    "mmNetworkCarAudio": ("class AudSound;\nstruct mmOpponentSurfaceAudio;\n"
                          "class mmOpponentImpactAudio;\nclass Vector3;")}


def _transform(name):
    _, size, _, members = LAYOUT[name]
    old = f"    u8 gap20[0x{size - 0x20:X}];"
    declarations = []
    includes = ['#include "arts7/node.h"']
    cursor = 0x20
    if name in FORWARD:
        includes.append(FORWARD[name])
    for offset, kind, member in sorted(members + RUNTIME.get(name, ())):
        if offset < cursor:
            raise ValueError(f"Overlapping {name} fields at {member}")
        if offset > cursor:
            declarations.append(f"    u8 gap{cursor:X}[0x{offset - cursor:X}];")
        if kind in HEADERS:
            includes.append(f'#include "{HEADERS[kind]}"')
        declarations.append(f"    {kind} {member};")
        cursor = offset + (4 if kind.endswith("*") else SIZES[kind]) * (2 if member.endswith("[2]") else 1)
    if cursor > size:
        raise ValueError(f"Fields exceed {name}")
    if cursor < size:
        declarations.append(f"    u8 gap{cursor:X}[0x{size - cursor:X}];")

    def patch(text):
        if text.count(old) != 1 or text.count(includes[0]) != 1:
            raise ValueError(f"Unexpected {name} payload")
        return text.replace(includes[0], "\n".join(includes)).replace(old, "\n".join(declarations))

    return patch


PORTS = {HEADERS[name]: (info[2], _transform(name)) for name, info in LAYOUT.items()}


def _offset(name, offset):
    # Subtract the original nested size only for fields past that object.
    native, terms = 0x20, ["sizeof(asNode)"]
    for position, kind, _ in LAYOUT[name][3]:
        if position < offset and kind in LAYOUT:
            native += SIZES[kind]
            terms.append(f"sizeof({kind})")
    terms.append(f"0x{offset - native:X}")
    return " + ".join(terms)


def _fields(name, body, strings):
    expected = {}
    for offset, kind, member in LAYOUT[name][3]:
        if member.endswith("[2]"):
            for index, suffix in enumerate(("kHiRpmIndex", "kLowRpmIndex")):
                key = f"{member[:-3]}[{suffix}]"
                expected[key] = (offset + 4 * index, kind, f"{member[:-3]}[{index}]")
        else:
            expected[member] = (offset, kind, member)

    tail = "    call ?DeclareNamedTypedField@MetaClass@@SAXPBDIPAUMetaType@@@Z\n    add esp, 0Ch\n"
    *blocks, end = body.split(tail)
    if end != "    retn\n":
        raise ValueError(f"Unexpected {name} field trailer")
    for block in blocks:
        match = re.fullmatch(
            r"(?:    push offset \?(\w+)Inst@@3U\1Type@@A\n"
            r"|    push offset \?(\w+)MetaClass@@3VMetaClass@@A\n"
            r"    call \?Struct@@YAPAUMetaType@@PAVMetaClass@@@Z\n    add esp, 4\n    push eax\n)"
            r"    push (\w+)\n    push offset (asc_\w+)\n", block)
        if not match:
            raise ValueError(f"Unsupported {name} field")
        kind = TYPES.get(match[1]) if match[1] else match[2]
        label = strings[match[4]]
        spec = expected.pop(label, None)
        if not spec or spec[:2] != (_number(match[3]), kind):
            raise ValueError(f"Incorrect {name} declaration for {label}")
        yield label, spec[0], kind, spec[2]
    if expected:
        raise ValueError(f"Missing {name} fields {expected.keys()}")


def records(assembly):
    _, slots = _table(assembly)
    procs = _procedures(assembly)
    names = dict(re.findall(r"^(asc_\w+) db '([\w\[\]]+)',0$", assembly, re.M))
    for name, (slot, size, _, _) in LAYOUT.items():
        init = re.fullmatch(r"    call (sub_\w+)\n    jmp (sub_\w+)\n", procs[slots[slot - 1]][1])
        if not init:
            raise ValueError(f"Invalid {name} startup slot")
        declare = f"?DeclareFields@{name}@@SAXXZ"
        create = f"?new_{name}@@YAPAXH@Z"
        delete = f"?delete_{name}@@YAXPAXH@Z"
        target = f"    mov ecx, offset ?{name}MetaClass@@3VMetaClass@@A\n"
        registration = re.fullmatch(
            re.escape("    push offset ?asNodeMetaClass@@3VMetaClass@@A\n"
                      f"    push offset {declare}\n    push offset {delete}\n    push offset {create}\n")
            + r"    push (\w+)\n    push offset (asc_\w+)\n"
            + re.escape(target + "    call ??0MetaClass@@QAE@PBDIP6APAXH@ZP6AXPAXH@ZP6AXXZPAV0@@Z\n    retn\n"),
            procs[init[1]][1])
        cleanup = re.fullmatch(r"    push offset (sub_\w+)\n    call _atexit\n    add esp, 4\n    retn\n",
                               procs[init[2]][1])
        if not registration or names[registration[2]] != name or _number(registration[1]) != size:
            raise ValueError(f"Unexpected {name} factory")
        if not cleanup or procs[cleanup[1]][1] != target + "    jmp ??1MetaClass@@QAE@XZ\n":
            raise ValueError(f"Unexpected {name} cleanup")
        factory = procs[create][1]
        if (f"push offset ??1{name}@@UAE@XZ\n    push offset ??0{name}@@QAE@XZ" not in factory
                or delete not in procs):
            raise ValueError(f"Missing {name} constructor or destructor reference")
        yield slot, name, list(_fields(name, procs[declare][1], names))


def generate(assembly: str) -> str:
    result = [PRELUDE]
    result.extend(f'#include "{path}"' for path in HEADERS.values())
    result.extend(f'template <> MetaClass* GetMetaClass<{name}>();' for name in HEADERS)
    for slot, name, fields in records(assembly):
        for offset, _, member in RUNTIME.get(name, ()):
            actual = f"offsetof({name}, {member.partition('[')[0]})"
            result.append(f"static_assert({actual} == {_offset(name, offset)});")
        result.append(f"""
// Original startup slot {slot}
static_assert(sizeof({name}) == {_offset(name, SIZES[name])});
static_assert(std::is_default_constructible_v<{name}> && std::is_destructible_v<{name}>);
void {name}::DeclareFields()
{{""")
        for label, offset, kind, member in fields:
            actual = f"offsetof({name}, {member})"
            meta = f"const_cast<MetaType*>(CreateMetaType<{kind}>())"
            result.append(f"""    static_assert(std::is_same_v<std::remove_reference_t<decltype({name}::{member})>, {kind}>);
    static_assert({actual} == {_offset(name, offset)});
    MetaClass::DeclareNamedTypedField("{label}", {actual}, {meta});""")
        result.append(f"""}}
MetaClass {name}MetaClass {{"{name}", sizeof({name}), MetaNew<{name}>,
    MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<asNode>()}};
template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}
""")
    return "\n".join(result)


PRELUDE = r"""
#include "data7/metadefine.h"
#include <type_traits>

template <> const MetaType* CreateMetaType_<i16>(); // vehicle_camera
template <> const MetaType* CreateMetaType_<u8>(); // field_types
"""
