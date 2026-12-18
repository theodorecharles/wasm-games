"""Open1560 bound template lookup, packed BND2 paging and relocation."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 bound loader assembly")
    for name in ("BoundBytesPaged", "BoundsPaged"):
        if assembly.count(f"\n?{name}@@3HA dd ?\n") != 1:
            raise ValueError(f"Unexpected Open1560 bound counter {name}")
    return _CPP


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 game.asm.
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "data7/global.h"
#include "data7/str.h"
#include <algorithm>
#include "data7/cache.h"
#include "stream/stream.h"
#include "stream/fsystem.h"
#include "stream/hfsystem.h"
#include "vector7/geomath.h"
#include "vector7/algmath.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <sys/stat.h>
#include "data7/hash.h"
#include "mmdyna/bndtmpl.h"
#include "mmdyna/bndtmpl2.h"
#include "mmdyna/poly.h"
#include <cstdint>
#include <cstring>
#include <limits>
#include <string>
#include <type_traits>
#include <vector>

static_assert(sizeof(Vector3) == 12 && sizeof(mmPolygon) == 76);
static_assert(sizeof(void*) == 4 && sizeof(isize) == sizeof(i32));
static_assert(std::is_trivially_copyable_v<mmPolygon>);
extern HashTable mmBoundTemplates;
i32 BoundBytesPaged {};
i32 BoundsPaged {};

namespace {
// The first 16 file bytes identify the format and requested origin. The
// pager starts after them. This file layout is independent of the optional
// development fields and the standalone size of b32.
struct BoundPageHeader
{
    i32 x, y, z;
    Vector3 center;
    f32 radius, radiusSquared;
    Vector3 low, high;
    u32 vertices;
    i32 polygons, hot1, hot2, edges;
    f32 xScale, zScale;
    i32 bucketEntries;
    f32 heightScale;
    u32 cacheSize;
};
static_assert(sizeof(BoundPageHeader) == 96 && offsetof(BoundPageHeader, cacheSize) == 92);

struct BoundPageLayout
{
    u32 polygons, cells, cacheSize;
    bool grid;

    bool read(const BoundPageHeader& h, usize available, bool writing = false)
    {
        if (h.polygons < 0 || h.hot2 < 0 || h.edges < 0)
            return false;
        polygons = u32(h.polygons) + 1; // slot 0 also appears in the file
        grid = h.x && h.y && h.z;
        if (grid && (h.x < 0 || h.z < 0 || h.bucketEntries < 0))
            return false;
        const u64 gridCells = grid ? u64(h.x) * u32(h.z) : 0;
        if (gridCells > std::numeric_limits<u32>::max())
            return false;
        cells = u32(gridCells);
        // Serialized arrays are tightly packed. DataCache::Allocate rounds
        // each allocation independently to an eight-byte boundary.
        u64 payload = 0, storage = 0;
        auto reserve = [&](u64 bytes) {
            payload += bytes;
            storage += (bytes + 7) & ~u64(7);
        };
        reserve(u64(h.vertices) * sizeof(Vector3));
        reserve(u64(polygons) * sizeof(mmPolygon));
        reserve(u64(h.hot2) * sizeof(Vector3));
        reserve(u64(h.edges) * sizeof(u32));
        reserve(u64(h.edges) * sizeof(u32));
        reserve(u64(h.edges) * sizeof(Vector3));
        reserve(u64(h.edges) * sizeof(f32));
        if (grid)
        {
            reserve(u64(h.z) * sizeof(u32));
            reserve(gridCells * sizeof(u16));
            reserve(u64(h.bucketEntries) * sizeof(u16));
            reserve(gridCells);
        }
        if (payload > available)
            return false;
        // Visit stamps and flags are runtime scratch, absent from the file.
        reserve(u64(polygons) * sizeof(u16));
        reserve(polygons);
        const u64 size = writing ? storage : h.cacheSize;
        if (storage > size || size > std::numeric_limits<u32>::max() - 7u)
            return false;
        cacheSize = u32(size);
        return true;
    }
};

void applyHeader(mmBoundTemplate& b, const BoundPageHeader& h)
{
    b.XDim = h.x;
    b.YDim = h.y;
    b.ZDim = h.z;
    b.Center = h.center;
    b.Radius = h.radius;
    b.RadiusSqr = h.radiusSquared;
    b.BBMin = h.low;
    b.BBMax = h.high;
    b.NumVerts = h.vertices;
    b.NumPolys = h.polygons;
    // Only hot2 positions are serialized. A nonzero hot1 is historical
    // metadata from the optional HOT_VERTS group. The collision loop
    // transforms hot1 + hot2 entries, so it must see only resident points.
    b.NumHotVerts1 = 0;
    b.NumHotVerts2 = h.hot2;
    b.NumEdges = h.edges;
    b.XScale = h.xScale;
    b.ZScale = h.zScale;
    b.HeightScale = h.heightScale;
    b.RowOffsets = nullptr;
    b.BucketOffsets = b.RowBuckets = nullptr;
    b.FixedHeights = nullptr;
}

template <typename Visit>
void visitArrays(mmBoundTemplate& b, const BoundPageHeader& h, const BoundPageLayout& layout, Visit visit)
{
    visit(b.Verts, b.NumVerts);
    visit(b.Polygons, layout.polygons);
    visit(b.HotVerts, b.NumHotVerts2);
    visit(b.EdgeVerts1, b.NumEdges);
    visit(b.EdgeVerts2, b.NumEdges);
    visit(b.EdgePlaneNs, b.NumEdges);
    visit(b.EdgePlaneDs, b.NumEdges);
    if (layout.grid)
    {
        visit(b.RowOffsets, b.ZDim);
        visit(b.BucketOffsets, layout.cells);
        visit(b.RowBuckets, h.bucketEntries);
        visit(b.FixedHeights, layout.cells);
    }
}
}

RcOwner<mmBoundTemplate> mmBoundTemplate::GetBoundTemplate(aconst char* name, aconst char* part,
    Vector3* origin, i32 resident, i32 x, i32 y, i32 z, i32 edges)
{
    // The old CRT formats a null %s as "(null)".
    std::string key(name ? name : "(null)");
    key.push_back('_');
    key.append(part ? part : "(null)");
    auto* result = static_cast<mmBoundTemplate*>(mmBoundTemplates.Access(key.c_str()));
    if (!result)
    {
        Ptr<mmBoundTemplate> fresh {new mmBoundTemplate};
        if (!fresh->Load(const_cast<char*>(name), const_cast<char*>(part), origin,
                resident, x, y, z, 0, edges))
            return nullptr;
        fresh->Name = key.c_str();
        result = fresh.release();
        mmBoundTemplates.Insert(result->Name.get(), result);
    }
    return AddRc(result);
}

void mmBoundTemplate::PageOutCallback(void* context, i32 delta)
{
    auto& b = *static_cast<mmBoundTemplate*>(context);
    PointerFixup(b.Verts, delta);
    PointerFixup(b.Polygons, delta);
    PointerFixup(b.HotVerts, delta);
    PointerFixup(b.EdgeVerts1, delta);
    PointerFixup(b.EdgeVerts2, delta);
    PointerFixup(b.EdgePlaneNs, delta);
    PointerFixup(b.EdgePlaneDs, delta);
    PointerFixup(b.RowOffsets, delta);
    PointerFixup(b.BucketOffsets, delta);
    PointerFixup(b.RowBuckets, delta);
    PointerFixup(b.FixedHeights, delta);
    PointerFixup(b.field_70, delta);
    PointerFixup(b.field_74, delta);
    if (!delta)
        b.PageState = 0;
}

void mmBoundTemplate::DoPageIn()
{
    constexpr u32 skip = 0x10;
    if (PagerInfo.Size < skip + sizeof(BoundPageHeader))
    {
        PageState = 0;
        return;
    }
    std::vector<u8> data(PagerInfo.Size - skip);
    PagerInfo.Read(data.data(), skip, 0);
    BoundsPaged = i32(u32(BoundsPaged) + 1);
    BoundBytesPaged = i32(u32(BoundBytesPaged) + u32(data.size()));
    BoundPageHeader h;
    std::memcpy(&h, data.data(), sizeof(h));
    BoundPageLayout layout;
    if (!layout.read(h, data.size() - sizeof(h)))
    {
        PageState = 0;
        return;
    }
    applyHeader(*this, h);
    auto relocate = [](void* obj, isize delta) { mmBoundTemplate::PageOutCallback(obj, i32(delta)); };
    if (!CACHE.BeginObject(&Handle, relocate, this, layout.cacheSize))
    {
        PageState = 0;
        return;
    }

    const u8* cursor = data.data() + sizeof(h);
    auto copy = [&](auto*& destination, u32 count) {
        const u32 bytes = count * sizeof(*destination);
        using Pointer = std::remove_reference_t<decltype(destination)>;
        destination = static_cast<Pointer>(CACHE.Allocate(Handle, bytes));
        if (bytes)
            std::memcpy(destination, cursor, bytes);
        cursor += bytes;
    };
    visitArrays(*this, h, layout, copy);
    field_70 = static_cast<u16*>(CACHE.Allocate(Handle, layout.polygons * sizeof(u16)));
    field_74 = static_cast<u8*>(CACHE.Allocate(Handle, layout.polygons));
    // Evicted cache bytes may still hold visit stamps from another object.
    std::memset(field_70, 0, layout.polygons * sizeof(u16));
    std::memset(field_74, 0, layout.polygons);
    PageState = 2;
    CACHE.EndObject(Handle);
}
'''

_CPP += r'''
mmPolygon::mmPolygon()
    : RoomId {}, MtlIndex {}, Flags {}, VertIndices {}, PlaneEdges {}, PlaneN {0, 1, 0}, PlaneD {}
{
}

void mmBoundTemplate::InitGeometry(i32 vertices, i32 polygons)
{
    Verts = new Vector3[vertices];
    Polygons = new mmPolygon[polygons + 1];
    NumVerts = 0;
    NumPolys = 0;
}

void mmBoundTemplate::AddTriangle(i32 a, i32 b, i32 c, i32 room, i32 material)
{
    if (Verts[a] == Verts[b] || Verts[a] == Verts[c] || Verts[b] == Verts[c])
        return;
    mmPolygon& face = Polygons[++NumPolys];
    face.RoomId = u16(room);
    face.MtlIndex = u8(material);
    face.Flags &= ~4;
    face.VertIndices[0] = i16(a);
    face.VertIndices[1] = i16(b);
    face.VertIndices[2] = i16(c);
    face.Init();
}

void mmBoundTemplate::AddQuad(i32 a, i32 b, i32 c, i32 d, i32 room, i32 material)
{
    if (Verts[a] == Verts[b] || Verts[a] == Verts[c] || Verts[a] == Verts[d])
        return AddTriangle(b, c, d, room, material);
    if (Verts[b] == Verts[c] || Verts[b] == Verts[d])
        return AddTriangle(a, c, d, room, material);
    if (Verts[c] == Verts[d])
        return AddTriangle(a, b, c, room, material);
    if (!IsQuadCoplanar(Verts[a], Verts[b], Verts[c], Verts[d]))
    {
        AddTriangle(a, b, c, room, material);
        AddTriangle(a, c, d, room, material);
        Polygons[NumPolys].Flags |= 8;
        return;
    }
    mmPolygon& face = Polygons[++NumPolys];
    face.RoomId = u16(room);
    face.MtlIndex = u8(material);
    face.Flags |= 4;
    face.VertIndices[0] = i16(a);
    face.VertIndices[1] = i16(b);
    face.VertIndices[2] = i16(c);
    face.VertIndices[3] = i16(d);
    face.Init();
}

namespace {
char boundTableName[64] {};
char boundTableGroup[64] {};

struct BoundFileHeader
{
    u32 magic;
    Vector3 offset;
    BoundPageHeader page;
};
static_assert(sizeof(BoundFileHeader) == 112 && offsetof(BoundFileHeader, page) == 16);
constexpr u32 boundMagic = 0x424e4432;

template <typename Input>
bool readBound(mmBoundTemplate& b, Input& input, const Vector3& origin)
{
    BoundFileHeader file;
    if (input.Read(&file, sizeof(file)) != sizeof(file) || file.magic != boundMagic)
        return false;
    const double dx = double(file.offset.x) - origin.x;
    const double dy = double(file.offset.y) - origin.y;
    const double dz = double(file.offset.z) - origin.z;
    if (!(dx * f32(dx) + dy * dy + dz * f32(dz) < 1.e-6))
        return false;
    BoundPageLayout layout;
    const auto& h = file.page;
    const i32 size = input.Size();
    if (size < i32(sizeof(file)) || !layout.read(h, size - sizeof(file)))
        return false;
    applyHeader(b, h);
    mmBoundTemplate::NumIndexs = h.bucketEntries;
    visitArrays(b, h, layout, [&](auto*& dst, u32 count) {
        using Element = std::remove_reference_t<decltype(*dst)>;
        dst = input.template ReadMapped<Element>(count);
    });
    b.field_70 = new u16[layout.polygons] {};
    b.field_74 = new u8[layout.polygons] {};
    return true;
}

template <typename Output>
bool writeBound(mmBoundTemplate& b, Output& output, const Vector3& origin)
{
    BoundFileHeader file {boundMagic, origin, {
        b.XDim, i32(b.YDim), b.ZDim, b.Center, b.Radius, b.RadiusSqr, b.BBMin, b.BBMax, b.NumVerts,
        b.NumPolys, b.NumHotVerts1, b.NumHotVerts2, b.NumEdges, b.XScale, b.ZScale,
        mmBoundTemplate::NumIndexs, b.HeightScale, 0}};
    BoundPageLayout layout;
    if (!layout.read(file.page, std::numeric_limits<isize>::max() - sizeof(file), true))
        return false;
    file.page.cacheSize = layout.cacheSize;
    bool ok = output.Write(&file, sizeof(file)) == sizeof(file);
    visitArrays(b, file.page, layout, [&](auto*& src, u32 count) {
        isize bytes = isize(count * sizeof(*src));
        if (bytes && ok)
            ok = output.Write(src, bytes) == bytes;
    });
    return ok;
}

i32 roomId(const DLPGroup& group)
{
    if (!std::strncmp(group.Name, "CULL", 4))
        return std::atoi(group.Name + 4);
    if (!std::strncmp(group.Name, "HITID", 5))
        return std::atoi(group.Name + 5);
    return 0;
}

bool linePatch(const DLPPatch& p)
{
    return (p.Flags & DLPPatch::Flags_Enabled) && p.SRes > 1 && p.TRes == 1 &&
        (p.SRes == 2 || !(p.Flags & DLPPatch::Flags_Flag8));
}

bool facePatch(const DLPPatch& p)
{
    return p.SRes > 2 && p.TRes == 1 && (p.Flags & DLPPatch::Flags_Flag8);
}

template <typename Index>
void addPatch(mmBoundTemplate& b, const DLPPatch& p, Index index, i32 room, i32 material)
{
    if (p.SRes > 1 && p.TRes > 1)
    {
        for (i32 col = 1; col < p.SRes; ++col)
            for (i32 row = 1; row < p.TRes; ++row)
            {
                i32 corner = row * p.SRes + col;
                b.AddQuad(index(corner - p.SRes - 1), index(corner - p.SRes),
                    index(corner), index(corner - 1), room, material);
            }
    }
    else if (facePatch(p))
    {
        if (p.NumVertices == 4)
            b.AddQuad(index(0), index(1), index(2), index(3), room, material);
        else
            for (i32 i = 2; i < p.NumVertices; ++i)
                b.AddTriangle(index(0), index(i - 1), index(i), room, material);
    }
}
}
'''

_CPP += r'''
i32 mmBoundTemplate::Load(char* name, char* part, Vector3* origin, i32 resident, i32 x, i32 y, i32 z,
    i32 ignoreRooms, i32 deriveEdges)
{
    const Vector3 offset = origin ? *origin : Vector3 {0,0,0};
    std::string geo = std::string("geo/") + name + ".geo";
    const std::string base = std::string("bnd/") + name;
    std::string path = (part ? base + "/" + part : base) + ".bnd";
    if (!DevelopmentMode && !resident && (EnablePaging & ARTS_PAGE_BOUNDS))
    {
        PagerInfo_t pager {};
        if (FileSystem::PagerInfoAny(path.c_str(), pager))
        {
            PagerInfo = pager;
            return 1;
        }
    }
    if (!DevelopmentMode || !OutOfDate(path.data(), geo.data()))
    {
        if (Ptr<Stream> input {arts_fopen(path.c_str(), "r")})
        {
            if (readBound(*this, *input, offset))
            {
                PageState = 2;
                return 1;
            }
            Warningf("Bound file '%s/%s' format or offset doesn't match, regenerating.",
                name, part ? part : "(null)");
        }
    }
    DLPTemplate* model = GetDLPTemplate(name);
    if (!model)
        return 0;
    model->Restrict(part);
    DLPGroup* selected = model->GroupExists(part);
    if (part && !selected)
    {
        Warningf("mmBoundTemplate::Load: no group '%s' in '%s'", part, name);
        model->Release();
        return 0;
    }
    {
        DLPGroup group(model, selected);
        i32 vertices = 0, polygons = 0;
        for (i32 i = 0; i < group.NumPatches; ++i)
        {
            const DLPPatch& p = model->Patches[group.PatchIndices[i]];
            vertices += p.NumVertices;
            if (p.SRes > 1 && p.TRes > 1)
                polygons += 2 * (p.SRes - 1) * (p.TRes - 1);
            else if (facePatch(p))
                polygons += p.NumVertices - 2;
        }
        InitGeometry(vertices, polygons);
        std::vector<i32> rooms(model->NumPatches + 1);
        if (!ignoreRooms)
            for (i32 i = 0; i < model->NumGroups; ++i)
            {
                const auto& tag = model->Groups[i];
                const i32 id = roomId(tag);
                if (!id)
                    continue;
                for (i32 j = 0; j < tag.NumPatches; ++j)
                {
                    const i32 patch = tag.PatchIndices[j];
                    if (patch >= model->NumPatches)
                        Abortf("idx >= 0 && idx < SHAPE->NumPatches");
                    rooms[patch] = id;
                }
            }

        VertPtr = Verts;
        std::vector<i32> remap(model->NumVertices);
        for (i32 i = 0; i < group.NumVertices; ++i)
        {
            const u16 id = group.VertexIndices[i];
            remap[id] = i;
            Verts[NumVerts++] = model->Vertices[id] - offset;
        }
        field_70 = new u16[polygons + 1] {};
        field_74 = new u8[polygons + 1] {};
        for (i32 i = 0; i < group.NumPatches; ++i)
        {
            const u16 id = group.PatchIndices[i];
            auto& p = model->Patches[id];
            auto index = [&](i32 n) { return remap[p.Vertices[n].Id]; };
            addPatch(*this, p, index, rooms[id], i16(model->PhysIds[p.PhysIdx]));
        }

        if (deriveEdges)
            ComputeEdges();
        else
        {
            NumEdges = 0;
            for (i32 i = 0; i < model->NumPatches; ++i)
            {
                const auto& p = model->Patches[i];
                if (linePatch(p))
                    NumEdges += p.NumVertices - 1;
            }
            if (NumEdges)
            {
                EdgeVerts1 = new u32[NumEdges];
                EdgeVerts2 = new u32[NumEdges];
                std::vector<u32> hot(model->NumVertices);
                for (i32 i = 0; i < model->NumPatches; ++i)
                {
                    const auto& p = model->Patches[i];
                    if (linePatch(p))
                        for (i32 j = 0; j < p.NumVertices; ++j)
                            hot[p.Vertices[j].Id] = 1;
                }
                for (auto& id : hot)
                    if (id)
                        id = ++NumHotVerts2;
                DLPGroup* extra = model->GroupExists("HOT_VERTS");
                if (extra)
                    NumHotVerts1 = extra->NumVertices;
                HotVerts = new Vector3[NumHotVerts2 + NumHotVerts1];
                for (i32 i = 0; i < model->NumVertices; ++i)
                    if (hot[i])
                        HotVerts[hot[i] - 1] = model->Vertices[i] - offset;
                // The original appends HOT_VERTS in model coordinates, and
                // only the line vertices are serialized into the BND file.
                for (i32 i = 0; i < NumHotVerts1; ++i)
                    HotVerts[NumHotVerts2 + i] = model->Vertices[extra->VertexIndices[i]];
                i32 cursor = 0;
                for (i32 i = 0; i < model->NumPatches; ++i)
                {
                    const auto& p = model->Patches[i];
                    if (linePatch(p))
                        for (i32 j = 1; j < p.NumVertices; ++j)
                        {
                            EdgeVerts1[cursor] = hot[p.Vertices[j - 1].Id] - 1;
                            EdgeVerts2[cursor] = hot[p.Vertices[j].Id] - 1;
                            ++cursor;
                        }
                }
            }
        }
        ComputeBounds();
        ComputeEdgeNormals();
    }
    if (x && y && z)
    {
        if (MakeTableStats)
        {
            std::snprintf(boundTableName, sizeof(boundTableName), "%s", name);
            std::snprintf(boundTableGroup, sizeof(boundTableGroup), "%s", part ? part : "(null)");
        }
        MakeTable(x, y, z);
    }
    else
        HeightScale = 0;
    model->Release();
    if (DevelopmentMode)
    {
        if (part)
            ::mkdir(FQN(base.c_str()), 0755);
        if (Ptr<Stream> output {arts_fopen(path.c_str(), "w")})
            if (!writeBound(*this, *output, offset))
                Warningf("Failed writing bound file '%s'", path.c_str());
    }
    PageState = 2;
    return 1;
}
'''

_CPP += r'''
namespace {
double boundDot(const Vector3& a, const Vector3& b)
{
    return (double(a.y) * b.y + double(a.z) * b.z) + double(a.x) * b.x;
}
}

void mmPolygon::Init()
{
    // Use the three vertices around the corner nearest a right angle.
    const i32 count = GetNumVerts();
    auto at = [&](i32 n) -> const Vector3& {
        return mmBoundTemplate::VertPtr[VertIndices[n % count]];
    };
    f32 best = 2;
    i32 corner = 0;
    for (i32 i = 0; i < count; ++i)
    {
        const Vector3 left = ~(at(i) - at(i + 1));
        const Vector3 right = at(i + 2) - at(i + 1);
        const double angle = std::fabs(boundDot(left, right) * right.InvMag());
        if (angle < best)
        {
            best = f32(angle);
            corner = i;
        }
    }
    const Vector3& center = at(corner + 1);
    PlaneN = ~((at(corner + 2) - center) % (at(corner) - center));
    PlaneD = f32(-boundDot(center, PlaneN));
    Flags &= ~3;
    const f32 x = std::fabs(PlaneN.x), y = std::fabs(PlaneN.y), z = std::fabs(PlaneN.z);
    f32 sign;
    if (x >= y && x >= z)
        sign = PlaneN.x < 0 ? -1.f : 1.f;
    else if (y >= x && y >= z)
    {
        Flags |= 2;
        sign = PlaneN.y > 0 ? -1.f : 1.f;
    }
    else
    {
        Flags |= 1;
        sign = PlaneN.z < 0 ? -1.f : 1.f;
    }
    for (i32 i = 0; i < count; ++i)
    {
        const Vector3& first = at(i);
        const Vector3& second = at(i + 1);
        const f32 a = (Flags & 3) ? first.x : first.y;
        const f32 b = (Flags & 1) ? first.y : first.z;
        const f32 u = (Flags & 3) ? second.x : second.y;
        const f32 v = (Flags & 1) ? second.y : second.z;
        Vector3& line = PlaneEdges[i];
        line.x = -(v - b) * sign;
        line.y = (u - a) * sign;
        line.z = f32(double(a) * line.x + double(b) * (double(u) - a) * sign);
        line *= invsqrtf_fast(f32(double(line.x) * line.x + double(line.y) * line.y));
    }
}

void mmBoundTemplate::ComputeEdgeNormals()
{
    if (!NumEdges)
        return;
    if (EdgePlaneNs)
    {
        Warningf("mmBoundTemplate::ComputeEdgeNormals called twice!.\n");
        return;
    }
    EdgePlaneNs = new Vector3[NumEdges];
    EdgePlaneDs = new f32[NumEdges];
    for (i32 i = 0; i < NumEdges; ++i)
    {
        const u32 a = EdgeVerts1[i], b = EdgeVerts2[i];
        bool forward = false, reverse = false;
        Vector3 left {}, right {};
        for (i32 j = 1; j <= NumPolys && !(forward && reverse); ++j)
        {
            const auto& p = Polygons[j];
            const i32 count = p.GetNumVerts();
            auto contains = [&](u32 start, u32 end) {
                for (i32 k = 0; k < count; ++k)
                    if (u32(p.VertIndices[k]) == start && u32(p.VertIndices[(k + 1) % count]) == end)
                        return true;
                return false;
            };
            if (contains(a, b))
            {
                forward = true;
                left = p.PlaneN;
            }
            else if (contains(b, a))
            {
                reverse = true;
                right = p.PlaneN;
            }
        }
        if (!forward && !reverse)
        {
            // Original returns at the first unpaired edge. Give the
            // remaining entries the same disabled value before returning.
            for (i32 n = i; n < NumEdges; ++n)
            {
                EdgePlaneNs[n] = {1,0,0};
                EdgePlaneDs[n] = 2;
            }
            return;
        }
        if (!forward)
            left = -right;
        if (!reverse)
            right = -left;
        const Vector3 edge = HotVerts[b] - HotVerts[a];
        Vector3& normal = EdgePlaneNs[i];
        normal = right + left;
        double length2 = boundDot(normal, normal);
        if (length2 < 1.e-6)
        {
            normal = right % edge;
            length2 = boundDot(normal, normal);
        }
        const double inverse = 1.0 / std::sqrt(length2);
        normal = {f32(normal.x * inverse), f32(normal.y * inverse), f32(normal.z * inverse)};
        EdgePlaneDs[i] = boundDot(normal % edge, right) < 0 ? f32(boundDot(normal, right)) : 2.f;
    }
}
'''

_CPP += r'''
namespace {
void buildBox(mmBoundTemplate& b, i32 count, Vector3* points)
{
    Vector3 lo, hi;
    GetBoundInfo(count, points, &lo, &hi, nullptr, nullptr);
    auto pad = [](f32& low, f32& high) {
        const double missing = 0.2 - (double(high) - low);
        if (missing > 0)
        {
            low = f32(low - missing * 0.5);
            high = f32(high + missing * 0.5);
        }
    };
    pad(lo.x, hi.x);
    pad(lo.y, hi.y);
    pad(lo.z, hi.z);
    b.InitGeometry(8, 6);
    for (f32 y : {hi.y, lo.y})
    {
        b.Verts[b.NumVerts++] = {hi.x, y, hi.z};
        b.Verts[b.NumVerts++] = {hi.x, y, lo.z};
        b.Verts[b.NumVerts++] = {lo.x, y, lo.z};
        b.Verts[b.NumVerts++] = {lo.x, y, hi.z};
    }
    mmBoundTemplate::VertPtr = b.Verts;
    b.field_74 = new u8[7] {};
    b.field_70 = new u16[7] {};
    b.AddQuad(0, 1, 2, 3, 0, 0);
    b.AddQuad(0, 4, 5, 1, 0, 0);
    b.AddQuad(0, 3, 7, 4, 0, 0);
    b.AddQuad(2, 6, 7, 3, 0, 0);
    b.AddQuad(1, 5, 6, 2, 0, 0);
    b.AddQuad(4, 7, 6, 5, 0, 0);
    b.NumEdges = 12;
    b.HotVerts = b.Verts;
    b.NumHotVerts2 = 8;
    b.EdgeVerts1 = new u32[12] {0,1,2,3, 4,7,6,5, 0,1,2,3};
    b.EdgeVerts2 = new u32[12] {1,2,3,0, 7,6,5,4, 4,5,6,7};
    b.ComputeBounds();
    b.ComputeEdgeNormals();
}
}

mmBoundTemplate* mmBoundTemplate::MakeBox(char* name, char* part, i32 count, Vector3* points, Vector3*)
{
    std::string key(name ? name : "(null)");
    key.push_back('_');
    key.append(part ? part : "(null)");
    auto* result = static_cast<mmBoundTemplate*>(mmBoundTemplates.Access(key.c_str()));
    if (result)
    {
        result->AddRef();
        return result;
    }
    result = new mmBoundTemplate;
    result->AddRef();
    buildBox(*result, count, points);
    result->Name = key.c_str();
    mmBoundTemplates.Insert(result->Name.get(), result);
    result->PageState = 2;
    return result;
}
'''

_CPP += r'''
void mmPolygon::PlotTriangle(i32 a, i32 b, i32 c, mmBoundTemplate* t, i32 index)
{
    if (mmBoundTemplate::VertPtr != t->Verts)
        Abortf("mmBoundTemplate::VertPtr==t->Verts");
    const f32 scaleX = f32(t->XDim / (double(t->BBMax.x) - t->BBMin.x));
    const double scaleZ = t->ZDim / (double(t->BBMax.z) - t->BBMin.z);
    auto project = [&](i32 corner) {
        const Vector3& p = t->Verts[VertIndices[corner]];
        return Vector3 {f32((double(p.x) - t->BBMin.x) * scaleX), 0,
                        f32((double(p.z) - t->BBMin.z) * scaleZ)};
    };
    Vector3 top = project(a), mid = project(b), low = project(c);
    if (mid.z >= top.z && mid.z >= low.z)
        std::swap(top, mid);
    else if (low.z >= top.z && low.z >= mid.z)
        std::swap(top, low);
    if (low.z >= mid.z)
        std::swap(mid, low);

    auto slope = [](const Vector3& p, const Vector3& q) {
        return p.z == q.z ? 0.f : f32((double(q.x) - p.x) / (double(p.z) - q.z));
    };
    const f32 tm = slope(top, mid), tl = slope(top, low), ml = slope(mid, low);
    const i32 tRow = i32(top.z), mRow = i32(mid.z), lRow = i32(low.z);
    // Cover the full strip swept by both edges between successive rows.
    auto interior = [&](const Vector3& first, i32 end, f32 left, f32 right, f32 dl, f32 dr) {
        const i32 start = i32(first.z);
        if (start - end < 2)
            return;
        if (dl > 0) left -= dl;
        if (dr < 0) right -= dr;
        const double fraction = double(first.z) - start;
        left = f32(left + fraction * dl);
        right = f32(right + fraction * dr);
        for (i32 row = start - 1; row > end; --row)
        {
            left += dl;
            right += dr;
            PlotScan(i32(left), i32(right), row, t, index);
        }
    };
    interior(top, mRow, top.x, top.x, std::min(tm, tl), std::max(tm, tl));
    const double crossing = tRow == lRow ? top.x :
        top.x + (double(mid.z) - top.z) / (double(low.z) - top.z) * (double(low.x) - top.x);
    if (mid.x > crossing)
        interior(mid, lRow, f32(crossing), mid.x, tl, ml);
    else
        interior(mid, lRow, mid.x, f32(crossing), ml, tl);

    // Rows containing vertices include all their incident intersections,
    // including horizontal edges and triangles fitting entirely in one row.
    const f32 tf = top.z - tRow, mf = mid.z - mRow, lf = low.z - lRow;
    const f32 fromTop = f32(top.x + double(tf) * tl);
    const f32 fromLow = f32(low.x - double(1.f - lf) * tl);
    const f32 toMid = f32(mid.x - double(1.f - mf) * tm);
    const f32 fromMid = f32(mid.x + double(mf) * ml);
    auto strip = [&](i32 row, std::initializer_list<f32> coordinates) {
        auto range = std::minmax(coordinates);
        PlotScan(i32(range.first), i32(range.second), row, t, index);
    };
    if (tRow == lRow)
        strip(tRow, {top.x, mid.x, low.x});
    else if (tRow == mRow)
        strip(tRow, {top.x, mid.x, fromTop, fromMid});
    else if (mRow == lRow)
        strip(mRow, {mid.x, low.x, toMid, fromLow});
    if (tRow != mRow)
        strip(tRow, {top.x, fromTop, f32(top.x + double(tf) * tm)});
    if (mRow != tRow && mRow != lRow)
        strip(mRow, {mid.x, toMid, fromMid, f32(crossing + double(mf) * tl),
                     f32(crossing - double(1.f - mf) * tl)});
    if (lRow != mRow)
        strip(lRow, {low.x, fromLow, f32(low.x - double(1.f - lf) * ml)});
}

namespace {
constexpr i32 boundBucketSize = 80;
bool boundOverflow {};
i32 boundErrorCount {};
std::vector<u16> boundBucketCounts;
}

void mmBoundTemplate::AddIndex(i32 x, i32 z, i32 p)
{
    if (!p || p > 65535)
        Abortf("p && p <= 65535");
    const i32 cell = z * XDim + x;
    auto* bucket = ConstructionTable + cell * boundBucketSize;
    for (i32 i = 0; i < boundBucketSize; ++i)
    {
        if (bucket[i] == p)
            return;
        if (!bucket[i])
        {
            bucket[i] = u16(p);
            ++NumIndexs;
            if (DevelopmentMode)
                ++boundBucketCounts[cell];
            return;
        }
    }
    boundOverflow = true;
    ++boundErrorCount;
    if (boundErrorCount == 25)
        Errorf("mmBoundTemplate::AddIndex() - More than 25 errors, I'll stop bugging you about it.");
    if (boundErrorCount <= 25)
        Errorf("mmBoundTemplate::AddIndex()- Overflow, %d avail, Res %dx%d x,z,p=(%d,%d,%d)",
            boundBucketSize, XDim, ZDim, x, z, p);
}

void mmBoundTemplate::MakeTable(i32 x, i32 y, i32 z)
{
    if (!MakeTableStats)
    {
        const std::string path = std::string(ProjPath) + "/bounds.csv";
        Ptr<Stream> stats {arts_fopen(path.c_str(), "w")};
        MakeTableStats = stats.release();
    }
    for (i32 attempt = 0; attempt < 25; ++attempt)
    {
        const double factor = 1.0 + attempt * 0.5;
        XDim = i32(x * factor);
        ZDim = i32(z * factor);
        boundOverflow = false;
        boundBucketCounts.assign(XDim * ZDim, 0);
        DoMakeTable(XDim, y, ZDim);
        if (attempt == 24 && MakeTableStats)
        {
            const auto occupied = std::count_if(boundBucketCounts.begin(), boundBucketCounts.end(),
                                                 [](u16 n) { return n != 0; });
            arts_fprintf(MakeTableStats, ",%s%s", boundTableName, boundTableGroup);
            arts_fprintf(MakeTableStats, ",%d,%d", XDim, ZDim);
            arts_fprintf(MakeTableStats, ",%.02f", double(NumIndexs) / occupied);
            arts_fprintf(MakeTableStats, ",%d\n", NumPolys);
        }
        if (!boundOverflow)
            break;
    }
    // This scratch array cannot outlive a reset of the city heap.
    std::vector<u16>().swap(boundBucketCounts);
}

void mmBoundTemplate::DoMakeTable(i32 x, i32 y, i32 z)
{
    XDim = x;
    YDim = y;
    ZDim = z;
    VertPtr = Verts;
    const i32 cells = XDim * ZDim;
    ConstructionTable = new u16[usize(cells) * boundBucketSize] {};
    MaxPerBucket = 0;
    NumIndexs = 1;
    for (i32 p = 1; p <= NumPolys; ++p)
        Polygons[p].Plot(this, p);
    delete[] RowOffsets;
    delete[] BucketOffsets;
    delete[] RowBuckets;
    delete[] FixedHeights;
    RowOffsets = new u32[ZDim];
    BucketOffsets = new u16[cells];
    RowBuckets = new u16[NumIndexs] {};
    std::vector<f32> heights(cells);
    XScale = f32(XDim / (double(BBMax.x) - BBMin.x));
    ZScale = f32(ZDim / (double(BBMax.z) - BBMin.z));
    f32 globalMaxY = 0;
    u32 current = 1;
    for (i32 row = 0; row < ZDim; ++row)
    {
        RowOffsets[row] = current - 1;
        for (i32 col = 0; col < XDim; ++col)
        {
            const i32 cell = row * XDim + col;
            const auto* bucket = ConstructionTable + cell * boundBucketSize;
            const u32 relative = current - RowOffsets[row];
            if (relative > 65535)
                Abortf("CurrentIndex - RowOffsets[z] <= 65535");
            BucketOffsets[cell] = bucket[0] ? u16(relative) : 0;
            f32 height = -999999.f;
            for (i32 k = 0; k < boundBucketSize && bucket[k]; ++k)
            {
                if (bucket[k] >= 0x8000)
                    Abortf("Bucket[b] < 0x8000");
                RowBuckets[current++] = bucket[k];
                const f32 top = Polygons[bucket[k]].MaxY(
                    f32(double(col) / XScale + BBMin.x), f32(double(row) / ZScale + BBMin.z),
                    f32(double(col + 1) / XScale + BBMin.x), f32(double(row + 1) / ZScale + BBMin.z));
                height = std::max(height, top);
            }
            if (bucket[0])
                RowBuckets[current - 1] |= 0x8000;
            heights[cell] = height;
            globalMaxY = std::max(globalMaxY, height);
        }
    }
    if (u32(NumIndexs) != current)
        Abortf("NumIndexs == CurrentIndex");
    FixedHeights = new u8[cells];
    // x87 truncates towards zero while encoding the height table. Round
    // down locally to avoid changing the rest of the engine's FP mode.
    HeightScale = globalMaxY / 255.f;
    if (double(HeightScale) * 255 > globalMaxY)
        HeightScale = std::nextafter(HeightScale, 0.f);
    if (double(HeightScale) * 255 > globalMaxY)
        Abortf("HeightScale * 255 <= globalMaxY");
    Displayf("globalMaxY = %f, HeightScale = %f", globalMaxY, HeightScale);
    for (i32 i = 0; i < cells; ++i)
    {
        FixedHeights[i] = heights[i] > 0 && HeightScale > 0 ?
            u8(std::min(255., double(heights[i]) / HeightScale)) : 0;
        if (double(FixedHeights[i]) * HeightScale > heights[i] && heights[i] > 0)
            Abortf("FixedHeights[z] * HeightScale <= Heights[z]");
    }
    delete[] ConstructionTable;
    ConstructionTable = nullptr;
}
'''
