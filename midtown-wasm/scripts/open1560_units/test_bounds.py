"""Exercise the indexed collision dispatcher with synthetic bounded geometry."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source
from open1560_units import bounds, cells, physics, rotate, views
from open1560_units.test_cells import ROOT, CODE, PORT, method

if __package__:
    from .test_paths import TEST_ROOT
else:
    from test_paths import TEST_ROOT

SCRATCH = TEST_ROOT / "bounds"


class BoundsTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "bounds assembly"):
            bounds.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 sources")
    def test_bounds(self):
        asm = (CODE / "game.asm").read_text()
        source = "\n".join((bounds.generate(asm), cells.generate(asm), rotate.generate(asm), math_source(asm)))
        source += method(views.generate(asm), "f32 Vector3::InvMag()")
        deps = physics.generate(asm)
        for name in ("InitSegment", "InitTransformedSegment", "InitTransformedSphere"):
            source += method(deps, f"void mmIntersection::{name}(")
        source += deps[deps.index("i32 mmBoundTemplate::MaxPerBucket"):deps.index("void mmViewCS::Update()")]
        source += method(deps, "mmBoundTemplate::mmBoundTemplate()")
        source += method((CODE / "mmdyna/bndtmpl.cpp").read_text(), "i32 mmBoundTemplate::LineSphere(")
        constructor = (PORT / "ground_query.cpp").read_text()
        source += constructor[constructor.index("mmPolygon::mmPolygon()"):constructor.index("struct WasmGroundQuery")]
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            tmp = Path(tmp)
            for name, old, new in (
                ("mmdyna/poly.h", "class mmPolygon\n{",
                 "class mmPolygon\n{\n    friend struct WasmGroundQuery;\n    friend class asRenderWeb;\n"
                 "    friend class mmBoundTemplate;"),
                ("data7/callback.h", "#else\n#    error This optimisation might not be valid",
                 "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"),
            ):
                original = (CODE / name).read_text()
                self.assertEqual(original.count(old), 1)
                (tmp / name).parent.mkdir()
                (tmp / name).write_text(original.replace(old, new))
            exe = tmp / "test"
            subprocess.run(["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cstring",
                            "-include", str(CODE / "arts_pch.h"), "-I.", "-I" + str(CODE),
                            "-I" + str(CODE / "data7"), "-I" + str(ROOT / "vendor/hedley"),
                            "-I" + str(ROOT / "vendor/mem"), "-ffunction-sections", "-Wl,--gc-sections",
                            "-x", "c++", "-", "-o", str(exe)], env=dict(os.environ, TMPDIR=str(tmp)),
                           cwd=tmp, input=source + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>

int main()
{
    // All arrays and the unnamed fixture are local. No engine cache, file
    // manager or asset registration participates in these checks.
    alignas(mmBoundTemplate) unsigned char storage[sizeof(mmBoundTemplate)];
    auto& bound = *new (storage) mmBoundTemplate();
    Vector3 corners[] = {{1,0,1}, {3,0,1}, {3,0,3}, {1,0,3}};
    mmPolygon polygons[3];
    mmPolygon& floor = polygons[1];
    floor.Flags = 6;
    floor.PlaneN = {0,1,0};
    floor.VertIndices[3] = 3;
    floor.PlaneEdges[0] = {0,1,1};
    floor.PlaneEdges[1] = {-1,0,-3};
    floor.PlaneEdges[2] = {0,-1,-3};
    floor.PlaneEdges[3] = {1,0,1};
    polygons[2] = floor;
    polygons[2].PlaneD = 0.5f;
    bound.Polygons = polygons;
    bound.Verts = corners;
    bound.NumPolys = 1;
    bound.BBMin = {0,-4,0};
    bound.BBMax = {4,4,4};
    bound.XScale = bound.ZScale = bound.HeightScale = 1;
    bound.XDim = bound.ZDim = 4;
    u32 rows[] = {0,0,0,0};
    u16 offsets[16];
    u16 buckets[] = {0, 0x8001, 1, 0x8002};
    u8 heights[16] {};
    u16 visits[3] {};
    u8 flags[] = {0,0,0};
    for (auto& o : offsets) o = 1;
    bound.RowOffsets = rows;
    bound.BucketOffsets = offsets;
    bound.RowBuckets = buckets;
    bound.FixedHeights = heights;
    bound.field_70 = visits;
    bound.field_74 = flags;

    mmIntersection h;
    auto sphere = [&](Vector3 origin, f32 radius, int type = 5) {
        h.InitTransformedSphere(origin, radius, nullptr, type);
        return bound.Collide(&h);
    };
    assert(sphere({2, 0.5f, 2}, 1));
    assert(SphVCPoly == 1 && h.field_70 == 1 && h.HitPoly == &floor);
    assert(h.Position == Vector3(2,0,2) && h.Normal == floor.PlaneN);
    assert(h.field_74 == 0.25f && h.field_78 == 0.5f && h.field_7C == 0.5f);
    assert(sphere({2, -0.25f, 2}, 1) && h.field_7C == -0.25f && h.field_78 == 1.25f);
    assert(!sphere({2, 0.6f, 2}, 0.5f) && !sphere({2,-0.6f,2}, 0.5f));
    assert(sphere({3.375f, 0.5f, 2}, 0.625f));
    assert(h.Position == Vector3(3,0,2) && std::fabs(h.field_7C - 0.625f) < 1e-6f);
    assert(std::fabs(h.Normal.x - 0.6f) < 1e-6f && std::fabs(h.Normal.y - 0.8f) < 1e-6f);
    assert(!sphere({3.375f, 0.5f, 2}, 0.624f));
    assert(sphere({0.75f, 0.25f, 0.75f}, 0.5f) && h.Position == corners[0]);
    assert(!sphere({0.75f, 0.25f, 0.75f}, 0.4f));
    // Compare contact against the analytic closest point for all four edges,
    // corners and interior, for several radii and both sides of the plane.
    for (i32 x = 0; x <= 16; ++x)
        for (i32 z = 0; z <= 16; ++z)
            for (f32 y : {-0.25f,0.25f,0.5f})
                for (f32 radius : {0.25f,0.5f,0.75f,1.0f})
                {
                    const Vector3 center {x/4.f,y,z/4.f};
                    const Vector3 p {std::clamp(center.x,1.f,3.f),0,std::clamp(center.z,1.f,3.f)};
                    const bool contact = (center-p).Mag2() <= radius * radius;
                    assert(bool(sphere(center, radius)) == contact);
                    if (contact)
                    {
                        assert(h.Position == p && h.field_70 == 1);
                        assert(h.field_74 == (center-p).Mag2());
                    }
                }
    flags[1] = 0xff;
    assert(!sphere({0.1f,0,0.1f}, 0.2f, 6) && flags[1] == 0xfe);
    assert(sphere({2,0.5f,2}, 1, 6) && flags[1] == 1 && h.field_70 == 0);
    assert(sphere({3.25f,0.25f,2}, 1, 6) && h.field_70 == 0);
    // Turn the square into a right triangle and check its diagonal and tip.
    floor.Flags = 2;
    const f32 r = std::sqrt(0.5f);
    floor.PlaneEdges[2] = {r,-r,0};
    assert(sphere({1.5f,0.25f,2.5f}, 1));
    assert(h.Position == Vector3(2,0,2));
    assert(!sphere({1.5f,0.25f,2.5f}, 0.5f));
    assert(sphere({3.25f,0.25f,0.75f}, 1) && h.Position == corners[1]);
    floor.Flags = 6;
    floor.PlaneEdges[2] = {0,-1,-3};

    auto segment = [&](Vector3 a, Vector3 b, i32 filter = 0) {
        h.InitSegment(a,b,nullptr,2,filter);
        return bound.Collide(&h);
    };
    assert(segment({2,1,2},{2,-1,2}) && h.HitPoly == &floor);
    assert(segment({3.5f,1,2},{0.5f,-1,2}) && h.field_70 == 1);
    assert(segment({2,1,0.5f},{2,-1,3.5f}) && h.field_70 == 1);
    assert(!segment({2,-1,0.5f},{2,1,3.5f}));
    flags[1] = 0;
    assert(!segment({2,1,2},{2,-1,2},1));
    flags[1] = 1;
    assert(segment({2,1,2},{2,-1,2},1));
    // Do not rely on the centre cell alone for a diagonal crossing.
    for (auto& o : offsets) o = 0;
    offsets[1 * 4 + 1] = 2;
    bound.NumPolys = 2;
    assert(segment({0.5f,1,0.5f},{3.5f,-1,3.5f}) && h.HitPoly == &floor);
    assert(segment({3.5f,1,3.5f},{0.5f,-1,0.5f}) && h.HitPoly == &floor);
    assert(!segment({0.5f,1,3.5f},{3.5f,-1,0.5f}));
    assert(!segment({2,1,2},{2,-1,2}));
    offsets[1 * 4 + 1] = 0;
    offsets[3 * 4 + 3] = 1;
    assert(segment({0.5f,1,0.5f},{3.5f,-1,3.5f}));
    assert(!segment({0.5f,1,0.5f},{2.5f,-1,2.5f}));
    // A row offset is measured in u16 entries. The last high bit marks an
    // actual polygon, not the padding before the next list.
    rows[3] = 1;
    assert(segment({3,1,3},{3,-1,3}));
    assert(visits[1] == bound.IsectCount && visits[2] == bound.IsectCount);
    assert(!segment({-4,1,-3},{-4,-1,-2}));
    rows[3] = 0;
    for (i32 index = 0; index < 16; ++index)
        offsets[index] = 1;
    // The per-cell height filter has strict comparison for spans and
    // spheres. The single-cell line fast path accepts an exact boundary.
    floor.PlaneD = -1.5f;
    assert(segment({2,2,2},{2,1,2}));
    assert(!segment({1,2,2},{3,1,2}));
    assert(!sphere({2,2,2}, 1));
    for (auto& height : heights) height = 1;
    assert(segment({1,2,2},{3,1,2}) && sphere({2,2,2}, 1));
    floor.PlaneD = 0;
    // Non-horizontal projections use the matching 2D edge components.
    floor.Flags = 4;
    floor.PlaneN = {1,0,0};
    floor.PlaneD = -2;
    assert(sphere({1.75f,1.5f,2.5f},0.5f) && h.Position == Vector3(2,1.5f,2.5f));
    floor.Flags = 5;
    floor.PlaneN = {0,0,1};
    assert(sphere({2.5f,1.5f,2.25f},0.5f) && h.Position == Vector3(2.5f,1.5f,2));
    floor.Flags = 6;
    floor.PlaneN = {0,1,0};
    floor.PlaneD = 0;
    bound.RowBuckets = nullptr;
    assert(sphere({2,0.25f,2}, 1) && h.HitPoly == &floor && h.field_70 == 1);
}
'''


if __name__ == "__main__":
    unittest.main()
