"""Vehicle cameras from the pinned Open1560 assembly.

Use the original C++ for pre-race motion, dynamic chase tuning and other
existing bodies. Keep serialized names and field order from the assembly,
using C++ member offsets for the standalone layout.
"""

from hashlib import sha256
import re
import struct


SOURCES = tuple("mmcamcs/" + name + ".cpp" for name in (
    "basecamcs", "viewcs", "polarcamcs", "povcamcs", "trackcamcs", "precamcs", "transitioncs"))


def _patch(*pairs):
    def transform(source):
        for old, new in pairs:
            if source.count(old) != 1:
                raise ValueError(f"Unexpected camera declaration {old}")
            source = source.replace(old, new)
        return source
    return transform


PORTS = {
    "mmcamcs/appcamcs.h": ("2e0fb4892f3a8b9437c5181209575a8589df838d4f20116e81006588e65b7be9",
        _patch(("f32 ApproachOn;", "i32 ApproachOn;"), ("f32 AppAppOn;", "i32 AppAppOn;"),
               ("b32 LookAbove;", "f32 LookAbove;"), ("b32 OneShot;", "i32 OneShot;"))),
    "mmcamcs/trackcamcs.h": ("542b0b596f7126a09def92a6148f36d6d9f1027f189d9e4f91c62db5b07d37e9",
        _patch(("TrackCamData* SharedData;", "Ptr<TrackCamData> SharedData;"),
               ("b32 SpinningReallyFast;", "i32 SpinningReallyFast;"))),
    "mmcamcs/transitioncs.h": ("ece327abcdbbfebbb627d5a7fc4300f0324248e7314182f2730116c7dca71cdd",
        _patch(("u8 gap118[0x18];", """CarCamCS *From, *To, *Queued;
    f32 Progress, Goal, Remaining;"""))),
    "mmcamcs/postcamcs.h": ("cc8c0cd775deefc0e2b2ecb0ee975333d2dcb3c953ec460858011fdb6eae3701",
        _patch(("u8 gap118[0x14];", "f32 PolarHeight, PolarDistance, PolarAngle, PolarIncline, field_128;"))),
    "mmcamcs/pointcamcs.h": ("3e6aa9ad9581c250df9ced1edd2c5dadce63fcbb4c42ae0a2534c36e8b7dbd02",
        _patch(("u8 gap118[0x2C];", """Vector3 Position, Velocity;
    f32 MaximumSquared, Maximum, Rate, Minimum, MinimumSquared;"""))),
    "mmcamcs/aicamcs.h": ("08fde3a3ec0a708f6274125859eaec382bda9e341b7013aeffda12c78700cc89",
        _patch(("u8 gap118[0x8];", "f32 field_118, field_11C;"))),
    "mmcamcs/spline.h": ("0c8eaa4e69edd99bbecd28543fa1f24eab704f18575ef4b42c9dcfd180186cc1",
        _patch(("u8 gap20[0x54];", """i32 Count;
    f32 *Before, *Initial, *Final, *After, *Coeff0, *Coeff1, *Coeff2, *Coeff3;
    f32 *Current, *Previous, *Older;
    f32 BeforeTime, Start, Stop, AfterTime, CubicWeight, DefaultDuration, Time {}, PreviousTime {};
    i32 InInterval;"""))),
}


# Guest offsets must not be used directly on a build with development fields removed.
_SCHEMA = {
    "BaseCamCS": ("asNode", "", "BlendTime BlendGoal CameraFOV CameraNear CameraFar"),
    "AppCamCS": ("BaseCamCS", "BaseCamCS", """ApproachOn AppAppOn AppRot AppXRot AppYPos AppXZPos
        AppApp AppRotMin AppPosMin LookAbove TrackTo MaxDist MinDist LookAt"""),
    "PovCamCS": ("CarCamCS", "CarCamCS", "Offset Pitch POVJitterAmp"),
    "TrackCamCS": ("CarCamCS", "CarCamCS", """Offset CollideType EnableMinMax VerticalBreak MinAppXZPos
        MaxAppXZPos MinSpeed MaxSpeed AppInc AppDec MinHardSteer DriftDelay VertOffset FrontRate RearRate
        FlipDelay EnableSteer SteerMin SteerAmt"""),
    "mmPlayer": ("asNode", "", """SpeedSensitive SpeedBaseLow MouseSensitivityLow MouseSteerFilterLow
        JoySensitivityLow JoySteerFilterLow SpeedBaseHi MouseSensitivityHi MouseSteerFilterHi JoySensitivityHi
        JoySteerFilterHi DiscreteSteeringDeltaOutLo DiscreteSteeringDeltaInLo DiscreteSteeringFilterLo
        DiscreteSteeringDeltaOutHi DiscreteSteeringDeltaInHi DiscreteSteeringFilterHi SteerApp
        JoySteerApproachOutLo JoySteerApproachInLo JoySteerApproachOutHi JoySteerApproachInHi JoySteerAppApp
        WheelSensitivityLow WheelSteerFilterLow WheelSensitivityHi WheelSteerFilterHi field_4A60
        WheelSteerApproachOutLo WheelSteerApproachInLo WheelSteerApproachOutHi WheelSteerApproachInHi
        WheelSteerAppApp ScoreWeight"""),
}


def _metadata(asm):
    labels = dict(re.findall(r"^(asc_[0-9A-F]+) db '([a-zA-Z0-9_]+)',0$", asm, re.M))
    result = []
    for name, (parent, inherited, fields) in _SCHEMA.items():
        member = f"?DeclareFields@{name}@@SAXXZ"
        block = asm.split(member + " PROC PUBLIC\n", 1)[1].split(member + " ENDP", 1)[0]
        refs = re.findall(r"push offset (asc_\w+)\n    call \?DeclareNamedTypedField@", block)
        if len(refs) != len(fields.split()) or (inherited and "jmp ?DeclareFields@" + inherited not in block):
            raise ValueError("Bad camera schema " + name)
        result += [f"void {name}::DeclareFields()\n{{", f"    using MetaThis = {name};"]
        result.extend(f'    META_FIELD("{labels[ref]}", {field});' for ref, field in zip(refs, fields.split()))
        if inherited:
            result.append(f"    {inherited}::DeclareFields();")
        result.append(f"""}}
MetaClass {name}MetaClass {{"{name}", sizeof({name}), MetaNew<{name}>, MetaDelete<{name}>,
    {name}::DeclareFields, GetMetaClass<{parent}>()}};
template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}
""")
    return "\n".join(result)


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Expected pinned Open1560 camera assembly")
    table = assembly.split("\n?TRIGMATH_ATANTABLE@@3PAMA ", 1)[1].split("\n\n", 1)[0]
    words = re.findall(r"dd 0([0-9A-F]{8})r", table)
    if len(words) != 401:
        raise ValueError("Expected original 401-entry atan table")
    values = (struct.unpack(">f", bytes.fromhex(word))[0].hex() + "f" for word in words)
    return CAMERA.replace("@ATAN@", ",\n    ".join(values)) + _metadata(assembly)


CAMERA = r"""// Translated from supplied GPL-3.0 Open1560.
#include "agiworld/quality.h"
#include "arts7/sim.h"
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "mmcamcs/transitioncs.h"
#include "mmcamcs/viewcs.h"
#include "mmcar/trailer.h"
#include "mmgame/player.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmphysics/phys.h"
#include "mminput/input.h"
#include "mmaudio/manager.h"
#include "mmdyna/poly.h"
#include "vector7/trigmath.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include "vector7/randmath.h"
#include "vector7/vector4.h"
#include <algorithm>
#include <limits>
#include <cmath>

static_assert(sizeof(mmViewCS) == sizeof(asLinearCS) + 0x38);
static_assert(sizeof(TransitionCS) == sizeof(CarCamCS) + 0x18);
static_assert(sizeof(Spline) == sizeof(asNode) + 0x54);
static_assert(sizeof(Callback) == 0x14);

// The supplied standalone metadata omits SignedShortType. The JoyApp
// and WheelApp entries use its 16-bit parser and sprintf conversion.
namespace {
struct SignedShortField final : MetaType
{
    void Save(MiniParser* parser, void* ptr) override { parser->Printf("%d ", *static_cast<i16*>(ptr)); }
    void Load(MiniParser* parser, void* ptr) override { *static_cast<i16*>(ptr) = static_cast<i16>(parser->IntVal()); }
    usize SizeOf() override { return sizeof(i16); }
    void* New(isize count) override { return MetaNew<i16>(count); }
    void Delete(void* ptr, isize count) override { MetaDelete<i16>(ptr, count); }
};
}

template <> const MetaType* CreateMetaType_<i16>()
{
    static const SignedShortField field;
    return &field;
}

BaseCamCS::BaseCamCS()
{
    DeactivateNode();
    camera_.Identity();
    matrix_.Identity();
    View = nullptr;
    BlendTime = 1.2f;
    BlendGoal = 1.f;
    CameraFOV = 50.f;
    CameraNear = 3.f;
    CameraFar = 1600.f;
    Active = 0;
}

void BaseCamCS::AfterLoad() { UpdateView(); }

i32 BaseCamCS::IsViewCSInTransition()
{
    return View && View->CurrentCamera == View->TransitionCamera;
}

void BaseCamCS::UpdateView()
{
    if (View && View->Camera)
        View->Camera->SetView(CameraFOV * 0.0174532924f, 1.25f, CameraNear, agiRQ.FarClip);
}

void BaseCamCS::ForceMatrixDelta(const Vector3& delta)
{
    camera_.m3 += delta;
    matrix_.m3 += delta;
}

AppCamCS::AppCamCS()
{
    field_108 = field_FC = ORIGIN;
    CarMatrix = nullptr;
    ApproachOn = AppAppOn = 0;
    AppRot = AppXRot = AppRotMin = AppPosMin = AppXZPos = AppYPos = AppApp = 0;
    MinDist = MaxDist = LookAt = LookAbove = 0;
    field_E4 = field_E8 = field_EC = 0;
    OneShot = false;
    TrackTo = {0, .8f, 0};
}

CarCamCS::CarCamCS() { Car = nullptr; }

void CarCamCS::Init(mmCar* car, char* name)
{
    Car = car;
    CarMatrix = &car->Sim.LCS.World;
    SetName(name);
    Load();
}

mmViewCS::mmViewCS()
{
    TransitionLocked = 0;
    TargetCamera = CurrentCamera = nullptr;
    auto transition = arnew TransitionCS();
    TransitionCamera = transition.get();
    TransitionCamera->View = this;
    AdoptChild(std::move(transition));
    SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
    Camera = nullptr;
    WideFov = 0;
}

mmViewCS* mmViewCS::Instance(asCamera* camera)
{
    auto view = arnew mmViewCS();
    ArAssert(view, "mmViewCS allocation failed");
    view->Init();
    view->AddChild(camera);
    view->SetCamera(camera);
    // Player::Init attaches the view to its node tree. The camera is embedded.
    view->SetNodeFlag(NODE_FLAG_OWNED);
    return view.release();
}

void mmViewCS::SetCurrentCam(CarCamCS* cam)
{
    CurrentCamera = cam;
    if (WideFov)
        Camera->SetView(1.74f, 2.54f, cam->CameraNear, agiRQ.FarClip);
    else
        Camera->SetView(cam->CameraFOV * 0.0174532924f, 1.25f, cam->CameraNear, agiRQ.FarClip);
    cam->MakeActive();
}

i32 mmViewCS::NewCam(CarCamCS* target, i32 mode, f32 duration, Callback callback)
{
    TransitionMode = static_cast<i16>(mode);
    TransitionCallback = callback;
    TransitionDuration = duration;
    auto* transition = static_cast<TransitionCS*>(TransitionCamera);
    if (CurrentCamera == transition)
    {
        transition->NextTransition(target);
        if (!target->Active)
            target->MakeActive();
    }
    else
    {
        if (TransitionLocked)
            return 0;
        transition->NewTransition(static_cast<CarCamCS*>(CurrentCamera), target);
        if (!target->Active)
            target->MakeActive();
        CurrentCamera = transition;
    }
    TargetCamera = target;
    return 1;
}

void mmViewCS::SetCamera(asCamera* camera)
{
    Camera = camera;
    if (CurrentCamera)
        Camera->SetView(CurrentCamera->CameraFOV * 0.0174532924f, 1.25f, CurrentCamera->CameraNear, agiRQ.FarClip);
}

void mmViewCS::Reset()
{
    TransitionCamera->Reset();
    CurrentCamera->Reset();
    TargetCamera = CurrentCamera;
    SetCamera(Camera);
    asNode::Reset();
}

TransitionCS::TransitionCS()
{
    camera_.Identity();
    View = nullptr;
    From = To = Queued = nullptr;
    AppAppOn = 0;
    AppRotMin = AppPosMin = LookAt = AppApp = 0;
    ApproachOn = 1;
}

void TransitionCS::Init(mmCar* car)
{
    Car = car;
    CarMatrix = &car->Sim.LCS.World;
}

void TransitionCS::ForceMatrixDelta(const Vector3& delta)
{
    From->ForceMatrixDelta(delta);
    To->ForceMatrixDelta(delta);
    BaseCamCS::ForceMatrixDelta(delta);
}

void TransitionCS::NewTransition(CarCamCS* current, CarCamCS* target)
{
    To = target;
    From = current;
    View->SetCurrentCam(this);
    StartTransition();
}

void TransitionCS::NextTransition(CarCamCS* target)
{
    Queued = target;
    if (target == From || target == To)
    {
        ReverseTransition();
        Queued = nullptr;
    }
}

void TransitionCS::StartTransition()
{
    if (!To)
    {
        View->SetCurrentCam(From);
        return;
    }
    Progress = 0;
    Goal = From->BlendGoal;
    Remaining = View->TransitionDuration;
    To->Reset();
    To->Update();
}

void TransitionCS::StartNextTransition()
{
    if (To == Queued)
    {
        View->SetCurrentCam(To);
        return;
    }
    From = To;
    To = Queued;
    Queued = nullptr;
    StartTransition();
}

void TransitionCS::ReverseTransition()
{
    Goal = From->BlendGoal;
    Remaining = View->TransitionDuration * Progress;
    std::swap(From, To);
    Progress = 1.f - Progress;
}

PovCamCS::PovCamCS()
{
    PreviousPosition = {};
    AppRot = AppXZPos = AppYPos = 28.f;
    Car = nullptr;
    field_138 = field_13C = Pitch = 0;
    BlendTime = 1.2f;
    BlendGoal = 1;
    CameraFOV = 60.f;
    CameraNear = 3.f;
    CameraFar = 1600.f;
    ApproachOn = AppAppOn = 1;
    AppRotMin = AppPosMin = 0;
    AppApp = .7f;
    MinDist = 1.74f;
    MaxDist = 1.8f;
    LookAt = 0;
    OneShot = false;
    field_140 = 0;
    Offset = {0, 1.6f, .7f};
    POVJitterAmp = 0;
    Active = 1;
}

void PovCamCS::MakeActive()
{
    if (field_140)
        Car->Model.DashActivated();
    else
        Car->Model.Deactivate();
    if (Car->Trailer)
        Car->Trailer->Inst.ClearFlags(INST_FLAG_ACTIVE);
}

void PovCamCS::AfterLoad() { CameraNear = .1f; }

void PovCamCS::Reset()
{
    OneShot = true;
    PreviousPosition = CarMatrix->m3;
    field_138 = field_13C = 0;
}

PointCamCS::PointCamCS()
{
    MaximumSquared = 10000.f;
    Maximum = 100.f;
}

void PointCamCS::Init(mmCar* car)
{
    Car = car;
    CarMatrix = &Car->Sim.LCS.World;
    SetName(Car->Sim.GetNodeName());
}

void PointCamCS::Reset() { asNode::Reset(); }

void PointCamCS::MakeActive()
{
    Car->Model.Activate();
    if (Car->Trailer)
        Car->Trailer->Inst.SetFlags(INST_FLAG_ACTIVE);
}

void PointCamCS::SetPos(Vector3& pos) { Position = camera_.m3 = pos; }
void PointCamCS::SetVel(Vector3& vel) { Velocity = vel; }
void PointCamCS::SetAppRate(f32 value) { Rate = value; }
void PointCamCS::SetMaxDist(f32 value) { Maximum = value; MaximumSquared = value * value; }
void PointCamCS::SetMinDist(f32 value) { Minimum = value; MinimumSquared = value * value; }

AICamCS::AICamCS() : field_118(30.f), field_11C(1.5f) {}
void AICamCS::Init(mmCar* car) { Car = car; }
void AICamCS::Reset() { asNode::Reset(); }

PolarCamCS::PolarCamCS()
{
    PolarHeight = PolarAngle = 2.5f;
    PolarDistance = 7.f;
    PolarIncline = .25f;
    field_128 = 2.f;
    CameraNear = .1f;
}

void PolarCamCS::Init(mmCar* car)
{
    Car = car;
    CarMatrix = &Car->Sim.LCS.World;
    SetName(Car->Sim.GetNodeName());
}

void PolarCamCS::Reset() { asNode::Reset(); }

void PolarCamCS::MakeActive()
{
    Car->Model.Activate();
    if (Car->Trailer)
        Car->Trailer->Inst.SetFlags(INST_FLAG_ACTIVE);
}

PostCamCS::PostCamCS()
{
    PolarHeight = 1.f;
    PolarDistance = 7.f;
    PolarAngle = 88.3f;
    PolarIncline = .15f;
    field_128 = 2.f;
    BlendTime = 3.5f;
}

void PostCamCS::Init(mmCar* car)
{
    Car = car;
    CarMatrix = &Car->Sim.LCS.World;
}

void PostCamCS::Reset()
{
    field_128 = 2.5f;
    asNode::Reset();
}

TrackCamCS::TrackCamCS()
{
    Car = nullptr;
    OnGroundTime = InAirTime = 0;
    IsOnGround = true;
    field_184 = 0;
    SpinningReallyFast = false;
    MatrixTouched = true;
    SplineState3 = SplineState2 = SplineState1 = field_194 = 0;
    SharedData = arnew TrackCamData {};
    field_1A4 = field_19C = field_198 = field_22C = field_244 = field_240 = 0;
    field_1A0 = field_228 = SteerTarget = CarVelocity = CarSteering = 0;
    field_250 = field_25C = field_268 = {};
    camera_.Identity();
    BlendTime = 1.2f;
    BlendGoal = CameraNear = LookAt = 1.f;
    CameraFOV = 60.f;
    CameraFar = 1600.f;
    ApproachOn = AppAppOn = 1;
    AppRot = 30.f;
    AppXRot = 10.f;
    AppRotMin = .01f;
    AppPosMin = .25f;
    AppYPos = 5.f;
    AppApp = .7f;
    MinDist = 7.93f;
    MaxDist = 11.f;
    OneShot = false;
    Offset = {0, 1.9f, 7.7f};
    VerticalBreak = EnableSteer = 0;
    MinSpeed = 5.f;
    SteerMin = RearRate = FlipDelay = .5f;
    CollideType = 2;
    EnableMinMax = 1;
    MinAppXZPos = 1.8f;
    MaxAppXZPos = 12.f;
    MaxSpeed = 35.f;
    AppInc = 15.f;
    AppDec = 10.f;
    MinHardSteer = .8f;
    DriftDelay = .3f;
    VertOffset = .6f;
    SteerAmt = 3.5f;
    FrontRate = .55f;
}

TrackCamCS::~TrackCamCS() = default;

void TrackCamCS::MakeActive()
{
    Car->Model.Activate();
    Car->Model.DashDeactivated();
    if (Car->Trailer)
        Car->Trailer->Inst.SetFlags(INST_FLAG_ACTIVE);
}

void TrackCamCS::Reset()
{
    OneShot = true;
    camera_.Identity();
    camera_ = matrix_;
    field_184 = 0;
    MatrixTouched = false;
}

Spline::Spline()
{
    Count = InInterval = 0;
    BeforeTime = Start = Stop = AfterTime = 0;
}

i32 Spline::InRange()
{
    const auto time = Sim()->GetElapsed();
    const bool inside = time > Start && time < Stop;
    const bool result = inside || InInterval;
    InInterval = inside;
    return result;
}

void Spline::FixTimeStop()
{
    const auto time = Sim()->GetElapsed();
    if (time - Time > .3)
    {
        Time = time - Sim()->GetUpdateDelta();
        PreviousTime = Time - Sim()->GetUpdateDelta();
    }
}

void Spline::Update()
{
    FixTimeStop();
    PreviousTime = Time;
    Time = Sim()->GetElapsed();
    for (i32 i = 0; i < Count; ++i)
    {
        Older[i] = Previous[i];
        Previous[i] = Current[i];
    }
    asNode::Update();
}

i32 RestoreCityCam;

namespace {
void updateSteeringProfile(mmPlayer& p, mmInput& input, i32 config, f32 speed)
{
    const f32 user = input.UserSteeringSensitivity;
    if (p.SpeedSensitive == 2)
    {
        // The supplied code divides the clamped speed directly by the span.
        const f32 clamped = speed <= p.SpeedBaseLow ? p.SpeedBaseLow :
            (speed < p.SpeedBaseHi ? speed : p.SpeedBaseHi);
        const f32 amount = clamped / (p.SpeedBaseHi - p.SpeedBaseLow);
        auto blend = [amount](f32 low, f32 high) { return low + (high - low) * amount; };
        switch (static_cast<mmInputType>(config))
        {
            case mmInputType::Mouse:
                input.MouseSensitivity = user * blend(p.MouseSensitivityLow, p.MouseSensitivityHi);
                p.MouseSteerFilterLow2 = blend(p.MouseSteerFilterLow, p.MouseSteerFilterHi);
                break;
            case mmInputType::Joystick:
                p.field_4A5C = user * blend(p.JoySensitivityLow, p.JoySensitivityHi);
                p.field_4A58 = blend(p.JoySteerFilterLow, p.JoySteerFilterHi);
                p.field_4A44 = blend(p.JoySteerApproachOutLo, p.JoySteerApproachOutHi);
                p.field_4A38 = blend(p.JoySteerApproachInLo, p.JoySteerApproachInHi);
                break;
            case mmInputType::Keyboard:
            case mmInputType::Gamepad:
                input.DiscreteSteeringDeltaIn = blend(p.DiscreteSteeringDeltaInLo, p.DiscreteSteeringDeltaInHi);
                input.DiscreteSteeringDeltaOut = blend(p.DiscreteSteeringDeltaOutLo, p.DiscreteSteeringDeltaOutHi);
                input.SteeringExponent = blend(p.DiscreteSteeringFilterLo, p.DiscreteSteeringFilterHi);
                break;
            default:
                p.field_4A94 = user * blend(p.WheelSensitivityLow, p.WheelSensitivityHi);
                p.field_4A90 = blend(p.WheelSteerFilterLow, p.WheelSteerFilterHi);
                p.field_4A7C = blend(p.WheelSteerApproachOutLo, p.WheelSteerApproachOutHi);
                p.field_4A70 = blend(p.WheelSteerApproachInLo, p.WheelSteerApproachInHi);
                break;
        }
        return;
    }

    const bool high = p.SpeedSensitive != 0;
    input.MouseSensitivity = user * (high ? p.MouseSensitivityHi : p.MouseSensitivityLow);
    p.MouseSteerFilterLow2 = high ? p.MouseSteerFilterHi : p.MouseSteerFilterLow;
    p.field_4A5C = user * (high ? p.JoySensitivityHi : p.JoySensitivityLow);
    if (!high)
        p.JoySensitivityLow = p.field_4A5C;
    p.field_4A58 = high ? p.JoySteerFilterHi : p.JoySteerFilterLow;
    input.DiscreteSteeringDeltaIn = high ? p.DiscreteSteeringDeltaInHi : p.DiscreteSteeringDeltaInLo;
    input.DiscreteSteeringDeltaOut = high ? p.DiscreteSteeringDeltaOutHi : p.DiscreteSteeringDeltaOutLo;
    input.SteeringExponent = high ? p.DiscreteSteeringFilterHi : p.DiscreteSteeringFilterLo;
    p.field_4A44 = high ? p.JoySteerApproachOutHi : p.JoySteerApproachOutLo;
    p.field_4A38 = high ? p.JoySteerApproachInHi : p.JoySteerApproachInLo;
    p.field_4A94 = user * (high ? p.WheelSensitivityHi : p.WheelSensitivityLow);
    p.field_4A90 = high ? p.WheelSteerFilterHi : p.WheelSteerFilterLow;
    p.field_4A7C = high ? p.WheelSteerApproachOutHi : p.WheelSteerApproachOutLo;
    p.field_4A70 = high ? p.WheelSteerApproachInHi : p.WheelSteerApproachInLo;
}
}

void mmPlayer::UpdateHOG()
{
    auto& sim = Car.Sim;
    const auto& matrix = sim.ICS.Matrix;
    if (matrix.m1.y < .1 && sim.HasCollided && sim.Speed < HogSpeedLimit)
        HogTimer += Sim()->GetUpdateDelta();
    else
        HogTimer = 0;
    if (!(HogTimer > HogTimerLimit))
        return;

    auto position = matrix.m3;
    position.y += .5f;
    auto savedPosition = sim.ResetPosition;
    const f32 heading = sim.ResetRotation;
    sim.SetResetPos(position);
    sim.ResetRotation = std::atan2(matrix.m2.x, matrix.m2.z);
    const f32 damage = sim.CurrentDamage;
    const i32 score = Score;
    DontResetDamage = 1;
    Reset();
    sim.SetResetPos(savedPosition);
    sim.ResetRotation = heading;
    Score = score;
    sim.CurrentDamage = damage;
}

void mmPlayer::Update()
{
    auto& sim = Car.Sim;
    if (CullCity()->GetRoomFlags(Car.Model.ChainId) & 3)
        MMSTATE.AudFlags |= AudManager::GetEchoOnMask();
    else
        MMSTATE.AudFlags &= ~AudManager::GetEchoOnMask();
    updateSteeringProfile(*this, *GameInput(), InputConfiguration, sim.Speed);
    sim.HandBrake = GameInput()->GetHandBrake();
    if (ForceStop)
    {
        sim.Engine.Throttle = 0;
        sim.Brakes = 1.f;
        sim.Steering = -1.f;
    }
    if (sim.EnableDamage && sim.CurrentDamage > sim.MaxDamageScaled)
    {
        sim.Engine.Throttle = 0;
        sim.Steering = 0;
        sim.Brakes = 0;
    }
    PHYS.DeclareMover(&Car.Model, 1, 11);
    if (Car.Model.CarFlags & CAR_FLAG_TRAILER)
        PHYS.DeclareMover(&Car.Trailer->Inst, 1, 10);
    if (RainAudio)
        RainAudio->Update();
    UpdateHOG();
    if (RegenEnabled && !MMSTATE.DisableDamage)
        UpdateRegen();

    if (HitWaterTimer != 0.f && !InWater)
    {
        InWater = 1;
        if (Hud.IsDashActive())
            Hud.DashView.Deactivate();
        Car.Model.DashDeactivated();
        Car.Model.Activate();
        Vector3 position = ViewCS->Matrix.m3;
        position.y += 9.f;
        PointCam.SetPos(position);
        Vector3 velocity {};
        PointCam.SetVel(velocity);
        ViewCS->NewCam(&PointCam, 3, .8f, Callback {});
        InAutoCam = 1;
    }
    if (InPreRaceCam)
    {
        const auto* target = MMSTATE.DashView ? &DashCam : CarCams[MMSTATE.CameraIndex];
        const auto* current = ViewCS->CurrentCamera;
        if (current == target)
            InPreRaceCam = 0;
        else if (target == &DashCam)
        {
            if (current == &NearCam)
                ViewCS->NewCam(&PovCam, 1, .3f, Callback {});
            else if (current == &PovCam)
            {
                ViewCS->NewCam(&DashCam, 2, .3f, Callback {});
                if (HudMap.GetMode() != 2)
                    Hud.ActivateDash();
            }
        }
        else if (target == &PovCam && current == &NearCam)
            ViewCS->NewCam(&PovCam, 3, .5f, Callback {});
    }

    Speed = (sim.ICS.Matrix.m2 ^ sim.ICS.LinearVelocity) > 0 ? 0.f : sim.SpeedMPH;
    IsPlayerAutoCam = InPreRaceCam || InAutoCam;
    if (Car.Model.CarFlags & CAR_FLAG_LARGE)
    {
        if (CullCity()->GetRoomFlags(Car.Model.ChainId) & 3)
        {
            if (ViewCS->CurrentCamera == &FarCam || ViewCS->CurrentCamera == &NearCam)
            {
                ViewCS->NewCam(&IndCam, 3, 1.f, Callback {});
                RestoreCityCam = 1;
            }
        }
        else if (RestoreCityCam)
        {
            ViewCS->NewCam(CarCams[CamIndex], 3, 1.f, Callback {});
            RestoreCityCam = 0;
        }
    }
    asNode::Update();
}

void Matrix34::RotateFull(const Vector3& axis, f32 angle)
{
    if (!angle || std::isnan(angle))
        return;
    // RotateAbs supplies the engine's selected trigonometry and arbitrary
    // axis paths. Full rotation composes the translation row as well.
    Matrix34 rotation {};
    rotation.RotateAbs(axis, angle);
    Dot(*this, rotation);
}

void Matrix34::PolarView(f32 offz, f32 roty, f32 rotx, f32 rotz)
{
    Identity();
    m3.z += offz;
    RotateFull(ZAXIS, -rotz);
    RotateFull(XAXIS, -rotx);
    RotateFull(YAXIS, roty);
}

void Matrix34::PolarView(const Vector4& value)
{
    PolarView(value.x, value.y, value.z, value.w);
}

void Vector4::Lerp(f32 amount, const Vector4& a, const Vector4& b)
{
    *this = a * (1.f - amount) + b * amount;
}

namespace {
constexpr f32 cameraPi = 3.1415927f;

f32 easeCamera(f32 progress, i16 mode)
{
    const double t = std::clamp(progress, 0.f, 1.f);
    switch (mode)
    {
        case 1: return f32(std::cos(cameraPi - t * -cameraPi * .5) + 1.);
        case 2: return f32(1. - (std::cos((t + 1.) * cameraPi * .5) + 1.));
        case 3: return f32((std::cos((t + 1.) * cameraPi) + 1.) * .5);
        default: return progress;
    }
}

f32 wrapCameraAngle(f32 from, f32 to)
{
    if (from - to > cameraPi)
        to += 2.f * cameraPi;
    if (from - to < -cameraPi)
        to -= 2.f * cameraPi;
    return to;
}
}

void TransitionCS::Update()
{
    if (!From)
    {
        if (To)
        {
            Warningf("DAC - TRANSITION FROM NULL CAMCS!!!");
            View->SetCurrentCam(To);
        }
        else
            Errorf("DAC - TRANSITION FROM/TO NULL CAMCS's!!!");
        return;
    }
    if (!To)
    {
        Errorf("DAC - TRANSITION TO NULL CAMCS!!!");
        View->SetCurrentCam(From);
        return;
    }

    From->Update();
    To->Update();
    Remaining -= Sim()->GetUpdateDelta();
    if (Remaining <= 0 && Goal == 1.f)
    {
        if (Queued)
        {
            View->TransitionMode = 2;
            StartNextTransition();
        }
        else
        {
            View->SetCurrentCam(To);
            if (To->Active)
                To->MakeActive();
        }
        View->TransitionCallback.Call();
        return;
    }

    if (Progress < Goal)
    {
        const f32 duration = View->TransitionDuration;
        const f32 time = Remaining <= 0 ? 0 : std::min(Remaining, duration);
        Progress = 1.f - Goal * (duration == 0 ? 1.f : time / duration);
        CameraFOV = From->CameraFOV + (To->CameraFOV - From->CameraFOV) * Progress;
        CameraNear = From->CameraNear + (To->CameraNear - From->CameraNear) * Progress;
        CameraFar = agiRQ.FarClip;
        if (!View->WideFov)
            View->Camera->SetView(CameraFOV * 0.0174532924f, 1.25f, CameraNear, CameraFar);
    }
    Progress = easeCamera(Progress, View->TransitionMode);
    Matrix34 a = From->camera_;
    Matrix34 b = To->camera_;
    const f32 ra = a.m3.Dist(CarMatrix->m3);
    const f32 rb = b.m3.Dist(CarMatrix->m3);
    const Vector3 originA = a.m3 - a.m2 * ra;
    const Vector3 originB = b.m3 - b.m2 * rb;
    a.m3 = {};
    b.m3 = {};
    const auto angles = a.GetEulers("zxy");
    auto destination = b.GetEulers("zxy");
    destination.x = wrapCameraAngle(angles.x, destination.x);
    destination.y = wrapCameraAngle(angles.y, destination.y);
    destination.z = wrapCameraAngle(angles.z, destination.z);
    Vector4 polar;
    polar.Lerp(Progress, {ra, angles.y, -angles.x, -angles.z},
                         {rb, destination.y, -destination.x, -destination.z});
    camera_.Identity();
    camera_.PolarView(polar);
    camera_.m3 += originA + (originB - originA) * Progress;
    mmIntersection segment;
    segment.InitSegment(CarMatrix->m3, camera_.m3, nullptr, 2, 0);
}

void AppCamCS::ApproachIt()
{
    if (ApproachOn && !OneShot)
        UpdateApproach();
    else
        camera_ = matrix_;
}

void PostCamCS::MakeActive()
{
    Reset();
    Car->Model.Activate();
    if (Car->Trailer)
        Car->Trailer->Inst.SetFlags(INST_FLAG_ACTIVE);
    PolarDistance = std::max(7.f, Car->Sim.Dimensions.z + 1.f);
    PolarAngle = f32(std::atan2(double(CarMatrix->m2.x), double(CarMatrix->m2.z)) + 3.3415927410125734);
}

namespace {
void clipCameraPosition(const Vector3& origin, Vector3& position)
{
    mmIntersection segment;
    segment.InitSegment(origin, position, nullptr, 2, 0);
    if (PHYS.Collide(&segment, 1, 0.f, 0.f))
        position = segment.Position;
}
}

void PostCamCS::Update()
{
    PolarAngle = f32(std::atan2(double(CarMatrix->m2.x), double(CarMatrix->m2.z)) - .2 + cameraPi);
    IsViewCSInTransition();
    field_128 = std::max(0.f, field_128 - Sim()->GetUpdateDelta() * .75f);
    matrix_.PolarView(PolarDistance, PolarAngle, PolarIncline, 0.f);
    if (CarMatrix)
        matrix_.m3 += CarMatrix->m3;
    matrix_.m3.y += PolarHeight;
    ApproachIt();
    clipCameraPosition(CarMatrix->m3, camera_.m3);
}

extern bool EnablePolarCamCollision;

void PolarCamCS::Update()
{
    const auto* keys = eqEventHandler::SuperQ->key_states_;
    const auto step = Sim()->GetUpdateDelta() * field_128;
    if (keys[EQ_KEY_DELETE]) PolarAngle -= step;
    if (keys[EQ_KEY_NEXT]) PolarAngle += step;
    if (keys[EQ_KEY_END]) PolarIncline -= step;
    if (keys[EQ_KEY_HOME]) PolarIncline += step;
    if (keys[EQ_KEY_PRIOR]) PolarDistance -= step * 5;
    if (keys[EQ_KEY_INSERT]) PolarDistance += step * 5;
    const auto pan = GameInput()->GetCamPan();
    if (pan == .5f) PolarIncline -= step;
    if (pan == 1.f) PolarIncline += step;
    if (!field_12C)
    {
        if (pan == .75f) PolarAngle += step;
        if (pan == .25f) PolarAngle -= step;
    }
    else
    {
        if (pan == .75f) PolarDistance += step * 5;
        if (pan == .25f) PolarDistance -= step * 5;
    }
    PolarIncline = std::clamp(PolarIncline, 0.f, cameraPi);
    PolarDistance = std::clamp(PolarDistance, Car->Sim.Dimensions.z + 2.5f, std::numeric_limits<f32>::infinity());
    const f32 azimuth = field_12C ? atan2f_fast(CarMatrix->m2.x, CarMatrix->m2.z) : PolarAngle;
    camera_.PolarView(PolarDistance, azimuth, PolarIncline, 0.f);
    if (CarMatrix)
        camera_.m3 += CarMatrix->m3;
    camera_.m3.y = std::clamp(camera_.m3.y + PolarHeight, -1000.f, 250.f);
    if (EnablePolarCamCollision)
        clipCameraPosition(CarMatrix->m3, camera_.m3);
}

namespace {
// The original free camera keeps one ground clearance (flt_649844) between frames.
f32 freeCameraHeight = 10.f;

mmPolygon* groundAt(const Vector3& position)
{
    Vector3 top = position, bottom = position;
    top.y = 1500.f;
    bottom.y = -5.f;
    mmIntersection segment;
    segment.InitSegment(top, bottom, nullptr, 2, 0);
    PHYS.Collide(&segment, 1, 0.f, 0.f);
    return segment.HitPoly;
}
}

void AICamCS::MakeActive()
{
    camera_ = *CullCity()->Camera->GetCameraMatrix();
    const auto& position = camera_.m3;
    if (auto* surface = groundAt(position))
    {
        const Vector3 ground {position.x, surface->GetPlaneY(position.x, position.z), position.z};
        freeCameraHeight = ground.Dist(position);
    }
}

void AICamCS::Update()
{
    const auto* keys = eqEventHandler::SuperQ->key_states_;
    const bool strafe = keys[EQ_KEY_RCONTROL] || keys[EQ_KEY_RMENU];
    auto dt = Sim()->GetUpdateDelta();
    if (keys[EQ_KEY_LSHIFT] || keys[EQ_KEY_RSHIFT])
        dt *= 10.f;
    const auto move = field_118 * dt;
    const auto turn = field_11C * dt;
    auto& pos = camera_.m3;
    if (strafe)
    {
        if (keys[EQ_KEY_RIGHT]) pos += camera_.m0 * move;
        if (keys[EQ_KEY_LEFT]) pos -= camera_.m0 * move;
        if (keys[EQ_KEY_UP]) freeCameraHeight += dt;
        if (keys[EQ_KEY_DOWN]) freeCameraHeight -= dt;
    }
    else
    {
        if (keys[EQ_KEY_RIGHT]) camera_.Rotate(YAXIS, -turn);
        if (keys[EQ_KEY_LEFT]) camera_.Rotate(YAXIS, turn);
        if (keys[EQ_KEY_UP]) pos -= camera_.m2 * move;
        if (keys[EQ_KEY_DOWN]) pos += camera_.m2 * move;
    }
    if (keys[EQ_KEY_INSERT]) camera_.Rotate(camera_.m0, -turn);
    if (keys[EQ_KEY_DELETE]) camera_.Rotate(camera_.m0, turn);
    if (auto* surface = groundAt(pos))
        pos.y = surface->GetPlaneY(pos.x, pos.z) + freeCameraHeight;
}

void PovCamCS::Update()
{
    UpdatePOV();
    if (OneShot)
        OneShot = false;
}

void PovCamCS::UpdatePOV()
{
    Matrix34 basis = *CarMatrix;
    basis.m0 *= basis.m0.InvMag();
    basis.m1 *= basis.m1.InvMag();
    basis.m2 *= basis.m2.InvMag();
    matrix_.Identity();
    matrix_.m3 = Offset;
    matrix_.Dot(matrix_, basis);
    matrix_.Rotate(matrix_.m0, Pitch);
    const f32 pan = GameInput()->GetCamPan() * (2.f * cameraPi);
    if (pan > 0)
        matrix_.Rotate(matrix_.m1, pan);
    auto& sim = Car->Sim;
    if (sim.OnGround() && !Sim()->IsPaused())
    {
        const f32 angularTravel = std::fabs(sim.FrontLeft.RotationSpeed) * Sim()->GetUpdateDelta();
        const f32 mix = std::clamp((angularTravel - 1.57079637f) * .318309873f, 0.f, 1.f);
        matrix_.Rotate(matrix_.m0 + matrix_.m2, f32((double(frand()) - .5) * sim.Damage * mix * .03));
        const double amplitude = (Car->Model.CarFlags & CAR_FLAG_6_WHEELS) ? .005 : .008;
        matrix_.Rotate(matrix_.m0 + matrix_.m2,
            f32(std::sin(double(sim.FrontLeft.Rotation)) * sim.Damage * (1.f - mix) * amplitude));
    }
    ApproachIt();
}

void PointCamCS::Update()
{
    if (Velocity.Mag2() != 0.f)
    {
        camera_.m3 += Velocity * Sim()->GetUpdateDelta();
        Velocity -= (Velocity * Sim()->GetUpdateDelta()) * .5f;
    }
    const auto& target = Car->Sim.LCS.World.m3;
    camera_.LookAt(camera_.m3, target);
    const f32 squared = (camera_.m3 - target).Mag2();
    if (squared > MaximumSquared)
    {
        camera_.m3 -= camera_.m2 * (std::sqrt(squared) - Maximum);
        camera_.m3.y = Position.y;
    }
    else if (squared < MinimumSquared)
        camera_.m3 -= camera_.m2 * (std::sqrt(squared) - Minimum);
}

void TrackCamCS::Update()
{
    const Matrix34 previous = camera_;
    UpdateCar();
    UpdateHill();
    UpdateTrack();
    UpdateSwing();
    PreApproach();
    ApproachIt();
    if (EnableMinMax)
        MinMax(previous);
    if (CollideType)
        Collide(previous.m3);
    if (OneShot)
        OneShot = false;
    TrackSpline.Update();
    if (MatrixTouched)
    {
        MatrixTouched = false;
        camera_ = matrix_;
    }
}

void TrackCamCS::UpdateCar()
{
    auto& sim = Car->Sim;
    CarSteering = sim.Steering;
    CarVelocity = sim.ICS.LinearVelocity.Mag();
    const auto up = CarMatrix->m1 * CarMatrix->m1.InvMag();
    const auto dt = Sim()->GetUpdateDelta();
    if ((up.y < .35f && VerticalBreak == 1) || VerticalBreak == 2)
    {
        IsOnGround = false;
        SpinningReallyFast = true;
        return;
    }
    const f32 momentum = sim.ICS.AngularMomentum.Mag2();
    const int grounded = int(bool(sim.FrontLeft.OnGround)) + int(bool(sim.FrontRight.OnGround)) +
        int(bool(sim.BackLeft.OnGround)) + int(bool(sim.BackRight.OnGround));
    if (grounded > 2)
    {
        OnGroundTime += dt;
        if (OnGroundTime > .1f)
        {
            IsOnGround = true;
            InAirTime = 0;
        }
    }
    else
    {
        InAirTime += dt;
        if (InAirTime > .1f)
        {
            IsOnGround = false;
            OnGroundTime = 0;
        }
    }
    SpinningReallyFast = momentum > 225000000.f && !IsOnGround;
}

void mmPlayer::SetPostRaceCam()
{
    if (Hud.IsDashActive())
    {
        Car.Model.DashDeactivated();
        Car.Model.Activate();
        Hud.DashView.Deactivate();
    }
    Car.Model.Activate();
    FarCam.Update();
    Vector3 position = FarCam.camera_.m3;
    position.y += 3.5f;
    PointCam.SetPos(position);
    Vector3 velocity {};
    PointCam.SetVel(velocity);
    PointCam.SetMaxDist(25.f);
    PointCam.SetMinDist(5.f);
    PointCam.SetAppRate(5.f);
    ViewCS->NewCam(&PointCam, 3, .8f, Callback {});
    PostCam.MakeActive();
    InAutoCam = 1;
}

i32 mmPlayer::IsMaxDamaged()
{
    return Car.Sim.MaxDamageScaled < Car.Sim.CurrentDamage;
}

void mmPlayer::SetCamInterest(asInertialCS* interest)
{
    auto* target = interest ? &interest->Matrix : &Car.Sim.ICS.Matrix;
    PovCam.CarMatrix = NearCam.CarMatrix = FarCam.CarMatrix = target;
    field_30 = interest != nullptr;
}

i32 AppCamCS::DApproach(f32& value, f32 target, f32 minimum, f32 maximum, f32& last, f32 step)
{
    const f32 delta = target - value;
    const f32 magnitude = std::fabs(delta);
    f32 rate = magnitude;
    if (minimum != 0.f && magnitude <= minimum)
        rate = magnitude * magnitude / minimum;
    if (maximum != 0.f && magnitude > maximum)
        rate = maximum;
    if (AppAppOn)
    {
        last += (rate - last) * AppApp;
        if ((last < 0.f && rate > 0.f) || (last > 0.f && rate < 0.f))
            last = 0.f;
        rate = last;
    }
    const f32 change = rate * step;
    if (magnitude <= change)
    {
        value = target;
        return 1;
    }
    value += delta < 0.f ? -change : change;
    return 0;
}

void AppCamCS::UpdateMaxDist()
{
    if (MinDist > MaxDist || camera_.m3 == field_F0)
        return;
    auto displacement = camera_.m3 - field_F0;
    if (displacement.Mag2() > MaxDist * MaxDist)
    {
        displacement.Scale(displacement, displacement.InvMag());
        camera_.m3 = field_F0 + displacement * MaxDist;
    }
    displacement = camera_.m3 - field_F0;
    if (displacement.Mag2() < MinDist * MinDist)
        camera_.m3 = field_F0 + (displacement * displacement.InvMag()) * MinDist;
}

void AppCamCS::UpdateApproach()
{
    const f32 dt = Sim()->GetUpdateDelta();
    field_F0.Dot(TrackTo, *CarMatrix);
    DApproach(camera_.m3.x, matrix_.m3.x, AppPosMin, 0, field_108.x, AppXZPos * dt);
    DApproach(camera_.m3.y, matrix_.m3.y, AppPosMin, 0, field_108.y, AppYPos * dt);
    DApproach(camera_.m3.z, matrix_.m3.z, AppPosMin, 0, field_108.z, AppXZPos * dt);
    if (MaxDist != 0.f)
        UpdateMaxDist();

    Matrix34 current = camera_, target = matrix_;
    current.m3 = target.m3 = ORIGIN;
    Vector3 angles = current.GetEulers("zxy");
    auto wrap = [](f32 value, f32 desired) {
        if (value > cameraPi * .5f && desired < -cameraPi * .5f)
            desired += 2 * cameraPi;
        if (value < -cameraPi * .5f && desired > cameraPi * .5f)
            desired -= 2 * cameraPi;
        return desired;
    };
    auto aligned = [&](const Vector3& v) {
        return Vector3 {wrap(angles.x, v.x), wrap(angles.y, v.y), wrap(angles.z, v.z)};
    };
    auto desired = aligned(target.GetEulers("zxy"));
    if (LookAt != 0.f)
    {
        Matrix34 look = camera_;
        Vector3 focus = field_F0;
        focus.y += LookAbove;
        look.LookAt(camera_.m3, focus);
        look.m3 = ORIGIN;
        desired = aligned(look.GetEulers("zxy")) * LookAt + desired * (1.f - LookAt);
    }
    const f32 pitch = AppXRot != 0.f ? AppXRot : AppRot;
    DApproach(angles.z, desired.z, AppRotMin, 0, field_FC.z, AppRot * dt);
    DApproach(angles.x, desired.x, AppRotMin, 0, field_FC.x, pitch * dt);
    DApproach(angles.y, desired.y, AppRotMin, 0, field_FC.y, AppRot * dt);
    current.FromEulers(angles, "zxy");
    camera_.m0 = current.m0;
    camera_.m1 = current.m1;
    camera_.m2 = current.m2;
}

namespace {
f32 cameraFraction(f32 value, f32 minimum, f32 maximum)
{
    if (minimum == maximum)
        return 1.f;
    const f32 limited = value <= minimum ? minimum : (value < maximum ? value : maximum);
    return (limited - minimum) / (maximum - minimum);
}
}

void Spline::SetValue(f32* values)
{
    if (!Count)
        Errorf("Spline::SetValue()- Not Initialized");
    for (i32 i = 0; i < Count; ++i)
    {
        Current[i] = values[i];
        Previous[i] = Current[i];
        Older[i] = Previous[i];
    }
    BeforeTime = PreviousTime;
    Start = Time;
    Stop = AfterTime = Sim()->GetElapsed();
}

void Spline::SetGoal(f32* goal, f32 duration)
{
    if (!Count)
        Errorf("Spline::SetGoal()- Not Initialized");
    FixTimeStop();
    for (i32 i = 0; i < Count; ++i)
    {
        Before[i] = Older[i];
        Initial[i] = Previous[i];
        After[i] = goal[i];
        Final[i] = After[i];
    }
    BeforeTime = PreviousTime;
    Start = Time;
    Stop = Sim()->GetElapsed() + (duration == 0.f ? DefaultDuration : duration);
    AfterTime = Stop + (Time - PreviousTime);
    if (Start == Stop)
    {
        Errorf("Spline::SetGoal()- DeltaTime==0");
        SetValue(goal);
        return;
    }
    CalcCoeff();
}

void Spline::CalcCoeff()
{
    const auto span = std::max(.0001f, Stop - Start);
    const auto square = span * span;
    const auto cube = square * span;
    for (i32 i = 0; i < Count; ++i)
    {
        const f32 v0 = (Initial[i] - Before[i]) / std::max(.0001f, std::fabs(Start - BeforeTime));
        const f32 v1 = (After[i] - Final[i]) / std::max(.0001f, std::fabs(AfterTime - Stop));
        const f32 delta = Final[i] - Initial[i];
        Coeff0[i] = Initial[i];
        Coeff1[i] = v0;
        Coeff2[i] = f32(3. * delta / square - (2. * v0 + v1) / span);
        Coeff3[i] = (v1 + v0) / square - (2.f * delta) / cube;
    }
}

void Spline::Solve(f32 time)
{
    if (time == 0.f)
        time = Sim()->GetElapsed();
    for (i32 i = 0; i < Count; ++i)
    {
        f32 cubic = 0;
        if (CubicWeight != 0.f)
        {
            const f32 t = std::min(std::max(.0001f, time - Start), Stop - Start);
            cubic = ((Coeff3[i] * t + Coeff2[i]) * t + Coeff1[i]) * t + Coeff0[i];
            if (CubicWeight == 1.f)
            {
                Current[i] = cubic;
                continue;
            }
        }
        const auto linear = Initial[i] + (Final[i] - Initial[i]) * cameraFraction(time, Start, Stop);
        Current[i] = CubicWeight == 0.f ? linear : cubic - (linear - cubic) * (CubicWeight - 1.f);
    }
}

void TrackCamCS::UpdateTrack()
{
    if (!CarMatrix)
        return;
    const auto dt = Sim()->GetUpdateDelta();
    if (SplineState1 == 1)
    {
        camera_ = matrix_;
        SplineState1 = 2;
    }
    if (SplineState3 == 2)
    {
        camera_ = matrix_;
        SplineState3 = 3;
    }
    if (OneShot == 2)
    {
        SharedData->field_10 = 0;
        SharedData->field_C = SharedData->YRot = SharedData->ApproachAmount = 0;
        f32 zeros[4] {};
        TrackSpline.SetValue(zeros);
        OneShot = 1;
    }
    if (TrackSpline.TestNodeFlag(NODE_FLAG_ACTIVE) && TrackSpline.InRange())
        TrackSpline.Solve(0);
    else
        SplineState1 = 0;

    field_F0.Dot(TrackTo, *CarMatrix);
    const auto motion = field_F0 - field_268;
    field_268 = field_F0;
    Vector3 next;
    const bool reverse = SplineState3 == 1;
    if (!reverse && ((!IsOnGround && (SpinningReallyFast || field_184)) || SpinningReallyFast == 2))
    {
        SpinningReallyFast = field_184 = 1;
        next = field_25C + motion;
    }
    else
    {
        if (!reverse)
            field_184 = 0;
        Vector3 facing {CarMatrix->m2.x, 0, CarMatrix->m2.z};
        if (reverse)
            facing *= -1.f;
        facing.Scale(facing, facing.InvMag());
        Vector3 side = YAXIS % facing;
        side.Scale(side, side.InvMag());
        next = field_F0 + side * Offset.x + facing * std::max(Offset.z, .01f);
        next.y += Offset.y;
    }
    field_F0.y += .4f;
    field_250 = field_25C = next;
    LookAbove = f32((Offset.y - .8) * VertOffset);
    matrix_.LookAt(field_250, field_F0);
    if (SplineState1 != 2)
        UpdateHill();

    const f32 radial = SharedData->ApproachAmount;
    f32 yaw = SharedData->YRot;
    if (EnableSteer)
    {
        auto approach = [&](f32 target, f32 amount) {
            const auto delta = target - SteerTarget;
            if (std::fabs(delta) <= amount)
                SteerTarget = target;
            else
                SteerTarget += delta < 0 ? -amount : amount;
        };
        if (field_228 >= DriftDelay)
            approach(0, dt * 1.2f);
        const f32 speed = cameraFraction(CarVelocity, MinSpeed, MaxSpeed);
        const f32 steering = cameraFraction(std::fabs(CarSteering), SteerMin, 1);
        approach(SteerAmt * CarSteering * steering * speed, dt * .8f);
        yaw += SteerTarget;
    }
    const f32 pitch = field_1A0 + SharedData->field_C;
    if (radial != 0 || yaw != 0 || pitch != 0)
    {
        matrix_.m3 -= field_F0;
        if (pitch != 0)
            matrix_.RotateFull(YAXIS % matrix_.m2, -pitch);
        if (yaw != 0)
            matrix_.RotateFull(YAXIS, yaw);
        matrix_.m3 += field_F0;
        if (radial != 0)
            matrix_.m3 += (matrix_.m3 - field_F0) * radial;
    }
    Vector3 look = field_F0;
    look.y += LookAbove;
    matrix_.LookAt(matrix_.m3, look);
}

void TrackCamCS::UpdateSwing()
{
    Matrix34 current = camera_, target = matrix_;
    current.m3 = target.m3 = ORIGIN;
    const bool reverse = SplineState3 == 1;
    if (reverse || (SplineState2 && !SplineState1))
    {
        Vector4 a, b;
        Vector3 start, end;
        target.GetPolar(&b, &end, (target.m3 - field_F0).Mag());
        current.GetPolar(&a, &start, (current.m3 - field_F0).Mag());
        const auto delta = a - b;
        f32 values[4] {delta.x, delta.y, delta.z, delta.w};
        const auto saved = camera_;
        if (values[1] > cameraPi)
            values[1] -= cameraPi * 2.f;
        if (values[1] < -cameraPi)
            values[1] += cameraPi * 2.f;
        TrackSpline.SetValue(values);
        SwingToRear();
        if (reverse)
            SplineState3 = 2;
        else
        {
            SplineState1 = 1;
            SplineState2 = 0;
        }
        UpdateTrack();
        camera_ = saved;
        if (reverse)
            return;
    }
    if (SplineState1 == 2)
        SplineState1 = 0;
}

void TrackCamCS::SwingToRear()
{
    Rear(std::max(std::fabs(SharedData->YRot), std::fabs(SharedData->field_C) + .2f) * .6f);
    SharedData->field_0 = SharedData->field_14 = 0;
}

void TrackCamCS::Rear(f32 duration)
{
    f32 zeros[4] {};
    if (duration < .000001f)
        TrackSpline.SetValue(zeros);
    else
        TrackSpline.SetGoal(zeros, duration);
}

void TrackCamCS::MinMax(Matrix34 previous)
{
    auto& pos = camera_.m3;
    const Vector3 mid {pos.x, previous.m3.y, pos.z};
    const Vector3 top {pos.x, previous.m3.y + 5.f, pos.z};
    const Vector3 bottom {pos.x, previous.m3.y - 5.f, pos.z};
    Intersection.InitSegment(mid, top, nullptr, 4, 0);
    const bool ceiling = PHYS.Collide(&Intersection, 1, 0, 0) && Intersection.Normal.y < .7f;
    const f32 high = ceiling ? Intersection.Position.y - .5f : mid.y;
    Intersection.InitSegment({pos.x, high, pos.z}, bottom, nullptr, 4, 0);
    const bool floor = PHYS.Collide(&Intersection, 1, 0, 0) && Intersection.Normal.y > .7f;
    const f32 low = floor ? Intersection.Position.y + .5f : mid.y;
    if (ceiling && floor && high < low)
        return;
    if (ceiling && pos.y > high)
        pos.y = high;
    if (floor && pos.y < low)
        pos.y = low;
}

void TrackCamCS::Collide(Vector3 previous)
{
    if (CollideType != 2)
        return;
    auto& pos = camera_.m3;
    auto direction = pos - field_F0;
    direction.Scale(direction, direction.InvMag());
    Intersection.InitSegment(field_F0, pos + direction, nullptr, 4, 0);
    const f32 dt = Sim()->GetUpdateDelta();
    if (PHYS.Collide(&Intersection, 1, 0.f, 0.f))
    {
        field_240 = 1;
        field_248 = (field_F0 - pos).Mag2();
        const auto distance = (field_F0 - (Intersection.Position - direction)).Mag2();
        const bool close = distance < 50.f;
        const auto target = Intersection.Position - direction * (close ? distance * .02f : 1.f);
        if (OneShot)
            previous = target;
        else
            previous.Approach(target, close ? MaxDist : MinDist, dt * 15.f, nullptr);
        pos = previous;
        field_24C = (field_F0 - pos).Mag2();
        LookAbove *= field_24C / field_248;
    }
    else if (field_240)
    {
        if (field_24C < field_248 && !OneShot)
        {
            field_24C = std::min(field_248, field_24C + dt * 30.f);
            pos = field_F0 + direction * (invsqrtf_fast(field_24C) * field_24C);
        }
        else
            field_240 = 0;
    }
}

i32 Vector3::Approach(const Vector3& target, f32 rate, f32 dt, f32* carry)
{
    const auto delta = target - *this;
    const auto squared = delta.Mag2();
    if (squared <= .0001f)
    {
        *this = target;
        if (carry)
            *carry = dt * rate;
        return 1;
    }
    const f32 amount = dt * rate + (carry ? *carry : 0.f);
    if (amount * amount < squared)
    {
        const auto scale = MathSpeed ? invsqrtf_fast(squared) * amount : amount / std::sqrt(squared);
        *this += delta * scale;
        if (carry)
            *carry = 0.f;
    }
    else
    {
        *this = target;
        if (!MathSpeed && carry)
            *carry = amount - std::sqrt(squared);
    }
    return 0;
}

void Matrix34::LookAt(const Vector3& eye, const Vector3& target)
{
    m3 = eye;
    m2 = eye - target;
    m2 *= m2.InvMag();
    m0 = YAXIS % m2;
    m0 *= m0.InvMag();
    m1 = m2 % m0;
    m1 *= m1.InvMag();
}

void Matrix34::GetLookAt(Vector3* eye, Vector3* focus, f32 distance) const
{
    *eye = m3;
    *focus = m3 - m2 * distance;
}

void Matrix34::GetPolar(Vector4* polar, Vector3* origin, f32 distance) const
{
    Vector3 eye, focus;
    GetLookAt(&eye, &focus, distance);
    eye.GetPolar(focus, polar, origin);
}

void Vector3::GetPolar(const Vector3& focus, Vector4* polar, Vector3* origin) const
{
    const auto delta = *this - focus;
    const f32 yaw = atan2f_fast(delta.x, delta.z);
    const auto distance = std::fabs(Dist(focus));
    const f32 horizontal2 = delta.x * delta.x + delta.z * delta.z;
    f32 pitch;
    if (!MathSpeed)
        pitch = f32(std::acos(std::sqrt(double(horizontal2)) / distance));
    else
    {
        const f32 horizontal = MathSpeed == 1 ? invsqrtf_fast(horizontal2) * horizontal2 : sqrtf_faster(horizontal2);
        pitch = asintable[4096] - asinf_fast(horizontal / distance);
    }
    *polar = {distance, yaw, pitch, 0.f};
    *origin = focus;
}

f32 TRIGMATH_ATANTABLE[401] {
    @ATAN@
};

f32 atanf_fast_large_values(f32 value)
{
    return (value > 0 ? cameraPi * .5f : -cameraPi * .5f) - 1.f / value;
}

f32 atanf_fast(f32 value)
{
    const auto scaled = std::fabs(double(value)) * 20.;
    if (!(scaled < 400.))
        return atanf_fast_large_values(value);
    const auto index = static_cast<i32>(scaled);
    const double start = TRIGMATH_ATANTABLE[index];
    const auto result = start + (TRIGMATH_ATANTABLE[index + 1] - start) * (f32(scaled) - index);
    return value < 0.f ? -f32(result) : f32(result);
}

f32 atanf_faster(f32 value)
{
    const auto scaled = std::fabs(double(value)) * 20.;
    if (!(scaled < 401.))
        return atanf_fast_large_values(value);
    const auto result = TRIGMATH_ATANTABLE[static_cast<i32>(scaled)];
    return value < 0.f ? -result : result;
}

namespace {
f32 tableAngle(f32 y, f32 x, f32 (*atanFn)(f32))
{
    if (y == 0.f)
        return x > 0 ? 0.f : cameraPi;
    const auto angle = atanFn(y / x);
    if (x < 0.f)
        return y < 0.f ? angle - cameraPi : angle + cameraPi;
    return angle;
}
}

f32 atan2f_fast(f32 y, f32 x) { return tableAngle(y, x, atanf_fast); }
f32 atan2f_faster(f32 y, f32 x) { return tableAngle(y, x, atanf_faster); }

f32 asinf_fast(f32 value)
{
    const auto scaled = value * 4096.f;
    if (!(std::fabs(scaled) < 4300.f))
        return std::numeric_limits<f32>::quiet_NaN();
    const auto index = static_cast<i32>(scaled);
    return index < 0 ? -asintable[-index] : asintable[index];
}

f32 ASinf(f32 value)
{
    if (value < -1.f)
        return -cameraPi * .5f;
    if (value > 1.f)
        return cameraPi * .5f;
    return MathSpeed ? asinf_fast(value) : std::asin(value);
}

f32 ATan2f(f32 y, f32 x)
{
    if (x == 0 && y == 0)
        return 0.f;
    if (!MathSpeed)
        return std::atan2(y, x);
    return MathSpeed == 1 ? atan2f_fast(y, x) : atan2f_faster(y, x);
}

Vector3 Matrix34::GetEulers(const char* order) const
{
    const auto a = order[0], b = order[1], c = order[2];
    if (a == 'x' && b == 'y' && c == 'z')
        return {ATan2f(m1.z, m2.z), ASinf(-m0.z), ATan2f(m0.y, m0.x)};
    if (a == 'x' && b == 'z' && c == 'y')
        return {ATan2f(-m2.y, m1.y), ATan2f(-m0.z, m0.x), ASinf(m0.y)};
    if (a == 'y' && b == 'x' && c == 'z')
        return {ASinf(m1.z), ATan2f(-m0.z, m2.z), ATan2f(-m1.x, m1.y)};
    if (a == 'y' && b == 'z' && c == 'x')
        return {ATan2f(m1.z, m1.y), ATan2f(m2.x, m0.x), ASinf(-m1.x)};
    if (a == 'z' && b == 'x' && c == 'y')
        return {ASinf(-m2.y), ATan2f(m2.x, m2.z), ATan2f(m0.y, m1.y)};
    if (a == 'z' && b == 'y' && c == 'x')
        return {ATan2f(-m2.y, m2.z), ASinf(m2.x), ATan2f(-m1.x, m0.x)};
    Warningf("Matrix34::GetEulers() - order variable is invalid");
    return {};
}

Vector3 Matrix34::GetEulers() const { return GetEulers("xyz"); }

void Matrix34::FromEulers(const Vector3& angles, const char* order)
{
    // The six branches are products of the ordered axis rotation matrices.
    const int a = order[0] - 'x', b = order[1] - 'x', c = order[2] - 'x';
    if (a < 0 || b < 0 || c < 0 || a > 2 || b > 2 || c > 2 || a == b || a == c || b == c)
    {
        Warningf("Matrix34::GetEulers() - order variable is invalid");
        return;
    }
    const Vector3* axes[] {&XAXIS, &YAXIS, &ZAXIS};
    const f32 radians[] {angles.x, angles.y, angles.z};
    RotateAbs(*axes[a], radians[a]);
    Rotate(*axes[b], radians[b]);
    Rotate(*axes[c], radians[c]);
}

void Matrix34::FromEulers(const Vector3& angles) { FromEulers(angles, "xyz"); }
"""
