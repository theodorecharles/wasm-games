"""Synthetic edge contact probes. No engine startup or asset files."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source
if __package__:
    from . import bound_edges, bound_loader, contacts, physics
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import bound_edges
    import bound_loader
    import contacts
    import physics
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "bound_loader"


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2] + "\n"


class EdgeTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "edge assembly"):
            bound_edges.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 sources")
    def test_contacts(self):
        asm = (CODE / "game.asm").read_text()
        original = bound_edges.generate(asm)
        trial = original + math_source(asm)
        vectors = (CODE / "vector7/vector3.cpp").read_text()
        trial += method(vectors, "void Vector3::Dot(") + method(vectors, "void Vector3::Dot3x3(")
        deps = physics.generate(asm)
        trial += deps[deps.index("i32 mmBoundTemplate::MaxPerBucket"):deps.index("void mmViewCS::Update()")]
        trial += method(deps, "mmBoundTemplate::mmBoundTemplate()")
        trial += method(bound_loader.generate(asm), "mmPolygon::mmPolygon()")
        trial += method(contacts.generate(asm), "void mmEdgeBodyIsect::InitSegment(")
        trial += "i32 SegVPoly {}, SegVCPoly {}, SegVSph {}; u16 mmBoundTemplate::IsectCount {};\n"
        trial += CHECKS
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            tmp = Path(temp)
            (tmp / "data7").mkdir()
            (tmp / "mmdyna").mkdir()
            (tmp / "mmdyna/isect.h").write_text(contacts.PORTS["mmdyna/isect.h"][1](
                (CODE / "mmdyna/isect.h").read_text()))
            (tmp / "mmdyna/poly.h").write_text((CODE / "mmdyna/poly.h").read_text().replace(
                "class mmPolygon\n{", "class mmPolygon\n{\n    friend class mmBoundTemplate;"))
            (tmp / "data7/callback.h").write_text((CODE / "data7/callback.h").read_text().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                        "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cstring",
                        "-include", str(CODE / "arts_pch.h"), "-I.", "-I" + str(CODE),
                        "-I" + str(CODE / "data7"), "-I" + str(CODE / "mmdyna"),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-Wl,--gc-sections", "-x", "c++", "-"]
            for unit, options in ((original, ["-fsyntax-only"]), (trial, ["-o", "test"])):
                subprocess.run(compiler + options, env=dict(os.environ, TMPDIR=temp), cwd=tmp,
                               input=unit, text=True, check=True, timeout=30)
            subprocess.run([str(tmp / "test")], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>
#include <new>
int main()
{
    assert(testNoOverlap(0, 0) && testNoOverlap(1, 0) && !testNoOverlap(-1, 0));
    assert(testNoOverlap(-1, -1) && !testNoOverlap(1, -1));
    Vector3 n, a, b;
    f32 distance;
    i32 valid;
    for (int x = -5; x <= 5; ++x)
        for (int y = -5; y <= 5; ++y)
            for (int z = -5; z <= 5; ++z)
            {
                const Vector3 v {-4, f32(y), f32(z)}, w {4, f32(y), f32(z)};
                const Vector3 r {f32(x), -4, 0}, s {f32(x), 4, 0};
                SegSegDistNorm(v, w, w - v, r, s, s - r, &n, &a, &b, &distance, &valid);
                if (std::abs(x) < 4 && std::abs(y) < 4)
                {
                    assert(valid && distance == std::abs(z));
                    assert(a == Vector3(x, y, z) && b == Vector3(x, y, 0));
                    assert(n == Vector3(0,0,z < 0 ? -1.f : 1.f));
                }
                if (std::abs(x) > 4 || std::abs(y) > 4)
                    assert(!valid);
            }
    SegSegDistNorm({0,0,0},{1,0,0},{1,0,0},{0,1,0},{1,1,0},{1,0,0},&n,&a,&b,&distance,&valid);
    assert(!valid);
    alignas(mmBoundTemplate) u8 storage[sizeof(mmBoundTemplate)];
    auto& shape = *new (storage) mmBoundTemplate();
    Vector3 vertices[] {{1,0,1}, {1,0,-1}, {-1,0,-1}, {-1,0,1}};
    shape.Verts = vertices;
    shape.NumVerts = 4;
    mmPolygon p;
    p.Flags = 6;
    p.PlaneEdges[0] = {-1,0,-1};
    p.PlaneEdges[1] = {0,1,-1};
    p.PlaneEdges[2] = {1,0,-1};
    p.PlaneEdges[3] = {0,-1,-1};
    for (int i = 0; i < 4; ++i) p.VertIndices[i] = i;
    i32 first, second;
    assert(GetCollidePolyEdge({0.8f,0,0}, &p, &shape, nullptr, {0,0,0}, 1,
        {0,1,0}, {2,1,0}, {2,0,0}, {1,0,0}, &n, &a, &distance, &first, &second));
    assert(first == 0 && second == 1 && distance == 1);
    assert(n == Vector3(0,-1,0) && a == Vector3(1,0.5f,0));
    mmPolygon faces[3] {};
    faces[1] = p;
    faces[2] = p;
    faces[2].PlaneN = {0,-1,0};
    faces[2].PlaneD = -1;
    shape.NumPolys = 2;
    shape.Polygons = faces;
    shape.BBMin = {-1,-1,-1};
    shape.BBMax = {1,0,1};
    shape.RadiusSqr = 3;
    u16 visited[3] {};
    u8 enabled[3] {0,1,0};
    shape.field_70 = visited;
    shape.field_74 = enabled;
    u32 rows[] {0,4};
    u16 offsets[] {1,3,1,3};
    u16 buckets[] {0, 1,0x8002, 1,0x8002, 1,0x8002, 1,0x8002};
    u8 heights[] {1,1,1,1};
    shape.XDim = shape.ZDim = 2;
    shape.XScale = shape.ZScale = 1;
    shape.RowOffsets = rows;
    shape.BucketOffsets = offsets;
    shape.FixedHeights = heights;
    shape.HeightScale = 1;
    for (int i = -7; i <= 7; ++i)
        for (int j = -7; j <= 7; ++j)
            for (int direction : {1, -1})
                for (int kind = 0; kind < 4; ++kind)
                {
                    const f32 x = i / 8.f, z = j / 8.f;
                    Vector3 v {x,1,z}, w {kind & 1 ? -x : x,-2,kind & 2 ? -z : z};
                    if (direction < 0) std::swap(v,w);
                    mmEdgeBodyIsect hits[2];
                    for (int k = 0; k < 2; ++k)
                    {
                        shape.RowBuckets = k ? buckets : nullptr;
                        auto& h = hits[k];
                        h.InitSegment(v,w,1,2,{1,0,0},0);
                        const i32 before = SegVCPoly;
                        assert(shape.Collide(&h,0));
                        assert(SegVCPoly - before == 2);
                        assert(h.Flags == 2 && h.Bounds[0] == &shape && h.Bounds[1] == &shape);
                        assert(h.Polys[0] == &faces[direction > 0 ? 1 : 2]);
                        assert(h.Polys[1] == &faces[direction > 0 ? 2 : 1]);
                        assert(std::fabs(h.Fractions[0] - 1./3) < 1.e-7 && std::fabs(h.Fractions[1] - 2./3) < 1.e-7);
                        assert(h.Dists[0] == 2 && h.Dists[1] == 2);
                    }
                    assert(hits[0].Hits[0] == hits[1].Hits[0] && hits[0].Hits[1] == hits[1].Hits[1]);
                }
    for (bool indexed : {true, false})
    {
        shape.RowBuckets = indexed ? buckets : nullptr;
        mmEdgeBodyIsect h;
        h.InitSegment({0,1,0}, {0,-2,0}, 1,2,{1,0,0},0);
        assert(shape.Collide(&h,1));
        assert(h.Flags == 9 && h.Polys[0] == &faces[1] && h.field_F0 == &enabled[1]);
        h.InitSegment({0,-0.5f,0}, {0,1,0}, 1,2,{1,0,0},0);
        assert(shape.Collide(&h,0) && h.Flags == 5);
        h.InitSegment({0,-0.5f,0}, {0,1,0}, 1,2,{1,0,0},0);
        h.Flags |= 0x80;
        assert(!shape.Collide(&h,0));
        h.InitSegment({2,1,0}, {2,-2,0}, 1,2,{1,0,0},0);
        assert(!shape.Collide(&h,0));
    }
}
'''


if __name__ == "__main__":
    unittest.main()
