"""Offline checks for the pinned standalone physics translation."""

from hashlib import sha256
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import physics
else:
    import physics

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "physics"


def section(text, first, last):
    begin = text.index(first)
    return text[begin:text.index(last, begin)]


class PhysicsTests(unittest.TestCase):
    def test_unknown_inputs(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            physics.generate("unexpected")
        for name, (_, transform) in physics.PORTS.items():
            with self.subTest(source=name), self.assertRaises(ValueError):
                transform("unexpected")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_native_fixtures(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        dependencies = physics.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            for name, (digest, transform) in physics.PORTS.items():
                original = (CODE / name).read_bytes()
                self.assertEqual(sha256(original).hexdigest(), digest)
                target = stage / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(transform(original.decode("utf-8")))
            (stage / "dependencies.cpp").write_text(dependencies)
            # Apply stage_engine.py's verified callback header edit to this private fixture.
            callback = (CODE / "data7/callback.h").read_bytes()
            self.assertEqual(sha256(callback).hexdigest(),
                             "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f")
            (stage / "data7").mkdir()
            (stage / "data7/callback.h").write_text(callback.decode().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))

            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(CODE), "-I" + str(CODE / "data7"), "-I" + str(CODE / "mmphysics"),
                        "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem")]
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            subprocess.run(compiler + ["-fsyntax-only", "dependencies.cpp", "mmphysics/phys.cpp"], **options)

            # Compile isolated leaves against the real Open1560 types and methods.
            # No engine startup, media, display or game loop is linked.
            source = (stage / "mmphysics/phys.cpp").read_text()
            math = runpy.run_path(str(Path(__file__).resolve().parents[1] / "open1560_math.py"))
            check = "\n".join((
                math["math_source"](assembly),
                '#include "mmcity/inst.h"\n#include "mmphysics/phys.h"',
                section(source, "static constexpr i32 MAX_EBISECTS", "mmEdgeBodyIsect EBISECTS"),
                section(source, "ARTS_EXPORT i32 MoverCount", "// ?MoverNeighbours"),
                section(source, "void clearMovers(", "double instanceRadius("),
                section(source, "bool overlappingMovers(", "i16 otherRoom("),
                section(source, "i16 extraChicagoRoom(", "\n}\n\ni32 mmPhysicsMGR::Collide("),
                section((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot(", "struct Vector3Type"),
                section(dependencies, "void mmIntersection::InitSegment(", "mmBoundTemplate::mmBoundTemplate()"),
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(check)
            subprocess.run(compiler + ["fixture.cpp", "-o", "fixture"], **options)
            subprocess.run([str(stage / "fixture")], cwd=temp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
int main()
{
    static_assert(MAX_MOVERS == 256);
    const Vector3 origin {};
    assert(overlappingMovers(origin, {3, 4, 0}, 2, 3));
    assert(overlappingMovers(origin, {0, 0, 5}, 3, 2));
    assert(!overlappingMovers(origin, {3, 4, 0.001f}, 3, 2));
    assert(!overlappingMovers(origin, {0, 0, 5.01f}, 2, 3));
    for (bool cull : {false, true})
    {
        MoverCount = MAX_MOVERS;
        for (auto& mover : Movers)
        {
            mover.Flags = MOVER_FLAG_ACTIVE | MOVER_FLAG_PLAYER;
            mover.NumMovers = MAX_MOVERS_PER_ENTRY;
            mover.NumColliders = MAX_COLLIDABLES_PER_ENTRY;
            for (auto& disabled : mover.DisabledColliders)
                disabled = true;
        }
        clearMovers(cull);
        assert(MoverCount == 0);
        for (const auto& mover : Movers)
        {
            assert(mover.Flags == (cull ? 0 : MOVER_FLAG_ACTIVE | MOVER_FLAG_PLAYER));
            assert(!mover.NumMovers && !mover.NumColliders);
            for (auto disabled : mover.DisabledColliders)
                assert(!disabled);
        }
    }
    for (int id = 0; id < 0x600; ++id)
    {
        const int expected = (id == 1068 || id == 1212 || id == 1174 || id == 1242 || id == 1241) ? 13 :
            (id == 1246 || id == 1430) ? 60 :
            (id == 1024 || id == 1114 || id == 1184 || id == 1183) ? 6 : 0;
        assert(extraChicagoRoom(id) == expected);
    }

    mmIntersection hit;
    hit.field_78 = 89.0f;
    hit.InitSegment({1, 2, 3}, {-2, 6, 15}, nullptr, 1, 7);
    assert(hit.Type == 1 && hit.field_4 == 7 && hit.field_78 == 89.0f);
    assert(hit.Min == hit.LocalMin && hit.Max == hit.LocalMax);
    assert(hit.Size == Vector3(-3, 4, 12) && hit.MagnitudeSqr == 169);
    Matrix34 transform {{0, 1, 0}, {-1, 0, 0}, {0, 0, 1}, {4, 5, 6}};
    hit.Transform(&transform);
    assert(hit.LocalMin == Vector3(2, 6, 9) && hit.LocalMax == Vector3(-2, 3, 21));
    assert(hit.Size == Vector3(-4, -3, 12));
    hit.Transform(nullptr);
    assert(hit.LocalMin == hit.Min && hit.LocalMax == hit.Max);
    hit.InitTransformedSegment({7, 8, 9}, {7, 8, 9}, nullptr, 3, 10);
    assert(hit.Size == Vector3(0, 0, 0) && hit.MagnitudeSqr == 0);
    assert(hit.Min == Vector3(1, 2, 3) && hit.Max == Vector3(-2, 6, 15));
    for (int type : {5, 6})
    {
        hit.InitTransformedSphere({-2, 6, 15}, 3.25f, nullptr, type);
        assert(hit.LocalCenter == hit.Center && hit.RadiusSqr == 10.5625f);
        hit.Transform(&transform);
        assert(hit.LocalCenter == Vector3(-2, 3, 21));
        hit.Transform(nullptr);
        assert(hit.LocalCenter == hit.Center);
    }
}
"""


if __name__ == "__main__":
    unittest.main()

