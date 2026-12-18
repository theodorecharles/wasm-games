"""32-bit local peer-event tests. No game, devices or transport."""

from hashlib import sha256
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import multiplayer, peer_events
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import multiplayer, peer_events
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class PeerEventTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            peer_events.generate("unexpected")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned Open1560 and 32-bit C++")
    def test_local_callbacks(self):
        assembly = ASM.read_text()
        source = peer_events.generate(assembly)
        self.assertEqual(re.findall(r"^\w+ mmGameMulti::(\w+)\(", source, re.M),
                         ["SystemMessageCB", "GameMessageCB", "ParseChatMessage"])
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="peer-events-") as temp:
            work = Path(temp)
            stage_headers(work)
            # Match the normal stage_engine.py standalone platform declarations.
            ports = dict(multiplayer.PORTS)
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')
                .replace("    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n"
                         "    bool InSession() const")
                .replace("b32 in_session_;", "i32 in_session_;").replace("b32 in_lobby_;", "i32 in_lobby_;"))
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;")
                .replace("AudSound** Streams;", "AudStream** Streams;"))
            for name, (digest, transform) in ports.items():
                data = (CODE / name).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-Wno-invalid-offsetof",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=35)
            subprocess.run(compiler + ["-fsyntax-only"], input=source, **run)
            # Exercise the supplied position/score code in the same local fixture.
            header = (CODE / "mmgame/netobject.h").read_text()
            object_code = (CODE / "mmgame/netobject.cpp").read_text()
            checks = "\n".join((
                FIXTURE.replace("@EVENT@", section(header, "#define NET_FLAG_HORN", "class mmNetObject final")),
                *(method(object_code, "void mmNetObject::" + name + "(")
                  for name in ("ReInit", "SetCar", "SetActive", "PositionUpdate")),
                method(multiplayer.generate(assembly), "void mmGameMulti::UpdateScore("),
                source[source.index("namespace {"):],
                CHECKS,
            ))
            subprocess.run(["c++", "-std=c++17", "-m32", "-x", "c++", "-", "-Wall", "-Wextra",
                            "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-o", "check"],
                           input=checks, **run)
            subprocess.run(["./check"], **run)


FIXTURE = r"""
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <string>
using i32 = int;
using u32 = unsigned;
using u16 = unsigned short;
using u8 = unsigned char;
using b32 = bool;
using usize = std::size_t;
using f32 = float;
#define aconst const
#define CAR_FLAG_SIREN_ON 4
#define LOC_TEXT(s) (s)
static constexpr float time_delta = 1.f/60;
static std::string order, debug, error;
void Debugf(const char* text) { debug = text; }
void Errorf(const char* text) { error = text; }
const char* AngelReadString(unsigned id) {
    assert(61 <= id && id <= 63);
    return id == 61 ? "end" : id == 62 ? "joined" : "removed";
}
enum class mmGameMode { Cruise, Checkpoint, CnR, Circuit };
enum class mmGameState { Running=-1, Menus=0, Drive=1 };
struct {
    mmGameState GameState = mmGameState::Drive;
    mmGameMode GameMode = mmGameMode::Checkpoint;
} MMSTATE;
struct Vector3 {
    float x{}, y{}, z{};
    Vector3 operator-(const Vector3& b) const { return {x-b.x, y-b.y, z-b.z}; }
    float Mag2() const { return x*x + y*y + z*z; }
    float Dist2(const Vector3& b) const { return (*this-b).Mag2(); }
};
@EVENT@
struct NETSYS_MSG { u32 kind, sender, ignored[3]; void* payload; };
static_assert(offsetof(NETSYS_MSG, payload) == 0x14 && offsetof(NETGAME_MSG, StringValue) == 0x44);
struct Directory {
    char name[16] = "Taylor";
    bool host{}, found{true};
    int reads{}, lookups{};
    ulong LocalPlayerID() { return 9; }
    bool IsHost() { return host; }
    int GetPlayerData(ulong id, void* row, int bytes) {
        assert(bytes == 0xb4 && id != 0);
        ++reads;
        if (!found) return 0;
        std::strcpy(static_cast<char*>(row), "Blue");
        i32 variant = 4;
        std::memcpy(static_cast<char*>(row)+0x50, &variant, sizeof(variant));
        return 1;
    }
    char* GetPlayerName(ulong) { ++lookups; return found ? name : nullptr; }
    int GetPlayerName(ulong id, char* dst) {
        if (auto* value = GetPlayerName(id)) { std::strcpy(dst, value); return 1; }
        return 0;
    }
} NETMGR;
struct Commentary {
    std::string last;
    int calls{};
    void Play(char* text) { ++calls; last = text; }
} voice;
struct Audio {
    Commentary* ptr = &voice;
    Commentary* GetVoiceCommentaryPtr() { return ptr; }
} audio;
Audio* AudMgr() { return &audio; }

struct Transform {
    Vector3 m3, angles;
    void Identity() { *this = {}; }
    void FromEulers(Vector3 a) { angles = a; }
};
struct Motion { Transform Matrix; Vector3 LinearMomentum; };
struct mmCar {
    Motion motion;
    Motion* GetICS() { return &motion; }
    struct {
        float Steering{}, Brakes{}, CurrentDamage{};
        struct { float Throttle{}; } Engine;
        struct {
            int gear = 2;
            bool IsReverse() { return gear == 0; }
            void SetCurrentGear(int value) { gear = value; }
        } Trans;
        Vector3 pos;
        bool horn{}, siren{};
        void PlayHorn() { horn = true; }
        void StopHorn() { horn = false; }
        void StartSiren() { siren = true; }
        void StopSiren() { siren = false; }
        void SetResetPos(Vector3 value) { pos = value; order += 'p'; }
    } Sim;
    struct { int CarFlags{}; } Model;
    std::string vehicle;
    int variant{}, resets{}, clears{};
    void ReInit(const char* v, int paint) { order += 'i'; vehicle = v; variant = paint; }
    void Reset() { order += 'r'; ++resets; }
    void ClearDamage() { ++clears; }
};
struct Catalog {
    const char* BaseName{};
    Catalog* GetVehicleInfo(const char* name) { BaseName = name; return this; }
} catalog;
Catalog* VehList() { return &catalog; }
struct mmNetObject {
    mmCar* Car{};
    Motion* ICS{};
    Transform Matrix;
    ulong PlayerID{};
    bool Active{}, IsEnabled{}, MatrixChanged{};
    u32 UpdateCount{}, Flags{};
    int Score{}, activations{};
    float Time{}, ActivateTime{}, field_BC{}, field_C0{}, Steering{}, PrevSteering{}, SteeringDelta{},
          Brakes{}, PrevBrakes{}, BrakesDelta{}, Throttle{}, PrevThrottle{}, ThrottleDelta{};
    std::string name;
    void SetName(const char* value) { name = value; }
    void Activate() { ++activations; }
    void Deactivate() { IsEnabled = false; order += 'd'; }
    void ReInit(mmCar*, const char*, i32, ulong, const char*);
    void SetCar(mmCar*);
    void SetActive(b32);
    void PositionUpdate(NETGAME_MSG*);
};
struct { bool Enabled{}; int Place{}; } OppIcons[8];
struct {
    mmCar Car;
    int Score{};
    struct {
        std::string message, second, chat;
        int alerts{}, posts{}, place{}, total{};
        void PlayNetAlert() { ++alerts; }
        void SetMessage(const char* text, float duration, bool flag) {
            assert(duration == 5 && !flag);
            message = text;
        }
        void SetMessage2(const char* text) { second = text; }
        void PostChatMessage(const char* text) { ++posts; chat = text; }
        void SetStandings(int p, int n) { place = p; total = n; }
    } Hud;
} player;
struct {
    int added{};
    ulong last{};
    std::string name;
    void AddName(char* value, ulong id, int flag) {
        assert(!flag); ++added; last = id; name = value; order += 'a';
    }
} roster;
struct { decltype(roster)* Roster = &roster; } popup;
struct {
    int Current{}, Count{6}, Cleared{2}, field_30{};
    void GetWaypoint(int, Vector3& goal) { goal = {10,0,0}; }
} waypoints;
struct mmGameMulti {
    decltype(player)* Player = &player;
    decltype(popup)* Popup = &popup;
    decltype(waypoints)* Waypoints = &waypoints;
    mmNetObject NetObjects[8];
    mmCar* Cars[8]{};
    void* field_1EE4C[8]{};
    int icons{}, registered{-1}, systemCalls{}, gameCalls{}, recorded{}, NoKicking{};
    float Time{1};
    ulong recipient{};
    std::string reply;
    NETSYS_MSG* sys{};
    NETGAME_MSG* app{};
    void SystemMessage(NETSYS_MSG* event) { ++systemCalls; sys = event; order += 's'; }
    void GameMessage(NETGAME_MSG* event) { ++gameCalls; app = event; }
    void RespawnXYZ(Vector3& pos, f32& rotation) { order += 'x'; pos = {3,7,5}; rotation = 1; }
    void ActivateMapNetObject(int i) { ++icons; OppIcons[i].Enabled = true; }
    void RegisterMapNetObjects(int flag) { registered = flag; }
    void SendMsg(int id) { recorded = id; }
    void SendToChatMessage(char* text, ulong id) { reply = text; recipient = id; }
    void SystemMessageCB(void*, void*);
    void GameMessageCB(void*, void*);
    int ParseChatMessage(char*, int);
    void UpdateScore();
};
"""


CHECKS = r"""
int main() {
    constexpr u32 remote = 0x80000009u;
    mmGameMulti game;
    mmCar cars[8];
    for (int i = 0; i < 8; ++i) game.Cars[i] = &cars[i];
    game.NetObjects[0].Active = true;
    game.NetObjects[0].PlayerID = NETMGR.LocalPlayerID();
    game.NetObjects[0].Car = &cars[0];
    auto& peer = game.NetObjects[1];
    auto& hud = player.Hud;
    game.SystemMessageCB(nullptr, nullptr);
    game.GameMessageCB(nullptr, nullptr);
    char name[] = "Taylor";
    NETSYS_MSG join{0x2c, remote, {}, name};
    game.SystemMessageCB(nullptr, &join);
    assert(peer.Active && !peer.IsEnabled && peer.PlayerID == remote);
    assert(peer.Car == &cars[1] && peer.ICS == cars[1].GetICS());
    assert(cars[1].vehicle == "Blue" && cars[1].variant == 4);
    assert(cars[1].Sim.pos.y == 7 && cars[1].resets == 1);
    assert(roster.added == 1 && roster.last == remote && roster.name == "Taylor");
    assert(order == "iaxdpr" && !game.systemCalls);
    game.SystemMessageCB(nullptr, &join); // Duplicate
    assert(NETMGR.reads == 1 && roster.added == 1);
    auto other = join;
    other.sender = 10;
    for (int i = 2; i < 8; ++i) game.NetObjects[i].Active = true;
    game.SystemMessageCB(nullptr, &other); // Full
    assert(NETMGR.reads == 1 && roster.added == 1);
    for (int i = 2; i < 8; ++i) game.NetObjects[i].Active = false;
    NETMGR.found = false;
    game.SystemMessageCB(nullptr, &other);
    assert(NETMGR.reads == 2 && !game.NetObjects[2].Active && roster.added == 1);
    NETMGR.found = true;
    struct Row { char vehicle[0x50]; int variant; } model{"Red", 2};
    NETSYS_MSG changed{0x32, 10, {}, &model};
    order.clear();
    game.SystemMessageCB(nullptr, &changed);
    assert(order.empty() && !NETMGR.lookups);
    changed.sender = remote;
    game.SystemMessageCB(nullptr, &changed);
    assert(order == "is" && game.sys == &changed && peer.name == "Taylor");
    assert(cars[1].vehicle == "Red" && cars[1].variant == 2);
    NETMGR.found = false;
    game.SystemMessageCB(nullptr, &changed);
    assert(order == "iss" && game.systemCalls == 2);
    auto leave = join;
    leave.kind = 0x2d;
    game.SystemMessageCB(nullptr, &leave);
    assert(game.sys == &leave && game.systemCalls == 3);

    NETGAME_MSG event{};
    auto deliver = [&](int id, ulong sender) {
        event.MessageId = id; event.SenderId = i32(sender);
        game.GameMessageCB(nullptr, &event);
    };
    deliver(0x1fa, remote);
    assert(!peer.IsEnabled && !hud.alerts && error == "GetPlayerName failed?");
    NETMGR.found = true;
    deliver(0x1fa, 10);
    assert(!peer.IsEnabled && hud.alerts == 1 && hud.message == "Taylor" && hud.second == "joined");
    deliver(0x1fa, remote);
    assert(peer.IsEnabled && peer.activations == 1 && game.registered == 0);
    MMSTATE.GameMode = mmGameMode::Cruise;
    deliver(0x1fa, remote);
    assert(game.registered == 1);
    MMSTATE.GameMode = mmGameMode::CnR;
    game.registered = -1;
    deliver(0x1fa, remote);
    assert(game.registered == 1);

    deliver(PlayerUpdate, 9);
    deliver(PlayerUpdate, 10);
    deliver(0x205, 9);
    deliver(0x205, 10);
    assert(!game.icons && !cars[0].resets && cars[1].resets == 1 && !game.gameCalls);
    event.Position = {8, 0, 0};
    event.Velocity = {1, 0, -3};
    event.Rotation = {0, 0.5f, 0};
    event.Steering = 0.25f; event.Throttle = 255;
    event.Time = 4; event.Score = 3;
    deliver(PlayerUpdate, remote);
    assert(game.Time == 4 && game.icons == 1 && OppIcons[1].Enabled);
    assert(peer.Score == 3 && peer.ICS->Matrix.m3.x == 8 && peer.ICS->LinearMomentum.z == -3);
    assert(peer.ICS->Matrix.angles.y == .5f && cars[1].Sim.Steering == .25f && cars[1].Sim.Engine.Throttle == 1);
    game.UpdateScore();
    assert(hud.place == 2 && hud.total == 2 && OppIcons[1].Place == 1);
    event.Time = 0; event.LastUpdateIdx = 3; event.Score = 1;
    deliver(PlayerUpdate, remote);
    game.UpdateScore();
    assert(game.Time == 4 && game.icons == 1 && hud.place == 1 && OppIcons[1].Place == 2);
    event.Time = 12; event.LastUpdateIdx = 2; event.Score = 5;
    deliver(PlayerUpdate, remote); // Older update must not replace the new score.
    assert(peer.Score == 1 && peer.Time == 0 && game.Time == 4);
    NETMGR.host = true;
    event.LastUpdateIdx = 4; event.Score = 2;
    deliver(PlayerUpdate, remote);
    game.UpdateScore();
    assert(game.Time == 4 && peer.Time == 12 && hud.place == 2);
    deliver(0x205, remote);
    assert(cars[1].resets == 2 && debug == "received remote car reset message.");
    deliver(0x1fd, remote);
    deliver(0x1fd, 9);
    deliver(0x1fd, 10);
    assert(cars[1].clears == 1 && cars[0].clears == 1);

    struct ChatBuffer { NETGAME_MSG line; char tail[320]; } buffer{};
    buffer.line.SenderId = i32(remote);
    buffer.line.MessageId = Chat;
    auto chat = [&](const std::string& text) {
        char* dest = reinterpret_cast<char*>(&buffer) + offsetof(NETGAME_MSG, StringValue);
        assert(text.size() < sizeof(buffer.tail));
        std::memcpy(dest, text.c_str(), text.size()+1);
        game.GameMessageCB(nullptr, &buffer.line);
    };
    const int before = hud.alerts;
    chat("passing on the left");
    assert(hud.chat == "Taylor: passing on the left" && hud.alerts == before + 1);
    chat("/wav");
    assert(hud.posts == 2 && hud.chat == "Taylor: /wav");
    chat("/wav ");
    assert(hud.posts == 2 && voice.calls == 0);
    audio.ptr = nullptr;
    chat("/wav empty");
    assert(hud.posts == 2 && voice.calls == 0);
    audio.ptr = &voice;
    chat("/wav hello");
    assert(voice.calls == 1 && voice.last == "hello" && hud.alerts == before + 2);
    chat(std::string(300, 'x'));
    assert(hud.chat == "Taylor: " + std::string(247, 'x'));

    game.NoKicking = 1;
    deliver(BootPlayer, remote);
    assert(game.recipient == remote && game.reply == "Cheating bastard!");
    assert(MMSTATE.GameState == mmGameState::Drive);
    game.NoKicking = 0;
    deliver(BootPlayer, remote);
    assert(hud.message == "removed" && MMSTATE.GameState == mmGameState::Menus);
    MMSTATE.GameState = mmGameState::Running;
    u32 ended = 0x2f;
    game.SystemMessageCB(nullptr, &ended);
    assert(game.recorded == 0x1fb && hud.message == "end" && MMSTATE.GameState == mmGameState::Menus);

    assert(!game.gameCalls);
    for (int id : {0x1f4,0x1f6,0x1f7,0x1f9,0x1fb,0x1fc,0x1fe,0x1ff,0x200,0x202,0x203,0x204,0x206,0x258}) {
        int prior = game.gameCalls;
        deliver(id, remote);
        assert(game.app == &event && game.gameCalls == prior+1);
    }
}
"""


if __name__ == "__main__":
    unittest.main()

