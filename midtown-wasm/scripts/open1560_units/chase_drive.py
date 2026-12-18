"""Open1560 chase goal steering and speed selection from the pinned owner source."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 chase driving assembly")
    return _SOURCE


_SOURCE = r"""
#include "mmai/aiGoalChase.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPoliceForce.h"
#include "mmai/aiRailSet.h"
#include "mmcar/car.h"
#include <cmath>

extern f32 CopBrakeBoost;
extern f32 CopSteerBoost1;
extern f32 CopSteerBoost2;

namespace {
// Single- and double-precision speed conversion factors from flt_61BBCC
// and dbl_61BBE0. The direct-speed path uses the latter.
constexpr f32 chaseGain = 0.33670032024383545f;

f32 chasePedal(double value)
{
    return value <= 0 ? 0 : value < 1 ? f32(value) : 1;
}

double chaseDot(const Vector3& a, const Vector3& b)
{
    return double(a.x) * b.x + double(a.y) * b.y + double(a.z) * b.z;
}
}

// game.asm:122035-122713. The velocity controller chooses a separate
// response for an upcoming turn, an aligned road and an open area.
void aiGoalChase::CalcSpeed(f32 desired)
{
    auto& sim = PoliceCar->Sim;
    auto* road = RailSet->CurLink;
    auto* next = RailSet->NextLink;
    if (!next || (!PerpMapCompType && !CurMapCompType) || !(desired > 0))
    {
        constexpr double gain = .3367;
        if (desired < sim.Speed || AIMAP.PlayerCar->Sim.Brakes == 1)
        {
            const f32 reference = desired < sim.Speed ? desired : AIMAP.PlayerCar->Sim.Speed;
            Brake = chasePedal((double(sim.Speed) - reference) * gain);
            Throttle = 0;
            sim.ICS.LinearMomentum *= CopBrakeBoost;
        }
        else
        {
            Brake = 0;
            Throttle = chasePedal((double(desired) - sim.Speed) * gain);
            *StopId = false;
        }
        return;
    }

    const i32 last = road->VertexCount - 2;
    const auto delta = *next->CenterVertice(2) - *next->CenterVertice(1);
    const f32 side = f32(chaseDot(-*road->VertXDir(last), delta));
    const double turn = std::atan2(double(side), chaseDot(-*road->VertZDir(last), delta));
    if (turn > -.65f && turn < .65f)
    {
        if (desired < sim.Speed)
        {
            Brake = chasePedal((double(sim.Speed) - desired) * chaseGain);
            Throttle = 0;
            sim.ICS.AngularMomentum *= CopSteerBoost2;
        }
        else
        {
            Brake = 0;
            Throttle = 1;
        }
        return;
    }

    const i32 sign = turn < 0 ? -1 : 1;
    const f32 edge = road->NumLanes ? road->LaneLengths[2 * road->NumLanes - 1] : road->LaneWidths[4];
    f32 clearance = edge - sign * DistToSide;
    if (clearance < CopSteerBoost1)
        clearance = .5f;
    const double half = std::abs((double(3.14f) - std::abs(turn)) * CopSteerBoost1);
    const double radius = clearance / (1 - std::sin(half));
    const f32 limit = f32(std::sqrt(radius * 19.8f * 1.2f));
    if (desired < limit)
    {
        Brake = chasePedal((double(sim.Speed) - desired) * chaseGain);
        Throttle = 1;
        sim.ICS.AngularMomentum *= CopSteerBoost2;
        return;
    }

    if (sim.Speed > 0)
    {
        const f32 tangent = f32(std::cos(double(f32(half))) * f32(radius));
        Vector3 crossing;
        RailSet->CalcTurnIntersection(crossing, sign, road, next);
        const auto difference = crossing - *road->CenterVertice(last);
        const double approach = chaseDot(-*road->VertZDir(last), difference);
        const double remaining = approach + road->CenterLength(1, last) - tangent - RailSet->RoadDist;
        const double available = remaining / sim.Speed * 19.8f * 1.2f;
        const f32 needed = sim.Speed > limit ? f32((double(sim.Speed) - limit) / available) : 0;
        if (needed > .7f)
        {
            Brake = chasePedal(needed);
            Throttle = 0;
            sim.ICS.AngularMomentum *= CopSteerBoost2;
            return;
        }
    }
    Throttle = 1;
    Brake = 0;
}

namespace {
// game.asm:122716-123553. Both close-in routines choose the same formation
// from the police force's slot index. Only the near-distance margin changes.
bool chaseFormation(aiGoalChase& goal, f32 margin, f32& desired)
{
    auto* target = *goal.TargetCar;
    const auto& other = target->Sim.ICS.Matrix;
    auto& point = *goal.TargetPos;
    switch (goal.PoliceForce->Find(goal.PoliceCar, target))
    {
        case 0: point = other.m3 - other.m0 * 3 - other.m2 * 3; break;
        case 1: point = other.m3 + other.m0 * 3 - other.m2 * 3; break;
        default: point = other.m3 - other.m2 * 6; break;
    }
    const auto& own = goal.PoliceCar->Sim.ICS.Matrix;
    const auto delta = point - own.m3;
    const f32 side = f32(chaseDot(own.m0, delta));
    goal.Angle = f32(std::atan2(double(side), chaseDot(-own.m2, delta)));
    if (goal.Dist2Perp > 50)
    {
        goal.Throttle = 1;
        goal.Brake = 0;
        return false;
    }
    desired = target->Sim.Speed + (goal.Dist2Perp > AIMAP.PlayerCar->Sim.Dimensions.z + margin ? 7.5f : -10.f);
    return true;
}

// Switch between the two approach phases with the original separation
// thresholds. Comparing in the target's frame keeps direction independent
// of which way the street is facing.
void chasePhase(aiGoalChase& goal, i16 farState, i16 nearState)
{
    const auto& target = (*goal.TargetCar)->Sim.ICS.Matrix;
    const auto& own = goal.PoliceCar->Sim.ICS.Matrix;
    if (chaseDot(own.m3 - target.m3, target.m2) < goal.SeparationDist)
    {
        if (goal.ApprehendState != nearState)
        {
            goal.SeparationDist = -2;
            goal.ApprehendState = nearState;
        }
    }
    else
    {
        goal.SeparationDist = -10;
        goal.ApprehendState = farState;
    }
}
}

void aiGoalChase::CloseInRoad()
{
    f32 desired;
    if (chaseFormation(*this, 8, desired))
        CalcSpeed(desired);
}

void aiGoalChase::CloseInOpenArea()
{
    f32 desired;
    if (chaseFormation(*this, 5, desired))
        CalcSpeed(desired);
}

// game.asm:123556-123926.
void aiGoalChase::Barricade()
{
    chasePhase(*this, 5, 6);
    auto& sim = PoliceCar->Sim;
    if (ApprehendState == 6)
    {
        Throttle = 0;
        Brake = 1;
        sim.BackLeft.FricMultiplier = .15f;
        sim.BackRight.FricMultiplier = .15f;
        const auto& own = sim.ICS.Matrix;
        *TargetPos = own.m3 + own.m0 * SideDist;
        if (PrevMapCompIdx != CurMapCompIdx)
        {
            SeparationDist = -2;
            sim.ICS.LinearMomentum *= .2f;
            sim.ICS.AngularMomentum *= .1f;
        }
        Angle = SideDist < 0 ? -9 : 9;
        return;
    }
    const auto& other = (*TargetCar)->Sim;
    const double difference = double(other.Speed) + 25 - sim.Speed;
    Brake = chasePedal(-difference * chaseGain);
    Throttle = chasePedal(difference * chaseGain);
    const auto& target = other.ICS.Matrix;
    *TargetPos = target.m3 - target.m2 * 25 + target.m0 * (SideDist < 0 ? 4 : -4);
}

// game.asm:123929-124259.
void aiGoalChase::Block()
{
    chasePhase(*this, 3, 4);
    const auto& other = (*TargetCar)->Sim;
    const auto& target = other.ICS.Matrix;
    if (ApprehendState == 4)
    {
        const bool behind = double(PerpRoadDist) - RailSet->RoadDist < -6;
        Throttle = behind ? 0 : 1;
        Brake = behind ? .5f : 0;
        *TargetPos = target.m3 - target.m2 * 20;
        return;
    }
    const bool slow = PoliceCar->Sim.Speed > double(other.Speed) + 25;
    Throttle = slow ? 0 : 1;
    Brake = slow ? 1 : 0;
    *TargetPos = target.m3 - target.m2 * 25;
    if (ForwardDist > 2)
        *TargetPos += target.m0 * (SideDist < 0 ? 6 : -6);
}

// game.asm:124262-124423.
void aiGoalChase::Push()
{
    const auto& other = (*TargetCar)->Sim;
    const auto& target = other.ICS.Matrix;
    const bool slow = PoliceCar->Sim.Speed > double(other.Speed) + 5;
    Throttle = slow ? 0 : 1;
    Brake = slow ? .5f : 0;
    if (ApprehendState == 1)
        *TargetPos = target.m3 - target.m0 * 3;
    else if (ApprehendState == 2)
        *TargetPos = target.m3 + target.m0 * 3;
    else
        Displayf("ERROR: Unknown Apprehend State.");
    if (PoliceCar->Sim.ICS.Matrix.m3.Dist2(*TargetPos) < 20)
        ApprehendState = ApprehendState == 1 ? 2 : 1;
}
"""

