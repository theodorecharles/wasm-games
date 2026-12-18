"""Project, light, classify and map vertices using the pinned Open1560 routines."""
from hashlib import sha256


_ASM_SHA256 = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _vertex_layout(source: str) -> str:
    # game.asm uses 6968h as the group limit, not decimal 6968. AddSurface
    # starts its scratch polygon at precisely that index (stru_8B2FD8).
    # 863488 bytes + three 32-byte vertices + 104 dwords = 27000 slots.
    changes = {
        "struct agiAdjunctData;": "struct agiAdjunctData { u8 outcode; };",
        "struct agiLitVtx;": """struct agiLitVtx
{
    f32 x, y, z;
    Vector3* normal;
    u32 color, specular;
    f32 tu, tv;
};""",
        "    ARTS_IMPORT static agiAdjunctData Adj[6968];": """    static constexpr i32 MaxVertices = 0x6968;
    static constexpr i32 ClipScratch = 16;
    ARTS_IMPORT static agiAdjunctData Adj[MaxVertices + ClipScratch];""",
        "    ARTS_IMPORT static agiVtx Vtx[6968];":
            "    ARTS_IMPORT static agiVtx Vtx[MaxVertices + ClipScratch];",
    }
    for old, new in changes.items():
        if source.count(old) != 1:
            raise ValueError(f"Unexpected Open1560 projection declaration: {old}")
        source = source.replace(old, new)
    return source


PORTS = {
    "agirend/projvtx.h": ("3088b9d6ea4626c94a3b1d77ad4f7110c5b5ec4bb6cbf38dfdf724ff149c91bb", _vertex_layout),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _ASM_SHA256:
        raise ValueError("Unexpected Open1560 projection source")
    return _CPP


_CPP = r'''// Generated from the supplied Open1560 game.asm, InitMtx through Init.
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "agirend/lighter.h"
#include "agirend/projvtx.h"
#include <cstddef>
#include <limits>

static_assert(sizeof(f32) == 4 && std::numeric_limits<f32>::is_iec559);
static_assert(sizeof(Matrix34) == 48 && offsetof(Matrix34, m3) == 36);
static_assert(sizeof(agiVtx) == 32 && offsetof(agiScreenVtx, w) == 0x0c &&
              offsetof(agiScreenVtx, color) == 0x10 && offsetof(agiScreenVtx, tu) == 0x18);
static_assert(sizeof(void*) != 4 || (sizeof(agiLitVtx) == 32 && offsetof(agiLitVtx, normal) == 0x0c &&
              offsetof(agiLitVtx, color) == 0x10 && offsetof(agiLitVtx, tu) == 0x18));
static_assert(sizeof(agiProjVtx::Vtx) == 864000 && sizeof(agiProjVtx::Adj) == 27000);
static_assert(offsetof(agiStats, VertsXfrm) == 0x10 && offsetof(agiStats, VertsLit) == 0x14 &&
              offsetof(agiStats, VertsOut) == 0x18);

f32 DepthOffset = 0.5f;
f32 DepthScale = 0.5f;
i32 clip_pz {};

agiAdjunctData agiProjVtx::Adj[MaxVertices + ClipScratch] {};
agiVtx agiProjVtx::Vtx[MaxVertices + ClipScratch] {};
agiLighter* agiProjVtx::LIGHTER {};
Matrix34 agiProjVtx::M {}, agiProjVtx::M2 {};
i32 agiProjVtx::NeedsClip {}, agiProjVtx::NoModelView {}, agiProjVtx::Orthographic {};
f32 agiProjVtx::ScreenWidth {}, agiProjVtx::ScreenHeight {};
f32 agiProjVtx::HalfWidth {}, agiProjVtx::HalfHeight {};
f32 agiProjVtx::OffsX {}, agiProjVtx::OffsY {};
f32 agiProjVtx::ProjX {}, agiProjVtx::ProjXZ {}, agiProjVtx::ProjY {}, agiProjVtx::ProjYZ {};
f32 agiProjVtx::ProjZW {}, agiProjVtx::ProjZZ {};

namespace {
u32 forcedColor {}; // sym_8B3218

// The source rounds at the x87 stores to single precision. Retain the
// z+y, x, translation evaluation order between stores.
Vector3 transformVertex(const Matrix34& m, const agiLitVtx& vertex)
{
    auto dot = [&](f32 x, f32 y, f32 z, f32 offset) {
        return static_cast<f32>(((double(z) * vertex.z + double(y) * vertex.y)
                                + double(x) * vertex.x) + offset);
    };
    return {dot(m.m0.x, m.m1.x, m.m2.x, m.m3.x),
            dot(m.m0.y, m.m1.y, m.m2.y, m.m3.y),
            dot(m.m0.z, m.m1.z, m.m2.z, m.m3.z)};
}

double clipUnit(double value)
{
    // An unordered first comparison follows the lower clamp path.
    if (!(value >= -1.0)) return -1.0;
    return value > 1.0 ? 1.0 : value;
}

u32 depthSpecular(double depth)
{
    // flt_62148C = 2^32. __ftol truncates to a signed qword before
    // complementing the low dword and keeping only its high byte.
    const double scaled = depth * 0x1p32;
    if (!(scaled >= -0x1p63 && scaled < 0x1p63)) return 0xff000000u;
    return ~static_cast<u32>(static_cast<i64>(scaled)) & 0xff000000u;
}
} // namespace

void agiProjVtx::InitMtx(Matrix34& matrix, f32 x, f32 y, f32 xz, f32 yz)
{
    auto project = [=](const Vector3& v) -> Vector3 {
        return {static_cast<f32>(double(v.x) * x + double(v.z) * xz),
                static_cast<f32>(double(v.y) * y + double(v.z) * yz), -v.z};
    };
    M = {project(matrix.m0), project(matrix.m1), project(matrix.m2), project(matrix.m3)};
    M2 = matrix;
    ProjX = x;
    ProjY = y;
    ProjXZ = xz;
    ProjYZ = yz;
}

void agiProjVtx::SetOutcode(i32 index)
{
    ++STATS.VertsOut;
    const auto& v = Vtx[index].Screen;
    const i32 x = v.x < -v.w ? 2 : v.x > v.w ? 1 : 0;
    const i32 y = v.y < -v.w ? 8 : v.y > v.w ? 4 : 0;
    const i32 z = v.z < -v.w ? 32 : v.z > v.w ? clip_pz : 0;
    Adj[index].outcode = static_cast<u8>(x | y | z);
}

i32 agiProjVtx::Project(i32 index, agiLitVtx* vertex)
{
    ++STATS.VertsXfrm;
    auto& v = Vtx[index].Screen;
    if (NoModelView)
    {
        v.x = vertex->x * ProjX;
        v.y = vertex->y * ProjY;
        v.w = -vertex->z;
        v.color = forcedColor ? forcedColor : vertex->color;
    }
    else if (vertex->normal && LIGHTER)
    {
        ++STATS.VertsLit;
        const Vector3 view = transformVertex(M2, *vertex);
        v.x = view.x;
        v.y = view.y;
        v.z = view.z;
        v.color = forcedColor ? forcedColor : LIGHTER->LightVertex(vertex->color, vertex, vertex->normal);
        v.x = static_cast<f32>(double(ProjX) * v.x + double(ProjXZ) * v.z);
        v.y = static_cast<f32>(double(ProjY) * v.y + double(ProjYZ) * v.z);
        v.w = -v.z;
    }
    else
    {
        const Vector3 projected = transformVertex(M, *vertex);
        v.x = projected.x;
        v.y = projected.y;
        v.w = projected.z;
        v.color = forcedColor ? forcedColor : vertex->color;
    }
    v.z = static_cast<f32>(double(ProjZZ) * v.w + ProjZW);
    if (Orthographic) v.w = 1.0f;
    v.tu = vertex->tu;
    v.tv = vertex->tv;
    if (NeedsClip) SetOutcode(index);
    else Adj[index].outcode = 0;
    return Adj[index].outcode;
}

void agiProjVtx::ToScreen(i32 index)
{
    auto& v = Vtx[index].Screen;
    if (Orthographic)
    {
        v.x = static_cast<f32>(double(HalfWidth) * v.x + OffsX);
        v.y = static_cast<f32>(double(HalfHeight) * v.y + OffsY);
        v.z = static_cast<f32>(double(DepthScale) * v.z + DepthOffset);
        return;
    }
    // FST keeps the original reciprocal for x. The other two components
    // use the single-precision value reloaded from the vertex.
    const double reciprocal = 1.0 / v.w;
    v.w = static_cast<f32>(reciprocal);
    v.x = static_cast<f32>(clipUnit(reciprocal * v.x) * HalfWidth + OffsX);
    v.y = static_cast<f32>(clipUnit(double(v.y) * v.w) * HalfHeight + OffsY);
    const double depth = clipUnit(double(v.z) * v.w) * DepthScale + DepthOffset;
    v.z = static_cast<f32>(depth);
    v.specular = depthSpecular(depth);
}

namespace {
void initProjection(agiViewParameters& params, i32 width, i32 height, i32 clip, agiLighter* lighter, u32 mask)
{
    using P = agiProjVtx;
    P::NeedsClip = clip;
    clip_pz = agiCurState.GetZFunc() == agiCmpFunc::Always ? 0 : 0x10;
    P::ProjZZ = -params.ProjZZ;
    P::ProjZW = params.ProjZW;
    P::Orthographic = params.Orthographic;
    P::InitMtx(params.ModelView, params.ProjX, params.ProjY, params.ProjXZ, params.ProjYZ);
    const auto mode = agiCurState.GetDrawMode();
    P::LIGHTER = agiLighter::LMODEL && static_cast<i8>(mode) >= agiDrawSolid ? lighter : nullptr;
    P::ScreenWidth = static_cast<f32>(width);
    P::ScreenHeight = static_cast<f32>(height);
    P::HalfWidth = static_cast<f32>(double(width >> 1) * params.Width);
    P::HalfHeight = static_cast<f32>(-double(height >> 1) * params.Height);
    P::OffsX = static_cast<f32>(double(width) * params.X + P::HalfWidth);
    P::OffsY = static_cast<f32>(height - (params.Y + 0.5 * params.Height) * height);
    if (mode == agiDrawWireframe)
    {
        P::OffsX += 1.0f;
        P::OffsY += 1.0f;
        P::HalfWidth -= 2.0f;
        P::HalfHeight += 2.0f;
    }
    if (P::LIGHTER)
        P::LIGHTER->TransformAll(&params.World, &params.Camera.m3, mask);

    // The renderer reads the draw mode again after the lighting callback.
    switch (agiCurState.GetDrawMode())
    {
    case agiDrawDepth:
        forcedColor = 0xff202020u;
        break;
    case agiDrawColored:
        forcedColor = agiCurState.GetSpecular();
        if (!forcedColor) forcedColor = 1;
        break;
    default:
        forcedColor = 0;
    }
}
} // namespace

void agiProjVtx::Init(i32 clip, agiLighter* lighter, u32 mask)
{
    initProjection(Viewport()->GetParams(), Pipe()->GetWidth(), Pipe()->GetHeight(), clip, lighter, mask);
}
'''
