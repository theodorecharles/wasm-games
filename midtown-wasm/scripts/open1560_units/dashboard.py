"""Open1560 race checkpoints and driving displays from the supplied 1560 sources."""

from hashlib import sha256


def _roster_scores(source: str) -> str:
    field = "    char text_[80] {};"
    if source.count(field) != 1:
        raise ValueError("Unexpected mmNumber text storage")
    return source.replace(field, "    friend class mmCRHUD;\n    friend class mmCDPlayer;\n" + field)


PORTS = {
    "mmeffects/mmnumber.h": ("dbfdc06daf2ce7bf44bdd907e0150299b88a415989c2833d411174619e54c937", _roster_scores),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 driving display assembly")
    return _SOURCE


_SOURCE = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshset.h"
#include "agiworld/texsort.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "localize/localize.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmaudio/sound.h"
#include "mmcamcs/viewcs.h"
#include "mmcity/cullcity.h"
#include "mmcity/positions.h"
#include "mmcityinfo/state.h"
#include "mmgame/game.h"
#include "mmgame/player.h"
#include "mmgame/waypoints.h"
#include "mmgame/wphud.h"
#include "mmgame/wpinst.h"
#include "mmgame/wpobject.h"
#include "mmphysics/phys.h"
#include "vector7/const.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <string>

// game.asm 49201-50448. The circuit starts and ends at gate zero. In
// Blitz, source indices are filtered before assigning compact gate IDs.
i32 mmWaypoints::LoadCSV(char* name, i32 reverse)
{
    const std::string path = std::string("race\\") + name + "waypoints.csv";
    InitPositions();
    LoadPositions(path.c_str());
    Count = GetPositionCount();
    // Reset() immediately accesses gate 1. Reject a truncated route before
    // publishing an array that does not contain that gate.
    if (Count < 2 || Mode < 1 || Mode > 3)
    {
        Count = 0;
        return 0;
    }
    if (Mode == 3)
    {
        if (Count > 6)
        {
            Errorf("Blitz checkpoint count greater than 6!  Fred lied to me.");
            Count = 6;
        }
        if (field_44 <= 0 || field_44 > Count)
            field_44 = Count;
    }
    Positions = new Vector3[Count];
    Points = new mmWaypointObject*[Count];
    GateLeft = new Vector2[Count];
    GateRight = new Vector2[Count];
    const i32 start = !reverse || Mode == 1 ? 0 : (Mode == 3 ? std::min(field_44, Count - 1) : Count - 1);
    auto& origin = GetPositionVector4(start);
    Start = {origin.x, origin.y, origin.z};
    auto gate = [&](i32 i, i32 next) {
        auto& wp = *Points[i];
        if (next >= 0 && mem::bit_cast<f32>(wp.Heading) == 0)
        {
            const double x = double(Positions[i].x) - Positions[next].x;
            const double z = double(Positions[i].z) - Positions[next].z;
            wp.SetHeading(f32(std::atan2(x, z) * -57.2957763671875f));
        }
        CalculateGatePoints(Positions[i], mem::bit_cast<f32>(wp.Heading) * 0x1.1df46ap-6f,
                            mem::bit_cast<f32>(wp.Radius), GateLeft + i, GateRight + i);
    };
    i32 used = 0;
    for (i32 row = 0; row < Count; ++row)
    {
        if (Mode == 3 && BlitzRemove(row))
            continue;
        const i32 i = used++;
        const i32 source = !reverse ? row : (Mode == 1 ? (Count - row) % Count : Count - row - 1);
        auto point = GetPositionVector4(source);
        auto& position = Positions[i];
        position = {point.x, point.y, point.z};
        i32 radius = 0;
        Matrix34 matrix;
        RecallPosition(source, &matrix, &radius, nullptr);
        if (!radius)
            radius = 15;
        const bool last = row == Count - 1;
        const bool finish = Mode == 1 ? i == 0 : last;
        const f32 height = Mode == 3 && last && MMSTATE.EventId == 8 ? 7.0f : 7.5f;
        char checkpoint[] = "pt_check", end[] = "pt_finish";
        Points[i] = new mmWaypointObject(point, finish ? end : checkpoint, i32(1u << (i & 31)), f32(radius), 3, height);
        if (Mode == 1 && i == 0)
            gate(0, -1);
        if (i > 1)
            gate(i - 1, i);
        if (last)
            gate(i, Mode == 1 ? 0 : -1);
        AddChild(Points[i]);
        if (Mode == 3)
            Displayf("LoadCSV: Blitz Vert %d = %f, %f, %f", i, position.x, position.y, position.z);
        else
            Displayf("LoadCSV: Waypoint Vert = %f, %f, %f", position.x, position.y, position.z);
    }
    Count = used;
    StartAngle = mem::bit_cast<f32>(Points[0]->Heading);
    InitPositions();
    return 1;
}

// game.asm 52342-52587. Test the crossing of the infinite lines against
// both expanded segment bounds. Vertical and parallel cases avoid 0/0.
i32 mmWaypoints::LineIntersect(Vector2 a, Vector2 b, Vector2 c, Vector2 d, f32 pad)
{
    const f32 dx = a.x - b.x;
    const double gx = double(c.x) - d.x;
    if (!dx && !gx)
        return 0;
    const double slope = dx ? (double(a.y) - b.y) / dx : 0;
    const double gate = gx ? (double(c.y) - d.y) / gx : 0;
    const f32 first = f32(a.y - slope * a.x);
    const f32 second = f32(c.y - gate * c.x);
    if (dx && gx && f32(slope) == f32(gate))
        return 0;
    const double x = !dx ? a.x : !gx ? c.x : (double(second) - first) / (double(f32(slope)) - f32(gate));
    const f32 y = f32(!dx ? f32(gate) * x + second : f32(slope) * x + first);
    auto contains = [&](Vector2 v, Vector2 w) {
        return x >= std::min(v.x, w.x) - pad && x <= std::max(v.x, w.x) + pad &&
               y >= std::min(v.y, w.y) - pad && y <= std::max(v.y, w.y) + pad;
    };
    return contains(a, b) && contains(c, d);
}

namespace {
Vector2 projectGatePoint(const Matrix34& transform, Vector3 point)
{
    const auto world = point ^ transform;
    return {world.x, world.z};
}

struct VehicleSpan
{
    Vector2 head, tail, bottom, top, left, right;

    VehicleSpan(const Matrix34& m, Vector3 half, Vector2 front, Vector2 back)
        : head(front), tail(back),
          bottom(projectGatePoint(m, {0, -half.y, 0})), top(projectGatePoint(m, {0, half.y, 0})),
          left(projectGatePoint(m, {-half.x, 0, 0})), right(projectGatePoint(m, {half.x, 0, 0}))
    {}

    bool hit(mmWaypoints& route, i32 i, f32 width, f32 depth) const
    {
        const auto a = route.GateLeft[i], b = route.GateRight[i];
        return route.LineIntersect(head, tail, a, b, width) || route.LineIntersect(bottom, top, a, b, width)
            || route.LineIntersect(left, right, a, b, depth);
    }
};
}

// game.asm 51340-52341
i32 mmWaypoints::AIWPHit(i32 i, i32, Matrix34 transform, Vector3 half, f32 margin)
{
    const VehicleSpan span(transform, half, projectGatePoint(transform, {0, 0, half.z}),
                           projectGatePoint(transform, {0, 0, -half.z}));
    return span.hit(*this, i, half.x + margin, half.z + margin);
}

i32 mmWaypoints::AnyAIWPHit(u32& mask, i32, Matrix34 transform, Vector3 half, f32 margin)
{
    const VehicleSpan span(transform, half, projectGatePoint(transform, {0, 0, half.z}),
                           projectGatePoint(transform, {0, 0, -half.z}));
    for (i32 i = 1; i < Count; ++i)
    {
        const u32 bit = 1u << (i & 31);
        if ((mask & bit) || transform.m3.Dist2(Positions[i]) > 2500.0f)
            continue;
        if (span.hit(*this, i, half.x + margin, half.z + margin))
        {
            mask |= bit;
            return 1;
        }
    }
    return 0;
}

i32 mmWaypoints::WPHit(i32 i, Vector3, i32, i32)
{
    const VehicleSpan span(Player->Car.GetICS()->World, Size, StartLeft, StartRight);
    return span.hit(*this, i, Size.x, 0);
}

i32 mmWaypoints::AnyWPHits(i32)
{
    const VehicleSpan span(Player->Car.GetICS()->World, Size, StartLeft, StartRight);
    for (i32 i = 0; i < Count; ++i)
        if (!Points[i]->Initialized && span.hit(*this, i, Size.x, 0))
            return i;
    return -1;
}

// game.asm 52588-52762
void mmWaypoints::DisplayHUDMessage(i32 message, i32)
{
    if (message < 0 || message > 2)
        return;
    auto& hud = Player->Hud;
    f32 elapsed = hud.LapTimer.GetTime();
    if (message || MMSTATE.GameMode == mmGameMode::Circuit)
        elapsed -= field_50;
    char text[64];
    hud.GetTime(text, elapsed);
    if (!message)
        hud.SetMessage(LOC_TEXT(text), 1, false);
    else
    {
        hud.SetMessage(AngelReadString(message == 2 ? 229 : 228), 1, false);
        hud.SetMessage2(LOC_TEXT(text));
    }
}

void mmWaypoints::ClearWaypoint(i32 index)
{
    LastGoal = index;
    auto& point = *Points[index];
    if (!point.Initialized)
        Progress |= point.IdentMask;
    point.Initialized = true;
    point.Deactivate();
    ++Cleared;
    if ((Mode == 2 || Mode == 3) && Cleared != Count - 1)
        WaypointSound->PlayOnce(-1, -1);
    if (Mode == 1)
        ((Cleared - 1) % Count ? WaypointSound : LastWaypointSound)->PlayOnce(-1, -1);
    DisplayHUDMessage(0, index);
}

// game.asm 50499-50812
void mmWaypoints::Update()
{
    if (!Count || field_48)
        return;
    auto& car = Player->Car;
    auto& hud = Player->Hud;
    StartLeft = projectGatePoint(car.GetICS()->World, {0, 0, -Size.z});
    StartRight = projectGatePoint(car.GetICS()->World, {0, 0, Size.z + 2.0f});
    if (Mode == 1)
    {
        if (!field_30)
            hud.SetLapTime(field_40, hud.LapTimer.GetTime() - field_50, 0);
        if (WPHit(Current, car.GetICS()->Matrix.m3, car.Model.ChainId, 0) && !field_30)
        {
            Points[Current]->Deactivate();
            ClearWaypoint(Current);
            if (!Current)
            {
                ++field_40;
                if (field_40 == field_3C)
                    field_30 = 1;
                else if (field_40 == field_3C - 1)
                {
                    DisplayHUDMessage(2, 0);
                    if (Commentary)
                        Commentary->PlayFinalLap();
                }
                else
                    DisplayHUDMessage(1, 0);
                hud.SetLapTime(field_40 - 1, hud.LapTimer.GetTime() - field_50, 1);
                field_50 = hud.LapTimer.GetTime();
                if (!field_30)
                    ResetAllTags();
            }
            else if (Current == Count - 1 && field_40 == field_3C - 1 && Commentary)
                Commentary->PlayFinalCheckPoint();
            if (!field_30)
                hud.SetWPCleared(Current, Count);
            if (++Current == Count)
                Current = 0;
            if (Current < Count)
                HitRoom = GetHitRoom(Current);
        }
    }
    else if (Mode == 2 || Mode == 3)
    {
        const i32 hit = AnyWPHits(car.Model.ChainId);
        if (!field_30 && hit >= 0)
        {
            if (hit == Count - 1 && Cleared == hit)
            {
                if (!Points[hit]->Initialized)
                    Progress |= Points[hit]->IdentMask;
                field_30 = 1;
            }
            else if (hit > 0 && hit < Count - 1)
            {
                ClearWaypoint(hit);
                if (hit == Current)
                    GetNextWaypoint();
                if (Cleared == Count - 1)
                {
                    LastWaypointSound->PlayOnce(-1, -1);
                    Points[Current]->Activate();
                    if (Commentary)
                        Commentary->PlayFinalCheckPoint();
                }
            }
        }
    }
    if (!field_30)
    {
        SetArrow();
        UpdateWPHUD();
    }
    asNode::Update();
}

void mmHUD::AddPlayer(char* name, ulong id, i32 score, i32 color)
{
    CrHud->AddPlayer(name, id, score, u32(color));
}

// game.asm 56356-56691
extern f32 waypointDistance;

void ARTS_FASTCALL mmWaypointInstance::Draw(i32 lod)
{
    Matrix34 local, placement, world;
    local.Identity();
    const f32 spin = Sim()->GetElapsed() * 3;
    if (kind_ == 0 || kind_ == 1)
    {
        local.Rotate(XAXIS, spin);
        local.Rotate(YAXIS, spin);
        world.Dot(local, ToMatrix(placement));
        Viewport()->SetWorld(world);
    }
    if (kind_ == 2)
    {
        ToMatrix(placement);
        const Vector3 direction = ~(PHYS.GetPlayerICS()->World.m3 - placement.m3);
        placement.m2 = ~(direction - placement.m1 * (direction ^ placement.m1));
        placement.m0 = placement.m1 % placement.m2;
        local = placement;
        local.Scale(radius_, radius_, radius_);
        local.m3.y -= 1;
        Viewport()->SetWorld(local);
    }
    if (kind_ == 3)
    {
        local.Scale(radius_, height_, radius_);
        world.Dot(local, ToMatrix(placement));
        Viewport()->SetWorld(world);
    }
    if (auto* ring = GetResidentMeshSet(lod, 0, 0))
    {
        const double fade = double(FadeScale) * waypointDistance + FadeConstant;
        if (fade > 250)
            ring->Draw(MESH_DRAW_CLIP);
        else if (f32(fade) > 5)
        {
            const auto alpha = agiCurState.SetAlphaEnable(true);
            ring->DrawColor((u32(f32(fade)) << 24) | 0xffffffu, MESH_DRAW_CLIP);
            TexSorter()->Cull(1);
            agiCurState.SetAlphaEnable(alpha);
        }
    }
    Viewport()->SetWorld(ToMatrix(placement));
    if (auto* arrow = GetResidentMeshSet(lod, 1, 0))
    {
        if (kind_ == 1)
            arrow->DrawLitSph(StaticLighter, CullCity()->SphereMap, MESH_DRAW_CLIP);
        else
            arrow->Draw(MESH_DRAW_CLIP);
    }
    Viewport()->SetWorld(local);
    if (auto* checker = GetResidentMeshSet(lod, 2, 0))
        checker->Draw(MESH_DRAW_CLIP);
}

f32 MAX_SPEED = 160;
f32 DashColorScale = 2;
i32 DashAlphaRef {};

void mmDashView::Reset()
{
    asNode::Reset();
}

void mmDashView::BeforeSave()
{
    SpeedPos = SpeedGuage.Pos;
    SpeedMinRot = SpeedGuage.RotMin;
    SpeedMaxRot = SpeedGuage.RotMax;
    RPMPos = RPMGuage.Pos;
    RPMMinRot = RPMGuage.RotMin;
    RPMMaxRot = RPMGuage.RotMax;
    DamagePos = DamageGuage.Pos;
    DamageMinRot = DamageGuage.RotMin;
    DamgeMaxRot = DamageGuage.RotMax;
}

void mmDashView::AfterLoad()
{
    SpeedGuage.Pos = SpeedPos;
    SpeedGuage.RotMin = SpeedMinRot;
    SpeedGuage.RotMax = SpeedMaxRot;
    RPMGuage.Pos = RPMPos;
    RPMGuage.RotMin = RPMMinRot;
    RPMGuage.RotMax = RPMMaxRot;
    DamageGuage.Pos = DamagePos;
    DamageGuage.RotMin = DamageMinRot;
    DamageGuage.RotMax = DamgeMaxRot;
}

void mmDashView::Update()
{
    Matrix = Player->Car.Model.ToMatrix(Matrix);
    DashLCS.Matrix.m3 = DashPos;
    RoofLCS.Matrix.m3 = RoofPos;
    WheelLCS.Matrix.RotateAbs(ZAXIS, -Player->Steering * WheelFact);
    WheelLCS.Matrix.m3 = WheelOffset;
    asLinearCS::Update();
    if (DashMesh)
        CullMgr()->DeclareCullable(this);
    if (InTransition && Player->ViewCS->CurrentCamera != Player->ViewCS->TransitionCamera)
    {
        Deactivate();
        InTransition = 0;
    }
}

// game.asm 36774-36943
void RadialGauge::Init(aconst char* file, aconst char* part, f32* current, f32* maximum, f32 minimum)
{
    const auto name = std::string(part) + "_NEEDLE";
    NeedleMesh = GetMeshSet(file, name.c_str(), nullptr, 7);
    CurrentValue = current;
    MaxValue = maximum;
    MinValue = minimum;
}

void RadialGauge::Update()
{
    const double fraction = double(std::max(MinValue, *CurrentValue)) / *MaxValue;
    const f32 angle = f32(RotMin + (double(RotMax) - RotMin) * fraction);
    LCS.Matrix.m3 = Pos;
    LCS.Matrix.RotateAbs(ZAXIS, std::clamp(angle, std::min(RotMin, RotMax), std::max(RotMin, RotMax)));
    asNode::Update();
}

// game.asm 34903-35179, 36945-37496
namespace {
f32 gaugeFraction = 1;

void dashboardBitmap(agiBitmap* image, i32 x, i32 y)
{
    if (image)
        Pipe()->CopyBitmap(x, y, image, 0, 0, image->GetWidth(), image->GetHeight());
}
}

void mmExternalView::ResChange(i32 width, i32 height)
{
    const i32 half = Pipe()->GetWidth() < 640;
    bitmap28_->Init(half ? "speed_half" : "speed", 0, 0, 3);
    left_ = 0;
    top_ = Pipe()->GetHeight() - bitmap28_->GetHeight();
    warningX_ = 72 >> half;
    warningY_ = 12 >> half;
    if (warning_)
        warning_->Release();
    warning_ = Pipe()->GetBitmap(half ? "damage_half" : "damage", 0, 0, 3).release();
    gauge_.x_ = 8 >> half;
    gauge_.y_ = 85 >> half;
    char small[] = "speed_ticks_half", normal[] = "speed_ticks";
    gauge_.Init(half ? small : normal, &simulation_->Engine.RPM, &simulation_->Engine.MaxRPM, &gaugeFraction, 1, this);
    gear_.x_ = 135 >> half;
    gear_.y_ = 58 >> half;
    gear_.Init(this, player_);
    speed_.x_ = 19 >> half;
    speed_.y_ = 43 >> half;
    speed_.Init(this, simulation_);
    asNode::ResChange(width, height);
}

void mmExternalView::Update()
{
    CullMgr()->DeclareBitmap(this, bitmap28_);
}

void mmExternalView::Cull()
{
    const auto& viewport = Viewport()->GetParams();
    const double width = double(Pipe()->GetWidth()) * viewport.Width;
    barX_ = (i32(width) - bitmap34_->GetWidth()) >> 1;
    barY_ = i32((1.0 - viewport.Y) * Pipe()->GetHeight()) - 2 * bitmap34_->GetHeight();
    pointerX_ = i32(double(travel_) * player_->Steering - i32(-.5 * width) - pointerHalf_);
    pointerY_ = barY_ - 16;
    travel_ = (bitmap34_->GetWidth() >> 1) - 15;
    pointerHalf_ = bitmap38_->GetWidth() >> 1;
    dashboardBitmap(bitmap28_, left_, top_);
    if (MMSTATE.InputType == mmInputType::Mouse)
    {
        dashboardBitmap(bitmap38_, pointerX_, pointerY_);
        dashboardBitmap(bitmap34_, barX_, barY_);
    }
    gear_.Draw();
    speed_.Draw();
    gauge_.Draw();
    if (simulation_->Damage > .75f && (i32(Sim()->GetElapsed() * 16) & 8))
        dashboardBitmap(warning_, left_ + warningX_, top_ + warningY_);
}

void mmLinearGauge::Init(char* name, f32* value, f32* maximum, f32* fraction, i32 horizontal, mmExternalView* display)
{
    value_ = value;
    maximum_ = maximum;
    fraction_ = fraction;
    display_ = display;
    horizontal_ = horizontal;
    if (ticks_)
        ticks_->Release();
    ticks_ = Pipe()->GetBitmap(name, 0, 0, 3).release();
    if (!sound_)
    {
        sound_ = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        char warning[] = "Damagewarning";
        sound_->Load(warning, 0);
        sound_->SetVolume(.95f, -1);
        sound_->SetFrequency(.65f, -1);
    }
    scale_ = ticks_ ? f32(double(horizontal ? ticks_->GetWidth() : ticks_->GetHeight()) / *maximum) : 0;
    field_28_ = 0;
}

void mmLinearGauge::Draw()
{
    const f32 value = *value_ <= 800 ? 800 : std::min(*value_, *fraction_ * *maximum_);
    const i32 width = i32(double(value) * scale_);
    if (ticks_ && width)
        Pipe()->CopyBitmap(display_->left_ + x_, display_->top_ + y_, ticks_, 0, 0, width, ticks_->GetHeight());
}

void mmRadGauge::ResChange()
{
    const bool half = Pipe()->GetHeight() < 480;
    field_28 = half ? 3 : 6;
    field_2C = half ? 25 : 50;
    field_30 = half ? 2 : 3;
    field_34 = half ? 0 : 1;
}

void mmGearIndicator::Init(mmExternalView* display, mmPlayer* player)
{
    display_ = display;
    player_ = player;
    const bool half = Pipe()->GetWidth() < 640;
    for (auto* bitmap : bitmaps_)
        if (bitmap)
            bitmap->Release();
    static constexpr const char* labels[] = {"n", "1", "2", "3", "4", "5", "6", "7", "8", "r", "p", "d"};
    for (i32 i = 0; i < 12; ++i)
    {
        const auto name = std::string("digitac_gear_") + labels[i] + (half ? "_half" : "");
        bitmaps_[i] = Pipe()->GetBitmap(name.c_str(), 0, 0, 3).release();
    }
}

void mmGearIndicator::Draw()
{
    auto& trans = player_->Car.Sim.Trans;
    i32 gear = trans.GetCurrentGear();
    if (trans.InPark)
        gear = 10;
    else if (gear == -1)
        gear = 9;
    else if (trans.IsAutomatic && gear)
        gear = 11;
    if (u32(gear) < 12)
        dashboardBitmap(bitmaps_[gear], display_->left_ + x_, display_->top_ + y_);
}

void mmSpeedIndicator::Init(mmExternalView* display, mmCarSim* simulation)
{
    display_ = display;
    simulation_ = simulation;
    const bool half = Pipe()->GetWidth() < 640;
    for (auto* digit : digits_)
        if (digit)
            digit->Release();
    for (i32 i = 0; i < 10; ++i)
    {
        const auto name = "digitac_" + std::to_string(i) + (half ? "_half" : "");
        digits_[i] = Pipe()->GetBitmap(name.c_str(), 0, 0, 3).release();
    }
}

void mmSpeedIndicator::Draw()
{
    const i32 speed = std::max(0, i32(display_->player_->Speed));
    const i32 x = display_->left_ + x_, y = display_->top_ + y_;
    const i32 hundreds = speed / 100;
    if (hundreds && hundreds < 10)
        dashboardBitmap(digits_[hundreds], x, y);
    auto* tens = digits_[(speed % 100) / 10];
    if (speed >= 10 && tens)
        dashboardBitmap(tens, x + tens->GetWidth() + 1, y);
    if (auto* ones = digits_[speed % 10])
        dashboardBitmap(ones, x + 2 * ones->GetWidth() + 1, y);
}

// game.asm 38907-40334, 2636-2701. The local player has its own name
// and counter, leaving seven rows for the other drivers.
f32 fontscalar = .72f;
static constexpr i32 rosterCapacity = 7;

mmCRHUD::mmCRHUD()
{
    char face[] = "Gill Sans MT";
    large_.LoadFont(face, std::max(12, Pipe()->GetHeight() * 20 / 480), 0xffff);
    small_.LoadFont(face, std::max(12, Pipe()->GetHeight() * 16 / 480), 0xffff);
    font_ = mmText::CreateLocFont(AngelReadString(241), Pipe()->GetWidth());
    roster_font_ = mmText::CreateLocFont(AngelReadString(242), Pipe()->GetWidth());
}

void mmCRHUD::Init(asLinearCS* view, char*, mmCRGameClass mode)
{
    view_ = view;
    const i32 width = Pipe()->GetWidth(), height = Pipe()->GetHeight();
    const i32 large = std::max(12, height * 20 / 480);
    const f32 charWidth = f32(double(large) / width * fontscalar);
    const f32 charHeight = f32(double(large) / height + .012f);
    arrow_ = new asMeshSetForm;
    arrow_->SetShape("wpobj_gold", "WPOBJ_ARROW_H", nullptr);
    arrow_->SetZRead(false);
    arrow_->SetZWrite(false);
    gold_.Matrix.m3 = {0, 5.5f, -13.1f};
    gold_.AddChild(arrow_);
    AddChild(&gold_);
    gold_.DeactivateNode();
    gold_.Inherit = view_;
    f32 y = 0;
    if (mode != mmCRGameClass::FreeForAll)
    {
        blue_label_ = new mmTextNode;
        red_label_ = new mmTextNode;
        blue_ = new mmNumber;
        red_ = new mmNumber;
        const u32 id = mode == mmCRGameClass::CopsRobbers ? 243 : 245;
        auto* blue = AngelReadString(id);
        auto* red = AngelReadString(id + 1);
        f32 w = .1f, h = .1f;
        blue_label_->GetTextDimensions(font_, blue, w, h);
        blue_label_->Init(0, 0, w, h, 1, 1);
        blue_->Init(&large_, 0, .05f);
        w = h = .1f;
        red_label_->GetTextDimensions(font_, red, w, h);
        red_label_->Init(0, .1f, w, h, 1, 1);
        red_->Init(&large_, 0, .15f);
        blue_label_->AddText(font_, blue, 0, 0, 0);
        red_label_->AddText(font_, red, 0, 0, 0);
        blue_->Printf("0");
        red_->Printf("0");
        Vector4 blueColor {0, 0, 1, 1}, redColor {1, 0, 0, 1};
        blue_label_->SetFGColor(blueColor);
        red_label_->SetFGColor(redColor);
        AddChild(blue_label_);
        AddChild(red_label_);
        AddChild(blue_);
        AddChild(red_);
        y = .25f;
    }
    const f32 x = f32(std::max(12, height * 12 / 480)) / width;
    name_.Init(x, y, charWidth * 10, charHeight, 1, 1);
    name_.AddText(font_, LOC_TEXT("SHITE"), 0, 0, 0);
    Vector4 green {0, 1, 0, 1};
    name_.SetFGColor(green);
    AddChild(&name_);
    y += .05f;
    score_.Init(&large_, x, y);
    score_.Printf("1234");
    AddChild(&score_);
    AddChild(&roster_);
    names_ = new mmTextNode[rosterCapacity];
    scores_ = new mmNumber[rosterCapacity];
    ids_ = new ulong[rosterCapacity] {};
    markers_ = new mmTextNode[rosterCapacity];
    y += .05f;
    const i32 small = std::max(12, height * 16 / 480);
    const f32 inset = f32(small) / width;
    const f32 lineHeight = f32(double(small) / height + .012f);
    Vector4 yellow {1, 1, 0, 1};
    for (i32 i = 0; i < rosterCapacity; ++i)
    {
        markers_[i].Init(0, y, 2 * inset, lineHeight, 1, 1);
        markers_[i].AddText(font_, AngelReadString(247), 0, 0, 0);
        markers_[i].SetFGColor(yellow);
        roster_.AddChild(markers_ + i);
        names_[i].Init(inset, y, 10 * inset, lineHeight, 1, 1);
        names_[i].AddText(roster_font_, LOC_TEXT("ABCDEFGHIJKL"), 0, 0, 0);
        roster_.AddChild(names_ + i);
        y += .025f;
        scores_[i].Init(&small_, inset, y);
        scores_[i].Printf("0");
        y = f32(double(y) + .025f + .0125);
        roster_.AddChild(scores_ + i);
        markers_[i].DeactivateNode();
        names_[i].DeactivateNode();
        scores_[i].DeactivateNode();
    }
}

void mmCRHUD::UnPackColor(u32 packed, Vector4& color)
{
    constexpr f32 scale = 1 / 255.0f;
    color = {((packed >> 16) & 255) * scale, ((packed >> 8) & 255) * scale,
             (packed & 255) * scale, (packed >> 24) * scale};
}

void mmCRHUD::AddPlayer(char* name, ulong id, i32 score, u32 color)
{
    if (count_ >= rosterCapacity)
        return;
    for (i32 i = 0; i < count_; ++i)
        if (ids_[i] == id)
            return;
    char label[17] {};
    std::strncpy(label, name, 16);
    Vector4 rgb;
    UnPackColor(color, rgb);
    names_[count_].SetFGColor(rgb);
    names_[count_].SetString(0, LOC_TEXT(label));
    scores_[count_].Printf("%d", score);
    ids_[count_] = id;
    names_[count_].ActivateNode();
    scores_[count_].ActivateNode();
    ++count_;
}

void mmCRHUD::RemovePlayer(ulong id)
{
    for (i32 i = 0; i < count_; ++i)
    {
        if (ids_[i] != id)
            continue;
        markers_[i].DeactivateNode();
        for (; i < count_ - 1; ++i)
        {
            names_[i].SetString(0, LOC_TEXT(names_[i + 1].lines_[0].Text));
            scores_[i].SetString(scores_[i + 1].text_);
            Vector4 color;
            UnPackColor(names_[i + 1].GetFGColor(), color);
            names_[i].SetFGColor(color);
            ids_[i] = ids_[i + 1];
        }
        names_[i].DeactivateNode();
        scores_[i].DeactivateNode();
        ids_[i] = 0;
        --count_;
        return;
    }
}

void mmCRHUD::SetName(char* name, i32 red)
{
    name_.SetString(0, LOC_TEXT(name));
    Vector4 color = red ? Vector4{1, 0, 0, 1} : Vector4{0, 0, 1, 1};
    name_.SetFGColor(color);
}

void mmCRHUD::SetScore(char* score) { score_.SetString(score); }

void mmCRHUD::SetScore(ulong id, i32 score)
{
    for (i32 i = 0; i < count_; ++i)
        if (ids_[i] == id)
        {
            scores_[i].Printf("%d", score);
            return;
        }
}

void mmCRHUD::SetBlueScore(i32 score) { blue_->Printf("%d", score); }
void mmCRHUD::SetRedScore(i32 score) { red_->Printf("%d", score); }
void mmCRHUD::ActivateGold() { gold_.ActivateNode(); }
void mmCRHUD::DeactivateGold() { gold_.DeactivateNode(); }

void mmCRHUD::ActivateRosterGold(ulong id)
{
    for (i32 i = 0; i < count_; ++i)
        if (ids_[i] == id)
            markers_[i].ActivateNode();
        else
            markers_[i].DeactivateNode();
}

void mmCRHUD::DeactivateRosterGold()
{
    for (i32 i = 0; i < count_; ++i)
        markers_[i].DeactivateNode();
}

void mmCRHUD::UpdateGold() { gold_.Matrix.Rotate(YAXIS, .05f); }

void mmCRHUD::Update()
{
    if (gold_.IsNodeActive())
        UpdateGold();
    asNode::Update();
}

void mmCRHUD::Reset() { asNode::Reset(); }

void mmHUD::ActivateGold() { CrHud->ActivateGold(); }
void mmHUD::DeactivateGold() { CrHud->DeactivateGold(); }
void mmHUD::RemovePlayer(ulong id) { CrHud->RemovePlayer(id); }
void mmHUD::SetScore(char* score) { CrHud->SetScore(score); }
void mmHUD::SetScore(ulong id, i32 score) { CrHud->SetScore(id, score); }
"""
