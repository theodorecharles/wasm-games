"""Pinned Open1560 model loading, skinned vertices and per-frame lighting."""

from hashlib import sha256


def _meshmodel(text):
    for old, new in (
        ('#include "meshset.h"', '#include "meshset.h"\n#include "skeleton.h"\n#include <vector>'),
        ("u8 gap0[0x10];", """agiMeshModel* Model {};
    bnAnimation* Animation {};
    u8** Normals {};
    Vector3* Bounds {};

    agiLitAnimation(const agiLitAnimation&) = delete;
    agiLitAnimation& operator=(const agiLitAnimation&) = delete;
    ~agiLitAnimation();"""),
        ("u8 gap64[0x44];", """Vector3* SourceNormals {};
    i32 NormalCount {};
    i32 MatrixCount {};
    u8* VertexCounts {};
    u8* NormalCounts {};
    u8* NormalIndices {};
    bnSkeleton Skeleton;
    i32 ColorVariantCount {};
    u32** VariantColors {};
    std::vector<u32>* MaterialColors {};

    ~agiMeshModel();"""),
    ):
        if text.count(old) != 1:
            raise ValueError(f"Unexpected animation mesh declaration {old}")
        text = text.replace(old, new)
    return text


PORTS = {
    "agiworld/meshmodel.h": ("e69c9c852d31f5968b572cd7f85ea5e0a076c73530aa62549d6c4d4469fa437a", _meshmodel),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 animation mesh assembly")
    return _MODEL + _LOAD

_MODEL = r"""
#include "agi/pipeline.h"
#include "agi/texdef.h"
#include "agi/texlib.h"
#include "agiworld/getmodel.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshmodel.h"
#include "agiworld/packnorm.h"
#include "data7/hash.h"
#include "memory/alloca.h"
#include "stream/stream.h"
#include "stream/token.h"
#include "vector7/geomath.h"
#include <algorithm>
#include <cmath>
#include <string>
#include <type_traits>

// The standalone pager omits a development field. All model members are
// relative to the real mesh header, including the embedded skeleton.
static_assert(sizeof(agiLitAnimation) == 0x10);
static_assert(sizeof(bnSkeleton) == 0x20);
static_assert(sizeof(agiMeshModel) == sizeof(agiMeshSet) + 0x44);

namespace {
bool modelPose(bnSkeleton& skeleton, const bnAnimation* animation, i32 frame)
{
    if (!animation || frame < 0 || frame >= animation->FrameCount ||
        !animation->Frames || !animation->Frames[frame] ||
        skeleton.BoneCount < 1 || skeleton.BoneCount > 256 ||
        animation->VectorCount != skeleton.BoneCount + 1 ||
        !skeleton.Bones || !skeleton.Matrices)
        return false;
    skeleton.Pose(animation->Frames[frame]);
    skeleton.Transform(nullptr);
    return true;
}

// MOD records are grouped by matrix. Translation affects positions only.
template<typename Output>
bool modelTransform(Output* output, const Vector3* source, u32 size, const u8* counts,
                    const Matrix34* matrices, i32 groups)
{
    if (!source || !counts || !matrices || groups < 1 || groups >= 256)
        return false;
    u32 cursor = 0;
    for (i32 group = 0; group < groups; ++group)
    {
        const u32 stop = cursor + counts[group];
        if (stop > size) return false;
        for (; cursor < stop; ++cursor)
        {
            if constexpr (std::is_same_v<Output, Vector3>)
                output[cursor].Dot(source[cursor], matrices[group]);
            else
            {
                Vector3 normal;
                normal.Dot3x3(source[cursor], matrices[group]);
                output[cursor] = PackNormal(normal);
            }
        }
    }
    return cursor == size;
}

bool validPackedNormals(const u8* data, u32 size)
{
    return std::all_of(data, data + size, [](u8 index) { return index < ARTS_SIZE(UnpackNormal); });
}

u32* modelColors(agiMeshModel& model, u32 flags)
{
    const u32 variant = MESH_DRAW_GET_VARIANT(flags);
    return variant < u32(model.ColorVariantCount) ? model.VariantColors[variant] : model.Colors;
}
} // namespace

agiLitAnimation::agiLitAnimation(agiMeshModel* model, bnAnimation* animation, Stream* packed)
    : Model(model), Animation(animation)
{
    Ptr<Stream> input {packed};
    if (!model || !animation || animation->FrameCount < 1 ||
        !model->AdjunctCount || model->AdjunctCount > ARTS_SIZE(agiMeshSet::codes) ||
        u32(animation->FrameCount) > (64u << 20) / model->AdjunctCount ||
        model->MatrixCount > model->Skeleton.BoneCount ||
        animation->VectorCount != model->Skeleton.BoneCount + 1)
        return;
    const u32 size = model->AdjunctCount * animation->FrameCount;
    auto bytes = arnewa u8[size];
    // A short or invalid .pn is recoverable from the model and keyframes.
    if (!input || input->Read(bytes.get(), size) != isize(size) || !validPackedNormals(bytes.get(), size))
    {
        if (!model->NormalIndices || model->NormalCount <= 0 || model->NormalCount >= 256)
            return;
        u8 rotated[256];
        for (i32 i = 0; i < animation->FrameCount; ++i)
        {
            if (!modelPose(model->Skeleton, animation, i) ||
                !modelTransform(rotated, model->SourceNormals, model->NormalCount, model->NormalCounts,
                                model->Skeleton.Matrices, model->MatrixCount))
                return;
            auto* row = bytes.get() + i * model->AdjunctCount;
            for (u32 j = 0; j < model->AdjunctCount; ++j)
            {
                if (model->NormalIndices[j] >= model->NormalCount) return;
                row[j] = rotated[model->NormalIndices[j]];
            }
        }
    }
    Normals = new u8*[animation->FrameCount];
    Normals[0] = bytes.release();
    for (i32 i = 1; i < animation->FrameCount; ++i)
        Normals[i] = Normals[i - 1] + model->AdjunctCount;
}

agiLitAnimation::~agiLitAnimation()
{
    if (Normals) delete[] Normals[0];
    delete[] Normals;
    delete[] Bounds;
}

agiMeshModel::~agiMeshModel()
{
    delete[] Vertices;
    delete[] Normals;
    delete[] TexCoords;
    delete[] Colors;
    delete[] VertexIndices;
    delete[] SurfaceIndices;
    delete[] TextureIndices;
    delete[] SourceNormals;
    delete[] VertexCounts;
    delete[] NormalCounts;
    delete[] NormalIndices;
    if (VariantColors)
        for (i32 i = 0; i < ColorVariantCount; ++i) delete[] VariantColors[i];
    delete[] VariantColors;
    delete[] MaterialColors;
}

i32 agiMeshModel::ModelGeometry(u32 flags, bnAnimation* animation, i32 frame)
{
    if (!VertexCount || VertexCount > ARTS_SIZE(codes) || MatrixCount > Skeleton.BoneCount ||
        !modelPose(Skeleton, animation, frame))
        return 0x100;
    auto* vertices = ARTS_ALLOCA(Vector3, VertexCount);
    if (!modelTransform(vertices, Vertices, VertexCount, VertexCounts, Skeleton.Matrices, MatrixCount))
        return 0x100;
    return Geometry(flags, vertices, nullptr);
}

i32 agiMeshModel::ModelDraw(u32 flags, bnAnimation* animation, i32 frame)
{
    if (ModelGeometry(flags, animation, frame) > 0xFF) return 0;
    FirstPass(modelColors(*this, flags), TexCoords, 0);
    return 1;
}

i32 agiMeshModel::ModelDraw(u32 flags, agiLitAnimation* lit, i32 frame)
{
    return lit ? ModelDraw(flags, lit->Animation, frame) : 0;
}

i32 agiMeshModel::ModelDrawLit(void (*light)(u8*, u32*, u32*, agiMeshSet*), u32 flags,
                               agiLitAnimation* lit, i32 frame)
{
    if (!light) return ModelDraw(flags, lit, frame);
    if (!lit || lit->Model != this || !lit->Normals || AdjunctCount > ARTS_SIZE(codes) ||
        ModelGeometry(flags, lit->Animation, frame) > 0xFF) return 0;
    auto* shaded = ARTS_ALLOCA(u32, AdjunctCount);
    auto* previous = Normals;
    Normals = lit->Normals[frame];
    light(codes, shaded, modelColors(*this, flags), this);
    Normals = previous;
    FirstPass(shaded, TexCoords, 0);
    return 1;
}

i32 agiMeshModel::ModelDrawSkel(u32 flags, bnAnimation* animation, i32 frame)
{
    const u32 variant = MESH_DRAW_GET_VARIANT(flags);
    if (!Skeleton.Widths || !Skeleton.Offsets || !Skeleton.ParentIndices || !Skeleton.ColorIndices ||
        !MaterialColors || variant >= u32(ColorVariantCount) || !modelPose(Skeleton, animation, frame))
        return 0;
    const auto& palette = MaterialColors[variant];
    auto* starts = ARTS_ALLOCA(Vector3, Skeleton.BoneCount);
    auto* ends = ARTS_ALLOCA(Vector3, Skeleton.BoneCount);
    auto* widths = ARTS_ALLOCA(f32, Skeleton.BoneCount * 2);
    auto* colors = ARTS_ALLOCA(u32, Skeleton.BoneCount);
    i32 count = 0;
    for (i32 i = 0; i < Skeleton.BoneCount; ++i)
    {
        auto& position = Skeleton.Matrices[i].m3;
        position.y += Skeleton.Offsets[i];
        if (Skeleton.Widths[i * 2] == 0.0f) continue;
        const u8 parent = Skeleton.ParentIndices[i], color = Skeleton.ColorIndices[i];
        if (parent >= Skeleton.BoneCount || color >= palette.size()) return 0;
        starts[count] = position;
        ends[count] = Skeleton.Matrices[parent].m3;
        widths[2 * count] = Skeleton.Widths[i * 2];
        widths[2 * count + 1] = Skeleton.Widths[i * 2 + 1];
        colors[count++] = palette[color];
    }
    DrawWideLines(starts, ends, widths, colors, count);
    return 1;
}
"""

_LOAD = r"""
namespace {
u32 modelShade(u32 color)
{
    // Scale RGB by 175/256, keeping the original alpha byte.
    const u32 rb = (((color & 0x00FF00FFu) * 175u) >> 8) & 0x00FF00FFu;
    const u32 g = (((color & 0x0000FF00u) * 175u) >> 8) & 0x0000FF00u;
    return (color & 0xFF000000u) | rb | g;
}

u32 modelColor(const Vector3& diffuse, const Vector4& color)
{
    auto channel = [](double x) -> u32 {
        return x > 0.0 ? u32(std::min(1.0, x) * 255.0) : 0;
    };
    return (channel(color.w) << 24) | (channel(double(color.x) * diffuse.x) << 16)
        | (channel(double(color.y) * diffuse.y) << 8) | channel(double(color.z) * diffuse.z);
}

bool loadModelVariants(agiMeshModel& model, Stream& file, i32 materialCount, bool alternate)
{
    i32 count {}, materials {};
    if (file.Read(&count, 4) != 4 || file.Read(&materials, 4) != 4 ||
        count < 0 || count > 256 || (count && materials != materialCount))
        return false;
    if (!count) return true;
    model.MaterialColors = new std::vector<u32>[count];
    for (i32 i = 0; i < count; ++i)
    {
        auto& colors = model.MaterialColors[i];
        colors.resize(materials);
        if (file.Read(colors.data(), materials * 4) != materials * 4) return false;
        if (alternate)
            for (auto& color : colors) color = modelShade(color);
    }
    model.ColorVariantCount = count;
    return true;
}

bool readModelCounts(Tokenizer& tokens, u8* counts, i32 groups, i32 expected)
{
    for (i32 i = 0; i < groups; ++i)
    {
        const i32 count = tokens.GetInt();
        if (count < 0 || count > 255 || count > expected) return false;
        counts[i] = u8(count);
        expected -= count;
    }
    return expected == 0;
}

bool readModelMesh(agiMeshModel& m, Tokenizer& tokens, Stream* variants, bool alternate,
                   std::vector<agiTexParameters>& textures)
{
    tokens.MatchToken("version:");
    tokens.MatchToken("1.06");
    const auto count = [&](const char* key) { tokens.MatchToken(key); return tokens.GetInt(); };
    const i32 vertices = count("verts:");
    const i32 normals = count("normals:");
    const i32 colors = count("colors:");
    const i32 tex1 = count("tex1s:");
    const i32 tex2 = count("tex2s:");
    const i32 tangents = count("tangents:");
    const i32 materials = count("materials:");
    const i32 adjuncts = count("adjuncts:");
    const i32 surfaces = count("primitives:");
    const i32 matrices = count("matrices:");
    if (vertices < 1 || vertices > 16384 || normals < 1 || normals >= 256 ||
        colors < 1 || colors > 65535 || tex1 < 1 || tex1 > 65535 ||
        tex2 < 0 || tex2 > 65535 || tangents < 0 || tangents > 65535 ||
        materials < 1 || materials > 65535 || adjuncts < 1 || adjuncts > 16384 ||
        surfaces < 1 || surfaces > 16384 || matrices < 1 || matrices >= 256 ||
        matrices > m.Skeleton.BoneCount)
        return false;

    if (variants && !loadModelVariants(m, *variants, materials, alternate)) return false;
    const auto xyz = [&]() { return Vector3 {tokens.GetFloat(), tokens.GetFloat(), tokens.GetFloat()}; };
    m.VertexCount = vertices;
    m.Vertices = new Vector3[vertices];
    for (i32 i = 0; i < vertices; ++i)
    {
        tokens.MatchToken("v");
        m.Vertices[i] = xyz();
    }
    m.NormalCount = normals;
    m.SourceNormals = new Vector3[normals];
    for (i32 i = 0; i < normals; ++i)
    {
        tokens.MatchToken("n");
        const Vector3 normal = xyz();
        if (!(normal.Mag2() > 0.0f)) return false;
        m.SourceNormals[i] = ~normal;
    }
    std::vector<Vector4> rgba(colors);
    for (auto& c : rgba)
    {
        tokens.MatchToken("c");
        c = Vector4 {tokens.GetFloat(), tokens.GetFloat(), tokens.GetFloat(), tokens.GetFloat()};
    }
    std::vector<Vector2> uv(tex1);
    for (auto& t : uv)
    {
        tokens.MatchToken("t1");
        t.x = tokens.GetFloat();
        t.y = tokens.GetFloat();
    }
    for (i32 i = 0; i < tex2; ++i)
    {
        tokens.MatchToken("t2");
        tokens.GetFloat();
        tokens.GetFloat();
    }
    for (const char* key : {"ts", "tt"})
        for (i32 i = 0; i < tangents; ++i)
        {
            tokens.MatchToken(key);
            xyz();
        }

    std::vector<Vector3> diffuse(materials);
    std::vector<u8> textureSlots(materials);
    for (i32 i = 0; i < materials; ++i)
    {
        tokens.MatchToken("mtl");
        tokens.IgnoreToken();
        tokens.MatchToken("{");
        count("primitives:");
        tokens.MatchToken("illum:");
        tokens.IgnoreToken();
        tokens.MatchToken("ambient:");
        xyz();
        tokens.MatchToken("diffuse:");
        diffuse[i] = xyz();
        tokens.MatchToken("specular:");
        xyz();
        tokens.MatchToken("texture1:");
        agiTexParameters texture {};
        if (!tokens.GetToken(texture.Name, ARTS_SIZE(texture.Name))) return false;
        if (std::strcmp(texture.Name, "none"))
        {
            if (textures.size() >= 255) return false;
            arts_strupr(texture.Name);
            textures.push_back(texture);
            textureSlots[i] = u8(textures.size());
        }
        tokens.MatchToken("texture2:");
        tokens.IgnoreToken();
        tokens.MatchToken("}");
    }

    m.AdjunctCount = adjuncts;
    m.VertexIndices = new u16[adjuncts];
    m.NormalIndices = new u8[adjuncts];
    m.Normals = new u8[adjuncts];
    m.TexCoords = new Vector2[adjuncts];
    m.Colors = new u32[adjuncts];
    std::vector<u8> slots(adjuncts);
    if (m.ColorVariantCount)
    {
        m.VariantColors = new u32*[m.ColorVariantCount] {};
        for (i32 i = 0; i < m.ColorVariantCount; ++i)
            m.VariantColors[i] = new u32[adjuncts];
    }
    for (i32 i = 0; i < adjuncts; ++i)
    {
        tokens.MatchToken("adj");
        const i32 v = tokens.GetInt();
        const i32 n = tokens.GetInt();
        const i32 c = tokens.GetInt();
        const i32 t = tokens.GetInt();
        tokens.GetInt(); // Unused second texture channel
        const i32 material = tokens.GetInt();
        if (v < 0 || v >= vertices || n < 0 || n >= normals || c < 0 || c >= colors ||
            t < 0 || t >= tex1 || material < 0 || material >= materials)
            return false;
        m.VertexIndices[i] = u16(v);
        m.NormalIndices[i] = u8(n);
        m.Normals[i] = PackNormal(m.SourceNormals[n]);
        m.TexCoords[i] = uv[t];
        m.Colors[i] = modelColor(diffuse[material], rgba[c]);
        slots[i] = textureSlots[material];
        for (i32 j = 0; j < m.ColorVariantCount; ++j)
            m.VariantColors[j][i] = m.MaterialColors[j][material];
    }
    m.SurfaceCount = surfaces;
    m.IndicesCount = surfaces * 4;
    m.TextureIndices = new u8[surfaces];
    m.SurfaceIndices = new u16[m.IndicesCount] {};
    for (i32 i = 0; i < surfaces; ++i)
    {
        tokens.MatchToken("tri");
        for (i32 j = 0; j < 3; ++j)
        {
            const i32 index = tokens.GetInt();
            if (index < 0 || index >= adjuncts) return false;
            m.SurfaceIndices[i * 4 + j] = u16(index);
        }
        m.TextureIndices[i] = slots[m.SurfaceIndices[i * 4]];
    }
    m.MatrixCount = matrices;
    m.VertexCounts = new u8[matrices];
    m.NormalCounts = new u8[matrices];
    tokens.MatchToken("mtxv");
    if (!readModelCounts(tokens, m.VertexCounts, matrices, vertices)) return false;
    tokens.MatchToken("mtxn");
    if (!readModelCounts(tokens, m.NormalCounts, matrices, normals)) return false;

    // High-detail clothing keeps the full palette, but its skeleton uses
    // the same 175/256 scale as the lower-detail alternate model.
    if (!alternate)
        for (i32 i = 0; i < m.ColorVariantCount; ++i)
            for (auto& color : m.MaterialColors[i]) color = modelShade(color);

    return true;
}

bool installModelMesh(agiMeshModel& m, std::vector<agiTexParameters>& textures)
{
    if (!textures.empty() && !agiPipeline::CurrentPipe) return false;
    m.Flags = MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV;
    m.VariationCount = 1;
    m.TextureCount = u8(textures.size());
    auto** row = new agiTexDef*[m.TextureCount + 2] {};
    m.Textures = new agiTexDef**[1] {row};
    for (i32 i = 0; i < m.TextureCount; ++i)
    {
        auto& texture = textures[i];
        FixTexFlags(texture);
        if (agiTexLib.Count() >= agiLibMax && !agiTexLib.Lookup(texture.Name)) return false;
        row[i + 1] = as_raw agiPipeline::CurrentPipe->GetTexture(agiTexLib.Add(texture), 0);
        // mesh_cache protects the original first slot when a caller borrows it.
        if (i == 0) row[m.TextureCount + 1] = row[1];
    }
    m.Radius = 2.0f;
    m.RadiusSqr = 4.0f;
    GetBoundInfo(m.VertexCount, m.Vertices, nullptr, nullptr, nullptr, &m.BoundingBoxRadius);
    m.BoundingBoxRadius *= 2.5f;
    m.Resident = 2;
    return true;
}
} // namespace

agiMeshModel* GetModel(char* name, char* skeleton, char* variation)
{
    if (!name || !*name) return nullptr;
    if (auto* model = static_cast<agiMeshModel*>(MeshModelHash.Access(name)))
    {
        model->AddRef();
        return model;
    }
    const std::string directory = "rex/";
    Ptr<Stream> input {arts_fopen((directory + name + ".mod").c_str(), "r")};
    if (!input) return nullptr;
    auto model = arnew agiMeshModel;
    Ptr<Stream> variants {arts_fopen((directory + (variation ? variation : name) + ".var").c_str(), "r")};
    if (!model->Skeleton.Load(skeleton ? skeleton : name)) return nullptr;
    Tokenizer tokens(name, input.get());
    std::vector<agiTexParameters> textures;
    if (!readModelMesh(*model, tokens, variants.get(), variation != nullptr, textures) ||
        !installModelMesh(*model, textures))
    {
        Errorf("GetModel: Invalid model or color variation for '%s'", name);
        return nullptr;
    }
    if (!MeshModelHash.Insert(name, model.get())) return nullptr;
    return model.release();
}
"""
