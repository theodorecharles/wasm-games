"""Player and camera control flow from the supplied Open1560 1560 assembly.

Native build offsets differ after development members are removed. Use the
named fields in player.h and the view fields checked by the physics unit.
The host owns simulation, camera, dashboard, and audio methods.
"""

from hashlib import sha256


SOURCES = ("mmgame/player.cpp",)


def _replace_padding(original, anchor, fields):
    if original.count(anchor) != 1:
        raise ValueError(f"Unexpected Open1560 camera layout at {anchor!r}")
    return original.replace(anchor, fields)


def _polar(original):
    return _replace_padding(original, "    u8 gap118[0x18];", """\
    f32 PolarHeight;
    f32 PolarDistance;
    f32 PolarAngle;
    f32 PolarIncline;
    f32 field_128;
    i32 field_12C;""")


def _pov(original):
    return _replace_padding(original, "    u8 gap124[0x20];", """\
    friend class mmPlayer;
    f32 POVJitterAmp;
    Vector3 PreviousPosition;
    f32 Pitch;
    f32 field_138;
    f32 field_13C;
    i32 field_140;""")


def _player(original):
    # arnew returns an owning Ptr in the standalone engine. Keep the rain
    # instance with the player and release on reinitialization or destruction.
    original = _replace_padding(original, "class mmRainAudio;", '#include "rainaudio.h"')
    return _replace_padding(original, "    mmRainAudio* RainAudio;", "    Owner<mmRainAudio> RainAudio;")


PORTS = {
    "mmgame/player.h": ("b3aa45217dbca2b009c93e1c2b14eb3e1c2b3361f610861ce8deacb19fd1d176", _player),
    "mmcamcs/polarcamcs.h": ("b609e165eae01da783c6aa5b11dc61b0a5255de1e2d5172b7d29f4b5813332bc", _polar),
    "mmcamcs/povcamcs.h": ("29a110aa0a390afbc85c326679c25afa5a43881e3f8927dfa8de60496b49c3bd", _pov),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Expected pinned Open1560 player assembly")
    return DRIVER


DRIVER = r"""// Translated from supplied Open1560 game.asm, GPL-3.0.
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "agiworld/quality.h"
#include "arts7/sim.h"
#include "data7/callback.h"
#include "mmcamcs/transitioncs.h"
#include "mmcamcs/viewcs.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmgame/player.h"
#include "mmgame/rainaudio.h"
#include <cmath>

static_assert(sizeof(mmViewCS) == sizeof(asLinearCS) + 0x38);
static_assert(sizeof(PovCamCS) == sizeof(CarCamCS) + 0x2c);
static_assert(sizeof(PolarCamCS) == sizeof(CarCamCS) + 0x18);
static_assert(sizeof(mmPlayer::CarCams) == 6 * sizeof(CarCamCS*));
static_assert(sizeof(mmHUD::Bitmaps) == 11 * sizeof(agiBitmap*));

f32 mmCarSim::PlayerRawSteering;

mmPlayer::mmPlayer()
{
    field_30 = 0;
    ViewCS = mmViewCS::Instance(&Camera);
    CamIndex = InAutoCam = InPreRaceCam = 0;
    WantPreRaceCam = 1;
    HogTimer = 0;
    HogTimerLimit = 1.0f;
    HogSpeedLimit = 4.5f;
    field_49C8 = 0;
    field_49D8 = 1.0f;
    field_49DC = 20.0f;
    field_49E0 = 2.0f;
    field_49E6 = field_49E4 = 0;
    field_49E8 = field_49EC = 0;
    JoySensitivityLow = WheelSensitivityLow = 0.5f;
    JoySteerFilterLow = WheelSteerFilterLow = 1.0f;
    JoySensitivityHi = WheelSensitivityHi = 1.1f;
    JoySteerFilterHi = WheelSteerFilterHi = 3.0f;
    field_4A5C = field_4A94 = 1.0f;
    JoySteerApproachInLo = JoySteerApproachOutLo = 10.0f;
    WheelSteerApproachInLo = WheelSteerApproachOutLo = 10.0f;
    JoySteerApproachOutHi = WheelSteerApproachOutHi = 2.0f;
    JoySteerApproachInHi = WheelSteerApproachInHi = 4.0f;
    JoySteerAppApp = WheelSteerAppApp = 0;
    SteerApp = field_4A60 = 0;
    MouseSensitivityLow = 0.6f;
    MouseSteerFilterLow = 1.5f;
    MouseSensitivityHi = 1.8f;
    MouseSteerFilterHi = 4.0f;
    DiscreteSteeringDeltaInHi = 1.5f;
    DiscreteSteeringDeltaOutHi = 2.5f;
    DiscreteSteeringFilterHi = 1.0f;
    DiscreteSteeringDeltaInLo = 2.5f;
    DiscreteSteeringDeltaOutLo = 3.5f;
    DiscreteSteeringFilterLo = 2.0f;
    SpeedSensitive = 2;
    SpeedBaseLow = 5.f;
    SpeedBaseHi = 100.f;
    ScoreWeight = 1.0f;
    PeggedTimer = 0;
    PeggedTheshold = 0.999f;
    RegenEnabled = Score = DontResetDamage = 0;
    AddChild(&PovCam);
    AddChild(&NearCam);
    AddChild(&FarCam);
    AddChild(&PreCam);
    AddChild(&PostCam);
    AddChild(&DashCam);
    AddChild(&IndCam);
    CarSim = &Car.Sim;
    Car.Sim.AddPlayerSpecifics();
    Car.Model.CarFlags |= CAR_FLAG_HIGH_QUALITY;
    InWater = 0;
    CamPan = Steering = 0.f;
}

void mmPlayer::EnableRegen(i32 enable) { RegenEnabled = enable != 0; }
void mmPlayer::ResetDamage() { Car.ClearDamage(); }

void mmPlayer::Init(char* carName, char* city, mmGame* game)
{
    SetName(carName);
    Load();
    // UpdateSteeringBrakes runs before the first player Update computes
    // speed-dependent steering. Seed its cached filters from the loaded car.
    MouseSteerFilterLow2 = MouseSteerFilterLow;
    field_4A58 = JoySteerFilterLow;
    field_4A90 = WheelSteerFilterLow;
    field_4A38 = JoySteerApproachInLo;
    field_4A44 = JoySteerApproachOutLo;
    field_4A70 = WheelSteerApproachInLo;
    field_4A7C = WheelSteerApproachOutLo;
    RainAudio = MMSTATE.Weather == mmWeather::Rain ? as_owner (arnew mmRainAudio()) : nullptr;
    Car.Init(carName, 0, MMSTATE.CurrentColor);
    Car.Sim.EnableDamage = !MMSTATE.DisableDamage;
    Camera.SetView(0.87266463f, 0.f, 1.f, 1500.f);

    char cameraName[56];
    const auto setup = [&](CarCamCS& cam, const char* suffix) {
        arts_sprintf(cameraName, "%s%s", Car.Sim.GetNodeName(), suffix);
        cam.Init(&Car, cameraName);
        cam.View = ViewCS;
    };
    setup(NearCam, "_near");
    setup(FarCam, "_far");
    setup(IndCam, "_ind");
    setup(PovCam, "");
    arts_sprintf(cameraName, "%s_dash", Car.Sim.GetNodeName());
    DashCam.Init(&Car, cameraName);
    if (static_cast<double>(Pipe()->GetWidth()) / Pipe()->GetHeight() < 1.3)
        DashCam.Offset.z *= 0.7352941f;
    DashCam.View = ViewCS;
    DashCam.field_140 = 1;

    MirrorMatrix.Identity();
    MirrorMatrix.Rotate(YAXIS, 3.1415927f);
    MirrorMatrix.m3 = PovCam.Offset;
    auto& render = CullCity()->RenderWeb;
    render.CarCamera = &Car.Sim.ICS.World;
    render.MirrorMatrix = &MirrorMatrix;
    render.SetMirrorPos(0.625f, 0.875f, 0.375f, 0.125f, 5.f);

    PolarCam1.Init(&Car);
    PolarCam1.View = ViewCS;
    PolarCam2.Init(&Car);
    PolarCam2.View = ViewCS;
    PolarCam2.field_12C = 1;
    PolarCam2.PolarDistance = 38.1314f;
    PolarCam2.PolarIncline = 0.321209f;
    PointCam.Init(&Car);
    PointCam.View = ViewCS;
    AiCam.Init(&Car);
    AiCam.View = ViewCS;
    PreCam.Init(&Car);
    PreCam.View = ViewCS;
    PostCam.Init(&Car);
    PostCam.View = ViewCS;

    CarCams[0] = &NearCam;
    CarCams[1] = &PovCam;
    CarCams[2] = &FarCam;
    CarCams[3] = &PolarCam1;
    CarCams[4] = &PolarCam2;
    CarCams[5] = &AiCam;
    CameraMode = 0;
    XCamIndex = XCamStart = XCamCount = 3;
    Hud.Init(carName, this);
    // The original formats a separate unused "%scity" buffer. Init takes city itself.
    HudMap.Init(ViewCS->Camera, &Car.Sim.ICS.Matrix, &Hud, game, city);
    Reset();
    AddChild(ViewCS);
    ViewCS->DeactivateNode();
    static_cast<TransitionCS*>(ViewCS->TransitionCamera)->Init(&Car);
}

void mmPlayer::SetSteering(f32 raw)
{
    Steering = mmCarSim::PlayerRawSteering = raw;
    const auto curve = [](f32 value, f32 exponent) {
        const auto magnitude = std::pow(std::fabs(value), exponent);
        return value < 0 ? -magnitude : magnitude;
    };
    if (MMSTATE.InputType == mmInputType::Mouse)
    {
        Car.Sim.Steering = curve(raw, MouseSteerFilterLow2);
        return;
    }
    const bool wheel = MMSTATE.InputType == mmInputType::Wheel2Axis;
    if (!wheel && MMSTATE.InputType != mmInputType::Joystick)
    {
        Car.Sim.Steering = raw;
        return;
    }

    const f32 sensitivity = wheel ? field_4A94 : field_4A5C;
    const f32 exponent = wheel ? field_4A90 : field_4A58;
    const bool approach = wheel ? field_4A60 : SteerApp;
    const f32 magnitude = std::fabs(raw);
    // Full travel timing and the configurable threshold are separate tests.
    PeggedTimer = magnitude > 0.9999f ? PeggedTimer + Sim()->GetUpdateDelta() : 0.f;
    f32 target;
    if (sensitivity > 1.f && magnitude > PeggedTheshold)
        target = raw < 0 ? -1.f : 1.f;
    else
    {
        target = raw / sensitivity;
        if (target < -1.f)
            target = -1.f;
        if (target > 1.f)
            target = 1.f;
    }

    if (!approach || PeggedTimer == 0.f)
    {
        field_49C8 = target;
        Car.Sim.Steering = curve(target * sensitivity, exponent) / sensitivity;
        return;
    }

    const bool outward = std::fabs(target) >= std::fabs(field_49C8) &&
        (target < 0) == (field_49C8 < 0);
    const f32 rate = wheel ? (outward ? field_4A7C : field_4A70) : (outward ? field_4A44 : field_4A38);
    const f32 accel = wheel ? WheelSteerAppApp : JoySteerAppApp;
    const f32 step = (rate + accel * PeggedTimer) * Sim()->GetUpdateDelta();
    const f32 delta = target - field_49C8;
    if (std::fabs(delta) > step)
        target = delta < 0 ? field_49C8 - step : field_49C8 + step;
    field_49C8 = target;
    Car.Sim.Steering = curve(target, exponent);
}

void mmPlayer::SetPreRaceCam()
{
    if (!WantPreRaceCam)
        return;
    ViewCS->SetCurrentCam(&PreCam);
    auto* target = CarCams[MMSTATE.CameraIndex];
    if (target == &PovCam)
    {
        if (MMSTATE.DashView)
            Hud.DashView.Deactivate();
        ViewCS->NewCam(&NearCam, 3, 3.5f, Callback {});
        Car.Model.Activate();
    }
    else
        ViewCS->NewCam(target, 3, 3.5f, Callback {});
    InPreRaceCam = 1;
    WantPreRaceCam = 0;
}

i32 mmPlayer::IsPOV()
{
    const auto* current = ViewCS->CurrentCamera;
    return current == &PovCam || current == &DashCam ||
        CarCams[CamIndex] == &DashCam || CarCams[CamIndex] == &PovCam;
}

void mmPlayer::SetWideFOV(b32 enabled)
{
    CarCamCS* cam = MMSTATE.DashView ? &DashCam : CarCams[CamIndex];
    if (!enabled)
    {
        ViewCS->Camera->SetViewport(0, 0, 1.f, 1.f, 1);
        ViewCS->Camera->SetView(cam->CameraFOV * 0.0174532924f, 1.25f, cam->CameraNear, agiRQ.FarClip);
        ViewCS->WideFov = 0;
        Hud.ExternalView.WideFOV(0);
    }
    else
    {
        ViewCS->Camera->SetViewport(0, 0.18f, 1.f, 0.66f, 1);
        ViewCS->Camera->SetView(1.74f, 2.54f, cam->CameraNear, agiRQ.FarClip);
        ViewCS->WideFov = 1;
        Pipe()->ClearAll(0);
    }
    // Both branches call WideFOV(1), even after the normal-view call above.
    Hud.ExternalView.WideFOV(1);
    for (auto* bitmap : Hud.Bitmaps)
        if (bitmap)
            bitmap->SetTransparency(!enabled);
    WideFov = HudMap.WideFov = MMSTATE.WideFov = enabled;
}

void mmPlayer::ToggleWideFOV() { SetWideFOV(!WideFov); }

void mmPlayer::ToggleCam()
{
    if ((Car.Model.CarFlags & CAR_FLAG_LARGE) && (CullCity()->GetRoomFlags(Car.Model.ChainId) & 3))
        return;
    MMSTATE.XcamView = false;
    if (InPreRaceCam || InAutoCam)
        return;
    if (IsPOV())
        Hud.DeactivateDash();
    if (!CameraMode)
        CamIndex = CamIndex == XCamStart - 1 ? 0 : CamIndex + 1;
    ViewCS->NewCam(CarCams[CamIndex], 3, 0.8f, Callback {});
    if (RainAudio)
        RainAudio->SetInterior(CamIndex == 1);
    if (IsPOV() && Hud.DashView.Active && CameraMode == 1)
        Hud.ActivateDash();
    MMSTATE.CameraIndex = CamIndex;
    CameraMode = 0;
}

void mmPlayer::ToggleExternalView()
{
    if (InPreRaceCam || InAutoCam)
        return;
    if (!Sim()->IsDebug() && MMSTATE.XcamView)
    {
        if (MMSTATE.DashView && !WideFov)
        {
            Hud.ActivateDash();
            ViewCS->SetCurrentCam(&DashCam);
            if (RainAudio)
                RainAudio->SetInterior(1);
            if (WideFov)
                SetWideFOV(false);
        }
        else
            ViewCS->NewCam(CarCams[CamIndex], 3, 0.8f, Callback {});
        MMSTATE.XcamView = false;
        CameraMode = 0;
        return;
    }
    MMSTATE.XcamView = true;
    if (RainAudio)
        RainAudio->SetInterior(0);
    if (IsPOV() && Hud.IsDashActive())
    {
        Hud.DeactivateDash();
        MMSTATE.DashView = true;
        Car.Model.DashDeactivated();
    }
    if (CameraMode == 1)
    {
        if (++XCamIndex >= XCamStart + XCamCount)
            XCamIndex = XCamStart;
    }
    else
        CameraMode = 1;
    ViewCS->NewCam(CarCams[XCamIndex], 3, 0.8f, Callback {});
}

void mmPlayer::ToggleDash()
{
    if ((Car.Model.CarFlags & CAR_FLAG_LARGE) && (CullCity()->GetRoomFlags(Car.Model.ChainId) & 3))
        return;
    if (CameraMode == 1)
        return;
    const bool transition = IsPOV() && ViewCS->CurrentCamera != ViewCS->TransitionCamera;
    if (WideFov && !Hud.IsDashActive())
        return;
    Hud.ToggleDash();
    const bool dash = Hud.IsDashActive();
    auto* target = dash ? &DashCam : CarCams[CamIndex];
    if (transition)
        ViewCS->NewCam(target, 3, 0.8f, Callback {});
    else
        ViewCS->SetCurrentCam(target);
    if (RainAudio)
        RainAudio->SetInterior(transition ? CamIndex == 1 : dash);
    if (dash && WideFov)
        SetWideFOV(false);
    if (transition)
    {
        if (!dash && CarCams[CamIndex] == &PovCam)
            Hud.DashView.ActivateUntilTransitionIsOver();
    }
    else
    {
        if (!dash)
            CarCams[CamIndex]->MakeActive();
        CameraMode = 0;
    }
}

void mmPlayer::Reset()
{
    asNode::Reset();
    WantPreRaceCam = 1;
    InWater = InPreRaceCam = InAutoCam = ForceStop = 0;
    CamPan = 0;
    CamIndex = MMSTATE.CameraIndex;
    CameraMode = 0;
    MMSTATE.XcamView = false;
    ViewCS->SetCurrentCam(CarCams[CamIndex]);
    CarCams[CamIndex]->MakeActive();
    SetWideFOV(MMSTATE.WideFov);
    if (MMSTATE.DashView || Hud.DashView.InTransition)
    {
        MMSTATE.CameraIndex = CamIndex = 1;
        DashCam.MakeActive();
        ViewCS->SetCurrentCam(&DashCam);
        Hud.ActivateDash();
    }
    else if (!IsPOV())
    {
        Hud.DeactivateDash();
        Car.Model.DashDeactivated();
        Car.Model.Activate();
    }
    if (!MMSTATE.DashView)
        Hud.DashView.Deactivate();
    SetWideFOV(MMSTATE.WideFov);
    if (!DontResetDamage)
    {
        Score = 0;
        ResetDamage();
    }
    DontResetDamage = 0;
    Car.Reset();
    HudMap.Reset();
    if (MMSTATE.DashView)
        Hud.ActivateDash();
    else if (MMSTATE.ExternalView)
        Hud.ExternalView.ActivateNode();
    else
        Hud.ExternalView.DeactivateNode();
    if (MMSTATE.EnableMirror)
        CullCity()->RenderWeb.EnableMirror = true;
    if (RainAudio)
        RainAudio->SetInterior(CamIndex == 1);
}
"""
