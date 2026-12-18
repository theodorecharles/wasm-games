"""Offline schema, 32-bit syntax and isolated state checks for the supplied cameras."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import vehicle_camera as unit, physics, driver, input as controls
    from . import effects, rotate, vehicle, views
    from .test_cells import math_source, method
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import vehicle_camera as unit, physics, driver, input as controls
    import effects, rotate, vehicle, views
    from test_cells import math_source, method
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "vehicle_camera"


class GuardTests(unittest.TestCase):
    def test_reject_unexpected_sources(self):
        with self.assertRaises(ValueError):
            unit.generate("unexpected")
        for path, (_, patch) in unit.PORTS.items():
            with self.subTest(path=path), self.assertRaises(ValueError):
                patch("unexpected")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires original Open1560 checkout")
class VehicleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (CODE / "game.asm").read_text()
        cls.source = unit.generate(cls.assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)

    def test_camera_schema(self):
        self.assertEqual(self.source.count("META_FIELD("), 75)
        for record in unit._SCHEMA:
            self.assertIn(f"?new_{record}@@YAPAXH@Z", self.assembly)
            self.assertIn(f"MetaClass* {record}::GetClass()", self.source)
        self.assertIn('META_FIELD("JoyApp", SteerApp)', self.source)
        self.assertIn('META_FIELD("m_TrackBreak", VerticalBreak)', self.source)
        for path in unit.SOURCES:
            self.assertTrue((CODE / path).is_file())

    @unittest.skipUnless(shutil.which("c++"), "requires C++ compiler")
    def test_isolated_transitions_and_profiles(self):
        def section(first, after):
            start = self.source.index(first)
            return self.source[start:self.source.index(after, start)]

        player = (CODE / "mmgame/player.h").read_text()
        begin = player.index("    i32 SpeedSensitive;")
        fields = player[begin:player.index("\n};", begin)]
        path = "mmcamcs/spline.h"
        spline = unit.PORTS[path][1]((CODE / path).read_text())
        spline_fields = spline[spline.index("    i32 Count;"):spline.index("\n};")]
        source = "\n".join((
            FIXTURE.replace("@FIELDS@", fields).replace("@SPLINE_FIELDS@", spline_fields),
            section("Spline::Spline()", "i32 RestoreCityCam;"),
            section("i32 AppCamCS::DApproach(", "void AppCamCS::UpdateMaxDist()"),
            section("namespace {\nf32 cameraFraction(", "void TrackCamCS::UpdateTrack()"),
            section("i32 mmViewCS::NewCam(", "void mmViewCS::SetCamera("),
            section("void TransitionCS::NewTransition(", "PovCamCS::PovCamCS()"),
            section("constexpr f32 cameraPi", "\n}\n\nvoid TransitionCS::Update()"),
            section("void updateSteeringProfile(", "\n}\n\nvoid mmPlayer::UpdateHOG()"),
            CHECKS,
        ))
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-pedantic", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", "motion"],
                           input=source, text=True, check=True, cwd=temp, timeout=15, env=dict(os.environ, TMPDIR=temp))
            subprocess.run([str(Path(temp) / "motion")], cwd=temp, check=True, timeout=3)

    @unittest.skipUnless(shutil.which("c++"), "requires C++ compiler")
    def test_original_declarations(self):
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            for module in (physics, driver, unit):
                for name, (expected, patch) in module.PORTS.items():
                    if not name.endswith(".h"):
                        continue
                    original = (CODE / name).read_bytes()
                    self.assertEqual(sha256(original).hexdigest(), expected)
                    target = stage / name
                    target.parent.mkdir(exist_ok=True)
                    target.write_text(patch(original.decode()))
            # Respect local relative includes when mixing original and patched camera headers.
            for original in (CODE / "mmcamcs").glob("*.h"):
                target = stage / "mmcamcs" / original.name
                if not target.exists():
                    target.symlink_to(original)
            (stage / "eventq7").mkdir()
            for name in ("eventq.h", "keys.h"):
                (stage / "eventq7" / name).symlink_to(CODE / "eventq7" / name)
            path = "eventq7/event.h"
            (stage / path).write_text(controls.PORTS[path][1]((CODE / path).read_text()))
            callback = (CODE / "data7/callback.h").read_bytes()
            self.assertEqual(sha256(callback).hexdigest(),
                             "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f")
            (stage / "data7").mkdir()
            (stage / "data7/callback.h").write_text(callback.decode().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            manager = (CODE / "mmaudio/manager.h").read_bytes()
            self.assertEqual(sha256(manager).hexdigest(),
                             "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc")
            (stage / "mmaudio").mkdir()
            (stage / "mmaudio/manager.h").write_text(manager.decode().replace(
                "#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h")]
            for path in (temp, CODE, CODE / "data7", CODE / "eventq7", CODE / "mmgame", CODE / "mmphysics",
                         ENGINE_ROOT / "vendor/hedley", ENGINE_ROOT / "vendor/mem"):
                compiler.append("-I" + str(path))
            subprocess.run(compiler + ["-fsyntax-only", "-x", "c++", "-"], input=self.source, text=True,
                           check=True, timeout=20, cwd=temp, env=dict(os.environ, TMPDIR=temp))
            other = vehicle.generate(self.assembly)
            table = other[other.index("f32 asintable[4300]"):other.index("void Matrix34::RotateToAbs(")]
            source = self.source
            math = "\n".join((
                math_source(self.assembly), rotate.generate(self.assembly),
                '#include "vector7/vector4.h"\n#include <cassert>\n#include <limits>',
                method(effects.generate(self.assembly), "void Matrix34::Rotate("),
                method(views.generate(self.assembly), "f32 Vector3::InvMag()"),
                method(source, "void Matrix34::LookAt("),
                source[source.index("void Matrix34::RotateFull("):source.index("namespace {\nconstexpr f32 cameraPi")],
                "constexpr f32 cameraPi = 3.1415927f;",
                table,
                source[source.index("f32 TRIGMATH_ATANTABLE[401]"):source.index("void BaseCamCS::DeclareFields()")],
                ANGLES,
            ))
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "angles"], input=math, text=True,
                           check=True, timeout=20, cwd=temp, env=dict(os.environ, TMPDIR=temp))
            subprocess.run([str(stage / "angles")], cwd=temp, check=True, timeout=3)


ANGLES = r"""
Vector3 XAXIS {1,0,0}, YAXIS {0,1,0}, ORIGIN {};
int warnings = 0;
void Warningf(const char*, ...) { ++warnings; }
int main() {
    for (int speed = 0; speed <= 2; ++speed) {
        MathSpeed = speed;
        const float tolerance = speed == 0 ? 0.000001f : speed == 1 ? 0.001f : .065f;
        for (const char* order : {"xyz", "xzy", "yxz", "yzx", "zxy", "zyx"}) {
            Matrix34 m;
            m.m3 = {3, -4, 1};
            Vector3 angles {.25f, -.4f, .7f};
            m.FromEulers(angles, order);
            const auto actual = m.GetEulers(order);
            assert(std::fabs(actual.x - angles.x) < tolerance);
            assert(std::fabs(actual.y - angles.y) < tolerance);
            assert(std::fabs(actual.z - angles.z) < tolerance);
            assert(m.m3 == Vector3(3, -4, 1));
        }
        Matrix34 m;
        m.PolarView(6, 0, 0, 0);
        assert(m.m3 == Vector3(0, 0, 6));
        m.LookAt(m.m3, ORIGIN);
        assert(std::fabs(m.m2.z - 1.f) < tolerance && std::fabs(m.m0.x - 1.f) < tolerance);
    }
    assert(ATan2f(0,0) == 0 && ASinf(-1.1f) < -1.57f && ASinf(1.1f) > 1.57f);
    assert(std::fabs(atan2f_fast(2.f, -3.f) - std::atan2(2.f, -3.f)) < .001f);
    assert(atanf_fast(1.e10f) == cameraPi * .5f);
    Matrix34 invalid;
    assert(invalid.GetEulers("yyx") == Vector3{});
    invalid.FromEulers({}, "yzz");
    assert(warnings == 2);
}
"""

FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
using i16 = short;
using i32 = int;
using f32 = float;
struct Clock {
    f32 elapsed = 2.f;
    f32 GetElapsed() const { return elapsed; }
    f32 GetUpdateDelta() const { return .125f; }
};
static Clock clockFixture;
static Clock* Sim() { return &clockFixture; }
static int errors = 0;
static void Errorf(const char*) { ++errors; }
struct asNode {
    int updates = 0;
    void Update() { ++updates; }
};
struct Spline : asNode {
    Spline();
    void SetValue(f32*);
    void SetGoal(f32*, f32);
    void CalcCoeff();
    void Solve(f32);
    void Update();
    void FixTimeStop();
    i32 InRange();
@SPLINE_FIELDS@
};
struct AppCamCS {
    i32 AppAppOn {};
    f32 AppApp {};
    i32 DApproach(f32&, f32, f32, f32, f32&, f32);
};
struct Callback { int value; };
struct CarCamCS {
    int Active = 0, madeActive = 0, resets = 0, updates = 0;
    float BlendGoal = 1;
    void MakeActive() { ++madeActive; }
    void Reset() { ++resets; }
    void Update() { ++updates; }
};
struct mmViewCS {
    CarCamCS *CurrentCamera, *TransitionCamera, *TargetCamera;
    i16 TransitionMode;
    Callback TransitionCallback;
    float TransitionDuration;
    int TransitionLocked;
    void SetCurrentCam(CarCamCS* cam) { CurrentCamera = cam; cam->MakeActive(); }
    int NewCam(CarCamCS*, int, float, Callback);
};
struct TransitionCS : CarCamCS {
    mmViewCS* View;
    CarCamCS *From, *To, *Queued;
    float Progress, Remaining, Goal;
    void NewTransition(CarCamCS*, CarCamCS*);
    void NextTransition(CarCamCS*);
    void StartTransition();
    void StartNextTransition();
    void ReverseTransition();
};
enum class mmInputType { Mouse, Keyboard, Joystick, Gamepad, Wheel2Axis };
struct mmInput {
    float UserSteeringSensitivity = 2;
    float MouseSensitivity, DiscreteSteeringDeltaIn, DiscreteSteeringDeltaOut, SteeringExponent;
};
struct mmPlayer {
@FIELDS@
};
"""

CHECKS = r"""
int main() {
    Spline track;
    f32 keys[11][2] {};
    track.Count = 2;
    track.Before = keys[0]; track.Initial = keys[1]; track.Final = keys[2]; track.After = keys[3];
    track.Coeff0 = keys[4]; track.Coeff1 = keys[5]; track.Coeff2 = keys[6]; track.Coeff3 = keys[7];
    track.Current = keys[8]; track.Previous = keys[9]; track.Older = keys[10];
    track.DefaultDuration = 2;
    track.FixTimeStop();
    assert(track.Time == 1.875f && track.PreviousTime == 1.75f);
    f32 start[] {2, -8}, goal[] {10, 8};
    track.SetValue(start);
    track.Update();
    track.SetGoal(goal, 0);
    assert(track.Start == 2 && track.Stop == 4 && track.AfterTime == 4.125f && !track.InRange());
    clockFixture.elapsed = 2.5f;
    assert(track.InRange());
    track.CubicWeight = 1;
    track.Solve(0);
    assert(track.Current[0] == 3.25f && track.Current[1] == -5.5f);
    track.CubicWeight = 0;
    track.Solve(2.5f);
    assert(track.Current[0] == 4.f && track.Current[1] == -4.f);
    track.CubicWeight = .5f;
    track.Solve(2.5f);
    assert(track.Current[0] == 3.625f && track.Current[1] == -4.75f);
    clockFixture.elapsed = 4;
    assert(track.InRange() && !track.InRange()); // One final update on leaving the interval.
    track.Solve(0);
    assert(track.Current[0] == 10 && track.Current[1] == 8);
    track.Update();
    assert(track.updates == 2 && track.PreviousTime == 3.875f);
    track.SetGoal(goal, 1);
    track.CubicWeight = 1;
    track.Solve(4.5f);
    assert(track.Coeff1[0] == 64 && track.Coeff1[1] == 128);
    assert(track.Current[0] == 18 && track.Current[1] == 24);
    track.DefaultDuration = 0;
    track.SetGoal(start, 0);
    assert(errors == 1 && track.Current[0] == 2 && track.Previous[1] == -8 && track.Older[0] == 2);

    AppCamCS approach;
    f32 position = 1, rate = 0;
    assert(!approach.DApproach(position, 3, 4, 0, rate, .5f) && position == 1.5f);
    assert(!approach.DApproach(position, -7, 0, 2, rate, .5f) && position == .5f);
    approach.AppAppOn = 1;
    approach.AppApp = .5f;
    rate = -5;
    assert(!approach.DApproach(position, 2.5f, 0, 0, rate, 1) && position == .5f && rate == 0);
    assert(!approach.DApproach(position, 2.5f, 0, 0, rate, 1) && position == 1.5f && rate == 1);
    assert(approach.DApproach(position, 2.5f, 0, 0, rate, 1) && position == 2.5f);

    mmViewCS view {};
    CarCamCS a, b, c;
    TransitionCS t {};
    t.View = &view;
    view.CurrentCamera = &a;
    view.TransitionCamera = &t;
    view.TransitionLocked = 1;
    assert(!view.NewCam(&b, 3, 2.f, {7}));
    assert(view.CurrentCamera == &a && !view.TargetCamera && view.TransitionCallback.value == 7);
    view.TransitionLocked = 0;
    assert(view.NewCam(&b, 3, 2.f, {8}));
    assert(t.From == &a && t.To == &b && t.Remaining == 2.f && t.Goal == 1.f);
    assert(b.resets == 1 && b.updates == 1 && b.madeActive == 1 && view.CurrentCamera == &t);
    c.Active = 1;
    assert(view.NewCam(&c, 1, 1.f, {9}));
    assert(t.Queued == &c && !c.madeActive && view.TargetCamera == &c);
    t.StartNextTransition();
    assert(t.From == &b && t.To == &c && !t.Queued && c.updates == 1);
    t.Progress = .25f;
    assert(view.NewCam(&b, 2, 2.f, {10}));
    assert(t.From == &c && t.To == &b && t.Progress == .75f && t.Remaining == .5f);
    t.StartNextTransition();
    assert(view.CurrentCamera == &b && t.From == &b && !t.To);
    assert(easeCamera(.25f, 1) < easeCamera(.25f, 3));
    assert(easeCamera(.25f, 2) > easeCamera(.25f, 3));
    assert(std::abs(easeCamera(.5f, 3) - .5f) < .0001f);
    assert(easeCamera(1.2f, 0) == 1.2f);
    assert(wrapCameraAngle(3.f, -3.f) > 3.f && wrapCameraAngle(-3.f, 3.f) < -3.f);
    mmInput input {};
    mmPlayer p {};
    p.SpeedSensitive = 2;
    p.SpeedBaseLow = 5; p.SpeedBaseHi = 25;
    p.MouseSensitivityLow = p.JoySensitivityLow = p.WheelSensitivityLow = 1;
    p.MouseSensitivityHi = p.JoySensitivityHi = p.WheelSensitivityHi = 5;
    p.DiscreteSteeringFilterLo = 2;
    p.DiscreteSteeringFilterHi = 4;
    p.JoySteerApproachOutLo = 3; p.JoySteerApproachOutHi = 7;
    p.WheelSteerApproachInLo = 1; p.WheelSteerApproachInHi = 9;
    updateSteeringProfile(p, input, 0, 1);
    assert(input.MouseSensitivity == 4 && p.field_4A5C == 0);
    updateSteeringProfile(p, input, 2, 10);
    assert(p.field_4A5C == 6 && p.field_4A44 == 5);
    updateSteeringProfile(p, input, 4, 80);
    assert(p.field_4A94 == 12 && p.field_4A70 == 11);
    updateSteeringProfile(p, input, 1, 10);
    assert(input.SteeringExponent == 3);
    updateSteeringProfile(p, input, 3, 20);
    assert(input.SteeringExponent == 4);
    p.SpeedSensitive = 0;
    updateSteeringProfile(p, input, 4, 30);
    assert(p.JoySensitivityLow == 2 && p.field_4A5C == 2 && p.field_4A94 == 2);
    p.SpeedSensitive = 1;
    updateSteeringProfile(p, input, 0, 1);
    assert(p.field_4A5C == 10 && p.field_4A94 == 10 && input.MouseSensitivity == 10);
}
"""

if __name__ == "__main__":
    unittest.main()
