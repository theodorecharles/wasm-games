"""Small isolated checks of the pinned single-player routines and translated string methods."""

from hashlib import sha256
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .menus import SAVE_NAME
    from .single import generate, PORTS
else:
    from menus import SAVE_NAME
    from single import generate, PORTS

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_profile_write import BUFFER_OUTPUT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_profile_write import BUFFER_OUTPUT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "manager"


class SingleTests(unittest.TestCase):
    def test_bad_assembly(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned Open1560"):
            generate("?InitGameStrings@mmGame@@UAEXXZ PROC PUBLIC\n")

    @unittest.skipUnless(CODE.is_dir(), "needs pinned source")
    def test_layout(self):
        for file, (sha, patch) in PORTS.items():
            source = (CODE / file).read_bytes()
            self.assertEqual(sha256(source).hexdigest(), sha)
            updated = patch(source.decode())
            with self.assertRaises(ValueError):
                patch(updated)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs pinned source and C++")
    def test_simulated_races(self):
        source = generate((CODE / "game.asm").read_text())
        methods = source[source.index("void mmGame::InitGameStrings()"):]
        strings = SAVE_NAME[SAVE_NAME.index("void string::Init("):SAVE_NAME.index("void string::DirFileExt(")]
        path = "mmcityinfo/racedata.h"
        races = PORTS[path][1]((CODE / path).read_text()).split("#pragma once", 1)[1]
        fixture = FIXTURE.replace("// RACE_TABLE", races)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as directory:
            path = Path(directory) / "check"
            subprocess.run(["c++", "-std=c++20", "-I" + str(CODE), "-x", "c++", "-", "-o", str(path)],
                           input=fixture + BUFFER_OUTPUT + strings + methods + CHECKS, text=True, env=dict(os.environ, TMPDIR=directory),
                           cwd=directory, timeout=20, check=True)
            subprocess.run([str(path)], cwd=directory, check=True, timeout=4)


FIXTURE = r"""
#include <bit>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <sstream>
#include <memory>
#include <limits>
#include <vector>
using isize = std::ptrdiff_t;
using u8 = uint8_t;
using i8 = int8_t;
#define as_ptr
template<class T> using Ptr=std::unique_ptr<T>;
using usize = std::size_t;
using i32 = int32_t;
using u32 = uint32_t;
using f32 = float;
namespace mem { using std::bit_cast; }
#define ARTS_EXPORT
#define ARTS_IMPORT
#define check_size(...)
#define LOC_STR(ID) #ID
#define IOID_WYPTN 23
#define IOID_WYPTP 24
#define ARTS_DEG_TO_RAD 0.017453292f
struct LocString;
#include "data7/str.h"

i32 BlitzCheatTime = 0;
i32 gRandSeed = 1;
int randomCalls = 0;
void (*LogRandomCalls)() = [] { ++randomCalls; };
f32 HitWaterTimer = 2.0f;
enum class mmGameMode { Cruise, Checkpoint, Blitz, Circuit };
enum class mmSkillLevel : i32 { Amateur, Professional };
enum class mmWeather : i32 { Sun, Fog, Rain, Snow };
enum class mmTimeOfDay : i32 { Morning, Noon, Dusk, Night };
enum class mmGameState : i32 { Running=-1, Menus, Drive };
struct {
    mmGameMode GameMode;
    i32 NetworkStatus, EventId, UnlockAllRaces, NumLaps;
    bool DisableDamage;
    f32 TimeLimit, MaxOpponents, CopDensity, AmbientDensity, PedDensity, RaceDifficulty;
    mmSkillLevel Difficulty;
    mmWeather Weather;
    mmTimeOfDay TimeOfDay;
    mmGameState GameState;
} MMSTATE;
// RACE_TABLE
struct { int checks=0; void SanityCheck() { ++checks; } } ALLOCATOR;
struct { i32 BlitzCount=2, CircuitCount=2, CheckpointCount=2; } city;
struct { auto GetCurrentCity() { return &city; } } cities;
auto CityList() { return &cities; }
struct mmInfoBase {
    i32 Type=1234;
    char FilePath[128]{};
    std::string saved;
    bool Save(const char* path) { saved=path; return true; }
};
std::vector<u8> outputBytes;
std::string savePath;
int saves=0;
bool allowOpen=true, shortFlush=false;
usize writeLimit=5000;
struct Stream {
    isize Flush() { return outputBytes.size() - int(shortFlush); }
    isize Write(const void* data, usize count) {
        if (outputBytes.size()+count > writeLimit) return -1;
        const auto* p=static_cast<const u8*>(data);
        outputBytes.insert(outputBytes.end(), p, p+count);
        return count;
    }
};
auto arts_fopen(const char* path, const char* mode) {
    assert(!std::strcmp(mode, "w"));
    if(!allowOpen) return Ptr<Stream>{};
    ++saves;
    outputBytes.clear();
    savePath=path;
    return std::make_unique<Stream>();
}
struct mmPlayerRecord {
    u8 gap88[0x5c]{};
    u32 ComputeCRC();
    i32 SaveBinary(Stream*);
};
struct mmPlayerData : mmInfoBase {
    i32 LastGamePicked=0, LastRacePicked=0, Progress=0, LastCarColor=0;
    i8 Difficulty=0;
    char PlayerName[40]{}, NetName[40]{}, FileName[40]{}, LastCarPicked[80]{};
    mmPlayerRecord CheckpointRecords[12], CircuitRecords[12], BlitzRecords[12];
    bool Loaded=false, unlocked=false;
    bool GetCheckpointProgress(i32 event) { assert(event==1); return unlocked; }
    i32 Save(char*,i32);
    i32 SaveBinary(char*);
    u32 ComputeCRC();
    char* GetFileName() { static char name[]="player"; return name; }
} MMCURRPLAYER;
struct File {
    std::istringstream lines;
    int Gets(char* line, usize size) { return lines.getline(line, size) ? 1 : 0; }
};
std::string data;
auto OpenFile(const char* name, const char* folder, const char* ext, i32, const char*) {
    assert(!std::strcmp(folder, "race") && !std::strcmp(ext, ".csv"));
    return *name ? std::make_unique<File>(File{std::istringstream(data)}) : nullptr;
}
int errors=0;
void Errorf(const char*, const char*) { ++errors; }
struct { bool active=false; bool InSession() { return active; } u32 LocalPlayerID() { return 2; } } NETMGR;
struct { f32 GetElapsed() { return 1.75f; } } clockState;
auto Sim() { return &clockState; }

struct Vector3 { f32 x=0, y=0, z=0; };
std::string calls;
struct mmIntersection {
    Vector3 Position;
    void InitSegment(Vector3 from, Vector3 to, void* bound, i32 type, i32 flags) {
        assert(from.y - to.y == 12 && from.x == to.x && from.z == to.z);
        assert(!bound && type==2 && flags==0);
        Position=from;
    }
};
struct {
    int tests=0;
    bool collide=true;
    bool Collide(mmIntersection*, int kind, int room, int last) {
        ++tests;
        calls+='C';
        assert(kind==1 && room==0 && last==0);
        return collide;
    }
} PHYS;
struct mmCar {
    struct {
        bool EnableDamage=false;
        Vector3 ResetPosition;
        f32 ResetRotation=0;
        void SetResetPos(Vector3& pos) { ResetPosition=pos; }
    } Sim;
    bool driving=false;
    int resets=0;
    void Reset() { ++resets; calls+='R'; }
    void EnableDriving(bool enabled) { driving=enabled; }
    struct { struct { Vector3 m3; } Matrix; } ics;
    auto GetICS() { return &ics; }
};
struct aiPath { i32 NumLanes=0; };
struct aiIntersection {
    aiPath paths[2];
    i32 NumSinkPaths=2;
    Vector3 Pos;
    auto SinkPath(i32 i) { return &paths[i]; }
};
struct {
    i32 NumOpponents=2, NumIntersections=2;
    aiIntersection nodes[2];
    struct { mmCar Car; } cars[2];
    auto Intersection(i32 i) { assert(i>=0 && i<NumIntersections); return &nodes[i]; }
    auto Opponent(i32 i) { assert(i>=0 && i<NumOpponents); return &cars[i]; }
} AIMAP;
struct mmWaypointObject { bool Initialized=false; i32 HitId=0; Vector3 Position; i32 Heading=0; };
struct mmWaypoints {
    i32 Count=0, Current=0, HitRoom=0, Cleared=0, LastGoal=0, Mode=0, Progress=0;
    Vector3 Start;
    f32 StartAngle=0;
    mmWaypointObject** Points=nullptr;
    void GetStart(Vector3&);
    f32 GetStartAngle();
    void GetWaypoint(i32, Vector3&);
    f32 GetHeading(i32);
    i32 GetHitRoom(i32);
    void SetCurrentGoals(i32);
    void CycleCurrentWaypoint(i32);
    void GetNextWaypoint();
    void GetLastWaypoint();
};
struct {
    i32 count, *progress, *current, option;
    void Init(i32 n, i32* p, i32* c, i32 f) { count=n; progress=p; current=c; option=f; }
} hud;
struct {
    struct {
        struct { f32 StartTime; } BlitzTimer;
        decltype(hud)* WpHud=&hud;
        int cleared=0;
        void StopTimers() { calls+='S'; }
        void Reset() { calls+='H'; }
        void SetWPCleared(i32 n, i32 count) { assert(n==0); cleared=count; }
    } Hud;
    struct { int mode=0; void SetMode(i32 n) { mode=n; calls+='M'; } } HudMap;
    mmCar Car;
    i32 Score=0;
    f32 recoveryX=0, recoveryAngle=0;
    void Reset() {
        Score=0; recoveryX=Car.Sim.ResetPosition.x; recoveryAngle=Car.Sim.ResetRotation;
    }
} player;
struct asNode { void Reset() { calls+='N'; } };
struct mmGame : asNode {
    string OpponentNames, FinishMessages;
    decltype(player)* Player=&player;
    Vector3 ResetPosition;
    bool HasAIMap=false, ShowResults=true;
    bool IsChicago=true;
    std::unique_ptr<mmRaceData> RaceData=std::make_unique<mmRaceData>();
    i32 NextHudMode=-1;
    struct { f32 NearDistanceSquared=0; } Icons;
    void InitGameStrings();
    void RespawnXYZ(Vector3&, f32&);
    void Reset();
    void InitOtherPlayers();
    void CollideAIOpponents();
};
#define MODE_MEMBERS mmWaypoints* Waypoints=nullptr; void InitOtherPlayers(); void EnableRacers(); \
    void DisableRacers(); void InitHUD(); void NextRace();
struct mmGameSingle : mmGame { MODE_MEMBERS f32 RespawnPosition; void UpdateGameInput(i32); };
struct mmSingleBlitz : mmGame { MODE_MEMBERS void UpdateGameInput(i32); };
struct mmSingleCircuit : mmGame { MODE_MEMBERS void HitWaterHandler(); };
"""


CHECKS = r"""
int main() {
    mmGameSingle game;
    mmSingleBlitz blitz;
    mmSingleCircuit circuit;
    game.InitGameStrings();
    game.InitGameStrings();
    assert(std::strcmp(game.OpponentNames.get(), "MM_IDS_35|MM_IDS_36|MM_IDS_37|MM_IDS_38|MM_IDS_39|MM_IDS_40|MM_IDS_41|MM_IDS_42")==0);
    assert(std::strcmp(game.FinishMessages.get(), "MM_IDS_43|MM_IDS_44|MM_IDS_45|MM_IDS_46|MM_IDS_47|MM_IDS_48|MM_IDS_49|MM_IDS_50")==0);

    assert(irand(1)==41 && gRandSeed==1 && randomCalls==0);
    assert(irand()==41 && frand()==18467.0f/32768.0f);
    assert(randomCalls==2 && static_cast<u32>(gRandSeed)==3357800067u);
    MMSTATE.GameMode=mmGameMode::Cruise;
    game.InitOtherPlayers();
    assert(player.Car.Sim.ResetPosition.y==20 && randomCalls==2 && PHYS.tests==0);
    game.HasAIMap=true;
    AIMAP.nodes[1].Pos={3,4,5};
    game.InitOtherPlayers();
    assert(randomCalls==4 && player.Car.Sim.ResetPosition.y==4);
    AIMAP.nodes[1].paths[1].NumLanes=4;
    game.InitOtherPlayers();
    assert(player.Car.Sim.ResetPosition.y==2);
    AIMAP.NumIntersections=0;
    game.InitOtherPlayers();
    assert(randomCalls==8 && player.Car.Sim.ResetPosition.y==2);
    MMSTATE.GameMode=mmGameMode::Checkpoint;
    player.Car.ics.Matrix.m3={1,2,3};
    calls.clear();
    game.InitOtherPlayers();
    assert(calls=="CRCRCR" && game.ResetPosition.y==4 && PHYS.tests==3);
    PHYS.collide=false;
    calls.clear();
    blitz.InitOtherPlayers();
    assert(calls=="CCC" && player.Car.Sim.ResetPosition.y==4);

    game.NextHudMode=3;
    calls.clear();
    game.Reset();
    assert(calls=="MNCC" && HitWaterTimer==0 && !game.ShowResults && game.NextHudMode==-1 && player.HudMap.mode==3);
    MMSTATE.NetworkStatus=1;
    calls.clear();
    game.Reset();
    assert(calls=="N");
    MMSTATE.NetworkStatus=0;
    MMSTATE.DisableDamage=true;
    circuit.EnableRacers();
    assert(player.Car.driving && !player.Car.Sim.EnableDamage);
    for(auto& item : AIMAP.cars) assert(item.Car.driving && item.Car.Sim.EnableDamage);
    game.DisableRacers();
    for(auto& item : AIMAP.cars) assert(!item.Car.driving && !item.Car.Sim.EnableDamage);
    MMSTATE.DisableDamage=false;
    blitz.EnableRacers();
    assert(player.Car.Sim.EnableDamage && player.Car.driving);

    mmWaypoints wp;
    mmWaypointObject points[5];
    mmWaypointObject* ptrs[5];
    for(int i=0; i<5; ++i) { ptrs[i]=&points[i]; points[i].HitId=10+i; }
    game.Waypoints=blitz.Waypoints=circuit.Waypoints=&wp;
    wp.GetNextWaypoint();
    wp.Count=5; wp.Points=ptrs; wp.Current=1;
    points[2].Initialized=true;
    game.UpdateGameInput(IOID_WYPTN);
    assert(wp.Current==1);
    wp.Mode=2;
    game.UpdateGameInput(IOID_WYPTN);
    assert(wp.Current==3 && wp.HitRoom==13);
    game.UpdateGameInput(IOID_WYPTN);
    assert(wp.Current==1);
    blitz.UpdateGameInput(IOID_WYPTP);
    assert(wp.Current==3);
    wp.Cleared=4;
    wp.GetLastWaypoint();
    assert(wp.Current==4);
    wp.SetCurrentGoals(-1);
    assert(wp.Current==0 && wp.HitRoom==10);
    wp.SetCurrentGoals(66);
    assert(wp.Current==4 && wp.HitRoom==14);

    calls.clear();
    game.InitHUD();
    assert(hud.progress==&wp.Progress && hud.current==&wp.Current && hud.option==1);
    assert(calls=="SH" && hud.count==4 && game.Icons.NearDistanceSquared==1600);
    MMSTATE.TimeLimit=32.5f;
    blitz.InitHUD();
    assert(hud.option==0 && player.Hud.BlitzTimer.StartTime==32.5f);
    BlitzCheatTime=25;
    blitz.InitHUD();
    assert(player.Hud.BlitzTimer.StartTime==25.0f);
    circuit.InitHUD();
    assert(player.Hud.cleared==5 && circuit.Icons.NearDistanceSquared==400);

    player.Car.Sim.ResetRotation=0.125f;
    player.Car.Sim.ResetPosition={9,8,7};
    player.Score=123;
    wp.LastGoal=3;
    points[3].Heading=std::bit_cast<i32>(90.0f);
    points[3].Position={10,11,12};
    circuit.HitWaterHandler();
    assert(player.recoveryX==10 && std::fabs(player.recoveryAngle+1.57079633f)<0.0001f);
    assert(player.Score==123 && player.Car.Sim.ResetPosition.x==9 && player.Car.Sim.ResetRotation==0.125f);
    assert(wp.GetHeading(-1)==0.0f && wp.GetHeading(5)==0.0f);
    char name[]="city";
    char bad[]="";
    auto& races=*game.RaceData;
    assert(races.GetNumRaces()==0 && !races.Load(bad) && errors==1);
    data="header\ntruncated,0,1,2,3\n";
    assert(!races.Load(name));
    const std::string row="event,0,1,2,3,4,0.5,0.25,5,6.5,0.25,1,3,1,7,8,0.125,0.75,9,10.5,0.5\r\n";
    data="header\n";
    for (int i=0; i<16; ++i) data+=row;
    assert(!races.Load(name) && races.GetNumRaces()==15);
    data="header\n"+row+row;
    assert(races.Load(name) && races.GetNumRaces()==2);
    assert(races.GetNumCops(0,mmSkillLevel::Amateur)==4);
    assert(races.GetNumLaps(-1,mmSkillLevel::Professional)==0);
    assert(races.GetTimeLimit(2,mmSkillLevel::Amateur)==0.0f);
    assert(races.GetNumLaps(1,mmSkillLevel::Professional)==9);
    assert(races.GetTimeLimit(1,mmSkillLevel::Professional)==10.5f);
    MMSTATE.EventId=0;
    MMSTATE.GameState=mmGameState::Running;
    MMSTATE.GameMode=mmGameMode::Checkpoint;
    MMCURRPLAYER.Loaded=true;
    game.NextRace();
    assert(MMSTATE.EventId==0 && MMSTATE.GameState==mmGameState::Running && !saves);
    MMCURRPLAYER.unlocked=true;
    game.NextRace();
    assert(MMSTATE.EventId==1 && MMSTATE.GameState==mmGameState::Drive && saves==1);
    assert(MMSTATE.MaxOpponents==3 && MMSTATE.CopDensity==4 && MMSTATE.NumLaps==1);
    assert(MMSTATE.TimeOfDay==mmTimeOfDay::Noon && MMSTATE.Weather==mmWeather::Rain);
    assert(MMSTATE.AmbientDensity==0.5f && MMSTATE.RaceDifficulty==0.25f);
    game.NextRace();
    assert(saves==1);
    MMSTATE.EventId=-1;
    MMSTATE.Difficulty=mmSkillLevel::Professional;
    MMSTATE.GameMode=mmGameMode::Circuit;
    circuit.RaceData->Load(name);
    circuit.NextRace();
    assert(MMSTATE.EventId==0 && MMSTATE.NumLaps==9 && MMSTATE.PedDensity==0.75f);
    assert(MMCURRPLAYER.LastRacePicked==0 && saves==2);
    MMSTATE.GameMode=mmGameMode::Blitz;
    MMSTATE.PedDensity=0.0f;
    blitz.RaceData->Load(name);
    blitz.NextRace();
    assert(MMSTATE.EventId==1 && MMSTATE.NumLaps==9 && MMSTATE.PedDensity==0 && ALLOCATOR.checks==1);
    MMCURRPLAYER.Save(name,0);
    assert(MMCURRPLAYER.saved=="city.sav");
    std::strcpy(MMCURRPLAYER.FilePath,"players");
    MMCURRPLAYER.Save(name,0);
    assert(MMCURRPLAYER.saved=="players\\city.sav");
    // Reference values from the 256-entry table in the pinned assembly.
    u8 sample[]="123456789";
    assert(UpdateCrc(nullptr, 0)==0);
    UpdateCrc(sample, 3);
    assert(UpdateCrc(sample+3, 6)==0xc57b26a2u);
    auto& profile=MMCURRPLAYER;
    profile.Progress=12345;
    profile.Difficulty=1;
    profile.LastCarColor=2;
    profile.LastGamePicked=3;
    profile.LastRacePicked=4;
    std::strcpy(profile.LastCarPicked,"car");
    std::strcpy(profile.PlayerName,"playername");
    std::strcpy(profile.NetName,"netname");
    std::strcpy(profile.FileName,"filename");
    auto& record=profile.CheckpointRecords[0];
    for(int i=0; i<92; ++i) record.gap88[i]=i;
    assert(record.ComputeCRC()==0x1621a47bu && profile.ComputeCRC()==0x38bda101u);
    assert(!record.SaveBinary(nullptr));
    assert(profile.Save(name,1)==1 && savePath=="players\\city.sav");
    assert(outputBytes.size()==3693);
    auto word=[](usize offset) {
        u32 value;
        std::memcpy(&value, outputBytes.data()+offset, 4);
        return value;
    };
    assert(word(0)==1 && word(4)==0x38bda101u && word(8)==12345 && outputBytes[12]==1);
    assert(word(225)==12 && word(229)==0x1621a47bu);
    assert(outputBytes[233+84]==88 && outputBytes[233+88]==84);
    assert(word(225+1156)==12 && word(225+2*1156)==12);
    shortFlush=true;
    assert(!profile.Save(name,1));
    shortFlush=false;
    writeLimit=3692;
    assert(!profile.Save(name,1));
    writeLimit=2;
    assert(!profile.Save(name,1));
    allowOpen=false;
    assert(!profile.Save(name,1));
    assert(!profile.Save(nullptr,1));
}
"""


if __name__ == "__main__":
    unittest.main()
