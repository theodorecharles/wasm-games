"""Host probes for cached and uncached start-cell search using synthetic planes."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source
from open1560_units import cells, physics, rotate, views

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "cells"


def method(source, name):
    signature = source.index(name)
    return source[signature:source.index("\n}", signature) + 2] + "\n"


class CellTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "cell assembly"):
            cells.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 sources")
    def test_cells(self):
        assembly = (CODE / "game.asm").read_text()
        source = cells.generate(assembly)
        # Also compile the unmodified method with the original class. The
        # probe uses the identical body with a local synthetic city and logs
        # each argument sent to the external world collision query.
        body = method(source, "asPortalCell* asRenderWeb::GetStartCell")
        probe = body.replace("asRenderWeb::", "WasmGroundQuery::").replace("PHYS.Collide", "collide")
        # Keep external table walks and FullSphere as observation points.
        # The dispatcher, quick checks, geometry loops and FullSegment run
        # unchanged on the instrumented local object.
        for name in ("Collide", "QuickLineSphere", "QuickLineBox", "QuickSphereBox",
                     "LineGeometry", "SphereGeometry", "SphereSphere"):
            body = method(source, f"i32 mmBoundTemplate::{name}(")
            probe += body.replace("mmBoundTemplate::", "WasmGroundQuery::").replace(
                "Polygons[index].FullSphere(hit)", "observeSphere(index, hit)")
        dependencies = physics.generate(assembly)
        source += "\n" + math_source(assembly) + "\n" + rotate.generate(assembly)
        source += method(views.generate(assembly), "f32 Vector3::InvMag()")
        source += method(dependencies, "void mmIntersection::InitSegment(")
        source += method(dependencies, "void mmIntersection::InitTransformedSegment(")
        constructor = (PORT / "ground_query.cpp").read_text()
        source += constructor[constructor.index("mmPolygon::mmPolygon()"):constructor.index("struct WasmGroundQuery")]
        source += CHECKS + probe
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
            subprocess.run(["c++", "-m32", "-std=c++20", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cstring",
                            "-include", str(CODE / "arts_pch.h"), "-I.", "-I" + str(CODE),
                            "-I" + str(CODE / "data7"), "-I" + str(ROOT / "vendor/hedley"),
                            "-I" + str(ROOT / "vendor/mem"), "-ffunction-sections", "-Wl,--gc-sections",
                            "-x", "c++", "-", "-o", str(exe)], env=dict(os.environ, TMPDIR=str(tmp)),
                           cwd=tmp, input=source, text=True, check=True, timeout=25)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>
#include <limits>
i32 EnableCachedPoly = 1;
struct WasmGroundQuery {
    i32 HitID = 99;
    asPortalCell* CellArray[4] {};
    mmPolygon* world = nullptr;
    i32 count = 0;
    i32 NumPolys = 0;
    u16* RowBuckets = nullptr;
    Vector3 Verts[3] {};
    Vector3* VertPtr = nullptr;
    Vector3 Center {0, 0, 0}, BBMin {-1, -1, -1}, BBMax {1, 1, 1};
    f32 Radius = 1, RadiusSqr = 1;
    u32 Flags = 0;
    mmPolygon Polygons[3];
    u16 IsectCount = 0;
    u16 field_70[3] {};
    u8 field_74[3] {0, 1, 2};
    i32 Collide(mmIntersection*);
    i32 QuickLineSphere(mmIntersection*);
    i32 QuickLineBox(mmIntersection*);
    i32 QuickSphereBox(mmIntersection*);
    i32 LineGeometry(mmIntersection*);
    i32 SphereGeometry(mmIntersection*);
    i32 SphereSphere(mmIntersection*);
    i32 LineSphere(mmIntersection*) { return 21; }
    i32 LineTable(mmIntersection*) { return 22; }
    i32 SphereTable(mmIntersection*) { return 23; }
    i32 observeSphere(i32 index, mmIntersection* hit) {
        assert(hit->field_AC == &field_74[index]);
        return 1 << index;
    }
    asPortalCell* GetStartCell(aconst Vector3&, asPortalCell*, mmPolygon**);
    i32 collide(mmIntersection* hit, i32 type, i16 room, i16 flags)
    {
        assert(type == 2 && room == 0 && flags == 0);
        assert(hit->Type == 2 && !hit->BoundTemplate && hit->field_4 == 0);
        assert(hit->Min == Vector3(0, 1.5f, 0));
        assert(hit->Max == Vector3(0, 1 - (2 << count), 0));
        ++count;
        ++SegVPoly;
        return world && world->FullSegment(hit);
    }
    static void polygons()
    {
        mmPolygon wall;
        wall.PlaneEdges[0] = {1, 0, 0.25f};
        wall.PlaneEdges[1] = {0, 1, 0.5f};
        wall.PlaneEdges[2] = {-1, 0, -1};
        wall.PlaneEdges[3] = {0, -1, -0.5f};
        for (i32 i = 0; i < 3; ++i)
        {
            auto point = [i](f32 u, f32 v, f32 h) {
                if (i == 0) return Vector3(h, u, v);
                if (i == 1) return Vector3(u, v, h);
                return Vector3(u, h, v);
            };
            wall.Flags = i;
            wall.PlaneN = point(0, 0, 1);
            wall.PlaneD = 0;
            mmIntersection h;
            h.InitSegment(point(0.25f, 0.5f, 1), point(0.25f, 0.5f, -3), nullptr, 2, 0);
            h.field_6C = 100;
            assert(wall.FullSegment(&h));
            assert(h.Position == point(0.25f, 0.5f, 0) && h.HitPoly == &wall);
            assert(h.field_70 == 1 && h.field_74 == 1 && h.field_78 == 3 && h.field_7C == 25);
            wall.PlaneD = 0.5f;
            assert(!wall.FullSegment(&h) && h.field_70 == 1);
            wall.PlaneD = -0.5f;
            assert(wall.FullSegment(&h) && h.field_74 == 0.25f && h.field_70 == 2);
            wall.PlaneD = 0;
            h.InitSegment(point(0.25f, 1, 1), point(0.25f, 1, -1), nullptr, 2, 0);
            assert(wall.FullSegment(&h));
            wall.Flags |= 4;
            assert(!wall.FullSegment(&h));
            h.InitSegment(point(0.25f, 0.5f, -1), point(0.25f, 0.5f, 1), nullptr, 2, 0);
            assert(!wall.FullSegment(&h));
            h.Type = 3;
            assert(wall.FullSegment(&h) && h.field_78 == 1 && h.field_74 == 0);
            wall.PlaneN = -wall.PlaneN;
            assert(wall.FullSegment(&h) && h.field_78 == 0.75f && h.field_70 == 2);
            assert(h.Normal == Vector3(0, 0, 0));
            h.InitSegment(point(0.25f, 0.5f, -1), point(0.25f, 0.5f, 0), nullptr, 3, 0);
            assert(!wall.FullSegment(&h));
        }
        Vector3 p {0, 0, 0}, q {1, -1, 0}, a {0, 1, 0}, b {1, 0, 0}, pos, normal;
        f32 depth;
        assert(wall.GetCorner(p, q, a, b, pos, normal, depth));
        assert(pos == Vector3(0.5f, -0.5f, 0));
        assert(std::fabs(normal.Mag() - 1.0f) < 1e-6f && depth > 0);
        const Vector3 corner = pos + normal * depth;
        assert(std::fabs(corner.x - 1.0 / std::acos(-1.0)) < 1e-6f);
        assert(std::fabs(corner.y) < 1e-6f && corner.z == 0);
        assert(!wall.GetCorner(q, p, a, b, pos, normal, depth));
    }
    void bounds()
    {
        mmIntersection h;
        h.InitSegment({0, 2, 0}, {0, -2, 0}, nullptr, 2, 0);
        assert(Collide(&h) == 21 && !Flags && !VertPtr);
        NumPolys = 2;
        Polygons[1].PlaneN = Polygons[2].PlaneN = {0, 1, 0};
        Polygons[1].Flags = Polygons[2].Flags = 2;
        Polygons[2].PlaneD = -0.5f;
        assert(Collide(&h) && h.HitPoly == &Polygons[2] && h.field_70 == 2);
        assert(IsectCount == 1 && field_70[1] == 1 && field_70[2] == 1);
        assert(!VertPtr && Flags == 1 && SegVSph == 1 && SegVPoly == 2);
        h.InitSegment({0, 2, 0}, {0, -2, 0}, nullptr, 2, 1);
        assert(Collide(&h) && h.HitPoly == &Polygons[1] && h.field_70 == 1);
        assert(IsectCount == 2 && field_70[1] == 2 && field_70[2] == 1);
        assert(h.field_AC == &field_74[1] && SegVPoly == 4 && SegVSph == 2);
        h.InitSegment({0, 3, 0}, {0, 2, 0}, nullptr, 2, 0);
        assert(!Collide(&h) && IsectCount == 2 && SegVSph == 3);
        h.InitSegment({0, 2, 0}, {0, 3, 0}, nullptr, 2, 0);
        assert(!QuickLineSphere(&h));
        h.InitSegment({1, 2, 0}, {1, -2, 0}, nullptr, 2, 0);
        assert(QuickLineSphere(&h));
        h.InitSegment({1.01f, 2, 0}, {1.01f, -2, 0}, nullptr, 2, 0);
        assert(!QuickLineSphere(&h));
        RowBuckets = field_70;
        Flags = 0;
        assert(!Collide(&h) && Flags == 4);
        h.InitSegment({1, 2, 0}, {1, -2, 0}, nullptr, 2, 0);
        assert(Collide(&h) == 22 && Flags == 12);
        h.Type = 5;
        h.LocalCenter = {0, 0, 2};
        h.Radius = 1;
        Flags = 0;
        assert(Collide(&h) == 23 && VertPtr == Verts && Flags == 12);
        h.LocalCenter.z = 2.1f;
        assert(!Collide(&h));
        RowBuckets = nullptr;
        assert(Collide(&h) == 6 && field_74[1] == 1 && SphVPoly == 2);
        h.Type = 6;
        assert(Collide(&h) == 6 && field_74[1] == 0 && field_74[2] == 2 && SphVPoly == 4);
        NumPolys = 0;
        Flags = 0;
        assert(!Collide(&h) && Flags == 1 && SphVSph == 1);
        h.LocalCenter.z = 1.5f;
        assert(Collide(&h) && Flags == 3 && h.field_70 == 1 && !h.HitPoly);
        assert(h.Position == Vector3(0, 0, 1) && h.Normal == Vector3(0, 0, 1));
        assert(h.field_74 == 0.25f && h.field_78 == 0.5f);
        assert(!Collide(&h) && h.field_70 == 1);
    }
};

int main()
{
    assert(sqrtf_faster(0) == 0 && sqrtf_faster(-1) == 0 && sqrtf_faster(4) == 2);
    for (MathSpeed = 0; MathSpeed <= 2; ++MathSpeed)
        for (i32 i = 0; i < 512; ++i)
        {
            const f32 length = std::sqrt((i < 256 ? 1.0f : 2.0f) * (1 + (i & 255) / 256.0f));
            assert(std::fabs(Vector3(length, 0, 0).Mag() - length) < (MathSpeed == 2 ? 0.009f : 0.000001f));
        }
    MathSpeed = 0;
    WasmGroundQuery::polygons();
    WasmGroundQuery().bounds();
    SC_SVP = SC_SVCP = SegVPoly = SegVCPoly = 0;
    WasmGroundQuery city;
    asPortalCell fallback {}, floor {}, lower {};
    city.CellArray[1] = &floor;
    city.CellArray[2] = &lower;
    Vector3 pos {0, 0, 0};
    mmPolygon poly;
    poly.PlaneN = {0, 1, 0};
    poly.PlaneD = 85;
    poly.Flags = 2;
    poly.RoomId = 1;
    mmPolygon* cache = &poly;
    assert(city.GetStartCell(pos, &fallback, &cache) == &floor && city.HitID == 1);
    assert(CachedFullSegmentTests == 5 && CachedFullSegmentHits == 1);
    assert(city.count == 0 && SC_SVP == 0 && SC_SVCP == 1);
    mmPolygon terrain = poly;
    terrain.PlaneD = 100;
    terrain.RoomId = 2;
    city.world = &terrain;
    poly.PlaneD = 342;
    assert(city.GetStartCell(pos, &fallback, &cache) == &lower && cache == &terrain);
    assert(city.count == 7 && StartCellCollides == 7 && SC_SVP == 7 && SC_SVCP == 2);
    assert(CachedFullSegmentTests == 10 && CachedFullSegmentHits == 1);
    EnableCachedPoly = 0;
    city.count = 0;
    city.world = nullptr;
    assert(city.GetStartCell(pos, &fallback, &cache) == &fallback && cache == &terrain);
    assert(city.count == 7 && city.HitID == 0 && CachedFullSegmentTests == 10);
    city.count = 0;
    assert(!city.GetStartCell(pos, nullptr, nullptr));
    EnableCachedPoly = 1;
    cache = &poly;
    poly.PlaneD = 0;
    poly.RoomId = 0;
    terrain.PlaneD = 0;
    city.count = 0;
    city.world = &terrain;
    SegVCPoly = std::numeric_limits<i32>::max();
    assert(city.GetStartCell(pos, nullptr, &cache) == &lower && cache == &terrain);
    assert(city.count == 1 && CachedFullSegmentHits == 2 && SC_SVCP == 4);
}
'''


if __name__ == "__main__":
    unittest.main()
