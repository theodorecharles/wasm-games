"""Low-memory 32-bit Open1560 checks using artificial effect inputs only."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import draw, effects, rotate, single, startup, views
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import draw, effects, rotate, single, startup, views
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "effects"


class EffectsTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            effects.generate("")
        for path, (_, transform) in effects.PORTS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_effects(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = effects.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            translation_units = ["effects.cpp"]
            ports = {**effects.PORTS, "mmanim/bridge.h": startup.PORTS["mmanim/bridge.h"],
                     "dyna7/gfx.h": draw.PORTS["dyna7/gfx.h"], "agi/dlptmpl.h": views.PORTS["agi/dlptmpl.h"]}
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
                if name.endswith(".cpp"):
                    translation_units.append(name)
            translation_units.extend(str(CODE / name) for name in effects.SOURCES)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "effects.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only"] + translation_units, **options)
            lut = source[source.index("namespace {\nstruct SparkImage"):source.index("void asSparkLut::Init")]
            line = (CODE / "mmeffects/linespark.cpp").read_text()
            # The full methods above compile against the owner's actual classes.
            # Exercise the same particle records and controls without constructing
            # a parent scene graph or supplying definitions for its virtual methods.
            ptx = (stage / "mmeffects/ptx.cpp").read_text()
            birth = (CODE / "mmeffects/birth.h").read_text()
            records = ptx[ptx.index("struct asSparkInfo\n"):ptx.index("asParticles::asParticles()")]
            controls = birth[birth.index("    Vector3 Position {};"):birth.index("check_size(asBirthRule")]
            controls = ("struct ParticleInputs { void InitSpark(asSparkInfo*, asSparkPos*);\n" + controls)
            test = "\n".join((
                '#include "mmeffects/linespark.h"\n#include "vector7/randmath.h"\n#include <cassert>',
                '#include "mmanim/Excel.h"\n#include <cstdio>\n#include <cstdlib>',
                source[source.index('#include "mmcity/anim.h"'):source.index('#include "mmanim/AnimMgr.h"')],
                math_source(assembly),
                rotate.generate(assembly),
                method(source, "void Matrix34::Rotate("),
                source[source.index("mmAnimExcel::mmAnimExcel("):source.index("i32 mmAnimExcel::Init(")],
                method(source, "void mmAnimExcel::AddFile("),
                method(source, "char* mmAnimExcel::GetName("),
                method(source, "bool parseSplinePoint("),
                '#include "mmcityinfo/state.h"',
                method(source, "void bridgeTuneName("),
                method(source, "bool parseBridgePart("),
                method(source, "f32 dofAngle("),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot3x3("),
                method(source, "void Vector3::Scale("),
                single._RANDOM,
                records, controls,
                method(ptx, "void asBirthRule::InitSpark(").replace("asBirthRule::", "ParticleInputs::"),
                lut,
                method(line, "void asLineSparks::Init("),
                method(line, "void asLineSparks::Update(f32 delta)"),
                method(source, "void asLineSparks::RadialBlast("),
                CHECKS,
            ))
            (stage / "checks.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "checks.cpp", str(CODE / "mmcity/anim.cpp"), "-o", "checks"], **options)
            subprocess.run([str(stage / "checks")], cwd=temp, check=True, timeout=5)


CHECKS = r"""
i32 gRandSeed = 1;
void (*LogRandomCalls)() {};
Vector3 XAXIS {1,0,0};
Vector3 YAXIS {0,1,0};

int main()
{
    assert(ProjectileY == 1 && !mmAnimInstState::FrameDelta && !mmAnimInstState::FrameFraction);
    mmAnimInstState::PreUpdate(1.f / 64);
    assert(!mmAnimInstState::FrameDelta && mmAnimInstState::FrameFraction == 30.f / 64);
    mmAnimInstState::PreUpdate(1.f / 8);
    assert(mmAnimInstState::FrameDelta == 4 && mmAnimInstState::FrameFraction == 14.f / 64);
    mmAnimInstState::PreUpdate(0);
    assert(!mmAnimInstState::FrameDelta && mmAnimInstState::FrameFraction == 14.f / 64);

    ParticleInputs rule {};
    rule.Mass = 4;
    rule.Life = 3;
    rule.Drag = 0.25f;
    rule.Velocity = {1,2,3};
    rule.VelocityVar = {1,1,1};
    rule.Position = {4,5,6};
    rule.TexFrameStart = 17;
    rule.TexFrameEnd = 22;
    rule.DAlpha = -12;
    rule.DRotation = 7;
    rule.Gravity = -10;
    rule.InitCallback = [](asSparkInfo* info, asSparkPos* pos) {
        assert(info->Mass == 0.25f && info->Gravity == -10 && pos->Color == 0xffffffffu);
        pos->Color = 0xff123456u;
    };
    asSparkInfo info {};
    asSparkPos pos {};
    rule.InitSpark(&info, &pos);
    assert(info.Velocity == Vector3(0.5f + 18467.0f/32768, 1.5f + 41.0f/32768, 2.5f + 6334.0f/32768));
    assert(info.Life == 3 && info.DAlpha == -12 && info.DRotation == 7 && info.Drag == 0.25f);
    assert(pos.Frame >= 17 && pos.Frame <= 22 && pos.Color == 0xff123456u);
    assert(pos.Position == Vector3(4,5,6) && pos.Radius == 1);
    const i32 firstSeed = gRandSeed;
    gRandSeed = 1;
    for (int calls = 0; calls < 15; ++calls) irand();
    assert(firstSeed == gRandSeed);
    gRandSeed = 1;
    rule.BirthFlags = ParticleInputs::kCycleFrames;
    rule.InitCallback = nullptr;
    rule.InitSpark(&info, &pos);
    assert(pos.Frame == 17 && pos.Color == 0xffffffffu);
    irand();
    assert(gRandSeed == firstSeed);
    gRandSeed = 1;

    char tune[32];
    bridgeTuneName(tune, mmGameMode::Checkpoint, 7, false);
    assert(!std::strcmp(tune, "race7"));
    bridgeTuneName(tune, mmGameMode::CnR, 3, true);
    assert(!std::strcmp(tune, "copsnrobbersm"));
    bridgeTuneName(tune, mmGameMode::Circuit, 12, true);
    assert(!std::strcmp(tune, "circuit12m"));
    bridgeTuneName(tune, mmGameMode::Blitz, 4, false);
    assert(!std::strcmp(tune, "blitz4"));
    bridgeTuneName(tune, mmGameMode::Cruise, 0, false);
    assert(!std::strcmp(tune, "roam"));
    char part[] = " test,0,1,-2,3,4,5,-6", broken[] = " test,0,1,2,3";
    Vector3 a, b;
    char* name;
    assert(parseBridgePart(part, name, a, b));
    assert(!std::strcmp(name, "test") && a == Vector3(1,-2,3) && b == Vector3(4,5,-6));
    assert(!parseBridgePart(broken, name, a, b));
    for (float direction : {-1.0f, 1.0f})
    {
        assert(std::abs(dofAngle(-1, 0, direction)) < 1e-6f);
        assert(std::abs(dofAngle(0.5f, 0, direction) - 0.5f * direction) < 1e-6f);
        assert(std::abs(dofAngle(1.5f, 0, direction) - direction) < 1e-6f);
    }

    mmAnimExcel list;
    char folder[] = "city\\test";
    char one[] = "first", two[] = "second";
    assert(!list.GetName(0));
    list.AddFile(one, folder);
    list.AddFile(two, folder);
    assert(!list.GetName(-1) && !list.GetName(2));
    assert(!std::strcmp(list.GetName(0), "city\\test\\first.csv"));
    assert(!std::strcmp(list.GetName(1), "city\\test\\second.csv"));
    char point[] = "1.25,-5.5,3.5\\r\\n", bad[] = "1,2";
    Vector3 v;
    assert(parseSplinePoint(point, v) && v == Vector3(1.25f, -5.5f, 3.5f));
    assert(!parseSplinePoint(bad, v));
    for (MathSpeed = 0; MathSpeed <= 2; ++MathSpeed)
    {
        for (auto axis : {XAXIS, YAXIS, ZAXIS, -XAXIS, -YAXIS, -ZAXIS, Vector3 {1,2,-3}, Vector3 {}})
        {
            Matrix34 m = IDENTITY;
            m.m0 = {2,3,5}; m.m1 = {-1,8,-2}; m.m2 = {1,2,1}; m.m3 = {17,2,12};
            Matrix34 expected = m;
            Matrix34 rotation {};
            rotation.RotateAbs(axis, -0.68f);
            expected.Dot3x3(m, rotation);
            m.Rotate(axis, -0.68f);
            for (auto diff : {m.m0 - expected.m0, m.m1 - expected.m1, m.m2 - expected.m2})
                assert((diff ^ diff) < 1.e-9f);
            assert(m.m3 == Vector3(17,2,12));
            const Matrix34 same = m;
            m.Rotate(m.m0, 0.0f);
            assert(m.m0 == same.m0 && m.m1 == same.m1 && m.m2 == same.m2);
        }
    }
    MathSpeed = 0;
    const char* reason {};
    SparkImage img {};
    u8 h[18] {};
    h[2] = 2; h[12] = 8; h[14] = 4; h[16] = 24;
    assert(sparkHeader(h, img, reason));
    assert(img.height == 4 && img.count == 32 && img.shift == 5 && img.stride == 3);
    u8 src[32 * 4] {1,2,3,4};
    u32 dest[32] {};
    assert(!sparkPixels(img, src, 95, dest));
    assert(dest[0] == 0);
    assert(sparkPixels(img, src, 96, dest));
    assert(dest[0] == 0xff030201 && dest[31] == 0xff000000);
    h[16] = 32;
    assert(sparkHeader(h, img, reason));
    assert(sparkPixels(img, src, 128, dest));
    assert(dest[0] == 0x04030201 && dest[31] == 0);
    h[12] = 0;
    assert(!sparkHeader(h, img, reason));
    h[12] = 7;
    assert(!sparkHeader(h, img, reason));
    h[12] = 128;
    assert(!sparkHeader(h, img, reason));
    h[12] = 0; h[13] = 1; h[14] = 1;
    assert(sparkHeader(h, img, reason) && img.shift == 0 && img.count == 256);
    h[16] = 16;
    assert(!sparkHeader(h, img, reason));

    asSparkLut lut {dest,5,4};
    asLineSparks sparks {};
    sparks.Init(2, &lut);
    Vector3 origin {1,2,3};
    sparks.RadialBlast(4, origin, YAXIS);
    assert(sparks.NumActive == 2);
    for (i32 i = 0; i < 2; ++i)
    {
        const Vector3& a = sparks.SparkStarts[i];
        assert(a.x >= 0.95f && a.x < 1.05f && a.y >= 2 && a.y < 2.1f && a.z >= 2.95f && a.z < 3.05f);
        assert(sparks.SparkRows[i] < 32 && sparks.SparkRows[i] % 8 == 0 && sparks.SparkColumns[i] >= 192);
        assert(std::isfinite(sparks.SparkVelocities[i].x) && sparks.SparkVelocities[i].y >= 0);
    }
    const i32 seed = gRandSeed;
    sparks.RadialBlast(1, origin, XAXIS);
    assert(seed == gRandSeed);
    sparks.Update(0.6f);
    assert(!sparks.NumActive);
    sparks.RadialBlast(1, origin, XAXIS);
    assert(sparks.NumActive == 1 && sparks.SparkVelocities[0].x >= 0);
}
"""


if __name__ == "__main__":
    unittest.main()
