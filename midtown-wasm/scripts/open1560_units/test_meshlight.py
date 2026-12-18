"""Host-only checks for the Open1560 mesh lighting values."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import meshlight, statics
else:
    import meshlight
    import statics


ROOT = Path.home() / "Development/wasm-debian-20260816/midtown-madness1-wasm"
CODE = ROOT / "code/midtown"
SCRATCH = Path.home() / ".local/state/wasm-game-recovery/audits/midtown/meshlight"


class MeshLightTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            meshlight.generate("")
        for path, (digest, patch) in meshlight.PORTS.items():
            with self.assertRaisesRegex(ValueError, "layout"):
                patch("")
            if (CODE / path).exists():
                self.assertEqual(hashlib.sha256((CODE / path).read_bytes()).hexdigest(), digest)

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned source and C++")
    def test_lighting(self):
        assembly = (CODE / "game.asm").read_text()
        cpp = meshlight.generate(assembly)
        vectors = [line for line in statics.generate(assembly).splitlines() if line.startswith("decltype(agiMeshLighter")]
        self.assertEqual(len(vectors), 8)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            for path, (_, patch) in meshlight.PORTS.items():
                target = Path(tmp) / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text(patch((CODE / path).read_text()))
            run = Path(tmp) / "test"
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE", "-DARTS_ENABLE_KNI",
                            "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + tmp, "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-x", "c++", "-", "-o", str(run)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp + "\n".join(vectors) + CHECKS,
                           text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
#include "agiworld/packnorm.cpp"
i32 agiConeCounts[2] {};

void checkCones()
{
    Matrix34 world;
    world.Identity();
    Vector3 eye {0, 0, 0}, direction {0, 0, 1}, point {0, 0, 5};
    Vector3 origin {0, 0, 0}, radiance {1, 0.5f, 0};
    const auto positive = []() {return UnpackNormal[0];};
    const auto negative = []() {return UnpackNormal[5];};
    assert(coneDistance(-1, -2, 3) == 3.9375);
    assert(coneDistance(2, 3, 1) == coneDistance(3, 2, -1));
    agiInitCones(world, 1);
    assert(activeConeCount == 0);
    assert(coneVertexColor(nullptr, positive, 0x7FFFFFFF) == 0x7F808080);
    Vector3 far {0, 0, 101};
    agiDeclareCone(eye, far, direction, 0.9f, 10, radiance, 0);
    assert(agiConeCounts[0] == 0);
    agiDeclareCone(eye, point, direction, 0.9f, 10, radiance, 0);
    agiInitCones(world, 1);
    assert(activeConeCount == 1 && activeCones[0] == &cones[0][0]);
    assert(coneVertexColor(&origin, positive, 0xFFCCCCCC) == 0xFFCC9966);
    assert(coneVertexColor(&origin, negative, 0xFFCCCCCC) == 0xFF666666);
    assert(coneVertexColor(&point, positive, 0xFFCCCCCC) == 0xFF666666);
    Vector3 outside {5, 0, 0};
    assert(coneVertexColor(&outside, positive, 0xFFCCCCCC) == 0xFF666666);
    world.m3 = {0, 0, 20};
    agiInitCones(world, 1);
    assert(!activeConeCount);
    world.m3 = {0, 0, 2};
    agiInitCones(world, 1);
    assert(activeConeCount == 1 && activeCones[0]->localPosition.z == 3);
    world.m0 = {0, 0, 1};
    world.m2 = {-1, 0, 0};
    agiInitCones(world, 1);
    assert(activeCones[0]->localPosition.x == 3 && activeCones[0]->localPosition.z == 0);
    assert(activeCones[0]->localDirection.x == 1);
    for (int i = 0; i < 36; ++i)
        agiDeclareCone(eye, point, direction, 0.9f, 10, radiance, 1);
    assert(agiConeCounts[0] == 1 && agiConeCounts[1] == 32);
    agiInitCones(world, 1);
    assert(activeConeCount == 4 && activeCones[3] == &cones[1][2]);
}

int main()
{
    assert(agiMeshLighterConeRange2 == 10000.0f && agiMeshLighterSpecularExponent == 20.0f);
    const auto sun = agiMeshLighterSun;
    agiMeshLighterSun.x = 0;
    agiMeshLighterMin = 0.7f;
    agiMeshLighterMax = 0.9f;
    agiMeshLighterSpecularColor.x = 0.25f;
    agiMeshLighterReset();
    assert(agiMeshLighterSun.x == sun.x && agiMeshLighterFill1.x == -sun.x);
    assert(agiMeshLighterFill2.z == sun.x && agiMeshLighterSpecularColor.x == 0.25f);
    assert(agiMeshLighterMin == 0.5f && agiMeshLighterMax == 1.0f);
    agiMeshLighterSunColor = {0.25f, 0.5f, 1};
    agiMeshLighterFill1Color = {1, 0.5f, 0};
    agiMeshLighterFill2Color = {0, 1, 0.25f};
    agiMeshLighterAmbient = {0.25f, 0.125f, 0.5f};
    ambColor.m16[3] = 123;
    agiMeshLighterUpdateColors();
    assert(keyColor.m16[0] == 16384 && keyColor.m16[1] == 8192 && keyColor.m16[2] == 4096);
    assert(fill1Color.m16[0] == 0 && fill1Color.m16[1] == 8192 && fill1Color.m16[2] == 16384);
    assert(fill2Color.m16[0] == 4096 && fill2Color.m16[1] == 16384 && fill2Color.m16[2] == 0);
    assert(ambColor.m16[0] == 512 && ambColor.m16[1] == 128 && ambColor.m16[2] == 256 && ambColor.m16[3] == 123);
    for (int i = 0; i < 4; ++i)
    {
        assert(minus1.m16[i] == 0xFFFF);
        assert(clampSSS_3_10.m16[i] == (i == 3 ? 0x7FFF : 0x7BFF));
        assert(unclampSSS_3_10.m16[i] == 0x7BFF);
    }
    checkCones();
    const Vector3 dir {0, 0, 3};
    assert(quarterColor(dir, UnpackNormal[0], 0x7FFFFFFF) == 0x7FFCFCFC);
    assert(quarterColor(dir, UnpackNormal[5], 0xFFFFFFFF) == 0xFF3F3F3F);
    assert(quarterColor(dir, UnpackNormal[1], 0x8004080C) == 0x80010203);
}
"""

if __name__ == "__main__":
    unittest.main()
