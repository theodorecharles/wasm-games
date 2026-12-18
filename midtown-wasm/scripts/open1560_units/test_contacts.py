"""Offline synthetic edge, contact selection and capacity checks for the owner engine."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source
if __package__:
    from . import bound_edges, bound_loader, contacts, joints, physics, solver, views
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import bound_edges
    import bound_loader
    import contacts
    import joints
    import physics
    import solver
    import views
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "contacts"


class ContactTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "contact assembly"):
            contacts.generate("")
        with self.assertRaisesRegex(ValueError, "mmEdgeBodyIsect layout"):
            contacts.PORTS["mmdyna/isect.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_host(self):
        asm = (CODE / "game.asm").read_text()
        unit = contacts.generate(asm)
        vectors = (CODE / "vector7/vector3.cpp").read_text()
        deps = physics.generate(asm)
        velocity = method(joints.generate(asm), "Vector3 asInertialCS::GetVelocity(")
        # Keep the contact arithmetic and actual geometry routines. The fixture substitutes
        # plain bodies, a fixed simulation step and a recorder for broad-phase callbacks.
        geometry = bound_edges.generate(asm)
        trial = [unit[:unit.index("static_assert(")], PRELUDE, math_source(asm),
                 method(vectors, "void Vector3::Dot("), method(vectors, "void Vector3::Dot3x3("),
                 method(views.generate(asm), "f32 Vector3::InvMag()"),
                 method(solver.generate(asm), "void TransformVertList("),
                 section(deps, "i32 mmBoundTemplate::MaxPerBucket", "void mmViewCS::Update()"),
                 method(deps, "mmBoundTemplate::mmBoundTemplate()"),
                 method(deps, "void mmIntersection::InitTransformedSphere("),
                 method(bound_loader.generate(asm), "mmPolygon::mmPolygon()"),
                 velocity, velocity.replace("asInertialCS::", "Motion::"),
                 geometry.replace("asInertialCS*", "Motion*").replace("GetCollidePolyEdge(", "samplePolyEdge("),
                 section(unit, "static_assert(", "void prepareEdges("),
                 (unit[unit.index("void prepareEdges("):]).replace("asInertialCS*", "Motion*")
                 .replace("asBound*", "Body*").replace("GetCollidePolyEdge(", "samplePolyEdge("),
                 CHECKS]
        fixture = "\n".join(trial).replace("Sim()->GetUpdateDelta()", "0.25f").replace("Warningf(", "warn(")
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            # Match stage_engine's mmBoundTemplate friendship for polygon intersection.
            poly = ("e31161e98b3c7619027e1fba1b9c7d86b6ebbe68a78910d014736c496a4cbf9a",
                    lambda text: text.replace("class mmPolygon\n{", "class mmPolygon\n{\n    friend class mmBoundTemplate;"))
            for name, (pin, patch) in {**contacts.PORTS, "mmdyna/poly.h": poly}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                path = stage / name
                self.assertTrue(path.is_symlink())
                private = path.with_suffix(".private")
                private.write_text(patch(raw.decode()))
                private.replace(path)
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                       "-Wno-invalid-offsetof", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                       "-D__wasm__", "-include", "cfloat", "-include", "cstring", "-include",
                       str(CODE / "arts_pch.h"), "-I" + temp, "-I" + str(PORT),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=35)
            (stage / "contacts.cpp").write_text(unit)
            subprocess.run(command + ["-fsyntax-only", "contacts.cpp"], **opts)
            (stage / "fixture.cpp").write_text(fixture)
            subprocess.run(command + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                      "-fsanitize=undefined", "-fno-sanitize=vptr", "-fno-sanitize-recover=all", "fixture.cpp",
                                      "-o", "test"], **opts)
            subprocess.run([str(stage / "test")], cwd=temp, check=True, timeout=5)


PRELUDE = r'''
#include <new>
#include "vector7/algmath.h"
#include <cassert>
struct Motion {
    Vector3 LinearVelocity {}, AngularVelocity {};
    Matrix34 Matrix {}, World {};
    Vector3 GetVelocity(const Vector3*);
};
struct Body { Motion* ICS; };
static int warnings, spheres;
static bool overlap = true;
static void warn(const char*) { ++warnings; }
constexpr int MathSpeed = 0;
i32 mmBoundTemplate::Collide(mmIntersection* sphere)
{
    ++spheres;
    assert(sphere->Type == 6 && sphere->Radius == 2);
    return overlap;
}
i32 SegVPoly {}, SegVCPoly {}, SegVSph {};
u16 mmBoundTemplate::IsectCount {};
'''


CHECKS = r'''
int main()
{
    mmIntersection hits[3];
    mmEdgeBodyIsect edges[5];
    alignas(mmBoundTemplate) u8 storage[2][sizeof(mmBoundTemplate)];
    auto& shape = *new (storage[0]) mmBoundTemplate();
    auto& other = *new (storage[1]) mmBoundTemplate();
    shape.Radius = 2;
    Vector3 vertices[130] {{-1,0,0},{1,0,0},{-2,0,0}};
    mmPolygon faces[2];
    auto& face = faces[1];
    face.Flags = 4;
    face.PlaneN = {1,0,0};
    face.PlaneD = -10;
    face.PlaneEdges[0] = {-1,0,-1};
    face.PlaneEdges[1] = {0,1,-1};
    face.PlaneEdges[2] = {1,0,-1};
    face.PlaneEdges[3] = {0,-1,-1};
    u16 visited[2] {};
    u8 enabled[2] {0,1};
    other.NumPolys = 1;
    other.Polygons = faces;
    other.RadiusSqr = 4;
    other.Center = {10,0,0};
    other.field_70 = visited;
    other.field_74 = enabled;
    Vector3 normals[] {{1,0,0},{0,1,0},{0,0,1},{1,0,0}};
    f32 depths[] {0,0,0,0};
    u32 first[] {0,1,2,129}, second[] {1,2,0,1};
    shape.HotVerts = vertices;
    shape.NumHotVerts1 = 127;
    shape.NumHotVerts2 = 3;
    shape.NumEdges = 4;
    shape.EdgeVerts1 = first;
    shape.EdgeVerts2 = second;
    shape.EdgePlaneNs = normals;
    shape.EdgePlaneDs = depths;
    Matrix34 world, local;
    world.Identity();
    world.m3 = {10,0,0};
    local.Identity();
    mmBoundTemplate* rooms[] {nullptr, &other};
    overlap = false;
    assert(!shape.CollideTerrains(rooms, world, edges, 3, 2));
    assert(spheres == 1 && !SegVSph);
    overlap = true;
    assert(shape.CollideTerrains(rooms, world, edges, 3, 2) == 2);
    assert(SegVSph == 3 && edges[0].Start == Vector3(9,0,0));
    assert(edges[0].FirstIndex == 0 && edges[1].SecondIndex == 2);
    edges[1].Flags = 37;
    assert(shape.CollideTerrains(rooms, world, edges, 1, 2) == 1);
    assert(edges[1].Flags == 37 && warnings == 1);
    assert(!shape.CollideTerrains(rooms, world, edges, 0, 2));
    face.PlaneD = 0;
    other.Center = {};
    assert(shape.Collide(&other, local, world, world, edges, 4, 0, nullptr, nullptr, nullptr, nullptr) == 3);
    assert(edges[2].FirstIndex == 2 && !edges[2].Polys[0] && !edges[2].Polys[1]);
    assert(edges[2].Start == Vector3(8,0,0) && edges[2].End == Vector3(9,0,0));
    Vector3 velocity {-7,0,0}, obstacle {1,0,0};
    assert(shape.Collide(&other, local, world, world, edges, 4, 1, nullptr, nullptr, &velocity, &obstacle) == 4);
    assert(edges[3].FirstIndex == -1 && edges[3].SecondIndex == 0 && edges[3].Flags == 0x89);
    assert(edges[3].Start == Vector3(11,0,0) && edges[3].End == Vector3(9,0,0));
    assert(edges[3].Delta == Vector3(-2,0,0));

    Motion owner, partner;
    Body body {&owner}, target {&partner};
    assert(FindIntersections(hits, 3, &body, nullptr, &shape, nullptr, edges, 4, nullptr, 0) == 2);
    assert(hits[0].HitPoly == &face && hits[0].Position == Vector3(9.5f,0,0));
    assert(hits[1].HitPoly == &face && hits[1].Position == Vector3(9,0,0));
    mmPolygon polys[2];
    auto& a = edges[0];
    auto& b = edges[1];
    a.InitSegment({1,0,0},{2,0,0},5,6,{1,0,0},0);
    b.InitSegment({1,0,0},{4,0,0},5,7,{1,0,0},0);
    a.Flags = b.Flags = 1 | firstInside;
    a.Normals[0] = b.Normals[0] = {1,0,0};
    a.Dists[0] = 1;
    b.Dists[0] = 0.125f;
    a.Polys[0] = &polys[0];
    b.Polys[0] = &polys[1];
    owner.LinearVelocity = {-1,-2,0};
    assert(FindIntersections(hits, 2, &body, nullptr, nullptr, nullptr, edges, 2, nullptr, 0) == 1);
    assert(hits[0].Position == Vector3(1.0625f,0.125f,0));
    assert(hits[0].Normal == Vector3(1,0,0) && hits[0].field_78 == 0.125f);
    assert(hits[0].HitPoly == &polys[1] && a.Candidate[0] == 1 && b.Candidate[1] == 0.125f);
    assert((a.Flags & 0x50) == 0x50 && (b.Flags & 0x50) == 0x50);
    owner.LinearVelocity = {};
    b.InitSegment({1,0,0},{4,0,0},5,7,{1,0,0},0);
    b.Flags = 1 | secondInside;
    b.Normals[1] = {0,1,0};
    b.Dists[1] = 0.5f;
    assert(FindIntersections(hits, 2, &body, &target, nullptr, nullptr, nullptr, 0, &b, 1) == 1);
    assert(hits[0].Normal == Vector3(0,-1,0) && hits[0].Position == Vector3(4,0.25f,0));
    assert(b.Flags & secondSearched);

    // One crossing pair, both sides and both body lists generate the same candidate.
    for (int offset = -4; offset <= 4; ++offset)
    {
        a.InitSegment({-4,0,f32(offset)}, {4,0,f32(offset)},0,1,{},0);
        b.InitSegment({0,-4,0}, {0,4,0},2,3,{},0);
        a.Flags = b.Flags = 2;
        for (int side = 0; side < 2; ++side)
        {
            a.Dists[side] = b.Dists[side] = 8;
            a.Normals[side] = b.Normals[side] = {};
        }
        assert(FindIntersections(hits, 2, &body, &target, nullptr, nullptr, &a, 1, &b, 1) == 1);
        assert(hits[0].Position == Vector3(0,0,0.5f * offset));
        assert(hits[0].Normal == Vector3(0,0,offset < 0 ? 1 : -1));
        assert(hits[0].field_78 == std::abs(offset));
        assert(a.OtherIndex[0] == 0 && b.OtherIndex[0] == 0);
    }
    a.Flags = 2 | sweptEdge;
    b.Flags = 2;
    assert(!FindIntersections(hits, 2, &body, &target, nullptr, nullptr, &a, 1, &b, 1));

    // A segment crosses two different boundaries of one quad. With a one-entry table
    // the original terrain loop wrote a second entry beyond capacity.
    Vector3 corners[] {{1,0,1}, {1,0,-1}, {-1,0,-1}, {-1,0,1}};
    other.NumVerts = 4;
    other.Verts = corners;
    auto& poly = polys[0];
    poly.Flags = 6;
    poly.PlaneEdges[0] = {-1,0,-1};
    poly.PlaneEdges[1] = {0,1,-1};
    poly.PlaneEdges[2] = {1,0,-1};
    poly.PlaneEdges[3] = {0,-1,-1};
    for (int i = 0; i < 4; ++i) poly.VertIndices[i] = i;
    a.InitSegment({-2,1,0},{2,1,0},0,1,{},0);
    a.Flags = 2;
    a.Hits[0] = {-0.875f,0,0};
    a.Hits[1] = {0.875f,0,0};
    a.Polys[0] = a.Polys[1] = &poly;
    a.Bounds[0] = a.Bounds[1] = &other;
    assert(FindIntersections(hits, 3, &body, nullptr, nullptr, nullptr, &a, 1, nullptr, 0) == 2);
    assert(hits[0].Position == Vector3(-1,0.5f,0) && hits[1].Position == Vector3(1,0.5f,0));
    hits[1].field_78 = 1234;
    assert(FindIntersections(hits, 1, &body, nullptr, nullptr, nullptr, &a, 1, nullptr, 0) == 1);
    assert(hits[1].field_78 == 1234);
    a.Hits[1] = a.Hits[0];
    assert(FindIntersections(hits, 3, &body, nullptr, nullptr, nullptr, &a, 1, nullptr, 0) == 1);
    assert(!FindIntersections(hits, 0, &body, nullptr, nullptr, nullptr, &a, 1, nullptr, 0));
}
'''


if __name__ == "__main__":
    unittest.main()
