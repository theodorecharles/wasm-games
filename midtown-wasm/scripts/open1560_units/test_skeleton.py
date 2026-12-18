"""Build the supplied skeletal code and exercise generated poses in memory."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import skeleton
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import skeleton
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "skeleton"


class SkeletonTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            skeleton.generate("unexpected")
        for name, (_, patch) in skeleton.PORTS.items():
            with self.subTest(path=name), self.assertRaises(ValueError):
                patch("unexpected")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_pose(self):
        assembly = (CODE / "game.asm").read_text()
        source = skeleton.generate(assembly)
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            for name, (digest, transform) in skeleton.PORTS.items():
                original = (CODE / name).read_bytes()
                self.assertEqual(sha256(original).hexdigest(), digest)
                (stage / name).parent.mkdir(exist_ok=True, parents=True)
                (stage / name).write_text(transform(original.decode()))

            compiler = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-ffp-contract=off", "-include", "cstring", "-include", "cfloat",
                        "-include", str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(CODE),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            args = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + ["-fsyntax-only", str(CODE / "stream/token.cpp"), "-x", "c++", "-"],
                           input=source, **args)

            # Exercise the original tokenizer and matrix product. Only the stream
            # and Errorf sink are local, so no file is loaded from the game.
            tokenizer = (CODE / "stream/token.cpp").read_text()
            probe = source.replace('#include "stream/stream.h"', STREAM)
            probe += "\n" + tokenizer[tokenizer.index("Tokenizer::Tokenizer("):]
            probe += "\n" + math_source(assembly) + CHECKS
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "-x", "c++", "-", "-o", "check"], input=probe, **args)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=4)


STREAM = r'''
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <map>
#include <string>

static std::map<std::string, std::string> inputs;
static i32 openFiles, errors;
static bool shortRead;
void Errorf(const char*, ...) { ++errors; }
class Stream
{
public:
    explicit Stream(const std::string& value) : bytes(value) { ++openFiles; }
    ~Stream() { --openFiles; }
    i32 GetCh() { return at < bytes.size() ? u8(bytes[at++]) : -1; }
    i32 Size() const { return i32(bytes.size()); }
    isize Read(void* output, isize count)
    {
        if (shortRead && at > 8) return 0;
        const auto read = std::min(usize(count), bytes.size() - at);
        std::memcpy(output, bytes.data() + at, read);
        at += read;
        return isize(read);
    }
    const std::string& bytes;
    usize at {};
};

Owner<Stream> arts_fopen(const char* name, const char* mode)
{
    assert(!std::strcmp(mode, "r"));
    const auto found = inputs.find(name);
    if (found == inputs.end()) return nullptr;
    return std::make_unique<Stream>(found->second);
}

i32 arts_fscanf(Stream* input, const char* format, ...)
{
    std::va_list args;
    va_start(args, format);
    const int read = std::vsscanf(input->bytes.c_str() + input->at, format, args);
    va_end(args);
    while (input->at < input->bytes.size() && input->GetCh() != '\n') {}
    return read;
}
'''


CHECKS = r'''
static void near(const Vector3& value, const Vector3& expected)
{
    assert(std::fabs(value.x - expected.x) < 2e-5f);
    assert(std::fabs(value.y - expected.y) < 2e-5f);
    assert(std::fabs(value.z - expected.z) < 2e-5f);
}

template <class T>
void append(std::string& data, const T& item)
{
    data.append(reinterpret_cast<const char*>(&item), sizeof(item));
}

int main()
{
    {
        const std::string two = "root { offset 1 2 3 bone leaf { offset 4 5 6 } }";
        Stream stream(two);
        Tokenizer tokens("two", &stream);
        bnBone bones[2];
        bnBone* cursor = bones + 1;
        assert(bones->Load(&tokens, &cursor) && cursor == bones + 2);
        assert(bones->Child == &bones[1] && bones[1].Local.m3 == Vector3(4,5,6));
        const Vector3 angles[] {{.37f, -.26f, .91f}, {}};
        i32 channel = 0;
        bones->Pose(angles, channel);
        assert(channel == 2 && bones->Local.m3 == Vector3(1,2,3));
        // Independently compose the three single-axis rotations in XZY order.
        const f32 sx = std::sin(angles[0].x), cx = std::cos(angles[0].x);
        const f32 sy = std::sin(angles[0].y), cy = std::cos(angles[0].y);
        const f32 sz = std::sin(angles[0].z), cz = std::cos(angles[0].z);
        const Matrix34 x {{1,0,0}, {0,cx,sx}, {0,-sx,cx}, {}};
        const Matrix34 y {{cy,0,-sy}, {0,1,0}, {sy,0,cy}, {}};
        const Matrix34 z {{cz,sz,0}, {-sz,cz,0}, {0,0,1}, {}};
        Matrix34 xz, xzy;
        xz.Dot(x, z);
        xzy.Dot(xz, y);
        near(bones->Local.m0, xzy.m0);
        near(bones->Local.m1, xzy.m1);
        near(bones->Local.m2, xzy.m2);
    }
    bnSkeleton tree;
    bnAnimation anim;
    char key[] = "test";
    assert(!anim.Load(key) && !tree.Load(key));
    tree.Pose(nullptr);
    tree.Transform(nullptr);
    const std::string model = "NumBones 4 bone root { offset 0 0 0 "
        "bone side2_l { offset 1 0 0 bone tip { offset 0 1 0 } } "
        "bone side2_r { offset -1 0 0 } }";
    auto& skel = inputs["rex/test.skel"];
    auto& bytes = inputs["rex/test.anim"];
    skel = model;
    assert(tree.Load(key) && tree.BoneCount == 4 && openFiles == 0);
    char side[] = "side", root[] = "root";
    assert(tree.FindBone(root, 0, 0) == tree.Bones);
    assert(tree.FindBone(side, 2, 'l') == tree.Bones + 1);
    assert(tree.FindBone(side, 2, 'r') == tree.Bones + 3);
    assert(!tree.FindBone(side, 3, 'l'));
    assert(tree.Bones->Child->Next->Parent == tree.Bones);
    assert(tree.Bones[1].Child == &tree.Bones[2]);
    assert(tree.ParentIndices[2] == 1 && tree.ParentIndices[3] == 0);
    for (i32 i = 0; i < 4; ++i)
    {
        assert(tree.Widths[i*2] == 0 && tree.ColorIndices[i] == 0);
        assert(tree.Bones[i].World == tree.Matrices + i);
        assert(tree.Bones[i].Angles == Vector3{});
    }

    constexpr f32 halfPi = 1.57079637f;
    const Vector3 frames[][5] = {
        {{3,4,5}, {}, {}, {}, {}},
        {{-1,2,0}, {0,0,halfPi}, {halfPi,0,0}, {}, {0,halfPi,0}}
    };
    append(bytes, i32(2)); append(bytes, i32(4)); append(bytes, frames);
    assert(anim.Load(key) && anim.FrameCount == 2 && anim.VectorCount == 5 && openFiles == 0);
    tree.Pose(anim.Frames[0]);
    tree.Transform(nullptr);
    near(tree.Matrices[0].m3, {3,4,5});
    near(tree.Matrices[2].m3, {4,5,5});
    near(tree.Matrices[3].m3, {2,4,5});
    tree.Pose(anim.Frames[1]);
    Matrix34 parent = IDENTITY;
    parent.m3 = {7,0,-3};
    tree.Transform(&parent);
    near(tree.Matrices[0].m3, {6,2,-3});
    near(tree.Matrices[1].m3, {6,3,-3});
    near(tree.Matrices[2].m3, {6,3,-2});
    near(tree.Matrices[3].m3, {6,1,-3});
    near(tree.Matrices[3].m0, {0,0,-1});
    assert(tree.Bones[1].Angles == Vector3(halfPi,0,0));
    Matrix34 captured[5] {};
    i32 next = 1;
    tree.Bones->Attach(captured, next);
    assert(next == 5 && captured[0].m3 == Vector3{});
    for (i32 i = 0; i < 4; ++i)
        near(captured[i+1].m3, tree.Matrices[i].m3);

    inputs["anim/test.rays"] = "0 0 0 0 0\n1.25 2 .25 0 1\n3 1 -.5 1 5\n2 3 0 0 2\n";
    assert(tree.Load(key));
    assert(tree.Widths[2] == 1.25f && tree.Widths[3] == 2.f && tree.Offsets[2] == -.5f);
    assert(tree.ColorIndices[2] == 5 && tree.ParentIndices[2] == 1 && errors == 0);

    // Corrupt reloads must not invalidate the live pose arrays.
    auto* bones = tree.Bones;
    auto* saved = anim.Frames;
    inputs["anim/test.rays"] = "1 2\n";
    assert(!tree.Load(key));
    inputs.erase("anim/test.rays");
    skel = model;
    skel[9] = '1';
    assert(!tree.Load(key));
    skel[9] = '5';
    assert(!tree.Load(key));
    skel = "NumBones 1 bone root { offset 0 0 0";
    assert(!tree.Load(key) && tree.Bones == bones);
    shortRead = true;
    assert(!anim.Load(key));
    shortRead = false;
    bytes.pop_back();
    assert(!anim.Load(key));
    bytes.clear();
    append(bytes, i32(0x7fffffff)); append(bytes, i32(0x7fffffff));
    assert(!anim.Load(key));
    bytes.resize(3);
    assert(!anim.Load(key));
    assert(anim.Frames == saved && errors >= 3 && openFiles == 0);
}
'''


if __name__ == "__main__":
    unittest.main()

