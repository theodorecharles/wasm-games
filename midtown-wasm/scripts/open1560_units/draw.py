"""Open1560 dyna7 drawing, agiSurfRenderer vertex submission and clipping."""
from hashlib import sha256
import re
import struct

_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
_HEADER = "79e805cbbb3c9f2af5f86c4d33155742709d1f7fa2f1fbf8bcaf2975c9e733be"


def _gfx(text):
    # The camera fade uses these entry points even in standalone builds.
    # Leave the other developer visualization functions gated as before.
    if sha256(text.encode()).hexdigest() != _HEADER:
        raise ValueError("Unexpected Open1560 gfx.h")
    marker = "#ifdef ARTS_DEV_BUILD\n"
    begin, block = text.split(marker)
    declarations = re.findall(r"// \?Draw(?:Begin|Color|End|Line|Quad|Tri)@@[^\n]+\nARTS_IMPORT void [^\n]+;\n", block)
    if len(declarations) != 8:
        raise ValueError("Unexpected Open1560 draw declarations")
    for declaration in declarations:
        block = block.replace(declaration, "", 1)
    return (begin + "#if defined(ARTS_STANDALONE) || defined(ARTS_DEV_BUILD)\n" +
            "\n".join(declarations) + "#endif\n\n" + marker + block.lstrip("\n"))


_SURF_HEADER = "eddbde50f817507df8c044caa846aaf0b3f00d0cce129d965e8bf1b65d7a2bc2"


def _surfrender(text):
    if sha256(text.encode()).hexdigest() != _SURF_HEADER:
        raise ValueError("Unexpected Open1560 surface renderer header")
    return text.replace("struct agiSurface;", """struct agiSurface
{
    void* patch; // agiPatch for polygons and agiTexDef for cards
    u16 a, b, c, d;
    u32 flags;
};""").replace("private:\n", "private:\n    friend class agiZBufRenderer;\n", 1)


PORTS = {
    "dyna7/gfx.h": (_HEADER, _gfx),
    "agirend/surfrender.h": (_SURF_HEADER, _surfrender),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _PIN:
        raise ValueError("Unexpected Open1560 drawing source")
    word = assembly.split("\ndbl_620EB8 dq ", 1)[1].split("\n", 1)[0]
    if not re.fullmatch(r"0[0-9A-F]{16}r", word):
        raise ValueError("Invalid draw color multiplier")
    multiplier = struct.unpack("<d", int(word[:-1], 16).to_bytes(8, "little"))[0]
    if "\nflt_621500 dd 043800000r\n" not in assembly:
        raise ValueError("Invalid clipping multiplier")
    return _DRAW.replace("@SCALE@", multiplier.hex())


_DRAW = r'''// Generated from the pinned GPL-3.0 Open1560 dyna7 drawing procedures.
#include "dyna7/gfx.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "vector7/vector4.h"
#include "agirend/zbrender.h"
#include "agirend/rdlp.h"
#include "agi/texlib.h"
#include "agi/mtllib.h"
#include "vector7/algmath.h"
#include "data7/printer.h"
#include "agirend/projvtx.h"
#include "data7/quitf.h"
#include <utility>
#include <cstddef>
#include <cstring>

static_assert(sizeof(Vector3) == 12 && sizeof(Vector4) == 16 && sizeof(Matrix34) == 48);
static_assert(sizeof(agiVtx) == 32 && sizeof(Vector3*) == 4);
static_assert(offsetof(agiScreenVtx, w) == 12 && offsetof(agiScreenVtx, color) == 16 &&
              offsetof(agiScreenVtx, specular) == 20 && offsetof(agiScreenVtx, tu) == 24);
static_assert(sizeof(agiRefreshable) + offsetof(agiViewParameters, World) == 0xBC);
static_assert(sizeof(agiRendState) == 0x40 && sizeof(agiRendStateStruct) == 0x3C);
static_assert(offsetof(agiRendStateStruct, Mtl) == 0 && offsetof(agiRendStateStruct, Texture) == 4 &&
              offsetof(agiRendStateStruct, BlendSet) == 0x0C && offsetof(agiRendStateStruct, AlphaEnable) == 0x15 &&
              offsetof(agiRendStateStruct, ZEnable) == 0x18 && offsetof(agiRendStateStruct, ZWrite) == 0x19);

namespace {
Matrix34 previousWorld; // sym_790AF8
u32 lineEndColor {}, vertexColor {}; // sym_790A8C, sym_790A90
agiVtx lineVertices[2] {}, triangleVertices[3] {}, quadVertices[4] {};

u32 lowWord(double value)
{
    // __ftol truncates through a signed qword. Preserve the low word's
    // overflow into adjacent channels instead of clamping each component.
    if (!(value >= -0x1p63 && value < 0x1p63)) return 0;
    return static_cast<u32>(static_cast<i64>(value));
}

u32 colorWord(f32 component)
{
    return lowWord(double(component) * @SCALE@);
}

void litVertex(agiVtx& out, const Vector3& point, Vector3* normal, u32 color)
{
    // The input is an agiLitVtx. The original union header exposes only
    // its screen view. The word at 0x0C holds a normal pointer before projection.
    auto& data = out.Screen;
    data.x = point.x;
    data.y = point.y;
    data.z = point.z;
    std::memcpy(&data.w, &normal, sizeof(normal));
    data.color = color;
    data.specular = 0xffffffffu;
    // The original persistent scratch buffers leave UVs untouched.
}
}

void DrawBegin(aconst Matrix34& matrix)
{
    agiCurState.SetTexture(nullptr);
    agiCurState.SetMtl(nullptr);
    agiCurState.SetAlphaEnable(false);
    agiCurState.SetBlendSet(agiBlendSet::SrcAlpha_InvSrcAlpha);
    agiCurState.SetZEnable(true);
    agiCurState.SetZWrite(true);
    agiViewport* viewport = Viewport();
    previousWorld = viewport->GetParams().World;
    viewport->SetWorld(matrix);
    agiPipeline::CurrentRenderer->BeginDraw(1);
}

void DrawEnd()
{
    agiPipeline::CurrentRenderer->EndDraw();
    Viewport()->SetWorld(previousWorld);
}

void DrawColor(aconst Vector4& color)
{
    vertexColor = lineEndColor = (colorWord(color.w) << 24) | (colorWord(color.x) << 16) |
                                 (colorWord(color.y) << 8) | colorWord(color.z);
}

void DrawColor(aconst Vector3& color)
{
    vertexColor = lineEndColor = 0xff000000u | (colorWord(color.x) << 16) |
                                 (colorWord(color.y) << 8) | colorWord(color.z);
}

void DrawLine(f32 x1, f32 y1, f32 z1, f32 x2, f32 y2, f32 z2)
{
    litVertex(lineVertices[0], {x1, y1, z1}, nullptr, vertexColor);
    litVertex(lineVertices[1], {x2, y2, z2}, nullptr, lineEndColor);
    agiRenderer* renderer = agiPipeline::CurrentRenderer;
    renderer->Verts(lineVertices, 2);
    renderer->DrawLine(0, 1);
}

void DrawLine(Vector3& a, Vector3& b)
{
    DrawLine(a.x, a.y, a.z, b.x, b.y, b.z);
}

void DrawTri(Vector3* normal, Vector3& a, Vector3& b, Vector3& c)
{
    litVertex(triangleVertices[0], a, normal, vertexColor);
    litVertex(triangleVertices[1], b, normal, vertexColor);
    litVertex(triangleVertices[2], c, normal, vertexColor);
    agiRenderer* renderer = agiPipeline::CurrentRenderer;
    renderer->Verts(triangleVertices, 3);
    renderer->DrawTri(0, 1, 2);
}

void DrawQuad(Vector3* normal, Vector3& a, Vector3& b, Vector3& c, Vector3& d)
{
    litVertex(quadVertices[0], a, normal, vertexColor);
    litVertex(quadVertices[1], b, normal, vertexColor);
    litVertex(quadVertices[2], c, normal, vertexColor);
    litVertex(quadVertices[3], d, normal, vertexColor);
    agiRenderer* renderer = agiPipeline::CurrentRenderer;
    renderer->Verts(quadVertices, 4);
    renderer->DrawTri(0, 1, 2);
    renderer->DrawTri(0, 2, 3);
}

static_assert(sizeof(agiSurface) == 16 && offsetof(agiSurface, flags) == 12);
static_assert(sizeof(agiLitVtx) == sizeof(agiVtx) && offsetof(agiLitVtx, normal) == 0x0C);
static_assert(sizeof(agiAdjunctData) == 1 && offsetof(agiStats, VertsClip) == 0x1C);
static_assert(i32(agiVtxType::Screen) == 3);
agiSurface agiSurfRenderer::SurfaceHeap[16384] {};

namespace {
using Projection = agiProjVtx;
constexpr i32 vertexLimit = Projection::MaxVertices;
constexpr i32 scratchSize = Projection::ClipScratch;
constexpr i32 surfaceLimit = 16384;
static_assert(vertexLimit == 0x6968 && scratchSize == 16);
i32 firstVertex {}; // sym_8FAC08
// This revision accumulates both batch masks in Verts without later reading them.
[[maybe_unused]] i32 anyOutside {}, allOutside {}; // sym_8FAC0C, sym_8FAC10

i32 projectVertex(i32 index, const agiVtx& input)
{
    agiLitVtx vertex;
    std::memcpy(&vertex, &input, sizeof(vertex));
    return Projection::Project(index, &vertex);
}

// sub_5534B0 uses the low byte of the 8.8 weight and clears bit zero of blue.
u32 clipColor(u32 from, u32 to, f32 t)
{
    const u32 weight = lowWord(double(t) * 256) & 255u;
    u32 result = 0;
    for (unsigned shift = 0; shift < 32; shift += 8)
    {
        const u32 a = (from >> shift) & 255u;
        const u32 b = (to >> shift) & 255u;
        result |= ((a * (256 - weight) + b * weight) >> 8) << shift;
    }
    return result & ~1u;
}

f32 component(const agiScreenVtx& point, i32 plane)
{
    return (plane & 3) ? point.x : (plane & 12) ? point.y : point.z;
}

bool outsidePlane(const agiScreenVtx& point, i32 plane)
{
    const f32 value = component(point, plane);
    return ((plane & 0x2A) ? -value : value) > point.w;
}

// sub_553340, sub_553730, sub_553A50, sub_553D60, sub_554080, sub_554390.
// Only W uses the unrounded fraction. The other five deltas and their
// fraction are spilled to single precision before multiplication.
void intersectPlane(agiScreenVtx& out, const agiScreenVtx& in, i32 plane)
{
    const double sign = (plane & 0x2A) ? -1 : 1;
    const double axis = component(out, plane);
    const double dw = double(in.w) - out.w;
    const double da = double(component(in, plane)) - axis;
    const double fraction = -(out.w - sign * axis) / (dw - sign * da);
    const f32 t = f32(fraction);
    const auto lerp = [t](f32 a, f32 b) { return f32(double(a) + double(t) * f32(b - a)); };
    out.w = f32(out.w + fraction * dw);
    const f32 bound = f32(sign * out.w);
    out.x = (plane & 3) ? bound : lerp(out.x, in.x);
    out.y = (plane & 12) ? bound : lerp(out.y, in.y);
    out.z = (plane & 48) ? bound : lerp(out.z, in.z);
    out.tu = lerp(out.tu, in.tu);
    out.tv = lerp(out.tv, in.tv);
    if (!NoClip && out.color != in.color)
        out.color = clipColor(out.color, in.color, t);
    ++STATS.VertsClip;
}

// The original sub_553080 alternates the end of the vertex heap with
// the 16 reserved entries. Use two local buffers so a rejected polygon
// never overwrites the next batch at the end of the heap.
i32 clipTriangle(agiVtx (&vertices)[scratchSize])
{
    agiVtx scratch[scratchSize];
    agiVtx* src = vertices;
    agiVtx* dst = scratch;
    i32 count = 3;
    constexpr i32 planes[] = {32, 2, 1, 8, 4, 16};
    for (i32 plane : planes)
    {
        i32 emitted = 0;
        i32 prev = count - 1;
        bool prevOutside = outsidePlane(src[prev].Screen, plane);
        for (i32 i = 0; i < count; ++i)
        {
            const bool outside = outsidePlane(src[i].Screen, plane);
            if (outside != prevOutside)
            {
                if (emitted == scratchSize) return 0;
                dst[emitted] = src[outside ? i : prev];
                intersectPlane(dst[emitted++].Screen, src[outside ? prev : i].Screen, plane);
            }
            if (!outside)
            {
                if (emitted == scratchSize) return 0;
                dst[emitted++] = src[i];
            }
            prev = i;
            prevOutside = outside;
        }
        if (emitted == 0) return 0;
        count = emitted;
        std::swap(src, dst);
    }
    return count; // Six passes leave the output in vertices.
}

// sub_554FF0 clips each endpoint independently and retires each plane
// it has crossed, preventing a rounded coordinate from looping forever.
bool clipEndpoint(i32 point, i32 other)
{
    constexpr i32 priority[] = {32, 16, 2, 1, 8, 4};
    u8 remaining = 0x3F;
    auto& code = Projection::Adj[point].outcode;
    while (code)
    {
        i32 plane = 0;
        for (i32 p : priority)
            if (code & p) { plane = p; break; }
        if (!plane) return false;
        intersectPlane(Projection::Vtx[point].Screen, Projection::Vtx[other].Screen, plane);
        remaining &= ~plane;
        Projection::SetOutcode(point);
        code &= remaining;
        if (code & Projection::Adj[other].outcode) return false;
    }
    return true;
}

void checkHeap(i32 vertexCount, i32 surfaceCount, i32 vertices, i32 surfaces)
{
    if (vertexCount < 0 || surfaceCount < 0 || vertices < 0 || surfaces < 0 ||
        vertices > vertexLimit - vertexCount || surfaces > surfaceLimit - surfaceCount)
        Quitf("agiSurfRenderer heap limit exceeded");
}
}

void agiSurfRenderer::Verts(agiVtx* vertices, i32 count)
{
    if (agiCurState.IsTouched() || i64(VertexCount) + i64(count) * 2 > vertexLimit)
    {
        EndGroup();
        BeginGroup();
    }
    checkHeap(VertexCount, SurfaceCount, count, 0);
    firstVertex = VertexCount;
    anyOutside = 0;
    allOutside = 0x3F;
    for (i32 i = 0; i < count; ++i)
    {
        const i32 code = projectVertex(VertexCount++, vertices[i]);
        anyOutside |= code;
        allOutside &= code;
    }
}

void agiSurfRenderer::Points(agiVtx* vertices, i32 count)
{
    EndGroup();
    i32 valid = 0;
    for (i32 i = 0; i < count; ++i)
    {
        if (valid + 1 >= vertexLimit) Quitf("agiSurfRenderer point limit exceeded");
        if (!projectVertex(valid + 1, vertices[i]))
            Projection::ToScreen(++valid);
    }
    rasterizer_->Points(agiVtxType::Screen, &Projection::Vtx[1], valid);
}

void agiSurfRenderer::DrawTri(i32 a, i32 b, i32 c)
{
    const i32 count = VertexCount - firstVertex;
    if (a < 0 || a >= count || b < 0 || b >= count || c < 0 || c >= count)
        Quitf("agiSurfRenderer triangle index outside vertex batch");
    AddSurface(nullptr, firstVertex + a, firstVertex + b, firstVertex + c, 0);
}

void agiSurfRenderer::DrawLine(i32 a, i32 b)
{
    const i32 count = VertexCount - firstVertex;
    if (a < 0 || a >= count || b < 0 || b >= count)
        Quitf("agiSurfRenderer line index outside vertex batch");
    a += firstVertex;
    b += firstVertex;
    auto* adj = Projection::Adj;
    auto* vtx = Projection::Vtx;
    if (adj[a].outcode & adj[b].outcode) return;
    if (adj[a].outcode | adj[b].outcode)
    {
        checkHeap(VertexCount, SurfaceCount, 2, 0);
        vtx[VertexCount] = vtx[a];
        adj[VertexCount] = adj[a];
        vtx[VertexCount + 1] = vtx[b];
        adj[VertexCount + 1] = adj[b];
        a = VertexCount;
        b = VertexCount + 1;
        if (!clipEndpoint(a, b) || !clipEndpoint(b, a)) return;
        VertexCount += 2;
    }
    checkHeap(VertexCount, SurfaceCount, 0, 1);
    SurfaceHeap[SurfaceCount++] = {nullptr, u16(a), u16(b), 0, 0, 0};
}

i32 agiSurfRenderer::AddSurface(agiPatch* patch, i32 a, i32 b, i32 c, i32 d)
{
    if (a <= 0 || b <= 0 || c <= 0 || d < 0 || a >= vertexLimit || b >= vertexLimit ||
        c >= vertexLimit || d >= vertexLimit)
        Quitf("AddSurface(%d,%d,%d,%d) invalid.", a, b, c, d);
    auto* adj = Projection::Adj;
    auto* vtx = Projection::Vtx;
    const i32 common = adj[a].outcode & adj[b].outcode & adj[c].outcode;
    if (d ? (common & adj[d].outcode) : common) return 0;
    if (!(adj[a].outcode | adj[b].outcode | adj[c].outcode | (d ? adj[d].outcode : 0)))
    {
        checkHeap(VertexCount, SurfaceCount, 0, 1);
        SurfaceHeap[SurfaceCount++] = {patch, u16(a), u16(b), u16(c), u16(d), 0};
        return 1;
    }
    if (d)
    {
        const i32 first = AddSurface(patch, a, b, c, 0);
        return first + AddSurface(patch, a, c, d, 0);
    }
    agiVtx polygon[scratchSize] = {vtx[a], vtx[b], vtx[c]};
    const i32 count = clipTriangle(polygon);
    if (count < 3) return 0;
    checkHeap(VertexCount, SurfaceCount, count, count - 2);
    for (i32 i = 0; i < count; ++i)
    {
        vtx[VertexCount + i] = polygon[i];
        adj[VertexCount + i].outcode = 0;
    }
    for (i32 i = 2; i < count; ++i)
        SurfaceHeap[SurfaceCount++] = {patch, u16(VertexCount), u16(VertexCount + i - 1),
                                       u16(VertexCount + i), 0, 0};
    VertexCount += count;
    return count == 3 ? 1 : count - 3; // loc_553009
}

void agiSurfRenderer::EndDraw()
{
    EndGroup();
}

// ?EndGroup@agiZBufRenderer@@UAEXXZ (through sym_5507C0)
static_assert(offsetof(agiRendStateStruct, SmoothShading) == 0x0D &&
              offsetof(agiRendStateStruct, DrawMode) == 0x0E &&
              offsetof(agiRendStateStruct, ZFunc) == 0x12 &&
              offsetof(agiRendStateStruct, byte30) == 0x30);
static_assert(offsetof(agiCardState, flag30) == 0x30 && offsetof(agiCardState, flag31) == 0x31);
static_assert(sizeof(agiPatch) == 16 && offsetof(agiPatch, texture) == 0 &&
              offsetof(agiPatch, material) == 2 && offsetof(agiPatch, options) == 12);
static_assert(offsetof(agiFacet, patch) == 0);
i32 twiddle = 3;
f32 aa_expansion = -1.0f;

namespace {
// Both patches and facets carry the same state words. The view that
// supplied this surface retains ownership of the original records.
agiPatch polygonState(const agiSurface& surface)
{
    return surface.c && surface.patch ? *static_cast<const agiPatch*>(surface.patch) : agiPatch {};
}

template<class Library>
auto resolveDef(Library& library, i32 index)
{
    if (index < 0 || index > agiLibMax) Quitf("agiZBufRenderer invalid library index %d", index);
    return index ? *library.GetDef(index) : nullptr;
}

template<class Textures, class Materials>
void applySurface(const agiSurface& s, const agiPatch& patch, Textures& textures, Materials& materials)
{
    const auto mode = agiCurState.GetDrawMode();
    if (i8(mode) < agiDrawSolid)
    {
        agiCurState.SetTexture(nullptr);
        agiCurState.SetMtl(nullptr);
        if (mode == agiDrawDepth)
        {
            agiCurState.SetAlphaEnable(true);
            agiCurState.SetBlendSet(agiBlendSet::SrcAlpha_One);
        }
        else if (mode != agiDrawColored)
            agiCurState.SetAlphaEnable(false);
    }
    else if (s.patch)
    {
        if (!s.c)
        {
            agiCurState.SetTexture(static_cast<agiTexDef*>(s.patch));
            agiCurState.SetAlphaEnable(true);
        }
        else
        {
            agiCurState.SetTexture(resolveDef(textures, patch.texture));
            agiCurState.SetMtl(resolveDef(materials, patch.material));
            agiCurState.SetBlendSet((patch.options & 2) ? agiBlendSet::SrcAlpha_One : agiBlendSet::SrcAlpha_InvSrcAlpha);
            agiCurState.SetAlphaEnable((patch.options & 0x80) != 0);
        }
    }
    if (mode == agiDrawDepth || agiCurState.GetZFunc() == agiCmpFunc::Always)
    {
        agiCurState.SetZEnable(false);
        agiCurState.SetZWrite(false);
    }
    else if (!s.c)
    {
        agiCurState.SetZEnable(agiCurCardState.flag30 != 0);
        agiCurState.SetZWrite(agiCurCardState.flag31 != 0);
    }
    else if (s.patch)
    {
        agiCurState.SetZEnable((patch.options & 0x40) != 0);
        agiCurState.SetZWrite((patch.options & 0x20) != 0);
    }
}

template<class Rasterizer>
void drawSurface(Rasterizer& raster, const agiSurface& s, const agiPatch& patch)
{
    if (!s.b)
        raster.Quad(s.a, s.a + 3, s.a + 2, s.a + 1);
    else if (!s.c)
        raster.Line(s.a, s.b);
    else if (!s.d)
    {
        raster.Triangle(s.a, s.b, s.c);
        if (s.patch && !(patch.options & 16)) raster.Triangle(s.c, s.b, s.a);
    }
    else
    {
        raster.Quad(s.a, s.b, s.c, s.d);
        if (s.patch && !(patch.options & 16)) raster.Quad(s.d, s.c, s.b, s.a);
    }
}

template<class Rasterizer>
void smoothEdge(Rasterizer& raster, i32 count, i32 a, i32 b)
{
    auto* vtx = Projection::Vtx;
    vtx[a].Screen.color = (vtx[a].Screen.color & 0xFFFFFF) | 0xA0000000;
    vtx[b].Screen.color = (vtx[b].Screen.color & 0xFFFFFF) | 0xA0000000;
    if (agiCurState.Getbyte30() == 1)
    {
        raster.Line(a, b);
        return;
    }
    vtx[count + a] = vtx[a];
    vtx[count + b] = vtx[b];
    auto& start = vtx[count + a].Screen;
    auto& end = vtx[count + b].Screen;
    const double dx = double(end.x) - start.x;
    const double dy = double(end.y) - start.y;
    const double scale = double(invsqrtf_fast(f32(dx * f32(dx) + dy * f32(dy)))) * aa_expansion;
    const f32 offsetX = f32(scale * f32(dy));
    const double offsetY = double(f32(scale)) * f32(dx);
    start.x -= offsetX;
    start.y += f32(offsetY);
    end.x -= offsetX;
    end.y = f32(double(end.y) + offsetY);
    if (twiddle & 1)
        raster.Quad(a, b, count + b, count + a);
    raster.Quad(count + a, count + b, b, a);
}

struct Edge
{
    i32 start, end;
    i16 texture;
    bool shared;
};

// byte_7A0020. Index by the unordered pair and retain the original
// winding separately so the reverse-edge flag cannot alter a table index.
u8 edgeIndex[512][512] {};

struct Edges
{
    Edge entries[256];
    i32 count {};

    void add(i32 a, i32 b, i16 texture, i32 limit, i32 line, const char* condition)
    {
        if (count == 255) return;
        if (a >= limit || b >= limit)
            Abortf(__assertFailed, "C:\\mm\\src\\agirend\\zbrender.c", line, condition);
        insert(a, b, texture);
    }

    void insert(i32 a, i32 b, i16 texture)
    {
        u8& index = a < b ? edgeIndex[a][b] : edgeIndex[b][a];
        if (index)
            entries[index].shared = true;
        else
        {
            index = u8(++count);
            entries[index] = {a, b, texture, false};
        }
    }

    void clear(i32 a, i32 b)
    {
        if (a < b) edgeIndex[a][b] = 0;
        else edgeIndex[b][a] = 0;
    }
};

void smoothSurfaces(agiRasterizer& raster, i32 count, const agiSurface* surfaces, i32 size)
{
    if (agiCurState.GetDrawMode() != agiDrawDepth)
    {
        agiCurState.SetBlendSet(agiBlendSet::SrcAlpha_InvSrcAlpha);
        agiCurState.SetAlphaEnable(true);
    }
    if (twiddle & 4)
    {
        Edges edges;
        for (i32 i = 0; i < size; ++i)
        {
            const auto& s = surfaces[i];
            if (!s.patch || !s.c || !s.b) continue;
            const i16 texture = polygonState(s).texture;
            edges.add(s.a, s.b, texture, count, 170, "S->v0<VertexCount&&S->v1<VertexCount");
            edges.add(s.b, s.c, texture, count, 171, "S->v1<VertexCount&&S->v2<VertexCount");
            if (s.d)
            {
                edges.add(s.c, s.d, texture, count, 173, "S->v2<VertexCount&&S->v3<VertexCount");
                edges.add(s.d, s.a, texture, count, 174, "S->v3<VertexCount&&S->v0<VertexCount");
            }
            else
                edges.add(s.c, s.a, texture, count, 177, "S->v2<VertexCount&&S->v0<VertexCount");
        }
        raster.SetVertCount(count * 2);
        for (i32 i = 1; i <= edges.count; ++i)
        {
            const auto& e = edges.entries[i];
            edges.clear(e.start, e.end);
            if (e.shared) continue;
            agiCurState.SetTexture(resolveDef(agiTexLib, e.texture));
            smoothEdge(raster, count, e.start, e.end);
        }
    }
    else
    {
        raster.SetVertCount(count * 2);
        for (i32 i = 0; i < size; ++i)
        {
            const auto& s = surfaces[i];
            if (!s.patch || !s.c || !s.b) continue;
            // loc_550762 compares the counter against 3, even for quads.
            smoothEdge(raster, count, s.a, s.b);
            smoothEdge(raster, count, s.b, s.c);
            smoothEdge(raster, count, s.c, s.d ? s.d : s.a);
        }
    }
    raster.EndGroup();
}
}

void agiZBufRenderer::EndGroup()
{
    if (VertexCount > vertexLimit)
        Quitf("Increase PROJVTX_MAX to at least %d", VertexCount + scratchSize);
    if (SurfaceCount > surfaceLimit)
        Quitf("Increase MAXSURFS to at least %d", SurfaceCount);
    if (!Viewport()) return;
    auto& raster = *rasterizer_;
    raster.BeginGroup();
    for (i32 i = 1; i < VertexCount; ++i)
        if (!Projection::Adj[i].outcode)
            Projection::ToScreen(i);
    agiCurState.SetSmoothShading(true);
    raster.Verts(agiVtxType::Screen, Projection::Vtx, VertexCount);
    const i32 size = SurfaceCount;
    for (i32 i = 0; i < size; ++i)
    {
        const auto& s = SurfaceHeap[i];
        if (s.a >= VertexCount || s.b >= VertexCount || s.c >= VertexCount ||
            s.d >= VertexCount || (!s.b && s.a + 3 >= VertexCount))
            Quitf("agiZBufRenderer surface outside vertex batch");
        const agiPatch patch = polygonState(s);
        applySurface(s, patch, agiTexLib, agiMtlLib);
        drawSurface(raster, s, patch);
    }
    raster.EndGroup();
    if (agiCurState.Getbyte30() && VertexCount <= 512)
        smoothSurfaces(raster, VertexCount, SurfaceHeap, SurfaceCount);
    agiCurState.SetBlendSet(agiBlendSet::SrcAlpha_InvSrcAlpha);
    VertexCount = 1;
    SurfaceCount = 0;
}
'''
