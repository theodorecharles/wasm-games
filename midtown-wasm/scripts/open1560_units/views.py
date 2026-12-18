"""Generate the pinned Open1560 view, light and parameter routines."""
from hashlib import sha256

_ASM_SHA256 = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _light_model_layout(source: str) -> str:
    # In standalone builds b32 aliases bool. Keep the four 32-bit flags in
    # the original 10-dword parameter record, including its trailing flags.
    for field in ("LocalViewer", "Enabled", "Monochromatic", "Changed"):
        old = f"    b32 {field};"
        if source.count(old) != 1:
            raise ValueError(f"Unexpected Open1560 light model field {field}")
        source = source.replace(old, f"    i32 {field};")
    return source


def _replace(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Open1560 DLP layout at {old!r}")
    return source.replace(old, new)


def _dlp_layout(source: str) -> str:
    source = _replace(source, '#include "refresh.h"', '#include "refresh.h"\n#include "vector7/vector3.h"')
    return _replace(source, "    u8 gap18[0x7C];", """    friend class agiPipeline;
    friend class DynamicDLP;
    friend class RDynamicDLP;
    friend class agiSurfRenderer;
    friend class asForm;
    Vector3 min_, max_, center_;
    f32 radius_;
    i32 vertex_count_, patch_count_, triangle_count_;
    i32 field_4c_, field_50_, field_54_;
    u32 light_mask_;
    DLPTemplate* template_;
    char name_[32];
    ConstString group_;
    Vector3 offset_;
    i32 field_90_;""")


def _dlp_template(source: str) -> str:
    return _replace(source, "    i32 NumGroups {};", """    friend class DLP;
    friend class RDLP;
    friend class DynamicDLP;
    friend class DLPGroup;
    friend struct MeshDLP;
    friend class mmBoundTemplate;
    friend class mmBangerData;
    friend class mmAnimDOF;
    i32 NumGroups {};""")


def _dlp_pipeline(source: str) -> str:
    return _replace(source, "    Rc<agiRenderer> renderer_;", """    friend class DLP;
    friend class asRenderWeb;
    friend class mmIcons;
    Rc<agiRenderer> renderer_;""")


def _rdlp_layout(source: str) -> str:
    source = _replace(source, "struct agiPatch;", """struct agiLitVtx;

struct agiPatch
{
    i16 texture, material;
    u16 first, count, s, t, options, flags;
};

struct agiFacet
{
    agiPatch patch;
    Vector4 plane;
};""")
    source = _replace(source, '#include "agi/dlp.h"', '#include "agi/dlp.h"\n#include "vector7/vector4.h"')
    source = _replace(source, "    u8 gap94[0x18];", """    friend class RDynamicDLP;
    friend class agiSurfRenderer;
    agiLitVtx* vertices_ {};
    agiFacet* facets_ {};
    i32 facet_count_ {};
    agiPatch* patches_ {};
    i32 shaded_ {};
    i32 dynamic_count_ {};""")
    return _replace(source, "    u8 gap24[0x4];", "    RDLP* model_;")


def _dynamic_layout(source: str) -> str:
    return _replace(source, "    u8 gap4[0x20];", """    u8* positions_ {};
    u8* normals_ {};
    u8* colors_ {};
    u8* uv_ {};
    Ptr<i32[]> offsets_;
    i32 count_ {};
    i32 flags_;
    i32 field_20_ {1};""")


def _card_layout(source: str) -> str:
    return _replace(source, "class agiCardState;", """class agiTexDef;

class agiCardState
{
public:
    i32 changed;
    agiTexDef* patch;
    f32 x0, y0, x1, y1;
    f32 u0, v0, u1, v1;
    f32 scale;
    u32 color;
    u8 flag30, flag31;
};""")


PORTS = {
    "agi/render.h": ("fa7a09c6e32c9efec8871808f5b25fcecce6b8368eeb17869e7f1e841aab5cd4", _card_layout),
    "agi/dyndlp.h": ("ecf9c442883f4d2b8eeeabe6bde743764d72566f37ec98f03841d7031f2852f0", _dynamic_layout),
    "agirend/rdlp.h": ("07c96d429bc03b69f73203efc894f79e70b58fd8751ce2a2b917638ebfa73542", _rdlp_layout),
    "agi/dlp.h": ("b6300e1084d4f00e856e94c543db762516e61b503fd5ba659f4bee6685945a5c", _dlp_layout),
    "agi/dlptmpl.h": ("d6b059929520c4f3a7f6c1b797da93b6bb0a3864b9d7bd97720100cffad37a7c", _dlp_template),
    "agi/pipeline.h": ("a8264b0ce7c2085c61fe6666b06fa71184e768e5de959c711476f08ef4368fb7", _dlp_pipeline),
    "agi/lmodel.h": ("3873010e92fc2ac0129266d5f89c697c004adaea98ac526ab1df9e350d8e65bf", _light_model_layout),
}


def generate(assembly: str) -> str:
    # The projection constants, class layouts and the control flow (including
    # the fall-through diagnostic in RemoveLight) belong to this revision.
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASM_SHA256:
        raise ValueError("Unexpected Open1560 view and lighting source")
    return _CPP


_CPP = r'''// Generated from the pinned Open1560 game.asm.
#include "agi/dlptmpl.h"
#include "agi/error.h"
#include "agi/getdlp.h"
#include "stream/fsystem.h"
#include "agi/mtllib.h"
#include "agi/physdef.h"
#include "agi/print.h"
#include "agi/texdef.h"
#include "agi/vertex.h"
#include "agi/rsys.h"
#include "agirend/projvtx.h"
#include "vector7/geomath.h"
#include "agi/pipeline.h"
#include "agi/viewport.h"
#include "agirend/bilight.h"
#include "agirend/bilmodel.h"
#include "agirend/lighter.h"
#include "agirend/rdlp.h"
#include "agirend/zbrender.h"
#include "stream/stream.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>

static_assert(sizeof(void*) == 4 && sizeof(u32) == 4);
static_assert(sizeof(f32) == 4 && std::numeric_limits<f32>::is_iec559);
static_assert(sizeof(f64) == 8 && std::numeric_limits<f64>::is_iec559);
static_assert(sizeof(Vector3) == 12 && offsetof(Vector3, z) == 8);
static_assert(sizeof(agiViewParameters) == 0x12c && offsetof(agiViewParameters, Camera) == 0x44 &&
              offsetof(agiViewParameters, LeftPlane) == 0x104 &&
              offsetof(agiViewParameters, Orthographic) == 0x128);
static_assert(sizeof(agiPhysParameters) == 0x58 && offsetof(agiPhysParameters, Friction) == 0x20 &&
              offsetof(agiPhysParameters, Velocity) == 0x44 && offsetof(agiPhysParameters, PtxColor) == 0x4c);

namespace {
// Preserve the number and order of Get calls and any bytes left unchanged
// by a partial read. Stream performs byte swapping on complete u32s.
template <typename T>
void readWords(Stream* file, T& value)
{
    static_assert(sizeof(T) % sizeof(u32) == 0);
    constexpr usize count = sizeof(T) / sizeof(u32);
    u32 words[count];
    std::memcpy(words, &value, sizeof(value));
    file->Get(words, count);
    std::memcpy(&value, words, sizeof(value));
}

template <typename T>
void writeWords(Stream* file, const T& value)
{
    static_assert(sizeof(T) % sizeof(u32) == 0);
    constexpr usize count = sizeof(T) / sizeof(u32);
    u32 words[count];
    std::memcpy(words, &value, sizeof(value));
    file->Put(words, count);
}
} // namespace

void agiPhysParameters::Load(Stream* file)
{
    file->Get(reinterpret_cast<u8*>(Name), sizeof(Name));
    readWords(file, Friction);
    readWords(file, Elasticity);
    readWords(file, Drag);
    readWords(file, BumpHeight);
    readWords(file, BumpWidth);
    readWords(file, BumpDepth);
    readWords(file, SinkDepth);
    file->Get(&Type, 1);
    file->Get(&Sound, 1);
    readWords(file, Velocity);
    readWords(file, PtxColor);
}

void agiPhysParameters::Save(Stream* file)
{
    file->Put(reinterpret_cast<const u8*>(Name), sizeof(Name));
    file->Put(Friction);
    file->Put(Elasticity);
    file->Put(Drag);
    file->Put(BumpHeight);
    file->Put(BumpWidth);
    file->Put(BumpDepth);
    file->Put(SinkDepth);
    file->Put(Type);
    file->Put(Sound);
    writeWords(file, Velocity);
    writeWords(file, PtxColor);
}

agiViewParameters::agiViewParameters()
{
    World.Identity();
    Camera.Identity();
    View.Identity();
    ModelView.Identity();
    X = Y = 0.0f;
    Width = Height = 1.0f;
    ++ViewSerial;
    Perspective(90.0f, 1.25f, 1.0f, 1000.0f);
}

void agiViewParameters::Perspective(f32 fov, f32 aspect, f32 nearPlane, f32 farPlane)
{
    Fov = fov;
    Aspect = aspect;
    Near = nearPlane;
    Far = farPlane;
    ProjYZ = ProjXZ = 0.0f;
    Orthographic = false;

    // dbl_621608 is the exact half-angle multiplier passed to FPTAN.
    ProjBottom = static_cast<f32>(std::tan(fov * 0x1.1df46aaaaaaabp-7) * nearPlane);
    ProjRight = aspect * ProjBottom;
    DepthScale = static_cast<f32>(1.0 / (double(farPlane) - nearPlane));
    ProjX = nearPlane / ProjRight;
    ProjY = nearPlane / ProjBottom;
    ProjZZ = static_cast<f32>(-(double(farPlane) + nearPlane) * DepthScale);
    ProjZW = static_cast<f32>(-2.0 * farPlane * nearPlane * DepthScale);
    ++MtxSerial;
}

i32 agiViewParameters::SphereVisible(Vector3& origin, f32 radius)
{
    const Vector3 center = origin ^ View;
    const double depth = -center.z;
    if (!(depth + radius >= Near) || depth - radius > Far)
        return 0;
    auto outside = [depth, radius](const Vector2& plane, f32 position) {
        return double(plane.x) * position + plane.y * depth > radius;
    };
    return !(outside(LeftPlane, center.x) || outside(RightPlane, center.x) ||
             outside(TopPlane, center.y) || outside(BottomPlane, center.y));
}

f32 Vector3::InvMag() const
{
    const double length2 = (double(y) * y + double(z) * z) + double(x) * x;
    if (MathSpeed != 0)
        return invsqrtf_fast(static_cast<f32>(length2));
    return static_cast<f32>(1.0 / std::sqrt(length2));
}

void agiViewParameters::SetBill(Vector3& origin)
{
    const Vector3 facing = ~(Camera.m3 - origin);
    const Vector3 up = ~(facing % Camera.m0);
    SetWorld({up % facing, up, facing, origin});
}

void agiViewParameters::SetBillY(Matrix34& matrix)
{
    const Vector3 direction = ~(Camera.m3 - matrix.m3);
    const Vector3 up = matrix.m1;
    const Vector3 facing = ~(direction - up * (direction ^ up));
    SetWorld({up % facing, up, facing, matrix.m3});
}

static_assert(sizeof(agiLightModelParameters) == 0x28 &&
              offsetof(agiLightModelParameters, Enabled) == 0x1c &&
              offsetof(agiLightModelParameters, Changed) == 0x24);
static_assert(sizeof(agiLightParameters) == 0x70 &&
              offsetof(agiLightParameters, Position) == 0x38 &&
              offsetof(agiLightParameters, field_6C) == 0x6c);

agiLightModelParameters::agiLightModelParameters()
    : Ambient(0.2f, 0.2f, 0.2f, 1.0f), LocalViewer(false),
      dword18(0), Enabled(true), Monochromatic(false), Changed(false)
{
    // The original constructor leaves dword14 untouched.
}

void agiLightModelParameters::operator=(const agiLightModelParameters& other)
{
    if (this != &other)
        std::memcpy(static_cast<void*>(this), &other, sizeof(*this));
    Changed = true;
}

agiLightModel::agiLightModel(agiPipeline* pipe) : agiRefreshable(pipe) {}
agiLightModel::~agiLightModel() = default;

i32 agiLightModel::Init(const agiLightModelParameters& params)
{
    EndGfx();
    Params = params;
    return SafeBeginGfx();
}

aconst char* agiLightModel::GetName()
{
    static char buffer[64];
    arts_sprintf(buffer, "LightModel '%x'", static_cast<u32>(reinterpret_cast<std::uintptr_t>(this)));
    return buffer;
}

agiBILightModel::agiBILightModel(agiPipeline* pipe) : agiLightModel(pipe) {}

agiBILightModel::~agiBILightModel()
{
    if (agiLighter::LMODEL == this)
        agiLighter::LMODEL = nullptr;
    EndGfx();
}

i32 agiBILightModel::BeginGfx()
{
    if (Pipe()->HaveGfxStarted())
    {
        if (state_)
            return -3;
        state_ = 1;
    }
    return 0;
}

void agiBILightModel::EndGfx()
{
    state_ = 0;
}

i32 agiBILightModel::Activate()
{
    agiLighter::LMODEL = Params.Enabled ? this : nullptr;
    return 0;
}

agiBILight::agiBILight(agiPipeline* pipe) : agiLight(pipe) {}

agiBILight::~agiBILight()
{
    EndGfx();
}

i32 agiBILight::BeginGfx()
{
    if (state_)
        return -3;
    state_ = 1;
    return 0;
}

void agiBILight::EndGfx()
{
    state_ = 0;
}

i32 agiBILight::Update()
{
    agiLighter::DeclareLight(this);
    return 0;
}

void agiBILight::Remove()
{
    agiLighter::RemoveLight(this);
}

agiLighter::agiLighter() = default;
agiMonoLighter::agiMonoLighter() = default;
agiRGBLighter::agiRGBLighter() = default;

void agiLighter::BeginScene()
{
    SceneCurrent = Current;
    Current = 0;
}

void agiLighter::RemoveLight(agiLight* light)
{
    for (i32 i = 0; i < Current; ++i)
    {
        if (LIGHTS[i] != light)
            continue;
        while (++i < Current)
            LIGHTS[i - 1] = LIGHTS[i];
        --Current;
        break;
    }
    // Both paths reach loc_5517E8, including successful removal.
    Errorf("RemoveLight: Light %x not found.", static_cast<u32>(reinterpret_cast<std::uintptr_t>(light)));
}

void agiLighter::TransformAll(Matrix34* world, Vector3* eye, u32 mask)
{
    const Matrix34 inverse = world->FastInverse();
    Eye.Dot(*eye, inverse);
    SceneActive = 0;
    for (i32 i = 0; i < SceneCurrent; ++i)
    {
        agiLight* light = LIGHTS[i];
        const auto& p = light->Params;
        if (!(p.field_6C & mask) || !(p.Flags & 1))
            continue;
        // Only the pointer table is compacted in TransformAll. The original
        // writes each transform into the slot indexed by the source light.
        ACTIVELIGHTS[SceneActive++] = light;
        Pos[i].Dot({p.Position.x, p.Position.y, p.Position.z}, inverse);
        Dir[i].Dot3x3(p.Direction, inverse);
        Positional[i] = p.Flags & 6;
        if (!Positional[i])
            Pos[i] *= Pos[i].InvMag();
        Attenuate[i] = Positional[i] && (p.ConstantAtten != 1.0f ||
                                        p.LinearAtten != 0.0f || p.QuadraticAtten != 0.0f);
        CosSpread[i] = static_cast<f32>(std::cos(double(p.SpotAngle) * 0x1.1df46ap-6));
    }
    if (LMODEL)
    {
        const auto& ambient = LMODEL->Params.Ambient;
        SceneAmbient = {ambient.x, ambient.y, ambient.z};
        LocalViewer = LMODEL->Params.LocalViewer;
    }
    else
    {
        SceneAmbient = {0.2f, 0.2f, 0.2f};
        LocalViewer = 0;
    }
}

namespace {
u32 lightChannel(f32 value)
{
    if (!(value > 0.0f))
        return 0;
    if (value >= 1.0f)
        return 255;
    // Round to nearest by adding flt_621408 and keeping the low byte.
    const f32 packed = static_cast<f32>(value * 255.0 + 0x1.8p23);
    u32 bits;
    std::memcpy(&bits, &packed, sizeof(bits));
    return bits & 255u;
}

f32 shadowAt(const Vector3& point)
{
    // agiShadowMap is opaque in the supplied headers. Only the prefix
    // [0 .. 0x1c) is accessed by the two LightVertex implementations.
    struct ShadowPrefix
    {
        const f32* samples;
        u32 shift, mask;
        f32 x, scaleX, z, scaleZ;
    } map;
    static_assert(sizeof(ShadowPrefix) == 0x1c && offsetof(ShadowPrefix, z) == 0x14);
    std::memcpy(&map, agiLighter::ShadowMap, sizeof(map));
    auto index = [](double value) {
        const double converted = value + 0x1.8p52; // agiShadowMap::Converter
        u64 bits;
        std::memcpy(&bits, &converted, sizeof(bits));
        return static_cast<u32>(bits);
    };
    const u32 x = index((double(point.x) - map.x) * map.scaleX);
    const u32 z = index((double(point.z) - map.z) * map.scaleZ);
    return map.samples[((z << (map.shift & 31u)) + x) & map.mask];
}

template <bool mono>
u32 illuminate(u32 color, agiLitVtx* vertex, Vector3* normal)
{
    using L = agiLighter;
    const f32 scale = 1.0f / 255.0f;
    const Vector3 base {((color >> 16) & 255u) * scale, ((color >> 8) & 255u) * scale, (color & 255u) * scale};
    auto tint = [&](const Vector3& light, f32 strength) {
        if constexpr (mono)
            return Vector3 {0.0f, 0.0f, light.z * strength * base.z};
        return Vector3 {light.x * strength * base.x, light.y * strength * base.y, light.z * strength * base.z};
    };
    Vector3 sum = tint(L::SceneAmbient, 0.5f);
    for (i32 i = 0; i < L::SceneActive; ++i)
    {
        const auto& p = L::ACTIVELIGHTS[i]->Params;
        const Vector3 point {vertex->x, vertex->y, vertex->z};
        f32 factor = L::ShadowMap ? shadowAt(point) : 1.0f;
        Vector3 light = L::Pos[i];
        if (L::Positional[i])
        {
            light -= point;
            const f32 inverse = invsqrtf_fast(light ^ light);
            light *= inverse;
            if (L::Attenuate[i])
            {
                const double d = 1.0 / inverse;
                factor = static_cast<f32>(1.0 / ((p.QuadraticAtten * d + p.LinearAtten) * d + p.ConstantAtten));
            }
        }
        if ((p.Flags & 6) == 6 && p.SpotAngle != 180.0f)
        {
            f32 spot = -(L::Dir[i] ^ light);
            if (!(spot > 0.0f && spot >= L::CosSpread[i]))
                continue;
            if (p.SpotExp != 1.0f)
                spot = std::pow(spot, p.SpotExp);
            factor *= spot;
        }
        Vector3 contribution = tint(p.Ambient, 0.5f);
        const f32 incidence = light ^ *normal;
        if (incidence > 0.0f)
        {
            contribution += tint(p.Diffuse, incidence);
            if (p.SpecularExp != 0.0f)
            {
                const Vector3 view = L::LocalViewer ? ~(L::Eye - point) : Vector3 {0.0f, 0.0f, 1.0f};
                f32 specular = ~(light + view) ^ *normal;
                if (specular > 0.0f)
                {
                    if (p.SpecularExp != 1.0f)
                        specular = std::pow(specular, p.SpecularExp);
                    contribution += p.Specular * specular;
                }
            }
        }
        sum += contribution * factor;
    }
    const u32 alpha = color & 0xff000000u;
    if constexpr (mono)
        return alpha | (lightChannel(sum.z) * 0x010101u);
    return alpha | (lightChannel(sum.x) << 16) | (lightChannel(sum.y) << 8) | lightChannel(sum.z);
}
} // namespace

u32 agiMonoLighter::LightVertex(u32 color, agiLitVtx* vertex, Vector3* normal)
{
    return illuminate<true>(color, vertex, normal);
}

u32 agiRGBLighter::LightVertex(u32 color, agiLitVtx* vertex, Vector3* normal)
{
    return illuminate<false>(color, vertex, normal);
}

static_assert(sizeof(agiCardState) == 0x34 && offsetof(agiCardState, scale) == 0x28 &&
              offsetof(agiCardState, flag30) == 0x30);

agiCardState agiCurCardState {};
i32 agiSurfRenderer::SurfaceCount {};
i32 agiSurfRenderer::VertexCount {};
i32 ZTrick {};
i32 NoClip {};
i32 EarlyBackface = 1;

agiRenderer::agiRenderer() : light_mask_(-1), ref_count_(1)
{
    if (agiCurCardState.scale != 1.0f && !std::isnan(agiCurCardState.scale))
    {
        agiCurCardState.changed = 1;
        agiCurCardState.scale = 1.0f;
    }
    if (agiCurCardState.color != 0xffffffffu)
    {
        agiCurCardState.changed = 1;
        agiCurCardState.color = 0xffffffffu;
    }
}

agiSurfRenderer::agiSurfRenderer(agiRasterizer* rasterizer) : rasterizer_(rasterizer), lighter_(nullptr)
{
    if (agiCurCardState.flag30 != 1)
    {
        agiCurCardState.changed = 1;
        agiCurCardState.flag30 = 1;
    }
    if (agiCurCardState.flag31 != 1)
    {
        agiCurCardState.changed = 1;
        agiCurCardState.flag31 = 1;
    }
}

agiZBufRenderer::agiZBufRenderer(agiRasterizer* rasterizer) : agiSurfRenderer(rasterizer) {}

void agiSurfRenderer::DrawLabel(agiVtx& vertex, char* text)
{
    agiLitVtx lit;
    static_assert(sizeof(lit) == sizeof(vertex));
    std::memcpy(&lit, &vertex, sizeof(lit));
    if (!agiProjVtx::Project(VertexCount, &lit))
    {
        agiProjVtx::ToScreen(VertexCount);
        const auto& out = agiProjVtx::Vtx[VertexCount].Screen;
        agiPrint(static_cast<i32>(out.x), static_cast<i32>(out.y), static_cast<i32>(vertex.Screen.color), text);
    }
}

static_assert(sizeof(agiMtlParameters) == 0x68 && offsetof(agiMtlParameters, Touched) == 0x64);
agiMtlParameters::agiMtlParameters() = default;

void agiMtlParameters::operator=(const agiMtlParameters& other)
{
    if (this != &other)
        std::memcpy(static_cast<void*>(this), &other, sizeof(*this));
    Touched = 1;
}

void agiMtlParameters::Load(Stream* file)
{
    file->Get(reinterpret_cast<u8*>(Name), sizeof(Name));
    readWords(file, Ambient);
    readWords(file, Diffuse);
    readWords(file, Specular);
    readWords(file, Emmisive);
    readWords(file, Power);
    u16 reserved;
    file->Get(&reserved, 1);
    Touched = 1;
}

void agiMtlParameters::Save(Stream* file)
{
    file->Put(reinterpret_cast<const u8*>(Name), sizeof(Name));
    writeWords(file, Ambient);
    writeWords(file, Diffuse);
    writeWords(file, Specular);
    writeWords(file, Emmisive);
    file->Put(Power);
    file->Put(u16(0));
}

agiMtlDef::agiMtlDef(agiPipeline* pipe) : agiRefreshable(pipe) {}

agiMtlDef::~agiMtlDef()
{
    if (i32 index = agiMtlLib.Lookup(Mtl.Name))
        *agiMtlLib.GetDef(index) = nullptr;
}

i32 agiMtlDef::Init(const agiMtlParameters& params)
{
    EndGfx();
    Mtl = params;
    return SafeBeginGfx();
}

aconst char* agiMtlDef::GetName()
{
    static char buffer[64];
    arts_sprintf(buffer, "Material '%s'", Mtl.Name);
    return buffer;
}

RcOwner<agiMtlDef> agiPipeline::GetMaterial(i32 index)
{
    if (!index)
        return nullptr;
    agiMtlDef** entry = agiMtlLib.GetDef(index);
    if (!entry)
    {
        Warningf("GetMaterial(%d) failed", index);
        return nullptr;
    }
    if (*entry)
        return AddRc(*entry);
    Rc<agiMtlDef> result = CreateMtlDef();
    *entry = result.get();
    if (result && result->Init(agiMtlLib[index]))
    {
        result = nullptr;
        *entry = nullptr;
    }
    return result;
}

HashTable DLPTemplateHash {64, "DLPTemplateHash"};
HashTable DLPHash {64, "DLPHash"};

static_assert(sizeof(DLPTemplate) == 0x3c && sizeof(DLPGroup) == 0x30 &&
              sizeof(DLPPatch) == 0x18 && sizeof(DLPVertex) == 0x28);

void DLPTemplate::Init(i32 groups, i32 patches, i32 vertices)
{
    NumGroups = groups;
    Groups = arnewa DLPGroup[groups] {};
    NumPatches = patches;
    Patches = arnewa DLPPatch[patches] {};
    NumVertices = vertices;
    Vertices = arnewa Vector3[vertices] {};
}

i32 DLPTemplate::Release()
{
    const u32 refs = --RefCount;
    if (!refs)
        delete this;
    return static_cast<i32>(refs);
}

DLPGroup* DLPTemplate::GroupExists(aconst char* name)
{
    if (name)
    {
        i32 low = 0;
        i32 high = NumGroups - 1;
        while (low <= high)
        {
            const i32 middle = low + (high - low) / 2;
            const i32 order = std::strncmp(name, Groups[middle].Name, 31);
            if (!order)
                return &Groups[middle];
            if (order > 0)
                low = middle + 1;
            else
                high = middle - 1;
        }
    }
    return nullptr;
}

i32 DLPTemplate::Restrict(aconst char* name)
{
    // The original uses null for the initial selection and -1 for all.
    auto* const all = reinterpret_cast<DLPGroup*>(~std::uintptr_t(0));
    if (!name)
    {
        if (RestrictGroup != all)
        {
            for (i32 i = 0; i < NumPatches; ++i)
                Patches[i].Flags |= DLPPatch::Flags_Enabled;
            RestrictGroup = all;
        }
        return NumPatches;
    }
    DLPGroup* group = GroupExists(name);
    if (!group)
        return 0;
    if (RestrictGroup == group)
        return group->NumPatches;
    if (RestrictGroup == all)
    {
        for (i32 i = 0; i < NumPatches; ++i)
            Patches[i].Flags &= ~DLPPatch::Flags_Enabled;
    }
    else if (RestrictGroup)
    {
        for (i32 i = 0; i < RestrictGroup->NumPatches; ++i)
            Patches[RestrictGroup->PatchIndices[i]].Flags &= ~DLPPatch::Flags_Enabled;
    }
    for (i32 i = 0; i < group->NumPatches; ++i)
        Patches[group->PatchIndices[i]].Flags |= DLPPatch::Flags_Enabled;
    RestrictGroup = group;
    return group->NumPatches;
}

static_assert(sizeof(agiRefreshable) == 0x18 && sizeof(DLP) == 0x94 && sizeof(RDLP) == 0xac);

DLP::DLP(agiPipeline* pipe)
    : agiRefreshable(pipe), vertex_count_(0), triangle_count_(0),
      field_4c_(0), field_50_(0), field_54_(1), light_mask_(~0u),
      template_(nullptr), group_(nullptr), offset_(0.0f, 0.0f, 0.0f), field_90_(0)
{}

DLP::~DLP()
{
    if (template_)
    {
        FixTemplateRefs(1);
        char key[128];
        arts_strcpy(key, template_->Name.get());
        if (group_)
        {
            arts_strcat(key, "_");
            arts_strcat(key, group_.get());
            group_.reset();
        }
        DLPHash.Delete(key);
        template_->Release();
    }
}

i32 DLP::Init(DLPTemplate* model, char* group, Vector3* offset)
{
    EndGfx();
    if (model)
    {
        model->AddRef();
        arts_strcpy(name_, model->Name.get());
    }
    if (template_)
    {
        FixTemplateRefs(1);
        template_->Release();
        template_ = nullptr;
    }
    group_ = group;
    offset_ = offset ? *offset : Vector3 {0.0f, 0.0f, 0.0f};
    template_ = model;
    if (model)
        FixTemplateRefs(0);
    return SafeBeginGfx();
}

void DLP::FixTemplateRefs(i32 release)
{
    if (!template_)
        return;
    template_->Restrict(group_.get());
    for (i32 i = 0; i < template_->NumPatches; ++i)
    {
        const DLPPatch& patch = template_->Patches[i];
        if (!(patch.Flags & DLPPatch::Flags_Enabled))
            continue;
        // GetTexture and GetMaterial return owning references. On teardown
        // release the retained reference as well as the temporary lookup.
        auto* texture = pipe_->GetTexture(static_cast<i16>(template_->TexIds[patch.TexIdx]), 0).release();
        auto* material = pipe_->GetMaterial(static_cast<i16>(template_->MtlIds[patch.MtlIdx])).release();
        if (release)
        {
            if (texture)
            {
                texture->Release();
                texture->Release();
            }
            if (material)
            {
                material->Release();
                material->Release();
            }
        }
    }
}

void DLP::FixROpts(i32 clear, i32 set)
{
    for (i32 i = 0; i < template_->NumPatches; ++i)
    {
        auto& flags = template_->Patches[i].ROpts;
        flags = static_cast<u16>((flags & ~clear) | set);
    }
}

void DLP::Cull(i32 clipped)
{
    ++STATS.DlpDrawn;
    if (clipped)
        ++STATS.DlpClipped;
    STATS.DlpVerts += vertex_count_;
    STATS.DlpTris += triangle_count_;
    agiPipeline::CurrentPipe->renderer_->Draw(this, clipped);
}

aconst char* DLP::GetName()
{
    static char buffer[64];
    arts_sprintf(buffer, "DLP %s.%s", template_ ? template_->Name.get() : name_, group_ ? group_.get() : "ALL");
    return buffer;
}

i32 DLP::BeginGfx()
{
    if (!template_ || !template_->Restrict(group_.get()))
        return -2;
    Ptr<Vector3[]> vertices;
    for (i32 pass = 1; pass <= 2; ++pass)
    {
        vertex_count_ = triangle_count_ = patch_count_ = 0;
        for (i32 i = 0; i < template_->NumPatches; ++i)
        {
            const DLPPatch& patch = template_->Patches[i];
            if (!(patch.Flags & DLPPatch::Flags_Enabled))
                continue;
            const bool grid = patch.SRes > 1 && patch.TRes > 1;
            if (!grid && !(patch.SRes > 2 && patch.TRes == 1 && (patch.Flags & DLPPatch::Flags_Flag8)))
                continue;
            if (pass == 2)
            {
                for (i32 j = 0; j < patch.NumVertices; ++j)
                    vertices[vertex_count_ + j] = template_->Vertices[patch.Vertices[j].Id] - offset_;
            }
            vertex_count_ += patch.NumVertices;
            triangle_count_ += grid ? 2 * (patch.SRes - 1) * (patch.TRes - 1) : patch.SRes - 2;
            ++patch_count_;
        }
        if (pass == 1)
            vertices = arnewa Vector3[vertex_count_];
    }
    GetBoundInfo(vertex_count_, vertices.get(), &min_, &max_, &center_, &radius_);
    agiDisplayf("%d verts, %d tri's and %d patches in DLP %s", vertex_count_, triangle_count_, patch_count_, name_);
    return 0;
}



// vector7/geomath.h. GetBoundInfo chooses a pair of extrema, then grows
// the sphere for every point outside the current radius, in vertex order.
void GetBoundInfo(i32 count, Vector3* vertices, Vector3* outMin, Vector3* outMax,
                  Vector3* outCenter, f32* outRadius)
{
    Vector3 minimum {}, maximum {}, center {};
    double radius = 0.0;
    if (count > 0)
    {
        Vector3 xMin {1e8f, 0, 0}, yMin {0, 1e8f, 0}, zMin {0, 0, 1e8f};
        Vector3 xMax {-1e8f, 0, 0}, yMax {0, -1e8f, 0}, zMax {0, 0, -1e8f};
        for (i32 i = 0; i < count; ++i)
        {
            const Vector3& p = vertices[i];
            if (p.x < xMin.x || (p.x == xMin.x && p.y <= xMin.y && p.z <= xMin.z)) xMin = p;
            if (p.x > xMax.x || (p.x == xMax.x && p.y >= xMax.y && p.z >= xMax.z)) xMax = p;
            if (p.y < yMin.y || (p.y == yMin.y && p.x <= yMin.x && p.z <= yMin.z)) yMin = p;
            if (p.y > yMax.y || (p.y == yMax.y && p.x >= yMax.x && p.z >= yMax.z)) yMax = p;
            if (p.z < zMin.z || (p.z == zMin.z && p.x <= zMin.x && p.y <= zMin.y)) zMin = p;
            if (p.z > zMax.z || (p.z == zMax.z && p.x >= zMax.x && p.y >= zMax.y)) zMax = p;
        }
        minimum = {xMin.x, yMin.y, zMin.z};
        maximum = {xMax.x, yMax.y, zMax.z};
        auto length2 = [](const Vector3& p) {
            return double(p.x) * p.x + double(p.y) * p.y + double(p.z) * p.z;
        };
        const double xSpan = length2(xMin - xMax);
        const f32 ySpan = static_cast<f32>(length2(yMin - yMax));
        const f32 zSpan = static_cast<f32>(length2(zMin - zMax));
        const bool useX = xSpan > ySpan && xSpan > zSpan;
        const bool useY = ySpan > xSpan && ySpan > zSpan;
        // The assembly falls through to the Z pair on ties.
        const Vector3& low = useX ? xMin : useY ? yMin : zMin;
        const Vector3& high = useX ? xMax : useY ? yMax : zMax;
        center = (low + high) * 0.5f;
        f32 radius2 = static_cast<f32>(length2(center - high));
        radius = std::sqrt(double(radius2));
        for (i32 i = 0; i < count; ++i)
        {
            const Vector3& p = vertices[i];
            const Vector3 delta = center - p;
            const double distance2 = length2(delta);
            if (distance2 > radius2)
            {
                const double distance = std::sqrt(distance2);
                radius = (distance + radius) * 0.5;
                const double ratio = radius / distance;
                center = {static_cast<f32>(p.x + delta.x * ratio),
                          static_cast<f32>(p.y + delta.y * ratio),
                          static_cast<f32>(p.z + delta.z * ratio)};
                radius2 = static_cast<f32>(radius * radius);
            }
        }
    }
    if (outMin) *outMin = minimum;
    if (outMax) *outMax = maximum;
    if (outCenter) *outCenter = center;
    if (outRadius) *outRadius = static_cast<f32>(radius);
}

HashTable DLPTemplateBadHash {64, "DLPTemplateBadHash"};
i32 FlagGetDLPTemplateCalls {};

DLPTemplate* GetDLPTemplate(char* name)
{
    if (auto* existing = static_cast<DLPTemplate*>(DLPTemplateHash.Access(name)))
    {
        existing->AddRef();
        return existing;
    }
    if (DLPTemplateBadHash.Access(name))
        return nullptr;
    char binaryPath[128];
    if (DevelopmentMode)
    {
        char sourcePath[128];
        auto binary = OpenFile(name, "dlp", ".dlp", 0, binaryPath, sizeof(binaryPath), "DLP File");
        auto source = OpenFile(name, "geo", ".geo", 0, sourcePath, sizeof(sourcePath), "GEO Shape");
        const bool convert = source && (!binary || OutOfDate(binaryPath, sourcePath));
        if (source && binary && !convert)
            agiDisplayf("%s is newer than everything, no rebuild necessary.", binaryPath);
        if (convert && !binary)
            arts_sprintf(binaryPath, "dlp\\%s.dlp", name);
        source.reset();
        binary.reset();
        if (convert)
        {
            if (agiVerbose)
                Warningf("GEO to DLP conversion required.");
            Quitf("%s is missing or older than %s. Run geo2dlp on the host to regenerate it.", binaryPath, sourcePath);
        }
    }
    auto file = OpenFile(name, "dlp", ".dlp", 0, binaryPath, sizeof(binaryPath), "DLP File");
    if (!file)
    {
        DLPTemplateBadHash.Insert(name, reinterpret_cast<void*>(std::uintptr_t(1)));
        return nullptr;
    }
    auto* model = new DLPTemplate(name);
    model->Load(file.get());
    return model;
}

i32 DLP::Init(char* name, char* group, Vector3* offset)
{
    DLPTemplate* model = GetDLPTemplate(name);
    if (!model)
        return -2;
    arts_strcpy(name_, name);
    const i32 result = Init(model, group, offset);
    model->Release();
    return result;
}

RcOwner<DLP> agiPipeline::GetDLP(aconst char* name, aconst char* group, Vector3* offset, i32 unique, i32 flags)
{
    char key[128];
    if (!unique)
    {
        arts_strcpy(key, name);
        if (group)
        {
            arts_strcat(key, "_");
            arts_strcat(key, group);
        }
        if (auto* cached = static_cast<DLP*>(DLPHash.Access(key)))
        {
            if (cached->light_mask_ != light_mask_)
                Errorf("Shared DLP %s.%s has lightmask %x, current is %x", name, group, cached->light_mask_, light_mask_);
            if (offset && cached->offset_ != *offset)
                Errorf("Shared DLP %s.%s already init'ed with different offset", name, group);
            return AddRc(cached);
        }
    }
    Rc<DLP> model = CreateDLP();
    if (!model)
        return nullptr;
    model->field_54_ = flags;
    if (model->Init(const_cast<char*>(name), const_cast<char*>(group), offset))
    {
        if (!unique)
            Warningf("Group Name %s not found in geo file %s", group, name);
        return nullptr;
    }
    if (!unique)
        DLPHash.Insert(key, model.get());
    model->light_mask_ = light_mask_;
    return model;
}

static_assert(sizeof(agiPatch) == 16 && offsetof(agiPatch, first) == 4 && offsetof(agiPatch, flags) == 14);
static_assert(sizeof(agiFacet) == 32 && offsetof(agiFacet, plane) == 16);
static_assert(sizeof(agiLitVtx) == 32 && offsetof(agiLitVtx, normal) == 12 && offsetof(agiLitVtx, tu) == 24);
static_assert(sizeof(DynamicDLP) == 0x24 && sizeof(RDynamicDLP) == 0x28);

f32 QuadCoplanarTolerance = 0.001f;

f32 Vector3::Area(const Vector3& a, const Vector3& b) const
{
    return ((b - *this) % (a - *this)).Mag() * 0.5f;
}

i32 IsQuadCoplanar(Vector3& a, Vector3& b, Vector3& c, Vector3& d)
{
    const Vector3 normal = ~((a - b) % (c - b));
    const f32 area = b.Area(a, c) + d.Area(a, c);
    return QuadCoplanarTolerance > std::fabs((normal ^ (d - b)) / std::sqrt(double(area)));
}

namespace {
bool renderable(const DLPPatch& patch)
{
    return (patch.Flags & DLPPatch::Flags_Enabled) &&
           ((patch.SRes > 1 && patch.TRes > 1) ||
            (patch.SRes > 2 && patch.TRes == 1 && (patch.Flags & DLPPatch::Flags_Flag8)));
}

u32 patchColor(const Vector4& color, const Vector4& tint)
{
    const auto channel = [](f32 a, f32 b) {
        const double scaled = double(a) * b * 255.0;
        if (!(scaled >= -0x1p63 && scaled < 0x1p63))
            return 0u;
        return static_cast<u32>(static_cast<i64>(scaled));
    };
    return (channel(color.w, tint.w) << 24) | (channel(color.x, tint.x) << 16) |
           (channel(color.y, tint.y) << 8) | channel(color.z, tint.z);
}
} // namespace

RDLP::RDLP(agiPipeline* pipe) : DLP(pipe) {}

RDLP::~RDLP()
{
    EndGfx();
}

void RDLP::EndGfx()
{
    if (vertices_)
    {
        for (i32 i = 0; i < vertex_count_; ++i)
            delete vertices_[i].normal;
        delete[] vertices_;
        vertices_ = nullptr;
    }
    delete[] patches_;
    patches_ = nullptr;
    delete[] facets_;
    facets_ = nullptr;
    DLP::EndGfx();
}

void RDLP::FixROpts(i32 clear, i32 set)
{
    DLP::FixROpts(clear, set);
    for (i32 i = 0; i < facet_count_; ++i)
    {
        auto& f = facets_[i].patch;
        f.options = static_cast<u16>((f.options & ~clear) | set | DLPPatch::ROpts_Cull);
        f.flags = static_cast<u16>((f.flags & ~clear) | set);
    }
    if (clear & DLPPatch::ROpts_Shade)
    {
        for (i32 i = 0; i < vertex_count_; ++i)
        {
            delete vertices_[i].normal;
            vertices_[i].normal = nullptr;
        }
    }
}

i32 RDLP::InitFacet(agiPatch* patch, i32 a, i32 b, i32 c, i32 d)
{
    const auto point = [&](i32 i) {
        const auto& v = vertices_[patch->first + i];
        return Vector3 {v.x, v.y, v.z};
    };
    Vector3 p = point(a), q = point(b), r = point(c);
    if (d)
    {
        Vector3 s = point(d);
        if (p == q || p == r || p == s)
            return InitFacet(patch, b, c, d, 0);
        if (q == r || q == s)
            return InitFacet(patch, a, c, d, 0);
        if (r == s)
            return InitFacet(patch, a, b, c, 0);
        if (!IsQuadCoplanar(p, q, r, s))
        {
            const i32 first = InitFacet(patch, a, c, d, 0);
            return first + InitFacet(patch, a, b, c, 0);
        }
    }
    else if (p == q || p == r || q == r)
        return 0;
    if (facets_)
    {
        auto& f = facets_[facet_count_].patch;
        f.texture = patch->texture;
        f.material = patch->material;
        f.options = patch->options | DLPPatch::ROpts_Cull;
        f.flags = patch->options;
        f.first = static_cast<u16>(patch->first + a);
        f.count = static_cast<u16>(patch->first + b);
        f.s = static_cast<u16>(patch->first + c);
        f.t = d ? static_cast<u16>(patch->first + d) : 0;
        facets_[facet_count_].plane.CalculatePlane(p, q, r);
        triangle_count_ += d ? 2 : 1;
    }
    ++facet_count_;
    return 1;
}

i32 RDLP::BeginGfx()
{
    if (i32 error = DLP::BeginGfx())
        return error;
    vertices_ = new agiLitVtx[vertex_count_];
    patches_ = new agiPatch[patch_count_];
    shaded_ = 0;
    i32 vertex = 0, patch = 0;
    for (i32 i = 0; i < template_->NumPatches; ++i)
    {
        auto& src = template_->Patches[i];
        if (!renderable(src))
            continue;
        if (src.ROpts & DLPPatch::ROpts_Shade)
            shaded_ = 1;
        auto& dst = patches_[patch++];
        dst.first = static_cast<u16>(vertex);
        dst.count = src.NumVertices;
        dst.s = src.SRes;
        dst.t = src.TRes;
        dst.options = src.ROpts;
        dst.flags = src.Flags;
        dst.texture = static_cast<i16>(template_->TexIds[src.TexIdx]);
        dst.material = static_cast<i16>(template_->MtlIds[src.MtlIdx]);
        for (i32 j = 0; j < src.NumVertices; ++j)
        {
            const auto& input = src.Vertices[j];
            auto& v = vertices_[vertex++];
            const Vector3 point = template_->Vertices[input.Id] - offset_;
            v.x = point.x;
            v.y = point.y;
            v.z = point.z;
            const Vector4 white {1, 1, 1, 1};
            const auto& color = (src.ROpts & DLPPatch::ROpts_CPV) ? input.Color :
                                dst.material ? agiMtlLib[dst.material].Diffuse : white;
            v.normal = (src.ROpts & DLPPatch::ROpts_Shade) ? new Vector3(input.Normal) : nullptr;
            v.color = patchColor(color, white);
            v.specular = v.color;
            if (src.TexIdx)
            {
                if (!agiPipeline::CurrentPipe->GetTexture(static_cast<i16>(template_->TexIds[src.TexIdx]), 0))
                    src.TexIdx = 0;
            }
            else if (src.MtlIdx)
                v.specular = patchColor(color, agiMtlLib[dst.material].Diffuse);
            v.tu = input.UV.x;
            v.tv = input.UV.y;
        }
    }
    if (vertex != vertex_count_ || patch != patch_count_)
        Quitf("Bug in RDLP::BeginGfx: %d!=%d,%d!=%d", vertex, vertex_count_, patch, patch_count_);
    triangle_count_ = 0;
    if (dynamic_count_)
        return 0;
    for (i32 pass = 1; pass <= 2; ++pass)
    {
        facet_count_ = 0;
        for (i32 i = 0; i < patch_count_; ++i)
        {
            auto& p = patches_[i];
            if (p.s >= 2 && p.t >= 2)
            {
                for (i32 row = 0; row < p.t - 1; ++row)
                {
                    for (i32 col = 0; col < p.s - 1; ++col)
                    {
                        const i32 n = row * p.s + col;
                        InitFacet(&p, n, n + p.s, n + p.s + 1, n + 1);
                    }
                }
            }
            else if (p.flags & DLPPatch::Flags_Flag8)
            {
                for (i32 j = 2; j < p.s; ++j)
                    InitFacet(&p, 0, j, j - 1, 0);
            }
        }
        if (pass == 1 && facet_count_)
            facets_ = new agiFacet[facet_count_];
    }
    agiDisplayf("%d facets in RDLP %s", facet_count_, name_);
    return 0;
}

DynamicDLP* RDLP::GetDynamic(i32 flags)
{
    if (facet_count_)
    {
        facet_count_ = 0;
        delete[] facets_;
        facets_ = nullptr;
    }
    ++dynamic_count_;
    return new RDynamicDLP(flags, this);
}

DLPGroup::DLPGroup(DLPTemplate* model, DLPGroup* group)
{
    Init(model->NumVertices, model->NumPatches);
    if (!group)
    {
        for (i32 i = 0; i < NumVertices; ++i)
            VertexIndices[i] = static_cast<u16>(i);
        for (i32 i = 0; i < NumPatches; ++i)
            PatchIndices[i] = static_cast<u16>(i);
        return;
    }
    Ptr<u8[]> visited = arnewa u8[NumVertices] {};
    i32 used = 0;
    const auto include = [&](u32 id) {
        if (id >= static_cast<u32>(NumVertices))
            Abortf(__assertFailed, "C:\\mm\\src\\agi\\dlptmpl.c", 214, "this_vert < NumVertices");
        if (!visited[id])
        {
            visited[id] = 1;
            VertexIndices[used++] = static_cast<u16>(id);
        }
    };
    for (i32 i = 0; i < group->NumVertices; ++i)
        include(group->VertexIndices[i]);
    for (i32 i = 0; i < group->NumPatches; ++i)
    {
        PatchIndices[i] = group->PatchIndices[i];
        const auto& patch = model->Patches[PatchIndices[i]];
        for (i32 j = 0; j < patch.NumVertices; ++j)
            include(patch.Vertices[j].Id);
    }
    if (used > NumVertices)
        Quitf("Oh, dear!  DLPGroup hosed.");
    NumVertices = used;
    NumPatches = group->NumPatches;
}

DynamicDLP::DynamicDLP(i32 flags) : flags_(flags) {}
DynamicDLP::~DynamicDLP() = default;

i32 DynamicDLP::InitOffsets(DLP* dlp, char* name)
{
    offsets_.reset();
    if (!dlp || !dlp->template_)
        return -2;
    auto* model = dlp->template_;
    model->Restrict(dlp->group_.get());
    auto* group = model->GroupExists(name);
    if (name && !group)
        return -2;
    DLPGroup selected(model, group);
    Ptr<u8[]> patches = arnewa u8[model->NumPatches] {};
    Ptr<u8[]> vertices = arnewa u8[model->NumVertices] {};
    for (i32 i = 0; i < selected.NumPatches; ++i)
        patches[selected.PatchIndices[i]] = 1;
    for (i32 i = 0; i < selected.NumVertices; ++i)
        vertices[selected.VertexIndices[i]] = 1;
    for (i32 pass = 1; pass <= 2; ++pass)
    {
        i32 count = 0, offset = 0;
        auto append = [&](i32 value) {
            if (pass == 2)
                offsets_[count] = value;
            ++count;
        };
        for (i32 i = 0; i < model->NumPatches; ++i)
        {
            const auto& patch = model->Patches[i];
            if (!renderable(patch))
                continue;
            if (flags_ & 0x10)
            {
                if (patches[i])
                    append(offset);
                ++offset;
            }
            else
            {
                for (i32 j = 0; j < patch.NumVertices; ++j, ++offset)
                    if (vertices[patch.Vertices[j].Id])
                        append(offset);
            }
        }
        if (pass == 1)
        {
            count_ = count;
            offsets_ = arnewa i32[count];
        }
    }
    return 0;
}

RDynamicDLP::RDynamicDLP(i32 flags, RDLP* model) : DynamicDLP(flags), model_(model)
{
    model_->AddRef();
}

RDynamicDLP::~RDynamicDLP()
{
    --model_->dynamic_count_;
    model_->Release();
}

i32 RDynamicDLP::Init(char* name)
{
    if (i32 error = InitOffsets(model_, name))
        return error;
    if (!(flags_ & 0x10))
        for (i32 i = 0; i < count_; ++i)
            offsets_[i] *= sizeof(agiLitVtx);
    return 0;
}

void RDynamicDLP::Lock()
{
    if (!(flags_ & 0x10))
    {
        auto* bytes = reinterpret_cast<u8*>(model_->vertices_);
        positions_ = bytes;
        normals_ = bytes + offsetof(agiLitVtx, normal);
        colors_ = bytes + offsetof(agiLitVtx, color);
        uv_ = bytes + offsetof(agiLitVtx, tu);
    }
}

void RDynamicDLP::Unlock()
{
    positions_ = normals_ = colors_ = uv_ = nullptr;
}

void RDynamicDLP::SetTexture(i16 texture)
{
    if (flags_ & 0x10)
    {
        for (i32 i = 0; i < count_; ++i)
        {
            const i32 index = offsets_[i];
            if (index < 0 || index >= model_->patch_count_)
                Quitf("SetTexture: Bad offset %d (%d max)", index, model_->patch_count_);
            model_->patches_[index].texture = texture;
        }
    }
    else
    {
        for (i32 i = 0; i < model_->patch_count_; ++i)
            model_->patches_[i].texture = texture;
    }
}

void agiSurfRenderer::Draw(DLP* dlp, i32 flags)
{
    if (!Viewport())
        return;
    using P = agiProjVtx;
    auto& model = *static_cast<RDLP*>(dlp);
    const u32 mask = model.light_mask_ == ~0u ? static_cast<u32>(light_mask_) : model.light_mask_;
    P::Init(flags, model.shaded_ && model.light_mask_ ? lighter_ : nullptr, mask);
    const i32 start = VertexCount;
    if (start < 0 || model.vertex_count_ < 0 || model.vertex_count_ > P::MaxVertices - start)
        Quitf("DLP vertex heap limit exceeded");
    VertexCount += model.vertex_count_;

    if (EarlyBackface && model.facet_count_ && !(flags & 2))
    {
        const Vector3 eye = Vector3 {0, 0, 0} ^ ViewParams().ModelView.FastInverse();
        for (i32 i = 0; i < model.vertex_count_; ++i)
            P::Adj[start + i].outcode = 0xff;
        auto project = [&](u16 index) {
            if (index >= model.vertex_count_)
                Quitf("DLP facet index outside vertex heap");
            if (P::Adj[start + index].outcode == 0xff)
                P::Project(start + index, &model.vertices_[index]);
        };
        for (i32 i = 0; i < model.facet_count_; ++i)
        {
            auto& f = model.facets_[i];
            auto& p = f.patch;
            // The facet's four absolute indices occupy the patch's
            // first/count/s/t words. Its original options occupy flags.
            u16 a = p.first, b = p.count, c = p.s, d = p.t;
            if (f.plane.PlaneDist(eye) > 0.0f)
            {
                if (p.flags & DLPPatch::ROpts_Cull)
                    continue;
                std::swap(a, c);
            }
            project(a);
            project(b);
            project(c);
            if (d)
                project(d);
            AddSurface(&p, start + a, start + b, start + c, d ? start + d : 0);
        }
    }
    else
    {
        for (i32 i = 0; i < model.vertex_count_; ++i)
            P::Project(start + i, &model.vertices_[i]);
        i32 base = start;
        for (i32 i = 0; i < model.patch_count_; ++i)
        {
            auto& p = model.patches_[i];
            if (p.s >= 2 && p.t >= 2)
            {
                for (i32 row = 0; row < p.t - 1; ++row)
                {
                    for (i32 col = 0; col < p.s - 1; ++col)
                    {
                        const i32 n = base + row * p.s + col;
                        AddSurface(&p, n, n + p.s, n + p.s + 1, n + 1);
                    }
                }
            }
            else if (p.flags & DLPPatch::Flags_Flag8)
            {
                for (i32 j = 2; j < p.s; ++j)
                    AddSurface(&p, base, base + j, base + j - 1, 0);
            }
            base += p.count;
        }
    }
    EndGroup();
}

namespace {
// sub_554C10 clips the two diagonal corners at constant homogeneous W.
// X and Y are clipped independently and each UV follows its own axis.
void clipCardCorner(i32 index, i32 other)
{
    auto& out = agiProjVtx::Vtx[index].Screen;
    const auto& opposite = agiProjVtx::Vtx[other].Screen;
    auto& code = agiProjVtx::Adj[index].outcode;
    auto move = [](f32& p, f32 otherP, f32& tex, f32 otherTex, f32 edge) {
        const double fraction = (double(edge) - p) / (double(otherP) - p);
        tex = static_cast<f32>(tex + fraction * (otherTex - tex));
        p = edge;
    };
    if (code & 3)
        move(out.x, opposite.x, out.tu, opposite.tu, code & 2 ? -out.w : out.w);
    if (code & 12)
        move(out.y, opposite.y, out.tv, opposite.tv, code & 8 ? -out.w : out.w);
    code = 0;
}
} // namespace

void agiSurfRenderer::DrawCard(Vector3& origin)
{
    using P = agiProjVtx;
    const auto& view = ViewParams();
    const auto& m = view.ModelView;
    const auto& card = agiCurCardState;
    const i32 index = VertexCount;
    if (index < 0 || index > P::MaxVertices - 4)
        Quitf("Card vertex heap limit exceeded");
    auto& a = P::Vtx[index].Screen;
    auto& b = P::Vtx[index + 1].Screen;
    auto& c = P::Vtx[index + 2].Screen;
    auto& d = P::Vtx[index + 3].Screen;
    const auto position = [&](f32 x, f32 y, f32 z, f32 offset) {
        return static_cast<f32>(double(x) * origin.x + double(y) * origin.y + double(z) * origin.z + offset);
    };
    a.w = -position(m.m0.z, m.m1.z, m.m2.z, m.m3.z);
    const double depth = -double(view.ProjZZ) * a.w + view.ProjZW;
    a.z = static_cast<f32>(depth);
    if (!(depth >= -a.w && depth <= a.w))
        return;
    b.w = c.w = d.w = a.w;
    b.z = c.z = d.z = a.z;
    const f32 x = position(m.m0.x, m.m1.x, m.m2.x, m.m3.x);
    const f32 y = position(m.m0.y, m.m1.y, m.m2.y, m.m3.y);
    a.x = static_cast<f32>((x + double(card.x0) * card.scale) * view.ProjX);
    a.y = static_cast<f32>((y + double(card.y0) * card.scale) * view.ProjY);
    c.x = static_cast<f32>((x + double(card.x1) * card.scale) * view.ProjX);
    c.y = static_cast<f32>((y + double(card.y1) * card.scale) * view.ProjY);
    STATS.VertsXfrm += 2;
    P::SetOutcode(index);
    P::SetOutcode(index + 2);
    if (P::Adj[index].outcode & P::Adj[index + 2].outcode)
        return;
    ++STATS.Cards;
    a.tu = card.u0;
    a.tv = card.v0;
    c.tu = card.u1;
    c.tv = card.v1;
    a.color = b.color = c.color = d.color =
        agiCurState.GetDrawMode() == agiDrawDepth ? 0xff202020u : card.color & ~1u;
    if (P::Adj[index].outcode)
        clipCardCorner(index, index + 2);
    if (P::Adj[index + 2].outcode)
        clipCardCorner(index + 2, index);
    b.x = c.x;
    b.tu = c.tu;
    b.y = a.y;
    b.tv = a.tv;
    d.x = a.x;
    d.tu = a.tu;
    d.y = c.y;
    d.tv = c.tv;
    P::Adj[index + 1].outcode = P::Adj[index + 3].outcode = 0;
    if (SurfaceCount < 0 || SurfaceCount >= 16384)
        Quitf("Card surface heap limit exceeded");
    SurfaceHeap[SurfaceCount++] = {card.patch, static_cast<u16>(index), 0, 0, 0, 0};
    VertexCount += 4;
}
'''
