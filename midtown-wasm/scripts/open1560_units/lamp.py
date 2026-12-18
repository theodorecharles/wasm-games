"""Standalone Arts lamp, form and view nodes translated from the pinned 1560 methods."""
from hashlib import sha256


def _field(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Arts node layout at {old}")
    return source.replace(old, new)


def _form(source: str) -> str:
    return _field(source, "    u8 gap20[0xA8];", """    i32 cull_;
    DLP* shape_;
    char name_[80];
    char group_[80];""")


def _manager(source: str) -> str:
    return _field(source, "    asCamera* current_camera_ {};", """    friend class asForm;
    friend class asLamp;
    friend class asMeshSetForm;
    friend class mmVehicleForm;
    asCamera* current_camera_ {};""")


def _simulation(source: str) -> str:
    return _field(source, "    f32 inv_seconds_ {};", """    friend class asViewCS;
    friend class asInertialCS;
    friend class Joint3Dof;
    f32 inv_seconds_ {};""")


def _view(source: str) -> str:
    source = _field(source, '#include "linear.h"', '#include "linear.h"\n#include "vector7/vector4.h"')
    return _field(source, "    u8 gap88[0x9C];", """    i32 mode_ {};
    b32 stereo_ {};
    asLinearCS* target_ {};
    Vector3 previous_ {};
    Vector3 offset_ {};
    Vector4 polar_ {10, 0, 0.2f, 0};
    f32 spin_rate_ {0.25f};
    f32 bob_amplitude_ {0.1f};
    f32 bob_frequency_ {1};
    Vector3 look_ {5, 5, 10};
    Vector3 track_ {0, 2, 10};
    f32 add_speed_ {1};
    f32 min_speed_ {5};
    f32 approach_delta_ {20};
    f32 target_azimuth_ {12345};
    f32 speed_ {10};
    Vector3 eye_ {0, 0, 1};
    Vector3 focus_ {};
    f32 stereo_focus_ {};
    f32 parallax_ {-0.04f};
    Vector4 field_114_ {};""")


PORTS = {
    "arts7/view.h": ("c82591ea7a856835287686f35c8c5a194c73b1d43b5ca78daef98b2aca407e83", _view),
    "arts7/sim.h": ("83e87b14cf768a057fb4c4b82560a94629196f87d21a52c38ecf7f8ebacff315", _simulation),
    "arts7/form.h": ("c6af2fb470b97a76b80637c625a15b97c547d173c5515b84514ec98544c8cb35", _form),
    "arts7/cullmgr.h": ("80f4917e77d88e4ef0a6e6eb72db2850f7f13c572bad997766ef96d048c82b5a", _manager),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Arts lamp assembly")
    return SOURCE


SOURCE = r'''
#include "agi/dlp.h"
#include "agi/light.h"
#include "agi/pipeline.h"
#include "agi/viewport.h"
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/form.h"
#include "arts7/lamp.h"
#include "arts7/sim.h"
#include "arts7/view.h"
#include "dyna7/dyna.h"
#include "dyna7/gfx.h"
#include <cmath>
#include <cstring>

static_assert(sizeof(asLamp) == sizeof(asNode) + 0x10);
static_assert(sizeof(asForm) == sizeof(asNode) + 0xa8);

void asCamera::SetWorld(Matrix34& world)
{
    viewport_->SetWorld(world);
}

namespace {
void lampColor(agiLightParameters& params, const Vector3& color, f32 exponent)
{
    params.Diffuse = color;
    params.Alpha = 1;
    params.Touch();
    params.SpotExp = exponent;
}

void lampTransform(agiLightParameters& params, const Matrix34& world)
{
    params.SetPosition(world.m3);
    params.Direction = world.m2;
    params.Touch();
}
}

asLamp::asLamp()
    : Light(as_rc Pipe()->CreateLight())
    , Params(arnew agiLightParameters)
{
    if (Light) Light->Init(*Params);
    SetColor({1, 1, 1}, 1);
    Global = true;
}

void asLamp::SetColor(const Vector3& color, f32 exponent)
{
    lampColor(*Params, color, exponent);
    Regen();
}

void asLamp::SetDistant()
{
    Params->Flags = 1;
    Regen();
}

void asLamp::Regen()
{
    if (Light) Light->Init(*Params);
}

void asLamp::Update()
{
    CullCount = 0;
    if (!Light || Sim()->IsDebugDrawEnabled() || !Sim()->IsFullUpdate())
    {
        asNode::Update();
        return;
    }
    lampTransform(Light->Params, *Sim()->GetCurrentMatrix());
    if (Global)
    {
        Light->Update();
        CullMgr()->DeclareCullable(this);
        asNode::Update();
    }
    else
    {
        // The two entries bracket this node's children in the camera cull list.
        CullMgr()->DeclareCullable(this);
        asNode::Update();
        CullMgr()->DeclareCullable(this);
    }
}

void asLamp::Cull()
{
    CullMgr()->current_camera_->SetWorld(*Sim()->GetCurrentMatrix());
    if (!Global)
    {
        if (CullCount) Light->Remove();
        else Light->Update();
        ++CullCount;
    }
}

asForm::asForm()
    : cull_(1), shape_(nullptr), name_ {}, group_ {}
{}

asForm::~asForm()
{
    if (shape_) shape_->Release();
}

void asForm::SetShape(char* name, char* group, Vector3* offset, i32 arg4, i32 arg5)
{
    Rc<DLP> next = as_rc Pipe()->GetDLP(name, group, offset, arg4, arg5);
    if (shape_) shape_->Release();
    shape_ = next.release();
    SetCull(1, 0);
    if (name) std::strncpy(name_, name, sizeof(name_) - 1);
    if (group) std::strncpy(group_, group, sizeof(group_) - 1);
    else group_[0] = 0;
}

void asForm::SetCull(i32 cull, f32)
{
    if (shape_) cull_ = cull;
}

void asForm::Update()
{
    ++Sim()->GetStats().field_44;
    CullMgr()->DeclareCullable(this);
    asNode::Update();
}

namespace {
// 0 outside, 1 entirely inside, 2 clip against the frustum.
i32 formVisibility(Vector3 center, f32 radius, f32 nearClip, f32 farClip,
                   Vector2 left, Vector2 right, Vector2 bottom, Vector2 top)
{
    const f32 depth = -center.z;
    const double back = double(depth) + radius, front = double(depth) - radius;
    if (back < nearClip || front > farClip) return 0;
    bool clip = front < nearClip || back > farClip;
    const auto outside = [&](Vector2 plane, f32 coordinate) {
        const double distance = double(plane.x) * coordinate + double(plane.y) * depth;
        if (std::abs(distance) < radius) clip = true;
        return distance > radius;
    };
    if (outside(left, center.x) || outside(right, center.x) ||
        outside(bottom, center.y) || outside(top, center.y)) return 0;
    return clip ? 2 : 1;
}
}

i32 asForm::Visible(asCamera* camera, const Matrix34& modelView) const
{
    if (!shape_) return 0;
    Vector3 center;
    center.Dot(shape_->center_, modelView);
    return formVisibility(center, shape_->radius_, camera->near_clip_, camera->far_clip_,
                          camera->left_clip_, camera->right_clip_, camera->bottom_clip_, camera->top_clip_);
}

void asForm::Cull()
{
    static_assert(offsetof(asCamera, view_) == sizeof(asNode) + 0x100);
    static_assert(offsetof(asCamera, field_15C) == sizeof(asNode) + 0x140);
    if (!shape_) return;
    Matrix34& world = *Sim()->GetCurrentMatrix();
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled())
    {
        if (DynaDrawMode & DYNA_DRAW_CULL_SPHERES)
        {
            DrawBegin(world);
            DrawColor(ColLightBlue);
            Vector4 sphere = shape_->center_;
            sphere.w = shape_->radius_;
            DrawWireSphere(sphere);
            DrawEnd();
        }
        return;
    }
#endif
    asCamera* camera = CullMgr()->current_camera_;
    Matrix34 modelView;
    modelView.Dot(world, camera->view_);
    const i32 visibility = cull_ ? Visible(camera, modelView) : 2;
    if (!visibility) return;
    ++camera->field_15C;
    camera->SetWorld(world);
    shape_->Cull(visibility - 1);
}

static_assert(sizeof(asViewCS) == sizeof(asLinearCS) + 0x9c);
static_assert(offsetof(asViewCS, polar_) == sizeof(asLinearCS) + 0x24);
static_assert(offsetof(asViewCS, track_) == sizeof(asLinearCS) + 0x4c);
static_assert(offsetof(asViewCS, parallax_) == sizeof(asLinearCS) + 0x88);

namespace {
constexpr f32 viewPi = 3.1415927f;
constexpr f32 noAzimuth = 12345.0f;

f32 approachView(f32 current, f32 desired, f32 step)
{
    const double delta = double(desired) - current;
    if (delta >= 0)
        return delta > step ? current + step : desired;
    return -delta > step ? current - step : desired;
}

f32 viewAzimuth(const Vector3& axis, f32 current)
{
    double angle = std::atan2(double(axis.x), double(axis.z));
    const double delta = angle - current;
    if (delta > viewPi) angle -= 2 * viewPi;
    else if (delta < -viewPi) angle += 2 * viewPi;
    return f32(angle);
}

void advancePolar(f32& azimuth, f32& desired, f32 step)
{
    if (desired == noAzimuth) return;
    azimuth = approachView(azimuth, desired, step);
    if (azimuth == desired)
    {
        desired = noAzimuth;
        if (azimuth > viewPi) azimuth -= 2 * viewPi;
        else if (azimuth < -viewPi) azimuth += 2 * viewPi;
    }
}

f32 roamAzimuth(f32 angle, f32 rate, f32 dt)
{
    const double next = angle + double(dt) * rate;
    if (next > viewPi) return -viewPi;
    if (next < -viewPi) return viewPi;
    return f32(next);
}

Vector3 trackEye(const Matrix34& world, const Vector3& track)
{
    const Vector3 flat {world.m2.x, 0, world.m2.z};
    Vector3 axis;
    axis.Scale(flat, flat.InvMag());
    const Vector3 side = YAXIS % axis;
    Vector3 eye = (world.m3 + side * track.x) + axis * (track.z > .01f ? track.z : .01f);
    eye.y += track.y;
    return eye;
}

bool trackSnap(const Vector3& eye, const Vector3& desired, const Vector3& track)
{
    return 10.0 * track.Mag2() < eye.Dist2(desired);
}

f32 stereoAngle(f32 elapsed, f32 parallax)
{
    // Two 1/60 s phases in the original single-precision 1/30 s period.
    return std::fmod(double(elapsed), double(1.0f / 30)) < 1.0f / 60 ? parallax : -parallax;
}

void stereoView(Matrix34& matrix, f32 focus, f32 angle)
{
    Matrix34 rotation, result;
    rotation.Identity();
    rotation.m3.z = focus;
    rotation.RotateFull(YAXIS, angle);
    rotation.m3.z -= focus;
    result.Dot(rotation, matrix);
    matrix = result;
}
}

asViewCS::asViewCS() = default;

void asViewCS::SetAzimuth()
{
    if (target_) target_azimuth_ = viewAzimuth(target_->World.m2, polar_.y);
}

void asViewCS::Reset()
{
    if (target_)
    {
        eye_ = trackEye(target_->World, track_);
        focus_ = target_->World.m3;
    }
    asNode::Reset();
}

void asViewCS::Update()
{
    Matrix.Identity();
    switch (mode_)
    {
        case 0: UpdatePolar(); break;
        case 1: UpdateRoam(); break;
        case 2: UpdatePOV(); break;
        case 3: UpdateLookAt(); break;
        case 4: UpdateTrack(); break;
    }
    if (stereo_) UpdateStereo();
    asLinearCS::Update();
}

void asViewCS::UpdatePolar()
{
    if (target_azimuth_ != noAzimuth)
        advancePolar(polar_.y, target_azimuth_, Sim()->GetUpdateDelta() * spin_rate_);
    Matrix.PolarView(polar_);
    if (target_) Matrix.m3 += target_->World.m3;
    Matrix.m3 += offset_;
}

void asViewCS::UpdateRoam()
{
    polar_.y = roamAzimuth(polar_.y, spin_rate_, Sim()->GetUpdateDelta());
    f32 incline = polar_.z;
    if (bob_amplitude_ != 0)
        incline += std::sin(double(Sim()->GetElapsed()) * bob_frequency_) * bob_amplitude_;
    Matrix.PolarView(polar_.x, polar_.y, incline, polar_.w);
    if (target_) Matrix.m3 += target_->World.m3;
    Matrix.m3 += offset_;
}

void asViewCS::UpdatePOV()
{
    if (!target_) return;
    Matrix = target_->World;
    Matrix.m3.Dot(offset_, target_->World);
}

void asViewCS::UpdateLookAt()
{
    if (target_) Matrix.LookAt(look_, target_->World.m3 + offset_);
}

void asViewCS::UpdateTrack()
{
    if (!target_) return;
    const Vector3 point = target_->World.m3 + offset_;
    const f32 movement = point.Dist(previous_) * Sim()->inv_seconds_;
    previous_ = point;
    const f32 desiredSpeed = movement + add_speed_;
    const f32 dt = Sim()->GetUpdateDelta();
    speed_ = approachView(speed_, min_speed_ > desiredSpeed ? min_speed_ : desiredSpeed, approach_delta_ * dt);

    const Vector3 desiredEye = trackEye(target_->World, track_);
    if (trackSnap(eye_, desiredEye, track_))
    {
        eye_ = desiredEye;
        focus_ = target_->World.m3;
    }
    else
    {
        eye_.Approach(desiredEye, speed_, dt, nullptr);
        focus_.Approach(target_->World.m3, speed_, dt, nullptr);
    }
    Matrix.LookAt(eye_, focus_);
}

void asViewCS::UpdateStereo()
{
    f32 distance = polar_.x;
    if (mode_ == 4) distance = track_.Mag();
    else if (mode_ == 2) distance = offset_.Mag();

    stereoView(Matrix, distance + stereo_focus_, stereoAngle(Sim()->GetElapsed(), parallax_));
}
'''
