"""Check CRT slot coverage and exercise deferred construction, allocation and teardown."""
from collections import defaultdict
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

if __package__:
    from . import startup, statics
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import startup
    import statics
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class StartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (CODE / "game.asm").read_text()
        cls.cpp = startup.generate(cls.assembly)

    def test_slots(self):
        # Existing effects, physics, texture and model loaders own these tables.
        existing_tables = {145, 162, 185, 186, 187, 199}
        rows = list(statics.inventory(self.assembly, CODE))
        expected = [r["order"] for r in rows if r["status"] == "unported" and
                    r["kind"] not in ("metadata type", "class registration") and r["order"] not in existing_tables]
        self.assertEqual(expected, list(startup.CALLBACKS))
        self.assertEqual(len(expected), 36)
        self.assertEqual([r["order"] for r in rows if r["order"] in expected and r["cleanup"]],
                         sorted([19, 65, 110, *startup._HASHES]))
        self.assertEqual(re.findall(r"^void (mm1\w+)\(\)$", self.cpp, re.M), list(startup.CALLBACKS.values()))
        self.assertNotIn("GameStaticInit", self.cpp)
        with self.assertRaises(ValueError):
            startup.generate(self.assembly.replace("_$E189", "_$E188"))

    def test_declarations(self):
        ports = {}
        for name, (digest, patch) in startup.PORTS.items():
            raw = (CODE / name).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            ports[name] = patch(raw.decode())
            self.assertNotEqual(ports[name], raw.decode())
            with self.assertRaises(ValueError):
                patch("")
        self.assertIn("extern aiMap& AIMAP;", ports["mmai/aiMap.h"])
        self.assertIn("i16 SoundId;", ports["mmai/aiVehicleMGR.h"])
        self.assertIn("f32 field_404;\n    f32 field_408;", ports["mmanim/bridge.h"])

    def test_vehicle(self):
        fields = re.findall(r'MetaClass::DeclareNamedTypedField\("(\w+)"', self.cpp)
        self.assertEqual(fields, ("NodeName Size MaxAngClamp Mass Friction Elasticity SoundId MaxDamage PtxThresh "
                                  "Spring Damping SuspensionLimit RubberSpring RubberDamp TireRadius FLOff FROff "
                                  "BLOff BROff BBLOff BBROff").split())
        self.assertIn('aiVehicleData::DeclareFields, GetMetaClass<asNode>()', self.cpp)
        self.assertIn('offsetof(asNode, node_name_)', self.cpp)
        self.assertIn('CreateMetaType<i16>()', self.cpp)
        self.assertIn('path.SaveName(name, 0, "tune"', self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_lifetimes(self):
        # Real hash implementation and normal table, instrumented base lifetimes.
        field_names = defaultdict(list)
        body = self.cpp[self.cpp.index(startup._OWNERS):]
        for owner, name in re.findall(r"^f32 (\w+)::(\w+) ", body, re.M):
            field_names[owner].append(name)
        owners = "".join(f"struct {name} {{ static f32 {', '.join(fields)}; }};\n"
                         for name, fields in field_names.items())
        hash_source = (CODE / "data7/hash.cpp").read_text()
        hash_source = hash_source.replace('#include "hash.h"', '#include "data7/hash.h"')
        hash_source = hash_source.replace("void HashTable::RemoveMe()\n{", """void HashTable::RemoveMe()
{
    assert(First == this && tableCount && order[--tableCount] == this);""")
        profile = (CODE / "mmcityinfo/playerdata.h").read_text()
        fields = profile[profile.index("    char PlayerName["):profile.index("};\n\ncheck_size(mmPlayerData")]
        owners += PROFILE.replace("@FIELDS@", fields)
        owners += "struct aiMap {\n" + AI_MAP_FIELDS + "\n};\n"
        map_header = startup.PORTS["mmai/aiMap.h"][1]((CODE / "mmai/aiMap.h").read_text())
        map_fields = map_header.split("    aiVehicleManager* VehicleMgr;", 1)[1].split("private:", 1)[0]
        owners = owners.replace("@MAP_FIELDS@", map_fields)
        run = []
        for n, name in startup.CALLBACKS.items():
            run.append(f"    {name}();")
            if n in startup._HASHES:
                for _, ref, size in startup._HASHES[n]:
                    run.append(f"    checkTable({ref}, {size});")
            if n in (19, 65, 110, 222) or n in startup._HASHES:
                run.append(f"    {name}();")  # A repeated call must not register a second destructor.
        footer = CHECKS.replace("@RUN@", "\n".join(run))
        cpp = PRELUDE + hash_source + owners + body + footer
        self.compile_and_run(cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_race_inputs(self):
        # Use the supplied List implementation and actual race data layouts.
        listing = startup.PORTS["data7/list.h"][1]((CODE / "data7/list.h").read_text())
        listing = listing.split("#pragma once", 1)[1]
        listing += (CODE / "data7/list.cpp").read_text().replace('#include "list.h"', '')
        listing += (CODE / "mmai/aiData.h").read_text().split('#include "data7/list.h"', 1)[1]
        body = self.cpp[self.cpp.index("namespace {\nstruct TrafficException"):self.cpp.index("namespace {\nvoid addPortalPath")]
        self.compile_and_run(listing + RACE_PROBES + body + RACE_CHECKS)

    def map_code(self):
        def header(name):
            raw = (CODE / name).read_text()
            return startup.PORTS[name][1](raw).split("#pragma once", 1)[1]

        fields = header("mmai/aiMap.h").split("    aiVehicleManager* VehicleMgr;", 1)[1].split("private:", 1)[0]
        declarations = (header("mmai/arraylist.h") + header("mmai/aiPath.h") +
                        MAP_PROBES.replace("@MAP_FIELDS@", fields))
        return (declarations + startup._ROADS + startup._TRAFFIC + startup._MAP + startup._CULL +
                startup._init(self.assembly) + startup._SOURCE)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_map(self):
        self.compile_and_run(self.map_code() + MAP_CHECKS)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_traffic(self):
        self.compile_and_run("#define TEST_TRAFFIC\n" + self.map_code() + TRAFFIC_PROBES +
                             startup._ADJUST + TRAFFIC_CHECKS)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_source_roads(self):
        self.compile_and_run("#define TEST_BINARY\n" + self.map_code() + BINARY_STREAM +
                             startup._BINARY + SOURCE_CHECKS)

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_binary(self):
        # Build the fixture independently from the C++ writer. Every vector
        # has distinct components to detect field reordering or wrong strides.
        data = struct.pack("<hh", 2, 2)
        for i in range(2):
            data += struct.pack("<12hff32siii", i, 4, 1, 1, -1, i, i, 1, 0, 1, 0, 1,
                                150., 17., b"light", 1-i, 0, i)
            data += struct.pack("<12fii", *range(12), i, 1-i)
            data += struct.pack("<141f", *range(141))
        self.assertEqual(len(data), 1396)
        for i in range(2):
            data += struct.pack("<hfffhihi2i2f", i, 4., 5., 6., 1, i, 1, 1-i, i, 1-i, 0.25, 0.75)
        data += struct.pack("<8i", 2, 0, 2, 1, 0, 1, 0, 0)
        checks = BINARY_CHECKS.replace("@BYTES@", ",".join(map(str, data)))
        self.compile_and_run("#define TEST_BINARY\n" + self.map_code() + BINARY_STREAM + startup._BINARY + checks)

    def compile_and_run(self, cpp):
        scratch = TEST_ROOT / "startup"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            exe = Path(tmp) / "check"
            subprocess.run(["c++", "-m32", "-msse2", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                            "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-", "-o", str(exe)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp, text=True, check=True, timeout=25)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


PRELUDE = r'''
#include <cassert>
#include <cmath>
#include <cstdlib>
#include <new>
#include <utility>
#include "data7/hash.h"
#include "mmcity/heap.h"
#include "agiworld/mmx.h"
#include "agiworld/packnorm.cpp"
mmx UnpackNormalMMX[198] {};
mmHeap<i32> mmInstanceHeap {};
HashTable* order[13] {};
static i32 tableCount, countCpu, aiConstructed, aiDestroyed, live, names;
char* arts_strdup(const char* src) { ++names; return ::strdup(src); }
void arts_free(void* ptr) { --names; std::free(ptr); }
struct initHaveMMX { initHaveMMX() { ++countCpu; } };
class aiVehicleManager;
class aiRaceData;
class aiIntersection;
class aiPath;
class aiVehicleAmbient;
class aiVehicleSpline;
class aiPoliceForce;
class aiVehiclePolice;
class aiVehicleOpponent;
class aiPedestrian;
class mmCar;
class CArrayList;
'''

AI_MAP_FIELDS = r'''
    aiVehicleManager* VehicleMgr;
@MAP_FIELDS@
    aiMap();
    int nonce = ++aiConstructed;
    ~aiMap() { assert(!tableCount && !live); ++aiDestroyed; }
'''

PROFILE = r'''
struct mmInfoBase {
    i32 serial;
    char FilePath[128] {};
    i32 Type {1234};
    mmInfoBase(): serial(++live) {}
    mmInfoBase(const mmInfoBase& o): serial(++live), Type(o.Type) { std::memcpy(FilePath,o.FilePath,128); }
    ~mmInfoBase() { assert(serial==live); --live; }
};
struct mmPlayerRecord : mmInfoBase {
    mmPlayerRecord();
    mmPlayerRecord(const mmPlayerRecord&);
    void Reset();
    void operator=(mmPlayerRecord&);
    u8 gap88[0x5c];
};
struct mmPlayerData: mmInfoBase {
    mmPlayerData();
    ~mmPlayerData();
@FIELDS@
};
static_assert(sizeof(mmPlayerData)==0x2178);
'''

CHECKS = r'''
static void checkTable(HashTable& h, i32 expected)
{
    i32 buckets;
    std::memcpy(&buckets, &h, 4);
    assert(buckets == expected && tableCount < 13);
    order[tableCount++] = &h;
    assert(h.Insert("name", &h));
    assert(h.Access("name") == &h);
}
static void finished()
{
    assert(!live && !tableCount && !names && aiDestroyed == 1);
    u8* base;
    std::memcpy(&base, &mmInstanceHeap, sizeof(base));
    assert(!base);
}
int main()
{
    assert(!aiConstructed && !live && !tableCount && !countCpu);
    assert(std::atexit(finished) == 0);
    u8* p = new u8[128];
    std::memcpy(&mmInstanceHeap, &p, sizeof(p));
    for (auto& v : UnpackNormalMMX) v.m16[3] = 0x5555;
@RUN@
    assert(tableCount == 13 && live == 37 && aiConstructed == 1 && countCpu == 1);
    auto& player = MMCURRPLAYER;
    assert(player.serial == 1 && player.Type == 1 && !player.Loaded);
    assert(!*player.PlayerName && !*player.FileName && !*player.NetName && !*player.LastCarPicked);
    assert(player.Difficulty == 0 && player.Progress == 7 && player.LastGamePicked == 1);
    assert(player.CheckpointRecords[0].serial == 2 && player.CircuitRecords[0].serial == 14);
    assert(player.BlitzRecords[11].serial == 37);
    auto& source = player.CircuitRecords[5];
    auto& dest = player.BlitzRecords[0];
    for (auto v : source.gap88) assert(!v);
    source.Type = 888;
    std::memset(source.gap88, 0xcc, sizeof(source.gap88));
    source.gap88[10] = 0;
    mmPlayerRecord copy(source);
    assert(copy.Type == source.Type && !std::memcmp(copy.gap88, source.gap88, 92));
    dest = source;
    assert(dest.Type == 1234);
    for (int i = 0; i < 92; ++i) assert(dest.gap88[i] == (i >= 10 && i < 84 ? 0 : 0xcc));
    dest.Reset();
    for (auto v : dest.gap88) assert(!v);
    for (int i = 0; i < 198; ++i)
    {
        auto& p = UnpackNormalMMX[i];
        auto& v = UnpackNormal[i];
        assert(p.m16[0] == u16(i32(v.z * 16384)) && p.m16[1] == u16(i32(v.y * 16384)));
        assert(p.m16[2] == u16(i32(v.x * 16384)) && p.m16[3] == 0x5555);
    }
    assert(UIMenu::UI_RIGHT_MARGIN == 1.0f - UIMenu::UI_LEFT_MARGIN);
    assert(std::abs(dword_705E4C * flt_705E48 - 1.0f) < 1e-6f);
}
'''


MAP_PROBES = r'''
#include <cassert>
#include <cmath>
#include <ctime>
#include <string>
#include <algorithm>
#include <cstdio>
#include <vector>
#include "vector7/matrix34.h"
#include "mmai/aiIntersection.h"
#include "eventq7/keys.h"
f32 Vector3::InvMag() const { return 1.0f / std::sqrt(x*x + y*y + z*z); }
f32 Vector3::Dist(const Vector3& other) const { return std::sqrt(Dist2(other)); }
Vector3 ZAXIS {0, 0, 1};
static int adjusted, removed, rendered, baseUpdates, unparented, detached, impacts, labels;
static int gRandSeed = 123;
void Displayf(const char*, ...) {}
void DrawBegin(const Matrix34&) { ++rendered; }
void DrawEnd() { --rendered; }
void Matrix34::Rotate(const Vector3&, f32) { assert(false); }
struct eqEventHandler { u8 key_states_[256] {}; static eqEventHandler* SuperQ; } keys;
eqEventHandler* eqEventHandler::SuperQ = &keys;
struct Clock { bool full; bool IsFullUpdate() { return full; } f32 GetUpdateDelta() { return .01f; } } sim;
Clock* Sim() { return &sim; }
struct Timer { f32 Time() { return .125f; } };
struct CameraProbe { Matrix34 matrix; Matrix34* GetCameraMatrix() { return &matrix; } } camera;
struct Attachment { void DetachMe() { ++detached; } } entity;
struct Instance { i16 ChainId, LastDrawLod; Attachment* GetEntity() { return &entity; } };
struct PtlPath { i32 PathId, Type; };
struct asPortalCell {
    asPortalCell* Next;
    u16 CellIndex, NumPtlPaths;
    PtlPath** PtlPaths;
} cell {};
struct City {
    CameraProbe* Camera = &camera;
    int parented = 0;
    void ReparentObject(Instance* object) { assert(object); ++parented; }
    struct {
        asPortalCell* CellList = &cell;
        i32 MaxCells = 2;
        asPortalCell* GetStartCell(Vector3&, void*, void*) { return CellList; }
    } RenderWeb;
    struct { void Unparent(Instance*) { ++unparented; } } ObjectsChain;
    i16 room = 1;
    i16 GetHitId(Vector3&) { return room; }
} city;
City* CullCity() { return &city; }
struct mmCar {
    struct {
        Vector3 ResetPosition;
        struct { Matrix34 Matrix; Vector3 LinearMomentum; } ICS;
        f32 Speed;
    } Sim;
};
struct NodeProbe {
    int resets, updates;
    void Reset() { ++resets; }
    void Update() { ++updates; }
    void Init(...) {}
    void SetAudioMaxDistance(float d) { assert(d == 40000 || d == 10000); }
    void SetAudioMinDistance(float d) { assert(d == 5000); }
    void SetAudioCloserMinDistMult(float d) { assert(std::abs(d - 1.05f) < 1e-6f); }
};
static std::string models[128], pedestrians[128], mapName, raceName, tasks;
struct aiTrafficLightSet : NodeProbe {
    aiTrafficLightSet() = default;
    explicit aiTrafficLightSet(aiIntersection* j) : NodeProbe {} { assert(j && j->NumSourcePaths); }
    ~aiTrafficLightSet() { ++removed; }
};
struct aiPedestrian {
    u8 gap[0x98];
    aiPedestrian* NextAvailable;
    int updates, resets, pad[2];
    void Init(char* name, int i, int group) { pedestrians[i] = name; assert(group == !(i & 1)); }
    void Update() { ++updates; }
    void Reset() { ++resets; }
    void Reset(aiPath* path) { ++resets; NextAvailable = path->Peds; path->Peds = this; }
};
struct aiRailSet {
    u8 gap[0x14]; f32 RoadDist; u8 gap18[0x14]; i16 CurLane, NextLane, TargetLane;
    u8 rest[10]; aiPath* CurLink;
    void CalcRailPosition(Vector3& point, f32 d) { point = {d, 0, 0}; }
};
struct aiVehicleSpline {
    u8 gap[0x14]; aiRailSet RailSet; u8 rest[0x40];
    aiVehicleSpline* Next[4]; aiVehicleSpline* Prev[4]; Instance* Inst;
    Matrix34* Matrix; i32 updates, Tries, bbox;
    i32 Type();
    void Reset() { RailSet.CurLink->AddVehicle(this, RailSet.CurLane, RailSet.RoadDist); }
    void Init(char* name, int i) { models[i] = name; }
    static void SetAudioMaxDistance(float d) { assert(d == 40000); }
    void Update() { ++updates; Prev[0] = nullptr; }
    void Impact(int) { ++impacts; }
    void DrawId() { ++labels; }
    void DrawBBox(i16 selected) { bbox = selected ? 2 : 1; }
};
using aiVehicleAmbient = aiVehicleSpline;
struct aiVehicleOpponent : NodeProbe { mmCar Car; i32 Type(); };
struct aiVehiclePolice : NodeProbe {
    i16 PoliceType;
    i32 Type();
    void DrawId() { ++labels; }
};
struct asNode {
    void AddChild(void* n) { assert(n); }
    void RemoveChild(aiTrafficLightSet*) {}
    void RemoveAllChildren() {}
    void Reset() {}
    void Update() { ++baseUpdates; }
};
using aiPoliceForce = NodeProbe;
using aiVehicleManager = NodeProbe;
struct TrafficException { i32 id; f32 value; i32 flags; };
struct aiRaceData {
    struct List { int Size() { return 4; } } Opponents, Police;
    struct {
        TrafficException entry {0, 1.f, 0};
        int Size() { return 1; }
        void* Access(i32 id) { assert(id == 1); return &entry; }
    } Exceptions;
    f32 Density = .5f;
    aiRaceData(char* race, char* dir) { raceName = race; assert(!std::strcmp(dir, "area")); }
};
struct aiAudioManager;
struct aiPedAudioManager;
aiAudioManager* AIAUDMGRPTR;
aiPedAudioManager* AIPEDAUDMGRPTR;
struct aiAudioManager {
    aiAudioManager() { AIAUDMGRPTR = this; }
    int allocations = 0;
    void AllocateOpponents() { ++allocations; }
    void AllocatePolice() { ++allocations; }
    void AllocateAmbients() { ++allocations; }
};
struct aiPedAudioManager { aiPedAudioManager() { AIPEDAUDMGRPTR = this; } };
struct AudManager { static u32 GetDSound3DMask() { return 1; } };
enum class mmGameMode { Checkpoint, Circuit, Blitz, Cruise };
struct mmGame { static constexpr usize MaxOpponents = 64; };
struct State {
    mmGameMode GameMode;
    i32 EventId = 2, NetworkStatus, AudFlags, DisablePeds, Weather, AmbientCount = 27;
    float CopDensity = .5f, PedDensity = .125f, MaxOpponents = 2.75f, AmbientDensity = 1.f;
} MMSTATE {};
struct Player { const char* name = "normal"; const char* GetName() { return name; } } MMCURRPLAYER;
struct Argument { int iValues[1]; } flag {{1}};
struct Args { Argument* operator[](char ch) { return ch == 'n' ? &flag : nullptr; } } GBArgs;
int CHEATING;
bool DevelopmentMode, saved;
struct MemStat { MemStat(const char*) {} void End() {} };
struct Graph { void AddComponent(const char*, f32*, Vector3) {} } graph, *PGRAPH = &graph;
int AngelReadString(int id) { return id; }
struct LoaderProbe {
    void BeginTask(int id, float = 0) { tasks += char('a' + id); }
    void EndTask(float = 0) {}
} loader;
LoaderProbe* Loader() { return &loader; }
bool OutOfDate(char*, char*) { return true; }
struct mmMapData {
    void Load(char*) {}
    int GetNumItems() { return 1; }
    const char* GetItem(int) { return "road"; }
};
struct mmRoadSect {
    i32 NumLanes[2] {1, 1}, NumSidewalks[2] {2,2}, NumVertexs = 5, Type[2] {};
    Vector3 lanes[2][4][5], walks[2][2][5], normals[5];
    mmRoadSect() {
        for (i32 side = 0; side < 2; ++side) {
            const float sign = side ? -1 : 1;
            for (i32 i = 0; i < 5; ++i) {
                const float z = 10.f * (side ? 4-i : i);
                normals[i] = {0,1,0};
                for (i32 lane = 0; lane < 4; ++lane)
                    lanes[side][lane][i] = {i && i < 4 ? (2.f+4*lane)*sign : 0, 0, z};
                walks[side][0][i] = {4*sign, 0, z};
                walks[side][1][i] = {6*sign, 0, z};
            }
        }
    }
    bool Load(const char*) { return true; }
    Vector3* GetVertex(i32 i, i32 lane, i32 side) { return &lanes[side][lane][i]; }
    Vector3* GetSidewalkVertex(i32 i, i32 row, i32 side) { return &walks[side][row][i]; }
    Vector3* GetNormal(i32 i) { return &normals[i]; }
    i32 GetIntersectionType(i32 side) { return Type[side]; }
    i32 IsBlocked(i32) { return 0; }
    i32 IsPedBlocked(i32) { return 0; }
    i32 IsDivided() { return 1; }
    i32 IsAlley() { return 0; }
    const char* GetStopLightName(i32 side) { return side ? "left" : "right"; }
    void GetStopLightPos(i32 side, Vector3& a, Vector3& b) {
        a = walks[side][0][1]; b = walks[side][0][2];
    }
};
bool FindFile(const char*, char*, const char*, int, char*, usize) { return true; }
void aiPath::Blocked(b32 value) { IsBlocked = value || IsAlwaysBlocked; }
Vector3* aiPath::CenterVertice(i32 i) { return &CenterVerts[i]; }
int warnings;
void Warningf(const char*, ...) { ++warnings; }
extern i32 _nAmbientQty;
extern f32 _fAmbientUpdate;
struct aiMap : asNode {
    aiVehicleManager* VehicleMgr;
@MAP_FIELDS@
    void Reset(); void Clean(); void Update(); void Cull();
    void Init(char*, char*, char*, mmCar*);
    aiPath* AddAIPath(mmRoadSect&, i32, i32);
    aiIntersection* AddIntersection(Vector3*);
    aiIntersection* NewIntersection(Vector3&);
    aiIntersection* ScanIntersections(Vector3&);
    aiPath* Path(i32 index) { return Paths[index]; }
    void MapComponent(Vector3&, i16* type, i16*, i16) { *type = 2; }
    void CreateAmbAppRoadMap() { AmbientRoads = new CArrayList[2]; }
    void CreatePedAppRoadMap() { PedRoads = new CArrayList[2]; }
#ifdef TEST_BINARY
    void SaveBinary(char*);
    void ReadBinary(char*);
#else
    void SaveBinary(char* name) { saved = true; mapName = name; }
    void ReadBinary(char* name) { saved = false; mapName = name; CreateAmbAppRoadMap(); CreatePedAppRoadMap(); }
#endif
    void DrawNextVisibleAmbient();
#ifdef TEST_TRAFFIC
    void AdjustAmbients(i32, i32);
    void AdjustPedestrians(i32, i32);
    bool ChooseNextLaneLink(aiRailSet* rail) { return rail->CurLink->Id != 3; }
    i32 NumCars(i32, f32, f32);
#else
    void AdjustAmbients(i32, i32) { adjusted = adjusted * 10 + 1; }
    void AdjustPedestrians(i32, i32) { adjusted = adjusted * 10 + 2; }
#endif
    void AddAmbient(aiVehicleSpline*); void RemoveAmbient(aiVehicleSpline*);
    void AddPedestrian(aiPedestrian*); void RemovePedestrian(aiPedestrian*);
    void AllwaysRed(); void AllwaysGreen();
    i32 FindRoad(CArrayList*, i32); i32 FindAmbAppRoad(i32); i32 FindPedAppRoad(i32);
} AIMAP {};
'''

MAP_CHECKS = r'''
int main()
{
    auto& map = AIMAP;
    mmCar player {};
    map.PlayerCar = &player;
    player.Sim.ResetPosition = {4, 5, 6};
    player.Sim.ICS.LinearMomentum = {0, 0, 10};
    player.Sim.Speed = 20;
    map.NumIntersections = 2;
    map.Intersections = new aiIntersection*[2] {new aiIntersection(3), new aiIntersection(4)};
    for (int i = 0; i < 2; ++i) map.Intersections[i]->TrafficLights = new aiTrafficLightSet {};
    map.NumPaths = 2;
    map.Paths = new aiPath*[2] {new aiPath(0), new aiPath(1)};
    for (int i = 0; i < 2; ++i) map.Paths[i]->NumLanes = 1;
    map.AmbientRoads = new CArrayList[2];
    map.PedRoads = new CArrayList[2];
    map.AmbientRoads[1].Append(1);
    map.AmbientRoads[1].Append(0);
    map.PedRoads[1].Append(1);
    map.NumPolice = map.NumOpponents = 1;
    map.PoliceForce = new aiPoliceForce {};
    map.PoliceVehicles = new aiVehiclePolice[1] {};
    map.Opponents = new aiVehicleOpponent[1] {};
    map.NumAmbients = 3;
    map.Ambients = new aiVehicleAmbient[3] {};
    Matrix34 matrices[3] {IDENTITY, IDENTITY, IDENTITY};
    Instance inst[3] {{-1,0}, {2,1}, {-1,1}};
    for (int i = 0; i < 3; ++i) { map.Ambients[i].Inst = inst+i; map.Ambients[i].Matrix = matrices+i; }
    map.NumPedestrians = 2;
    map.Pedestrians = new aiPedestrian[2] {};
    map.Reset();
    assert(map.PlayerRoom == 1 && adjusted == 12 && map.nAmbientCount == 3);
    assert(camera.matrix.m3.x == 4 && player.Sim.ICS.Matrix.m3.z == 6 && gRandSeed == 123);
    assert(unparented == 1 && detached == 1 && map.Intersections[1]->TrafficLights->resets == 1);
    assert(map.FindAmbAppRoad(0) && map.FindAmbAppRoad(1) && !map.FindAmbAppRoad(2));
    assert(map.FindPedAppRoad(1) && !map.FindPedAppRoad(0));
    map.AllwaysGreen(); map.AllwaysRed();
    assert(map.Paths[0]->AlwaysGo && map.Paths[1]->AlwaysStop);
    auto* vehicles = map.Ambients;
    map.RemoveAmbient(vehicles + 1);
    map.RemoveAmbient(vehicles + 1);
    assert(map.nAmbientCount == 2 && vehicles[2].Next[0] == vehicles);
    map.RemoveAmbient(vehicles + 2); map.RemoveAmbient(vehicles);
    assert(!map.nAmbientCount && !map.pFirstAmbient);
    auto* people = map.Pedestrians;
    map.AddPedestrian(people); map.AddPedestrian(people + 1);
    map.RemovePedestrian(people); map.RemovePedestrian(people + 1);
    assert(!map.field_6C);
    auto& road = *map.Paths[1];
    road.Splines[0] = vehicles; road.NumVehicles[0] = 3;
    vehicles[0].Prev[0] = vehicles + 1;
    vehicles[1].Prev[0] = vehicles + 2;
    vehicles[1].RailSet.TargetLane = 2;
    road.Peds = people; people[0].NextAvailable = people + 1; people[1].NextAvailable = people;
    map.Update();
    assert(!map.UpdateCount && !baseUpdates && !vehicles[0].updates);
    sim.full = true;
    city.room = 0;
    map.Update();
    assert(vehicles[0].updates == 1 && !vehicles[1].updates && vehicles[2].updates == 1);
    assert(people[0].updates == 1 && people[1].updates == 1);
    assert(_nAmbientQty == 2 && _nRdQty == 2 && map.PlayerRoom == 1);
    assert(map.UpdateCount == 1 && map.UpdateGroup == 1 && baseUpdates == 1);
    assert(map.PoliceForce->updates == 1 && map.Opponents[0].updates == 1 && map.PoliceVehicles[0].updates == 1);
    assert(std::abs(map.InvCarSpeed - .05f) < 1e-6f && std::abs(map.zAxis.z - 1) < 1e-6f);
    map.DrawAmbientIds = map.DrawBBoxes = 1;
    keys.key_states_[EQ_KEY_NUMPAD8] = 1;
    map.Cull();
    assert(!rendered && labels == 4 && impacts == 2 && matrices[1].m3.z == -.5f);
    assert(!vehicles[0].bbox && vehicles[1].bbox == 2 && vehicles[2].bbox == 1);
    city.room = -1;
    map.PlayerCar = nullptr;
    map.Update();
    assert(adjusted == 12 && map.PlayerRoom == 1 && map.FindAmbAppRoad(1));
    assert(!map.UpdateGroup && !map.InvCarSpeed && map.CameraPos.x == 4);
    city.room = 2;
    map.Update();
    assert(adjusted == 12 && map.PlayerRoom == 1);
    map.PlayerRoom = 2;
    assert(!map.FindAmbAppRoad(0) && !map.FindPedAppRoad(1));
    map.Clean();
    map.Clean();
    assert(!map.Paths && !map.Intersections && !map.NumPaths && !map.NumIntersections && removed == 2);
    assert(!map.AmbientRoads && !map.PedRoads && !map.Pedestrians && !map.Ambients && !map.PoliceForce);
    char dir[] = "area", file[] = "city/town.map", folder[] = "city";
    map.Init(dir, file, folder, &player);
    assert(mapName == "city/town.bai" && !saved && tasks == "fghijkl" && raceName == "race2.aimap");
    assert(map.DrawPathNormals && !map.DrawAllPaths && !map.DrawPathIds);
    assert(map.NumOpponents == 2 && map.NumPolice == 2 && map.NumAmbients == 27 && map.NumPedestrians == 12);
    assert(models[0] == "vasedans" && models[6] == "vabus" && models[12] == "valimoangel");
    assert(models[13] == "vasedans" && models[14] == "vasedanl" && models[16] == "vacompact");
    assert(pedestrians[0] == "busman_init" && pedestrians[1] == "buswom_init");
    assert(AIAUDMGRPTR->allocations == 3 && AIPEDAUDMGRPTR && !CHEATING);
    DevelopmentMode = true;
    MMSTATE.GameMode = mmGameMode::Circuit;
    MMSTATE.Weather = 2;
    MMSTATE.AudFlags = 1;
    MMSTATE.NetworkStatus = 1;
    MMSTATE.CopDensity = 2;
    MMCURRPLAYER.name = "Tiny Tim";
    tasks.clear();
    map.Init(dir, file, folder, &player);
    assert(saved && tasks == "defghijkl" && raceName == "circuit2.aimap" && map.NumPolice == 4);
    assert(!AIAUDMGRPTR && AIPEDAUDMGRPTR && CHEATING && models[0] == "vacompact");
    assert(pedestrians[1] == "wintrwom_init" && !map.BackwardsCheat);
    assert(map.NumPaths == 2 && map.NumIntersections == 2 && !map.CopCount);
    assert(map.Paths[0]->IsBlocked && map.Paths[1]->IsBlocked);
    assert(cell.NumPtlPaths == 4 && map.Paths[1]->OncomingPath == map.Paths[0]);
    map.Clean();
    assert(!cell.NumPtlPaths && !cell.PtlPaths);
    MMSTATE.GameMode = mmGameMode::Blitz;
    MMSTATE.DisablePeds = 1;
    MMSTATE.AmbientCount = -1;
    MMCURRPLAYER.name = "Speed Racer";
    map.Init(dir, file, folder, &player);
    assert(map.SpeedRacerCheat == 10 && !map.NumPedestrians && !map.NumAmbients && raceName == "blitz2.aimap");
    map.Clean();
}
'''


TRAFFIC_PROBES = r'''
f32 frand() { return 0; }
void aiPath::RemovePedestrian(aiPedestrian* ped) {
    assert(ped == Peds);
    Peds = ped->NextAvailable;
}
f32 aiPath::SubSectionLength(i32 start, i32 end) {
    return SubSectionOffsets[end] - SubSectionOffsets[start];
}
'''

TRAFFIC_CHECKS = r'''
int main()
{
    auto& map = AIMAP;
    auto& web = city.RenderWeb;
    web.MaxCells = 5;
    map.NumPaths = 4;
    map.Paths = new aiPath*[4];
    for (i32 id = 0; id < 4; ++id)
    {
        auto* p = map.Paths[id] = new aiPath(id);
        p->NumLanes = 1;
        p->NumSidewalks = 1;
        p->VertexCount = 4;
        p->LaneVertices = new Vector3[8] {};
        p->SubSectionOffsets = new f32[8] {0, 5, 29, 35, 0, 5, 29, 35};
    }
    auto& path = *map.Paths[0];
    aiVehicleSpline queue[5] {};
    for (auto& vehicle : queue) vehicle.RailSet.CurLink = &path;
    auto insert = [&](i32 index, f32 distance) {
        queue[index].RailSet.RoadDist = distance;
        path.AddVehicle(queue+index, 0, distance);
    };
    insert(0, 12); insert(1, 18); insert(2, 6); insert(3, 12);
    assert(path.NumVehicles[0] == 4 && path.Splines[0] == queue+1 && path.Vehicles[0] == queue+2);
    assert(queue[1].Prev[0] == queue && queue[0].Prev[0] == queue+3 && queue[3].Prev[0] == queue+2);
    assert(!path.RemoveVehicle(queue+4, 0) && !path.RemoveVehicle(queue, -1));
    path.PopVehicle(queue, 0);
    assert(queue[1].Prev[0] == queue+3 && queue[3].Next[0] == queue+1);
    path.PopVehicle(queue+1, 0);
    assert(path.Splines[0] == queue+3 && !queue[3].Next[0]);
    assert(path.RemoveVehicle(queue+2, 0));
    assert(path.Vehicles[0] == queue+3 && !queue[3].Prev[0]);
    path.PopVehicle(queue+3, 0);
    assert(!path.NumVehicles[0] && !path.Splines[0] && !path.Vehicles[0]);
    char race[] = "test", dir[] = "area";
    map.RaceData = new aiRaceData(race, dir);
    map.PedRoads = new CArrayList[5];
    map.AmbientRoads = new CArrayList[5];
    map.NumPedestrians = 3;
    map.Pedestrians = new aiPedestrian[3] {};
    auto* ped = map.Pedestrians;
    map.PedRoads[1].Append(0);
    map.PedRoads[2].Append(0);
    map.PedRoads[2].Append(1);
    map.PedRoads[3].Append(2);
    map.PedRoads[3].Append(3);
    map.PedRoads[4].Append(1);
    map.Paths[2]->HasBridge = 1;
    map.Paths[3]->IsPedBlocked = 1;
    map.AdjustPedestrians(0, 1);
    assert(path.Peds == ped+2 && !map.field_6C && ped[0].resets == 1);
    map.AdjustPedestrians(1, 2);
    assert(path.Peds == ped+2 && !map.Paths[1]->Peds && ped[0].resets == 1);
    map.AdjustPedestrians(2, 3);
    assert(!path.Peds && map.field_6C == ped && !map.Paths[2]->Peds && !map.Paths[3]->Peds);
    map.AdjustPedestrians(3, 4);
    assert(!map.field_6C && map.Paths[1]->Peds == ped+2 && ped[1].resets == 2);
    map.NumAmbients = 4;
    map.Ambients = new aiVehicleAmbient[4] {};
    Instance instances[4] {};
    for (i32 i = 0; i < 4; ++i)
    {
        map.Ambients[i].Inst = instances+i;
        map.AddAmbient(map.Ambients+i);
    }
    assert(map.NumCars(0, 8, 1) == 3 && map.NumCars(1, 8, .5f) == 1);
    assert(!map.NumCars(0, 0, 1) && !map.NumCars(4, 8, 1));
    map.AmbientRoads[1].Append(0);
    map.AmbientRoads[2].Append(0);
    map.AmbientRoads[2].Append(1);
    map.AmbientRoads[3].Append(2);
    map.AmbientRoads[3].Append(3);
    map.AdjustAmbients(0, 1);
    assert(map.nAmbientCount == 1 && path.NumVehicles[0] == 3 && city.parented == 3);
    assert(path.Splines[0]->RailSet.RoadDist == 18 && path.Vehicles[0]->RailSet.RoadDist == 6);
    map.AdjustAmbients(1, 2);
    assert(!map.nAmbientCount && map.Paths[1]->NumVehicles[0] == 1 && city.parented == 4);
    map.AdjustAmbients(2, 3);
    assert(map.nAmbientCount == 4 && !path.NumVehicles[0] && !map.Paths[1]->NumVehicles[0]);
    assert(!map.Paths[2]->NumVehicles[0] && !map.Paths[3]->NumVehicles[0]);
    assert(unparented == 4 && detached == 4 && city.parented == 4);
    map.NumOpponents = 1;
    map.Opponents = new aiVehicleOpponent[1] {};
    map.Opponents[0].Car.Sim.ICS.Matrix.m3 = {0,0,0};
    map.AdjustAmbients(3, 1);
    assert(map.nAmbientCount == 4 && !path.NumVehicles[0] && city.parented == 4);
    map.Opponents[0].Car.Sim.ICS.Matrix.m3 = {62,0,0};
    map.AdjustAmbients(3, 1);
    assert(map.nAmbientCount == 2 && path.NumVehicles[0] == 2 && city.parented == 6);
    map.Clean();
}
'''


BINARY_STREAM = r'''
#include <vector>
using Bytes = std::vector<u8>;
static Bytes input, output;
static bool missing, shortWrite;
class Stream {
public:
    i32 at = 0;
    i32 Tell() { return at; }
    i32 Size() { return static_cast<i32>(input.size()); }
    isize Read(void* p, isize n) {
        if (at + n > Size()) return 0;
        std::memcpy(p, input.data() + at, n);
        at += n;
        return n;
    }
    isize Write(const void* p, isize n) {
        if (shortWrite) --n;
        auto* bytes = static_cast<const u8*>(p);
        output.insert(output.end(), bytes, bytes+n);
        return n;
    }
} stream;
Stream* arts_fopen(const char* path, const char* mode) {
    assert(!std::strcmp(path, "city/town.bai"));
    stream.at = 0;
    if (*mode == 'w') output.clear();
    return missing ? nullptr : &stream;
}
'''

SOURCE_CHECKS = r'''
int main()
{
    auto& map = AIMAP;
    mmRoadSect road;
    road.Type[1] = AI_INTERSECTION_TRAFFIC_LIGHT;
    road.normals[0] = {0, .8f, .6f};
    auto* a = map.AddIntersection(road.GetVertex(0, 0, 0));
    auto* b = map.AddIntersection(road.GetVertex(4, 0, 0));
    assert(map.AddIntersection(road.GetVertex(0, 0, 1)) == b && map.NumIntersections == 2);
    auto* forward = map.AddAIPath(road, 0, 1);
    auto* reverse = map.AddAIPath(road, 1, 1);
    assert(forward && reverse && forward->Id == 0 && reverse->Id == 1);
    linkRoad(forward, reverse, a, b, road, 1);
    linkRoad(reverse, forward, b, a, road, 0);
    assert(forward->NumSidewalks == 1 && forward->NumLanes == 1);
    assert(forward->IsFlat && forward->IsDivided && forward->SpeedLimit == 15.f);
    assert(forward->LaneVertices[7].x == 5 && reverse->Normals[4] == road.normals[0]);
    assert(forward->Boundaries[2].x == 4 && forward->Boundaries[7].x == 6);
    assert(forward->LBoundaries[2].x == -6 && forward->LaneWidths[1] == 5);
    assert(forward->LaneLengths[0] == -4 && forward->LaneLengths[1] == 3.5f && forward->LaneLengths[3] == 4);
    assert(forward->VertZDirs[1].z == -1 && forward->VertXDirs[1].x == 1);
    assert(reverse->VertZDirs[2].z == 1 && reverse->VertXDirs[2].x == -1);
    assert(forward->CenterOffsets[4] == 40 && forward->SubSectionOffsets[7] == 20);
    assert(forward->StopLightPos[0].x == -4 && !std::strcmp(forward->StopLightName, "left"));
    a->AddSourcePath(reverse); a->AddSinkPath(forward);
    b->AddSourcePath(forward); b->AddSinkPath(reverse);
    a->Init(); b->Init();
    assert(!a->TrafficLights && b->TrafficLights && b->TrafficLights->resets == 1);
    assert(a->PathIds[0] == forward->Id && a->PathIds[1] == reverse->Id);
    assert(a->RoadDirections[0] < 0 && a->RoadDirections[1] > 0);
    assert(forward->PathIndex == 0 && reverse->EdgeIndex == 1);
    assert(forward->IsBlocked && reverse->IsBlocked);
    map.CreateAmbAppRoadMap();
    map.CreatePedAppRoadMap();
    char file[] = "city/town.bai";
    map.SaveBinary(file);
    input = output;
    map.Clean();
    map.ReadBinary(file);
    assert(!warnings && map.Paths[0]->CenterOffsets[4] == 40 && map.Intersections[1]->TrafficLights);
    map.Clean();
    // One-way freeway with no sidewalk, a repeated vertex and an elevation change.
    road.NumLanes[0] = 4;
    road.NumLanes[1] = 0;
    road.NumSidewalks[0] = 0;
    road.lanes[0][0][2] = road.lanes[0][0][1];
    road.lanes[0][0][3].y = .5f;
    assert(!map.AddAIPath(road, 1, 4));
    auto* freeway = map.AddAIPath(road, 0, 4);
    a = map.AddIntersection(road.GetVertex(0,0,0));
    b = map.AddIntersection(road.GetVertex(4,0,0));
    linkRoad(freeway, nullptr, a, b, road, 1);
    assert(freeway->OncomingPath == freeway && freeway->IsPedBlocked && !freeway->IsFlat);
    assert(freeway->SpeedLimit == 27.5f && freeway->RoadLength == 10.f);
    assert(freeway->CenterVerts[1].x == 2 && std::isfinite(freeway->VertXDirs[1].x));
    assert(freeway->LaneLengths[0] == -10 && freeway->LaneLengths[7] == 10);
    a->AddSinkPath(freeway);
    a->AddSourcePath(nullptr);
    a->Init();
    assert(freeway->IsBlocked && !a->NumSourcePaths);
    road.NumLanes[0] = 5;
    assert(!map.AddAIPath(road, 0, 5));
    road.NumVertexs = 2;
    road.NumLanes[0] = 1;
    assert(!map.AddAIPath(road, 0, 1) && map.NumPaths == 1);
    map.Clean();
}
'''

BINARY_CHECKS = r'''
int main()
{
    auto& map = AIMAP;
    char file[] = "city/town.bai", dir[] = "area", src[] = "city/town.map", cityDir[] = "city";
    const Bytes fixture {@BYTES@};
    input = fixture;
    map.ReadBinary(file);
    assert(!warnings && stream.Tell() == i32(input.size()));
    assert(map.NumPaths == 2 && map.NumIntersections == 2);
    auto& p = *map.Paths[0];
    assert(p.OncomingPath == map.Paths[1] && map.Paths[1]->OncomingPath == &p);
    assert(p.Sink == map.Intersections[0] && p.Source == map.Intersections[1]);
    assert(!p.IsBlocked && map.Paths[1]->IsBlocked && p.IsPedBlocked && p.IsAlley && !p.HasBridge);
    assert(p.SubSectionOffsets[7] == 7 && p.CenterOffsets[3] == 11);
    assert(p.LaneVertices[7].z == 23 && p.CenterVerts[0].x == 24 && p.VertZDirs[0].x == 60);
    assert(p.Boundaries[7].z == 107 && p.LBoundaries[3].z == 119);
    assert(p.StopLightPos[1].z == 125 && p.LaneWidths[4] == 130 && p.LaneLengths[9] == 140);
    assert(p.Sink->SinkPaths[0] == &p && p.Sink->SourcePaths[0] == p.OncomingPath);
    assert(p.Sink->RoadDirections[1] == .75f && p.Sink->TrafficLights && !p.Source->TrafficLights);
    assert(cell.NumPtlPaths == 4 && cell.PtlPaths[1]->Type == 1 && cell.PtlPaths[3]->Type == 2);
    assert(map.FindPedAppRoad(0) && !map.FindAmbAppRoad(0));
    map.PlayerRoom = 1;
    assert(map.FindAmbAppRoad(0) && map.FindAmbAppRoad(1) && !map.FindPedAppRoad(0));
    map.SaveBinary(file);
    assert(output == fixture && !warnings);
    shortWrite = true;
    map.SaveBinary(file);
    assert(warnings == 1 && output.size() == 1);
    shortWrite = false;
    output.clear();
    p.SaveBinary(&stream);
    assert(output == Bytes(input.begin()+4, input.begin()+700));
    stream.at = 4;
    input[4] = 102;
    aiPath corrected(102);
    corrected.ReadBinary(&stream);
    assert(corrected.LaneVertices[1].x == 3 - 3*63 && corrected.LaneVertices[2].y == 7 - 3*67);
    assert(corrected.LaneVertices[5].x == 15 && corrected.LaneVertices[0].x == 0);
    aiIntersection copied(0);
    stream.at = 1396 + 42;
    copied.ReadBinary(&stream);
    output.clear();
    copied.SaveBinary(&stream);
    assert(output == Bytes(input.begin()+1438, input.begin()+1480));
    map.Clean();
    assert(!cell.NumPtlPaths && removed == 1);

    auto reject = [&] {
        const int before = warnings;
        map.ReadBinary(file);
        assert(warnings == before+1 && !map.Paths && !map.Intersections && !cell.NumPtlPaths);
        assert(!map.AmbientRoads && !map.PedRoads && !map.NumPaths && !map.NumIntersections);
    };
    for (usize i = 0; i < fixture.size(); ++i)
    {
        input.assign(fixture.begin(), fixture.begin()+i);
        reject();
    }
    // Negative count, bad road ID, excessive lanes, forward reference
    // past end, invalid sink, bad intersection link, wrong cell count,
    // oversized array and unknown ambient or pedestrian road.
    for (usize offset : {1, 4, 8, 68, 128, 1412, 1480, 1487, 1492, 1504})
    {
        input = fixture;
        input[offset] = 255;
        reject();
    }
    missing = true;
    mmCar player {};
    map.Init(dir, src, cityDir, &player);
    assert(!map.VehicleMgr && !map.PlayerCar && !map.RaceData && tasks.empty());
    missing = false;
    input = fixture;
    // Path zero has a vehicle lane only. Remove the sidewalk's four
    // offsets and four vertices, then enable vehicles in both directions.
    input[10] = 0;
    input[712] = 0;
    input.erase(input.begin()+184, input.begin()+232);
    input.erase(input.begin()+96, input.begin()+112);
    map.Init(dir, src, cityDir, &player);
    assert(map.PlayerCar == &player && map.RaceData && map.NumPaths == 2 && cell.NumPtlPaths == 4);
    assert(map.CopCount == 1 && map.CopPaths[0] == 1);
    map.Clean();
}
'''


RACE_PROBES = r'''
#include <cassert>
#include <cmath>
#include <cerrno>
#include <string>
#include <cstdlib>
enum class mmSkillLevel { Amateur, Professional };
struct { mmSkillLevel Difficulty; } MMSTATE {mmSkillLevel::Professional};
struct RaceStream {
    const char* next;
    isize Gets(char* line, isize capacity) {
        auto len = std::strcspn(next, "\n");
        if (next[len]) ++len;
        assert(len < usize(capacity));
        std::memcpy(line, next, len);
        line[len] = 0;
        next += len;
        return len;
    }
} file;
static bool pro, missing;
static std::string last;
bool FindFile(const char* name, const char* dir, const char*, int, char* path, usize capacity) {
    assert(!std::strcmp(dir, "race\\town") && std::strlen(name) < capacity);
    if (missing || !std::strcmp(name, "absent") || (!pro && !std::strcmp(name, "race1.aimap_p"))) return false;
    std::strcpy(path, name);
    return true;
}
RaceStream* arts_fopen(const char* path, const char*) { last = path; return &file; }
'''

RACE_CHECKS = r'''
int main() {
    char race[] = "race1.aimap", city[] = "town";
    file.next = "[Density]\r\n0.5\r\n[Speed Limit]\n25\n"
                "[Exceptions]\n3\n1 0.25 3\n# comment\n4 1.0 2\n"
                "[Police]\n2\n# comment\nsedan 1 2 3 90 7\ntruck 2 3 4 0 0 5\n"
                "[Opponent]\n4\n# comment\nvan routeA\nbus absent\nsports routeB 0.75\n"
                "0123456789012345678901234567890123456789 avoid\n";
    {
        aiRaceData data(race, city);
        assert(last == "race1.aimap" && data.Density == .5f && data.SpeedLimit == 25);
        assert(data.Exceptions.Size() == 2 && data.Opponents.Size() == 2 && data.Police.Size() == 2);
        auto* first = static_cast<PoliceRaceData*>(data.Police.Access(1));
        auto* second = static_cast<PoliceRaceData*>(data.Police.Access(2));
        assert(first->BehaviourFlags == 15 && first->Type == 7 && std::abs(first->Rotation + 1.57f) < .001f);
        assert(first->Position.z == 3 && second->BehaviourFlags == 5);
        assert(static_cast<OpponentRaceData*>(data.Opponents.Access(1))->MaxThrottle == 1.0f);
        assert(static_cast<OpponentRaceData*>(data.Opponents.Access(2))->MaxThrottle == .75f);
    }
    pro = true;
    file.next = "[Density]\nnan\n[Police]\n1\nmodel 0 nope\n[Opponent]\n2000000000\n# truncated";
    aiRaceData malformed(race, city);
    assert(last == "race1.aimap_p" && !malformed.Police.Size() && !malformed.Opponents.Size());
    assert(!malformed.Density && !malformed.SpeedLimit);
    missing = true;
    last.clear();
    aiRaceData empty(race, city);
    assert(last.empty() && !empty.Opponents.Size());
}
'''


if __name__ == "__main__":
    unittest.main()
