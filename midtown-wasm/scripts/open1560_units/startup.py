"""Deferred non-class initializers and the aiVehicleData registration.

CALLBACKS uses one-based table positions. The coordinator interleaves these
with the class registrations when the full table is supported. There is no
fallback initializer and no traversal of an incomplete table here.
"""
from hashlib import sha256
import re
import struct


_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"

# Order in ___xc_a..___xc_z, then numeric suffix of the original entry.
_ENTRIES = {
    19: 189, 21: 207, 23: 219, 24: 224, 25: 225, 26: 226, 27: 227,
    41: 269, 42: 270, 43: 271, 44: 274, 45: 280, 56: 303, 57: 306,
    65: 326, 66: 327, 77: 338, 78: 339, 79: 340, 91: 354, 92: 358,
    96: 362, 97: 363, 98: 368, 99: 371, 102: 377, 106: 381, 107: 382,
    110: 385, 123: 404, 156: 455, 157: 456, 158: 457, 159: 458, 160: 459, 222: 559,
}

# The original tables form an intrusive linked list. Slot 66 registers
# two tables and unwinds the second one first.
_HASHES = {
    24: (("sym_6A7AB8", "AmbientVehicleHash", 8),),
    26: (("?VehicleDataHash@@3VHashTable@@A", "VehicleDataHash", 32),),
    27: (("?NoDataWhined@@3VHashTable@@A", "NoDataWhined", 32),),
    66: (("sym_705568", "mmMeshSetsByName", 64), ("sym_7056E8", "mmMissingMeshSets", 64)),
    77: (("sym_7057A0", "AnimationHash", 32),),
    78: (("sym_705790", "MissingAnimationHash", 32),),
    106: (("sym_705FF8", "mmBangersByName", 512),),
    107: (("sym_705FE0", "mmMissingBangers", 512),),
    156: (("sym_73E6E8", "MeshSetHash", 64),),
    157: (("sym_73E6F8", "MeshSetMissingHash", 64),),
    158: (("sym_73E710", "MeshSetFileHash", 16),),
    159: (("?MeshModelHash@@3VHashTable@@A", "MeshModelHash", 16),),
}
_SPECIAL = {19: "mm1StartAiMap", 65: "mm1RegisterInstanceHeapCleanup",
            110: "mm1StartPlayerData", 160: "mm1PackNormals", 222: "mm1DetectCpu"}
CALLBACKS = {n: _SPECIAL.get(n, f"mm1StartHash{n}" if n in _HASHES else f"mm1StartScalar{n}")
             for n in _ENTRIES}


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected Open1560 startup declaration: {old}")
    return text.replace(old, new)


def _ai_map(text):
    # b16 is bool in standalone. Keep the original two-byte flags.
    for field in ("DrawAllPaths", "DrawIntersectionIds", "DrawPathIds", "DrawAmbientIds",
                  "AlwaysGreen", "AlwaysRed", "DrawPathNormals", "DrawTargetPoints", "DrawBBoxes"):
        text = _replace(text, f"    b16 {field};", f"    i16 {field};")
    # DevelopmentMode is a runtime flag. The standalone target can also
    # rebuild path tables from source roads when its binary map is stale.
    text = _replace(text, "#ifdef ARTS_DEV_BUILD\n    // ?CreateAmbAppRoadMap",
                    "#if defined(ARTS_STANDALONE) || defined(ARTS_DEV_BUILD)\n    // ?CreateAmbAppRoadMap")
    return _replace(text, "extern aiMap AIMAP;", "extern aiMap& AIMAP;")


def _vehicle_tables(text):
    for name in ("VehicleDataHash", "NoDataWhined"):
        text = _replace(text, f"extern HashTable {name};", f"extern HashTable& {name};")
    # Vehicle metadata and the fallback path both write a 16-bit SoundId.
    # ManagerIdx retains its four-byte alignment and original offset.
    return _replace(text, "    i32 SoundId;", "    i16 SoundId;")


def _node(text):
    # The original reflected NodeName field is now an owning ConstString.
    # Use the actual member offset, including release builds without debug counters.
    return _replace(text, "    ConstString node_name_;",
                    "    friend class aiVehicleData;\n    ConstString node_name_;")


def _access(*orders):
    # Grant access only to the original scalar initializer callbacks.
    def patch(text):
        field = "m_fBareMinimum" if 41 in orders else "s_fAudioMaxDistance"
        marker = f"    ARTS_IMPORT static f32 {field};"
        friends = "".join(f"    friend void {CALLBACKS[n]}();\n" for n in orders)
        return _replace(text, marker, friends + marker)
    return patch


def _impact_audio(text):
    return _replace(_access(41, 42, 43)(text), "    u8 gap0[0x18];", """public:
    i16 CurrentImpact;
    i16 PreviousImpact;
    f32 Volume, Pan;
private:
    class AudSound* Sounds[3];""")


def _bridge(text):
    # mmBridgeSet::Update increments both timers with x87 fadd / fstp.
    return _replace(_access(92)(text), "    i32 field_404;\n    i32 field_408;",
                    "    f32 field_404;\n    f32 field_408;")


def _city_plane(text):
    if __package__:
        from .city_animation import plane_layout
    else:
        from city_animation import plane_layout
    return plane_layout(_access(98)(text))


def _city_train(text):
    if __package__:
        from .city_animation import train_layout
    else:
        from city_animation import train_layout
    return train_layout(_access(102)(text))


def _roads(text):
    return _replace(text, "    u8 gap0[0x8];",
                    "    ARTS_NON_COPYABLE(CArrayList);\n    i32 Count;\n    i32* Indices;")


def _list(text):
    return _replace(text, "    void Append(void* value)",
                    "    i32 Size() const { return size_; }\n\n    void Append(void* value)")


def _pedestrian(text):
    text = _replace(_access(21)(text), '#include "mmcity/inst.h"',
                    '#include "mmcity/inst.h"\n#include "mmcity/anim.h"')
    text = _replace(text, "    u8 gap0[0xAC];", """    friend class aiMap;
    friend class aiPath;
    friend class aiPedestrianInstance;
    friend class aiPedAudioManager;
    i16 field_0, Id;
    i16 Segment, field_6, field_8, Room, field_C;
    i16 SoundIndex;
    u8 field_10;
    u8 gap11[3];
    f32 Heading, field_18, SideOffset, InverseLength, field_24, field_28;
    f32 Pan, field_30, field_34, Distance;
    Matrix34 Matrix;
    Vector3 Target;
    f32 CurveX[4], CurveZ[4];
    aiPedestrian* NextAvailable;
    class aiPedestrianInstance* Instance;
    aiPath* Path;
    aiPath* NextPath;
    AudSound* Voice;""")
    return _replace(text, "    u8 gap14[0x14];", """    aiPedestrian* Owner;
    mmAnimInstState Animation;
    i32 Variant;
    i32 field_24;""")


def _ambient(text):
    return _replace(_access(25)(text), "    u8 gapD8[0x60];", """    class aiGoalCollision* CollisionGoal;
    class aiGoalRandomDrive* RandomDriveGoal;
    class aiGoalRegainRail* RegainRailGoal;
    class aiGoalAvoidPlayer* AvoidPlayerGoal;
    friend class aiAudioManager;
    i16 SoundIndex;
    i8 EngineType;
    u8 gapEB;
    AudSound *Engine, *Horn, *Voice;
    mmOpponentImpactAudio* ImpactAudio;
    f32 Pan, PanGain, Volume, Pitch, PreviousSpeed;
    f32 DistanceChange, Distance, LastDistance, DistToPlayer2;
    f32 HornStart, HornStop, HornDuration, HornDelay, HornResume;
    u8 HornState, HornType, AudioFlags;
    u8 gap137;""")


def _path(text):
    for field in ("IsBlocked", "IsAlwaysBlocked", "IsPedBlocked", "IsDivided", "IsFlat",
                  "IsAlley", "HasBridge", "AlwaysGo", "AlwaysStop"):
        text = _replace(text, f"    b16 {field};", f"    i16 {field};")
    return text


PORTS = {
    "data7/list.h": ("328712538f09f9fa81d3a73b211cf76803989074e44cdb206819d6671d3d80fc", _list),
    "arts7/node.h": ("68bfca4637d8577d49147f42acee38171b0120c8b1cb63e97a2e48a51e9ec9c4", _node),
    "mmai/aiMap.h": ("8544b462ca6eb89176dc904ddfcd125a183033ae27d29b6a176737e3095be716", _ai_map),
    "mmai/aiVehicleMGR.h": ("23fcae7f984689648dfbc28969e20f12cfdde7a08ec1360c89c40dc1613e2d6c", _vehicle_tables),
    "mmai/arraylist.h": ("150c5979b4bad61e70290bb71b9652d8b23f88075a5ce031f7b689a74b6c932d", _roads),
    "mmai/aiPedestrian.h": ("46473dd99c8252ff4d73e49ce65e9be9785c6520120021047ee861b75ef67183", _pedestrian),
    "mmai/aiPath.h": ("a2a1585f3f00c1f94e29ce1d051b5e5986c943f8ced5b3ca55bdcdb42d29de96", _path),
    "mmai/aiVehicleAmbient.h": ("0fa2f1b484250647135181e61fc6ae88a6a93943d944a30d486dd57ae1d0abe0", _ambient),
    "mmcar/opponentimpactaudio.h": ("78a2f92e3c04554789a9abb07d9c0b443a8bff59908d6160405e6774f390050a", _impact_audio),
    "mmanim/bridge.h": ("778d3458c06f6d3aac04e250214340d123bf56bfc33d8804c8d668a119a69365", _bridge),
    "mmanim/plane.h": ("bd64c9da46c0a8b2a7e45f6a63a166b4da5bb92579390759f2d8e49dc0c4f9ca", _city_plane),
    "mmanim/train.h": ("538328206af0f288463e2aac0964f02af2983accc97fb2ea80742ac8df8f4f40", _city_train),
}


def _body(assembly, name):
    prefix = "\n" + name + " PROC PRIVATE\n"
    start = assembly.index(prefix) + len(prefix)
    return assembly[start:assembly.index("\n" + name + " ENDP", start)]


def _lifetime(assembly, entry):
    match = re.fullmatch(r"    call (sub_\w+)\n    jmp (sub_\w+)", _body(assembly, entry))
    if not match:
        raise ValueError(f"Expected a lifetime callback in {entry}")
    reg = re.fullmatch(r"    push offset (sub_\w+)\n    call _atexit\n    add esp, 4\n    retn",
                       _body(assembly, match[2]))
    if not reg:
        raise ValueError(f"Expected cleanup in {entry}")
    return _body(assembly, match[1]), _body(assembly, reg[1])


def _float(word):
    if not re.fullmatch(r"0?[0-9A-F]{8}[rh]", word):
        raise ValueError(f"Not a binary32 constant: {word}")
    return struct.unpack("<f", struct.pack("<I", int(word[:-1], 16)))[0].hex() + "f"


def _scalars(assembly, entries):
    words = dict(re.findall(r"^([\w?@]+) dd ([0-9A-F]+[rh]|\?)$", assembly, re.M))
    definitions = {}

    def symbol(name):
        word = words[name]
        if name.startswith("?"):
            field, owner = re.fullmatch(r"\?(\w+)@(\w+)@@[02]MA", name).groups()
            cpp = owner + "::" + field
        elif word == "?":
            cpp = name
        else:
            return _float(word)
        definitions[cpp] = "{}" if word == "?" else "= " + _float(word)
        return cpp

    for field in ("UI_TOP_MARGIN", "UI_BOTTOM_MARGIN", "UI_LEFT_MARGIN2", "WIDGET_WIDTH", "WIDGET_HEIGHT"):
        symbol("?" + field + "@UIMenu@@2MA")
    callbacks = {}
    for order in _ENTRIES:
        if order in _SPECIAL or order in _HASHES:
            continue
        body = _body(assembly, entries[order-1])
        names = re.findall(r"\[([^\]]+)\]", body)
        if order == 42:
            src, dest = names
            expression = symbol(src)
        elif order == 123:
            src, dest = names
            expression = f"static_cast<f32>(2.0 * std::sqrt(double({symbol(src)})))"
        else:
            src, operand, dest = names
            op = {"fdiv": "/", "fmul": "*", "fsub": "-"}[body.splitlines()[1].split()[0]]
            expression = f"{symbol(src)} {op} {symbol(operand)}"
        if words[dest] != "?":
            raise ValueError("Unexpected scalar initializer destination")
        callbacks[order] = f"    {symbol(dest)} = {expression};"
    return [f"f32 {name} {value};" for name, value in definitions.items()], callbacks


def _vehicle(assembly, entries):
    if entries[28] != "_$E229":
        raise ValueError("Missing aiVehicleData registration")
    init, cleanup = _lifetime(assembly, entries[28])
    if ("push offset ?asNodeMetaClass@@" not in init or "push offset ?new_aiVehicleData@@" not in init
            or "push 0C0h" not in init or "offset ?aiVehicleDataMetaClass@@" not in cleanup):
        raise ValueError("Unexpected aiVehicleData factory or cleanup")
    fields = assembly.split("\n?DeclareFields@aiVehicleData@@SAXXZ PROC PUBLIC\n")[1].split("\n    retn\n", 1)[0]
    labels = dict(re.findall(r"^(asc_\w+) db '(\w+)',0$", assembly, re.M))
    types = {"String": "ConstString", "Float": "f32", "SignedShort": "i16", "Vector3": "Vector3"}
    lines = []
    for kind, offset, name in re.findall(
            r"    push offset \?(\w+)Inst@@3U\1Type@@A\n    push ([0-9A-F]+)h\n    push offset (asc_\w+)\n"
            r"    call \?DeclareNamedTypedField@MetaClass@@SAXPBDIPAUMetaType@@@Z", fields):
        key = labels[name]
        typ = types[kind]
        owner, member = ("asNode", "node_name_") if key == "NodeName" else ("aiVehicleData", key)
        where = f"offsetof({owner}, {member})"
        if owner != "asNode":
            lines.append(f"    static_assert({where} == sizeof(asNode) + 0x{int(offset, 16)-0x20:x});")
        lines.append(f"    static_assert(std::is_same_v<decltype({owner}::{member}), {typ}>);")
        lines.append(f'    MetaClass::DeclareNamedTypedField("{key}", {where}, '
                     f'const_cast<MetaType*>(CreateMetaType<{typ}>()));')
    if len(lines) != 62 or fields.count("call ") != 21:
        raise ValueError("Unexpected aiVehicleData fields")
    return _VEHICLE.replace("@FIELDS@", "\n".join(lines))


def _init(assembly):
    body = assembly.split("\n?Init@aiMap@@QAEXPAD00PAVmmCar@@@Z PROC PUBLIC\n")[1].split(
        "\n?Init@aiMap@@QAEXPAD00PAVmmCar@@@Z ENDP")[0]
    flags = re.findall(r"mov ecx, dword ptr \[\?GBArgs@@3VArgSet@@A\+(\w+)h\]", body)
    if "".join(chr(int(offset, 16) // 4) for offset in flags) != "mipvnt":
        raise ValueError("Unexpected AI display flags")
    labels = dict(re.findall(r"^(asc_637\w+) db '(\w+)',0$", assembly, re.M))

    def models(address, count):
        row = assembly.split("\noff_" + address + " ", 1)[1].split("\n\n", 1)[0]
        names = [labels[key] for key in re.findall(r"dd offset (asc_\w+)", row)]
        if len(names) != count or any(len(name) >= 16 for name in names):
            raise ValueError("Unexpected AI model table")
        return "{" + ", ".join(f'"{s}"' for s in names) + "}"

    share = []
    row = assembly.split("\ndword_6378D0 ", 1)[1].split("\n\n", 1)[0]
    for repeat, value in re.findall(r"dd (?:(\d+) dup \()?([0-9A-F]+h?)", row):
        share.extend([str(int(value[:-1], 16) if value.endswith("h") else int(value))] * int(repeat or 1))
    if len(share) != 13 or "word_6377CC dw 0Dh" not in assembly:
        raise ValueError("Unexpected AI traffic weights")
    traffic = ",\n        ".join(models(address, 13) for address in ("6377D0", "637808", "637840", "637878"))
    people = ",\n        ".join(models(address, 4) for address in ("6378B0", "6378C0"))
    return (_INIT.replace("@CARS@", traffic).replace("@PEOPLE@", people)
            .replace("@SHARE@", ", ".join(share)))


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _PIN:
        raise ValueError("Unexpected Open1560 startup source")
    table = assembly.split("\n___xc_a dd 0\n", 1)[1].split("\n___xc_z dd 0", 1)[0]
    entries = re.findall(r"^    dd offset (_\$E\d+)$", table, re.M)
    if len(entries) != 222 or any(entries[n-1] != f"_$E{slot}" for n, slot in _ENTRIES.items()):
        raise ValueError("Unexpected Open1560 initializer order")
    declarations, bodies = _scalars(assembly, entries)

    def storage(name, ctype, args=""):
        declarations.append(f"alignas({ctype}) static unsigned char storage_{name}[sizeof({ctype})] {{}};")
        declarations.append(f"{ctype}& {name} = *reinterpret_cast<{ctype}*>(storage_{name});")
        return f"    static SlotOwner<{ctype}> own_{name}(storage_{name}{args});"

    for n, ctype, name in ((19, "aiMap", "AIMAP"), (110, "mmPlayerData", "MMCURRPLAYER")):
        init, cleanup = _lifetime(assembly, entries[n-1])
        if f"offset ?{name}@@" not in init or f"jmp ??0{ctype}@@" not in init or f"jmp ??1{ctype}@@" not in cleanup:
            raise ValueError(f"Unexpected lifetime for {name}")
        bodies[n] = storage(name, ctype)
    for n, hashes in _HASHES.items():
        init, cleanup = _lifetime(assembly, entries[n-1])
        lines = []
        for label, name, buckets in hashes:
            count = f"{buckets:X}h" if buckets >= 10 else str(buckets)
            if n == 66:
                if f"mov eax, {count}" not in init or f"[{label}], eax" not in init:
                    raise ValueError("Unexpected mesh table initialization")
            elif f"[{label}], {count}" not in init:
                raise ValueError(f"Unexpected table size for {name}")
            if cleanup.count(f"mov ecx, offset {label}\n") != 2:
                raise ValueError(f"Unexpected table cleanup for {name}")
            lines.append(storage(name, "HashTable", f', {buckets}, "{name}"'))
        bodies[n] = "\n".join(lines)
    bodies[65] = "    static HeapCleanup cleanup;"
    bodies[160] = _PACK
    bodies[222] = "    static initHaveMMX cpu;"
    if bodies.keys() != CALLBACKS.keys():
        raise ValueError("Missing startup callback")
    angle = _float(re.search(r"^flt_61B560 dd (\w+)$", assembly, re.M)[1])
    lines = [_INCLUDES, _vehicle(assembly, entries), _ROADS, _TRAFFIC, _MAP, _CULL,
             _RACE.replace("@ANGLE@", angle), _init(assembly), _SOURCE, _BINARY, _ADJUST,
             _OWNERS, _CONSTRUCTORS, *declarations]
    for n, callback in CALLBACKS.items():
        lines.append(f"\n// CRT position {n}, {entries[n-1]}\nvoid {callback}()\n{{\n{bodies[n]}\n}}")
    return "\n".join(lines) + "\n"


_INCLUDES = r'''// Generated from the pinned Open1560 startup table.
#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <cfloat>
#include <cmath>
#include <cstddef>
#include <ctime>
#include <cstring>
#include <new>
#include <type_traits>
#include <utility>
#include <vector>
#include "agi/getdlp.h"
#include "agiworld/mmx.h"
#include "agiworld/packnorm.h"
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/pgraph.h"
#include "arts7/sim.h"
#include "data7/args.h"
#include "data7/global.h"
#include "data7/memstat.h"
#include "data7/hash.h"
#include "data7/metadefine.h"
#include "data7/mmx.h"
#include "data7/str.h"
#include "data7/timer.h"
#include "dyna7/gfx.h"
#include "eventq7/event.h"
#include "eventq7/keys.h"
#include "localize/localize.h"
#include "mmai/aiData.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPedestrian.h"
#include "mmai/aiPoliceForce.h"
#include "mmai/aiTrafficLight.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiVehiclePolice.h"
#include "mmai/aiaudiomanager.h"
#include "mmai/aipedaudiomanager.h"
#include "mmai/arraylist.h"
#include "mmanim/bridge.h"
#include "mmanim/plane.h"
#include "mmanim/train.h"
#include "mmaudio/manager.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcity/cullcity.h"
#include "mmcity/inst.h"
#include "mmcity/loader.h"
#include "mmcityinfo/mapdata.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/roadsect.h"
#include "mmcityinfo/state.h"
#include "mmgame/game.h"
#include "mmwidget/menu.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include "vector7/randmath.h"

static_assert(sizeof(void*) == 4 && sizeof(f32) == 4);
static_assert(sizeof(HashTable) == 16 && sizeof(mmx) == 8 && sizeof(UnpackNormalMMX) == 1584);
static_assert(sizeof(mmInfoBase) == 0x88 && sizeof(mmPlayerRecord) == 0xe4 && sizeof(mmPlayerData) == 0x2178);
static_assert(offsetof(mmPlayerData, CheckpointRecords) == 0x108 &&
              offsetof(mmPlayerData, CircuitRecords) == 0xbb8 && offsetof(mmPlayerData, BlitzRecords) == 0x1668);
static_assert(offsetof(mmPlayerData, LastCarPicked) == 0x2118 && offsetof(mmPlayerData, Loaded) == 0x2174);
static_assert(sizeof(aiMap) == sizeof(asNode) + 0x9c && sizeof(aiMap::DrawBBoxes) == 2);
static_assert(sizeof(mmHeap<i32>) == 4 * sizeof(u8*) && std::is_standard_layout_v<mmHeap<i32>>);
mmx UnpackNormalMMX[198] {};
'''

_VEHICLE = r'''
// CRT position 29, _$E229. Slot 215 is shared with vehicle_camera.
template <> const MetaType* CreateMetaType_<i16>();
static_assert(sizeof(aiVehicleData) == sizeof(asNode) + 0xa0);
static_assert(offsetof(aiVehicleData, ManagerIdx) == sizeof(asNode) + 0x9c);
aiVehicleData::aiVehicleData() = default;

void aiVehicleData::DeclareFields()
{
@FIELDS@
}

MetaClass aiVehicleDataMetaClass {"aiVehicleData", sizeof(aiVehicleData),
    MetaNew<aiVehicleData>, MetaDelete<aiVehicleData>, aiVehicleData::DeclareFields, GetMetaClass<asNode>()};
template <> MetaClass* GetMetaClass<aiVehicleData>() { return &aiVehicleDataMetaClass; }
MetaClass* aiVehicleData::GetClass() { return &aiVehicleDataMetaClass; }

i32 aiVehicleData::LoadEntry(char* name)
{
    string path;
    path.SaveName(name, 0, "tune", string(arts_formatf<64>(".%s", GetNodeType())));
    return Load(path.get());
}

aiVehicleData* aiVehicleInstance::GetData()
{
    return &AiVehicleMgr()->VehicleData[SubType];
}

mmPhysEntity* aiVehicleInstance::GetEntity()
{
    return Owner ? &AiVehicleMgr()->ActiveVehicles[Owner - 1] : nullptr;
}
'''

_OWNERS = r'''
namespace {
// A fixed address is available before the table runs, but each object's
// lifetime starts at its original slot. Local static guards implement
// one-time construction and C++ registers reverse-order teardown.
template <class T> struct SlotOwner
{
    T* object;
    template <class... Args> explicit SlotOwner(void* bytes, Args&&... args)
        : object(::new (bytes) T(std::forward<Args>(args)...)) {}
    ~SlotOwner() { object->~T(); }
    SlotOwner(const SlotOwner&) = delete;
    SlotOwner& operator=(const SlotOwner&) = delete;
};

struct HeapCleanup
{
    ~HeapCleanup()
    {
        // The city frees its arena on normal destruction and clears all
        // four pointers. Slot 65 also releases a remaining arena on exit.
        u8* base;
        std::memcpy(&base, &mmInstanceHeap, sizeof(base));
        delete[] base;
        mmInstanceHeap = {};
    }
};
} // namespace
'''

_CONSTRUCTORS = r'''
// The global map was backed by zeroed storage. Preserve that invariant
// for maps created by the metadata factory as well.
aiMap::aiMap()
    : VehicleMgr(nullptr), RaceData(nullptr), Intersections(nullptr), NumIntersections(0),
      Paths(nullptr), NumPaths(0), Ambients(nullptr), NumAmbients(0), pFirstAmbient(nullptr),
      PoliceForce(nullptr), PoliceVehicles(nullptr), NumPolice(0), CopCount(0), CopPaths {},
      Opponents(nullptr), NumOpponents(0), Pedestrians(nullptr), NumPedestrians(0), field_6C(nullptr),
      UpdateGroup(0), UpdateCount(0), CameraPos {}, PlayerCar(nullptr), zAxis {}, InvCarSpeed(0),
      SpeedRacerCheat(0), PlayerRoom(0), AmbientRoads(nullptr), PedRoads(nullptr), DrawAllPaths(0),
      DrawIntersectionIds(0), DrawPathIds(0), DrawAmbientIds(0), AlwaysGreen(0), AlwaysRed(0),
      DrawPathNormals(0), DrawTargetPoints(0), DrawActivePaths(0), DrawBBoxes(0), nAmbientCount(0),
      BackwardsCheat(0) {}
mmPlayerRecord::mmPlayerRecord() = default;
mmPlayerRecord::mmPlayerRecord(const mmPlayerRecord&) = default;

void mmPlayerRecord::Reset()
{
    std::memset(gap88, 0, sizeof(gap88));
}

void mmPlayerRecord::operator=(mmPlayerRecord& other)
{
    if (&other == this) return;
    // Assignment preserves the destination mmInfoBase fields.
    std::memcpy(gap88, other.gap88, 4);
    std::strncpy(reinterpret_cast<char*>(gap88 + 4), reinterpret_cast<const char*>(other.gap88 + 4), 80);
    std::memcpy(gap88 + 84, other.gap88 + 84, 8);
}

mmPlayerData::mmPlayerData()
    : PlayerName {}, FileName {}, Difficulty(0), Progress(7), LastCarPicked {},
      LastCarColor(0), LastGamePicked(1), LastRacePicked(0), Loaded(false)
{
    Type = 1;
    NetName[0] = 0; // byte_7085C0 is the empty format string.
}

// The three 12-entry arrays unwind in reverse, then their mmInfoBase.
mmPlayerData::~mmPlayerData() = default;
'''

_PACK = r'''    // dbl_620910 = 16384.0. The fourth word remains unchanged.
    for (usize i = 0; i < ARTS_SIZE(UnpackNormal); ++i)
    {
        auto& packed = UnpackNormalMMX[i];
        const auto& normal = UnpackNormal[i];
        packed.m16[0] = static_cast<u16>(static_cast<i32>(normal.z * 16384.0));
        packed.m16[1] = static_cast<u16>(static_cast<i32>(normal.y * 16384.0));
        packed.m16[2] = static_cast<u16>(static_cast<i32>(normal.x * 16384.0));
    }'''


_ROADS = r'''
static_assert(sizeof(CArrayList) == 8 && sizeof(aiPath) == 0x104 && sizeof(aiIntersection) == 0x2c);
static_assert(offsetof(aiPath, Splines) == 0xa0 && offsetof(aiPath, AlwaysStop) == 0x102);

CArrayList::CArrayList() : Count(0), Indices(nullptr) {}

CArrayList::~CArrayList()
{
    delete[] Indices;
    Indices = nullptr;
    Count = 0;
}

void CArrayList::Append(i32 index)
{
    auto* next = new i32[static_cast<usize>(Count) + 1];
    for (i32 i = 0; i < Count; ++i) next[i] = Indices[i];
    next[Count] = index;
    delete[] Indices;
    Indices = next;
    ++Count;
}

i32 aiMap::FindRoad(CArrayList* roads, i32 index)
{
    for (i32 i = 0; i < roads->Count; ++i)
        if (roads->Indices[i] == index) return 1;
    return 0;
}

i32 aiMap::FindAmbAppRoad(i32 index)
{
    return AmbientRoads && PlayerRoom >= 0 && PlayerRoom < CullCity()->RenderWeb.MaxCells &&
           FindRoad(&AmbientRoads[PlayerRoom], index);
}

i32 aiMap::FindPedAppRoad(i32 index)
{
    return PedRoads && PlayerRoom >= 0 && PlayerRoom < CullCity()->RenderWeb.MaxCells &&
           FindRoad(&PedRoads[PlayerRoom], index);
}

aiPath::aiPath(i32 id)
    : OncomingPath(nullptr), EdgeIndex(0), PathIndex(0), VertexCount(0), Id(static_cast<i16>(id)),
      NumLanes(0), NumSidewalks(0), IntersectionType(0), IsBlocked(0), IsAlwaysBlocked(0), IsPedBlocked(0),
      IsDivided(0), IsFlat(0), IsAlley(0), HasBridge(0), StopLightIndex(0), field_26(0), RoadLength(0),
      SpeedLimit(15.0f), SubSectionOffsets(nullptr), CenterOffsets(nullptr), Sink(nullptr), Source(nullptr),
      LaneVertices(nullptr), CenterVerts(nullptr), VertXDirs(nullptr), Normals(nullptr), VertZDirs(nullptr),
      SubSectionDirs(nullptr), Boundaries(nullptr), LBoundaries(nullptr), NumVehicles {}, Splines {}, Vehicles {},
      Peds(nullptr), AlwaysGo(0), AlwaysStop(0) {}

aiPath::~aiPath()
{
    if (VertexCount <= 0) return;
    delete[] LaneVertices;
    delete[] SubSectionOffsets;
    delete[] CenterOffsets;
    delete[] VertXDirs;
    delete[] Normals;
    delete[] VertZDirs;
    delete[] Boundaries;
    delete[] LBoundaries;
    delete[] SubSectionDirs;
    delete[] CenterVerts;
}

void aiPath::Reset()
{
    for (i32 i = 0; i < 4; ++i)
    {
        Vehicles[i] = Splines[i] = nullptr;
        NumVehicles[i] = 0;
    }
    Peds = nullptr;
    AlwaysStop = AlwaysGo = 0;
}

void aiPath::AllwaysStop(i32 value) { AlwaysStop = static_cast<i16>(value); }
void aiPath::AllwaysGo(i32 value) { AlwaysGo = static_cast<i16>(value); }

void aiMap::AllwaysGreen()
{
    AlwaysGreen = !AlwaysGreen;
    for (i32 i = 0; i < NumPaths; ++i) Paths[i]->AllwaysGo(AlwaysGreen);
}

void aiMap::AllwaysRed()
{
    AlwaysRed = !AlwaysRed;
    for (i32 i = 0; i < NumPaths; ++i) Paths[i]->AllwaysStop(AlwaysRed);
}

aiIntersection::aiIntersection(i32 id)
    : SinkPaths(nullptr), NumSinkPaths(0), SourcePaths(nullptr), NumSourcePaths(0), PathIds(nullptr),
      RoadDirections(nullptr), Id(static_cast<i16>(id)), TrafficLights(nullptr) {}

aiIntersection::~aiIntersection()
{
    if (NumSinkPaths > 0) delete[] SinkPaths;
    if (NumSourcePaths > 0) delete[] SourcePaths;
    if (TrafficLights)
    {
        AIMAP.RemoveChild(TrafficLights);
        delete TrafficLights;
    }
    delete[] PathIds;
    delete[] RoadDirections;
}

void aiIntersection::Reset()
{
    if (TrafficLights) TrafficLights->Reset();
}
'''

_TRAFFIC = r'''
static_assert(sizeof(aiPedestrian) == 0xac);
static_assert(offsetof(aiVehicleSpline, Next) == 0x94 && offsetof(aiVehicleSpline, Inst) == 0xb4);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, CurLink) == 0x50);

i32 aiVehicleSpline::Type() { return -1; }
i32 aiVehiclePolice::Type() { return PoliceType; }
i32 aiVehicleOpponent::Type() { return 2; }

void aiPath::UpdateAmbients()
{
    Timer timer;
    for (i32 lane = 0; lane < NumLanes && lane < 4; ++lane)
    {
        auto* vehicle = Splines[lane];
        // Updates can splice the list or move the vehicle into another lane.
        const i32 count = NumVehicles[lane];
        for (i32 i = 0; i < count && vehicle; ++i)
        {
            auto* previous = vehicle->Prev[lane];
            if (vehicle->RailSet.TargetLane == lane)
            {
                vehicle->Update();
                ++_nAmbientQty;
            }
            vehicle = previous;
        }
    }
    _fAmbientUpdate += timer.Time();
}

void aiPath::UpdatePedestrians()
{
    for (auto* ped = Peds; ped;)
    {
        ped->Update();
        ped = ped->NextAvailable;
        if (ped == Peds) break;
    }
}

void aiMap::AddAmbient(aiVehicleSpline* vehicle)
{
    if (vehicle->Type() == 3) vehicle->RailSet.CurLink = nullptr;
    vehicle->Next[0] = pFirstAmbient;
    pFirstAmbient = vehicle;
    ++nAmbientCount;
}

void aiMap::RemoveAmbient(aiVehicleSpline* vehicle)
{
    auto** link = &pFirstAmbient;
    while (*link && *link != vehicle) link = &(*link)->Next[0];
    if (!*link)
    {
        // A missing node must not corrupt the count or wrap an empty list.
        Displayf("ERROR: Can't ID Ambient.");
        return;
    }
    *link = vehicle->Next[0];
    --nAmbientCount;
}

void aiMap::AddPedestrian(aiPedestrian* ped)
{
    static_assert(offsetof(aiPedestrian, NextAvailable) == 0x98);
    ped->NextAvailable = field_6C;
    field_6C = ped;
}

void aiMap::RemovePedestrian(aiPedestrian* ped)
{
    auto** link = &field_6C;
    while (*link && *link != ped) link = &(*link)->NextAvailable;
    if (*link) *link = ped->NextAvailable;
    else Displayf("ERROR: Can't ID Pedestrian.");
}
'''


_MAP = r'''
f32 _fAmbientUpdate {}, _fCopUpdate {}, _fOppUpdate {}, _fPedUpdate {}, _fTotUpdate {};
i32 _nAmbientQty {}, _nPedQty {}, _nRdQty {};

void aiMap::Clean()
{
    RemoveAllChildren();
    if (auto* city = CullCity(); city && (Paths || Intersections))
    {
        // asPortalCell borrows these arrays from the map.
        for (auto* cell = city->RenderWeb.CellList; cell; cell = cell->Next)
        {
            for (u32 i = 0; i < cell->NumPtlPaths; ++i) delete cell->PtlPaths[i];
            delete[] cell->PtlPaths;
            cell->PtlPaths = nullptr;
            cell->NumPtlPaths = 0;
        }
    }
    delete[] Ambients;
    Ambients = nullptr;
    NumAmbients = 0;
    delete[] PoliceVehicles;
    delete PoliceForce;
    PoliceVehicles = nullptr;
    PoliceForce = nullptr;
    NumPolice = 0;
    delete[] Opponents;
    Opponents = nullptr;
    NumOpponents = 0;
    delete[] Pedestrians;
    Pedestrians = field_6C = nullptr;
    NumPedestrians = 0;

    // ReadBinary allocates each intersection and path separately, then
    // stores its address in a pointer array. Release every entry before
    // clearing either count (the original loop stopped after entry zero).
    for (i32 i = 0; i < NumIntersections; ++i) delete Intersections[i];
    for (i32 i = 0; i < NumPaths; ++i) delete Paths[i];
    delete[] Intersections;
    delete[] Paths;
    Intersections = nullptr;
    Paths = nullptr;
    NumIntersections = NumPaths = 0;
    delete AIAUDMGRPTR;
    AIAUDMGRPTR = nullptr;
    delete AIPEDAUDMGRPTR;
    AIPEDAUDMGRPTR = nullptr;
    delete[] AmbientRoads;
    delete[] PedRoads;
    AmbientRoads = PedRoads = nullptr;
    delete RaceData;
    RaceData = nullptr;
    pFirstAmbient = nullptr;
    PlayerRoom = 0;
    nAmbientCount = 0;
    delete VehicleMgr;
    VehicleMgr = nullptr;
    PlayerCar = nullptr;
}

void aiMap::Reset()
{
    Displayf("Reset!!!");
    field_6C = nullptr;
    PlayerRoom = UpdateGroup = UpdateCount = AlwaysGreen = AlwaysRed = 0;
    nAmbientCount = 0;
    asNode::Reset();
    if (PoliceForce) PoliceForce->Reset();
    for (i32 i = 0; i < NumIntersections; ++i) Intersections[i]->Reset();
    for (i32 i = 0; i < NumPaths; ++i) Paths[i]->Reset();
    for (i32 i = 0; i < NumOpponents; ++i) Opponents[i].Reset();
    for (i32 i = 0; i < NumPedestrians; ++i)
    {
        Pedestrians[i].Reset();
        Pedestrians[i].NextAvailable = nullptr;
    }
    pFirstAmbient = nullptr;
    for (i32 i = 0; i < NumAmbients; ++i)
    {
        auto& ambient = Ambients[i];
        ambient.Next[0] = nullptr;
        if (ambient.Inst && ambient.Inst->ChainId >= 0)
        {
            CullCity()->ObjectsChain.Unparent(ambient.Inst);
            if (auto* entity = ambient.Inst->GetEntity()) entity->DetachMe();
        }
        AddAmbient(&ambient);
    }

    if (PlayerCar)
    {
        const i16 room = CullCity()->GetHitId(PlayerCar->Sim.ResetPosition);
        if (AmbientRoads && PedRoads && room >= 0 && room < CullCity()->RenderWeb.MaxCells)
        {
            AdjustAmbients(PlayerRoom, room);
            AdjustPedestrians(PlayerRoom, room);
            PlayerRoom = room;
        }
    }
    const auto seed = gRandSeed;
    gRandSeed = static_cast<i32>(std::time(nullptr));
    for (i32 i = 0; i < NumPolice; ++i) PoliceVehicles[i].Reset();
    gRandSeed = seed;
    if (PlayerCar)
    {
        PlayerCar->Sim.ICS.Matrix.m3 = PlayerCar->Sim.ResetPosition;
        CullCity()->Camera->GetCameraMatrix()->m3 = PlayerCar->Sim.ResetPosition;
    }
}

void aiMap::Update()
{
    Timer total;
    if (Sim()->IsFullUpdate())
    {
        if (PlayerCar)
        {
            CameraPos = PlayerCar->Sim.ICS.Matrix.m3;
            zAxis = PlayerCar->Sim.ICS.LinearMomentum;
            zAxis *= zAxis.InvMag();
            const f32 speed = PlayerCar->Sim.Speed;
            InvCarSpeed = speed != 0.0f ? 1.0f / speed : 0.0f;
        }
        else
        {
            CameraPos = CullCity()->Camera->GetCameraMatrix()->m3;
            zAxis = ZAXIS;
            InvCarSpeed = 0.0f;
        }
        const i16 room = CullCity()->GetHitId(CameraPos);
        if (room > 0 && room != PlayerRoom && room < CullCity()->RenderWeb.MaxCells &&
            AmbientRoads && PedRoads)
        {
            AdjustPedestrians(PlayerRoom, room);
            AdjustAmbients(PlayerRoom, room);
            PlayerRoom = room;
        }
        _nPedQty = _nAmbientQty = _nRdQty = 0;
        _fPedUpdate = _fAmbientUpdate = 0.0f;
        if (PlayerRoom >= 0 && PlayerRoom < CullCity()->RenderWeb.MaxCells && AmbientRoads && PedRoads)
        {
            const auto& roads = AmbientRoads[PlayerRoom];
            for (i32 i = 0; i < roads.Count; ++i)
            {
                Paths[roads.Indices[i]]->UpdateAmbients();
                ++_nRdQty;
            }
            Timer pedestrian;
            const auto& sidewalks = PedRoads[PlayerRoom];
            for (i32 i = 0; i < sidewalks.Count; ++i)
                Paths[sidewalks.Indices[i]]->UpdatePedestrians();
            _fPedUpdate = pedestrian.Time();
        }
        Timer opposition;
        for (i32 i = 0; i < NumOpponents; ++i) Opponents[i].Update();
        _fOppUpdate = opposition.Time();
        Timer police;
        if (PoliceForce) PoliceForce->Update();
        for (i32 i = 0; i < NumPolice; ++i) PoliceVehicles[i].Update();
        _fCopUpdate = police.Time();
        asNode::Update();
        UpdateCount = static_cast<i16>(UpdateCount + 1);
        UpdateGroup = !UpdateGroup;
    }
    _fTotUpdate = total.Time();
}
'''


_CULL = r'''
namespace {
i16 selectedAmbient {}; // sym_6A794C

template <class F> void drawAiLayer(F draw)
{
    DrawBegin(IDENTITY);
    draw();
    DrawEnd();
}
}

void aiMap::DrawNextVisibleAmbient()
{
    if (++selectedAmbient >= NumAmbients) selectedAmbient = 0;
}

void aiMap::Cull()
{
#ifdef ARTS_DEV_BUILD
    // Developer-only helpers match the supplied aiPath/aiIntersection
    // declarations and aiVehicleOpponent::DrawTargetPt implementation.
    if (DrawAllPaths) drawAiLayer([&] {
        for (i32 i = 0; i < NumIntersections; ++i) Intersections[i]->DrawPaths();
    });
    if (DrawActivePaths && PlayerRoom >= 0) drawAiLayer([&] {
        const auto& roads = (DrawActivePaths == 1 ? AmbientRoads : PedRoads)[PlayerRoom];
        for (i32 i = 0; i < roads.Count; ++i) Paths[roads.Indices[i]]->Draw();
    });
    if (DrawPathNormals) drawAiLayer([&] {
        for (i32 i = 0; i < NumPaths; ++i) Paths[i]->DrawNormals();
    });
    if (DrawIntersectionIds) drawAiLayer([&] {
        for (i32 i = 0; i < NumIntersections; ++i) Intersections[i]->DrawId();
    });
    if (DrawPathIds) drawAiLayer([&] {
        for (i32 i = 0; i < NumPaths; ++i) Paths[i]->DrawId();
    });
#endif
    if (DrawAmbientIds) drawAiLayer([&] {
        for (i32 i = 0; i < NumAmbients; ++i) Ambients[i].DrawId();
        for (i32 i = 0; i < NumPolice; ++i) PoliceVehicles[i].DrawId();
    });
#ifdef ARTS_DEV_BUILD
    if (DrawTargetPoints) drawAiLayer([&] {
        for (i32 i = 0; i < NumOpponents; ++i) Opponents[i].DrawTargetPt();
        for (i32 i = 0; i < NumPolice; ++i) PoliceVehicles[i].DrawTargetPt();
        for (i32 i = 0; i < NumPedestrians; ++i) Pedestrians[i].DrawDebug();
    });
#endif
    if (!DrawBBoxes || NumAmbients <= 0) return;
    if (selectedAmbient >= NumAmbients) selectedAmbient = 0;
    drawAiLayer([&] {
        i32 index = selectedAmbient;
        for (i32 i = 0; i < NumAmbients; ++i, index = (index + 1) % NumAmbients)
        {
            auto& ambient = Ambients[index];
            if (!ambient.Inst || !ambient.Inst->LastDrawLod || !ambient.Matrix)
            {
                if (index == selectedAmbient) DrawNextVisibleAmbient();
                continue;
            }
            auto& m = *ambient.Matrix;
            const auto& eye = CullCity()->Camera->GetCameraMatrix()->m3;
            const auto dx = m.m3.x - eye.x, dz = m.m3.z - eye.z;
            if (dx * dx + dz * dz >= 2500.0f)
            {
                if (index == selectedAmbient) DrawNextVisibleAmbient();
                continue;
            }
            if (index != selectedAmbient)
            {
                ambient.DrawBBox(0);
                continue;
            }
            if (const auto* queue = eqEventHandler::SuperQ)
            {
                const auto* key = queue->key_states_;
                if (key[EQ_KEY_NUMPAD6] || key[EQ_KEY_NUMPAD4] || key[EQ_KEY_NUMPAD8] ||
                    key[EQ_KEY_NUMPAD2] || key[EQ_KEY_NUMPAD1] || key[EQ_KEY_NUMPAD3])
                {
                    ambient.Tries = 0;
                    if (key[EQ_KEY_NUMPAD6] || key[EQ_KEY_NUMPAD4])
                    {
                        const auto angle = Sim()->GetUpdateDelta() * AIMAP.SpeedRacerCheat;
                        m.Rotate(m.m1, angle * (key[EQ_KEY_NUMPAD6] ? -1.5f : 1.5f));
                    }
                    else if (key[EQ_KEY_NUMPAD8]) m.m3 -= m.m2 * 0.5f;
                    else if (key[EQ_KEY_NUMPAD2]) m.m3 += m.m2 * 0.5f;
                    else if (key[EQ_KEY_NUMPAD1]) m.m3 += m.m0 * 0.5f;
                    else m.m3 -= m.m0 * 0.5f;
                    ambient.Impact(1);
                    ambient.Impact(0);
                }
            }
            ambient.DrawBBox(1);
        }
    });
}
'''


_INIT = r'''
namespace {
void addPortalPath(Vector3& point, i32 id, i32 type)
{
    auto* cell = CullCity()->RenderWeb.GetStartCell(point, nullptr, nullptr);
    if (!cell) return;
    const auto n = cell->NumPtlPaths;
    for (u32 i = 0; i < n; ++i)
        if (cell->PtlPaths[i]->PathId == id && cell->PtlPaths[i]->Type == type)
            return;
    if (n == UINT16_MAX)
    {
        Warningf("Too many AI paths in cell %d.", cell->CellIndex);
        return;
    }
    auto** paths = new PtlPath*[n + 1];
    for (u32 i = 0; i < n; ++i) paths[i] = cell->PtlPaths[i];
    paths[n] = new PtlPath {id, type};
    delete[] cell->PtlPaths;
    cell->PtlPaths = paths;
    ++cell->NumPtlPaths;
}

void attachLights(aiMap& map, aiIntersection& junction)
{
    if (junction.TrafficLights) return;
    for (i32 i = 0; i < junction.NumSourcePaths; ++i)
        if (junction.SourcePaths[i]->IntersectionType == AI_INTERSECTION_TRAFFIC_LIGHT)
        {
            junction.TrafficLights = new aiTrafficLightSet(&junction);
            map.AddChild(junction.TrafficLights);
            break;
        }
}

void registerPath(aiPath* path)
{
    for (i32 i = 2; i < path->VertexCount - 1; ++i)
    {
        auto* end = path->CenterVertice(i);
        auto* begin = path->CenterVertice(i - 1);
        if (!begin || !end) continue;
        auto point = *begin + (*end - *begin) * 0.5f;
        addPortalPath(point, path->Id, 1);
    }
}

void linkRoad(aiPath* path, aiPath* other, aiIntersection* source,
              aiIntersection* sink, mmRoadSect& road, i32 direction)
{
    if (!path) return;
    path->Sink = sink;
    path->Source = source;
    path->OncomingPath = other ? other : path;
    path->CalcCenterVerts(road, direction);
    registerPath(path);
}

template <typename T> void configureCarDistance(T& car)
{
    if (MMSTATE.AudFlags & AudManager::GetDSound3DMask())
        car.SetAudioMaxDistance(40000.0f);
    else
    {
        car.SetAudioMinDistance(5000.0f);
        car.SetAudioMaxDistance(10000.0f);
        car.SetAudioCloserMinDistMult(1.05f);
    }
}

i16 population(double n)
{
    return n > 0 ? static_cast<i16>(std::min(n, double(INT16_MAX))) : 0;
}
}

void aiMap::Init(char* raceDir, char* mapFile, char* cityDir, mmCar* car)
{
    if (VehicleMgr) Clean();
    MemStat total("AI Total");
    Intersections = nullptr;
    Paths = nullptr;
    Ambients = nullptr;
    PoliceVehicles = nullptr;
    Opponents = nullptr;
    Pedestrians = nullptr;
    AmbientRoads = PedRoads = nullptr;
    RaceData = nullptr;
    NumIntersections = NumPaths = NumPolice = NumOpponents = NumAmbients = NumPedestrians = 0;
    UpdateCount = 0;
    pFirstAmbient = nullptr;
    auto arg = [](char flag) -> i16 {
        auto* value = GBArgs[flag];
        return value ? static_cast<i16>(value->iValues[0]) : 0;
    };
    DrawAllPaths = arg('m');
    DrawIntersectionIds = arg('i');
    DrawPathIds = arg('p');
    DrawAmbientIds = arg('v');
    DrawPathNormals = arg('n');
    DrawTargetPoints = arg('t');
    DrawActivePaths = DrawBBoxes = 0;

    VehicleMgr = new aiVehicleManager;
    AddChild(VehicleMgr);
    PlayerCar = car;
    auto* loader = Loader();
    std::string binary(mapFile);
    const auto suffix = binary.rfind('.');
    if (suffix != std::string::npos) binary.resize(suffix);
    binary += ".bai";
    if (DevelopmentMode && OutOfDate(binary.data(), mapFile))
    {
        loader->BeginTask(AngelReadString(3));
        MemStat streets("AI ROAD SEGS");
        mmMapData map;
        map.Load(mapFile);
        mmRoadSect road;
        for (i32 i = 0; i < map.GetNumItems(); ++i)
        {
            char path[256];
            const auto* item = map.GetItem(i);
            if (!item || !FindFile(item, cityDir, ".road", 0, path, sizeof(path)) ||
                !road.Load(path) || road.NumVertexs < 3 || road.NumVertexs > INT16_MAX ||
                NumIntersections > INT16_MAX - 2 || NumPaths > INT16_MAX - 2) continue;
            auto* first = road.GetVertex(0, 0, 0);
            auto* last = road.GetVertex(road.NumVertexs - 1, 0, 0);
            if (!first || !last) continue;
            auto* forward = AddAIPath(road, 0, road.NumLanes[0]);
            auto* reverse = AddAIPath(road, 1, road.NumLanes[0]);
            if (!forward && !reverse) continue;
            auto* a = AddIntersection(first);
            auto* b = AddIntersection(last);
            a->AddSourcePath(reverse);
            a->AddSinkPath(forward);
            b->AddSourcePath(forward);
            b->AddSinkPath(reverse);
            linkRoad(forward, reverse, a, b, road, 1);
            linkRoad(reverse, forward, b, a, road, 0);
        }
        for (i32 i = 0; i < NumIntersections; ++i)
        {
            auto& junction = *Intersections[i];
            junction.Init();
            addPortalPath(junction.Pos, junction.Id, 2);
        }
        streets.End();
        loader->EndTask();
        loader->BeginTask(AngelReadString(4));
        {
            MemStat app("AI APP ROAD MAP");
            CreateAmbAppRoadMap();
            CreatePedAppRoadMap();
        }
        loader->EndTask();
        SaveBinary(binary.data());
    }
    else
    {
        MemStat map("AI MAP");
        ReadBinary(binary.data());
        if (!AmbientRoads || !PedRoads) return;
    }

    char race[128];
    switch (MMSTATE.GameMode)
    {
        case mmGameMode::Checkpoint: std::snprintf(race, sizeof(race), "race%d.aimap", MMSTATE.EventId); break;
        case mmGameMode::Circuit: std::snprintf(race, sizeof(race), "circuit%d.aimap", MMSTATE.EventId); break;
        case mmGameMode::Blitz: std::snprintf(race, sizeof(race), "blitz%d.aimap", MMSTATE.EventId); break;
        default: std::strcpy(race, "roam.aimap"); break;
    }
    loader->BeginTask(AngelReadString(5));
    {
        MemStat data("AI RACE DATA");
        RaceData = new aiRaceData(race, raceDir);
    }
    loader->EndTask();
    if (!MMSTATE.NetworkStatus)
    {
        new aiAudioManager;
        AddChild(AIAUDMGRPTR);
    }
    const auto* player = MMCURRPLAYER.GetName();
    BackwardsCheat = !std::strcmp(player, "amizdA eoJ");
    SpeedRacerCheat = !std::strcmp(player, "Speed Racer") ? 10.0f : 1.0f;
    if (SpeedRacerCheat == 10.0f) CHEATING = 1;

    loader->BeginTask(AngelReadString(6));
    {
        MemStat traffic("AI OPPONENTS");
        NumOpponents = population(std::min({double(MMSTATE.MaxOpponents), double(RaceData->Opponents.Size()),
                                             double(mmGame::MaxOpponents)}));
        if (NumOpponents > 0 && !MMSTATE.NetworkStatus && AIAUDMGRPTR) AIAUDMGRPTR->AllocateOpponents();
        Opponents = new aiVehicleOpponent[NumOpponents];
        for (i32 i = 0; i < NumOpponents; ++i)
        {
            Opponents[i].Init(i, RaceData, raceDir);
            configureCarDistance(Opponents[i]);
        }
    }
    loader->EndTask();
    loader->BeginTask(AngelReadString(7));
    {
        MemStat cops("AI COPS");
        PoliceForce = new aiPoliceForce;
        NumPolice = population(RaceData->Police.Size() * std::clamp(double(MMSTATE.CopDensity), 0.0, 1.0));
        if (NumPolice > 0 && !MMSTATE.NetworkStatus && AIAUDMGRPTR) AIAUDMGRPTR->AllocatePolice();
        PoliceVehicles = new aiVehiclePolice[NumPolice];
        for (i32 i = 0; i < NumPolice; ++i)
        {
            PoliceVehicles[i].Init(i, RaceData);
            configureCarDistance(PoliceVehicles[i]);
        }
        CopCount = 0;
        for (i32 i = 0; i < NumPaths; ++i)
        {
            const auto& path = *Path(i);
            if (path.IsBlocked || !path.OncomingPath || path.OncomingPath->IsBlocked ||
                !path.LaneVertices || path.NumLanes < 0 || path.VertexCount < 4) continue;
            const i32 offset = (path.NumLanes + 1) * path.VertexCount - 4;
            if (offset + 1 >= (path.NumLanes + path.NumSidewalks) * path.VertexCount) continue;
            const auto* v = path.LaneVertices + offset;
            auto point = v[0] + (v[1] - v[0]) * 0.75f;
            i16 type {}, index {};
            MapComponent(point, &type, &index, -1);
            if (type == 1) continue;
            Warningf("Path %d, has a cop initial position conflict.", i);
            if (CopCount < i32(ARTS_SIZE(CopPaths))) CopPaths[CopCount++] = static_cast<i16>(i);
        }
    }
    loader->EndTask(0.8f);
    loader->BeginTask(AngelReadString(8));
    {
        MemStat ambient("AI AMBIENT");
        NumAmbients = population(MMSTATE.AmbientCount);
        if (NumAmbients > 0 && !MMSTATE.NetworkStatus && AIAUDMGRPTR) AIAUDMGRPTR->AllocateAmbients();
        Ambients = new aiVehicleAmbient[NumAmbients];
        static char fleet[4][13][16] {
            @CARS@
        };
        constexpr i32 share[] {@SHARE@};
        const auto group = !std::strcmp(player, "Ralph Kramden") ? 1 :
                           !std::strcmp(player, "Tiny Tim") ? 2 :
                           !std::strcmp(player, "Jet Planes") ? 3 : 0;
        // Original x87 evaluation multiplies by binary32 0.01, retaining
        // the extended-precision product until conversion to an integer.
        i32 vehicle = 0;
        for (i32 pass = 0; vehicle < NumAmbients; ++pass)
        {
            const i32 previous = vehicle;
            for (i32 model = 0; model < 13 && vehicle < NumAmbients; ++model)
            {
                if (i32(share[model] * NumAmbients * double(0.01f)) < pass) continue;
                Ambients[vehicle].Init(fleet[group][model], vehicle);
                if (group) CHEATING = 1;
                ++vehicle;
            }
            if (vehicle == previous) break;
        }
        NumAmbients = static_cast<i16>(vehicle);
        if (MMSTATE.AudFlags & AudManager::GetDSound3DMask())
            aiVehicleAmbient::SetAudioMaxDistance(40000.0f);
    }
    loader->EndTask();
    loader->BeginTask(AngelReadString(9), 0.85f);
    {
        MemStat peds("AI PEDS");
        NumPedestrians = MMSTATE.DisablePeds ? 0 : population(double(MMSTATE.PedDensity) * 100.0);
        Pedestrians = new aiPedestrian[NumPedestrians];
        static char people[2][4][16] {
            @PEOPLE@
        };
        auto& names = people[static_cast<i32>(MMSTATE.Weather) > 1];
        for (i32 i = 0; i < NumPedestrians; ++i) Pedestrians[i].Init(names[i % 4], i, !(i & 1));
    }
    loader->EndTask();
    loader->BeginTask(AngelReadString(10), 0.9f);
    {
        MemStat objects("AI COLLIDABLES");
        char sedan[] = "vasedan";
        VehicleMgr->Init(sedan);
    }
    loader->EndTask();
    loader->BeginTask(AngelReadString(11));
    {
        MemStat audio("AI AUDIO");
        new aiPedAudioManager;
        AddChild(AIPEDAUDMGRPTR);
    }
    total.End();
    loader->EndTask();
#ifdef ARTS_DEV_BUILD
    CullMgr()->AddPage([this] { Stats(); });
#endif
    if (PGRAPH) PGRAPH->AddComponent("AI", &_fTotUpdate, Vector3 {1.0f, 0.0f, 0.0f});
}
'''


_SOURCE = r'''
namespace {
template <typename T> void appendRoadItem(T**& items, i16& count, T* value)
{
    if (!value || count == INT16_MAX) return;
    auto** next = new T*[count + 1];
    for (i32 i = 0; i < count; ++i) next[i] = items[i];
    delete[] items;
    next[count++] = value;
    items = next;
}

void measureLine(const Vector3* points, f32* offsets, i32 n)
{
    offsets[0] = 0;
    for (i32 i = 1; i < n; ++i)
        offsets[i] = offsets[i-1] + points[i].Dist(points[i-1]);
}

Vector3 unitRoadDirection(Vector3 vector)
{
    return vector.Mag2() > 0 ? vector * vector.InvMag() : Vector3 {0, 0, 0};
}
}

aiPath* aiMap::AddAIPath(mmRoadSect& road, i32 side, i32 lanes)
{
    if (u32(side) > 1 || !road.NumLanes[side] || NumPaths == INT16_MAX) return nullptr;
    auto* path = new aiPath(NumPaths);
    path->AddPathVerts(road, side, lanes);
    if (!path->VertexCount)
    {
        delete path;
        return nullptr;
    }
    appendRoadItem(Paths, NumPaths, path);
    return path;
}

aiIntersection* aiMap::AddIntersection(Vector3* point)
{
    if (!point) return nullptr;
    if (auto* found = ScanIntersections(*point)) return found;
    return NewIntersection(*point);
}

aiIntersection* aiMap::ScanIntersections(Vector3& point)
{
    for (i32 i = 0; i < NumIntersections; ++i)
        if (Intersections[i]->Pos == point) return Intersections[i];
    return nullptr;
}

aiIntersection* aiMap::NewIntersection(Vector3& point)
{
    if (NumIntersections == INT16_MAX) return nullptr;
    auto* node = new aiIntersection(NumIntersections);
    node->Pos = point;
    appendRoadItem(Intersections, NumIntersections, node);
    return node;
}

void aiIntersection::AddSinkPath(aiPath* path) { appendRoadItem(SinkPaths, NumSinkPaths, path); }
void aiIntersection::AddSourcePath(aiPath* path) { appendRoadItem(SourcePaths, NumSourcePaths, path); }

void aiIntersection::CreateRoadMap()
{
    const i32 n = NumSinkPaths + NumSourcePaths;
    delete[] PathIds;
    delete[] RoadDirections;
    PathIds = n ? new i32[n] : nullptr;
    RoadDirections = n ? new f32[n] : nullptr;
    for (i32 i = 0; i < n; ++i)
    {
        const bool sink = i < NumSinkPaths;
        auto* path = sink ? SinkPaths[i] : SourcePaths[i - NumSinkPaths];
        const i32 vertex = sink ? 1 : path->VertexCount - 2;
        const auto delta = path->CenterVerts[vertex] - path->VertXDirs[vertex] * 0.5f - Pos;
        PathIds[i] = path->Id;
        RoadDirections[i] = std::atan2(delta.x, delta.z);
    }
    // Preserve the original tie order when several roads share a bearing.
    for (i32 i = 0; i < n; ++i)
        for (i32 j = i + 1; j < n; ++j)
            if (RoadDirections[j] < RoadDirections[i])
            {
                std::swap(RoadDirections[i], RoadDirections[j]);
                std::swap(PathIds[i], PathIds[j]);
            }
    for (i32 i = 0; i < NumSourcePaths; ++i)
        SourcePaths[i]->EdgeIndex = std::find(PathIds, PathIds + n, SourcePaths[i]->Id) - PathIds;
    for (i32 i = 0; i < NumSinkPaths; ++i)
        SinkPaths[i]->PathIndex = std::find(PathIds, PathIds + n, SinkPaths[i]->Id) - PathIds;
}

void aiIntersection::Init()
{
    attachLights(AIMAP, *this);
    CreateRoadMap();
    Reset();
    bool deadEnd = !NumSinkPaths || !NumSourcePaths;
    for (i32 i = 0; i < NumSinkPaths; ++i)
        if (SinkPaths[i]->Source == SinkPaths[i]->Sink) deadEnd = true;
    if (deadEnd)
    {
        for (i32 i = 0; i < NumSourcePaths; ++i) SourcePaths[i]->Blocked(true);
        for (i32 i = 0; i < NumSinkPaths; ++i) SinkPaths[i]->Blocked(true);
    }
    for (i32 i = 0; i < NumSourcePaths; ++i)
    {
        auto* source = SourcePaths[i];
        bool canExit = false;
        for (i32 k = 0; k < NumSinkPaths; ++k)
        {
            auto* sink = SinkPaths[k];
            if (!sink->IsBlocked && sink != source->OncomingPath && sink->Id < 9990)
            {
                canExit = true;
                break;
            }
        }
        if (!canExit) source->Blocked(true);
    }
}

void aiPath::AddPathVerts(mmRoadSect& road, i32 side, i32)
{
    // A source sidewalk uses two boundary rows and produces one AI row.
    // Check all rows before taking ownership of the generated arrays.
    const i32 n = road.NumVertexs;
    if (VertexCount || u32(side) > 1 || n < 3 || n > INT16_MAX ||
        road.NumLanes[side] < 1 || road.NumLanes[side] > 4 ||
        !road.GetVertex(n-1, road.NumLanes[side]-1, side) || !road.GetNormal(n-1)) return;
    const i32 other = !side;
    const bool sidewalk = road.NumSidewalks[side] > 0;
    if (sidewalk && !road.GetSidewalkVertex(n-1, 1, side)) return;
    VertexCount = static_cast<i16>(n);
    NumLanes = static_cast<i16>(road.NumLanes[side]);
    NumSidewalks = sidewalk;
    IntersectionType = static_cast<i16>(road.GetIntersectionType(other));
    IsBlocked = IsAlwaysBlocked = static_cast<i16>(road.IsBlocked(side));
    IsPedBlocked = sidewalk ? static_cast<i16>(road.IsPedBlocked(side)) : 1;
    IsDivided = static_cast<i16>(road.IsDivided());
    IsAlley = static_cast<i16>(road.IsAlley());
    HasBridge = 0;
    IsFlat = 1;
    if (NumLanes == 4) SpeedLimit = 27.5f;
    std::memset(StopLightName, 0, sizeof(StopLightName));
    if (auto* name = road.GetStopLightName(other))
        std::snprintf(StopLightName, sizeof(StopLightName), "%s", name);
    road.GetStopLightPos(other, StopLightPos[0], StopLightPos[1]);

    const i32 rows = NumLanes + NumSidewalks;
    LaneVertices = new Vector3[rows*n];
    SubSectionOffsets = new f32[rows*n];
    CenterOffsets = new f32[n];
    VertXDirs = new Vector3[n] {};
    VertZDirs = new Vector3[n] {};
    Normals = new Vector3[n];
    SubSectionDirs = new Vector3[n] {};
    Boundaries = new Vector3[n*2];
    LBoundaries = new Vector3[n];
    for (i32 lane = 0; lane < NumLanes; ++lane)
        for (i32 i = 0; i < n; ++i)
            LaneVertices[lane*n+i] = *road.GetVertex(i, lane, side);
    for (i32 i = 0; i < n; ++i)
    {
        if (sidewalk)
        {
            auto& a = *road.GetSidewalkVertex(i, 0, side);
            auto& b = *road.GetSidewalkVertex(i, 1, side);
            LaneVertices[NumLanes*n+i] = a + (b - a) * 0.5f;
        }
        Normals[i] = *road.GetNormal(side ? n - i - 1 : i);
        if (std::abs(LaneVertices[i].y - LaneVertices[0].y) > 0.25f) IsFlat = 0;
    }
    for (i32 lane = 0; lane < rows; ++lane)
        measureLine(LaneVertices + lane*n, SubSectionOffsets + lane*n, n);
    VertZDirs[1] = unitRoadDirection(LaneVertices[1] - LaneVertices[2]);
    for (i32 i = 2; i < n-1; ++i)
    {
        VertZDirs[i] = unitRoadDirection(LaneVertices[i-1] - LaneVertices[i]);
        SubSectionDirs[i] = unitRoadDirection(LaneVertices[i+1] - LaneVertices[i-1]);
    }
    for (i32 i = 1; i < n-1; ++i) VertXDirs[i].Cross(VertZDirs[i], Normals[i]);
    VertXDirs[n-1] = VertXDirs[n-2];
    VertZDirs[n-1] = VertZDirs[n-2];
    Boundaries[0] = Boundaries[n] = LBoundaries[0] = LaneVertices[0];
    Boundaries[n-1] = Boundaries[2*n-1] = LBoundaries[n-1] = LaneVertices[n-1];
    for (i32 i = 1; i < n-1; ++i)
    {
        const auto extent = VertXDirs[i] * 2.0f;
        Boundaries[i] = sidewalk ? *road.GetSidewalkVertex(i, 0, side) : LaneVertices[i];
        Boundaries[n+i] = sidewalk ? *road.GetSidewalkVertex(i, 1, side) : LaneVertices[i] - extent;
        auto* left = road.NumSidewalks[side] == 2 ? road.GetSidewalkVertex(n-1-i, 1, other) : nullptr;
        LBoundaries[i] = left ? *left : LaneVertices[i] + extent;
    }
}

void aiPath::CalcCenterVerts(mmRoadSect& road, i32 other)
{
    const i32 n = VertexCount;
    const i32 rows = NumLanes + NumSidewalks;
    if (n < 3 || !LaneVertices || !rows || rows > 5) return;
    delete[] CenterVerts;
    CenterVerts = new Vector3[n];
    CenterVerts[0] = LaneVertices[0];
    CenterVerts[n-1] = LaneVertices[n-1];
    for (i32 i = 1; i < n-1; ++i)
    {
        auto* opposite = OncomingPath == this ? nullptr : road.GetVertex(n-1-i, 0, other);
        CenterVerts[i] = opposite ? LaneVertices[i] + (*opposite - LaneVertices[i]) * 0.5f : LaneVertices[i];
    }
    measureLine(CenterVerts, CenterOffsets, n);
    auto width = [&](const Vector3& v) { return std::abs((v - CenterVerts[2]) ^ VertXDirs[2]); };
    RoadLength = NumSidewalks ? width(Boundaries[1]) : 10.0f;
    std::fill_n(LaneWidths, 5, 0.0f);
    std::fill_n(LaneLengths, 10, 0.0f);
    for (i32 row = 0; row < rows; ++row) LaneWidths[row] = width(LaneVertices[row*n + 1]);
    LaneLengths[0] = -RoadLength;
    for (i32 row = 1; row < rows; ++row)
    {
        const f32 edge = LaneWidths[row-1] + (LaneWidths[row] - LaneWidths[row-1]) * 0.5f;
        LaneLengths[2*row-1] = LaneLengths[2*row] = edge;
    }
    LaneLengths[2*rows-1] = RoadLength;
}
'''


_BINARY = r'''
namespace {
// A .bai stores fixed-width scalars, not object images. Allocate the two
// object tables first so a path can refer to a later path or intersection.
struct RoadStream
{
    Stream& stream;
    aiMap& map;
    bool loading;
    // Stream::Size flushes the read buffer and may seek. Query it only
    // once, before the first byte, including for archive-backed maps.
    i32 end = loading ? stream.Size() : 0;

    bool available(u64 bytes)
    {
        if (!loading) return true;
        const i32 at = stream.Tell();
        return at >= 0 && end >= at && bytes <= static_cast<u64>(end - at);
    }

    template <typename T> bool items(T* values, usize count)
    {
        if (!count) return true;
        if (!values || count > INT32_MAX / sizeof(T)) return false;
        const auto bytes = static_cast<isize>(count * sizeof(T));
        return (loading ? stream.Read(values, bytes) : stream.Write(values, bytes)) == bytes;
    }
    template <typename T> bool field(T& value) { return items(&value, 1); }

    template <typename T> bool array(T*& values, usize count)
    {
        if (loading)
        {
            if (!available(static_cast<u64>(count) * sizeof(T))) return false;
            values = count ? new T[count] : nullptr;
        }
        return items(values, count);
    }

    template <typename T> bool reference(T*& value, T** table, i32 limit)
    {
        if (!loading && !value) return false;
        i32 id = loading ? 0 : value->Id;
        if (!field(id)) return false;
        if (loading)
        {
            if (id < 0 || id >= limit || !table || !table[id]) return false;
            value = table[id];
        }
        return true;
    }

    bool path(aiPath& p)
    {
        if (!field(p.Id) || !field(p.VertexCount) || !field(p.NumLanes) || !field(p.NumSidewalks) ||
            !field(p.StopLightIndex) || !field(p.IntersectionType) || !field(p.IsAlwaysBlocked) ||
            !field(p.IsPedBlocked) || !field(p.IsDivided) || !field(p.IsFlat) || !field(p.HasBridge) ||
            !field(p.IsAlley) || !field(p.RoadLength) || !field(p.SpeedLimit) || !field(p.StopLightName) ||
            !reference(p.OncomingPath, map.Paths, map.NumPaths) || !field(p.EdgeIndex) || !field(p.PathIndex))
            return false;
        if (p.VertexCount < 2 || p.NumLanes < 0 || p.NumLanes > 4 || p.NumSidewalks < 0) return false;
        const usize n = p.VertexCount;
        const usize total = (p.NumLanes + p.NumSidewalks) * n;
        if (!available(92 + 100 * n + 16ULL * total) ||
            !array(p.SubSectionOffsets, total) || !array(p.CenterOffsets, n) ||
            !reference(p.Sink, map.Intersections, map.NumIntersections) ||
            !reference(p.Source, map.Intersections, map.NumIntersections) ||
            !array(p.LaneVertices, total) || !array(p.CenterVerts, n) || !array(p.VertXDirs, n) ||
            !array(p.Normals, n) || !array(p.VertZDirs, n) || !array(p.SubSectionDirs, n) ||
            !array(p.Boundaries, 2*n) || !array(p.LBoundaries, n) || !field(p.StopLightPos) ||
            !field(p.LaneWidths) || !field(p.LaneLengths)) return false;
        if (loading)
        {
            p.IsBlocked = p.IsAlwaysBlocked;
            if (p.IntersectionType == AI_INTERSECTION_TRAFFIC_LIGHT &&
                !std::memchr(p.StopLightName, 0, sizeof(p.StopLightName))) return false;
            // ReadBinary, loc_43DFB6: path 102 moves two vertices in each
            // vehicle lane three units back along their local Z directions.
            if (p.Id == 102 && n > 2)
                for (i32 lane = 0; lane < p.NumLanes; ++lane)
                    for (usize i = 1; i <= 2; ++i)
                        p.LaneVertices[lane*n+i] -= p.VertZDirs[i] * 3.0f;
        }
        return true;
    }

    bool links(aiPath**& paths, i16& count)
    {
        if (!field(count) || count < 0 || !available(4 * count)) return false;
        if (loading) paths = count ? new aiPath*[count] {} : nullptr;
        for (i32 i = 0; i < count; ++i)
            if (!paths || !reference(paths[i], map.Paths, map.NumPaths)) return false;
        return true;
    }

    bool junction(aiIntersection& j)
    {
        if (!field(j.Id) || !field(j.Pos) || !links(j.SinkPaths, j.NumSinkPaths) ||
            !links(j.SourcePaths, j.NumSourcePaths)) return false;
        const usize n = j.NumSinkPaths + j.NumSourcePaths;
        return array(j.PathIds, n) && array(j.RoadDirections, n);
    }

    bool roads(CArrayList*& cells, i32 count)
    {
        if (loading) cells = new CArrayList[count];
        if (!cells) return false;
        for (i32 i = 0; i < count; ++i)
        {
            auto& roads = cells[i];
            if (!field(roads.Count) || roads.Count < 0 || !array(roads.Indices, roads.Count)) return false;
            for (i32 k = 0; k < roads.Count; ++k)
                if (roads.Indices[k] < 0 || roads.Indices[k] >= map.NumPaths) return false;
        }
        return true;
    }

    bool transfer()
    {
        i16 nodes = map.NumIntersections, paths = map.NumPaths;
        if (!field(nodes) || !field(paths) || nodes < 0 || paths < 0 ||
            !available(18 * nodes + 168 * paths + 4)) return false;
        if (loading)
        {
            map.NumIntersections = nodes;
            map.NumPaths = paths;
            map.Intersections = new aiIntersection*[nodes];
            map.Paths = new aiPath*[paths];
            for (i32 i = 0; i < nodes; ++i) map.Intersections[i] = new aiIntersection(i);
            for (i32 i = 0; i < paths; ++i) map.Paths[i] = new aiPath(i);
        }
        for (i32 i = 0; i < paths; ++i)
            if (!map.Paths[i] || !path(*map.Paths[i]) || map.Paths[i]->Id != i) return false;
        for (i32 i = 0; i < nodes; ++i)
            if (!map.Intersections[i] || !junction(*map.Intersections[i]) || map.Intersections[i]->Id != i)
                return false;
        i32 count = CullCity()->RenderWeb.MaxCells;
        if (!field(count) || count < 0 || count != CullCity()->RenderWeb.MaxCells || !available(8ULL * count) ||
            !roads(map.AmbientRoads, count) || !roads(map.PedRoads, count)) return false;
        // Publish the cell associations only after both tables are complete.
        if (loading)
        {
            for (i32 i = 0; i < paths; ++i) registerPath(map.Paths[i]);
            for (i32 i = 0; i < nodes; ++i)
            {
                attachLights(map, *map.Intersections[i]);
                addPortalPath(map.Intersections[i]->Pos, i, 2);
            }
        }
        return true;
    }
};
}

void aiMap::ReadBinary(char* file)
{
    auto stream = arts_fopen(file, "r");
    if (!stream || !RoadStream {*stream, *this, true}.transfer())
    {
        Warningf("Cannot load AI road map '%s'.", file);
        Clean();
    }
}

void aiMap::SaveBinary(char* file)
{
    auto stream = arts_fopen(file, "w");
    if (!stream || !RoadStream {*stream, *this, false}.transfer())
        Warningf("Cannot save AI road map '%s'.", file);
}

void aiPath::ReadBinary(Stream* stream)
{
    if (!stream || !RoadStream {*stream, AIMAP, true}.path(*this)) Warningf("Invalid binary AI path.");
}

void aiPath::SaveBinary(Stream* stream)
{
    if (!stream || !RoadStream {*stream, AIMAP, false}.path(*this)) Warningf("Cannot save AI path %d.", Id);
}

void aiIntersection::ReadBinary(Stream* stream)
{
    if (stream)
    {
        RoadStream data {*stream, AIMAP, true};
        if (data.junction(*this))
        {
            attachLights(AIMAP, *this);
            return;
        }
    }
    Warningf("Invalid binary AI intersection.");
}

void aiIntersection::SaveBinary(Stream* stream)
{
    if (!stream || !RoadStream {*stream, AIMAP, false}.junction(*this))
        Warningf("Cannot save AI intersection %d.", Id);
}
'''


_ADJUST = r'''
namespace {
bool validLane(aiPath& path, i32 lane)
{
    return lane >= 0 && lane < path.NumLanes && lane < 4;
}
}

void aiPath::AddVehicle(aiVehicleSpline* vehicle, i32 lane, f32 distance)
{
    if (!vehicle || !validLane(*this, lane) || NumVehicles[lane] == INT16_MAX) return;
    // Front-to-back along Prev, ordered by decreasing distance. Equal
    // distances retain insertion order. A lane change may use two lists.
    auto* behind = Splines[lane];
    aiVehicleSpline* ahead = nullptr;
    for (i32 i = 0; i < NumVehicles[lane] && behind; ++i)
    {
        if (behind == vehicle) return;
        if (distance > behind->RailSet.RoadDist) break;
        ahead = behind;
        behind = behind->Prev[lane];
    }
    vehicle->Next[lane] = ahead;
    vehicle->Prev[lane] = behind;
    if (behind) behind->Next[lane] = vehicle;
    else Vehicles[lane] = vehicle;
    if (ahead) ahead->Prev[lane] = vehicle;
    else Splines[lane] = vehicle;
    ++NumVehicles[lane];
}

i32 aiPath::RemoveVehicle(aiVehicleSpline* vehicle, i32 lane)
{
    if (!vehicle || !validLane(*this, lane)) return 0;
    auto* entry = Splines[lane];
    for (i32 i = 0; i < NumVehicles[lane] && entry; ++i, entry = entry->Prev[lane])
    {
        if (entry != vehicle) continue;
        auto* ahead = entry->Next[lane];
        auto* behind = entry->Prev[lane];
        // The front car's Next may already be on the following road.
        if (ahead && ahead->RailSet.CurLink && entry->RailSet.CurLink &&
            ahead->RailSet.CurLink->Id == entry->RailSet.CurLink->Id) ahead->Prev[lane] = behind;
        if (behind) behind->Next[lane] = ahead;
        if (entry == Splines[lane]) Splines[lane] = behind;
        if (entry == Vehicles[lane]) Vehicles[lane] = NumVehicles[lane] == 1 ? nullptr : ahead;
        entry->Next[lane] = entry->Prev[lane] = nullptr;
        --NumVehicles[lane];
        return 1;
    }
    return 0;
}

void aiPath::PopVehicle(aiVehicleSpline* vehicle, i32 lane)
{
    if (!vehicle || !validLane(*this, lane) || NumVehicles[lane] <= 0) return;
    if (vehicle != Splines[lane])
    {
        RemoveVehicle(vehicle, lane);
        return;
    }
    auto* behind = vehicle->Prev[lane];
    if (NumVehicles[lane] > 1 && !behind) return;
    if (--NumVehicles[lane] == 0)
        Vehicles[lane] = Splines[lane] = nullptr;
    else
    {
        Splines[lane] = behind;
        behind->Next[lane] = nullptr;
    }
    vehicle->Next[lane] = vehicle->Prev[lane] = nullptr;
}

i32 aiMap::NumCars(i32 id, f32 spacing, f32 density)
{
    if (id < 0 || id >= NumPaths || !(spacing > 0.0f)) return 0;
    auto* path = Paths[id];
    if (!path || path->VertexCount < 3 || !path->SubSectionOffsets) return 0;
    const double count = double(path->SubSectionLength(1, path->VertexCount - 2)) * density / spacing;
    return count > 0.0 && std::isfinite(count) ? static_cast<i32>(std::min(count, double(INT16_MAX))) : 0;
}

void aiMap::AdjustPedestrians(i32 from, i32 to)
{
    if (!PedRoads || !Pedestrians || !NumPedestrians || to < 0 || to >= CullCity()->RenderWeb.MaxCells)
        return;
    auto& current = PedRoads[to];
    auto* old = from > 0 && from < CullCity()->RenderWeb.MaxCells ? &PedRoads[from] : nullptr;
    // The original used a fixed 256-entry scratch list. Keep table order
    // for larger maps as well, and bound the search for an open sidewalk.
    std::vector<aiPath*> incoming;
    for (i32 i = 0; i < current.Count; ++i)
    {
        const auto id = current.Indices[i];
        if (id >= 0 && id < NumPaths && (!old || !FindRoad(old, id))) incoming.push_back(Paths[id]);
    }
    usize cursor = !old && incoming.size() > 1 ? 1 : 0;
    auto next = [&]() -> aiPath* {
        for (usize i = 0; i < incoming.size(); ++i)
        {
            auto* path = incoming[cursor];
            if (++cursor == incoming.size()) cursor = 0;
            if (path && !path->IsPedBlocked && !path->HasBridge && path->NumSidewalks > 0 &&
                path->VertexCount >= 4 && path->SubSectionOffsets && path->LaneVertices) return path;
        }
        return nullptr;
    };
    if (!old)
    {
        for (i32 i = 0; i < NumPedestrians; ++i)
        {
            if (auto* path = next()) Pedestrians[i].Reset(path);
            else AddPedestrian(Pedestrians + i);
        }
        return;
    }
    for (i32 i = 0; i < old->Count; ++i)
    {
        const auto id = old->Indices[i];
        if (id < 0 || id >= NumPaths || FindRoad(&current, id)) continue;
        auto* road = Paths[id];
        for (auto* ped = road->Peds; ped;)
        {
            auto* following = ped->NextAvailable;
            road->RemovePedestrian(ped);
            if (auto* path = next()) ped->Reset(path);
            else AddPedestrian(ped);
            ped = following;
        }
    }
    cursor = 0;
    for (auto* ped = field_6C; ped;)
    {
        auto* path = next();
        if (!path) break;
        auto* following = ped->NextAvailable;
        RemovePedestrian(ped);
        ped->Reset(path);
        ped = following;
    }
}

void aiMap::AdjustAmbients(i32 from, i32 to)
{
    if (!AmbientRoads || !RaceData || to < 0 || to >= CullCity()->RenderWeb.MaxCells) return;
    auto& current = AmbientRoads[to];
    auto* old = from >= 0 && from < CullCity()->RenderWeb.MaxCells ? &AmbientRoads[from] : nullptr;
    if (from > 0 && old)
    {
        for (i32 i = 0; i < old->Count; ++i)
        {
            const auto id = old->Indices[i];
            if (id < 0 || id >= NumPaths || FindRoad(&current, id)) continue;
            auto* path = Paths[id];
            for (i32 lane = 0; validLane(*path, lane); ++lane)
            {
                for (auto* vehicle = path->Splines[lane]; vehicle;)
                {
                    auto* behind = vehicle->Prev[lane];
                    path->PopVehicle(vehicle, lane);
                    if (lane == vehicle->RailSet.CurLane)
                    {
                        if (auto* inst = vehicle->Inst; inst && inst->ChainId >= 0)
                        {
                            if (auto* entity = inst->GetEntity()) entity->DetachMe();
                            CullCity()->ObjectsChain.Unparent(inst);
                        }
                        AddAmbient(vehicle);
                    }
                    vehicle = behind;
                }
            }
        }
    }
    auto* vehicle = pFirstAmbient;
    for (i32 i = 0; i < current.Count && vehicle; ++i)
    {
        const auto id = current.Indices[i];
        if (id < 0 || id >= NumPaths || (old && FindRoad(old, id))) continue;
        auto* path = Paths[id];
        if (path->IsBlocked || path->HasBridge || path->NumLanes <= 0) continue;
        f32 density = RaceData->Density;
        for (i32 j = 1; j <= RaceData->Exceptions.Size(); ++j)
        {
            auto* entry = static_cast<TrafficException*>(RaceData->Exceptions.Access(j));
            if (entry && entry->id == id)
            {
                density = entry->value;
                break;
            }
        }
        const i32 count = NumCars(id, 8.0f, density * MMSTATE.AmbientDensity);
        if (!count) continue;
        for (i32 lane = 0; validLane(*path, lane); ++lane)
        {
            const auto start = lane * path->VertexCount + 1;
            const f32 spacing = path->SubSectionLength(start, start + path->VertexCount - 3) / (count + 1);
            for (i32 k = 1; k <= count; ++k)
            {
                if (!vehicle) return;
                auto* next = vehicle->Next[0];
                auto& rail = vehicle->RailSet;
                rail.CurLane = rail.TargetLane = static_cast<i16>(lane);
                rail.CurLink = path;
                rail.RoadDist = spacing * (k + std::sin(frand() * 6.28f) * 0.5f);
                if (!ChooseNextLaneLink(&rail)) break;
                Vector3 point;
                rail.CalcRailPosition(point, rail.RoadDist);
                bool occupied = false;
                for (i32 n = 0; n < NumOpponents; ++n)
                {
                    if (Opponents[n].Car.Sim.ICS.Matrix.m3.Dist2(point) < 2500.0f)
                    {
                        occupied = true;
                        break;
                    }
                }
                if (occupied) continue;
                RemoveAmbient(vehicle);
                if (!vehicle->Type()) vehicle->Reset();
                else rail.CurLink->AddVehicle(vehicle, rail.CurLane, rail.RoadDist);
                if (vehicle->Inst) CullCity()->ReparentObject(vehicle->Inst);
                vehicle = next;
            }
        }
    }
}
'''


_RACE = r'''
namespace {
struct TrafficException { i32 id; f32 value; i32 flags; };
static_assert(sizeof(TrafficException) == 12 && sizeof(PoliceRaceData) == 56 && sizeof(OpponentRaceData) == 68);

struct RaceLine
{
    const char* cursor;

    bool number(i32& out)
    {
        char* end;
        errno = 0;
        const auto value = std::strtol(cursor, &end, 10);
        if (errno || end == cursor || value < INT32_MIN || value > INT32_MAX) return false;
        cursor = end;
        out = static_cast<i32>(value);
        return true;
    }

    bool number(f32& out)
    {
        char* end;
        errno = 0;
        const auto value = std::strtof(cursor, &end);
        if (errno || end == cursor || !std::isfinite(value)) return false;
        cursor = end;
        out = value;
        return true;
    }

    template <usize N> bool word(char (&out)[N])
    {
        const char* ws = " \t\n\r";
        cursor += std::strspn(cursor, ws);
        const auto len = std::strcspn(cursor, ws);
        if (!len || len >= N) return false;
        std::memcpy(out, cursor, len);
        out[len] = '\0';
        cursor += len;
        return true;
    }
};

template <typename T> void releaseRaceList(List& list)
{
    // List::Access is one-based. Kill only frees list nodes, so preserve
    // the values until they have been released.
    while (list.Size())
    {
        delete static_cast<T*>(list.Access(1));
        list.Delete(1);
    }
}
}

aiRaceData::aiRaceData(char* race, char* dir) : Density(0.0f), SpeedLimit(0.0f)
{
    const auto folder = std::string("race\\") + dir;
    char source[256];
    const bool professional = MMSTATE.Difficulty == mmSkillLevel::Professional &&
        FindFile((std::string(race) + "_p").c_str(), folder.c_str(), nullptr, 0, source, sizeof(source));
    if (!professional && !FindFile(race, folder.c_str(), nullptr, 0, source, sizeof(source))) return;
    auto stream = arts_fopen(source, "r");
    if (!stream) return;
    char line[128];
    auto read = [&]() {
        const auto size = stream->Gets(line, sizeof(line));
        if (size >= isize(sizeof(line) - 1)) line[0] = 0;
        return size > 0;
    };
    while (read())
    {
        if (!std::strncmp(line, "[Density]", 9))
        {
            if (read()) RaceLine {line}.number(Density);
            continue;
        }
        if (!std::strncmp(line, "[Speed Limit]", 13))
        {
            if (read()) RaceLine {line}.number(SpeedLimit);
            continue;
        }
        const bool exceptions = !std::strncmp(line, "[Exceptions]", 12);
        const bool police = !std::strncmp(line, "[Police]", 8);
        if (!exceptions && !police && std::strncmp(line, "[Opponent]", 10)) continue;
        i32 count;
        if (!read() || !RaceLine {line}.number(count)) continue;
        while (count > 0 && read())
        {
            // Comment rows are counted only in the exceptions section.
            if (exceptions || *line != '#') --count;
            if (*line == '#') continue;
            RaceLine field {line};
            if (exceptions)
            {
                TrafficException record {};
                if (field.number(record.id) && field.number(record.value) && field.number(record.flags))
                    Exceptions.Append(new TrafficException(record));
            }
            else if (police)
            {
                PoliceRaceData record {};
                if (!field.word(record.Model) || !field.number(record.Position.x) ||
                    !field.number(record.Position.y) || !field.number(record.Position.z) ||
                    !field.number(record.Rotation) || !field.number(record.Type)) continue;
                record.Rotation *= @ANGLE@;
                if (!field.number(record.BehaviourFlags)) record.BehaviourFlags = 15;
                Police.Append(new PoliceRaceData(record));
            }
            else
            {
                OpponentRaceData record {};
                if (!field.word(record.Model) || !field.word(record.PathFile)) continue;
                if (!field.number(record.MaxThrottle)) record.MaxThrottle = 1.0f;
                char path[256];
                if (FindFile(record.PathFile, folder.c_str(), nullptr, 0, path, sizeof(path)))
                    Opponents.Append(new OpponentRaceData(record));
            }
        }
    }
}

aiRaceData::~aiRaceData()
{
    releaseRaceList<TrafficException>(Exceptions);
    releaseRaceList<PoliceRaceData>(Police);
    releaseRaceList<OpponentRaceData>(Opponents);
}
'''
