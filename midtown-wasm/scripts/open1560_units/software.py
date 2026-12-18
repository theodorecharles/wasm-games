"""Port the software rendering entry points from the pinned Open1560 game.asm."""
import hashlib
import re

_ASM_SHA256 = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _mesh(source):
    # The triangle-pair optimization peeks two indices into the following
    # triangle. The final unpaired triangle must take the ordinary path.
    before = """while (index_count > 0)
    {
        // FIXME: Potentially reading out of bounds

        if (*indices == indices[3] && indices[2] == indices[4])"""
    after = """while (index_count >= 3)
    {
        if (index_count >= 6 && *indices == indices[3] && indices[2] == indices[4])"""
    if source.count(before) != 1:
        raise ValueError("Unexpected agiSWRasterizer::Mesh")
    return source.replace(before, after)


def _upload(source):
    # agiSWTexDef owns seven levels. The renderer deliberately skips the
    # last two source levels. Reject invalid metadata before indexing a slot.
    before = """    void* surface = Surface->Surface;
    u32 size = 1 << (width_mips_ + height_mips_);"""
    after = """    void* surface = Surface->Surface;
    if (!Surface->Width || !Surface->Height || width_mips_ + height_mips_ >= 32 ||
        Surface->MipMapCount > ARTS_SIZE(surfaces_) + 2 ||
        (Surface->MipMapCount > 2 && !surface))
        return AGI_ERROR_BAD_FORMAT;
    u32 size = 1u << (width_mips_ + height_mips_);"""
    if source.count(before) != 1:
        raise ValueError("Unexpected agiSWTexDef::BeginGfx")
    return source.replace(before, after)


def _friend(source):
    # swInitSurface uses the texture's original width_mips_ and surfaces_
    # fields. Keep these private instead of assuming offsets from a dev build.
    before = "private:\n    i32 field_74 {};"
    if source.count(before) != 1:
        raise ValueError("Unexpected agiSWTexDef")
    return source.replace(before, "private:\n    friend struct swSurface;\n    i32 field_74 {};")


PORTS = {
    "agisw/swtexdef.cpp": ("f5755ff065f9eebafd100f58f07313e360dfe2f872b41efd1eb1b1b5a8ff473c", _upload),
    "agisw/swtexdef.h": ("91c9d9fa0f3a01811a0be49ffcf3d38d8a7ba63e695b7ae0c70d918ffdeeadd7", _friend),
    "agisw/swrsys.cpp": ("c4ce02154b08cdb11e3e1111245056027c064d1913934ce5cd975ff707935f8b", _mesh)
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode("ascii")).hexdigest() != _ASM_SHA256:
        raise ValueError("Unexpected Open1560 software renderer revision")
    return (_PRELUDE + _PIXELS + _INITIALIZATION + _LINES + _TEXTURES + _RASTERIZER
            + _SURFACES + _EMITTERS + _tables(assembly) + _SPANS + _SCAN + _INIT_SURFACE + _PRIMITIVES)


_PRELUDE = r"""
#include "agi/cmodel.h"
#include "agi/error.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/vertex.h"
#include "agisw/swrend.h"
#include "agisw/swrsys.h"
#include "agisw/swtexdef.h"
#include "agiworld/meshlight.h"
#include "eventq7/active.h"
#include "vector7/vector2.h"
#include <cmath>
#include <cstddef>
#include <cstring>

static_assert(sizeof(agiScreenVtx) == 32 && sizeof(agiVtx) == 32);
#if UINTPTR_MAX == UINT32_MAX
// data7/pager.h only includes the four-byte Path member in dev builds.
// Texture members are accessed by name in both configurations.
#ifdef ARTS_DEV_BUILD
static_assert(sizeof(PagerInfo_t) == 0x10 && sizeof(agiTexDef) == 0x74 && sizeof(agiSWTexDef) == 0x9C);
#else
static_assert(sizeof(PagerInfo_t) == 0x0C && sizeof(agiTexDef) == 0x70 && sizeof(agiSWTexDef) == 0x98);
#endif
static_assert(sizeof(agiSWTexLut) == 0x1420);
static_assert(sizeof(agiSWRasterizer) == 0x18 && sizeof(agiTexLock) == 0x14);
#endif
static_assert(offsetof(agiStats, Cards) == 0x28 && offsetof(agiSurfaceDesc, lpLut) == 0x20);

// sym_73E698 is the two-element count array shared by agiDeclareCone
// and agiInitCones. Begin resets only the counts, retaining the storage.
i32 agiConeCounts[2] {};
static_assert(sizeof(agiConeCounts) == 8);

void agiBeginCones()
{
    agiConeCounts[1] = 0;
    agiConeCounts[0] = 0;
}

agiScreenVtx* swVtxBase {};
u32 (*swFindColor)(u32) {};
decltype(swClampAdd) swClampAdd {};
i32 swPixelSizeShift {}, swr_color {};
f32 swLutInvGamma = 0.8f;

namespace {
f32 swYBias = 12288.0f;                // sym_652258
u32 swDarkenMask {};                  // sym_79BED8
u32 swIntensityMask {};               // sym_795FA4
u32 (ARTS_FASTCALL* swClampColor)(u32) {}; // sym_7960D4
u8 swGamma[256] {};                   // sym_79FF18
}
"""

_PIXELS = r"""
u32 swFindColor555(u32 c)
{
    const u32 pixel = ((c >> 9) & 0x7C00) | ((c >> 6) & 0x3E0) | ((c >> 3) & 0x1F);
    return pixel | (pixel << 16);
}

u32 swFindColor565(u32 c)
{
    const u32 pixel = ((c >> 8) & 0xF800) | ((c >> 5) & 0x7E0) | ((c >> 3) & 0x1F);
    return pixel | (pixel << 16);
}

u32 ARTS_FASTCALL swClampAddColor555(u32 c)
{
    return ((c & 0x800000) ? 0x7800 : (c & 0x400000) ? 0x3800 : 0)
         | ((c & 0x8000) ? 0x3C0 : (c & 0x4000) ? 0x1C0 : 0)
         | ((c & 0x80) ? 0x1F : 0);
}

u32 ARTS_FASTCALL swClampAddColor565(u32 c)
{
    return ((c & 0x800000) ? 0xF000 : (c & 0x400000) ? 0x7000 : 0)
         | ((c & 0x8000) ? 0x7C0 : (c & 0x4000) ? 0x3C0 : 0)
         | ((c & 0x80) ? 0x1F : 0);
}

u32 ARTS_FASTCALL swClampAdd555(u32 pixel, u32 add)
{
    u32 sum = pixel + (static_cast<u32>(swr_color) & add);
    const u32 changed = pixel ^ sum;
    if (changed & 0x8000) sum = (sum & ~0x8000u) | 0x7C00;
    if (changed & 0x400) sum = (sum & ~0x400u) | 0x3E0;
    if (changed & 0x20) sum = (sum & ~0x20u) | 0x1F;
    return sum;
}

u32 ARTS_FASTCALL swClampAdd565(u32 pixel, u32 add)
{
    u32 sum = pixel + (static_cast<u32>(swr_color) & add);
    const u32 changed = pixel ^ sum;
    if (changed & 0x10000) sum = (sum & ~0x10000u) | 0xF800;
    if (changed & 0x800) sum = (sum & ~0x800u) | 0x7E0;
    if (changed & 0x20) sum = (sum & ~0x20u) | 0x1F;
    return sum;
}
"""

_INITIALIZATION = r"""
void swSetInterlace(i32 level)
{
    swIsInterlaced = level;
    swYBias = static_cast<f32>(static_cast<i32>(3u << ((12u + u32(level)) & 31)));
    swScreenStride = swActualScreenStride << (u32(level) & 31);
}

void swInit()
{
    swKill();
    agiCurState.SetSoftwareRendering(true);
    swDepthBuffer = new u16[u32(swFbWidth) * u32(swFbHeight)];
    swPixelSizeShift = swBytesPerPixel - 1;
    if (swRedMask == 0xF800)
    {
        swFindColor = swFindColor565;
        swDarkenMask = 0x2104;
        swIntensityMask = 0xE000;
        swClampAdd = swClampAdd565;
        swClampColor = swClampAddColor565;
    }
    else
    {
        swRedMask = 0x7C00;
        swFindColor = swFindColor555;
        swDarkenMask = 0x1084;
        swIntensityMask = 0x7000;
        swClampAdd = swClampAdd555;
        swClampColor = swClampAddColor555;
    }
}
"""

_LINES = r"""
void swLineInt(i32 x0, i32 y0, i32 x1, i32 y1, i32 color)
{
    if (swIsInterlaced)
    {
        y0 >>= 1;
        y1 >>= 1;
    }
    auto* dst = static_cast<u8*>(swScreen) + y0 * swScreenStride + x0 * 2;
    const i32 stepX = x1 < x0 ? -2 : x1 > x0 ? 2 : 0;
    const i32 stepY = y1 < y0 ? -i32(swScreenStride) : y1 > y0 ? i32(swScreenStride) : 0;
    const i32 dx = std::abs(x1 - x0), dy = std::abs(y1 - y0);
    const i32 major = dx > dy ? dx : dy, minor = dx > dy ? dy : dx;
    const i32 advance = dx > dy ? stepX : stepY;
    const u16 pixel = static_cast<u16>(color);
    i32 error = 2 * minor - major;
    std::memcpy(dst, &pixel, sizeof(pixel));
    for (i32 n = 0; n < major; ++n)
    {
        if (error < 0)
        {
            error += 2 * minor;
            dst += advance;
        }
        else
        {
            error += 2 * (minor - major);
            dst += stepX + stepY;
        }
        std::memcpy(dst, &pixel, sizeof(pixel));
    }
}
"""

_TEXTURES = r"""
void agiSWTexDef::Set(Vector2& dest, Vector2& src)
{
    dest = src;
}

b32 agiSWTexDef::IsAvailable()
{
    return surfaces_[0].get() != nullptr;
}

b32 agiSWTexDef::Lock(agiTexLock& lock)
{
    if (Surface == nullptr || surfaces_[0].get() == nullptr)
        return false;
    lock.ColorModel = Pipe()->GetOpaqueColorModel().get();
    lock.Width = Surface->Width;
    lock.Pitch = Surface->Width;
    lock.Height = Surface->Height;
    lock.Surface = surfaces_[0].get();
    return true;
}

void agiSWTexDef::Request()
{
    if (state_)
        return;
    if (!LockSurfaceIfResident())
        PageInSurface();
    else if (!Surface->lpLut)
        UnlockSurface();
    else if (BeginGfx() != 0)
        Warningf("agiSWTexDef::GetHandle - Texture '%s' didn't init properly", Tex.Name);
    else
        UnlockAndFreeSurface();
}

i32 agiSWTexLut::BeginGfx()
{
    if (!swGamma[255])
        for (u32 i = 0; i < 256; ++i)
            swGamma[i] = u8(0.5 + 255.0 * std::pow(double(i) * double(1.0f / 255.0f), double(swLutInvGamma)));

    fog_color_ = agiCurState.GetFogColor();
    for (u32 level = 0; level < 8; ++level)
    {
        // The local assembly includes the fog correction at loc_5379F0.
        const u32 weight = (level + 1) * 32;
        const auto blend = [weight](u8 c, u8 fog) -> u8 {
            const u8 mixed = u8((c * weight + fog * (256 - weight)) >> 8);
            return swIsInterlaced ? swGamma[mixed] : mixed;
        };
        for (u32 p = 0; p < 256; ++p)
        {
            const u32 c = palette_[p];
            const u8 red = blend(u8(c), u8(fog_color_ >> 16));
            const u8 green = blend(u8(c >> 8), u8(fog_color_ >> 8));
            const u8 blue = blend(u8(c >> 16), u8(fog_color_));
            intensities_[level][p] = u16(Pipe()->GetScreenColorModel()->GetColor(red, green, blue, 255));
        }
    }
    state_ = 1;
    return 0;
}
"""

_RASTERIZER = r"""
agiSWRasterizer::agiSWRasterizer(agiPipeline* pipe)
    : agiRasterizer(pipe)
{}

void agiSWRasterizer::Verts(agiVtxType, agiVtx* vertices, i32)
{
    swVtxBase = reinterpret_cast<agiScreenVtx*>(vertices);
}

void agiSWRasterizer::Triangle(i32 a, i32 b, i32 c)
{
    swTri(swVtxBase + a, swVtxBase + b, swVtxBase + c);
}

void agiSWRasterizer::Quad(i32 a, i32 b, i32 c, i32 d)
{
    swQuad(swVtxBase + a, swVtxBase + b, swVtxBase + c, swVtxBase + d);
}

void agiSWRasterizer::Card(i32, i32)
{
    ++STATS.Cards;
}
"""


def _tables(assembly):
    """Read the exact stipple matrix and dispatch table from game.asm."""
    data = assembly.split("sym_652058 db ", 1)[1].split("\n\n", 1)[0]
    stipple = []
    for row in data.splitlines():
        match = re.fullmatch(r"(?:    db )?(?:(\d+) dup \(([01])\)|([01]))", row)
        if not match:
            raise ValueError("Unexpected stipple table")
        stipple.extend([match[2] or match[3]] * int(match[1] or 1))
    if len(stipple) != 512:
        raise ValueError("Expected 16 stipple patterns")
    lines = ["static u8 swStipple[512] = {"]
    lines.extend("    " + ", ".join(stipple[k:k + 32]) + "," for k in range(0, 512, 32))
    lines.append("};")

    table = assembly.split("?swCurrentEmitterSet@@3UswEmitterSet@@A ", 1)[1].split("\n\n", 1)[0]
    entries = re.findall(r"dd offset \?(swEmitRun\w+)@@YIXH@Z", table)
    if len(entries) != 4096 or len(set(entries)) != 302:
        raise ValueError("Unexpected software emitter count")
    methods = dict(re.findall(r"^\?(swEmitRun\w+)@@YIXH@Z PROC PUBLIC\n(.+?)\?\1@@YIXH@Z ENDP",
                              assembly, re.M | re.S))
    if set(methods) != set(entries):
        raise ValueError("Unexpected software emitter dispatch")
    for name in sorted(methods):
        spec = re.fullmatch(r"swEmitRun([0-8])_(NoZ|ZRead|ZReadWrite)(Opaque|Glow|Chroma)(Modulate|Decal)"
                            r"(Para|Linear)(Stipple|Solid)([CW]U)([CW]V)", name)
        if not spec:
            raise ValueError(f"Unexpected software emitter {name}")
        width, depth, blend, tint, curve, stipple_mode, u, v = spec.groups()
        body = methods[name]
        for reference, expected in (("swr_zb", depth != "NoZ"), ("swClampAdd", blend == "Glow"),
                                    ("swr_color", tint == "Modulate" and blend != "Glow"),
                                    ("swr_ddu", curve == "Para"), ("swStippleTest", stipple_mode == "Stipple")):
            if ("?" + reference + "@@" in body) != expected:
                raise ValueError(f"Unexpected {reference} in {name}")
        flags = ({"NoZ": 0, "ZRead": 1, "ZReadWrite": 3}[depth] | (4 if stipple_mode == "Stipple" else 0)
                 | {"Opaque": 0, "Chroma": 8, "Glow": 16}[blend] | (32 if tint == "Modulate" else 0)
                 | (64 if curve == "Para" else 0) | (128 if u == "CU" else 0) | (256 if v == "CV" else 0))
        lines.append(f"void ARTS_FASTCALL {name}(i32 n) {{ swEmit(n, {flags}, {width}); }}")
    lines.append("swEmitterSet swCurrentEmitterSet {{")
    lines.extend("    " + ", ".join(entries[k:k + 4]) + "," for k in range(0, len(entries), 4))
    lines.append("}};")
    return "\n".join(lines) + "\n"


_SURFACES = r"""
#include "agisw/swemitrunall.h"
#include "data7/utimer.h"

using swEmitter = void (ARTS_FASTCALL*)(i32);
class swEmitterSet
{
public:
    swEmitter emitters[4096];
};

struct swEdge
{
    i32 x, start, end, unused;
    i32 error, step, remainder, correction;
};

struct swInterpolants
{
    i32 z, u, v, i;
    f32 w;
};

struct swSurface
{
    swInterpolants value, dx, dy, dxx, dyy;
    i32 x, y;
    swEdge* edges[2][4];
    i32 counts[2];
    agiSWTexDef* texture;
    void (ARTS_FASTCALL* setup)(swSurface*);
    void (ARTS_FASTCALL* span)(swSurface*, i32);
    swEmitter emit;
    u16* lut;
    u8* pixels;
    i32 shift, mask;
    u32 color;
    u8* stipple;

    bool bind(agiSWTexDef* tex, u32 mip, u32 flags)
    {
        if (mip >= 7 || !tex->surfaces_[mip])
            return false;
        texture = tex;
        pixels = tex->surfaces_[mip].get();
        shift = tex->width_mips_ - i32(mip);
        if (shift < 1 || shift > 8)
            return false;
        mask = (1 << shift) - 1;
        emit = swCurrentEmitterSet.emitters[flags * 8 + shift - 1];
        return true;
    }

    u32 texelCount() const
    {
        const i32 bits = texture->height_mips_ - texture->width_mips_ + 2 * shift;
        return bits >= 0 && bits < 32 ? 1u << bits : 0;
    }
};

static_assert(sizeof(swEdge) == 0x20 && sizeof(swInterpolants) == 0x14);
#if UINTPTR_MAX == UINT32_MAX
static_assert(sizeof(swSurface) == 0xBC && offsetof(swSurface, counts) == 0x8C);
static_assert(offsetof(swSurface, setup) == 0x98 && offsetof(swSurface, stipple) == 0xB8);
#endif

i32 BACKFACE = 1, FLIPWINDING = 1, QUADS = 1;
i32 XPTHRESH = 24, YPTHRESH = 24, PERSP2 = 1;
f32 PERSP_THRESH = 0.0001f;
i32 EnableParabolic {}, BADEDGE {}, FLIPLOD {}, LODBIAS {};
i32 debugTriGate {}, debugTriMatch {};
i32 swr_du {}, swr_dv {}, swr_dz {}, swr_di {}, swr_ddu {}, swr_ddv {};
i32 swr_u {}, swr_v {}, swr_z {}, swr_i {}, swr_texmask {}, swr_texshift {};
u8* swStippleTest {};
u16* swCurrentLut {};
u16* swr_zb {};
void* swr_src {};
void* swr_dest {};

namespace {
i32 swX[16] {}, swY[16] {};
f32 swZ[16] {};
i32 swArea {}, swEdgeCount {}, swSurfaceCount {};
i32 swScanX {}, swScanY {};
u32 swTexelCount = 65536;
swSurface* swActive {};
swEdge swEdges[512] {};
swSurface swSurfaces[128] {};

// Match 32-bit wraparound for fixed-point operations, including negative steps.
i32 swAdvance(i32 value, i32 delta, i32 count = 1)
{
    return i32(u32(value) + u32(delta) * u32(count));
}

i32 swInteger(double value)
{
    // The 32-bit integer-indefinite result is also defined for nonfinite input.
    return value >= -2147483648.0 && value < 2147483648.0 ? i32(value) : INT32_MIN;
}
}
"""

_EMITTERS = r"""
void ARTS_FASTCALL __emitDepthComplexity(i32 count)
{
    auto* out = static_cast<u16*>(swr_dest);
    for (i32 i = 0; i < count; ++i)
        if (out[i] < swIntensityMask)
            out[i] = u16(out[i] + swDarkenMask);
}

void ARTS_FASTCALL __emitSolid(i32 count)
{
    std::fill_n(static_cast<u16*>(swr_dest), count, u16(swr_color));
}

void ARTS_FASTCALL __emitSolidZ(i32 count)
{
    auto* out = static_cast<u16*>(swr_dest);
    for (i32 i = 0, z = swr_z; i < count; ++i, z = swAdvance(z, swr_dz))
    {
        if ((z >> 11) <= swr_zb[i])
        {
            swr_zb[i] = u16(z >> 11);
            out[i] = u16(swr_color);
        }
    }
}

void ARTS_FASTCALL __emitWireframe(i32 count)
{
    auto* out = static_cast<u16*>(swr_dest);
    if (count > 0)
    {
        out[0] = 0xFFFF;
        std::fill_n(out + 1, count - 1, u16(0));
    }
}

void ARTS_FASTCALL __emitSemiBlack(i32 count)
{
    auto* out = static_cast<u16*>(swr_dest);
    for (i32 i = (swScanX ^ swScanY) & 1; i < count; i += 2)
        out[i] = u16(swr_color);
}

void ARTS_FASTCALL __emitStippleBlack(i32 count)
{
    auto* out = static_cast<u16*>(swr_dest);
    for (i32 i = 0; i < count; ++i)
        if (swStippleTest[reinterpret_cast<uintptr_t>(out + i) & 7])
            out[i] = u16(swr_color);
}

// The original family has 302 specializations including unrolled loops for
// common power-of-two widths. Share a scalar loop and preserve dispatch order,
// the independent Z write pass, and the span cursor updates between runs.
static void swEmit(i32 count, u32 flags, i32 fixedShift)
{
    auto* out = static_cast<u16*>(swr_dest);
    const auto* source = static_cast<const u8*>(swr_src);
    const i32 shift = fixedShift ? fixedShift : swr_texshift;
    const i32 mask = fixedShift ? (1 << shift) - 1 : swr_texmask;
    const auto coord = [mask](i32 value, bool clamp) {
        const i32 texel = value >> 16;
        return clamp ? std::clamp(texel, 0, mask) : texel & mask;
    };
    i32 u = swr_u, v = swr_v, du = swr_du, dv = swr_dv, z = swr_z;
    for (i32 i = 0; i < count; ++i)
    {
        if ((!(flags & 4) || swStippleTest[reinterpret_cast<uintptr_t>(out + i) & 7])
            && (!(flags & 1) || (z >> 11) <= swr_zb[i]))
        {
            const i32 index = coord(u, flags & 128) | (coord(v, flags & 256) << shift);
            // The original UV masks both come from the texture width.
            // Avoid indexing beyond a non-square source allocation.
            if (u32(index) < swTexelCount)
            {
                const u8 texel = source[index];
                // Chroma rejects transparent pixels before writing depth. Glow
                // writes the depth first, even when no light is added.
                if ((flags & 2) && (!(flags & 8) || texel))
                    swr_zb[i] = u16(z >> 11);
                if (texel || !(flags & (8 | 16)))
                {
                    const u16 pixel = swCurrentLut[texel];
                    out[i] = (flags & 16) ? u16(swClampAdd(out[i], pixel))
                           : (flags & 32) ? u16(pixel & swr_color) : pixel;
                }
            }
        }
        z = swAdvance(z, swr_dz);
        u = swAdvance(u, du);
        v = swAdvance(v, dv);
        if (flags & 64)
        {
            du = swAdvance(du, swr_ddu);
            dv = swAdvance(dv, swr_ddv);
        }
    }
    swr_dest = out + count;
    if (flags & 1)
        swr_zb += count;
    swr_u = u;
    swr_v = v;
}
"""

_SPANS = r"""
namespace {
void swSetup(swSurface* s, bool uv, bool z)
{
    const i32 x = swScanX - s->x, y = swScanY - s->y;
    s->x = swScanX;
    s->y = swScanY;
    if (uv)
    {
        s->value.u = swAdvance(swAdvance(s->value.u, s->dx.u, x), s->dy.u, y);
        s->value.v = swAdvance(swAdvance(s->value.v, s->dx.v, x), s->dy.v, y);
        s->dx.u = swAdvance(s->dx.u, s->dxx.u, x);
        s->dy.u = swAdvance(s->dy.u, s->dyy.u, y);
        s->dx.v = swAdvance(s->dx.v, s->dxx.v, x);
        s->dy.v = swAdvance(s->dy.v, s->dyy.v, y);
        s->value.w = f32((double(x) * s->dx.w + double(y) * s->dy.w) + s->value.w);
    }
    if (z)
        s->value.z = swAdvance(swAdvance(s->value.z, s->dx.z, x), s->dy.z, y);
}
}

void ARTS_FASTCALL __setupUV(swSurface* s) { swSetup(s, true, false); }
void ARTS_FASTCALL __setupUVZ(swSurface* s) { swSetup(s, true, true); }
void ARTS_FASTCALL __setupZ(swSurface* s) { swSetup(s, false, true); }

void ARTS_FASTCALL __emitZwrite(swSurface* s, i32 count)
{
    for (i32 i = 0, z = s->value.z; i < count; ++i, z = swAdvance(z, s->dx.z))
        swr_zb[i] = u16(z >> 11);
}

void ARTS_FASTCALL __spanLinear(swSurface* s, i32 count)
{
    swr_u = s->value.u;
    swr_v = s->value.v;
    swr_i = s->value.i;
    swr_z = s->value.z;
    s->emit(count);
}

void ARTS_FASTCALL __spanLinearZwrite(swSurface* s, i32 count)
{
    __spanLinear(s, count);
    __emitZwrite(s, count);
}

void ARTS_FASTCALL __spanPerspXY(swSurface* s, i32 count)
{
    f32 u = f32(s->value.u), v = f32(s->value.v), w = s->value.w;
    f32 projectedU = f32(double(u) / w), projectedV = f32(double(v) / w);
    swr_u = swInteger(std::nearbyint(projectedU));
    swr_v = swInteger(std::nearbyint(projectedV));
    swr_z = s->value.z;
    swr_i = s->value.i;
    while (count > 0)
    {
        // The emitter carries the integer u/v and destination to the next run.
        const i32 n = std::min(count, 16);
        const f32 reciprocal = 1.0f / f32(n);
        u = f32(double(u) + double(s->dx.u) * n);
        v = f32(double(v) + double(s->dx.v) * n);
        w = f32(double(w) + double(s->dx.w) * n);
        const f32 nextU = f32(double(u) / w), nextV = f32(double(v) / w);
        swr_du = swInteger(std::nearbyint((double(nextU) - projectedU) * reciprocal));
        swr_dv = swInteger(std::nearbyint((double(nextV) - projectedV) * reciprocal));
        s->emit(n);
        count -= n;
        projectedU = nextU;
        projectedV = nextV;
        if (count)
        {
            swr_z = swAdvance(swr_z, swr_dz, 16);
            swr_i = swAdvance(swr_i, swr_di, 16);
        }
    }
}

void ARTS_FASTCALL __spanPerspXYZwrite(swSurface* s, i32 count)
{
    __spanPerspXY(s, count);
    __emitZwrite(s, count);
}
"""

_SCAN = r"""
void swSetupEdgeScan(swEdge* edge, i32 dx, i32 dy)
{
    // The signed division in game.asm rounds the quotient toward -infinity.
    const i32 step = (dx < 0 ? dx - dy + 1 : dx) / dy;
    const i32 remainder = dx - step * dy;
    edge->step = step;
    edge->error = 2 * remainder - dy;
    edge->remainder = remainder;
    edge->correction = remainder - dy;
}

void swAddEdge(i32 a, i32 b)
{
    if (swY[a] == swY[b])
        return;
    i32 side = swArea >= 0;
    if (swY[a] > swY[b])
    {
        std::swap(a, b);
        side ^= 1;
    }
    auto& count = swActive->counts[side];
    auto* edges = swActive->edges[side];
    if (count >= 4 || swEdgeCount >= 512)
        return;
    swEdge* edge = &swEdges[swEdgeCount++];
    edge->x = swX[a];
    edge->start = swY[a];
    edge->end = swY[b];
    swSetupEdgeScan(edge, swX[b] - edge->x, edge->end - edge->start);
    i32 i = count++;
    while (i > 0 && edge->start < edges[i - 1]->start)
    {
        edges[i] = edges[i - 1];
        --i;
    }
    edges[i] = edge;
}

void swScanSurface(swSurface* s)
{
    debugTri = swAdvance(debugTri, 1);
    if (debugTri == debugTriMatch && (debugTriGate & 1))
        return;
    if (!s->counts[0] || !s->counts[1])
        return;
    swr_du = s->dx.u;
    swr_dv = s->dx.v;
    swr_di = s->dx.i;
    swr_dz = s->dx.z;
    swr_color = i32(s->color);
    swr_src = s->pixels;
    swr_texmask = s->mask;
    swr_texshift = s->shift;
    swCurrentLut = s->lut;
    if (s->texture)
        swTexelCount = s->texelCount();
    i32 next[2] {};
    swEdge* active[2] {s->edges[0][0], s->edges[1][0]};
    swScanY = active[0]->start;
    while (true)
    {
        swScanX = active[0]->x;
        s->setup(s);
        const i32 delta = active[1]->x - swScanX;
        const i32 length = delta >= 0 ? delta : BADEDGE ? -delta : 0;
        // agi's clipper normally supplies screen coordinates. Guard the
        // right and bottom edges against quantization at the viewport limit.
        if (length > 0 && swScanX >= 0 && swScanX < swFbWidth
            && swScanY >= 0 && swScanY < (swFbHeight >> (swIsInterlaced ? 1 : 0)))
        {
            swr_dest = static_cast<u8*>(swScreen) + swScanY * swScreenStride + swScanX * 2;
            swr_zb = swDepthBuffer + swScanY * swFbWidth + swScanX;
            swStippleTest = s->stipple ? s->stipple + (swScanY & 3) * 8 : nullptr;
            s->span(s, std::min(length, swFbWidth - swScanX));
        }
        ++swScanY;
        for (i32 side = 0; side < 2; ++side)
        {
            swEdge* edge = active[side];
            if (swScanY >= edge->end)
            {
                if (++next[side] == s->counts[side])
                    return;
                active[side] = s->edges[side][next[side]];
            }
            else if (edge->error < 0)
            {
                edge->error += edge->remainder;
                edge->x += edge->step;
            }
            else
            {
                edge->error += edge->correction;
                edge->x += edge->step + 1;
            }
        }
    }
}

void swScanSurfaces()
{
    ARTS_UTIMED(agiRasterization);
    for (i32 i = 0; i < swSurfaceCount; ++i)
        swScanSurface(&swSurfaces[i]);
    swEdgeCount = 0;
    swSurfaceCount = 0;
}
"""


_INIT_SURFACE = r"""
i32 swComputeIntensity(agiScreenVtx& vertex)
{
    return agiCurState.GetFogMode() != agiFogMode::None ? i32(vertex.specular >> 21) : 0x700;
}

namespace {
struct swPlane
{
    f32 abx, aby, acx, acy;
    f32 inverse, offsetX, offsetY;

    swPlane(const agiScreenVtx& a, const agiScreenVtx& b, const agiScreenVtx& c)
        : abx(b.x - a.x), aby(b.y - a.y), acx(c.x - a.x), acy(c.y - a.y)
        , inverse(f32(1.0 / (double(abx) * acy - double(acx) * aby)))
        , offsetX(f32((swX[0] + 0.5) - a.x)), offsetY(f32((swY[0] + 0.5) - a.y))
    {}

    // The source keeps untruncated derivatives on the floating-point stack
    // until the subpixel correction is complete.
    void fixed(f32 a, f32 b, f32 c, double scale, i32& value, i32& dx, i32& dy) const
    {
        const f32 factor = f32(inverse * scale);
        const double x = ((double(b) - a) * acy - (double(c) - a) * aby) * factor;
        const double y = ((double(c) - a) * abx - (double(b) - a) * acx) * factor;
        dx = swInteger(x);
        dy = swInteger(y);
        value = swInteger(a * scale + (x * offsetX + y * offsetY));
    }

    void perspective(swSurface& s, f32 a, f32 b, f32 c) const
    {
        s.dx.w = f32(((double(b) - a) * acy - (double(c) - a) * aby) * inverse);
        s.dy.w = f32(((double(c) - a) * abx - (double(b) - a) * acx) * inverse);
        s.value.w = f32(a + (double(s.dx.w) * offsetX + double(s.dy.w) * offsetY));
    }
};

u32 swMeanColor(u32 a, u32 b, u32 c, u32 d)
{
    const u32 alpha = a & 0xFF000000;
    if (d)
        return alpha | (((a & 0xFCFCFC) + (b & 0xFCFCFC) + (c & 0xFCFCFC) + (d & 0xFCFCFC)) >> 2);
    return alpha | ((3 * ((a & 0xF8F8F8) + (b & 0xF8F8F8)) + 2 * (c & 0xF8F8F8)) >> 3);
}
}

swSurface* swInitSurface(agiScreenVtx a, agiScreenVtx b, agiScreenVtx c, u32 fourthColor)
{
    auto* texture = static_cast<agiSWTexDef*>(agiCurState.GetTexture());
    if (texture)
    {
        if (!texture->HaveGfxStarted())
        {
            if (!texture->LockSurfaceIfResident())
            {
                texture->PageInSurface();
                return nullptr;
            }
            texture->BeginGfx();
            texture->UnlockSurface();
        }
        if (!texture->Surface || !texture->Surface->lpLut)
            return nullptr;
    }
    if (swSurfaceCount >= 128)
        return nullptr;
    if (swIsInterlaced)
    {
        a.y *= 0.5f;
        b.y *= 0.5f;
        c.y *= 0.5f;
    }
    const swPlane plane(a, b, c);
    swSurface& s = swSurfaces[swSurfaceCount++];
    s.counts[0] = s.counts[1] = 0;
    s.texture = nullptr;
    s.x = swX[0];
    s.y = swY[0];
    const bool zRead = (agiEnableZBuffer & 1) && agiCurState.GetZEnable();
    const bool zWrite = (agiEnableZBuffer & 1) && agiCurState.GetZWrite();
    if (zRead || zWrite)
        plane.fixed(a.z, b.z, c.z, 65535.0 * 2048.0, s.value.z, s.dx.z, s.dy.z);
    s.span = zWrite && !zRead ? __spanLinearZwrite : __spanLinear;
    s.setup = __setupNone;
    const auto solid = [&s, zWrite](u32 color) {
        s.emit = zWrite ? __emitSolidZ : __emitSolid;
        s.setup = zWrite ? __setupZ : __setupNone;
        s.color = swFindColor(color);
    };

    const auto mode = agiCurState.GetDrawMode();
    if (mode == agiDrawWireframe)
        s.emit = __emitWireframe;
    else if (mode == agiDrawDepth)
        s.emit = __emitDepthComplexity;
    else if (mode == agiDrawSolid)
        solid(a.color);
    else if (!texture)
    {
        const u32 alpha = a.color >> 24;
        const u32 mean = swMeanColor(a.color, b.color, c.color, fourthColor);
        if (alpha == 255)
            solid(mean);
        else
        {
            s.color = swFindColor(mean);
            if (alpha >= 0x80 && alpha < 0x90)
                s.emit = __emitSemiBlack;
            else
            {
                s.emit = __emitStippleBlack;
                s.stipple = swStipple + ((a.color >> 23) & 0x1E0);
            }
        }
    }
    else
    {
        const auto& tex = texture->Tex;
        const auto& desc = *texture->Surface;
        auto* lut = static_cast<agiSWTexLut*>(desc.lpLut);
        u32 flags = agiEnableZBuffer ? u32(agiCurState.GetZEnable()) | (u32(agiCurState.GetZWrite()) << 1) : 0;
        if (tex.HasAlpha() || tex.UseChromakey()) flags |= 8;
        if (!tex.ShouldWrapU()) flags |= 128;
        if (!tex.ShouldWrapV()) flags |= 256;
        if (tex.Props & 0x4000)
        {
            flags |= 32;
            s.color = swFindColor(a.color);
        }
        s.stipple = nullptr;
        if (agiCurState.GetStippledAlpha() && (a.color >> 24) < 0xF0)
        {
            flags |= 4;
            s.stipple = swStipple + ((a.color >> 23) & 0x1E0);
        }
        s.setup = (flags & 3) ? __setupUVZ : __setupUV;
        if (tex.Props & 2)
        {
            flags |= 16;
            s.color = swClampColor(a.color);
            s.lut = lut->intensities_[7];
        }
        else
        {
            const auto fog = agiCurState.GetFogColor();
            if (lut->fog_color_ != fog)
                lut->BeginGfx();
            const i32 intensity = std::clamp(std::max({swComputeIntensity(a), swComputeIntensity(b),
                swComputeIntensity(c)}), 0, 0x700);
            s.lut = lut->intensities_[intensity >> 8];
            if (!(flags & 8) && intensity < 0x100)
            {
                solid(fog);
                return &s;
            }
        }

        u32 mip = 0;
        if (agiCurState.GetTexFilter() != agiTexFilter::Point && !tex.DisableMipMaps())
        {
            const double uvArea = (double(b.tu) - a.tu) * (double(c.tv) - a.tv)
                                - (double(c.tu) - a.tu) * (double(b.tv) - a.tv);
            const f32 ratio = f32(uvArea * desc.Height * desc.Width * plane.inverse);
            const i32 lod = i32((mem::bit_cast<u32>(ratio) >> 24) & 0x7F) - 63;
            mip = std::min(u32(std::max(lod, 0)), desc.MipMapCount - 3);
        }

        if ((agiCurState.GetTexturePerspective() || (tex.Props & 0x8000))
            && (std::abs(a.w - b.w) > PERSP_THRESH || std::abs(a.w - c.w) > PERSP_THRESH)
            && (std::max(std::abs(plane.abx), std::abs(plane.acx)) > XPTHRESH
                || std::max(std::abs(plane.aby), std::abs(plane.acy)) > YPTHRESH))
        {
            if (EnableParabolic)
                flags |= 64;
            else
            {
                plane.perspective(s, a.w, b.w, c.w);
                a.tu *= a.w;
                a.tv *= a.w;
                b.tu *= b.w;
                b.tv *= b.w;
                c.tu *= c.w;
                c.tv *= c.w;
                s.span = (flags & 3) == 2 ? __spanPerspXYZwrite : __spanPerspXY;
            }
        }

        plane.fixed(a.tu, b.tu, c.tu, double(desc.Width) * 65536, s.value.u, s.dx.u, s.dy.u);
        plane.fixed(a.tv, b.tv, c.tv, double(desc.Height) * 65536, s.value.v, s.dx.v, s.dy.v);
        if (!s.bind(texture, mip, flags))
        {
            --swSurfaceCount;
            return nullptr;
        }
        if (mip)
        {
            s.value.u >>= mip;
            s.value.v >>= mip;
            s.dx.u >>= mip;
            s.dx.v >>= mip;
            s.dy.u >>= mip;
            s.dy.v >>= mip;
        }
    }
    return &s;
}
"""

_PRIMITIVES = r"""
namespace {
void swProject(i32 i, const agiScreenVtx& vertex)
{
    swX[i] = (mem::bit_cast<u32>(vertex.x + 12288.0f) >> 10) & 0x7FF;
    swY[i] = (mem::bit_cast<u32>(vertex.y + swYBias) >> 10) & 0x7FF;
    swZ[i] = vertex.z;
}

bool swVisible(i32 count)
{
    swArea = 0;
    for (i32 i = 0, previous = count - 1; i < count; previous = i++)
        swArea += swX[previous] * swY[i] - swY[previous] * swX[i];
    if (!swArea)
        return false;
    const auto cull = agiCurState.GetCullMode();
    if (!BACKFACE || cull == agiCullMode::None)
        return true;
    const bool clockwise = (swArea < 0) != bool(FLIPWINDING);
    return cull != (clockwise ? agiCullMode::CW : agiCullMode::CCW);
}

void swRender(i32 count, const agiScreenVtx& a, const agiScreenVtx& b, const agiScreenVtx& c, u32 color)
{
    swActive = swInitSurface(a, b, c, color);
    if (swActive)
    {
        ++STATS.Tris;
        for (i32 i = 0; i < count; ++i)
            swAddEdge(i, i + 1 == count ? 0 : i + 1);
        swScanSurfaces();
    }
}
}

void swTri(agiScreenVtx* a, agiScreenVtx* b, agiScreenVtx* c)
{
    if (!IsAppActive())
        return;
    swProject(0, *a);
    swProject(1, *b);
    swProject(2, *c);
    if (swVisible(3))
        swRender(3, *a, *b, *c, 0);
}

void swQuad(agiScreenVtx* a, agiScreenVtx* b, agiScreenVtx* c, agiScreenVtx* d)
{
    if (!IsAppActive())
        return;
    if (!QUADS)
    {
        swTri(a, b, c);
        swTri(a, c, d);
        return;
    }
    swProject(0, *a);
    swProject(1, *b);
    swProject(2, *c);
    swProject(3, *d);
    if (!swVisible(4))
        return;
    // Choose the three consecutive vertices with the largest Z change.
    // The original comparison tree breaks ties in favor of the later triple.
    const f32 ab = std::abs(a->z - b->z), bc = std::abs(b->z - c->z);
    const f32 cd = std::abs(c->z - d->z), da = std::abs(d->z - a->z);
    const f32 abc = ab + bc, bcd = bc + cd, cda = cd + da, dab = da + ab;
    if (abc > bcd && abc > cda && abc > dab)
        swRender(4, *a, *b, *c, d->color);
    else if (bcd > cda && bcd > dab)
        swRender(4, *b, *c, *d, a->color);
    else if (cda > dab)
        swRender(4, *c, *d, *a, b->color);
    else
        swRender(4, *d, *a, *b, c->color);
}

namespace {
// Select three adjacent vertices for interpolation. loc_5371B3 compares
// each inner corner with the same end-corner baseline, not a running maximum.
i32 swPolygonCorner(const agiScreenVtx* polygon, i32 count)
{
    const auto change = [polygon, count](i32 i) {
        const f32 here = polygon[i].z;
        return std::abs(polygon[i == 0 ? count - 1 : i - 1].z - here)
             + std::abs(polygon[i + 1 == count ? 0 : i + 1].z - here);
    };
    const f32 first = change(0), last = change(count - 1);
    i32 selected = first > last ? 0 : count - 1;
    const f32 baseline = first > last ? first : last;
    for (i32 i = 1; i + 1 < count; ++i)
        if (change(i) > baseline)
            selected = i;
    return selected;
}
}

void swPoly(agiScreenVtx* vertices, i32 count)
{
    if (count == 3)
        return swTri(vertices, vertices + 1, vertices + 2);
    if (count == 4)
        return swQuad(vertices, vertices + 1, vertices + 2, vertices + 3);
    if (!IsAppActive() || count < 3)
        return;
    if (!QUADS)
    {
        for (i32 i = 1; i + 1 < count; ++i)
            swTri(vertices, vertices + i, vertices + i + 1);
        return;
    }

    // agiworld/meshrend.cpp passes a 16-entry clip buffer here.
    agiScreenVtx polygon[16];
    if (count > 16)
        return;
    i32 used = 0;
    for (i32 i = 0; i < count; ++i)
    {
        swProject(used, vertices[i]);
        if (!used || swX[used] != swX[used - 1] || swY[used] != swY[used - 1])
            polygon[used++] = vertices[i];
    }
    if (used < 3 || !swVisible(used))
        return;
    const i32 middle = swPolygonCorner(polygon, used);
    const i32 before = middle == 0 ? used - 1 : middle - 1;
    const i32 after = middle + 1 == used ? 0 : middle + 1;
    swActive = swInitSurface(polygon[before], polygon[middle], polygon[after], 0);
    if (swActive)
    {
        for (i32 i = 0, previous = used - 1; i < used; previous = i++)
            swAddEdge(previous, i);
        swScanSurfaces();
    }
}
"""
