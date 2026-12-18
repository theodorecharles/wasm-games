"""Low-memory 32-bit Open1560 checks using artificial light and form inputs only."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import effects, lamp, rotate, vehicle_camera, views
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import effects, lamp, rotate, vehicle_camera, views
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "lamp"


class LampTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            lamp.generate("")
        for path, (_, transform) in lamp.PORTS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_lamp(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = lamp.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = {**lamp.PORTS, "agi/dlp.h": views.PORTS["agi/dlp.h"],
                     "arts7/camera.h": ("2546241d5f2ab1784aa0530a402f2a0849acbc3b395a263c979db00cc1340dd5",
                         lambda src: src.replace("    Vector3 bg_color_ {};", "    friend class asForm;\n    Vector3 bg_color_ {};"))}
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "lamp.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "lamp.cpp"], **options)
            test = "\n".join((
                '#include "agi/light.h"\n#include "vector7/matrix34.h"\n#include "vector7/vector2.h"',
                '#include <cassert>\n#include <cmath>',
                method((CODE / "vector7/vector4.cpp").read_text(), "Vector3::operator Vector4() const"),
                method(source, "void lampColor("),
                method(source, "void lampTransform("),
                method(source, "i32 formVisibility("),
                math_source(assembly),
                rotate.generate(assembly),
                method(effects.generate(assembly), "void Vector3::Scale("),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                method(vehicle_camera.generate(assembly), "void Matrix34::RotateFull("),
                source[source.index("namespace {\nconstexpr f32 viewPi"):source.index("asViewCS::asViewCS()")],
                CHECKS,
            ))
            (stage / "test.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "test.cpp", "-o", "fixture"], **options)
            subprocess.run(["./fixture"], **options)


CHECKS = r"""
Vector3 XAXIS {1,0,0}, YAXIS {0,1,0};

int main()
{
    MathSpeed = 0;
    f32 angle = 3;
    f32 desired = viewAzimuth({-.1f, 0, -1}, angle);
    assert(desired > viewPi && desired < 3.25f);
    advancePolar(angle, desired, 0.125f);
    assert(angle == 3.125f);
    advancePolar(angle, desired, 0.125f);
    assert(desired == noAzimuth && angle > -viewPi && angle < -3);
    desired = viewAzimuth({.1f,0,-1}, angle);
    advancePolar(angle, desired, 0.25f);
    assert(desired == noAzimuth && angle < viewPi && angle > 3);
    assert(roamAzimuth(3, 1, 0.5f) == -viewPi && roamAzimuth(-3, -1, .5f) == viewPi);
    assert(approachView(10, 5, 1) == 9 && approachView(5, 7, 3) == 7);

    Matrix34 target = IDENTITY;
    target.m3 = {20,50,7};
    assert(trackEye(target, {2,3,6}) == Vector3(22,53,13));
    target.m2 = {1,1,0};
    assert(trackEye(target, {2,3,6}) == Vector3(26,53,5));
    assert(std::abs(trackEye(target, {0,0,-3}).x - 20.01f) < 1.e-5f);
    assert(!trackSnap({0,0,0}, {10,0,0}, {1,0,3}));
    assert(trackSnap({0,0,0}, {11,0,0}, {1,0,3}));

    Matrix34 first = IDENTITY, second = IDENTITY;
    stereoView(first, 10, stereoAngle(0, -.04f));
    stereoView(second, 10, stereoAngle(1.0f / 60, -.04f));
    assert(std::fabs(first.m3.x) > .39f && std::fabs(first.m3.x + second.m3.x) < 1.e-5f);
    assert(first.m3.z < 0 && std::fabs(first.m3.z - second.m3.z) < 1.e-5f);
    assert(std::fabs(first.m3.z + (10 - 10 * std::cos(.04))) < 1.e-5f);
    assert(stereoAngle(1.0f / 30, 1) == 1);

    agiLightParameters p;
    p.Touched = 0;
    p.Alpha = 0;
    lampColor(p, {0.125f, 0.25f, 0.375f}, 9);
    assert(p.Touched && p.Alpha == 1 && p.SpotExp == 9 && p.Flags == 3);
    assert(p.Diffuse.x == .125f && p.Diffuse.y == .25f && p.Diffuse.z == .375f);
    p.Touched = 0;
    Matrix34 world;
    world.m2 = {0, 1, 0};
    world.m3 = {2, 4, -3};
    lampTransform(p, world);
    assert(p.Touched && p.Position.x == 2 && p.Position.y == 4 && p.Position.z == -3 && !p.Position.w);
    assert(p.Direction.x == 0 && p.Direction.y == 1 && p.Direction.z == 0);

    auto visible = [](f32 x, f32 y, f32 z, f32 radius = 1) {
        return formVisibility({x,y,z}, radius, 2, 12,
                              {-.8f,-.6f}, {.8f,-.6f}, {-.6f,-.8f}, {.6f,-.8f});
    };
    assert(visible(0,0,-6) == 1);
    assert(visible(0,0,-1) == 2 && visible(0,0,-3) == 1);
    assert(visible(0,0,1) == 0);
    assert(visible(0,0,-11) == 1 && visible(0,0,-13) == 2);
    assert(visible(0,0,-14) == 0);
    for (int sign : {-1,1})
    {
        assert(visible(sign * 3,0,-6) == 1 && visible(sign * 4,0,-6) == 2);
        assert(visible(sign * 6,0,-6) == 0);
        assert(visible(0,sign * 6,-6) == 1 && visible(0,sign * 7,-6) == 2);
        assert(visible(0,sign * 10,-6) == 0);
    }
    assert(visible(0,0,-6,9) == 2);
}
"""


if __name__ == "__main__":
    unittest.main()
