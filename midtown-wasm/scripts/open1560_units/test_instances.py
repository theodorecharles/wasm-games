"""Offline checks of Open1560 instance registration, positions and flags."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_units import cells, instances, rotate, views
from open1560_units.test_cells import CODE, ROOT, method

if __package__:
    from .test_paths import TEST_ROOT
else:
    from test_paths import TEST_ROOT

SCRATCH = TEST_ROOT / "instances"


class InstanceTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "instance assembly"):
            instances.generate("")
        with self.assertRaisesRegex(ValueError, "facade instance layout"):
            instances.PORTS["mmcity/inst.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 sources")
    def test_instances(self):
        assembly = (CODE / "game.asm").read_text()
        source = instances.generate(assembly)
        # Also compile the complete unit against the pinned declarations.
        # Select only the pure methods for the host test, observing callbacks
        # to the renderer and the mesh cache without linking the game.
        vectors = cells.generate(assembly)
        trial = source[:source.index("static_assert(")] + rotate.generate(assembly) + "\n"
        trial += method(vectors, "double cellDot(")
        trial += method(vectors, "f32 sqrtf_faster(")
        trial += method(vectors, "f32 Vector3::Mag()")
        trial += method(views.generate(assembly), "f32 Vector3::InvMag()")
        trial += method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot3x3(")
        trial += HARNESS
        trial += method(source, "i32 GetPolyInfo(").replace("agiMeshSet*", "SampleMesh*")
        trial += method(source, "f32 mmFacadeQuad::DoubleArea(").replace(
            "mmFacadeQuad::DoubleArea(agiMeshSet*", "doubleArea(SampleMesh*")
        quad = source[source.index("// __ftol"):source.index("i32 mmFacadeInstance::InitFacade")]
        trial += "namespace {\n" + quad.replace("mmFacadeQuad", "SampleQuad").replace(
            "agiMeshSet", "SampleMesh").replace("agiMeshLighter", "SampleLighter")
        trial += method(source, "void mmYInstance::FromMatrix(").replace("mmYInstance::", "Yaw::")
        trial += method(source, "Matrix34& mmYInstance::ToMatrix(").replace("mmYInstance::", "Yaw::")
        block = source[source.index("constexpr i32 facadeFlags"):source.index("f32 mmFacadeQuad::DoubleArea")]
        trial += "namespace {\n" + block.replace("mmInstance& instance", "Probe& instance").replace(
            "mmMatrixInstance::Init(", "Probe::matrix(").replace(
            "mmBuildingInstance::Init(", "Probe::building(").replace(
            "mmShearInstance::Init(", "Probe::shear(").replace(
            "RegisterProblem(", "recordProblem(").replace("YAXIS", "Vector3(0,1,0)")
        trial += CHECKS
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            tmp = Path(tmp)
            (tmp / "mmcity").mkdir()
            for header in ("cullcity.h", "heap.h", "instchn.h", "renderweb.h", "portal.h", "sky.h"):
                shutil.copyfile(CODE / "mmcity" / header, tmp / "mmcity" / header)
            for path, (digest, change) in instances.PORTS.items():
                raw = (CODE / path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (tmp / path).write_text(change(raw.decode("utf-8")))
            (tmp / "data7").mkdir()
            callback = (CODE / "data7/callback.h").read_text()
            (tmp / "data7/callback.h").write_text(callback.replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                        "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cstring",
                        "-include", str(CODE / "arts_pch.h"), "-I.", "-I" + str(CODE),
                        "-I" + str(CODE / "data7"), "-I" + str(CODE / "mmcity"),
                        "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                        "-ffunction-sections", "-Wl,--gc-sections", "-x", "c++", "-"]
            for unit, options in ((source, ["-fsyntax-only"]), (trial, ["-o", "test"])):
                subprocess.run(compiler + options, env=dict(os.environ, TMPDIR=str(tmp)),
                               cwd=tmp, input=unit, text=True, check=True, timeout=25)
            subprocess.run([str(tmp / "test")], cwd=tmp, check=True, timeout=5)


HARNESS = r'''
#include <cassert>
#include <string>
#include <vector>
struct SampleMesh {
    Vector3* Vertices;
    u16* VertexIndices;
    u16* SurfaceIndices;
    u32 IndicesCount;
    i32 Resident;
    Vector2* TexCoords {};
    Vector4* Planes {};
    u32* Colors {};
    Vector3 lastVertices[4];
    Vector2 lastUV[4];
    i32 page = 0, unlocks = 0, calls = 0, code = 0;
    u32 lastColor = 0;
    bool LockIfResident() { return Resident > 1; }
    void Unlock() { ++unlocks; }
    void PageIn() { ++page; }
    int Geometry(u32 flag, Vector3* vertices, Vector4* planes)
    {
        assert(flag == MESH_DRAW_CLIP && planes == Planes);
        std::copy_n(vertices, 4, lastVertices);
        return code;
    }
    void FirstPass(u32* colors, Vector2* tex, u32 color)
    {
        ++calls;
        assert(color ? colors == Colors : colors[0] == 123);
        std::copy_n(tex, 4, lastUV);
        lastColor = color;
    }
};
using SampleLighter = void(*)(u8*, u32*, u32*, SampleMesh*);
struct SampleQuad {
    i16 FixedUV[4][2];
    f32 ClipY, ClipZ;
    SampleQuad(SampleMesh*, f32, f32);
    void DrawLit(SampleLighter, SampleMesh*);
};
struct Yaw {
    Vector3 Position;
    Vector2 Rotation;
    f32 Scale;
    void FromMatrix(const Matrix34&);
    Matrix34& ToMatrix(Matrix34&);
};
i32 problems = 0;
void recordProblem(const char*, const char*, const char*) { ++problems; }
struct Probe {
    i32 MeshIndex = 0;
    std::vector<std::string> parts;
    std::string available;
    Matrix34 transform;
    void InitMeshes(char*, i32 flags, const char* part, Vector3* offset)
    {
        parts.emplace_back(part ? part : "");
        MeshIndex = parts.back() == available ? 1 : 0;
        if (offset)
        {
            assert(flags == 0x41);
            *offset = {42,42,42};
        }
        else
            assert(flags == (part ? 0x47 : 0));
    }
    void AddMeshes(char*, i32 flags, const char* part, Vector3*)
    {
        assert(flags == 0x47);
        parts.emplace_back(part);
    }
    void FromMatrix(const Matrix34& m) { transform = m; }
    f32 Scale = 0;
    i32 matrix(char*, Vector3&, Vector3&, Vector3&, i32, char*);
    i32 shear(char*, Vector3&, Vector3&, f32, i32, char*);
    i32 building(char*, Vector3&, Vector3&, Vector3&);
};
'''


CHECKS = r'''
int main()
{
    char name[] = "synthetic";
    char part[] = "TOP";
    Vector3 a {1,5,2}, b {4,1,2}, c {1,5,9}, offset {3,2,1};
    Probe p;
    p.available = "BLDG";
    assert(p.shear(name, a, b, 2, 0, nullptr));
    assert((p.parts == std::vector<std::string>{"","FACADE","BLDG"}));
    assert(p.transform.m0 == Vector3(1.5f,-2,0));
    assert(p.transform.m3 == a);
    assert(p.Scale == 2.5f);
    Matrix34 m;
    MatrixFromPoints(m, a, b, 2);
    assert(m.m3 == Vector3(1,1,2));
    assert(m.m0 == p.transform.m0);
    Yaw yaw;
    yaw.FromMatrix(m);
    Matrix34 yawOnly;
    assert(&yaw.ToMatrix(yawOnly) == &yawOnly);
    assert(yawOnly.m3 == m.m3 && yawOnly.m0 == Vector3(1.5f,0,0));
    assert(std::fabs(yawOnly.m2.z - 1.0f) < 1e-6f);
    p.parts.clear();
    assert(!p.building(name, a, b, c) && problems == 1);
    assert((p.parts == std::vector<std::string>{"FACADE"}));
    p.parts.clear();
    p.available = "FACADE";
    assert(p.building(name, a, b, c));
    assert((p.parts == std::vector<std::string>{"FACADE","GRND"}));
    assert(p.transform.m0 == b - a && p.transform.m2 == c - a && p.Scale == 7);
    p.available = "TOP";
    assert(p.matrix(name, a, c, offset, 0, part));
    assert(offset == Vector3(3,2,1));
    assert(p.transform.m3 == Vector3(0,7,5));
    assert(p.transform.m2 == Vector3(-1,0,0));
    assert(!p.shear(name, a, b, 2, 0, nullptr) && problems == 2);
    Vector3 verts[] = {{1,1,2},{1,1,4},{1,4,2}};
    u16 order[] = {0,1,2};
    u16 surfaces[] = {1,2,3,4, 1,2,3,0};
    SampleMesh mesh {verts, order, surfaces, 8, 2};
    assert(doubleArea(&mesh) == 6);
    std::swap(order[0], order[1]);
    assert(doubleArea(&mesh) == -6);
    assert(GetPolyInfo(&mesh) == 3);
    mesh.Resident = 1;
    assert(!GetPolyInfo(&mesh) && !GetPolyInfo(static_cast<SampleMesh*>(nullptr)));
    assert(fixedFacadeCoordinate(-1.25f) == -320);
    assert(fixedFacadeCoordinate(128.5f) == -32640);
    Vector3 wall[] = {{0,0,0},{0,0,4},{0,4,4},{0,4,0}};
    Vector2 uv[] = {{0,0},{1,-1},{2,0},{1,1}};
    u16 indices[] = {0,1,2,3};
    SampleMesh face {wall, indices, surfaces, 4, 2, uv};
    SampleQuad clipped(&face, 2, 1);
    clipped.DrawLit(nullptr, &face);
    assert(face.unlocks == 1 && face.calls == 1 && face.lastColor == 0xffffffffu);
    assert(wall[0] == Vector3(0,0,0) && uv[0].x == 0 && uv[0].y == 0);
    for (int i = 0; i < 4; ++i)
    {
        const auto& vertex = face.lastVertices[i];
        assert(vertex.y == std::max(wall[i].y, 2.f) && vertex.z == std::max(wall[i].z, 1.f));
        assert(face.lastUV[i].x == (vertex.y + vertex.z) / 4);
        assert(face.lastUV[i].y == (vertex.y - vertex.z) / 4);
    }
    clipped.DrawLit([](u8* codes, u32* out, u32* colors, SampleMesh* mesh){
        assert(codes == nullptr && colors == mesh->Colors);
        out[0] = 123;
    }, &face);
    assert(face.unlocks == 2 && face.calls == 2 && face.lastColor == 0);
    face.code = 256;
    clipped.DrawLit(nullptr, &face);
    assert(face.unlocks == 3 && face.calls == 2);
    face.Resident = 1;
    clipped.DrawLit(nullptr, &face);
    assert(face.page == 1 && face.unlocks == 3 && face.calls == 2);
}
'''


if __name__ == "__main__":
    unittest.main()
