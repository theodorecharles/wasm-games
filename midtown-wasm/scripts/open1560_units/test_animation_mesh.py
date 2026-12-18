"""Synthetic Open1560 model and animation tests, using no game assets."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import animation_mesh, mesh_cache, render_web, rotate, skeleton, views
    from .test_cells import math_source, method
    from .test_skeleton import STREAM
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import animation_mesh, mesh_cache, render_web, rotate, skeleton, views
    from test_cells import math_source, method
    from test_skeleton import STREAM
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
PORT = Path(views.__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "animation_mesh"


class AnimationMeshTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "animation mesh assembly"):
            animation_mesh.generate("GetModel PROC PUBLIC")
        for _, patch in animation_mesh.PORTS.values():
            with self.assertRaisesRegex(ValueError, "animation mesh declaration"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_mesh(self):
        assembly = (CODE / "game.asm").read_text()
        source = '#undef arts_strtok\n#include "wasm_strings.h"\n' + animation_mesh.generate(assembly)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            for unit, name in ((animation_mesh, "agiworld/meshmodel.h"), (mesh_cache, "agiworld/getmodel.h"),
                               (render_web, "agiworld/meshset.h"), (skeleton, "agiworld/skeleton.h"),
                               (skeleton, "agiworld/bone.h")):
                digest, patch = unit.PORTS[name]
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).parent.mkdir(exist_ok=True)
                (stage / name).write_text(patch(raw.decode()))
            shutil.copy(CODE / "agiworld/getmesh.h", stage / "agiworld")
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-D__wasm__", "-D_alloca=alloca",
                        "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", "cfloat",
                        "-include", str(CODE / "arts_pch.h"),
                        "-I" + str(PORT), "-I" + str(stage), "-I" + str(CODE),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-fdata-sections", "-x", "c++", "-"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-c", "-o", "model.o"], input=source, **opts)
            # Isolate CPU-side model decoding from texture and display startup.
            # Keep the engine tokenizer and math, using the same in-memory
            # synthetic stream fixture as test_skeleton.
            source = source[:source.index("bool installModelMesh(")] + "}\n"
            for header in ("agi/texlib.h", "agi/pipeline.h", "stream/stream.h"):
                source = source.replace(f'#include "{header}"', "")
            skel = skeleton.generate(assembly).replace('#include "stream/stream.h"', STREAM)
            tokenizer = (CODE / "stream/token.cpp").read_text()
            vector = (CODE / "vector7/vector3.cpp").read_text()
            mesh = (CODE / "agiworld/meshset.cpp").read_text()
            refresh = (CODE / "agi/refresh.cpp").read_text()
            cache = mesh_cache.generate(assembly)
            trial = [
                skel,
                tokenizer[tokenizer.index("Tokenizer::Tokenizer("):],
                source,
                '#include "agiworld/packnorm.cpp"',
                method(vector, "void Vector3::Dot("),
                method(vector, "void Vector3::Dot3x3("),
                method(cache, "u8 PackNormal("),
                method(cache, "void agiMeshSet::EndGfx("),
                mesh[mesh.index("agiMeshSet::agiMeshSet()"):mesh.index("void agiMeshSet::ComputePlaneEquations(")],
                method(refresh, "i32 agiRefreshable::Release("),
                "#define Quitf(...) std::abort()",
                method(refresh, "void agiRefreshable::ValidatePtr("),
                "#undef Quitf",
                math_source(assembly),
                rotate.generate(assembly),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                CHECKS,
            ]
            subprocess.run([*compiler, "-Wl,--gc-sections", "-o", "check"], input="\n".join(trial), **opts)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=6)


CHECKS = r"""
int main()
{
    agiMeshModel model;
    model.Skeleton.BoneCount = 2;
    std::string bytes = "version: 1.06 verts: 3 normals: 2 colors: 1 tex1s: 1 tex2s: 0 tangents: 0 "
        "materials: 1 adjuncts: 3 primitives: 1 matrices: 2 "
        "v 1 0 0 v 0 1 0 v 0 0 1 n 1 0 0 n 0 0 1 c 1 0.5 0 1 t1 0 0 "
        "mtl cloth { primitives: 1 illum: 0 ambient: 0 0 0 diffuse: 1 1 1 specular: 0 0 0 "
        "texture1: cloth texture2: none } "
        "adj 0 0 0 0 0 0 adj 1 1 0 0 0 0 adj 2 0 0 0 0 0 "
        "tri 0 1 2 mtxv 1 2 mtxn 1 1";
    std::vector<agiTexParameters> textures;
    const u32 palette[] = {2, 1, 0xff00ffffu, 0x11ff8000u};
    const std::string binary(reinterpret_cast<const char*>(palette), sizeof(palette));
    Stream input(bytes), variants(binary);
    Tokenizer tokens("triangle", &input);
    assert(readModelMesh(model, tokens, &variants, false, textures));
    assert(!errors);
    assert(textures.size() == 1 && !std::strcmp(textures[0].Name, "CLOTH"));
    assert(model.TextureIndices[0] == 1 && model.SurfaceIndices[2] == 2 && model.SurfaceIndices[3] == 0);
    assert(model.Colors[0] == 0xffff7f00u && model.ColorVariantCount == 2);
    assert(modelColors(model, 0)[0] == palette[2] && modelColors(model, 16)[1] == palette[3]);
    assert(modelColors(model, 32) == model.Colors);
    assert(model.MaterialColors[0][0] == 0xff00aeaeu && model.MaterialColors[1][0] == 0x11ae5700u);
    for (bool truncated : {false, true})
    {
        agiMeshModel alternate;
        alternate.Skeleton.BoneCount = 2;
        std::string data = binary.substr(0, binary.size() - truncated);
        Stream mod(bytes), var(data);
        Tokenizer reader("alternate", &mod);
        std::vector<agiTexParameters> tex;
        assert(readModelMesh(alternate, reader, &var, true, tex) == !truncated);
        if (!truncated)
            assert(alternate.VariantColors[1][0] == 0x11ae5700u && alternate.MaterialColors[1][0] == 0x11ae5700u);
    }
    for (const char* pattern : {"adj 0", "tri 0", "mtxv 1", "mtxn 1"})
    {
        auto bad = bytes;
        bad[bad.find(pattern) + std::strlen(pattern) - 1] = '9';
        agiMeshModel invalid;
        invalid.Skeleton.BoneCount = 2;
        Stream stream(bad);
        Tokenizer reader("bad", &stream);
        std::vector<agiTexParameters> tex;
        assert(!readModelMesh(invalid, reader, nullptr, false, tex));
    }

    auto& rig = model.Skeleton;
    rig.Bones = new bnBone[2];
    rig.Matrices = new Matrix34[2];
    for (i32 i = 0; i < 2; ++i) rig.Bones[i].World = &rig.Matrices[i];
    rig.Bones[0].AddChild(&rig.Bones[1]);
    rig.Bones[1].Local.m3 = {0, 2, 0};
    bnAnimation animation;
    animation.FrameCount = 2;
    animation.VectorCount = 3;
    animation.Frames = new Vector3*[2] {
        new Vector3[3] {{1,2,3}, {}, {}},
        new Vector3[3] {{5,6,7}, {0,0,1.5707963f}, {}},
    };
    assert(!modelPose(rig, &animation, -1));
    assert(!modelPose(rig, &animation, 2));
    assert(modelPose(rig, &animation, 0));
    Vector3 positions[3];
    assert(modelTransform(positions, model.Vertices, 3, model.VertexCounts, rig.Matrices, 2));
    assert(positions[0] == Vector3(2,2,3) && positions[1] == Vector3(1,5,3) && positions[2] == Vector3(1,4,4));
    assert(!modelTransform(positions, model.Vertices, 2, model.VertexCounts, rig.Matrices, 2));
    assert(!modelTransform(positions, model.Vertices, 3, model.VertexCounts, rig.Matrices, 1));
    const int before = openFiles;
    for (const std::string& stale : {std::string(), std::string(3, 1), std::string(6, char(198))})
    {
        agiLitAnimation lit(&model, &animation, stale.empty() ? nullptr : new Stream(stale));
        assert(openFiles == before && lit.Normals && lit.Normals[1] == lit.Normals[0] + 3);
        const u8 expected[] = {1,0,1,2,0,2};
        assert(std::memcmp(lit.Normals[0], expected, sizeof(expected)) == 0);
        lit.Bounds = new Vector3[4];
    }
    const std::string cached(6, 197);
    agiLitAnimation fresh(&model, &animation, new Stream(cached));
    assert(openFiles == before && !std::memcmp(fresh.Normals[0], cached.data(), 6));
    model.NormalIndices[0] = 2;
    agiLitAnimation invalid(&model, &animation, nullptr);
    assert(!invalid.Normals);
    animation.VectorCount = 2;
    agiLitAnimation mismatched(&model, &animation, new Stream(cached));
    assert(openFiles == before && !mismatched.Normals);
}
"""
