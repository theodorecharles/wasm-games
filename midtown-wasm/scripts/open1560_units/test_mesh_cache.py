"""Synthetic native checks using the local pinned Open1560 headers."""
import os
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import cells, portals, render_web, rotate, views
    from .mesh_cache import PORTS, _PAYLOAD, generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import cells, portals, render_web, rotate, views
    from mesh_cache import PORTS, _PAYLOAD, generate
    from test_paths import ENGINE_ROOT, TEST_ROOT

PORT = Path(views.__file__).resolve().parents[2] / "games/midtown-madness/port"
CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "mesh_cache"


class MeshCacheTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "mesh cache assembly"):
            generate("GetMeshSet PROC PUBLIC")
        for _, patch in PORTS.values():
            with self.assertRaisesRegex(ValueError, "mesh source"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned source and C++")
    def test_environment_and_loader(self):
        assembly = (CODE / "game.asm").read_text()
        cpp = '#undef arts_strtok\n#include "wasm_strings.h"\n' + generate(assembly)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "test"
            stage = Path(tmp)
            for unit, name in ((views, "agi/dlptmpl.h"), (portals, "agiworld/texsheet.h"),
                               (render_web, "agiworld/meshset.h")):
                original = (CODE / name).read_bytes()
                digest, patch = unit.PORTS[name]
                self.assertEqual(digest, sha256(original).hexdigest())
                (stage / name).parent.mkdir(exist_ok=True)
                (stage / name).write_text(patch(original.decode()))
            callback = (CODE / "data7/callback.h").read_bytes()
            self.assertEqual(sha256(callback).hexdigest(), "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f")
            (stage / "data7").mkdir()
            (stage / "data7/callback.h").write_text(callback.decode().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            shutil.copy(CODE / "data7/ipc.h", stage / "data7")
            for name, (digest, patch) in PORTS.items():
                if name.endswith(".h"):
                    raw = (CODE / name).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), digest)
                    (stage / name).write_text(patch(raw.decode()))
            for name in ("agiworld/getmesh.h", "agiworld/meshrend.h"):
                shutil.copy(CODE / name, stage / name)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-D__wasm__", "-D_alloca=alloca",
                        "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + str(PORT), "-I" + str(stage), "-I" + str(CODE),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-fdata-sections", "-x", "c++", "-"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-c", "-o", str(run) + ".o"], input=cpp, **opts)
            for name, (digest, patch) in PORTS.items():
                if name.endswith(".h"):
                    continue
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                transformed = patch(raw.decode())
                self.assertNotIn("u8 i = 1; i <= TextureCount", transformed)
                self.assertNotIn("u8 j = 1; j <= TextureCount", transformed)
                if name == "agiworld/meshload.cpp":
                    self.assertEqual(transformed.count("TextureCount ? Textures[i][1] : nullptr"), 2)
                    self.assertIn("X(Textures[0], (TextureCount + 2) * VariationCount)", transformed)
                    self.assertNotIn("ARTS_ALLOCA(u8, Pager.Size)", transformed)
                if name == "agiworld/meshset.cpp":
                    self.assertIn("Resident.compare_exchange_strong", transformed)
                subprocess.run([*compiler, "-I" + str(CODE / "data7"),
                                "-I" + str(stage / "agiworld"), "-I" + str(CODE / "agiworld"),
                                "-fsyntax-only"], input=transformed, **opts)
            harness = cpp

            def method(body, prefix):
                start = body.index(prefix)
                return body[start:body.index("\n}", start) + 2] + "\n"

            numeric, view = cells.generate(assembly), views.generate(assembly)
            harness += _PAYLOAD + rotate.generate(assembly)
            harness += method(numeric, "double cellDot(") + method(numeric, "f32 sqrtf_faster(")
            harness += method(numeric, "f32 Vector3::Mag()") + method(view, "f32 Vector3::InvMag()")
            harness += view[view.index("f32 QuadCoplanarTolerance"):view.index("namespace {\nbool renderable")]
            subprocess.run([*compiler, "-Wl,--gc-sections", "-o", str(run)], input=harness + CHECKS, **opts)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
#include "agiworld/packnorm.cpp"
void checkHeaders()
{
    const u16 positions[] = {2, 0, 1}, faces[] = {0, 1, 2, 0};
    const u8 slots[] = {1}, normals[] = {0, 197, 1};
    struct Header {
        u32 VertexCount, AdjunctCount, SurfaceCount, IndicesCount, TextureCount, Flags;
        const u16* VertexIndices;
        const u16* SurfaceIndices;
        const u8* TextureIndices;
        const u8* Normals;
    } m {3, 3, 1, 4, 1, MESH_SET_FLAGS_MASK, positions, faces, slots, normals};
    u32 bytes = 0;
    constexpr u32 expected = 48 + 3*12 + 3*(2+1+8+4) + 16 + 1 + 4*2;
    assert(meshPayloadBytes(m, expected, bytes) && bytes == expected);
    assert(!meshPayloadBytes(m, expected-1, bytes));
    assert(meshIndicesValid(m));
    m.VertexCount = 2;
    assert(!meshIndicesValid(m));
    m.VertexCount = 16;
    m.TextureCount = 255;
    assert(meshPayloadBytes(m, ~0u, bytes) && bytes == expected + 254*48 + 13*12 + 8*12);
    m.TextureCount = 0;
    assert(!meshIndicesValid(m));
    m.VertexCount = 16385;
    assert(!meshPayloadBytes(m, ~0u, bytes));
    m.VertexCount = 3;
    m.AdjunctCount = 0xFFFFFFFF;
    assert(!meshPayloadBytes(m, ~0u, bytes));
    m.AdjunctCount = 3;
    m.IndicesCount = 3;
    assert(!meshPayloadBytes(m, ~0u, bytes));
}
void checkQuads()
{
    Vector3 points[4] {{0,0,0},{1,0,0},{1,1,0},{0,1,0}};
    const u16 indices[] {0,1,2,3};
    std::vector<u16> values;
    auto emit = [&](u16 a, u16 b, u16 c, u16 d) { values.insert(values.end(), {a,b,c,d}); };
    emitMeshQuad(points, indices, 1,2,3,0,emit);
    assert((values == std::vector<u16>{2,3,0,1}));
    values.clear();
    emitMeshQuad(points, indices, 0,1,2,2,emit);
    assert((values == std::vector<u16>{0,1,2,0}));
    values.clear();
    points[3].z = 1;
    emitMeshQuad(points, indices, 0,1,2,3,emit);
    assert((values == std::vector<u16>{0,1,2,0,0,2,3,0}));
}
void checkCache()
{
    const Vector3 base {2, 0, 0}, near {2.0008f, 0, 0}, far {2.0012f, 0, 0};
    assert(fitsMesh(meshMagic, base, nullptr) && fitsMesh(meshMagic, base, &near));
    assert(!fitsMesh(meshMagic, base, &far) && !fitsMesh(0, base, nullptr));
    char outer[] = "body", inner[] = "body/wheel";
    {
        MeshNameScope first(outer);
        {
            MeshNameScope second(inner);
            assert(MeshCurrentObject == inner);
        }
        assert(MeshCurrentObject == outer);
    }
    assert(!MeshCurrentObject);
    for (u32 i = 0; i < 198; ++i)
        assert(PackNormal(UnpackNormal[i]) == i);
    assert(meshColor({0.5f, 1, 0.25f, 0.75f}) == 0xBF7FFF3F);
    const MeshAdjunct a {2, 5, {0, 1}, {0, 1, 1}, {1,1,1,1}};
    auto b = a;
    assert(a.matches(b, 7));
    b.texture = 6;
    assert(!a.matches(b, MESH_SET_UV) && a.matches(b, MESH_SET_CPV));
    b = a; b.normal.z = 0;
    assert(!a.matches(b, MESH_SET_NORMAL) && a.matches(b, MESH_SET_UV));
    b = a; b.color.w = 0;
    assert(!a.matches(b, MESH_SET_CPV) && a.matches(b, MESH_SET_NORMAL));
    b = a; ++b.position;
    assert(!a.matches(b, 0));
}
int main()
{
    checkHeaders();
    checkQuads();
    checkCache();
    assert(!MeshBytesPaged && !MeshesPaged && !MeshCurrentObject);
    Matrix34 m;
    m.m0 = {1,2,3}; m.m1 = {3,4,5}; m.m2 = {4,6,7}; m.m3 = {-2,5,0};
    const Vector3 points[] {{0,2,4}, {1,4,8}, {2,8,16}};
    const u16 indices[] {2,0,1};
    const CT poly {0, 3, {1,2,0}, nullptr};
    const CV p {{2,3,4,5}, 0.25f,0.5f,0.25f};
    auto v = environmentPoint(points, indices, poly, p);
    assert(v.x == 1 && v.y == 4.5f && v.z == 9);
    auto uv = environmentUV(m, v);
    assert(uv.x == 48.5f && uv.y == 79);
    const agiScreenVtx primary {7, 3, .25f, .5f, 0x338800FF, 0xA7000000, .25f, .75f};
    const auto single = environmentSingle(primary, uv);
    const auto pair = environmentPair(primary, uv);
    assert(single.tu == uv.x && single.tv == uv.y && single.specular == 0xFFFFFFFF);
    assert(pair.tu1 == .25f && pair.tv1 == .75f && pair.tu2 == uv.x && pair.tv2 == uv.y);
    assert(pair.specular == primary.specular && pair.color == primary.color && pair.w == primary.w);
    assert(single.color == pair.color && single.w == pair.w && single.z == pair.z);
}
"""

if __name__ == "__main__":
    unittest.main()
