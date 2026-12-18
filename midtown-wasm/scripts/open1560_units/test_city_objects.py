"""Offline probes for city visibility, mesh grouping, shadows and breakable object geometry."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import cells, city_objects, rotate, views
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import cells, city_objects, rotate, views
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "city_objects"


class CityObjectTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "city object assembly"):
            city_objects.generate("")
        with self.assertRaisesRegex(ValueError, "mmBangerDataManager layout"):
            city_objects.PORTS["mmbangers/data.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_host(self):
        asm = (CODE / "game.asm").read_text()
        unit = city_objects.generate(asm)
        math = cells.generate(asm)
        # Compile the complete unit and active-object source against the
        # real declarations. The fixture records only external dependencies
        # (mesh lookup, bounds, errors) while exercising the same method bodies.
        trial = [section(unit, "#include", "static_assert("), PRELUDE, rotate.generate(asm)]
        trial += [method(math, function) for function in ("double cellDot(", "f32 sqrtf_faster(", "f32 Vector3::Mag()")]
        trial += [method(unit, function) for function in (
            "f32 Vector3::Dist(", "i16 cityRoomFlags(", "i32 terrainLod(", "i32 bangerLod(",
            "std::string breakableGroup(", "f32 baseRadius(", "Matrix44 planarShadow(")]
        trial += [method(unit, function).replace("agiMeshSet", "SampleMesh") for function in (
            "u8* encodeWaterSlide(", "void slideWater(", "agiMeshSet* cellBoundsMesh(")]
        trial.append(method(unit, "i32 mmInstance::GetMeshSetSet(").replace(
            "mmInstance::GetMeshSetSet", "MeshProbe::load").replace("mmBoundTemplate::", "SampleBound::").replace(
            "::GetMeshSet(", "loadMesh(").replace("arts_strdup(", "strdup(").replace(
            "RegisterProblem(", "report(").replace("Abortf(", "overflow("))
        trial.append(method(unit, "i32 DLPTemplate::GetCentroid(").replace("DLPTemplate::", "Geometry::"))
        trial.append(method(unit, "i32 mmBangerData::InitPhysics(").replace(
            "mmBangerData::", "Breakable::").replace("Rc<DLPTemplate>", "Geometry*").replace(
            "GetDLPTemplate(name)", "input").replace("Errorf(", "report("))
        trial.append(CHECKS)

        SCRATCH.mkdir(mode=0o700, exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name, (pin, patch) in {**city_objects.PORTS, "agi/dlptmpl.h": views.PORTS["agi/dlptmpl.h"]}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                path = stage / name
                self.assertTrue(path.is_symlink())
                private = path.with_suffix(".private")
                private.write_text(patch(raw.decode()))
                private.replace(path)
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off", "-Wno-invalid-offsetof",
                       "-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                       "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)",
                       "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cfloat",
                       "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp, "-I" + str(PORT),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=35)
            (stage / "objects.cpp").write_text(unit)
            for source in city_objects.SOURCES:
                shutil.copy(CODE / source, stage / source)
            subprocess.run(command + ["-fsyntax-only", "objects.cpp", *city_objects.SOURCES], **opts)
            (stage / "fixture.cpp").write_text("\n".join(trial))
            subprocess.run(command + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                      "-fsanitize=undefined", "-fno-sanitize-recover=all", "fixture.cpp", "-o", "test"], **opts)
            subprocess.run([str(stage / "test")], cwd=temp, check=True, timeout=5)


PRELUDE = r'''
#include "vector7/algmath.h"
#include "vector7/const.h"
#include "vector7/matrix44.h"
#include <cassert>
#include <cmath>
#include <map>
#include <vector>
#include <string_view>

struct SampleMesh
{
    Vector3* Vertices {};
    u16* SurfaceIndices {};
    u8* TextureIndices {};
    u16* VertexIndices {};
    Vector2* TexCoords {};
    u32 SurfaceCount {}, IndicesCount {}, AdjunctCount {}, VertexCount {};
    int refs = 1, locks = 0;
    void AddRef() { ++refs; }
    void MakeResident() { ++locks; }
    void UnlockAndFree() { --locks; }
};

struct Lookup
{
    std::map<std::string, void*> values;
    usize Size() { return values.size(); }
    void* Access(const char* key) { return values.count(key) ? values.at(key) : nullptr; }
    void Insert(const char* key, void* value) { values[key] = value; }
    void Kill() { values.clear(); }
} mmMeshSetsByName, mmMissingMeshSets;

struct SampleBound
{
    static inline std::string name, part;
    static inline bool absent;
    static inline i32 boxes;
    SampleBound* release() { return absent ? nullptr : this; }
    static SampleBound& GetBoundTemplate(const char* base, const char* suffix, Vector3*, int a, int b, int c, int d, int e)
    {
        assert(a && !b && !c && !d && e);
        name = base;
        part = suffix ? suffix : "";
        static SampleBound bound;
        return bound;
    }
    static SampleBound* MakeBox(char* base, char*, i32 count, Vector3* vertices, Vector3* offset)
    {
        assert(name == base && count == 4 && vertices && !offset);
        static SampleBound box;
        ++boxes;
        return &box;
    }
};

std::map<std::string, SampleMesh*> available;
std::vector<std::string> groups;
i32 failures {}, capacityErrors {};
void report(const char*, ...) { ++failures; }
void overflow(const char*) { ++capacityErrors; }
Vector3 center {};
SampleMesh* loadMesh(const char*, const char* group, Vector3* offset, i32 flags)
{
    assert(offset == &center && (flags & MESH_SET_PLANES));
    groups.push_back(group);
    return available[group];
}

struct MeshProbe
{
    static constexpr i32 MaxMeshSetSets = 4;
    struct Slot { SampleMesh* Meshes[4]; SampleBound* Bound; };
    Slot MeshSetTable[MaxMeshSetSets] {};
    i32 MeshSetSetCount {};
    char* MeshSetNames[MaxMeshSetSets] {};
    i32 load(const char*, i32, const char*, Vector3*);
    ~MeshProbe() { for (auto* s : MeshSetNames) std::free(s); }
};

struct Geometry
{
    std::string group;
    Vector3 low {0,0,0}, high {2,4,0};
    bool GroupExists(const char* name) { return name == group; }
    bool BoundBox(Vector3& a, Vector3& b, const char* name)
    {
        if (name != group) return false;
        a = low;
        b = high;
        return true;
    }
    i32 GetCentroid(Vector3&, const char*);
};

struct Breakable
{
    Geometry* input;
    Vector3 CG {}, Size {}, GlowOffset {};
    f32 Mass {}, ImpulseLimit2 {};
    i32 TexNumber {};
    struct { i32 TexFrameStart {}, TexFrameEnd {}; } BirthRule;
    i32 InitPhysics(char*, char*);
};
'''

CHECKS = r'''
int main()
{
    MathSpeed = 0;
    assert(Vector3(3,4,0).Dist(Vector3(0,0,0)) == 5);
    const f32 ranges[] {200, 100};
    assert(terrainLod(201, ranges) == 0);
    assert(terrainLod(200, ranges) == 1 && terrainLod(100, ranges) == 2);
    assert(bangerLod(1, true, 1) == 2 && bangerLod(2, true, 2) == 3 && bangerLod(1, false, 2) == 1);
    assert(cityRoomFlags(5, 0, true) == 0xa0 && cityRoomFlags(5, 0, false) == 0);
    assert(cityRoomFlags(36, 0, true) == 0x60 && cityRoomFlags(646, 0, true) == 0x20);
    assert(cityRoomFlags(1379, 0x14, true) == 0x174 && cityRoomFlags(200, 0, true) == 0);
    assert(breakableGroup("BREAK_HEAD_H") == "BREAK_HEAD");
    assert(breakableGroup("BREAK01") == "BREAK01" && breakableGroup("BRAKE_L").empty());
    Geometry geo {"BREAK1_M"};
    Breakable piece {&geo};
    char name[] = "sign", part[] = "BREAK1";
    assert(piece.InitPhysics(name, part) && piece.CG.x == 1 && piece.CG.y == 2);
    assert(std::abs(piece.Size.z - 0.1f) < 1e-6f && piece.Mass == 80 && piece.ImpulseLimit2 == 80000000);
    assert(piece.GlowOffset.y == -2 && piece.BirthRule.TexFrameStart == 4 && piece.TexNumber == 3);
    Breakable missing {&geo};
    assert(!missing.InitPhysics(name, nullptr) && missing.Mass == 12.5f && missing.CG.y == 0.25f);
    Vector3 points[] {{0,0,0},{3,3,4},{30,4,40},{1,0,0}};
    assert(baseRadius(points, 4, Vector3(0,0,0)) == 5 && baseRadius(nullptr, 4, center) == 0);
    const auto projection = planarShadow({0,1,0,-2}, {2,4,1});
    Vector4 projected = Vector4(5,6,3,1) ^ projection;
    assert(projected.w == 4 && projected.y / projected.w == 2 && projected.x / projected.w == 3);

    u16 faces[] {0,2,1,0, 2,1,0,3, 4,5,6,0};
    u8 textures[] {1,1,2};
    u16 index[] {3,2,1,0};
    Vector2 uv[4] {};
    SampleMesh mesh {points, faces, textures, index, uv, 3,12,7,4};
    u8* slide = encodeWaterSlide(mesh, 1);
    assert(slide && slide[0] == 4 && !slide[1] && !slide[2] && slide[3] == 1 && slide[5] == 1);
    slideWater(mesh, slide, 5);
    assert(std::abs(uv[0].x + 0.4f) < 1e-6f && std::abs(uv[1].x - 2.5f) < 1e-6f);
    delete[] slide;
    faces[0] = 7;
    assert(!encodeWaterSlide(mesh, 1));
    faces[0] = 300;
    mesh.AdjunctCount = 301;
    assert(!encodeWaterSlide(mesh, 1));
    faces[0] = 0;
    SampleMesh other, *meshes[8] {};
    meshes[6] = &other;
    assert(cellBoundsMesh(meshes) == &other);
    meshes[7] = &mesh;
    assert(cellBoundsMesh(meshes) == &mesh);
    meshes[2] = &other;
    assert(cellBoundsMesh(meshes) == &other);

    MeshProbe catalog;
    available["M"] = &mesh;
    SampleBound::absent = true;
    assert(catalog.load("sign", 7, nullptr, &center) == 1);
    assert(groups == std::vector<std::string>({"H", "M", "L", "VL"}));
    assert(mesh.refs == 3 && !mesh.locks && SampleBound::boxes == 1 && SampleBound::name == "sign_bnd");
    assert(catalog.MeshSetTable[0].Meshes[1] == &mesh && catalog.MeshSetTable[0].Meshes[3] == &mesh);
    groups.clear();
    assert(catalog.load("sign", 7, nullptr, &center) == 1 && groups.empty());
    available.clear();
    assert(catalog.load("sign", MESH_SET_NO_BOUND, "GLOW", &center) == 0);
    assert(catalog.MeshSetSetCount == 2 && !catalog.MeshSetNames[1]);
    groups.clear();
    assert(!catalog.load("sign", MESH_SET_NO_BOUND, "GLOW", &center) && groups.empty());
    available["BREAK1"] = &mesh;
    SampleBound::absent = false;
    assert(catalog.load("sign", MESH_SET_BREAKABLE, "BREAK1", &center) == 3);
    assert(groups == std::vector<std::string>({"BREAK1_H", "BREAK1", "BREAK1_M", "BREAK1_L", "BREAK1_VL"}));
    assert(SampleBound::name == "sign_break_bnd" && SampleBound::part == "BREAK1");
    assert(!std::strcmp(catalog.MeshSetNames[2], "sign_BREAK1"));
    available["L"] = &other;
    assert(catalog.load("post", MESH_SET_NO_BOUND, nullptr, &center) == 4 && other.refs == 3);
    assert(!catalog.MeshSetTable[3].Bound && !catalog.load("excess", 7, nullptr, &center));
    assert(capacityErrors == 1 && catalog.load("sign", 7, nullptr, &center) == 1);
    MeshProbe next;
    assert(next.load("post", MESH_SET_NO_BOUND, nullptr, &center) == 1);
}
'''

if __name__ == "__main__":
    unittest.main()
