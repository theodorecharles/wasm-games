"""Host-only checks for the original vehicle setup, friction and drawing."""

from hashlib import sha256
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import joints, rotate, suspension, vehicle, views
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import joints, rotate, suspension, vehicle, views
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "vehicle"


class VehicleTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            vehicle.generate("")
        for name, (_, transform) in vehicle.PORTS.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_vehicle(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = vehicle.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name, (digest, transform) in {**vehicle.PORTS, **suspension.PORTS, **joints.PORTS}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-D_alloca=alloca",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                        "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)"]
            (stage / "vehicle.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "vehicle.cpp", "mmcar/car.cpp"], **options)
            wheel = section((stage / "mmcar/wheel.h").read_text(), "    mmCarSim* CarSim;", "\n};")
            engine = section((stage / "mmcar/engine.h").read_text(), "    f32 MaxHorsePower;", "\n};")
            math = runpy.run_path(str(PORT.parents[2] / "scripts/open1560_math.py"))
            fixture = "\n".join((
                math["math_source"](assembly),
                rotate.generate(assembly),
                section((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot(", "struct Vector3Type"),
                method(views.generate(assembly), "f32 Vector3::InvMag() const"),
                PRELUDE, wheel.replace("mmIntersection Intersection;", "u8 intersection[0xB0];"), "};",
                "struct mmEngine { mmEngine(); void ComputeConstants(); void AfterLoad();",
                "f32 CalcTorque(f32); f32 CalcTorqueAtFullThrottle(); f32 CalcTorqueAtZeroThrottle();", engine, "};",
                section(source, "void mmWheel::ComputeConstants()", "// game.asm 155464"),
                section(source, "mmEngine::mmEngine()", "void mmEngine::Init("),
                method(source, "void mmEngine::AfterLoad("),
                method(source, "void mmEngine::ComputeConstants("),
                section(source, "f32 mmEngine::CalcTorqueAtFullThrottle()", "void mmEngine::Update()"),
                section(source, "f32 YDownForceMinHeight =", "void mmForce::Update()"),
                DRIVE, section(source, "struct AxleGrip", "\n}\n\nvoid mmCarSim::Update()"),
                section(source, "f32 scaledLevel(", "\n}\n\nvoid mmCarSim::Explode()"),
                method(source, "f32 springResponse("),
                method(source, "bool interiorView("),
                method(source, "i32 vehicleDetail("), method(source, "f32 wheelShakeMix("),
                method(source, "Matrix34 fenderFrame("), method(source, "Matrix34 extraWheelFrame("),
                section(source, "f32 asintable[4300]", "// game.asm 185000"),
                method(source, "Vector2 sphereUV("), method(source, "Vector3 sphereMix("),
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(fixture)
            subprocess.run(compiler + ["fixture.cpp", "-o", "fixture"], **options)
            subprocess.run([str(stage / "fixture")], cwd=temp, check=True, timeout=5)


PRELUDE = r"""
#include "vector7/vector3.h"
#include "vector7/vector2.h"
#include "mmcity/inst.h"
#include <algorithm>
int warnings {}, errors {};
void Warningf(const char*, ...) { ++warnings; }
void Errorf(const char*, ...) { ++errors; }
#include <cassert>
#include <cmath>
class agiPhysParameters;
class asInertialCS;
class mmBoundTemplate;
class mmCarSim;
class mmPolygon;
class mmTransmission;
struct mmWheel
{
    mmWheel();
    void ComputeConstants();
    void AfterLoad();
"""


DRIVE = r"""
struct mmCarSim
{
    struct { Vector3 Gravity {0, -10, 0}; f32 Mass = 1000; } ICS;
    mmWheel FrontLeft, FrontRight, BackLeft, BackRight;
    Vector3 Dimensions {2, 1.5f, 5};
    f32 RedistHeight = 1, RedistLongRatio = .5f, field_858 {}, field_85C {};
    f32 Steering {}, Brakes {}, HandBrake {}, field_1F2C {}, field_1F30 {};
    f32 Damage {}, Speed {};
    f32 field_840 = 0, field_844 = 1, field_848 = .05f, field_84C = .05f;
    f32 field_850 = 10, field_854 = 80;
    i32 SpinState {};
    f32 SpinSight {}, SpinStartTimer {}, SpinEndTimer {};
    f32 SpinStartTime = .25f, SpinEndTime = .35f, SpinFromMin = 0, SpinFromMax = .3f;
    f32 SpinToMin = .6f, SpinToMax = 1, DriftThreshold = .6f;
    f32 FrontDriftFricMultiplier = .98f, BackDriftFricMultiplier = .97f;
    f32 FrontSpinFricMultiplier = 1, BackSpinFricMultiplier = .2f;
    f32 BrakeFrontFricMultiplier = 1.1f, BrakeBackFricMultiplier = .9f;
};
"""


CHECKS = r"""
int main()
{
    assert(vehicleDetail(INST_LOD_HIGH, true) == INST_LOD_HIGH);
    assert(vehicleDetail(INST_LOD_MED, true) == INST_LOD_HIGH);
    assert(vehicleDetail(INST_LOD_LOW, false) == INST_LOD_LOW);
    assert(wheelShakeMix(0, .1f) == 0 && wheelShakeMix(-100, .1f) == 1);
    assert(std::abs(wheelShakeMix(ARTS_PI, 1) - .5f) < 1e-5f);

    Matrix34 identity;
    identity.Identity();
    Matrix34 body = identity;
    body.m3 = {3, 4, 5};
    Matrix34 hub = identity;
    hub.m3 = {-1, .5f, 2};
    const auto fender = fenderFrame(hub, body);
    assert(fender.m2 == Vector3(0, 0, 1) && fender.m3 == Vector3(2, 4.5f, 7));
    const auto extra = extraWheelFrame(hub, {1, 20, 4}, body);
    assert(extra.m3 == Vector3(4, 4.5f, 9));

    for (const int speed : {0, 1})
    {
        MathSpeed = speed;
        Matrix34 tilted = body;
        tilted.RotateTo({0, 1, 0}, {0, 0, 1}, ARTS_PI);
        assert(tilted.m3 == body.m3 && std::abs(tilted.m1.z - 1) < .001f);
        tilted.RotateToAbs({0, 1, 0}, {1, 0, 0}, ARTS_PI * .25f);
        assert(std::abs(tilted.m1.x - .70710678f) < .001f);
        tilted.RotateToAbs({0, 1, 0}, {0, 1, 0}, ARTS_PI);
        assert(tilted.m0 == identity.m0 && tilted.m1 == identity.m1 && tilted.m2 == identity.m2);
        tilted.RotateToAbs({0, 1, 0}, {0, -1, 0}, ARTS_PI);
        tilted.RotateToAbs({}, {0, 1, 0}, ARTS_PI);
        assert(errors == speed + 1 && warnings == speed + 1);

        const auto centered = sphereUV({0, 0, -1}, {0, 0, 1}, identity, identity);
        assert(centered == Vector2(.5f, .5f));
        const auto side = sphereUV({1, 0, 0}, {0, 0, 1}, identity, identity);
        assert(std::abs(side.x - .853553f) < .001f && side.y == .5f);
        const f32 weights[] {.25f, .25f, .5f};
        assert(sphereMix({1, 0, 0}, {0, 2, 0}, {0, 0, 3}, weights) == Vector3(.25f, .5f, 1.5f));
    }
    mmWheel wheel;
    assert(wheel.Spring == 40000 && wheel.Damping == 4000 && wheel.FricMultiplier == 1);
    assert(std::isfinite(wheel.UnkFriction2) && wheel.UnkFriction2 > wheel.OptimumSlipPercent);
    wheel.StaticFric = 1;
    wheel.SlidingFric = .75f;
    wheel.OptimumSlipPercent = .25f;
    wheel.AfterLoad();
    assert(wheel.UnkFriction1 == 16 && wheel.UnkFriction2 == .375f);
    wheel.FricMultiplier = 2;
    wheel.ComputeConstants();
    assert(wheel.UnkFriction1 == 32 && wheel.UnkFriction2 == .375f);
    wheel.SlidingFric = 1;
    wheel.ComputeConstants();
    assert(wheel.UnkFriction1 == 32 && wheel.UnkFriction2 == .25f);
    wheel.SlidingFric = 0;
    wheel.ComputeConstants();
    assert(wheel.UnkFriction2 == .5f);
    wheel.SlidingFric = .875f;
    wheel.ComputeConstants();
    assert(std::abs(wheel.UnkFriction2 - .25f * (1 + std::sqrt(.125f))) < 1e-6f);

    mmEngine engine;
    engine.MaxHorsePower = 250;
    engine.OptRPM = 4800;
    engine.MaxRPM = 6000;
    engine.AfterLoad();
    assert(engine.HPScale == 1 && engine.Horsepower == 370);
    assert(std::abs(engine.PullUpModifier - engine.BreakDownModifier - 1) < 1e-6);
    assert(std::abs(engine.OptRotationSpeed - 160.0 * ARTS_PI) < 1e-4);
    assert(std::abs(engine.MaxRotationSpeed - 200.0 * ARTS_PI) < 1e-4);
    assert(std::abs(engine.TorqueDropoff * std::pow(40.0 * ARTS_PI, 2) - 1) < 1e-5);
    assert(std::abs(engine.MaxTorque * std::pow(engine.OptRotationSpeed, 3) - 250 * 746) < 0.1);
    engine.RotationSpeed = 160;
    assert(engine.CalcTorque(0) == 0);
    engine.RotationSpeed = engine.OptRotationSpeed;
    const auto peak = engine.CalcTorque(1);
    assert(std::abs(peak * engine.OptRotationSpeed - 250.f * 746) < .2f);
    assert(std::abs(engine.CalcTorque(0) + peak * .5f) < .001f);
    assert(std::abs(engine.CalcTorque(.5f) - peak * .25f) < .001f);
    engine.RotationSpeed = (engine.MaxRotationSpeed + engine.OptRotationSpeed) * .5f;
    const auto falling = engine.CalcTorque(1);
    assert(falling > 0 && falling < peak);
    engine.RotationSpeed = engine.MaxRotationSpeed;
    assert(engine.CalcTorque(1) == 0);
    engine.RotationSpeed += 10;
    assert(engine.CalcTorque(1) == 0);

    const Vector3 up {0, 1, 0};
    assert(vehicleForce(0, {}, up, 2, 1) == Vector3());
    assert(vehicleForce(5, {3, 0, -4}, up, 2, 1).Dist2({-30, -25, 40}) < 1e-9f);
    assert(vehicleForce(5, {-3, 0, 4}, {1, 0, 0}, 2, 1).Dist2({5, 0, -40}) < 1e-9f);
    assert(heightDownforce(30) == 60 && heightDownforce(40) == 75);
    assert(heightDownforce(50) == 90 && heightDownforce(60) == 105);

    assert(smokeTexture(scaledLevel(200, 300, 700)) == -1);
    assert(smokeTexture(scaledLevel(400, 300, 700)) == 1);
    assert(smokeTexture(scaledLevel(401, 300, 700)) == 0);
    assert(smokeTexture(scaledLevel(501, 300, 700)) == 3);
    assert(smokeTexture(scaledLevel(800, 300, 700)) == 2);
    assert(scaledLevel(2000, 2000, 2000) == 0);
    assert(scaledLevel(2001, 2000, 2000) == 1);
    f32 fraction {};
    assert(advanceParticles(fraction, .75) == 0 && fraction == .75f);
    assert(advanceParticles(fraction, 1.5) == 2 && fraction == .25f);
    mmCarSim car;
    car.Damage = 1;
    car.FrontLeft.RotationSpeed = 0;
    updateWobble(car, .02f);
    assert(std::abs(car.FrontLeft.Wobble - .05f) < 1e-6 && std::abs(car.FrontRight.Wobble - .35f) < 1e-6);
    car.FrontLeft.RotationSpeed = -100;
    updateWobble(car, .02f);
    assert(car.BackLeft.Wobble == 0 && car.BackRight.Wobble == 0);
    car.FrontLeft.LatSlipPercent = car.FrontLeft.LongSlipPercent = 0;
    assert(springResponse(car) == 0);
    car.Speed = 45;
    assert(springResponse(car) == .5f);
    car.Speed = 90;
    assert(springResponse(car) == 1);
    car.FrontLeft.LatSlipPercent = -.05f;
    assert(springResponse(car) == 0);
    for (auto* w : {&car.FrontLeft, &car.FrontRight, &car.BackLeft, &car.BackRight})
        w->TireGripLat = w->TireGripLong = 0;
    redistributeLoad(car);
    assert(car.FrontLeft.OtherNormalLoad == 2500 && car.BackRight.OtherNormalLoad == 2500);
    car.FrontRight.TireGripLong = 5000;
    car.BackLeft.TireGripLat = -5000;
    redistributeLoad(car);
    assert(std::abs(car.FrontLeft.OtherNormalLoad - 1000) < .001f);
    assert(std::abs(car.FrontRight.OtherNormalLoad - 3000) < .001f);
    assert(std::abs(car.BackLeft.OtherNormalLoad - 1500) < .001f);
    assert(std::abs(car.BackRight.OtherNormalLoad - 4500) < .001f);
    car.FrontRight.TireGripLong = 80000;
    car.BackLeft.TireGripLat = -80000;
    redistributeLoad(car);
    assert(car.FrontLeft.OtherNormalLoad == 0 && car.BackRight.OtherNormalLoad == 10000);
    car.Steering = .1f;
    auto grip = updateGrip(car, .05f);
    assert(grip.front == 1 && grip.rear == 1 && car.SpinSight == -1 && car.SpinState == 0);
    car.Steering = -.8f;
    grip = updateGrip(car, .05f);
    assert(grip.front == 1 && std::abs(grip.rear - .2f) < 1e-6f && car.SpinState == 2);
    car.Steering = .5f;
    for (int i = 0; i < 10; ++i)
        grip = updateGrip(car, .05f);
    assert(grip.front == 1 && grip.rear == 1 && car.SpinState == 0);
    car.Steering = .8f;
    car.Brakes = car.HandBrake = 1;
    grip = updateGrip(car, .05f);
    assert(std::abs(grip.front - .98f * 1.1f) < 1e-6f && std::abs(grip.rear - .97f * .81f) < 1e-6f);
    assert(!interiorView(false, 1, true, false, false));
    assert(interiorView(true, 1, false, false, false));
    assert(interiorView(true, 0, true, false, false));
    assert(!interiorView(true, 1, true, true, false));
    assert(!interiorView(true, 1, true, false, true));
}
"""


if __name__ == "__main__":
    unittest.main()
