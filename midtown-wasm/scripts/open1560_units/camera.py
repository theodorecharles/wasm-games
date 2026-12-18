"""Stage Open1560's camera projection, frame update and fade paths."""

from .manager import _metadata


def generate(assembly):
    for name in ("??0asCamera@@QAE@XZ", "??1asCamera@@UAE@XZ",
                 "?SetViewport@asCamera@@QAEXMMMMH@Z", "?SetFog@asCamera@@QAEXMMMM@Z",
                 "?SetLighting@asCamera@@QAEXH@Z", "?FadeOut@asCamera@@QAEXMH@Z",
                 "?FadeIn@asCamera@@QAEXMH@Z", "?DrawEnd@asCamera@@QAEXXZ",
                 "?SetClipArea@asCamera@@QAEXMMMM@Z", "?Update@asCamera@@UAEXXZ",
                 "?InvMag@Vector2@@QBEMXZ", "?SetUnderlay@asCamera@@QAEXPAD@Z",
                 "?SetUnderlayCB@asCamera@@QAEXPAVagiBitmap@@PAVCallback@@@Z"):
        if f"{name} PROC PUBLIC\n" not in assembly or f"{name} ENDP" not in assembly:
            raise ValueError(f"Expected Open1560 camera method {name}")
    for word in ("dbl_620DC0 dq 0BFF004189374BC6Ar", "flt_620DA8 dd 042652EE0r",
                 "flt_620DC8 dd 0C1200000r", "flt_620DCC dd 041200000r"):
        if word not in assembly:
            raise ValueError("Expected the original camera constants")
    return SOURCE + _metadata(assembly, "asCamera")


SOURCE = r'''// Translated from the pinned GPL-3.0 Open1560 sources.
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "agi/bitmap.h"
#include "agi/lmodel.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "data7/metadefine.h"
#include "dyna7/gfx.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include <cmath>

// The standalone base omits the dev-only profiler and widget pointers.
static_assert(sizeof(Vector2) == 8 && sizeof(asCamera) == sizeof(asNode) + 0x16c);
agiViewport* VW;

asCamera::asCamera()
{
    // Some identifiers in the supplied header trail the original offsets
    // by one dword. Verify the actual layout before relying on those names.
    static_assert(offsetof(asCamera, left_clip_scale_) == sizeof(asNode) + 0x6c);
    static_assert(offsetof(asCamera, camera_) == sizeof(asNode) + 0xd0);
    static_assert(offsetof(asCamera, field_14C) == sizeof(asNode) + 0x130);
    static_assert(offsetof(asCamera, fade_ticks_) == sizeof(asNode) + 0x164);
    VW = viewport_ = as_raw Pipe()->CreateViewport();
    light_model_ = as_raw Pipe()->CreateLightModel();
    light_params_ = new agiLightModelParameters;
    SetViewport(0, 0, 1, 1, 1);
    SetLighting(1);
    shadow_color_.w = 1;
    field_5C = field_60 = field_64 = 0;
    clear_flags_ = AGI_VIEW_CLEAR_TARGET | AGI_VIEW_CLEAR_ZBUFFER;
    SetView(1.57079637f, 1.33f, 0.1f, 1000);
    SetFog(0, 0, 0, 0);
    fog_start_ = 1;
    fog_end_ = 100;
    float_C4 = float_E0 = float_17C = 1;
    field_C8 = field_CC = 0;
    draw_mode_ = agiDrawTextured;
    camera_.Identity();
    view_.Identity();
    fade_speed_ = 0.2f;
    field_14C = field_150 = field_154 = field_158 = field_15C = 0;
    auto_aspect_ = false;
}

asCamera::~asCamera()
{
    if (VW == viewport_) VW = nullptr;
    if (viewport_) viewport_->Release();
    if (light_model_) light_model_->Release();
    delete light_params_;
    if (underlay_bitmap_) underlay_bitmap_->Release();
}

void asCamera::SetUnderlay(aconst char* name)
{
    // GetBitmap returns an owning reference in the standalone checkout.
    // Keep it alive while releasing the old one, including self-replacement.
    Rc<agiBitmap> next = name ? as_rc Pipe()->GetBitmap(name, 1.0f, 1.0f, 0) : nullptr;
    if (underlay_bitmap_) underlay_bitmap_->Release();
    underlay_bitmap_ = next.release();
    underlay_callback_ = nullptr;
}

void asCamera::SetUnderlayCB(agiBitmap* bitmap, Callback* cb)
{
    if (bitmap) bitmap->AddRef();
    if (underlay_bitmap_) underlay_bitmap_->Release();
    underlay_bitmap_ = bitmap;
    underlay_callback_ = cb;
}

void asCamera::SetLighting(i32 enabled)
{
    if (light_model_)
    {
        light_model_->Params.Changed = 1;
        light_model_->Params.Enabled = enabled;
    }
}

void asCamera::SetViewport(f32 x, f32 y, f32 width, f32 height, i32 mode)
{
    auto& params = viewport_->GetParams();
    params.X = x_origin_ = x;
    params.Y = y_origin_ = y;
    params.Width = x_size_ = width;
    params.Height = y_size_ = height;
    ++agiViewParameters::ViewSerial;
    field_C0 = mode;
}

void asCamera::SetFog(f32 density, f32 r, f32 g, f32 b)
{
    fog_density_ = density;
    fog_color_ = {r, g, b};
}

f32 Vector2::InvMag() const
{
    const double length2 = static_cast<double>(x) * x + static_cast<double>(y) * y;
    if (MathSpeed != 0) return invsqrtf_fast(static_cast<float>(length2));
    return static_cast<float>(1.0 / std::sqrt(length2));
}

void asCamera::SetClipArea(f32 left, f32 right, f32 bottom, f32 top)
{
    auto unit = [](Vector2 v) { return v * v.InvMag(); };
    left_clip_ = unit({-bottom_clip_scale_, left * left_clip_scale_});
    right_clip_ = unit({bottom_clip_scale_, -right * left_clip_scale_});
    bottom_clip_ = unit({-top_clip_scale_, bottom * right_clip_scale_});
    top_clip_ = unit({top_clip_scale_, -top * right_clip_scale_});
}

void asCamera::Update()
{
    auto& stats = Sim()->GetStats();
    stats.field_4 += field_14C;
    stats.field_8 += field_150;
    stats.field_C += field_154;
    stats.field_10 += field_158;
    stats.field_14 += field_15C;
    field_14C = field_150 = field_15C = 0;
    if (auto_aspect_)
        aspect_ = static_cast<float>((double(Pipe()->GetWidth()) * x_size_) /
                                     (double(Pipe()->GetHeight()) * y_size_));

    const double half = 0.5 * fov_;
    const double c = std::cos(half);
    left_clip_scale_ = static_cast<float>(std::sin(half));
    bottom_clip_scale_ = static_cast<float>(c);
    const double cot = c / left_clip_scale_;
    float_80 = static_cast<float>(cot);
    float_84 = static_cast<float>(cot * aspect_);
    const double vert = 2.0 * std::atan(1.0 / (cot * aspect_));
    fov_radians_ = static_cast<float>(vert);
    const float halfVert = static_cast<float>(vert * 0.5);
    right_clip_scale_ = static_cast<float>(std::sin(double(halfVert)));
    top_clip_scale_ = static_cast<float>(std::cos(double(halfVert)));
    SetClipArea(-1, 1, -1, 1);

    if (!pause_fade_ && fade_amount_ != max_fade_)
    {
        const float step = fade_speed_ * Sim()->GetUpdateDelta();
        const double left = double(max_fade_) - fade_amount_;
        if (std::abs(left) <= step) fade_amount_ = max_fade_;
        else fade_amount_ += left < 0 ? -step : step;
    }
    camera_ = *Sim()->GetCurrentMatrix();
    view_.FastInverse(camera_);
    if (Sim()->IsFullUpdate())
    {
        auto& params = viewport_->GetParams();
        params.Perspective(fov_radians_ * 57.2957763671875f, aspect_, near_clip_, far_clip_);
        params.Camera = camera_;
        params.View = view_;
        params.ModelView.Dot(params.World, params.View);
        ++agiViewParameters::MtxSerial;
        viewport_->SetBackground(Sim()->GetDrawMode() == agiDrawDepth ? ORIGIN : bg_color_);
        CullMgr()->DeclareCamera(this);
    }
    asNode::Update();
}

void asCamera::FadeIn(f32 duration, i32 mode)
{
    fade_amount_ = duration == 0 ? 0 : 1;
    if (duration != 0) fade_speed_ = 1.0f / duration;
    max_fade_ = 0;
    pause_fade_ = 1;
    field_184 = mode;
}

void asCamera::FadeOut(f32 duration, i32 mode)
{
    fade_amount_ = duration == 0 ? 1 : 0;
    if (duration != 0) fade_speed_ = 1.0f / duration;
    max_fade_ = 1;
    pause_fade_ = 1;
    field_184 = mode;
}

void asCamera::DrawEnd()
{
    if (fade_amount_ == 0 && max_fade_ == 0 && pause_fade_ != 1 && fade_ticks_ <= 0) return;
    pause_fade_ = 0;
    const float alpha = fade_ticks_ ? 1.0f : fade_amount_ * fade_amount_;
    const float z = static_cast<float>(near_clip_ * -1.001);
    Vector4 color {fade_color_.x, fade_color_.y, fade_color_.z, alpha};
    Vector3 a {-10, -10, z}, b {-10, 10, z}, c {10, 10, z}, d {10, -10, z};
    ::DrawBegin(camera_);
    agiCurState.SetAlphaEnable(true);
    agiCurState.SetZEnable(false);
    agiCurState.SetZWrite(false);
    ::DrawColor(color);
    ::DrawQuad(nullptr, a, b, c, d);
    ::DrawEnd();
    if (fade_ticks_) --fade_ticks_;
}
'''
