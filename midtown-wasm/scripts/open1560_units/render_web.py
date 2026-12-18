"""Open1560 standalone city drawing, mirrors and sky from the pinned source."""

from hashlib import sha256


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Unexpected Open1560 render-web layout")
    return text.replace(old, new)


def _sky(text):
    # Offset +4 is a mesh reference in every user of this field (not a float).
    return _replace(text, "    f32 Mesh;", "    friend class asRenderWeb;\n    friend class mmRainAudio;\n"
                    "    class agiMeshSet* Mesh;")


def _mesh(text):
    text = _replace(text, "    ARTS_EXPORT ~agiMeshSet();", """    ARTS_EXPORT ~agiMeshSet();
    void AddRef() { ++ref_count_; }""")
    return _replace(text, "    u32 ref_count_ {1};", "    friend class mmSky;\n    u32 ref_count_ {1};")


def _card(text):
    # The loader owns its arrays. CurrentMeshCard is only a transient drawing
    # view. Keep the original 16-byte layout and prevent accidental ownership copies.
    return _replace(text, "    i32 VertCount {};", """    agiMeshCardInfo() = default;
    ~agiMeshCardInfo();
    agiMeshCardInfo(const agiMeshCardInfo&) = delete;
    agiMeshCardInfo& operator=(const agiMeshCardInfo&) = delete;
    i32 VertCount {};""")


PORTS = {
    "mmcity/sky.h": ("23d6d34ec40b0b3e2e96e36c32bae99868758cdc56590d5ea06e201b2003fe35", _sky),
    "agiworld/meshset.h": ("e4148253f3649afbc1f3f084b0b740a0aa3471620637c559d59dbe5d8139acbb", _mesh),
    "agiworld/meshrend.h": ("a574c531eeb731a7667412db8b30749a1cb8500eb700782c81895a88ce89a085", _card),
}

SOURCES = ("mmeffects/ptx.cpp",)


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 render web assembly")
    return _WEB + _DRAW + _CARDS


_WEB = r"""// Generated from the pinned GPL-3.0 Open1560 sources.
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agi/viewport.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshrend.h"
#include "agiworld/quality.h"
#include "agiworld/texsort.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "dyna7/gfx.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "pcwindis/setupdata.h"
#include <vector>

static_assert(sizeof(void*) == 4 && sizeof(mmSky) == 8);
static_assert(sizeof(agiViewParameters) == 0x12c && sizeof(Matrix34) == 48);
static_assert(sizeof(agiMeshCardInfo) == 16 && sizeof(agiMeshCardVertex) == 16);

extern f32 MirrorDist; // Original configurable value in mmcity/renderweb.cpp.
extern i32 mm1TexturedSky; // sym_6A8E9C from asRenderWeb::Update.
i32 PopupEnabled {};
i32 MULTIPASS = 1;
u32 ShadowColor = 0xff000000u;
Matrix34* GridMtx {};
i32 agiTexSorter::TotalTris {};
i32 upperCount {}, pass1Count {}, pass2Count {}, pass3Count {}, pass4Count {};

namespace {
struct MirrorRect
{
    i32 x, y, width, height;
};

MirrorRect mirrorBorder {};

MirrorRect mirrorPixels(f32 x, f32 y, f32 width, f32 height, i32 screenWidth, i32 screenHeight)
{
    // Normalized rendering uses a bottom-left origin, the 2D border uses top-left.
    return {i32(double(x) * screenWidth), i32((1.0 - (double(y) + height)) * screenHeight),
            i32(double(width) * screenWidth), i32(double(height) * screenHeight)};
}

void countTriangles(i32& counter, i32 before)
{
    counter = i32(u32(counter) + u32(agiTexSorter::TotalTris) - u32(before));
}
}

void asRenderWeb::SetMirrorPos(f32 x, f32 y, f32 width, f32 height, f32 fov)
{
    auto& params = Viewport->GetParams();
    params.X = x;
    params.Y = y;
    params.Width = width;
    params.Height = height;
    ++agiViewParameters::ViewSerial;
    const i32 w = Pipe()->GetWidth(), h = Pipe()->GetHeight();
    params.Perspective(fov, f32((double(w) * width) / (double(h) * height)), 1.0f, MirrorDist);
    mirrorBorder = mirrorPixels(x, y, width, height, w, h);
}

void DrawMirrorBorder()
{
    const auto& r = mirrorBorder;
    Pipe()->ClearRect(r.x, r.y, r.width, 1, 0);
    Pipe()->ClearRect(r.x, r.y + r.height - 1, r.width, 1, 0);
    Pipe()->ClearRect(r.x, r.y + 1, 1, r.height - 2, 0);
    Pipe()->ClearRect(r.x + r.width - 1, r.y + 1, 1, r.height - 2, 0);
}

void asRenderWeb::UpdateMirror()
{
    if (!EnableMirror || !CarCamera || !MirrorMatrix || Sim()->IsPaused() || PopupEnabled)
        return;
    auto* saved = ::Viewport();
    Viewport->Activate();
    auto& params = Viewport->GetParams();
    params.Camera.Dot(*MirrorMatrix, *CarCamera);
    params.View.FastInverse(params.Camera);
    params.ModelView.Dot(params.World, params.View);
    ++agiViewParameters::MtxSerial;
    CurrentPass = 1;
    asPortalWeb::Update();
    saved->Activate();
    CurrentPass = 0;
    CullMgr()->DeclareBitmap(this, nullptr);
}

// game.asm 180607-181025, including the patch that leaves InvLodFactor alone.
void asRenderWeb::Cull()
{
    if (!Pipe()->in_scene_)
    {
        DrawMirrorBorder();
        return;
    }

    auto* saved = ::Viewport();
    if (CurrentPass == 1)
    {
        Viewport->Activate();
        Viewport->Clear(((ZREAD || ZWRITE) ? AGI_VIEW_CLEAR_ZBUFFER : 0) |
                        (mm1TexturedSky ? 0 : AGI_VIEW_CLEAR_TARGET));
        agiMeshSet::FlipX = true;
        agiCurState.SetCullMode(agiCullMode::CW);
    }

    if (mm1TexturedSky)
    {
        agiCurState.SetZWrite(false);
        agiCurState.SetZEnable(false);
        const auto fog = agiCurState.SetFogMode(agiFogMode::None);
        mmSky::Instance->Draw(::Viewport()->GetParams().Camera);
        TexSorter()->Cull(true);
        agiCurState.SetFogMode(fog);
    }

    // Both writes read ZREAD here. ZWRITE participates in mirror clearing.
    auto before = agiTexSorter::TotalTris;
    agiCurState.SetZWrite(ZREAD != 0);
    agiCurState.SetZEnable(ZREAD != 0);
    CullCity()->ObjectsChain.Draw(200, 0, 2, 1, agiRQ.FarClip);
    TexSorter()->Cull(true);
    countTriangles(upperCount, before);

    if (MULTIPASS)
    {
        SubClip = EnableSubClip != 0;
        before = agiTexSorter::TotalTris;
        PassMask = RENDER_PASS_TERRAIN;
        asPortalWeb::Cull(Front2Back != 0);
        TexSorter()->Cull(true);
        countTriangles(pass1Count, before);

        if (agiRQ.Shadow)
        {
            SubClip = false;
            before = agiTexSorter::TotalTris;
            PassMask = RENDER_PASS_SHADOWS;
            const auto culling = agiCurState.GetCullMode();
            if ((ShadowColor >> 24) != 0xff)
                agiCurState.SetAlphaEnable(true);
            agiCurState.SetCullMode(agiCullMode::None);
            const auto depth = agiMeshSet::DepthOffset;
            if (ShadowZBias != 0.0f)
                agiMeshSet::DepthOffset -= ShadowZBias;
            asPortalWeb::Cull(false);
            agiMeshSet::DepthOffset = depth;
            TexSorter()->Cull(true);
            countTriangles(pass2Count, before);
            agiCurState.SetCullMode(culling);
            agiCurState.SetAlphaEnable(false);
        }

        SubClip = EnableSubClip != 0;
        before = agiTexSorter::TotalTris;
        PassMask = RENDER_PASS_BUILDINGS;
        asPortalWeb::Cull(Front2Back != 0);
        TexSorter()->Cull(true);
        countTriangles(pass3Count, before);

        SubClip = false;
        before = agiTexSorter::TotalTris;
        PassMask = RENDER_PASS_OBJECTS;
        asPortalWeb::Cull(Front2Back != 0);
        TexSorter()->Cull(true);
        if (MMSTATE.TimeOfDay > mmTimeOfDay::Noon)
        {
            PassMask = RENDER_PASS_LIGHTS;
            asPortalWeb::Cull(false);
            TexSorter()->Cull(true);
        }
        countTriangles(pass4Count, before);
    }
    else
    {
        SubClip = EnableSubClip != 0;
        PassMask = RENDER_PASS_TERRAIN | RENDER_PASS_BUILDINGS | RENDER_PASS_OBJECTS;
        if (agiRQ.Shadow)
            PassMask |= RENDER_PASS_SHADOWS;
        asPortalWeb::Cull(false);
        TexSorter()->Cull(true);
    }

    agiCurState.SetZEnable(true);
    agiCurState.SetZWrite(false);
    if (!GetRendererInfo().SmoothAlpha)
        agiCurState.SetStippledAlpha(true);
    for (i32 i = 0; i < PtxCount; ++i)
        Particles[i]->Cull();
    TexSorter()->Cull(true);
    agiCurState.SetStippledAlpha(false);
    if (EnableMirror)
        ++CurrentPass;
    saved->Activate();
    agiMeshSet::FlipX = false;
    agiCurState.SetCullMode(agiCullMode::CCW);

#ifdef ARTS_DEV_BUILD
    if (GridMtx)
    {
        DrawBegin(*GridMtx);
        DrawColor(Vector3(0, 0, 1));
        for (f32 x = -3; x <= 3; x += 1)
            for (f32 y = -3; y <= 3; y += 1)
                for (f32 z = -3; z <= 3; z += 1)
                {
                    DrawLine(x, -3, z, x, 3, z);
                    DrawLine(x, y, -3, x, y, 3);
                    DrawLine(-3, y, z, 3, y, z);
                }
        DrawEnd();
    }
#endif
}
"""


_DRAW = r"""
namespace {
struct VisibleInstance
{
    mmInstance* instance;
    f32 depth;
};

// As in loc_4926FB, choose the first maximum and swap it into position.
// Equal depth instances follow the original selection ordering.
void sortByDepth(std::vector<VisibleInstance>& visible)
{
    for (usize i = 0; i < visible.size(); ++i)
    {
        usize best = i;
        for (usize j = i + 1; j < visible.size(); ++j)
            if (visible[j].depth > visible[best].depth)
                best = j;
        std::swap(visible[i], visible[best]);
    }
}

double cameraDepth(const Matrix34& camera, const Vector3& point)
{
    return (double(camera.m3.x) - point.x) * camera.m2.x +
           (double(camera.m3.y) - point.y) * camera.m2.y +
           (double(camera.m3.z) - point.z) * camera.m2.z;
}
}

void mmInstChain::Draw(i16 room, i16 flags, u32 table, i32 sort, f32 farClip)
{
    ArAssert(room >= 0 && room < NumChains, "chain >= 0 && chain < NumChains");
    auto& view = Viewport()->GetParams();
    mmInstance::LodTableIndex = table;
    const i32 count = static_cast<u16>(ChainCounts[room]);
    if (count > WorstCount)
    {
        WorstCount = count;
        WorstRoom = room;
    }
    // Keep the variable-length per-room lists off the fixed WebAssembly stack.
    std::vector<VisibleInstance> visible;
    visible.reserve(count);
    i32 visited = 0;
    for (auto* instance = Chains[room]; instance; instance = instance->ChainNext)
    {
        ++visited;
        if (!instance->TestFlags(INST_FLAG_ACTIVE) || !instance->GetMeshSet(INST_LOD_HIGH, 0) ||
            instance->GetFlags(flags) != flags)
            continue;
        auto& position = instance->GetPos();
        if (EnableSphereCull)
        {
            const auto* mesh = instance->GetMeshSet(INST_LOD_HIGH, 0);
            const f32 radius = mesh ? mesh->Radius * instance->GetScale() : 0.0f;
            if (!view.SphereVisible(position, radius))
                continue;
        }
        const auto depth = cameraDepth(view.Camera, position);
        if (depth <= farClip)
            visible.push_back({instance, static_cast<f32>(depth)});
    }
    ArAssert(visited == count, "i+j == count");
    if (sort)
        sortByDepth(visible);
    for (const auto& item : visible)
    {
        if (flags & INST_FLAG_SHADOW)
            item.instance->DrawShadow();
        else if (flags)
            item.instance->DrawGlow();
        else
        {
            const auto lod = item.instance->ComputeLod(std::max(0.f, item.depth), asRenderWeb::InvLodFactor);
            item.instance->Draw(lod);
        }
    }
}

u32 mmSky::Color = 0xffffffffu;
i32 mmSky::DoFlash {};
mmSky* mmSky::Instance {};
agiTexDef* FlashTex {};
f32 SkyScale = 0.015f;

mmSky::mmSky() : Mesh(nullptr)
{
    Instance = this;
    FlashTex = (MMSTATE.Weather == mmWeather::Rain && MMSTATE.TimeOfDay == mmTimeOfDay::Night)
        ? GetPackedTexture("SKY_DR_FLASH", 0).release() : nullptr;
}

mmSky::~mmSky()
{
    if (Mesh && !--Mesh->ref_count_)
        delete Mesh;
    Instance = nullptr;
}

void mmSky::Init(aconst char* name)
{
    Mesh = GetMeshSet(name, nullptr, nullptr, MESH_SET_KEEP_LOADED | MESH_SET_CPV | MESH_SET_NORMAL | MESH_SET_UV);
}

void mmSky::SetTexture(agiTexDef* texture)
{
    if (Mesh)
        Mesh->Textures[0][1] = texture;
}

void mmSky::Draw(Matrix34& camera)
{
    if (Sim()->IsDebugDrawEnabled())
        return;
    Matrix34 matrix;
    matrix.Identity();
    matrix.m3 = camera.m3;
    // Rotate applied to identity is RotateAbs, with translation unchanged.
    matrix.RotateAbs(YAXIS, Sim()->GetElapsed() * RotationSpeed);
    double y = camera.m3.y;
    if (!agiCurState.GetSoftwareRendering())
    {
        const auto scale = ViewParams().Far * 0.1f;
        matrix.Scale(scale);
        y *= scale;
    }
    matrix.m3.y = f32(double(matrix.m3.y) - y * SkyScale);
    const f32 scale = agiMeshSet::DepthScale;
    const f32 offset = agiMeshSet::DepthOffset;
    agiMeshSet::DepthScale = 0.0f;
    agiMeshSet::DepthOffset = 1.0f;
    Viewport()->SetWorld(matrix);
    if (DoFlash && FlashTex)
    {
        auto* saved = Mesh->Textures[0][1];
        SetTexture(FlashTex);
        Mesh->Draw(MESH_DRAW_CLIP);
        SetTexture(saved);
        DoFlash = 0;
    }
    else
        Mesh->DrawColor(Color, MESH_DRAW_CLIP);
    agiMeshSet::DepthScale = scale;
    agiMeshSet::DepthOffset = offset;
}
"""


_CARDS = r"""
// game.asm 324320-324710, 334808-335013, 423239-423356.
namespace {
Matrix34 localWorld; // sym_72D360

Vector3 localDirection(const Matrix34& matrix, const Vector3& value)
{
    auto dot = [&](const Vector3& axis) {
        return f32(double(axis.y) * value.y + double(axis.z) * value.z + double(axis.x) * value.x);
    };
    return {dot(matrix.m0), dot(matrix.m1), dot(matrix.m2)};
}

Matrix34 projectMesh(const agiViewParameters& params)
{
    auto project = [&](const Vector3& v) -> Vector3 {
        return {f32(double(v.x) * params.ProjX + double(v.z) * params.ProjXZ),
                f32(double(v.y) * params.ProjY + double(v.z) * params.ProjYZ), -v.z};
    };
    const auto& mv = params.ModelView;
    return {project(mv.m0), project(mv.m1), project(mv.m2), project(mv.m3)};
}
}

void Matrix34::Normalize()
{
    m0 = ~(m1 % m2);
    m1 = ~(m2 % m0);
    m2 = ~m2;
}

void ARTS_FASTCALL agiMeshSet::InitMtx(agiViewParameters& params, i32 planes)
{
    M = projectMesh(params);
    localWorld = params.World;
    const auto& mv = params.ModelView;
    auto length2 = [](const Vector3& axis) {
        return double(axis.y) * axis.y + double(axis.z) * axis.z + double(axis.x) * axis.x;
    };
    const double basisSize = length2(mv.m0) + length2(mv.m1) + length2(mv.m2);
    if (!(basisSize >= 2.99 && basisSize <= 3.01))
    {
        localWorld.Normalize();
        AllowEyeBackfacing = false;
        return;
    }
    AllowEyeBackfacing = planes && !MirrorMode;
    if (AllowEyeBackfacing)
        EyePos = -localDirection(mv, mv.m3);
}

void agiMeshSet::InitLocalize()
{
    LocPos = -localDirection(localWorld, localWorld.m3);
}

void agiMeshSet::LocalizeDirection(Vector3& dest, Vector3& source)
{
    dest = localDirection(localWorld, source);
}

void ARTS_FASTCALL agiMeshSet::Init(i32 planes)
{
    auto& params = Viewport()->GetParams();
    ProjZZ = -params.ProjZZ;
    ProjZW = params.ProjZW;
    if (MtxSerial != agiViewParameters::MtxSerial)
    {
        MtxSerial = agiViewParameters::MtxSerial;
        InitMtx(params, planes);
    }
    if (ViewSerial != agiViewParameters::ViewSerial)
    {
        ViewSerial = agiViewParameters::ViewSerial;
        InitViewport(params);
    }
}

f32 MinCardSize {};
f32 MaxCardSize = 2.f;
agiMeshCardInfo CurrentMeshCard {};

namespace {
void releaseCard(agiMeshCardInfo& card)
{
    if (card.Rotations && CurrentMeshCard.Rotations == card.Rotations)
    {
        CurrentMeshCard.Rotations = CurrentMeshCard.Frames = nullptr;
        CurrentMeshCard.PointCount = CurrentMeshCard.VertCount = 0;
    }
    delete[] card.Rotations;
    delete[] card.Frames;
}

void fillCard(agiMeshCardInfo& card, const agiMeshCardVertex* vertices, i32 columns, i32 rows)
{
    const f32 step = 0x1.921fb6p+2f / card.PointCount;
    double angle = 0;
    for (i32 i = 0; i < card.PointCount; ++i, angle += step)
    {
        const auto c = f32(std::cos(angle)), s = f32(std::sin(angle));
        for (i32 j = 0; j < card.VertCount; ++j)
        {
            const auto& p = vertices[j];
            card.Rotations[4 * i + j] = {f32(double(c) * p.x - double(s) * p.y),
                                         f32(double(c) * p.y + double(s) * p.x)};
        }
    }
    const f32 du = 1.0f / columns, dv = 1.0f / rows;
    Vector2* frame = card.Frames;
    for (i32 y = 0; y < rows; ++y)
        for (i32 x = 0; x < columns; ++x, frame += 4)
            for (i32 j = 0; j < card.VertCount; ++j)
                frame[j] = {f32((double(vertices[j].tu) + x) * du),
                            f32((double(vertices[j].tv) + y) * dv)};
}
}

agiMeshCardInfo::~agiMeshCardInfo()
{
    if (this != &CurrentMeshCard)
        releaseCard(*this);
}

void agiMeshCardInfo::Init(i32 count, agiMeshCardVertex* vertices, i32 rotations, i32 columns, i32 rows)
{
    ArAssert(count == 3 || count == 4, "vc == 3 || vc == 4");
    ArAssert(rotations > 0 && columns > 0 && rows > 0, "Invalid mesh card dimensions");
    constexpr usize maxFrames = SIZE_MAX / (4 * sizeof(Vector2));
    ArAssert(usize(rotations) <= maxFrames && usize(columns) <= maxFrames / rows,
        "Mesh card allocation overflow");
    auto positions = std::make_unique<Vector2[]>(4 * usize(rotations));
    auto frames = std::make_unique<Vector2[]>(4 * usize(rows) * columns);
    releaseCard(*this);
    VertCount = count;
    PointCount = rotations;
    Rotations = positions.release();
    Frames = frames.release();
    fillCard(*this, vertices, columns, rows);
}

void agiMeshSet::InitCards(agiMeshCardInfo& info)
{
    CurrentMeshCard.VertCount = info.VertCount;
    CurrentMeshCard.PointCount = info.PointCount;
    CurrentMeshCard.Rotations = info.Rotations;
    CurrentMeshCard.Frames = info.Frames;
    Init(0);
}
"""

