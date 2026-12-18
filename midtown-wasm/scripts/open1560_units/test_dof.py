"""Offline checks of the original standalone motion and collision behavior."""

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
    from . import body_matrix, bound_edges, bound_loader, bounds, cells, contacts, dof, effects
    from . import hud_init, impact, joints, physics, rotate, solver, views
    from .test_joints import CONTACT, SAMPLE as BODY_SAMPLE, declarations
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import body_matrix, bound_edges, bound_loader, bounds, cells, contacts, dof, effects
    import hud_init, impact, joints, physics, rotate, solver, views
    from test_joints import CONTACT, SAMPLE as BODY_SAMPLE, declarations
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "dof"


def patch_header(stage, name, pin, patch):
    raw = (CODE / name).read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"Unexpected DOF fixture source {name}")
    path = stage / name
    if not path.is_symlink():
        raise ValueError(f"Already replaced {name}")
    private = path.with_suffix(".private")
    source = patch(raw.decode())
    private.write_text(source)
    private.replace(path)
    return source


def run_fixture(stage, name, trial, syntax=()):
    command = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
               "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include",
               "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + str(stage),
               "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
    opts = dict(cwd=stage, env=dict(os.environ, TMPDIR=str(stage)), check=True, timeout=35)
    if syntax:
        subprocess.run(command + ["-fsyntax-only", *syntax], **opts)
    (stage / "fixture.cpp").write_text(trial)
    subprocess.run(command + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                              "-fsanitize=undefined", "-fno-sanitize-recover=all",
                              "fixture.cpp", "-o", name], **opts)
    subprocess.run([str(stage / name)], cwd=stage, check=True, timeout=5)


class DofTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "degree of freedom assembly"):
            dof.generate("")
        with self.assertRaisesRegex(ValueError, "asDofCS layout"):
            dof.PORTS["arts7/dof.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_motion(self):
        asm = (CODE / "game.asm").read_text()
        unit = dof.generate(asm)
        vectors = (CODE / "vector7/vector3.cpp").read_text()
        op = solver.generate(asm)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            header = patch_header(stage, "arts7/dof.h", *dof.PORTS["arts7/dof.h"])
            fields = section(header, "    i32 type_", "\n};")
            trial = "\n".join([
                rotate.generate(asm), method(vectors, "void Vector3::Dot("),
                method(op, "u32 Vector3::Equal("), method(op, "void Matrix34::ScaleAbs("),
                method(op, "void Matrix34::ScaleFullAbs("), SAMPLE.replace("@FIELDS@", fields),
                unit[unit.index("namespace {"):], CHECKS,
            ])
            (stage / "dof.cpp").write_text(unit)
            shutil.copy(CODE / "arts7/dof.cpp", stage / "arts7/dof.cpp")
            run_fixture(stage, "motion", trial, ("dof.cpp", "arts7/dof.cpp"))

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_landing(self):
        asm = (CODE / "game.asm").read_text()
        unit = contacts.generate(asm)
        vectors = (CODE / "vector7/vector3.cpp").read_text()
        matrices = body_matrix.generate(asm)
        deps = physics.generate(asm)
        # Keep the numerical and intersection code intact. Use a fixed simulation
        # step and synthetic node/material containers from the joint fixture.
        sample = BODY_SAMPLE.replace("@MATH@", "")
        sample = sample.replace(section(sample, "static int rotations;", "struct Clock"), "")
        sample = sample.replace(section(sample, "    int matrixCalls", "    @Joint3Dof@"), "")
        dynamics = joints.generate(asm)[len(joints.HEADERS):] + matrices[matrices.index("void CrossProdMatrix("):]
        for cls in ("asAero", "asInertialCS", "Joint3Dof"):
            sample = sample.replace(f"@{cls}@", declarations(dynamics, cls))
        edges = bound_edges.generate(asm)
        trial = "\n".join([
            "#include <vector>\n#include <new>\n#include <algorithm>",
            sample, rotate.generate(asm), math_source(asm), bounds.generate(asm),
            method(vectors, "void Vector3::Dot("), method(vectors, "void Vector3::Dot3x3("),
            method(views.generate(asm), "f32 Vector3::InvMag()"),
            method(effects.generate(asm), "void Matrix34::Rotate("),
            method(hud_init.generate(asm), "Matrix34 Matrix34::Inverse()"),
            method((CODE / "mmdyna/bndtmpl.cpp").read_text(), "i32 mmBoundTemplate::LineSphere("),
            section(deps, "i32 mmBoundTemplate::MaxPerBucket", "void mmViewCS::Update()"),
            method(deps, "mmBoundTemplate::mmBoundTemplate()"),
            method(deps, "void mmIntersection::InitTransformedSphere("),
            method(bound_loader.generate(asm), "mmPolygon::mmPolygon()"),
            section(cells.generate(asm), "i32 SegVSph {}", "asPortalCell* asRenderWeb::GetStartCell("),
            CONTACT[CONTACT.index("struct agiPhysParameters"):], dynamics, solver.generate(asm),
            edges[edges.index("static_assert("):], unit[unit.index("static_assert("):],
            impact.generate(asm)[len(impact.HEADERS):], LANDING,
        ])
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            patch_header(stage, "mmdyna/isect.h", *contacts.PORTS["mmdyna/isect.h"])
            patch_header(stage, "mmdyna/poly.h", "e31161e98b3c7619027e1fba1b9c7d86b6ebbe68a78910d014736c496a4cbf9a",
                         lambda text: text.replace("class mmPolygon\n{", "class mmPolygon\n{\n    friend class mmBoundTemplate;"))
            run_fixture(stage, "landing", trial)


SAMPLE = r'''
#include <cassert>
constexpr int NODE_FLAG_2 = 2;
struct Clock { f32 GetUpdateDelta() const { return 0.25f; } } timer;
auto Sim() { return &timer; }
struct asNode {
    int flags = 3, resets = 0;
    void ClearNodeFlag(int f) { flags &= ~f; }
    void Reset() { ++resets; }
};
struct asLinearCS : asNode {
    Matrix34 Matrix {IDENTITY};
    int updates = 0;
    void Update() { ++updates; }
};
struct asDofCS : asLinearCS {
    asDofCS();
    void Update();
    void Reset();
    @FIELDS@
};
static_assert(sizeof(asDofCS) == sizeof(asLinearCS) + 0x70);
'''


CHECKS = r'''
int main()
{
    asDofCS node;
    assert(node.flags == 1 && node.type_ == rotateAxis && node.mode_ == bounce);
    assert(node.axis_ == Vector3(1,0,0) && node.next_mode_ == stop);
    assert(node.minimum_ == -1e6f && node.maximum_ == 1e6f);
    assert(node.previous_value_ == 41172 && node.previous_offset_.z == 93781.5f);
    node.value_ = 0x1.921fb6p+0f;
    node.offset_ = {2,3,4};
    node.origin_ = {0,1,0};
    node.Update();
    assert((node.origin_ ^ node.Matrix).Equal(node.offset_ + node.origin_, 1e-5f));
    assert(node.Matrix.m1.Equal({0,0,1}, 1e-5f));
    node.type_ = scaleAxis;
    node.Reset();
    assert(node.value_ == 1 && node.resets == 1 && node.previous_value_ == -1);
    node.axis_ = {1,0,-2};
    node.value_ = 2;
    node.origin_ = {1,0,1};
    node.Update();
    assert(node.Matrix.m0 == Vector3(2,0,0) && node.Matrix.m1 == Vector3(0,1,0));
    assert(node.Matrix.m2 == Vector3(0,0,-4));
    assert((node.origin_ ^ node.Matrix) == node.origin_ + node.offset_);
    node.type_ = translateAxis;
    node.Reset();
    node.value_ = 0.75f;
    node.maximum_ = 1;
    node.minimum_ = 0;
    node.delta_ = 2;
    node.delay_ = 0.5f;
    node.Update();
    assert(node.delta_ == -2 && node.value_ == 1 && node.wait_ == 0.5f);
    assert(node.Matrix.m3 == Vector3(3,3,2));
    node.Update();
    node.Update();
    assert(node.wait_ == 0 && node.value_ == 1 && node.updates == 5);
    node.Update();
    assert(node.value_ == 0.5f);
    node.mode_ = loop;
    node.delta_ = -15;
    node.delay_ = 0;
    node.Update();
    assert(node.value_ == 0.75f && node.delta_ == -15);
    node.delta_ = 14;
    node.Update();
    assert(node.value_ == 0.25f);
    node.mode_ = stop;
    node.clamp_ = 0;
    node.Update();
    assert(node.value_ == 3.75f && !node.delta_);
    node.mode_ = approachGoal;
    node.next_mode_ = loop;
    node.delta_ = 4;
    node.goal_ = 2;
    node.Update();
    assert(node.value_ == 2.75f);
    node.Update();
    assert(!node.delta_ && node.mode_ == loop && node.value_ == 2);
    node.amplitude_ = 1;
    node.frequency_ = 2;
    node.Update();
    assert(node.value_ == 2 && node.phase_ == 0.5f && node.Matrix.m3.Equal({5,3,-2}, 1e-5f));
    node.Update();
    assert(node.phase_ == 1 && node.Matrix.m3.Equal({4,3,0}, 1e-5f));
    assert(wrapDof(-1,0,1) == 1 && wrapDof(2,0,1) == 0);
    assert(wrapDof(10,1,1) == 1 && wrapDof(3,1,-1) == 3);
}
'''


LANDING = r"""
void Warningf(const char*, ...) { assert(false); }

int main()
{
    alignas(mmBoundTemplate) u8 storage[2][sizeof(mmBoundTemplate)];
    auto& shape = *new (storage[0]) mmBoundTemplate();
    auto& room = *new (storage[1]) mmBoundTemplate();
    mmBoundTemplate* rooms[] {&room};
    Vector3 corners[] {{1,0,1}, {1,0,-1}, {-1,0,-1}, {-1,0,1}};
    mmPolygon faces[2];
    auto& floor = faces[1];
    floor.PlaneN = {0,1,0};
    floor.PlaneD = 0;
    floor.Flags = 6;
    floor.MtlIndex = 0;
    for (int i = 0; i < 4; ++i) floor.VertIndices[i] = i;
    floor.PlaneEdges[0] = {-1,0,-1};
    floor.PlaneEdges[1] = {0,1,-1};
    floor.PlaneEdges[2] = {1,0,-1};
    floor.PlaneEdges[3] = {0,-1,-1};
    u16 visits[2] {};
    u8 enabled[2] {};
    room.NumVerts = 4;
    room.Verts = corners;
    room.NumPolys = 1;
    room.Polygons = faces;
    room.RadiusSqr = 2;
    room.field_70 = visits;
    room.field_74 = enabled;
    Vector3 ends[] {{0,0.25f,0}, {0,-0.25f,0}};
    u32 start = 0, end = 1;
    Vector3 n {0,1,0};
    f32 distance = 0;
    shape.NumHotVerts2 = 2;
    shape.HotVerts = ends;
    shape.NumEdges = 1;
    shape.EdgeVerts1 = &start;
    shape.EdgeVerts2 = &end;
    shape.EdgePlaneNs = &n;
    shape.EdgePlaneDs = &distance;
    shape.Radius = 0.25f;
    mmEdgeBodyIsect edges[2];
    mmIntersection hits[2];

    // The free body travels for two steps, crosses the floor and is pushed
    // back to the surface. With no external forces its momentum stays zero.
    for (int i = 1; i <= 32; ++i)
    {
        const f32 speed = i / 32.0f;
        asInertialCS motion;
        asBound body {0, &motion};
        motion.LinearVelocity = {0,-speed,0};
        motion.LinearMomentum = motion.LinearVelocity * motion.Mass;
        motion.Matrix.m3.y = 0.25f + speed * 0.375f;
        motion.World = motion.Matrix;
        auto query = [&] { return shape.CollideTerrains(rooms, motion.Matrix, edges, 2, 1); };
        assert(!query());
        motion.Update();
        motion.World = motion.Matrix;
        assert(!query());
        motion.Update();
        motion.World = motion.Matrix;
        assert(query() == 1 && (enabled[1] & 1));
        assert(FindIntersections(hits, 2, &body, nullptr, &shape, &room, edges, 1, nullptr, 0) == 1);
        assert(hits[0].HitPoly == &floor && hits[0].Normal == Vector3(0,1,0));
        assert(hits[0].field_78 == speed * 0.125f && hits[0].Position.y == -speed * 0.0625f);
        body.Impact(hits, nullptr, 0, 0, 0);
        assert(motion.LinearImpulse.y == speed * motion.Mass && motion.NumImpulses == 1);
        assert(motion.LinearPush.y == speed * 0.125f);
        motion.Update();
        assert(motion.Matrix.m3.y == 0.25f && motion.LinearVelocity == Vector3());
        assert(motion.LinearMomentum == Vector3() && motion.AngularMomentum == Vector3());
        motion.Update();
        assert(motion.Matrix.m3.y == 0.25f && !motion.NumImpulses && motion.LinearPush == Vector3());
    }

    // Repeat against a second moving body with equal mass. The collision
    // shares the penetration correction and conserves total momentum.
    for (int i = 1; i <= 32; ++i)
    {
        const f32 step = i / 32.0f;
        asInertialCS first, second;
        asBound moving {0, &first}, platform {0, &second};
        first.Matrix.m3.y = 0.125f;
        first.World = first.Matrix;
        first.LinearVelocity.y = -3 * step;
        second.LinearVelocity.y = step;
        first.LinearMomentum = first.LinearVelocity * first.Mass;
        second.LinearMomentum = second.LinearVelocity * second.Mass;
        const Vector3 before = first.LinearMomentum + second.LinearMomentum;
        Matrix34 relative;
        relative.Dot(first.Matrix, second.Matrix.FastInverse());
        const int crossings = shape.Collide(&room, relative, first.Matrix, second.Matrix, edges,
                                            2, 0, &first, &second, nullptr, nullptr);
        assert(crossings == 1);
        assert(FindIntersections(hits, 2, &moving, &platform, &shape, &room, edges, 1, nullptr, 0) == 1);
        assert(hits[0].Normal == Vector3(0,1,0) && hits[0].field_78 == 0.125f);
        moving.Impact(hits, &platform, 0, 0, 0);
        assert(first.LinearImpulse == -second.LinearImpulse);
        assert(first.LinearPush == Vector3(0,0.0625f,0) && second.LinearPush == -first.LinearPush);
        first.Update();
        second.Update();
        assert(first.LinearVelocity.y == -step && second.LinearVelocity.y == -step);
        assert(first.LinearMomentum + second.LinearMomentum == before);
        assert(first.Matrix.m3.y - second.Matrix.m3.y == 0.25f);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
