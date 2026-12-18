"""Offline owner-header compilation and isolated ambient traffic fixtures."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import ai_sound, ambient_vehicle, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import ai_sound, ambient_vehicle, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

sys.path.insert(0, str(Path(startup.__file__).resolve().parents[1]))
from open1560_math import state_layout

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class AmbientVehicleTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            ambient_vehicle.generate("")
        for _, transform in ambient_vehicle.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file(), "requires the pinned checkout")
    def test_owner_coverage(self):
        assembly = ASM.read_text()
        source = ambient_vehicle.generate(assembly)
        self.assertNotIn("@", source)
        declarations = re.findall(r"ARTS_IMPORT (?:static )?(?:[\w*]+ )?([~\w]+)\(",
                                  (CODE / "mmai/aiVehicleAmbient.h").read_text())
        names = re.compile(r"^(?:[\w*]+ )?aiVehicleAmbient::([~\w]+)\(", re.M)
        self.assertEqual(len(names.findall(source)), 28)
        self.assertCountEqual(names.findall(source + traffic.generate(assembly)), declarations)
        self.assertEqual(source.count("mmAmbientAudio::"), 3)
        self.assertEqual(source.count("void aiVehicleSpline::Init("), 1)
        self.assertNotIn("f32 aiVehicleAmbient::s_fAudioMaxDistance", source)
        self.assertNotIn("f32 aiVehicleAmbient::s_fAttenuationMult", source)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_32bit_owner_and_synthetic_dispatch(self):
        source = ambient_vehicle.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            patches = {**startup.PORTS, **ai_sound.PORTS, **ambient_vehicle.PORTS}
            patches["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            patches["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for name, (digest, transform) in patches.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                path = stage / name
                private = path.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(raw.decode()))
                private.replace(path)
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-msse2", "-mfpmath=sse"]
            headers = ["-Wno-invalid-offsetof", "-DARTS_STANDALONE",
                       "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cfloat", "-include",
                       "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(PORT),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + headers + ["-c", "-x", "c++", "-", "-o", "ambient.o"],
                           input=source, **opts)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "ambient.o"], cwd=tmp, text=True)
                self.assertNotIn(" T AudSound::", symbols)
                for name in ("PlayLoop", "PlayOnce", "IsPlaying", "SetVolume", "Update", "Stop"):
                    self.assertIn(f" U AudSound::{name}(", symbols)
                for name in ("aiVehicleSpline::Init", "mmAmbientAudio::Update",
                             "aiVehicleAmbient::Update", "aiVehicleAmbient::Reset"):
                    self.assertIn(f" T {name}(", symbols)
            subset = "\n".join(method(source, name) for name in (
                "u32*** ambientVariants(", "void aiVehicleAmbient::Reset(", "void aiVehicleAmbient::Update(",
                "void aiVehicleAmbient::SetAudioMaxDistance(", "void aiVehicleAmbient::CalculateDistToPlayer2(",
                "f32 aiVehicleAmbient::CalculateDoppler(", "f32 aiVehicleAmbient::CalculateFerrariPitch(",
                "void mmAmbientAudio::Update(", "void aiVehicleAmbient::UpdateHorn("))
            subprocess.run(compiler + ["-Werror", "-Wall", "-Wextra", "-x", "c++", "-", "-o", "checks"],
                           input=HEAD + subset + TESTS, **opts)
            subprocess.run(["./checks"], **opts)


HEAD = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
using i32 = int; using u32 = uint32_t; using f32 = float;
struct Mesh {u32* Colors; u32 AdjunctCount;};
struct aiVehicleInstance {
    Mesh* mesh[4] {};
    int ChainId = 0, LastDrawLod = 1;
    Mesh* GetMeshSet(int lod, int slot) { assert(slot == 0); return mesh[lod]; }
};
struct {
    void* data {};
    void* Access(const char* key) { assert(!strcmp(key,"sample")); return data; }
    void Insert(const char*, void* value) { assert(!data); data = value; }
} AmbientVehicleHash;

enum class mmTimeOfDay { Morning, Night };
struct { int NetworkStatus = 0, AudFlags = 0; mmTimeOfDay TimeOfDay = mmTimeOfDay::Morning; } MMSTATE;
struct { f32 SpeedRacerCheat = 2; i32 UpdateGroup = 0; } AIMAP;
struct Clock { f32 delta = .25f; f32 GetUpdateDelta() { return delta; } } timer;
Clock* Sim() { return &timer; }
struct V {
    f32 x=0,y=0,z=0;
    f32 Dist2(const V& o) const { return (x-o.x)*(x-o.x)+(y-o.y)*(y-o.y)+(z-o.z)*(z-o.z); }
} ColWhite;
struct Transform { V m2, m3; } matrix;
struct Cam { Transform pose; Transform* GetCameraMatrix() { return &pose; } } camera;
struct City {
    Cam* Camera = &camera;
    int reparent = 0;
    void ReparentObject(aiVehicleInstance*) { ++reparent; }
} city;
City* CullCity() { return &city; }
int cones=0, invalid=0;
void agiDeclareCone(V&, V&, V&, float angle, float dist, V&, int mode)
{
    assert(angle==.7f && dist==50 && mode==1); ++cones;
}
void Displayf(const char*) { ++invalid; }
std::string trace;
struct aiGoal {
    char id;
    int UpdateCount = 0;
    void Init() { trace += id; UpdateCount = 0; }
    void Reset() { trace += 'R'; }
    void Update() { trace += id; ++UpdateCount; }
} a{'A'}, b{'B'}, c{'C'}, d{'D'};
struct Lane {
    void AddVehicle(void*, int lane, float value) { assert(lane == 3 && value == 21); trace += 'L'; }
} lane;
struct aiVehicleSpline { void Reset() { trace += 'S'; } };
struct Ai {
    f32 Value104 = 1, ValueF8 = 5;
    void RemoveVehicle(void*, int id) { assert(id == 5); trace += 'M'; }
} ai;
Ai* AiAudMgr() { return &ai; }
struct AudManager { static int GetEchoOnMask() { return 1; } static int GetDSound3DMask() { return 2; } };
// Call counters only. No audio implementation or device is linked.
struct Calls {
    int volumeCalls = 0, starts = 0, stops = 0;
    float requested = -1;
    bool busy = false;
    void SetVolume(float value, int channel) { assert(channel==-1); ++volumeCalls; requested=value; }
    bool IsPlaying(int channel) { assert(channel == 0); return busy; }
    void PlayLoop(float a, float b) { assert(a==-1 && b==-1); ++starts; }
    void Stop() { ++stops; }
};
struct mmOpponentImpactAudio { static f32 GetSecondsElapsed() { return 32; } };
struct Simulation { float Speed=0; } simulation;
struct Driver { Simulation* CarSim = nullptr; } driver;
struct mmAmbientAudio {
    Calls* Sound;
    Driver* Player;
    f32 Volume=.05f,LowSpeedVolume=.85f,HighSpeedVolume=.82f;
    void Update();
};
struct aiVehicleAmbient : aiVehicleSpline {
    struct { int CurLane=3, TargetLane=-1; f32 RoadDist=21; Lane* CurLink=&lane; } RailSet;
    aiGoal *CollisionGoal=&a, *RandomDriveGoal=&b, *RegainRailGoal=&c, *AvoidPlayerGoal=&d;
    aiVehicleInstance* Inst {};
    Transform* Matrix = &matrix;
    int State=0,LastState=-1,UpdateGroup=0,SoundIndex=5,added=0;
    f32 TireRotation=0,CurSpeed=0,PreviousSpeed=0;
    f32 Volume=0, Pan=0,PanGain=0,Pitch=0,DistanceChange=0,Distance=0,LastDistance=0,DistToPlayer2=0;
    f32 s_fAudioMaxDistance=0, s_fAttenuationMult=0,s_fSecsSinceImpactReaction=0;
    f32 HornStart=-1,HornDelay=-1,HornStop=-1,HornResume=-1,HornDuration=-1;
    int HornState=1,voiceCalls=0;
    Calls* Horn=nullptr;
    void AddToAiAudMgr() { ++added; }
    void Reset(); void Update(); void SetAudioMaxDistance(float);
    void CalculateDistToPlayer2(); float CalculateDoppler(float); float CalculateFerrariPitch(float,int);
    void UpdateHorn(); void PlayVoice() { ++voiceCalls; }
};
"""

TESTS = r"""
int main()
{
    aiVehicleInstance instance;
    u32 colors[] = {0xff7e7e7e,0xff7f7f7f,0xff808080,0xff7e7e7f,0x557f7f7f};
    Mesh body {colors,5}, empty {nullptr,4};
    instance.mesh[0] = &body;
    instance.mesh[1] = &empty;
    auto*** table = ambientVariants(instance,"sample");
    assert(table == ambientVariants(instance,"sample"));
    assert(table[0][0][0] == 0xff926fbdu && table[9][0][2] == 0xff6a584bu);
    for (int i=0; i<10; ++i) {
        assert(!table[i][1] && !table[i][2] && !table[i][3]);
        assert(table[i][0][0] == table[i][0][1] && table[i][0][1] == table[i][0][2]);
        assert(table[i][0][3] == colors[3] && table[i][0][4] == colors[4]);
        delete[] table[i][0];
        delete[] table[i];
    }
    delete[] table;
    assert(colors[0] == 0xff7e7e7eu);
    aiVehicleAmbient car;
    car.Inst = &instance;
    car.Reset();
    assert(trace == "SABCDLM" && car.RailSet.TargetLane == 3);
    assert(car.State == 2 && car.LastState == 2 && car.LastDistance == -1);
    trace.clear();
    car.CurSpeed = 4;
    car.TireRotation = 5;
    car.Update();
    assert(trace == "RB" && car.UpdateGroup == 1 && car.Inst->LastDrawLod == 0);
    assert(std::abs(car.TireRotation-.7168145f) < .000001 && city.reparent == 1);
    car.Update();
    assert(trace == "RB" && car.UpdateGroup == 1 && city.reparent == 2);
    car.SoundIndex = -1;
    MMSTATE.TimeOfDay = mmTimeOfDay::Night;
    for (int state : {2,6,7,8,10,4}) {
        AIMAP.UpdateGroup = car.UpdateGroup;
        car.State = state;
        car.Update();
    }
    assert(trace == "RBBRARCRD" && cones == 6 && invalid == 1 && car.added == 6);
    car.SetAudioMaxDistance(40000);
    assert(car.s_fAudioMaxDistance == 40000 && car.s_fAttenuationMult == 1.0f/40000);
    matrix.m3 = {3,-4,2};
    car.CalculateDistToPlayer2();
    assert(car.Distance == 9 && car.DistToPlayer2 == 29 && car.DistanceChange == 0);
    matrix.m3 = {1,2,0};
    car.CalculateDistToPlayer2();
    assert(car.Distance == 3 && car.DistanceChange == 6 && car.CalculateDoppler(.5f) == 2.5f);
    MMSTATE.AudFlags = 2;
    matrix.m3 = {2,0,0};
    car.CalculateDistToPlayer2();
    assert(car.DistToPlayer2 == 4 && car.Distance == 3);
    assert(car.CalculateFerrariPitch(0,0)==.35f && car.CalculateFerrariPitch(35,0)==1.2f);
    assert(car.CalculateFerrariPitch(0,1)==.15f && car.CalculateFerrariPitch(70,1)==2);
    Calls horn;
    car.Horn = &horn;
    car.HornStart=1;
    car.UpdateHorn();
    assert(horn.stops==0 && car.HornState==10);
    car.UpdateHorn();
    assert(horn.stops==1);
    car.UpdateHorn();
    assert(car.voiceCalls==1 && car.HornState==4 && ai.ValueF8==6);
    car.HornDelay=.1f;
    MMSTATE.NetworkStatus=1;
    car.UpdateHorn();
    assert(horn.starts==0);
    MMSTATE.NetworkStatus=0;
    car.UpdateHorn();
    assert(horn.starts==1);
    Calls calls;
    mmAmbientAudio world {&calls,&driver};
    world.Update();
    assert(world.Volume==.1f && calls.requested==.1f && calls.starts==1);
    calls.busy=true;
    driver.CarSim=&simulation;
    simulation.Speed=35;
    world.Volume=.83f;
    world.Update();
    assert(world.Volume==.85f && calls.starts==1);
    simulation.Speed=36;
    world.Update();
    assert(world.Volume==.82f && calls.requested==.82f);
    MMSTATE.AudFlags=1;
    world.Update();
    assert(std::abs(world.Volume-.77f)<.000001 && calls.requested==0 && calls.starts==1);
}
"""

if __name__ == "__main__":
    unittest.main()
