"""Synthetic checks for the mesh first passes with local Open1560 headers."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .mesh import generate, _CLIP_TYPES
else:
    from mesh import generate, _CLIP_TYPES

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "mesh"


class MeshTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "mesh assembly"):
            generate("?FirstPass_HW_UV_CPV_DYNTEX@agiMeshSet@@")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned source and C++")
    def test_variants(self):
        cpp = generate((CODE / "game.asm").read_text())
        renderer = (CODE / "agiworld/meshrend.cpp").read_text()
        self.assertIn(_CLIP_TYPES.strip(), renderer)
        functions = re.findall(r"&agiMeshSet::(FirstPass_\w+)", renderer)
        self.assertEqual(len(set(functions)), 16)
        self.assertCountEqual(functions, re.findall(r"void agiMeshSet::(FirstPass_\w+)", cpp))
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "test"
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE", "-D_alloca=alloca",
                            "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-x", "c++", "-", "-o", str(run)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>

template<bool UV, bool CPV>
void checkVertices()
{
    Vector4 positions[3] {{12, 24, 0.25f, 1}, {32, 36, 0.5f, 2}, {80, 72, 0.75f, 4}};
    Vector2 uv[3] {{0, 0}, {1, 0}, {0, 1}};
    u32 colors[3] {0x00FF0000, 0x4000FF00, 0x800000FF};
    u8 fog[3] {0x18, 0x88, 0xF8};
    MeshPassData data {positions, fog, nullptr, nullptr, nullptr, nullptr,
                       CPV ? colors : nullptr, UV ? uv : nullptr, 0xFEDCBA98};
    const auto direct = meshVertex<UV, CPV>(data, 1, 2);
    assert(direct.x == 80 && direct.y == 72 && direct.z == 0.75f && direct.w == 4);
    assert(direct.color == (CPV ? colors[1] : data.color));
    assert(direct.tu == (UV ? 1.0f : 0.0f) && direct.tv == 0 && direct.specular == 0xF8000000);
    const CT tri {0, 3, {2, 0, 1}, nullptr};
    CV point {positions[0], 0.25f, 0.25f, 0.5f};
    point.fog = 0x22;
    const auto clipped = meshClippedVertex<UV, CPV>(data, tri, point);
    assert(clipped.x == 12 && clipped.y == 24 && clipped.z == 0.25f && clipped.w == 1);
    assert(clipped.specular == 0x22000000);
    assert(clipped.color == (CPV ? 0x40408040u : data.color));
    assert(clipped.tu == (UV ? 0.5f : 0) && clipped.tv == (UV ? 0.25f : 0));
}

void checkWinding()
{
    i16 slots[8];
    MeshMapping map {slots, 8};
    const u16 triangle[4] {5, 7, 2, 0};
    const u16 quad[4] {2, 7, 1, 5};
    map.begin(true);
    assert(map.insert(5) == 0 && map.insert(7) == 1 && map.insert(2) == 2);
    const auto tri = map.reversed(triangle);
    assert(tri.a == 2 && tri.b == 1 && tri.c == 0 && tri.d == -1);
    assert(map.insert(2) == -1 && map.insert(7) == -1);
    assert(map.insert(1) == 3 && map.insert(5) == -1);
    const auto four = map.reversed(quad);
    assert(four.a == 0 && four.b == 3 && four.c == 1 && four.d == 2);
    map.begin(false);
    assert(map.insert(7) == -1 && map.insert(6) == 0);
    map.begin(true);
    assert(map.insert(7) == 0 && map.insert(6) == 1);
}

int main()
{
    checkWinding();
    checkVertices<false, false>();
    checkVertices<false, true>();
    checkVertices<true, false>();
    checkVertices<true, true>();
    const f32 weights[3] {0.5f, 0.5f, 0};
    assert(meshClippedColor(weights, 0x00FF2200, 0x00FF2200, 0x00FF2200) == 0x00FF2200);
    for (u32 i = 0; i < 255; ++i)
    {
        // The x87 bias rounds exact halves to an even component.
        const u32 expected = i + (i & 1);
        assert(meshClippedColor(weights, i * 0x01010101u, (i + 1) * 0x01010101u, 0) == expected * 0x01010101u);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
