"""Open1560 mesh first passes translated from the pinned local assembly."""
import hashlib
import itertools
import re


_ASM = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode("ascii")).hexdigest() != _ASM:
        raise ValueError("Unexpected Open1560 mesh assembly")
    bodies = dict(re.findall(
        r"^\?(FirstPass_(?:HW|SW)_\w+)@agiMeshSet@@QAEXPAIPAVVector2@@I@Z PROC PUBLIC\n"
        r"(.+?)\?\1@agiMeshSet@@QAEXPAIPAVVector2@@I@Z ENDP", assembly, re.M | re.S))
    variants = []
    for sw, uv, cpv, dynamic in itertools.product((False, True), repeat=4):
        suffix = "_".join(("SW" if sw else "HW", "UV" if uv else "noUV",
                           "CPV" if cpv else "noCPV", "DYNTEX" if dynamic else "noDYNTEX"))
        name = "FirstPass_" + suffix
        body = bodies.pop(name, "")
        checks = {
            "?swTri@@": int(sw), "?swQuad@@": int(sw), "?swPoly@@": int(sw),
            "?BeginVerts@agiTexSorter": 0 if sw else 2, "?EndVerts@agiTexSorter": 0 if sw else 2,
            "?CurrentMeshSetVariant@@": (2 if sw else 3) if uv else 0,
            "?DisableFogOnAlphaGlow@@": int(sw and uv),
            "?ByteToFloatTable@@": 12 if cpv else 0, "rep stosd": 1 + int(dynamic),
            "?ClippedTextures@@": 1, "?ClippedVerts@@": 1, "?fogout@agiMeshSet": 1,
        }
        for token, count in checks.items():
            if body.count(token) != count:
                raise ValueError(f"Unexpected {token} in {name}")
        flags = ", ".join(str(value).lower() for value in (sw, uv, cpv, dynamic))
        variants.append(f"""
void agiMeshSet::{name}(u32* colors, Vector2* uv, u32 color)
{{
    meshFirstPass<{flags}>(*this,
        {{out, fogout, firstFacet, nextFacet, vertCounts, indexCounts, colors, uv, color}});
}}
""")
    if bodies:
        raise ValueError("Unexpected extra first pass")
    return _PRELUDE + _CLIP_TYPES + _PASS + "".join(variants)


_PRELUDE = r"""
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agi/vertex.h"
#include "agisw/swrend.h"
#include "agiworld/meshrend.h"
#include "agiworld/texsheet.h"
#include "agiworld/texsort.h"
#include "data7/b2f.h"
#include "memory/alloca.h"
#include <algorithm>
#include <cstddef>

i32 CurrentMeshSetVariant {};
i32 DynTexFlag {};
i32 DisableFogOnAlphaGlow {};

static_assert(sizeof(agiScreenVtx) == 32 && offsetof(agiScreenVtx, color) == 16);
static_assert(sizeof(Vector2) == 8 && sizeof(Vector4) == 16);
#if UINTPTR_MAX == UINT32_MAX
// Standalone omits the dev-only path from PagerInfo_t.
static_assert(sizeof(agiMeshSet) == 0x54 + sizeof(PagerInfo_t));
static_assert(sizeof(agiPolySet) == 0x2C);
#endif

// The clipper keeps its types local to agiworld/meshrend.cpp. Use the
// identical definitions for its externally linked buffers, verified in tests.
"""
_CLIP_TYPES = r"""
struct CV
{
    f32 x {}, y {}, z {}, w {}; // screen position
    f32 map[3] {};              // source vertex interpolation
    u8 fog {};                  // vertex fog
    u8 idx[3] {};               // source vertex indices

    constexpr CV() = default;

    CV(const Vector4& pos, f32 map_0, f32 map_1, f32 map_2)
        : x(pos.x)
        , y(pos.y)
        , z(pos.z)
        , w(pos.w)
        , map {map_0, map_1, map_2}
    {}

    CV(const Vector2& pos, f32 z, f32 w, f32 map_0, f32 map_1, f32 map_2, i32 idx_0, i32 idx_1, i32 idx_2)
        : x(pos.x)
        , y(pos.y)
        , z(z)
        , w(w)
        , map {map_0, map_1, map_2}
        , idx {static_cast<u8>(idx_0), static_cast<u8>(idx_1), static_cast<u8>(idx_2)}
    {}
};

check_size(CV, 0x20);

struct CT
{
    u32 Index;
    u32 Count;
    u32 Tri[3];
    CT* Next;
};

check_size(CT, 0x18);

"""

_PASS = r"""
static_assert(sizeof(CV) == 0x20 && offsetof(CV, map) == 0x10 && offsetof(CV, fog) == 0x1C);
static_assert(offsetof(CT, Next) == 0x14 || (sizeof(void*) == 8 && offsetof(CT, Next) == 0x18));
extern CV ClippedVerts[4096];
extern CT* ClippedTextures[512];

namespace {
struct MeshPassData
{
    const Vector4* projected;
    const u8* fog;
    const i16* first;
    const i16* next;
    const i16* vertices;
    const i16* indices;
    const u32* colors;
    const Vector2* uv;
    u32 color;
};

u32 meshClippedColor(const f32* weights, u32 a, u32 b, u32 c)
{
    if (a == b && a == c)
        return a;
    u32 result = 0;
    for (u32 shift = 0; shift <= 24; shift += 8)
    {
        // The original adds 0x4B400000 as a float before extracting the
        // byte. The standalone FloatToByte alternative truncates instead.
        double channel = double(ByteToFloat(u8(a >> shift))) * weights[0]
                       + double(ByteToFloat(u8(b >> shift))) * weights[1]
                       + double(ByteToFloat(u8(c >> shift))) * weights[2];
        if (shift < 16)
            channel = f32(channel);
        const u32 rounded = mem::bit_cast<u32>(f32(channel + 12582912.0));
        result |= (rounded & 0xFF) << shift;
    }
    return result;
}

template<bool UV, bool CPV>
agiScreenVtx meshVertex(const MeshPassData& data, u32 adjunct, u32 position)
{
    const auto& p = data.projected[position];
    agiScreenVtx v {p.x, p.y, p.z, p.w, data.color, u32(data.fog[position]) << 24, 0, 0};
    if constexpr (CPV)
        v.color = data.colors[adjunct];
    if constexpr (UV)
    {
        v.tu = data.uv[adjunct].x;
        v.tv = data.uv[adjunct].y;
    }
    return v;
}

template<bool UV, bool CPV>
agiScreenVtx meshClippedVertex(const MeshPassData& data, const CT& poly, const CV& p)
{
    agiScreenVtx v {p.x, p.y, p.z, p.w, data.color, u32(p.fog) << 24, 0, 0};
    const auto* tri = poly.Tri;
    if constexpr (CPV)
        v.color = meshClippedColor(p.map, data.colors[tri[0]], data.colors[tri[1]], data.colors[tri[2]]);
    if constexpr (UV)
    {
        const auto& a = data.uv[tri[0]];
        const auto& b = data.uv[tri[1]];
        const auto& c = data.uv[tri[2]];
        v.tu = f32(double(a.x) * p.map[0] + double(b.x) * p.map[1] + double(c.x) * p.map[2]);
        v.tv = f32(double(a.y) * p.map[0] + double(b.y) * p.map[1] + double(c.y) * p.map[2]);
    }
    return v;
}

struct MeshMapping
{
    struct Indices
    {
        i16 a, b, c, d;
    };

    i16* entries;
    u32 size;
    i32 next {};

    void begin(bool clear)
    {
        if (clear)
            std::fill_n(entries, size, i16(-1));
        next = 0;
    }

    // Return a destination only when this adjunct still needs to be emitted.
    i32 insert(u16 id)
    {
        if (entries[id] != -1)
            return -1;
        entries[id] = i16(next);
        return next++;
    }

    Indices reversed(const u16* face) const
    {
        const i16 a = entries[face[0]], b = entries[face[1]], c = entries[face[2]];
        return face[3] ? Indices {entries[face[3]], c, b, a} : Indices {c, b, a, -1};
    }
};

template<bool SW, bool UV, bool CPV, bool Dynamic>
void meshFirstPass(const agiMeshSet& mesh, const MeshPassData& data)
{
    // Facets contain 16-bit adjunct indices. Static textures reuse mappings
    // across batches while dynamic textures clear them for every active batch.
    const u32 size = std::min(mesh.AdjunctCount, 65536u);
    MeshMapping map {ARTS_ALLOCA(i16, std::max(size, 1u)), size};
    map.begin(true);
    agiScreenVtx cache[SW ? 2048 : 1];
    const i32 last = UV ? mesh.TextureCount : 0;
    for (i32 slot = 0; slot <= last; ++slot)
    {
        agiTexDef* texture = nullptr;
        if constexpr (UV)
        {
            if (mesh.Textures && u32(CurrentMeshSetVariant) < mesh.VariationCount)
            {
                auto** variant = mesh.Textures[CurrentMeshSetVariant];
                if (variant)
                    texture = variant[slot];
            }
            if (slot != 0)
            {
                if (!texture)
                    continue;
                if (!texture->HaveGfxStarted())
                {
                    texture->Request();
                    continue;
                }
                if (!texture->IsAvailable())
                    return;
            }
        }

        const auto fog = agiCurState.GetFogMode();
        if constexpr (SW && UV)
        {
            agiCurState.SetTexture(texture);
            if (texture && (texture->Tex.Props & agiTexProp::AlphaGlow) && DisableFogOnAlphaGlow)
                agiCurState.SetFogMode(agiFogMode::None);
        }

        if (data.vertices[slot])
        {
            map.begin(Dynamic);
            agiPolySet* batch = nullptr;
            if constexpr (SW)
                ArAssert(data.vertices[slot] < 2048, "vertCounts[i] < 2048");
            else
                batch = agiTexSorter::BeginVerts(texture, data.vertices[slot], data.indices[slot]);

            for (i32 f = data.first[slot]; f != -1; f = data.next[f])
            {
                ArAssert(u32(f) < mesh.SurfaceCount && u32(f) < 16384, "Invalid mesh facet");
                const u16* face = mesh.SurfaceIndices + f * 4;
                const i32 count = face[3] ? 4 : 3;
                for (i32 j = 0; j < count; ++j)
                {
                    const u16 id = face[j];
                    ArAssert(id < size, "Invalid mesh adjunct");
                    const i32 emitted = map.insert(id);
                    if (emitted < 0)
                        continue;
                    const u16 position = mesh.VertexIndices[id];
                    ArAssert(position < 16384, "Invalid projected vertex");
                    const auto v = meshVertex<UV, CPV>(data, id, position);
                    if constexpr (SW)
                    {
                        ArAssert(emitted < 2048, "Software vertex pool overrun");
                        cache[emitted] = v;
                    }
                    else
                        batch->Vert() = v;
                }
                if constexpr (SW)
                {
                    const auto order = map.reversed(face);
                    if (count == 3)
                        swTri(cache + order.a, cache + order.b, cache + order.c);
                    else
                        swQuad(cache + order.a, cache + order.b, cache + order.c, cache + order.d);
                }
            }

            if constexpr (!SW)
            {
                // All vertices are pooled before the hardware index pass.
                for (i32 f = data.first[slot]; f != -1; f = data.next[f])
                {
                    const u16* face = mesh.SurfaceIndices + f * 4;
                    const auto order = map.reversed(face);
                    if (face[3])
                        batch->Quad(order.a, order.b, order.c, order.d);
                    else
                        batch->Triangle(order.a, order.b, order.c);
                }
                agiTexSorter::EndVerts();
            }
        }

        for (auto* poly = ClippedTextures[slot]; poly; poly = poly->Next)
        {
            const u32 n = poly->Count;
            ArAssert(n >= 3 && n <= 16 && poly->Index <= 4096 - n, "Invalid clipped polygon");
            if constexpr (UV || CPV)
                for (u32 id : poly->Tri)
                    ArAssert(id < size, "Invalid clipped adjunct");
            agiScreenVtx clipped[16];
            agiPolySet* batch = nullptr;
            if constexpr (!SW)
                batch = agiTexSorter::BeginVerts(texture, i32(n), 3 * (i32(n) - 2));
            for (u32 j = 0; j < n; ++j)
            {
                const auto v = meshClippedVertex<UV, CPV>(data, *poly, ClippedVerts[poly->Index + j]);
                if constexpr (SW)
                    clipped[n - 1 - j] = v;
                else
                    batch->Vert() = v;
            }
            if constexpr (SW)
                swPoly(clipped, i32(n));
            else
            {
                for (i32 j = 2; j < i32(n); ++j)
                    batch->Triangle(0, j, j - 1);
                agiTexSorter::EndVerts();
            }
        }
        if constexpr (SW && UV)
            agiCurState.SetFogMode(fog);
    }
}
}
"""
