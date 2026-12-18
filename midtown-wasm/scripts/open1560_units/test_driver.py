"""Offline Open1560 player tests. No renderer, game, input device or audio backend."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import driver
else:
    import driver

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
AUDIT = TEST_ROOT / "driver"


class DriverGuards(unittest.TestCase):
    def test_reject_unexpected_sources(self):
        with self.assertRaises(ValueError):
            driver.generate("??0mmPlayer@@QAE@XZ PROC PUBLIC")
        for _, transform in driver.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned local Open1560")
class DriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.source = driver.generate(cls.asm)

    def test_layout_guards(self):
        for path, (expected, transform) in driver.PORTS.items():
            original = (CODE / path).read_bytes()
            self.assertEqual(hashlib.sha256(original).hexdigest(), expected)
            patched = transform(original.decode())
            self.assertIn("check_size", patched)
            with self.assertRaises(ValueError):
                transform(patched)

    def test_method_coverage(self):
        original = (CODE / "mmgame/player.cpp").read_text()
        for name in ("Init", "SetPreRaceCam", "SetSteering", "IsPOV", "SetWideFOV",
                     "ToggleCam", "ToggleExternalView", "ToggleWideFOV", "ToggleDash",
                     "Reset", "EnableRegen", "ResetDamage", "mmPlayer"):
            symbol = "??0mmPlayer@@" if name == "mmPlayer" else "?" + name + "@mmPlayer@@"
            self.assertIn(symbol, self.asm)
            method = "mmPlayer::" + name + "("
            self.assertEqual(self.source.count(method), 1)
            self.assertNotIn(method, original)

    def run_controls(self, checks, *flags):
        header = driver.PORTS["mmgame/player.h"][1]((CODE / "mmgame/player.h").read_text())
        fields = header[header.index("    b32 WideFov;"):header.index("\n};", header.index("    b32 WideFov;"))]
        body = self.source[self.source.index("f32 mmCarSim::PlayerRawSteering;"):]
        fixture = FIXTURE.replace("@FIELDS@", fields) + body + checks
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as temp:
            test = Path(temp) / "controls"
            subprocess.run(["c++", *flags, "-x", "c++", "-std=c++17", "-Wall", "-Wextra", "-pedantic",
                            "-Wno-deprecated-declarations", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-o", test, "-"], check=True,
                           input=fixture, text=True, cwd=temp)
            subprocess.run([test], check=True, cwd=temp)

    @unittest.skipUnless(shutil.which("c++"), "requires host compiler")
    def test_isolated_controls(self):
        self.run_controls(CHECKS)

    @unittest.skipUnless(shutil.which("c++"), "requires a 32-bit host compiler")
    def test_first_input_and_external_reset(self):
        self.run_controls(FIRST_INPUT, "-m32")


FIXTURE = r"""
#include <cassert>
#include <cmath>
#include <cstdio>
#include <memory>
#include <string>
using i32 = int; using i16 = short; using i8 = signed char; using u8 = unsigned char;
using f32 = float; using b32 = bool;
template<class T> using Owner = std::unique_ptr<T>;
struct PtrMaker {
    template<class T> Owner<T> operator->*(T* obj) const { return Owner<T>(obj); }
};
#define arnew PtrMaker{}->*new
#define as_owner
#define arts_sprintf(buf, ...) std::snprintf(buf, sizeof(buf), __VA_ARGS__)
constexpr int CAR_FLAG_HIGH_QUALITY = 0x8000, CAR_FLAG_LARGE = 0x100;
enum class mmInputType { Mouse, Keyboard, Joystick, Gamepad, Wheel2Axis };
enum class mmWeather { Sun, Rain };
struct {
    mmInputType InputType; mmWeather Weather;
    int CameraIndex, CurrentColor;
    bool DashView, ExternalView, XcamView, WideFov, EnableMirror, DisableDamage;
} MMSTATE;
struct Simulation {
    bool debug = false;
    bool IsDebug() { return debug; }
    float GetUpdateDelta() { return .125f; }
} simulation;
auto Sim() { return &simulation; }
struct Pipeline {
    int clears = 0, width = 1000;
    void ClearAll(int i) { assert(i == 0); ++clears; }
    int GetWidth() { return width; }
    int GetHeight() { return 800; }
} pipeline;
auto Pipe() { return &pipeline; }
struct { float FarClip = 1000; } agiRQ;
struct Callback {};
struct mmGame {};
struct Vector3 { float z = 1; } YAXIS;
struct Matrix34 {
    Vector3 m3;
    void Identity() {}
    void Rotate(const Vector3&, float angle) { assert(angle > 3); }
};
struct City {
    int flags = 0;
    int GetRoomFlags(int) { return flags; }
    struct {
        Matrix34 *CarCamera, *MirrorMatrix;
        bool EnableMirror;
        void SetMirrorPos(float, float, float, float, float) {}
    } RenderWeb;
} city;
auto CullCity() { return &city; }
struct asNode {
    int children = 0;
    void AddChild(asNode*) { ++children; }
    void Reset() {}
    void SetName(char*) {}
    void Load() {}
};
struct mmCarSim {
    static float PlayerRawSteering;
    float Steering = 0;
    bool EnableDamage = false;
    struct { Matrix34 World, Matrix; } ICS;
    void AddPlayerSpecifics() {}
    const char* GetNodeName() { return "car"; }
};
struct mmCar {
    mmCarSim Sim;
    struct {
        int CarFlags = 0, ChainId = 0, active = 0, dashOff = 0;
        void Activate() { ++active; }
        void DashDeactivated() { ++dashOff; }
    } Model;
    int cleared = 0, reset = 0;
    void Init(char*, int, int) {}
    void ClearDamage() { ++cleared; }
    void Reset() { ++reset; }
};
struct asCamera {
    float fov = 0, height = 0;
    void SetView(float value, float, float, float) { fov = value; }
    void SetViewport(float, float, float, float h, int) { height = h; }
};
struct mmViewCS;
struct CarCamCS : asNode {
    float CameraFOV = 90, CameraNear = 1, PolarDistance, PolarIncline;
    int field_140, field_12C, active = 0;
    mmViewCS* View;
    Vector3 Offset;
    std::string name;
    void MakeActive() { ++active; }
    void Init(mmCar*, const char* s = "") { name = s; }
};
using TrackCamCS = CarCamCS; using PovCamCS = CarCamCS; using PolarCamCS = CarCamCS;
using AICamCS = CarCamCS; using PointCamCS = CarCamCS; using PreCamCS = CarCamCS;
using PostCamCS = CarCamCS; using TransitionCS = CarCamCS;
struct mmViewCS : asNode {
    asCamera* Camera;
    CarCamCS transition;
    CarCamCS *TransitionCamera = &transition, *CurrentCamera = nullptr, *next = nullptr;
    float duration = 0;
    int WideFov = 0;
    void NewCam(CarCamCS* c, int mode, float time, Callback) {
        assert(mode == 3); next = c; duration = time;
    }
    void SetCurrentCam(CarCamCS* c) { CurrentCamera = c; }
    void DeactivateNode() {}
    static mmViewCS* Instance(asCamera* c) {
        static mmViewCS result;
        result.Camera = c;
        return &result;
    }
};
struct mmRainAudio {
    inline static int alive = 0;
    mmRainAudio() { ++alive; }
    ~mmRainAudio() { --alive; }
    int interior = -1;
    void SetInterior(int value) { interior = value; }
};
struct Bitmap { bool t = false; void SetTransparency(bool value) { t = value; } };
struct mmPlayer;
struct mmHUD {
    Bitmap* Bitmaps[11]{};
    struct {
        bool Active = false, InTransition = false;
        void Deactivate() { Active = false; }
        void ActivateUntilTransitionIsOver() { InTransition = true; }
    } DashView;
    struct {
        bool active = false;
        void WideFOV(int) {}
        void ActivateNode() { active = true; }
        void DeactivateNode() { active = false; }
    } ExternalView;
    void Init(char*, mmPlayer*) {}
    bool IsDashActive() { return DashView.Active; }
    void ActivateDash() { DashView.Active = true; }
    void DeactivateDash() { DashView.Active = false; }
    void ToggleDash() { DashView.Active = !DashView.Active; }
};
struct mmHudMap {
    bool WideFov;
    Matrix34 *target;
    void Init(asCamera*, Matrix34* m, mmHUD*, mmGame*, char*) { target = m; }
    void Reset() {}
};
struct mmPlayer : asNode {
    mmPlayer();
    void Init(char*, char*, mmGame*);
    void EnableRegen(int); void ResetDamage(); void SetSteering(float);
    void SetPreRaceCam(); int IsPOV(); void SetWideFOV(bool); void ToggleWideFOV();
    void ToggleCam(); void ToggleDash(); void ToggleExternalView(); void Reset();
@FIELDS@
};
"""


FIRST_INPUT = r"""
int main() {
    // Zeroed storage makes a missing steering exponent deterministic: pow(0, 0) == 1.
    static mmPlayer p;
    char car[] = "car", map[] = "map";
    MMSTATE.Weather = mmWeather::Sun;
    p.Init(car, map, nullptr);
    for (auto type : {mmInputType::Mouse, mmInputType::Keyboard, mmInputType::Joystick,
                      mmInputType::Gamepad, mmInputType::Wheel2Axis}) {
        MMSTATE.InputType = type;
        p.SetSteering(0);
        assert(p.Car.Sim.Steering == 0);
        p.SetSteering(-.5f);
        assert(p.Car.Sim.Steering < 0 && p.Car.Sim.Steering > -1);
        p.SetSteering(.5f);
        assert(p.Car.Sim.Steering > 0 && p.Car.Sim.Steering < 1);
    }
    p.ToggleExternalView();
    assert(p.CameraMode == 1 && MMSTATE.XcamView);
    p.Reset();
    assert(!p.CameraMode && !MMSTATE.XcamView && p.ViewCS->CurrentCamera == &p.NearCam);
    p.ToggleDash();
    assert(p.Hud.IsDashActive() && p.ViewCS->CurrentCamera == &p.DashCam);
    p.ToggleDash();
    p.ToggleExternalView();
    p.Reset();
    p.ToggleCam();
    assert(p.CamIndex == 1 && p.ViewCS->next == &p.PovCam);
}
"""


CHECKS = r"""
int main() {
    mmPlayer p;
    char car[] = "car", map[] = "map";
    MMSTATE.EnableMirror = MMSTATE.ExternalView = true;
    MMSTATE.Weather = mmWeather::Rain;
    p.Init(car, map, nullptr);
    assert(mmRainAudio::alive == 1);
    assert(p.children == 8 && p.NearCam.name == "car_near" && p.PovCam.name == "car");
    assert(p.Car.Sim.EnableDamage && p.HudMap.target == &p.Car.Sim.ICS.Matrix);
    assert(city.RenderWeb.EnableMirror && city.RenderWeb.CarCamera == &p.Car.Sim.ICS.World);
    assert(p.DashCam.Offset.z == 0.7352941f && p.Hud.ExternalView.active);
    assert(p.XCamStart == 3 && p.CarCams[5] == &p.AiCam && p.ViewCS->CurrentCamera == &p.NearCam);
    assert(p.Car.cleared == 1 && p.Car.reset == 1 && !p.IsPOV());
    p.Score = 50; p.DontResetDamage = p.InWater = p.ForceStop = 1;
    p.Reset();
    assert(p.Score == 50 && p.Car.cleared == 1 && !p.DontResetDamage && !p.InWater && !p.ForceStop);
    p.Reset();
    assert(!p.Score && p.Car.cleared == 2);
    p.SetPreRaceCam();
    assert(p.ViewCS->CurrentCamera == &p.PreCam && p.ViewCS->next == &p.NearCam);
    assert(p.InPreRaceCam && !p.WantPreRaceCam && p.ViewCS->duration == 3.5f);
    p.ToggleCam(); p.ToggleExternalView();
    assert(!p.CamIndex && !MMSTATE.XcamView);
    p.Reset();
    p.ToggleCam();
    assert(p.CamIndex == 1 && p.IsPOV() && p.ViewCS->next == &p.PovCam && p.RainAudio->interior);
    p.ToggleDash();
    assert(p.Hud.IsDashActive() && p.ViewCS->next == &p.DashCam);
    p.ToggleExternalView();
    assert(!p.Hud.IsDashActive() && MMSTATE.XcamView && p.ViewCS->next == &p.PolarCam1);
    p.ToggleExternalView();
    assert(p.Hud.IsDashActive() && !MMSTATE.XcamView && p.ViewCS->CurrentCamera == &p.DashCam);
    simulation.debug = true;
    for (int i : {3,4,5,3}) {
        p.ToggleExternalView();
        assert(p.XCamIndex == i && p.ViewCS->next == p.CarCams[i]);
    }
    simulation.debug = false;
    p.ToggleExternalView();
    Bitmap b;
    p.Hud.Bitmaps[10] = &b;
    p.ToggleWideFOV();
    assert(p.WideFov && p.HudMap.WideFov && MMSTATE.WideFov && !b.t && pipeline.clears == 1);
    assert(p.Camera.height == .66f && p.Camera.fov == 1.74f);
    p.ToggleWideFOV();
    assert(!p.WideFov && b.t && p.Camera.height == 1.f);
    p.Car.Model.CarFlags |= CAR_FLAG_LARGE;
    city.flags = 1;
    p.ToggleCam();
    assert(p.CamIndex == 1);
    city.flags = 0;
    p.ToggleCam(); p.ToggleCam();
    assert(!p.CamIndex);

    MMSTATE.InputType = mmInputType::Mouse;
    p.MouseSteerFilterLow2 = 2;
    p.SetSteering(-.5f);
    assert(p.Steering == -.5f && mmCarSim::PlayerRawSteering == -.5f && p.Car.Sim.Steering == -.25f);
    for (auto type : {mmInputType::Keyboard,mmInputType::Gamepad}) {
        MMSTATE.InputType = type;
        p.SetSteering(.25f);
        assert(p.Car.Sim.Steering == .25f);
    }
    MMSTATE.InputType = mmInputType::Joystick;
    p.field_4A58 = 2; p.field_4A5C = 2;
    p.SetSteering(.5f);
    assert(p.field_49C8 == .25f && p.Car.Sim.Steering == .125f && p.PeggedTimer == 0);
    p.SetSteering(-.9995f);
    assert(p.field_49C8 == -1 && p.PeggedTimer == 0 && p.Car.Sim.Steering == -2);
    p.SetSteering(0);
    p.SteerApp = 1; p.field_4A44 = 2; p.field_4A38 = 4;
    p.JoySteerAppApp = 8;
    p.SetSteering(1);
    assert(p.PeggedTimer == .125f && p.field_49C8 == .375f && p.Car.Sim.Steering == .140625f);
    p.SetSteering(-1);
    assert(p.PeggedTimer == .25f && p.field_49C8 == -.375f && p.Car.Sim.Steering == -.140625f);
    MMSTATE.InputType = mmInputType::Wheel2Axis;
    p.field_4A90 = 1; p.field_4A94 = .5f;
    p.SetSteering(.75f);
    assert(p.field_49C8 == 1 && p.Car.Sim.Steering == 1 && p.PeggedTimer == 0);
    p.field_4A60 = 1; p.field_4A70 = 4; p.field_4A7C = 2;
    p.SetSteering(-1);
    assert(p.Car.Sim.Steering == .5f);
    p.SetSteering(1);
    assert(p.Car.Sim.Steering == .75f);
    MMSTATE.Weather = mmWeather::Sun;
    p.Init(car, map, nullptr);
    assert(!p.RainAudio && !mmRainAudio::alive);
}
"""


if __name__ == "__main__":
    unittest.main()
