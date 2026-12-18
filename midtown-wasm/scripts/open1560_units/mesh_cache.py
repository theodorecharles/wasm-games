"""Open1560 mesh loading, paging globals and environment mapping."""
import hashlib
import re

if __package__:
    from . import mesh
else:
    import mesh


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode("ascii")).hexdigest() != mesh._ASM:
        raise ValueError("Unexpected Open1560 mesh cache assembly")
    # Both passes consume the renderer's actual CV/CT layout and the same
    # mapping, vertex interpolation and winding rules as the hardware pass.
    helpers, marker, _ = mesh._PASS.partition("template<bool SW, bool UV, bool CPV, bool Dynamic>")
    if not marker:
        raise ValueError("Expected mesh pass helpers")
    return _HEAD + mesh._CLIP_TYPES + helpers + _ENV + _LOAD.replace("@NORMAL_TABLE@", _normals(assembly))


_HEAD = r"""
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agi/viewport.h"
#include "agiworld/getmesh.h"
#include "agiworld/getmodel.h"
#include "agiworld/meshload.h"
#include "agiworld/meshrend.h"
#include "agiworld/quality.h"
#include "agiworld/texsheet.h"
#include "agiworld/texsort.h"
#include "data7/b2f.h"
#include "data7/hash.h"
#include "data7/utimer.h"
#include "memory/alloca.h"
#include "vector7/matrix34.h"
#include <algorithm>
#include <cstddef>

i32 MeshBytesPaged {};
i32 MeshesPaged {};
char* MeshCurrentObject {};
ulong agiSecondPass {};

extern i32 CurrentMeshSetVariant;
extern i32 DynTexFlag;
extern agiPolySet* LastPolySet;
extern agiPolySet* ColoredPolySet;
extern agiPolySet BigPolySet;
extern const i32 BigVtxSize;
extern const i32 BigIdxSize;

static_assert(sizeof(agiScreenVtx2) == 40 && offsetof(agiScreenVtx2, tu2) == 32);
static_assert(offsetof(agiViewParameters, World) == 0xA4);

void agiMeshSet::EndGfx()
{
    Planes = nullptr;
}

// Like BeginVerts, except both textures are bound and the batch uses
// agiScreenVtx2. Switching either vertex layout or environment texture needs
// to flush a live batch before the new vertices are appended.
agiPolySet* agiTexSorter::BeginVerts2(agiTexDef* texture, agiTexDef* env, i32 verts, i32 indices)
{
    ArAssert(verts <= BigVtxSize && indices <= BigIdxSize, "Too many verts");
    ArAssert(!LastPolySet, "Missing EndVerts2 call");
    ArAssert(env, "tex2");
    if (!EnableTexSorting || verts > MaxVertsPerSet || indices > MaxIndicesPerSet)
    {
        ++BigPoolFlushes;
        BigPolySet.Textures[0] = texture;
        BigPolySet.Textures[1] = env;
        BigPolySet.MultiTex = true;
        return LastPolySet = &BigPolySet;
    }

    auto& slot = texture ? texture->PolySet : ColoredPolySet;
    const bool alpha = texture && (texture->Tex.HasAlpha() || (texture->Tex.Props & agiTexProp::AlphaGlow));
    if (slot)
    {
        if (verts + slot->VertCount <= MaxVertsPerSet && indices + slot->IndexCount <= MaxIndicesPerSet
            && slot->MultiTex && slot->Textures[1] == env)
        {
            slot->BaseIndex = slot->VertCount;
            return LastPolySet = slot;
        }
        ++OverflowFlushes;
        if (alpha)
            Instance->Cull(false);
        DoTexture(slot);
    }
    else if (alpha)
    {
        if (AlphaSetCount >= MaxAlphaSetCount)
        {
            for (i32 i = 0; i < AlphaSetCount; ++i)
                Displayf("Texture '%s'", AlphaPolySets[i]->Textures[0]->Tex.Name);
            Quitf("Too many alpha textures in scene!");
        }
        slot = AlphaPolySets[AlphaSetCount++];
    }
    else if (OpaqueSetCount < MaxOpaqueSetCount)
    {
        slot = OpaquePolySets[OpaqueSetCount++];
    }
    else
    {
        auto* largest = OpaquePolySets[0];
        for (i32 i = 1; i < OpaqueSetCount; ++i)
            if (OpaquePolySets[i]->VertCount > largest->VertCount)
                largest = OpaquePolySets[i];
        ++OutOfPoolFlushes;
        DoTexture(largest);
        (largest->Textures[0] ? largest->Textures[0]->PolySet : ColoredPolySet) = nullptr;
        slot = largest;
    }
    slot->Textures[0] = texture;
    slot->Textures[1] = env;
    slot->MultiTex = true;
    return LastPolySet = slot;
}

void agiTexSorter::EndVerts2()
{
    EndVerts();
}
"""

_ENV = r"""
// The environment UVs come from the first two components of the transformed
// local-space position. The clipped path blends positions before applying
// translation once, independently from interpolation of the mesh's own UVs.
Vector2 environmentUV(const Matrix34& m, const Vector3& p)
{
    return {f32(double(p.y) * m.m1.x + double(p.z) * m.m2.x + double(p.x) * m.m0.x + m.m3.x),
            f32(double(p.y) * m.m1.y + double(p.z) * m.m2.y + double(p.x) * m.m0.y + m.m3.y)};
}

Vector3 environmentPoint(const Vector3* positions, const u16* indices, const CT& poly, const CV& p)
{
    const auto& a = positions[indices[poly.Tri[0]]];
    const auto& b = positions[indices[poly.Tri[1]]];
    const auto& c = positions[indices[poly.Tri[2]]];
    return {a.x*p.map[0] + b.x*p.map[1] + c.x*p.map[2],
            a.y*p.map[0] + b.y*p.map[1] + c.y*p.map[2],
            a.z*p.map[0] + b.z*p.map[1] + c.z*p.map[2]};
}

agiScreenVtx2 environmentPair(const agiScreenVtx& v, const Vector2& uv)
{
    return {v.x, v.y, v.z, v.w, v.color, v.specular, v.tu, v.tv, uv.x, uv.y};
}

agiScreenVtx environmentSingle(const agiScreenVtx& v, const Vector2& uv)
{
    return {v.x, v.y, v.z, v.w, v.color, 0xFFFFFFFF, uv.x, uv.y};
}

template<bool Multi>
void environmentPass(const agiMeshSet& mesh, const MeshPassData& data, agiTexDef* env, const Matrix34& transform)
{
    Matrix34 m;
    m.Dot(ViewParams().World, transform);
    const u32 size = std::min(mesh.AdjunctCount, 65536u);
    MeshMapping map {ARTS_ALLOCA(i16, std::max(size, 1u)), size};
    map.begin(true);

    for (i32 slot = 0; slot <= mesh.TextureCount; ++slot)
    {
        agiTexDef* texture = nullptr;
        if (mesh.Textures && u32(CurrentMeshSetVariant) < mesh.VariationCount && mesh.Textures[CurrentMeshSetVariant])
            texture = mesh.Textures[CurrentMeshSetVariant][slot];
        if (!Multi && slot && texture && (texture->Tex.Props & agiTexProp::DullOrDamaged))
            continue;

        auto begin = [texture, env](i32 v, i32 i) {
            if constexpr (Multi)
                return agiTexSorter::BeginVerts2(texture, env, v, i);
            else
                return agiTexSorter::GetEnv(env, v, i);
        };
        auto emit = [&m](agiPolySet* batch, const agiScreenVtx& v, const Vector3& position) {
            const auto uv = environmentUV(m, position);
            if constexpr (Multi)
                batch->Vert2() = environmentPair(v, uv);
            else
                batch->Vert() = environmentSingle(v, uv);
        };
        if (data.vertices[slot])
        {
            map.begin(DynTexFlag != 0);
            auto* batch = begin(data.vertices[slot], data.indices[slot]);
            for (i32 f = data.first[slot]; f != -1; f = data.next[f])
            {
                ArAssert(u32(f) < mesh.SurfaceCount && u32(f) < 16384, "Invalid mesh facet");
                const u16* face = mesh.SurfaceIndices + f * 4;
                for (i32 j = 0; j < (face[3] ? 4 : 3); ++j)
                {
                    const u16 id = face[j];
                    ArAssert(id < size, "Invalid mesh adjunct");
                    if (map.insert(id) < 0)
                        continue;
                    const u16 pos = mesh.VertexIndices[id];
                    ArAssert(pos < mesh.VertexCount && pos < 16384, "Invalid vertex");
                    const auto v = data.colors ? meshVertex<Multi, true>(data, id, pos)
                                               : meshVertex<Multi, false>(data, id, pos);
                    emit(batch, v, mesh.Vertices[pos]);
                }
            }
            if (!map.next)
                Quitf("Bug?");
            for (i32 f = data.first[slot]; f != -1; f = data.next[f])
            {
                const u16* face = mesh.SurfaceIndices + f * 4;
                const auto order = map.reversed(face);
                if (face[3])
                    batch->Quad(order.a, order.b, order.c, order.d);
                else
                    batch->Triangle(order.a, order.b, order.c);
            }
            if constexpr (Multi)
                agiTexSorter::EndVerts2();
        }

        for (auto* poly = ClippedTextures[slot]; poly; poly = poly->Next)
        {
            const u32 n = poly->Count;
            ArAssert(n >= 3 && n <= 16 && poly->Index <= 4096 - n, "Invalid clipped polygon");
            for (u32 id : poly->Tri)
                ArAssert(id < size && mesh.VertexIndices[id] < mesh.VertexCount, "Invalid clipped adjunct");
            auto* batch = begin(i32(n), 3 * (i32(n) - 2));
            for (u32 j = 0; j < n; ++j)
            {
                const CV& p = ClippedVerts[poly->Index + j];
                const auto v = data.colors ? meshClippedVertex<Multi, true>(data, *poly, p)
                                           : meshClippedVertex<Multi, false>(data, *poly, p);
                emit(batch, v, environmentPoint(mesh.Vertices, mesh.VertexIndices, *poly, p));
            }
            for (i32 j = 2; j < i32(n); ++j)
                batch->Triangle(0, j, j - 1);
            if constexpr (Multi)
                agiTexSorter::EndVerts2();
        }
    }
}
}

void agiMeshSet::MultiTexEnvMap(u32* colors, u32 color, agiTexDef* env, Matrix34& transform)
{
    if (agiCurState.GetDrawMode() == agiDrawDepth)
    {
        colors = nullptr;
        color = 0xFF202020;
    }
    environmentPass<true>(*this,
        {out, fogout, firstFacet, nextFacet, vertCounts, indexCounts, colors, TexCoords, color}, env, transform);
}

void agiMeshSet::EnvMap(Matrix34& transform, agiTexDef* env, u32 color)
{
    if (!agiRQ.EnvMap || agiCurState.GetDrawMode() == agiDrawSolid)
        return;
    ARTS_UTIMED(agiSecondPass);
    if (agiCurState.GetDrawMode() == agiDrawDepth)
        color = 0xFF202020;
    environmentPass<false>(*this,
        {out, fogout, firstFacet, nextFacet, vertCounts, indexCounts, nullptr, nullptr, color}, env, transform);
}
"""


def _normals(assembly: str) -> str:
    # The local source defines the 198 decoded directions. The pinned table
    # gives the two candidates for each of the original 9 x 9 x 9 cells.
    pairs = []
    data = assembly.split("\nsym_64BFE8 ", 1)[1].split("\n\n", 1)[0]
    for row in data.splitlines():
        match = re.fullmatch(r"\s*db (?:(\d+) dup \()?([\dA-F]+h?)\)?", row)
        if not match:
            raise ValueError("Unexpected Open1560 normal lookup row")
        count, value = match.groups()
        pairs.extend([int(value[:-1], 16) if value.endswith("h") else int(value)] * int(count or 1))
    if len(pairs) != 9**3 * 2 or max(pairs) >= 198:
        raise ValueError("Unexpected Open1560 normal lookup size")
    return ",\n".join(", ".join(map(str, pairs[i:i+18])) for i in range(0, len(pairs), 18))


_LOAD = r"""
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "agi/mtllib.h"
#include "agi/texlib.h"
#include "agiworld/packnorm.h"
#include "data7/global.h"
#include "stream/fsystem.h"
#include "stream/hfsystem.h"
#include "stream/stream.h"
#include "vector7/geomath.h"
#include <cmath>
#include <string>
#include <vector>
#include <sys/stat.h>

extern HashTable& MeshSetHash;
extern HashTable& MeshSetMissingHash;

u8 PackNormal(Vector3& normal)
{
    if (normal.y > 0.99) return 2;
    if (normal.x > 0.99) return 1;
    if (normal.z > 0.99) return 0;
    static constexpr u8 pairs[] = {
@NORMAL_TABLE@
    };
    auto cell = [](f32 v) { return i32((std::max(-1.0, double(v)) + 1.0) * 4.5); };
    const i32 offset = 2 * ((cell(normal.x) * 9 + cell(normal.y)) * 9 + cell(normal.z));
    const u8 a = pairs[offset], b = pairs[offset + 1];
    auto distance = [&normal](u8 i) {
        const Vector3& n = UnpackNormal[i];
        const double x = double(normal.x) - n.x, y = double(normal.y) - n.y, z = double(normal.z) - n.z;
        return x*x + y*y + z*z;
    };
    return distance(a) < distance(b) ? a : b;
}

namespace {
constexpr u32 meshMagic = 0x4D534833;

bool fitsMesh(u32 magic, const Vector3& stored, const Vector3* offset)
{
    if (magic != meshMagic) return false;
    if (!offset) return true;
    const double x = double(stored.x) - offset->x;
    const double y = double(stored.y) - offset->y;
    const double z = double(stored.z) - offset->z;
    return x*x + y*y + z*z < 0.000001;
}

struct MeshNameScope
{
    explicit MeshNameScope(char* key) : previous(MeshCurrentObject) { MeshCurrentObject = key; }
    ~MeshNameScope() { MeshCurrentObject = previous; }
    char* previous;
};

bool drawablePatch(const DLPPatch& p)
{
    return (p.SRes > 1 && p.TRes > 1) ||
        (p.SRes > 2 && p.TRes == 1 && (p.Flags & DLPPatch::Flags_Flag8));
}

struct MeshAdjunct
{
    u16 position;
    i16 texture;
    Vector2 uv;
    Vector3 normal;
    Vector4 color;

    bool matches(const MeshAdjunct& other, i32 flags) const
    {
        return position == other.position
            && (!(flags & MESH_SET_UV) || (texture == other.texture && uv == other.uv))
            && (!(flags & MESH_SET_NORMAL) || normal == other.normal)
            && (!(flags & MESH_SET_CPV) || color == other.color);
    }
};

u32 meshColor(const Vector4& c)
{
    auto byte = [](f32 v) {
        const double scaled = double(v) * 255.0;
        return (scaled >= -0x1p63 && scaled < 0x1p63) ? u32(i64(scaled)) : 0u;
    };
    return byte(c.w) << 24 | byte(c.x) << 16 | byte(c.y) << 8 | byte(c.z);
}

// In the BMS layout a zero fourth index distinguishes a triangle from
// a quad. Rotate a quad if necessary to keep that sentinel unambiguous.
template<typename Emit>
void emitMeshQuad(const Vector3* positions, const u16* indices, u16 a, u16 b, u16 c, u16 d, Emit emit)
{
    auto& p = positions[indices[a]];
    auto& q = positions[indices[b]];
    auto& r = positions[indices[c]];
    auto& s = positions[indices[d]];
    if (p == q || p == r || p == s) emit(b, c, d, 0);
    else if (q == r || q == s) emit(a, c, d, 0);
    else if (r == s) emit(a, b, c, 0);
    else
    {
        auto first = p, second = q, third = r, fourth = s;
        if (!IsQuadCoplanar(first, second, third, fourth))
        {
            emit(a, b, c, 0);
            emit(a, c, d, 0);
        }
        else if (d) emit(a, b, c, d);
        else emit(b, c, d, a);
    }
}
}

// Development-mode reconstruction from the owner's already-loaded DLP.
// Keep remaps local so separate loads cannot retain a previous mesh's arrays.
struct MeshDLP
{
    DLPTemplate& model;
    agiMeshSet& mesh;
    DLPGroup selected;
    std::vector<i32> positions;
    std::vector<i32> textures;
    bool canSave {true};

    static DLPTemplate* checked(DLPTemplate& model, const char* name)
    {
        if (model.NumVertices < 0 || model.NumVertices > 65535)
            Quitf("Invalid vertex count in '%s': %d", name, model.NumVertices);
        return &model;
    }

    MeshDLP(DLPTemplate& source, DLPGroup* group, agiMeshSet& dst, const char* name)
        : model(source), mesh(dst), selected(checked(source, name), group),
          positions(source.NumVertices, -1), textures(source.TexCount + 1, -1)
    {
        textures[0] = 0;
    }

    DLPPatch& patch(i32 i)
    {
        u16 id = selected.PatchIndices[i];
        if (id >= model.NumPatches) Quitf("Invalid mesh patch");
        return model.Patches[id];
    }

    void remap()
    {
        u32 textureCount = 0;
        for (i32 i = 0; i < selected.NumPatches; ++i)
        {
            auto& p = patch(i);
            if (!drawablePatch(p)) continue;
            if (p.TexIdx < 0 || p.TexIdx > model.TexCount || p.MtlIdx < 0 || p.MtlIdx > model.MtlCount ||
                p.NumVertices != p.SRes * p.TRes)
                Quitf("Invalid mesh patch dimensions or material indices");
            if (textures[p.TexIdx] == -1)
                textures[p.TexIdx] = i32(++textureCount);
            for (i32 j = 0; j < p.NumVertices; ++j)
            {
                const u32 id = p.Vertices[j].Id;
                if (id >= positions.size()) Quitf("Invalid mesh vertex");
                if (positions[id] == -1)
                    positions[id] = i32(mesh.VertexCount++);
            }
        }
        if (textureCount >= 256) Quitf("Too many mesh textures");
        mesh.TextureCount = u8(textureCount);
        mesh.Vertices = new Vector3[mesh.VertexCount];
        for (i32 i = 0; i < model.NumVertices; ++i)
            if (positions[i] >= 0)
                mesh.Vertices[positions[i]] = model.Vertices[i];
    }

    void loadTextures(const char* key)
    {
        mesh.VariationCount = 1;
        for (i32 i = 1; i <= model.TexCount; ++i)
        {
            if (textures[i] == -1 || !model.TexIds[i]) continue;
            const i32 count = TEXSHEET.GetVariationCount(agiTexLib[model.TexIds[i]].Name);
            if (count > 255) Quitf("Too many mesh texture variations");
            if (count > mesh.VariationCount) mesh.VariationCount = u8(count);
        }
        mesh.Textures = new agiTexDef**[mesh.VariationCount];
        for (i32 variant = 0; variant < mesh.VariationCount; ++variant)
        {
            auto** row = new agiTexDef*[mesh.TextureCount + 2] {};
            mesh.Textures[variant] = row;
            for (i32 i = 1; i <= model.TexCount; ++i)
            {
                if (textures[i] == -1 || !model.TexIds[i]) continue;
                auto& params = agiTexLib[model.TexIds[i]];
                FixTexFlags(params);
                if (variant || TEXSHEET.use_alternate_)
                {
                    auto remapped = params;
                    arts_strcpy(remapped.Name, TEXSHEET.RemapName(params.Name, variant));
                    agiTexLib.Add(remapped);
                }
                row[textures[i]] = as_raw GetPackedTexture(params.Name, variant);
                if (!row[textures[i]])
                {
                    Errorf("MESH %s: Texture '%s' not found--disabling mesh save.", key, params.Name);
                    canSave = false;
                }
            }
            // Slot 1 may later be borrowed from the sky or shard manager.
            if (mesh.TextureCount) row[mesh.TextureCount + 1] = row[1];
        }
    }

    void build(const char* name)
    {
        std::vector<std::vector<u16>> neighbors(mesh.VertexCount);
        std::vector<MeshAdjunct> adjuncts;
        std::vector<std::vector<u16>> remaps(selected.NumPatches);
        u32 maxSurfaces = 0;
        for (i32 i = 0; i < selected.NumPatches; ++i)
        {
            auto& p = patch(i);
            if (!drawablePatch(p)) continue;
            Vector3 diffuse {1,1,1};
            if (p.MtlIdx && model.MtlIds[p.MtlIdx] && !(p.ROpts & DLPPatch::ROpts_CPV))
            {
                const auto& c = agiMtlLib[model.MtlIds[p.MtlIdx]].Diffuse;
                diffuse = {c.x, c.y, c.z};
            }
            for (i32 j = 0; j < p.NumVertices; ++j)
            {
                const auto& v = p.Vertices[j];
                MeshAdjunct next {u16(positions[v.Id]), p.TexIdx, v.UV, v.Normal,
                                  {v.Color.x*diffuse.x, v.Color.y*diffuse.y, v.Color.z*diffuse.z, v.Color.w}};
                auto& list = neighbors[next.position];
                auto old = std::find_if(list.begin(), list.end(), [&](u16 id) {
                    return adjuncts[id].matches(next, mesh.Flags);
                });
                if (old != list.end())
                    remaps[i].push_back(*old);
                else
                {
                    if (list.size() >= 32) Quitf("Too many mesh neighbors");
                    if (adjuncts.size() >= 65535) Quitf("Too many adjunct data in '%s': %d", name, 65536);
                    list.push_back(u16(adjuncts.size()));
                    remaps[i].push_back(list.back());
                    adjuncts.push_back(next);
                }
            }
            maxSurfaces += p.TRes > 1 ? 2 * (p.SRes - 1) * (p.TRes - 1) : p.NumVertices - 2;
        }
        mesh.AdjunctCount = u32(adjuncts.size());
        mesh.VertexIndices = new u16[mesh.AdjunctCount];
        if (mesh.Flags & MESH_SET_UV) mesh.TexCoords = new Vector2[mesh.AdjunctCount];
        if (mesh.Flags & MESH_SET_NORMAL) mesh.Normals = new u8[mesh.AdjunctCount];
        if (mesh.Flags & MESH_SET_CPV) mesh.Colors = new u32[mesh.AdjunctCount];
        for (u32 i = 0; i < mesh.AdjunctCount; ++i)
        {
            auto& v = adjuncts[i];
            mesh.VertexIndices[i] = v.position;
            if (mesh.TexCoords) mesh.TexCoords[i] = v.uv;
            if (mesh.Normals) mesh.Normals[i] = PackNormal(v.normal);
            if (mesh.Colors) mesh.Colors[i] = meshColor(v.color);
        }

        mesh.TextureIndices = new u8[maxSurfaces];
        mesh.SurfaceIndices = new u16[maxSurfaces * 4];
        for (i32 i = 0; i < selected.NumPatches; ++i)
        {
            auto& p = patch(i);
            if (!drawablePatch(p)) continue;
            auto& row = remaps[i];
            auto emit = [&](u16 a, u16 b, u16 c, u16 d) {
                ArAssert(mesh.SurfaceCount < maxSurfaces, "Invalid mesh surface");
                mesh.TextureIndices[mesh.SurfaceCount++] = u8(textures[p.TexIdx]);
                auto* dest = mesh.SurfaceIndices + mesh.IndicesCount;
                dest[0] = a; dest[1] = b; dest[2] = c; dest[3] = d;
                mesh.IndicesCount += 4;
            };
            if (p.TRes > 1)
            {
                for (i32 y = 0; y+1 < p.TRes; ++y)
                    for (i32 x = 0; x+1 < p.SRes; ++x)
                    {
                        const i32 a = y*p.SRes + x, b = a + p.SRes;
                        emitMeshQuad(mesh.Vertices, mesh.VertexIndices, row[a], row[a+1], row[b+1], row[b], emit);
                    }
            }
            else if (p.SRes == 4)
                emitMeshQuad(mesh.Vertices, mesh.VertexIndices, row[0], row[1], row[2], row[3], emit);
            else
                for (i32 j = 2; j < p.SRes; ++j)
                    emit(row[0], row[j-1], row[j], 0);
        }
        mesh.ComputePlaneEquations();
        if (mesh.Colors && std::all_of(mesh.Colors, mesh.Colors + mesh.AdjunctCount, [](u32 c) { return c == ~0u; }))
        {
            delete[] mesh.Colors;
            mesh.Colors = nullptr;
            mesh.Flags &= ~MESH_SET_CPV;
        }
        mesh.Resident = 2;
    }
};

agiMeshSet* GetMeshSet(aconst char* name, aconst char* group, Vector3* offset, i32 flags)
{
    InitTexSheet();
    std::string key(name);
    if (group) key += std::string("/") + group;
    MeshNameScope scope(key.data());
    if (auto* existing = static_cast<agiMeshSet*>(MeshSetHash.Access(key.c_str())))
    {
        existing->AddRef();
        return existing;
    }
    if (MeshSetMissingHash.Access(key.c_str()))
        return nullptr;

    std::string binary = "bms/" + key + ".bms";
    std::string source = std::string("geo/") + name + ".geo";
    PagerInfo_t pager;
    if (!DevelopmentMode && !(flags & MESH_SET_KEEP_LOADED) && (EnablePaging & ARTS_PAGE_GEOMETRY) &&
        FileSystem::PagerInfoAny(binary.c_str(), pager))
    {
        if (pager.Size < 52)
        {
            Warningf("Truncated BMS page: %s", binary.c_str());
            return nullptr;
        }
        auto* mesh = new agiMeshSet;
        mesh->Pager = std::move(pager);
        mesh->Radius = mesh->BoundingBoxRadius = 100.0f;
        mesh->RadiusSqr = 10000.0f;
        return mesh;
    }

    if (!DevelopmentMode || !OutOfDate(binary.data(), source.data()))
    {
        if (auto file = arts_fopen(binary.c_str(), "r"))
        {
            u32 magic {};
            Vector3 stored {};
            if (file->Read(&magic, sizeof(magic)) == sizeof(magic) &&
                file->Read(&stored, sizeof(stored)) == sizeof(stored) && fitsMesh(magic, stored, offset))
            {
                auto* mesh = new agiMeshSet;
                if (flags & MESH_SET_VARIANT_MASK)
                    mesh->Variant = u32(flags) >> MESH_SET_VARIANT_SHIFT;
                mesh->BinaryLoad(file.get());
                mesh->Resident = 2;
                return mesh;
            }
            Warningf("Meshset %s.%s changed version or offset, recomputing", name, group ? group : "");
        }
    }
    if (!DevelopmentMode) return nullptr;

    std::string modelName(name);
    DLPTemplate* model = GetDLPTemplate(modelName.data());
    if (!model) return nullptr;
    DLPGroup* selected = group ? model->GroupExists(group) : nullptr;
    if (group && !selected)
    {
        model->Release();
        return nullptr;
    }
    auto* mesh = new agiMeshSet;
    mesh->Flags = u8(flags & MESH_SET_FLAGS_MASK);
    bool canSave;
    {
        MeshDLP builder(*model, selected, *mesh, name);
        builder.remap();
        builder.loadTextures(key.c_str());
        builder.build(name);
        canSave = builder.canSave;
    }
    model->Release();
    MeshSetHash.Insert(name, mesh);
    if (group) MeshSetHash.Insert(key.c_str(), mesh);
    if (offset) mesh->Offset(*offset);

    if (DevelopmentMode && canSave)
    {
        if (group)
        {
            const std::string directory = std::string("bms/") + name;
            ::mkdir(FQN(directory.c_str()), 0755);
        }
        if (auto file = arts_fopen(binary.c_str(), "w"))
        {
            const Vector3 origin = offset ? *offset : Vector3 {};
            file->Write(&meshMagic, sizeof(meshMagic));
            file->Write(&origin, sizeof(origin));
            mesh->BinarySave(file.get());
        }
    }
    return mesh;
}
"""


def _change(text: str, old: str, new: str, expected: int = 1) -> str:
    if text.count(old) != expected:
        raise ValueError(f"Unexpected mesh source near {old}")
    return text.replace(old, new)


def _texture_loops(text: str, expected: int) -> str:
    # Iterating through the inclusive range 1..255 wraps a byte to zero.
    return _change(text, "for (u8 i = 1; i <= TextureCount;", "for (i32 i = 1; i <= TextureCount;", expected)


def _meshset(text: str) -> str:
    text = _texture_loops(text, 1)
    text = _change(text, "    EndGfx();", """    EndGfx();
    if (CacheHandle)
    {
        // The page callback owns the references and the pooled arrays.
        CACHE.Free(CacheHandle);
        return;
    }""")
    text = _change(text, "i32 j = 1; j < TextureCount;", "i32 j = 1; j <= TextureCount;")
    text = _change(text, "if (agiTexDef* texture = Textures[i][j])",
                   """// Slot 1 can be overwritten by a borrowed sky/shard texture.
                if (agiTexDef* texture = Textures[i][j == 1 ? TextureCount + 1 : j])""")
    text = _change(text, """    if (!Resident)
    {
        ++Resident;

        PAGER.Send([this] { DoPageIn(); });
    }""",
                   """    u8 unloaded = 0;
    if (Resident.compare_exchange_strong(unloaded, u8(1)))
        PAGER.Send([this] { DoPageIn(); });""")
    text = _change(text, "    agiTexDef** textures = Textures[variant];", """    if (!Textures || !VariationCount)
        return TextureCount == 0;
    agiTexDef** textures = Textures[std::clamp(variant, 0, i32(VariationCount) - 1)];""")
    return _change(text, "        agiTexDef* texture = textures[i];", """        agiTexDef* texture = textures[i];
        if (!texture)
            continue; // empty slots are legal in a BMS""")


def _meshsave(text: str) -> str:
    return _texture_loops(text, 1)


# File bytes are packed, unlike the aligned CACHE blocks maintained by
# GetBaseCacheSize. Reuse the same bounds before either loader consumes data.
_PAYLOAD = r"""
namespace {
constexpr u32 MeshFileHeaderSize = 16;
constexpr u32 MeshGeometryHeaderSize = 36;
static_assert(sizeof(agiTexParameters) == 48);
static_assert(sizeof(Vector3) == 12 && sizeof(Vector4) == 16 && sizeof(Vector2) == 8);

template<class Header>
bool meshPayloadBytes(const Header& m, u32 available, u32& bytes)
{
    // The renderer indexes fixed arrays of 16384 projected vertices and
    // facets. Each facet occupies four indices, even for a triangle.
    if (m.VertexCount > 16384 || m.SurfaceCount > 16384 || m.AdjunctCount > 65535 ||
        m.IndicesCount != m.SurfaceCount * 4)
        return false;
    u32 total = m.TextureCount * sizeof(agiTexParameters) + m.VertexCount * sizeof(Vector3);
    if (m.VertexCount >= 16) total += 8 * sizeof(Vector3);
    u32 stride = sizeof(u16);
    if (m.Flags & MESH_SET_NORMAL) stride += sizeof(u8);
    if (m.Flags & MESH_SET_UV) stride += sizeof(Vector2);
    if (m.Flags & MESH_SET_CPV) stride += sizeof(u32);
    total += m.AdjunctCount * stride;
    if (m.Flags & MESH_SET_PLANES) total += m.SurfaceCount * sizeof(Vector4);
    total += m.SurfaceCount + m.IndicesCount * sizeof(u16);
    bytes = total;
    return total <= available;
}

template<class Mesh>
bool meshIndicesValid(const Mesh& m)
{
    // Mapped indices can be unaligned after byte-sized normals or textures.
    const auto index = [](const u16* base, u32 i) {
        u16 word;
        std::memcpy(&word, reinterpret_cast<const u8*>(base) + i * sizeof(word), sizeof(word));
        return word;
    };
    for (u32 i = 0; i < m.AdjunctCount; ++i)
        if (index(m.VertexIndices, i) >= m.VertexCount || (m.Normals && m.Normals[i] >= 198))
            return false;
    for (u32 i = 0; i < m.SurfaceCount; ++i)
        if (m.TextureIndices[i] > m.TextureCount)
            return false;
    for (u32 i = 0; i < m.IndicesCount; ++i)
        if (index(m.SurfaceIndices, i) >= m.AdjunctCount)
            return false;
    return true;
}
}
"""


def _meshload(text: str) -> str:
    text = _texture_loops(text, 3)
    text = _change(text, "for (u8 j = 1; j <= TextureCount;", "for (i32 j = 1; j <= TextureCount;", 2)
    marker = "void agiMeshSet::BinaryLoad(Stream* stream)\n{"
    text = _change(text, marker, '#include <memory>\n' + _PAYLOAD + marker + """
    const auto fileSize = stream->Size();
    if (fileSize < 0 || stream->Tell() < 0 || i64(fileSize) - stream->Tell() < MeshGeometryHeaderSize)
        Quitf("Truncated BMS header");""")
    text = _change(text, "    agiTexParameters* textures = ARTS_ALLOCA(agiTexParameters, TextureCount + 1);",
                   """    u32 bytes;
    if (stream->Tell() > fileSize || !meshPayloadBytes(*this, fileSize - stream->Tell(), bytes))
        Quitf("Invalid or truncated BMS payload");
    auto storage = std::make_unique<agiTexParameters[]>(TextureCount + 1);
    auto* textures = storage.get();""")
    text = _change(text, "        stream->Read(&textures[i], sizeof(textures[i]));",
                   """        if (stream->Read(&textures[i], sizeof(textures[i])) != sizeof(textures[i]))
            Quitf("Truncated BMS texture");""")
    text = _change(text, "    SurfaceIndices = stream->ReadMapped<u16>(IndicesCount);",
                   """    SurfaceIndices = stream->ReadMapped<u16>(IndicesCount);
    if (!meshIndicesValid(*this))
        Quitf("Invalid BMS index");""")
    text = _change(text, """    u8* data = ARTS_ALLOCA(u8, Pager.Size);

    // Skip the header
    Pager.Read(data, 0x10, 0);""",
                   """    constexpr u32 payloadStart = MeshFileHeaderSize + MeshGeometryHeaderSize;
    if (Pager.Size < payloadStart)
        Quitf("Truncated BMS page");
    u8 header[payloadStart] {};
    Pager.Read(header, 0, payloadStart);
    u32 magic;
    std::memcpy(&magic, header, sizeof(magic));
    if (magic != 0x4D534833) Quitf("Invalid BMS page version");
    u8* data = header + MeshFileHeaderSize;""")
    text = _change(text, "    if (u32 actual_size = GetBaseCacheSize(); cache_size != actual_size)",
                   """    u32 bytes;
    if (!meshPayloadBytes(*this, Pager.Size - payloadStart, bytes))
        Quitf("Invalid or truncated BMS page");
    auto storage = std::make_unique<u8[]>(bytes);
    data = storage.get();
    if (bytes)
        Pager.Read(data, payloadStart, bytes);

    if (u32 actual_size = GetBaseCacheSize(); cache_size != actual_size)""")
    text = _change(text, "    agiTexParameters* textures = reinterpret_cast<agiTexParameters*>(data) - 1;",
                   """    auto descriptors = std::make_unique<agiTexParameters[]>(TextureCount + 1);
    auto* textures = descriptors.get();
    if (TextureCount)
        std::memcpy(textures + 1, data, TextureCount * sizeof(*textures));""")
    text = _change(text, """        if (i32 variations = TEXSHEET.GetVariationCount(textures[i].Name); variations > VariationCount)
            VariationCount = static_cast<u8>(variations);""",
                   """        if (!std::memchr(textures[i].Name, 0, sizeof(textures[i].Name)))
            Quitf("Unterminated BMS texture name");
        const i32 variations = TEXSHEET.GetVariationCount(textures[i].Name);
        if (variations > 255) Quitf("Too many BMS texture variations");
        if (variations > VariationCount) VariationCount = static_cast<u8>(variations);""", 2)
    text = _change(text, "    Resident = 2;\n    CACHE.EndObject(CacheHandle);",
                   """    if (!meshIndicesValid(*this))
        Quitf("Invalid BMS page index");
    Resident = 2;
    CACHE.EndObject(CacheHandle);""")
    # Slot 1 is mutable. Keep its originally acquired texture separately in
    # the same row so cleanup never releases a borrowed replacement. Empty
    # meshes also reserve slot 1 for the shard manager.
    text = _change(text, "new agiTexDef*[std::max<u8>(TextureCount, 1) + 1]; // FIXME: Should be + 1 (see below)",
                   "new agiTexDef*[TextureCount + 2];")
    text = _change(text, "(TextureCount + 1) * VariationCount", "(TextureCount + 2) * VariationCount")
    text = _change(text, "(TextureCount + 1) * sizeof(agiTexDef*)", "(TextureCount + 2) * sizeof(agiTexDef*)")
    text = _change(text, "Textures[i] = &Textures[i - 1][TextureCount + 1];",
                   "Textures[i] = &Textures[i - 1][TextureCount + 2];")
    text = _change(text, """                Textures[i][j] = nullptr;
            }
        }
    }""", """                Textures[i][j] = nullptr;
            }
        }
        Textures[i][TextureCount + 1] = TextureCount ? Textures[i][1] : nullptr;
    }""", 2)
    text = _change(text, "std::memcpy(DEST, data, size);", "if (size) std::memcpy(DEST, data, size);")
    return _change(text, "#define X(NAME) PointerFixup(self->NAME, delta)",
                   """    if (delta == 0)
        for (i32 i = 0; i < self->VariationCount; ++i)
            for (i32 j = 1; j <= self->TextureCount; ++j)
                if (auto* texture = self->Textures[i][j == 1 ? self->TextureCount + 1 : j])
                    texture->Release();

#define X(NAME) PointerFixup(self->NAME, delta)""")


def _model(text: str) -> str:
    # Original startup slot 159 is constructed in startup.py.
    return _change(text, "extern HashTable MeshModelHash;", "extern HashTable& MeshModelHash;")


PORTS = {
    "agiworld/getmodel.h": ("31f4fb1ccd08a9cedb99e76d0ac15cfe3f5b61c73171c28281d5fb7952c8f785", _model),
    "agiworld/meshload.cpp": ("a6c3a341dcbd1e5a800f974539b5749d9d53d79f02abce52acdeb25a34310412", _meshload),
    "agiworld/meshset.cpp": ("baf812f9c8ffe410c9eff419cc2f993fafa771f85ad9aada5dea1fc440bd6346", _meshset),
    "agiworld/meshsave.cpp": ("a16f68d8ac09ef90cbc0f393803e26b47ba28d30ae43aa4e8df87e3862d6899d", _meshsave),
}
