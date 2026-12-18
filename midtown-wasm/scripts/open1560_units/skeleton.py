"""Open1560 skeletal animation, tree traversal and binary keyframe loading."""

from hashlib import sha256


SOURCES = ("stream/token.cpp",)


def _patch(*pairs):
    def apply(text):
        for before, after in pairs:
            if text.count(before) != 1:
                raise ValueError(f"Unexpected skeletal declaration {before}")
            text = text.replace(before, after)
        return text
    return apply


PORTS = {
    "agiworld/bone.h": ("564071b79402770eedef377423e3e9479f68f8919fc2590a04402e0347af67c1",
        _patch(("class Tokenizer;", '#include "vector7/matrix34.h"\n\nclass Tokenizer;'),
               ("u8 gap0[0x8C];", """Matrix34 Local;
    Matrix34* World {};
    bnBone *Next {}, *Child {}, *Parent {};
    char Name[64] {"default"};
    Vector3 Angles {};"""))),
    "agiworld/skeleton.h": ("6f51fd99ae5fa21930c1d1ea297f9b7a4f99c901140c5154a789ddd9c32c0c8f",
        _patch(("class bnBone;", '#include "bone.h"'),
               ("u8 gap0[0x20];", """f32 *Widths {}, *Offsets {};
    u8 *ParentIndices {}, *ColorIndices {};
    i32 field_10 {};
    i32 BoneCount {};
    bnBone* Bones {};
    Matrix34* Matrices {};

    bnSkeleton(const bnSkeleton&) = delete;
    bnSkeleton& operator=(const bnSkeleton&) = delete;
    ~bnSkeleton()
    {
        delete[] Widths;
        delete[] Offsets;
        delete[] ParentIndices;
        delete[] ColorIndices;
        delete[] Bones;
        delete[] Matrices;
    }"""),
               ("u8 gap0[0xC];", """i32 FrameCount {}, VectorCount {};
    Vector3** Frames {};

    bnAnimation() = default;
    bnAnimation(const bnAnimation&) = delete;
    bnAnimation& operator=(const bnAnimation&) = delete;
    ~bnAnimation()
    {
        for (i32 i = 0; i < FrameCount; ++i)
            delete[] Frames[i];
        delete[] Frames;
    }"""))),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 skeletal source")
    return _CPP


_CPP = r'''// Generated from the pinned GPL-3.0 Open1560 bone and skeleton procedures.
#include "agiworld/skeleton.h"
#include "data7/printer.h"
#include "stream/stream.h"
#include "stream/token.h"
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <limits>
#include <string>
#include <utility>

static_assert(sizeof(Vector3) == 12 && sizeof(Matrix34) == 48);
static_assert(sizeof(void*) != 4 || (sizeof(bnBone) == 0x8c && offsetof(bnBone, World) == 0x30 &&
    offsetof(bnBone, Parent) == 0x3c && offsetof(bnBone, Name) == 0x40 && offsetof(bnBone, Angles) == 0x80));
static_assert(sizeof(void*) != 4 || (sizeof(bnSkeleton) == 0x20 && offsetof(bnSkeleton, BoneCount) == 0x14 &&
    offsetof(bnSkeleton, Matrices) == 0x1c && sizeof(bnAnimation) == 12 && offsetof(bnAnimation, Frames) == 8));

bnBone::bnBone() : Local(IDENTITY) {}
bnSkeleton::bnSkeleton() = default;

void bnBone::AddChild(bnBone* bone)
{
    if (bone) bone->Parent = this;
    bnBone** link = &Child;
    while (*link) link = &(*link)->Next;
    *link = bone;
}

// The bone path uses its own XZY routine, independent of MathSpeed. It
// preserves the bind offset in m3 and rounds the X/Y trig values to f32.
void Matrix34__FromEulersXZY(Matrix34& local, const Vector3& angles)
{
    const auto sine = [](double angle) { return angle == 0 || std::isnan(angle) ? 0. : std::sin(angle); };
    const auto cosine = [](double angle) { return angle == 0 || std::isnan(angle) ? 1.f : f32(std::cos(angle)); };
    const double sx = f32(sine(angles.x)), cx = cosine(angles.x);
    const double sy = f32(sine(angles.y)), cy = cosine(angles.y);
    const double sz = sine(angles.z), cz = cosine(angles.z);
    const f32 cycx = f32(cy * cx);
    local.m0 = {f32(cz * cy), f32(sz), f32(-cz * sy)};
    local.m1 = {f32(sy * sx - sz * cycx), f32(cz * cx), f32(cx * sz * sy + cy * sx)};
    local.m2 = {f32(cy * sz * sx + cx * sy), f32(-cz * sx), f32(cycx - sz * sy * sx)};
}

void bnBone::Pose(const Vector3* values, i32& index)
{
    for (bnBone* bone = this; bone; bone = bone->Next)
    {
        bone->Angles = values[index++];
        Matrix34__FromEulersXZY(bone->Local, bone->Angles);
        if (bone->Child) bone->Child->Pose(values, index);
    }
}

void bnSkeleton::Pose(const Vector3* values)
{
    if (!Bones) return;
    i32 index = 1;
    Bones->Pose(values, index);
    Bones->Local.m3 = values[0];
}

void bnBone::Transform(Matrix34* parent)
{
    for (bnBone* bone = this; bone; bone = bone->Next)
    {
        if (parent)
            bone->World->Dot(bone->Local, *parent);
        else
            *bone->World = bone->Local;
        if (bone->Child) bone->Child->Transform(bone->World);
    }
}

void bnSkeleton::Transform(Matrix34* parent)
{
    if (Bones) Bones->Transform(parent);
}

void bnBone::Attach(Matrix34* const output, i32& index)
{
    for (bnBone* bone = this; bone; bone = bone->Next)
    {
        output[index++] = *bone->World;
        if (bone->Child) bone->Child->Attach(output, index);
    }
}

bnBone* bnSkeleton::FindBone(char* name, i32 index, char side)
{
    std::string key = name;
    if (index) key += std::to_string(index);
    if (side == 'l') key += "_l";
    if (side == 'r') key += "_r";
    for (i32 i = 0; i < BoneCount; ++i)
        if (key == Bones[i].Name) return &Bones[i];
    return nullptr;
}

namespace {
// 516ED7 stores children in preorder in the caller's contiguous bone array.
// The skeleton loader also supplies its end, so bad counts cannot overrun it.
i32 readBone(bnBone& bone, Tokenizer& tokens, bnBone*& next, bnBone* end)
{
    tokens.GetToken(bone.Name, sizeof(bone.Name));
    tokens.MatchToken("{");
    tokens.MatchToken("offset");
    bone.Local.m3 = {tokens.GetFloat(), tokens.GetFloat(), tokens.GetFloat()};

    char token[16];
    while (tokens.GetToken(token, sizeof(token)))
    {
        if (!std::strcmp(token, "}")) return 1;
        if (std::strcmp(token, "bone") || next == end)
        {
            Errorf("bnBone::Load()- error in file");
            return 0;
        }
        bnBone* child = next++;
        bone.AddChild(child);
        if (!readBone(*child, tokens, next, end)) return 0;
    }
    Errorf("bnBone::Load()- unexpected EOF");
    return 0;
}
} // namespace

i32 bnBone::Load(Tokenizer* tokens, bnBone** next)
{
    return readBone(*this, *tokens, *next, nullptr);
}

i32 bnSkeleton::Load(const char* name)
{
    const std::string path = std::string("rex/") + name + ".skel";
    auto input = arts_fopen(path.c_str(), "r");
    if (!input) return 0;

    const i32 size = input->Size();
    Tokenizer tokens(name, input.get());
    tokens.MatchToken("NumBones");
    const i32 count = tokens.GetInt();
    char token[256] {};
    tokens.GetToken(token, sizeof(token));
    if (std::strcmp(token, "bone") || count <= 0 || count > size ||
        u64(count) * sizeof(bnBone) > u64(std::numeric_limits<isize>::max()))
    {
        Errorf("bnSkeleton::Load()- '%s' is not a valid skel file", token);
        return 0;
    }

    bnSkeleton loaded;
    loaded.BoneCount = count;
    loaded.Bones = new bnBone[count];
    loaded.Matrices = new Matrix34[count];
    for (i32 i = 0; i < count; ++i)
    {
        loaded.Matrices[i].Identity();
        loaded.Bones[i].World = loaded.Matrices + i;
    }
    bnBone* next = loaded.Bones + 1;
    bnBone* const end = loaded.Bones + count;
    if (!readBone(*loaded.Bones, tokens, next, end) || next != end) return 0;
    input.reset();

    loaded.Widths = new f32[count * 2] {};
    loaded.Offsets = new f32[count] {};
    loaded.ParentIndices = new u8[count] {};
    loaded.ColorIndices = new u8[count] {};
    const std::string rays = std::string("anim/") + name + ".rays";
    if (auto file = arts_fopen(rays.c_str(), "r"))
    {
        for (i32 i = 0; i < count; ++i)
        {
            i32 parent = 0, color = 0;
            if (arts_fscanf(file.get(), "%f %f %f %d %d", &loaded.Widths[i*2], &loaded.Widths[i*2+1],
                            &loaded.Offsets[i], &parent, &color) != 5)
                return 0;
            loaded.ParentIndices[i] = u8(parent);
            loaded.ColorIndices[i] = u8(color);
        }
    }
    else
    {
        // The root has no parent. Its zero width suppresses drawing.
        for (i32 i = 1; i < count; ++i)
            loaded.ParentIndices[i] = u8(loaded.Bones[i].Parent - loaded.Bones);
    }

    std::swap(Widths, loaded.Widths);
    std::swap(Offsets, loaded.Offsets);
    std::swap(ParentIndices, loaded.ParentIndices);
    std::swap(ColorIndices, loaded.ColorIndices);
    std::swap(field_10, loaded.field_10);
    std::swap(BoneCount, loaded.BoneCount);
    std::swap(Bones, loaded.Bones);
    std::swap(Matrices, loaded.Matrices);
    return 1;
}

i32 bnAnimation::Load(char* name)
{
    const std::string path = std::string("rex/") + name + ".anim";
    auto file = arts_fopen(path.c_str(), "r");
    if (!file) return 0;
    i32 frames, bones;
    if (file->Read(&frames, 4) != 4 || file->Read(&bones, 4) != 4 ||
        frames <= 0 || bones < 0 || bones == std::numeric_limits<i32>::max())
        return 0;
    const i32 vectors = bones + 1; // One translation followed by rotations.
    const i32 size = file->Size();
    const u64 stride = u64(vectors) * sizeof(Vector3);
    if (size < 8 || stride > u64(std::numeric_limits<i32>::max())) return 0;
    const u64 expected = 8 + stride * frames;
    if (expected != u64(size))
    {
        Errorf("bnAnimation::Load- '%s' expected %llu bytes, got %d", name,
               static_cast<unsigned long long>(expected), size);
        if (expected > u64(size)) return 0;
    }

    bnAnimation loaded;
    loaded.Frames = new Vector3*[frames] {};
    loaded.FrameCount = frames;
    loaded.VectorCount = vectors;
    for (i32 i = 0; i < frames; ++i)
    {
        loaded.Frames[i] = new Vector3[vectors];
        if (file->Read(loaded.Frames[i], isize(stride)) != isize(stride)) return 0;
    }
    std::swap(FrameCount, loaded.FrameCount);
    std::swap(VectorCount, loaded.VectorCount);
    std::swap(Frames, loaded.Frames);
    return 1;
}
'''

