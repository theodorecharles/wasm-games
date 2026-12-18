"""Offline checks for the pinned Open1560 manager translation, with synthetic data only."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .manager import generate, PORTS
else:
    from manager import generate, PORTS

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "manager"


class ManagerTests(unittest.TestCase):
    def test_wrong_source(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned Open1560"):
            generate("??0mmGameManager@@QAE@XZ PROC PUBLIC\n")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires the pinned source")
    def test_dispatch_and_layout(self):
        source = generate((CODE / "game.asm").read_text())
        self.assertEqual(re.findall(r"case mmGameMode::(\w+): launch\((\w+)\)", source), [
            ("Cruise", "GameSingle"), ("Checkpoint", "GameSingle"),
            ("Circuit", "SingleCircuit"), ("Blitz", "SingleBlitz"), ("Edit", "GameEdit"),
            ("Cruise", "MultiRace"), ("Checkpoint", "MultiRace"), ("CnR", "MultiCR"),
            ("Circuit", "MultiCircuit"), ("Blitz", "MultiBlitz")])
        self.assertNotIn("@", source)
        self.assertNotIn("mmSingleCircuit::mmSingleCircuit()", source)
        self.assertIn("mmSingleCircuit::mmSingleCircuit()", (CODE / "mmgame/singlecircuit.cpp").read_text())
        self.assertIn('"mmGame", sizeof(mmGame),\n    nullptr, MetaDelete<mmGame>', source)
        original = (CODE / "mmgame/gameman.cpp").read_text()
        self.assertIn("static constexpr usize MaxReplayFrames = 18000;", original)
        self.assertIn(original[original.index("struct mmReplayFrame"):original.index("check_size(mmReplayFrame")],
                      source)
        for path, (digest, transform) in PORTS.items():
            raw = (CODE / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            with self.assertRaises(ValueError):
                transform(transform(raw.decode()))

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires the pinned source and C++")
    def test_replay_and_steering(self):
        source = generate((CODE / "game.asm").read_text())
        replay_data = source[source.index("struct mmReplayFrame"):source.index("void randcall()")]
        controls = source[source.index("void mmGame::UpdateSteeringBrakes()"):source.index(
            "#ifdef ARTS_DEV_BUILD\nvoid mmGameManager::AddWidgets")]
        reset = (CODE / "mmgame/gameman.cpp").read_text()
        reset = reset[reset.index("void mmGameManager::Reset()"):reset.index("void mmGameManager::Update()")]
        self.compile_and_run(TYPES + replay_data + FIXTURE + reset + controls + TESTS)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires the pinned source and C++")
    def test_popup_and_recovery(self):
        source = generate((CODE / "game.asm").read_text())
        update = source[source.index("f32 HitWaterTimer ="):source.index("void mmGame::UpdateSteeringBrakes()")]
        self.compile_and_run(TYPES + UPDATE_FIXTURE + update + UPDATE_TESTS)

    def compile_and_run(self, source):
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            binary = Path(work) / "checks"
            subprocess.run(["c++", "-std=c++17", "-I" + str(CODE), "-x", "c++", "-", "-o", str(binary)],
                           cwd=work, env=dict(os.environ, TMPDIR=work), text=True, timeout=20, check=True,
                           input=source)
            subprocess.run([str(binary)], cwd=work, check=True, timeout=4)


TYPES = """
#include <cassert>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <vector>
#include <cmath>
#define ARTS_STANDALONE
#define ARTS_FORCEINLINE inline
#define aconst const
#include "core/pointer.h"
using f32 = float;
using usize = std::size_t;
using isize = std::ptrdiff_t;
using i8 = int8_t;
using u8 = uint8_t;
using u32 = uint32_t;
using i32 = int32_t;
"""

UPDATE_FIXTURE = r"""
#include <string>
#define LOC_TEXT(x) x
#define LOC_STRING(x) #x
#define LOC_STR(x) #x
template <usize N, typename... Args> const char* arts_formatf(const char* format, Args... args) {
    static char buffer[N];
    std::snprintf(buffer, N, format, args...);
    return buffer;
}
std::string calls;
struct asNode { void Update() { calls += 'N'; } };
struct eqEvent {};
struct { bool enabled=false; bool IsEnabled() { return enabled; } } popup;
struct { i32 InputType=0; } MMSTATE;
struct { i32 count=0; bool Pop(eqEvent*) { if (!count) return false; --count; calls+='E'; return true; } } queue;
struct {
    bool SwapThrottle=false;
    i32 count=0;
    bool PopEvent(i32*) { if (!count) return false; --count; calls+='K'; return true; }
} input;
auto GameInput() { return &input; }
struct { f32 delta; f32 GetUpdateDelta() { return delta; } } sim;
auto Sim() { return &sim; }
struct Audio { char id; void Update() { calls+=id; } } ambient{'A'}, commentary{'V'};
struct {
    struct { struct { struct { struct { struct { f32 x, y, z; } m3; } Matrix; } ICS; } Sim; } Car;
    struct {
        std::string message;
        f32 duration;
        void SetMessage(const char* text, f32 seconds, bool show) {
            assert(show);
            calls+='M';
            message=text;
            duration=seconds;
        }
    } Hud;
    void Reset() { calls+='P'; }
} player;
struct mmGame : asNode {
    decltype(popup)* Popup=&popup;
    decltype(queue)* EventQueue=&queue;
    decltype(player)* Player=&player;
    Audio* AmbientAudio=&ambient;
    Audio* VoiceCommentary=&commentary;
    void UpdateDebugInput() { calls+='D'; }
    void UpdateGameInput() { calls+='I'; }
    void UpdateSteeringBrakes() { calls+='S'; }
    void UpdateGame() { calls+='G'; }
    void Reset() { calls+='R'; player.Car.Sim.ICS.Matrix.m3={}; }
    void Update();
    void DropThruCityHandler();
    void HitWaterHandler();
};
"""

UPDATE_TESTS = r"""
int main() {
    mmGame game;
    auto step = [&](const char* expected) {
        calls.clear();
        game.Update();
        assert(calls == expected);
    };
    queue.count=2;
    input.count=3;
    step("DISGAVN");
    popup.enabled=true;
    step("EEKKKGAVN");
    MMSTATE.InputType=1;
    step("SGAVN");
    game.AmbientAudio=game.VoiceCommentary=nullptr;
    popup.enabled=false;
    player.Car.Sim.ICS.Matrix.m3={12.5f,-50.0f,-9.0f};
    step("DISGN");
    player.Car.Sim.ICS.Matrix.m3.y=-51.0f;
    HitWaterTimer=1.0f;
    sim.delta=2.0f;
    step("DISGRMN");
    assert(HitWaterTimer==1.0f && player.Hud.duration==15.0f);
    assert(player.Hud.message=="MM_IDS_51, (12.5,  2.0, -9.0)");
    input.SwapThrottle=true;
    step("DISGMN");
    assert(HitWaterTimer==3.0f && player.Hud.duration==3.0f && player.Hud.message=="MM_IDS_52");
    step("DISGN");
    assert(HitWaterTimer==5.0f && input.SwapThrottle);
    sim.delta=0.01f;
    step("DISGPN");
    assert(HitWaterTimer==0.0f && !input.SwapThrottle);
    step("DISGN");
}
"""

# Only the tested methods and real core/pointer.h participate in this host
# binary. The file fixture writes to the private temporary directory.
FIXTURE = """
mmReplayFrame ReplayData[MaxReplayFrames] {};
int failures = 0;
void Errorf(const char*, ...) { ++failures; }
struct Stream {
    FILE* file;
    ~Stream() { std::fclose(file); }
    isize Read(void* p, isize n) { return std::fread(p, 1, n, file); }
    isize Write(const void* p, isize n) { return std::fwrite(p, 1, n, file); }
};
Ptr<Stream> arts_fopen(const char* name, const char* mode) {
    if (FILE* file = std::fopen(name, mode))
        return Ptr<Stream>(new Stream{file});
    return nullptr;
}
struct mmGameManager {
    u32 Frame = 0, PendingFrames = 0;
    bool InReplay = false, NeedsReset = false;
    void Reset();
    void StartReplay();
    void LoadReplay(const char*);
    void SaveReplay(const char*);
    f32 GetSteering();
    f32 GetBrakes();
    f32 GetThrottle();
} manager;
struct mmTransmission {
    i32 CurrentGear = 2, NumGears = 6;
    bool GearChanged = false, IsAutomatic = false;
    f32 TimeInGear = 2.0f;
    bool IsReverse() const { return CurrentGear == 0; }
    bool IsNeutral() const { return CurrentGear == 1; }
    void Automatic(i32);
    void SetReverse();
    void SetDrive();
    i32 GetCurrentGear();
    i32 SetCurrentGear(i32);
};
struct { int AutoTransmission; } MMSTATE;
struct Input { bool AutoReverse = true, SwapThrottle = false; } input;
struct PlayerData {
    f32 steering = 0.0f;
    void SetSteering(f32 amount) { steering = amount; }
    struct {
        struct {
            f32 Brakes = 0.0f, Speed = 0.0f;
            struct { f32 Throttle; } Engine;
            mmTransmission Trans;
        } Sim;
    } Car;
} player;
struct mmGame {
    PlayerData* Player = &player;
    f32 AutoRevSpeed = 5.0f, AutoRevLevel = 0.8f;
    void UpdateSteeringBrakes();
};
mmGameManager* GameMgr() { return &manager; }
Input* GameInput() { return &input; }
"""

TESTS = r"""
int main() {
    manager.Frame = 2;
    ReplayData[0] = {0.03f, 0.25f, -127, 255, 0};
    ReplayData[1] = {0.04f, 0.29f, 127, 0, 255};
    manager.SaveReplay("test.rpl");
    assert(failures == 0);
    unsigned char bytes[41] {};
    auto stream = arts_fopen("test.rpl", "rb");
    assert(stream->Read(bytes, sizeof(bytes)) == 40);
    stream.reset();
    assert(!std::memcmp(bytes, "REPLAY10", 8) && bytes[8] == 12 && bytes[12] == 2);
    assert(bytes[24] == 129 && bytes[25] == 255 && bytes[26] == 0 && bytes[38] == 255);
    manager.Frame = 17;
    ReplayData[0].Steering = 33;
    auto reject = [&](int len) {
        auto out = arts_fopen("bad.rpl", "wb");
        assert(out->Write(bytes, len) == len);
        out.reset();
        int prior = failures;
        manager.LoadReplay("bad.rpl");
        assert(failures == prior + 1);
        assert(manager.Frame == 17 && !manager.InReplay && !manager.NeedsReset && ReplayData[0].Steering == 33);
    };
    for (int len : {0, 7, 9, 13, 16, 28, 39}) reject(len);
    bytes[0] ^= 1; reject(40); bytes[0] ^= 1;
    bytes[8] = 8; reject(40); bytes[8] = 12;
    for (u32 n : {0u, 18000u, 0xffffffffu}) { std::memcpy(bytes + 12, &n, 4); reject(40); }
    manager.LoadReplay("test.rpl");
    assert(manager.Frame == 2 && manager.PendingFrames == 2 && manager.InReplay && manager.NeedsReset);
    manager.Frame = 0;
    mmGame game;
    auto& sim = player.Car.Sim;
    sim.Trans.Automatic(1);
    game.UpdateSteeringBrakes();
    assert(player.steering == -1 && sim.Brakes == 1 && sim.Engine.Throttle == 0);
    assert(input.SwapThrottle && sim.Trans.IsReverse() && sim.Trans.GearChanged);
    assert(sim.Trans.TimeInGear == 0 && sim.Trans.GetCurrentGear() == -1);
    sim.Speed = 5.0f;
    game.UpdateSteeringBrakes();
    assert(input.SwapThrottle);
    sim.Speed = 0.0f;
    game.UpdateSteeringBrakes();
    assert(!input.SwapThrottle && sim.Trans.GetCurrentGear() == 1);
    manager.Frame = 1;
    game.UpdateSteeringBrakes();
    assert(player.steering == 1 && sim.Brakes == 0 && sim.Engine.Throttle == 1);
    sim.Trans.TimeInGear = 7;
    assert(sim.Trans.SetCurrentGear(8) == 5 && sim.Trans.TimeInGear == 7);
    sim.Trans.SetDrive();
    assert(sim.Trans.CurrentGear == 5);
    sim.Trans.Automatic(0);
    assert(!MMSTATE.AutoTransmission && sim.Trans.SetCurrentGear(8) == 8);
    manager.Frame = 0;
    game.UpdateSteeringBrakes();
    assert(!input.SwapThrottle);
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
