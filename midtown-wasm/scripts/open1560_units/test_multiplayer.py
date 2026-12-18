"""Synthetic control-flow tests for local multiplayer race state. No transport."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import cops_race, race_modes
    from .multiplayer import PORTS, generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import cops_race, race_modes
    from multiplayer import PORTS, generate
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "multiplayer"


def routine(body, prefix):
    start = body.index(prefix)
    return body[start:body.index("\n}", start) + 2] + "\n"


def grid_methods(assembly):
    # Exercise the four actual grid initializers with in-memory player rows.
    # Do not include any message dispatch or platform implementations.
    races = race_modes.generate(assembly)
    cr = cops_race.generate(assembly)
    rows = routine(races, "struct RacePlayerData\n") + ";\n" + routine(cr, "struct CRPlayerData\n") + ";\n"
    players = races[races.index("template <typename Place, typename Spawn>"):
                    races.index("void mmMultiRace::ChangePlayerData()")]
    vehicle = (CODE / "mmcar/car.cpp").read_text()
    obj = (CODE / "mmgame/netobject.cpp").read_text()
    game = (CODE / "mmgame/gamemulti.cpp").read_text()
    return rows, "\n".join((
        routine(vehicle, "void mmCar::RemoveVehicleAudio("),
        *(routine(obj, "void mmNetObject::" + name + "(") for name in ("Clear", "Init", "SetCar", "SetActive")),
        routine(game, "void mmGameMulti::ActivateMapNetObject("),
        routine(game, "void mmGameMulti::DeactivateMapNetObject("),
        "namespace {\n" + players, routine(cr, "void mmMultiCR::InitNetworkPlayers("),
    ))


class MultiplayerTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            generate("unexpected")
        with self.assertRaises(ValueError):
            PORTS["mmgame/gamemulti.h"][1]("unexpected")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_local_state(self):
        assembly = (CODE / "game.asm").read_text()
        source = generate(assembly)
        for name in ("SendMsg", "SystemMessageCB", "GameMessageCB", "BootPlayerCB", "SendChatMessage", "SendBootMsg"):
            self.assertNotIn(f"void mmGameMulti::{name}(", source)
        path = "mmgame/gamemulti.h"
        original = (CODE / path).read_bytes()
        digest, patch = PORTS[path]
        self.assertEqual(sha256(original).hexdigest(), digest)
        slots = next(line for line in patch(original.decode()).splitlines() if "mmCar* Cars[" in line)
        rows, grids = grid_methods(assembly)
        harness = FIXTURE.replace("@CAR_SLOTS@", slots).replace("@PLAYER_ROWS@", rows)
        methods = source[source.index("extern f32 GameMultiTickRate;"):]
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as directory:
            binary = Path(directory) / "race"
            subprocess.run(["c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-ffp-contract=off",
                            "-I" + str(CODE), "-x", "c++", "-", "-o", str(binary)], cwd=directory,
                           env=dict(os.environ, TMPDIR=directory), timeout=20, check=True,
                           input=harness + methods + grids + TESTS, text=True)
            subprocess.run([str(binary)], cwd=directory, timeout=5, check=True)


FIXTURE = r'''
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <string>
#include <vector>
#include "localize/string_ids.h"
using i32 = int;
using b32 = int;
using u32 = unsigned int;
#define aconst const
#define CAR_TYPE_NETOBJECT 1
using usize = std::size_t;
using f32 = float;
using u8 = unsigned char;
using Callback = std::function<void(void*)>;
struct LocString { char Text[16]; } strings[100];
LocString* AngelReadString(i32 id) { assert(id >= 66 && id <= 74); return strings + id; }
#define STRINGIFY_(x) #x
#define LOC_STR(x) STRINGIFY_(x)
#define LOC_STRING(x) x
#define OPP_ICON_BLANK 11
#define ARTS_DEG_TO_RAD 0.0174532925f
struct Text {
    int capacity = 0;
    std::string value;
    void Init(int n) { capacity = n; }
    void operator=(const char* s) { value = s; }
    void operator+=(const char* s) { value += s; }
};
struct Vector3 {
    Vector3() = default;
    Vector3(float a, float b, float c) : x(a), y(b), z(c) {}
    float x {}, y {}, z {};
    Vector3 operator-(const Vector3& other) const { return {x-other.x,y-other.y,z-other.z}; }
    float Mag2() const { return x*x + y*y + z*z; }
};
struct Motion { struct { Vector3 m3; } Matrix; };
enum class mmGameMode { Cruise, Checkpoint, Blitz, Circuit };
enum class mmCRGameClass { FreeForAll, Team };
struct {
    float AmbientDensity = .5f, CopDensity = .2f, TimeLimit = 60;
    mmGameMode GameMode = mmGameMode::Checkpoint;
    int DisableDamage {}, CRIsRobber {};
    mmCRGameClass CRGameClass = mmCRGameClass::Team;
    char NetName[80] = "local";
} MMSTATE;
static std::string events;
static int deletes, driving, deactivated, unparented, removed;
struct AudioObserver {
    int count {}, lastPump {};
    void Update();
};
struct mmCar {
    Motion* GetICS() { return &motion; }
    Motion motion;
    void Init(const char* model, int type, int) {
        assert(!std::strcmp(model, "first") && type == CAR_TYPE_NETOBJECT);
    }
    void RemoveVehicleAudio();
    void EnableDriving(bool state) { enabled = state; ++driving; }
    bool enabled {};
    struct {
        Vector3 ResetPosition;
        float ResetRotation {};
        bool EnableDamage {};
        AudioObserver* NetworkCarAudio {};
        void RemoveNetVehicleAudio() { ++removed; }
        void Reset() {}
        void SetResetPos(Vector3 p) { ResetPosition = p; }
    } Sim;
    void Reset() { ++resets; events += 'c'; }
    int resets {}, Model {};
    ~mmCar() { ++deletes; }
};
struct Catalog {
    int NumVehicles = 3;
    struct Vehicle { const char* BaseName; int Flags = 0; } vehicles[3] {{"first"},{"second"},{"third"}};
    Vehicle* GetVehicleInfo(const char* name) {
        assert(!std::strcmp(name, "first"));
        return vehicles;
    }
    Vehicle* GetVehicleInfo(int i) { return vehicles+i; }
} catalog;
Catalog* VehicleListPtr = &catalog;
Catalog* VehList() { return &catalog; }
struct { struct { void Unparent(int*) { ++unparented; } } ObjectsChain; } city;
auto CullCity() { return &city; }
struct mmIntersection {
    Vector3 Position;
    void InitSegment(Vector3 start, Vector3 end, void*, int mode, int flags) {
        assert(mode == 2 && flags == 0 && start.y == 7 && end.y == -5);
        Position = {start.x, 1, start.z};
    }
};
struct {
    int count {};
    bool Collide(mmIntersection* hit, int a, int b, int c) {
        assert(a == 1 && !b && !c);
        ++count;
        return hit->Position.x >= 0;
    }
} PHYS;
struct mmNetObject {
    int Score {}, PlayerID {}, writes {};
    float Time {};
    b32 IsEnabled {}, Active {};
    int Flags {}, UpdateCount {}, MatrixChanged {};
    float field_BC {}, field_C0 {}, ActivateTime {};
    Motion* ICS {};
    mmCar* Car {};
    const char* name {};
    const char* GetNodeName() const { return name; }
    void SetLocalData() { ++writes; }
    void SetName(const char* value) { name = value; }
    void Clear();
    void Init(mmCar*, const char*, i32, ulong, const char*);
    void SetCar(mmCar*);
    void SetActive(b32);
    void ReInit(mmCar* car, const char* model, int, int, const char* label) {
        assert(car == Car && model == catalog.vehicles[unparented % 3].BaseName && !std::strcmp(label, "empty"));
    }
    void Deactivate() { IsEnabled = false; ++deactivated; }
};
@PLAYER_ROWS@
struct NetAudioManager {};
NetAudioManager* NETAUDMGRPTR;
struct {
    bool host = true;
    int calls {}, records {};
    Callback sys, app;
    bool IsHost() { return host; }
    char peer[6] = "peer";
    int GetPlayers(void*) { return 5; }
    int GetPlayerID(int i) { return 90 + i; }
    char* GetEnumPlayer(int) { return peer; }
    bool GetEnumPlayerData(int i, RacePlayerData* row, int count) {
        assert(count == 0xb4);
        std::strcpy(row->vehicle, "first");
        row->ready = (i != 2);
        row->gridSlot = i;
        return i != 3;
    }
    bool GetEnumPlayerData(int i, CRPlayerData* row, int count) {
        assert(count == 0xb4);
        std::strcpy(row->Vehicle, "first");
        row->Ready = (i != 2);
        row->StartPosition = i;
        return i != 3;
    }
    int LocalPlayerID() { return 90; }
    void SetSysCallback(Callback cb) { sys = cb; }
    void SetAppCallback(Callback cb) { app = cb; }
    void GetPlayerData(int id, void* memory, int count) {
        assert(count == 0xb4);
        ++records;
        std::memcpy(static_cast<char*>(memory) + 0xb0, &id, sizeof(id));
    }
    void Update() { ++calls; }
} NETMGR;
void AudioObserver::Update() { ++count; lastPump = NETMGR.calls; events += 'n'; }
f32 GameMultiTickRate = .05f;
struct Simulation { f32 GetUpdateDelta() { return .05f; } } sim;
Simulation* Sim() { return &sim; }
struct Device {
    char c;
    void Reset() { events += c; }
} audio{'a'}, input{'i'};
Device* AudMgr() { return &audio; }
Device* GameInput() { return &input; }
struct {
    void BeginTask(int id, int) { assert(id == 64); events += '['; }
    void EndTask(int) { events += ']'; }
} loader;
auto Loader() { return &loader; }
struct OppIcon {
    bool Enabled {};
    void* Position {};
    int Place {}, Color {};
    char Name[16] {};
};
using OppIconInfo = OppIcon;
struct Registrar {
    int registered {};
    void RegisterOpponents(OppIcon*, int n, void* = nullptr) { registered = n; }
};
struct mmText {
    static void* CreateLocFont(int id, int width) { assert(id == 65 && width == 640); return &sim; }
    static void DeleteFont(void* f) { assert(f == &sim); events += 'f'; }
};
struct { int GetWidth() { return 640; } } pipeFixture;
auto Pipe() { return &pipeFixture; }
void Displayf(const char*) {}
void agiBeginCones() { events += 'l'; }
struct RosterView {
    std::vector<int> ids, flags;
    std::vector<std::string> names;
    Callback boot;
    void SetBootCB(Callback callback) { boot = callback; }
    void AddName(char* name, int id, int flag) {
        names.emplace_back(name); ids.push_back(id); flags.push_back(flag);
    }
};
struct {
    bool readOnly {}, disabled {}, empty {};
    void RestartRO(bool ro) { readOnly = ro; }
    void DisableNextRace() { disabled = true; }
    void SetMessage(LocString* s) { empty = !s->Text[0]; }
} results;
RosterView roster;
struct PopupView {
    RosterView* Roster = &roster;
    decltype(results)* Results = &results;
} popup;
struct Timer {
    int resets {};
    float StartTime {};
    void Init(bool down, float start) { assert(down && !start); }
    void Reset() { ++resets; }
};
struct Points {
    int LastGoal = 3, Cleared = 2, Current = 1, Count = 3, field_30 {};
    void GetWaypoint(int i, Vector3& out) { out = {i == 1 ? 0.f : 10.f, 5, 0}; }
    float GetStartAngle() { return 0; }
    void GetStart(Vector3& out) { out = {1, 2, 3}; }
    float GetHeading(int i) { assert(i == 3); return 90; }
};
struct Local {
    mmCar Car;
    int Score = 17;
    Registrar HudMap;
    struct {
        int place {}, total {}, messages {};
        LocString* last {};
        void SetMessage(LocString* text, float seconds, bool top) {
            assert(seconds == 5 && top);
            last = text;
            ++messages;
        }
        void SetStandings(int p, int n) { place = p; total = n; }
    } Hud;
    void Reset() {
        assert(Car.Sim.ResetPosition.x == 10 && std::fabs(Car.Sim.ResetRotation+1.5707963f) < .00001f);
        Score = -1;
        events += 'p';
    }
};
struct mmGame {
    int Init() { events += 'I'; return 7; }
    void InitGameStrings() { events += 's'; }
    virtual void Reset() { events += 'r'; }
    virtual void HitWaterHandler() { events += 'h'; }
    void Update() { events += 'u'; }
};
struct mmGameMulti : mmGame {
    Local local;
    Local* Player = &local;
    Points* Waypoints {};
    mmNetObject NetObjects[8], PlayerObject;
@CAR_SLOTS@
    OppIcon OppIcons[8];
    void* field_1EE4C[8] {};
    int field_1EE9C = 8;
    float Time = 10, GameStateWait = 5;
    Vector3 ResetPosition;
    Text field_1E57C, field_1E584;
    Timer TimeLimit;
    PopupView* Popup = &popup;
    Registrar Icons;
    void AddChild(Timer*) { events += 't'; }
    void AddChild(NetAudioManager*) { events += 'm'; }
    void SystemMessageCB(void* bound, void* data) { assert(!bound && data == this); events += 'S'; }
    void GameMessageCB(void* bound, void* data) { assert(!bound && data == this); events += 'G'; }
    void BootPlayerCB(void* bound, void* data) { assert(!bound && data == this); events += 'B'; }
    void SendMsg(int id) { assert(id == 0x205); events += '!'; }
    void FinishMessage(int);
    void UpdateNetWorkAudio();
    void ActivateMapNetObject(int);
    void DeactivateMapNetObject(int);
    int field_1E58C {};
    void StartXYZ(int slot, Vector3& pos, Vector3&, float, float) { pos.x = float(slot); }
    void RespawnXYZ(Vector3& pos, float&) { pos = {1,2,3}; }
    void InitNetworkPlayers() { events += 'N'; }
    int Init();
    void HitWaterHandler() override;
    void Reset() override;
    void InitRoster();
    void InitGameStrings();
    void InitOtherPlayers();
    void EnableRacers();
    void DisableRacers();
    void DropThruCityHandler();
    void ClearNetObjects();
    void RegisterMapNetObjects(int);
    void UpdateGame();
    void Update();
    void UpdateScore();
    void BootStrapCars();
};
struct mmMultiBlitz : mmGameMulti { void InitNetworkPlayers(); };
struct mmMultiCircuit : mmGameMulti { void InitNetworkPlayers(); };
struct mmMultiRace : mmGameMulti { void InitNetworkPlayers(); };
struct mmMultiCR : mmGameMulti {
    void InitNetworkPlayers();
    short field_1EEC4[16] {};
    int field_1EEE4 {};
};
'''

TESTS = r'''
template <class Mode>
void checkSlots(mmGameMode mode, bool bootstrap)
{
    MMSTATE.GameMode = mode;
    Mode game;
    Points course;
    if (mode != mmGameMode::Cruise) game.Waypoints = &course;
    int before = deletes, detached = removed;
    for (int pass = 0; pass < 2; ++pass)
    {
        NETMGR.host = pass != 0;
        game.InitNetworkPlayers();
        assert(game.PlayerObject.Car == &game.local.Car);
        assert(game.PlayerObject.PlayerID == 90);
        // All eight slots are occupied, including the placeholders allocated
        // for the local player, unavailable rows and ineligible racers.
        for (int i = 0; i < 8; ++i)
        {
            auto* car = game.Cars[i];
            assert(car && car != game.PlayerObject.Car);
            for (int j = 0; j < i; ++j) assert(car != game.Cars[j]);
            const auto& object = game.NetObjects[i];
            assert(object.Car == car && object.ICS == car->GetICS());
        }
        assert(!game.NetObjects[0].Active && !game.NetObjects[3].Active);
        assert(game.NetObjects[2].Active || game.NetObjects[1].Active);
        assert(deletes == before + 8 * pass + (pass + 1) * bootstrap);
        assert(removed == detached + 8 * pass);
    }
    for (int i = 0; i < 8; ++i) game.ActivateMapNetObject(i);
    game.ClearNetObjects();
    game.ClearNetObjects();
    assert(deletes == before + 16 + 2 * bootstrap && removed == detached + 16);
    assert(game.PlayerObject.Car == &game.local.Car);
    for (int i = 0; i < 8; ++i)
    {
        assert(!game.Cars[i] && !game.NetObjects[i].Car && !game.NetObjects[i].ICS);
        assert(!game.OppIcons[i].Enabled && !game.OppIcons[i].Position);
        assert(!game.NetObjects[i].IsEnabled && !game.NetObjects[i].Active);
    }
}

int main()
{
    mmGameMulti game;
    for (auto* slot : game.Cars) assert(!slot);
    game.ClearNetObjects();
    for (int i = -1; i <= 8; ++i)
    {
        game.FinishMessage(i);
        assert(game.local.Hud.last == &strings[i >= 0 && i < 8 ? 66 + i : 74]);
    }
    assert(game.local.Hud.messages == 10);
    Points waypoints;
    assert(game.Init() == 7 && events == "It");
    assert(MMSTATE.CopDensity == 0 && MMSTATE.AmbientDensity == 0);
    assert(game.TimeLimit.StartTime == 60 && game.TimeLimit.resets == 1);
    assert(!results.readOnly && results.disabled && results.empty);
    NETMGR.sys(&game); NETMGR.app(&game); roster.boot(&game);
    assert(events == "ItSGB");
    NETMGR.host = false;
    game.Init();
    assert(results.readOnly && game.TimeLimit.resets == 1);
    NETMGR.host = true;
    MMSTATE.GameMode = mmGameMode::Blitz;
    game.Init();
    assert(game.TimeLimit.resets == 1);
    game.InitGameStrings();
    assert(game.field_1E57C.capacity == 150 && game.field_1E57C.value == "53|54|55|56|57|58|59");
    assert(game.field_1E584.capacity == 74 && game.field_1E584.value == "60");

    events.clear();
    game.DropThruCityHandler();
    assert(events == "h!");
    game.Waypoints = &waypoints;
    game.local.Car.Sim.ResetPosition = {42,0,0};
    game.local.Car.Sim.ResetRotation = .75f;
    game.DropThruCityHandler();
    assert(events == "h!p!" && game.local.Score == 17);
    assert(game.local.Car.Sim.ResetPosition.x == 42 && game.local.Car.Sim.ResetRotation == .75f);
    MMSTATE.GameMode = mmGameMode::Cruise;
    game.HitWaterHandler();
    assert(events == "h!p!h!");

    events.clear();
    game.Update();
    game.UpdateGame();
    assert(events == "lu" && NETMGR.calls == 20 && game.PlayerObject.writes == 1);
    assert(game.PlayerObject.Score == 17 && game.PlayerObject.Time == 10);
    game.Time = 12;
    game.local.Score = 4;
    NETMGR.host = false;
    game.UpdateGame(); game.UpdateGame();
    assert(game.PlayerObject.writes == 1); // equality to the tick rate waits another update
    game.UpdateGame();
    assert(game.PlayerObject.writes == 2 && NETMGR.calls == 80);
    assert(game.PlayerObject.Score == 4 && game.PlayerObject.Time == 10);

    game.BootStrapCars();
    assert(unparented == 3 && deactivated == 2 && deletes == 1);
    auto slot = [&](int i, int id, const char* name, bool active, bool enabled, float x) {
        auto& o = game.NetObjects[i];
        o.Active = active; o.IsEnabled = enabled; o.PlayerID = id; o.name = name;
        o.Car = game.Cars[i] = new mmCar;
        o.ICS = o.Car->GetICS();
        o.ICS->Matrix.m3 = {x,5,0};
        o.Score = 2;
    };
    slot(0, 2, "left", true, true, 4);
    slot(1, 7, "right", true, true, 7);
    slot(3, 90, "self", true, true, 5);
    slot(4, 8, "waiting", false, true, 1);
    slot(7, 9, "long-player-name-1234", true, false, -2);
    game.local.Car.GetICS()->Matrix.m3 = {5,5,0};
    AudioObserver nodes[8];
    for (int i : {0,3,4,7}) game.Cars[i]->Sim.NetworkCarAudio = &nodes[i];
    events.clear();
    game.UpdateGame();
    assert(events == "n" && nodes[0].count == 1 && nodes[0].lastPump == 100);
    for (int i = 1; i < 8; ++i) assert(!nodes[i].count);
    game.Cars[1]->Sim.NetworkCarAudio = &nodes[1];
    game.NetObjects[7].IsEnabled = true;
    game.NetObjects[4].Active = 0x100; // supplied procedure reads the low byte
    game.NetObjects[2].IsEnabled = game.NetObjects[2].Active = 1; // no car yet
    game.UpdateNetWorkAudio();
    assert(nodes[0].count == 2 && nodes[1].count == 1 && nodes[7].count == 1);
    assert(!nodes[3].count && !nodes[4].count);
    game.NetObjects[7].IsEnabled = false;
    game.NetObjects[4].Active = 0;
    game.NetObjects[2].IsEnabled = game.NetObjects[2].Active = 0;
    game.InitRoster();
    assert((roster.ids == std::vector<int>{90,2,7,9}));
    assert((roster.flags == std::vector<int>{0,2,7,9}));
    assert(roster.names.front() == "local" && roster.names[1] == "left" && NETMGR.records == 3);
    game.EnableRacers();
    assert(driving == 5 && game.local.Car.enabled && game.Cars[7]->Sim.EnableDamage && !game.Cars[4]->enabled);
    MMSTATE.DisableDamage = 1;
    game.EnableRacers();
    assert(game.Cars[0]->enabled && !game.Cars[0]->Sim.EnableDamage && !game.local.Car.Sim.EnableDamage);
    game.DisableRacers();
    assert(driving == 15 && !game.local.Car.enabled && !game.Cars[1]->enabled);
    game.RegisterMapNetObjects(1);
    assert(!game.OppIcons[7].Enabled && game.OppIcons[4].Place == 11 && game.OppIcons[4].Enabled);
    game.RegisterMapNetObjects(0);
    assert(game.Icons.registered == 8 && game.local.HudMap.registered == 8);
    assert(!game.OppIcons[4].Enabled && !game.OppIcons[4].Position);
    assert(game.OppIcons[7].Enabled && game.OppIcons[7].Name[15] == 0);
    assert(game.OppIcons[0].Position == &game.Cars[0]->GetICS()->Matrix);

    game.field_1EE4C[2] = reinterpret_cast<void*>(1);
    game.UpdateScore();
    assert(game.local.Score == 2 && game.local.Hud.place == 3 && game.local.Hud.total == 4);
    assert(game.OppIcons[0].Place == 3 && game.OppIcons[1].Place == 3);
    game.field_1EE4C[0] = reinterpret_cast<void*>(1);
    game.NetObjects[1].Score = 3;
    game.UpdateScore();
    assert(!game.OppIcons[0].Enabled && game.OppIcons[1].Place == 3 && game.local.Hud.place == 4);
    waypoints.field_30 = 1;
    waypoints.Cleared = 10;
    game.UpdateScore();
    assert(game.local.Score == 10 && game.local.Hud.place == 4);

    events.clear();
    game.InitOtherPlayers();
    assert(events == "maicccccr[N]cccc");
    assert(game.Time == 0 && game.GameStateWait == 0 && game.field_1EE9C == 0);
    assert(!game.field_1EE4C[0] && !game.field_1EE4C[2]);
    assert(PHYS.count == 4 && game.ResetPosition.y == 1);
    assert(game.Cars[0]->resets == 2 && game.Cars[0]->Sim.ResetPosition.x == 4);
    assert(game.Cars[3]->resets == 1 && game.Cars[4]->resets == 1 && game.Cars[7]->resets == 1);
    game.ClearNetObjects();
    game.ClearNetObjects();
    assert(deletes == 6 && !game.NetObjects[7].Car && !game.Cars[0]);
    delete NETAUDMGRPTR;
    NETAUDMGRPTR = nullptr;
    checkSlots<mmMultiBlitz>(mmGameMode::Blitz, false);
    checkSlots<mmMultiCircuit>(mmGameMode::Circuit, false);
    checkSlots<mmMultiRace>(mmGameMode::Checkpoint, true);
    checkSlots<mmMultiRace>(mmGameMode::Cruise, true);
    checkSlots<mmMultiCR>(mmGameMode::Cruise, true);
}
'''


if __name__ == "__main__":
    unittest.main()
