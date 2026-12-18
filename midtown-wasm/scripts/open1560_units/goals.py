"""Traffic driving and pursuit goals from the pinned Open1560 AI sources."""
from hashlib import sha256


def _random_drive(text):
    marker = "    u8 gap8[0xC];"
    if text.count(marker) != 1:
        raise ValueError("Unexpected Open1560 random drive goal layout")
    return text.replace(marker, """    aiRailSet* Rail;
    aiVehicleSpline* Vehicle;
    i16 CalcLane {};
    i16 Stopped {};""")


PORTS = {
    "mmai/aiGoalRandomDrive.h": ("3effbe6e3aee98a35115721c749a97dbed8a7623db4d65f6f800712ba164b9f9", _random_drive),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 driving goals assembly")
    return _HEADERS + _CHASE + _CONTEXT + _PATROL + _PURSUIT + _DRIVE + _RESET + _DISTANCE + _VELOCITY


_HEADERS = r'''
#include <algorithm>
#include <cmath>
#include "agiworld/meshlight.h"
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "mmai/aiData.h"
#include "mmai/aiGoalChase.h"
#include "mmai/aiGoalRandomDrive.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPoliceForce.h"
#include "mmai/aiTrafficLight.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiVehiclePolice.h"
#include "mmai/aiVehicleSpline.h"
#include "mmcar/policecaraudio.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmdyna/isect.h"
#include "mmphysics/phys.h"
#include "vector7/randmath.h"

static_assert(sizeof(aiGoalRandomDrive) == 0x14);
// asNode is shorter in the standalone build, including the embedded aiStuck.
static_assert(offsetof(aiGoalChase, State) == offsetof(aiGoalChase, TargetPos) + 0x32);
static_assert(offsetof(aiGoalChase, NumBehaviors) == offsetof(aiGoalChase, TargetPos) + 0x68);
static_assert(offsetof(aiRailSet, ExheedLimit) == 0x48 && offsetof(aiRailSet, SeparationDist) == 0x58);
'''


_CHASE = r'''
// game.asm:118479-118704
void aiGoalChase::Init()
{
    State = LastState = 9;
    Stuck.Reset();
    PrevMapCompType = 1;
    UpdateCount = 0;
    NumBehaviors = 0;
    auto* data = PoliceVehicle->RaceData;
    const i32 index = PoliceVehicle->OppId + 1;
    if (!data || index <= 0 || index > data->Police.Size()) return;
    auto* cop = static_cast<PoliceRaceData*>(data->Police.Access(index));
    if (!cop) return;
    constexpr i16 choices[] {3, 5, 1, 7};
    for (i32 bit = 0; bit < 4; ++bit)
        if (cop->BehaviourFlags & (1 << bit)) BehaviourStates[NumBehaviors++] = choices[bit];
}

void aiGoalChase::Reset()
{
    StartedChase = false;
    SeparationDist = -10.0f;
    ApprehendState = 0;
    if (RailSet->CurLink) RailSet->CurLink->Blocked(false);
    auto& sim = PoliceCar->Sim;
    if (sim.Trans.GetCurrentGear() == -1)
        sim.Trans.CurrentGear = sim.Trans.CurrentGear ? 0 : 2;
    Stuck.State = CAR_NOT_STUCK;
    sim.Stuck.State = CAR_NOT_STUCK;
    CurMapCompIdx = static_cast<i16>(AIMAP.DetermineOppMapComponent(sim.ICS.Matrix, RailSet,
        &CurMapCompType, &CurRdVertIdx, &RailSet->RoadDist, &DistToSide, &CurCullRoom, &TargetOffset,
        sim.Speed, PrevMapCompType, 0));
    auto* path = RailSet->CurLink;
    if (!path || CurRdVertIdx < 0 || CurRdVertIdx >= path->VertexCount) return;
    const auto offset = sim.ICS.Matrix.m3 - path->CenterVerts[CurRdVertIdx];
    DistToSide = -(offset ^ path->VertXDirs[CurRdVertIdx]);
}
'''


_CONTEXT = r'''
// game.asm:118707-119259
b32 aiGoalChase::Context()
{
    if (State == 10 || *BackupId) return false;
    if (PoliceVehicle->State == 3)
    {
        if (WaitTimer.Time() <= WaitTime)
        {
            *StopId = true;
            return false;
        }
        if (!*StopId) return true;
        if (!*TargetCar || (*TargetCar)->Sim.Speed <= 5.0f) return false;
        *StopId = false;
        return true;
    }

    auto eligible = [&](mmCar* car, bool player) {
        if (PoliceCar->Sim.ICS.Matrix.m3.Dist2(car->Sim.ICS.Matrix.m3) >= 5625.0f) return false;
        if (player && IsPerpACop(car)) return false;
        return HitMe(car) || (Fov(car) &&
            (Speeding(car) || Collision(car) || OffRoad(car) || (player && Stopped(car))));
    };
    auto begin = [&](mmCar* target) {
        *TargetCar = target;
        State = 4;
        *StopId = false;
        WaitTimer.Reset();
        if (!PoliceForce->RegisterPerp(PoliceCar, target)) return false;
        if (PoliceVehicle->State == 2 || PoliceVehicle->State == 0)
        {
            PoliceVehicle->ConfigCar();
            WaitTime = 0;
        }
        else WaitTime = 1.25f;
        PoliceVehicle->LastState = PoliceVehicle->State;
        PoliceVehicle->State = 3;
        return true;
    };
    if (AIMAP.PlayerCar && eligible(AIMAP.PlayerCar, true)) return begin(AIMAP.PlayerCar);
    if (MMSTATE.ChaseOpponents)
        for (i32 i = 0; i < AIMAP.NumOpponents; ++i)
        {
            auto* opponent = &AIMAP.Opponent(i)->Car;
            if (eligible(opponent, false)) return begin(opponent);
        }
    *StopId = true;
    return false;
}

i32 aiGoalChase::Fov(mmCar* car)
{
    const auto& matrix = PoliceCar->Sim.ICS.Matrix;
    auto start = matrix.m3;
    auto end = car->Sim.ICS.Matrix.m3;
    const auto delta = end - start;
    const f32 angle = std::atan2(delta ^ matrix.m0, -(delta ^ matrix.m2));
    if (std::abs(angle) >= 1.57079632679f) return 0;
    start.y += 3.5f;
    end.y += 3.5f;
    mmIntersection segment;
    segment.InitSegment(start, end, nullptr, 2, 0);
    return !PHYS.CollideLOS(&segment, 4, PoliceCar->Model.ChainId, car->Model.ChainId);
}

i32 aiGoalChase::HitMe(mmCar*) { return PoliceCar->Model.TestFlags(INST_FLAG_COLLIDED_PLAYER); }
i32 aiGoalChase::IsPerpACop(mmCar* car) { return car->Model.HasSiren(); }

i32 aiGoalChase::OffRoad(mmCar* car)
{
    PerpMapCompIdx = static_cast<i16>(AIMAP.DeterminePerpMapComponent(car->Sim.ICS.Matrix, RailSet,
        &PerpMapCompType, &PerpRdVertIdx, &PerpRoadDist, &DistToSide, &PerpCullRoom));
    switch (PerpMapCompType)
    {
        case 0: return 1;
        case 1:
        {
            if (DistToSide < 0 || PerpMapCompIdx < 0 || PerpMapCompIdx >= AIMAP.NumPaths) return 1;
            auto* path = AIMAP.Path(PerpMapCompIdx);
            if (!path || path->NumLanes < 0 || path->NumLanes > 4) return 1;
            return path->LaneLengths[path->NumLanes * 2] < DistToSide;
        }
        case 2: return 0;
        default:
            Displayf("ERROR: Unknown Comp Type, aiGoalChase.c");
            return 0;
    }
}
'''


_PATROL = r'''
// game.asm:121659-122032
aiVehiclePolice* aiGoalChase::DetectCopCollision()
{
    const auto& matrix = PoliceCar->Sim.ICS.Matrix;
    aiVehiclePolice* closest = nullptr;
    f32 best = 200;
    for (i32 i = 0; i < AIMAP.NumPolice; ++i)
    {
        auto* candidate = AIMAP.Police(i);
        if (!candidate) continue;
        const auto delta = matrix.m3 - candidate->Car.Sim.ICS.Matrix.m3;
        const auto distance = delta.Mag2();
        if (distance < best && (delta ^ matrix.m2) > 0)
        {
            best = distance;
            closest = candidate;
        }
    }
    return closest;
}

void aiGoalChase::AvoidCopCollision(aiVehiclePolice* other)
{
    auto* path = RailSet->CurLink;
    if (!other || !path || CurRdVertIdx < 0 || CurRdVertIdx >= path->VertexCount) return;
    auto& position = PoliceCar->Sim.ICS.Matrix.m3;
    const auto& obstacle = other->Car.Sim.ICS.Matrix;
    const auto delta = position - obstacle.m3;
    Offset = (obstacle.m3 - path->CenterVerts[CurRdVertIdx]) ^ path->VertXDirs[CurRdVertIdx];
    if ((delta ^ obstacle.m0) < 0)
        Offset += other->RailSet.LSideDist + RailSet->RSideDist + .5f;
    else
        Offset -= other->RailSet.RSideDist + RailSet->LSideDist + .5f;
    Brake = 0;
    Throttle = .5f;
    RailSet->CalcCopRailPosition(*TargetPos, position, RailSet->RoadDist + TargetOffset, Offset);
    TargetPos->y = position.y;
}
'''


_PURSUIT = r'''
extern f32 CopSteerBoost1;
extern f32 CopSpeedBoost;

namespace {
// game.asm:120010-120197. Use the interpolated world transform for the two
// rotating lights, independently of whether the car has an audio channel.
void chaseLights(const Matrix34& world)
{
    auto* city = CullCity();
    if (!city || !city->Camera) return;
    auto& eye = city->Camera->GetCameraMatrix()->m3;
    auto origin = world.m3 + world.m1 * 2.0f;
    const auto angle = Sim()->GetElapsed() * 2.0f;
    auto direction = world.m0 * std::cos(angle) + world.m2 * std::sin(angle);
    auto opposite = -direction;
    Vector3 red {1, -1, -1}, blue {-1, -1, 1};
    agiDeclareCone(eye, origin, direction, .9f, 50, red, 0);
    agiDeclareCone(eye, origin, opposite, .9f, 50, blue, 0);
}
}

// game.asm:119262-120277
void aiGoalChase::Update()
{
    ++UpdateCount;
    auto& car = PoliceCar->Sim;
    auto& matrix = car.ICS.Matrix;
    auto escape = [&](u8 explosion) {
        PoliceVehicle->PerpEscapes(explosion);
        StartedChase = false;
    };
    if (!MMSTATE.SuperCops && car.CurrentDamage > car.MaxDamageScaled)
    {
        escape(1);
        PoliceVehicle->LastState = PoliceVehicle->State;
        PoliceVehicle->State = 10;
        return;
    }
    if (!TargetCar || !*TargetCar)
    {
        escape(0);
        return;
    }
    auto* target = *TargetCar;
    auto& perp = target->Sim;
    Stuck.Update();
    if (car.Stuck.State == CAR_STUCK)
    {
        if (car.CurrentLOD)
        {
            PlanRoute();
            State = 5;
            car.Brakes = 0;
            car.Engine.Throttle = 1;
            *BackupId = true;
            car.ICS.LinearMomentum = car.ICS.AngularMomentum = Vector3 {0,0,0};
            UpdateCount = 0;
            return;
        }
        auto* road = RailSet->CurLink;
        if (road && CurRdVertIdx >= 0 && CurRdVertIdx < road->VertexCount)
        {
            matrix.m0 = -road->VertXDirs[CurRdVertIdx];
            matrix.m1 = road->Normals[CurRdVertIdx];
            matrix.m2 = road->VertZDirs[CurRdVertIdx];
        }
    }
    else if (Stuck.State == CAR_STUCK)
    {
        State = 5;
        car.Steering = DistToSide < 0 ? 1 : -1;
        car.Brakes = 0;
        car.Engine.Throttle = 1;
        car.Stuck.State = CAR_NOT_STUCK;
        return;
    }

    PerpMapCompIdx = static_cast<i16>(AIMAP.DeterminePerpMapComponent(perp.ICS.Matrix, RailSet,
        &PerpMapCompType, &PerpRdVertIdx, &PerpRoadDist, &PerpDistToSide, &PerpCullRoom));
    CurMapCompIdx = static_cast<i16>(AIMAP.DetermineOppMapComponent(matrix, RailSet,
        &CurMapCompType, &CurRdVertIdx, &RailSet->RoadDist, &DistToSide, &CurCullRoom, &TargetOffset,
        car.Speed, PrevMapCompType, 0));
    auto* road = RailSet->CurLink;
    if (CurMapCompIdx == -1 || !road || road->NumLanes < 0 || road->NumLanes > 4 || road->VertexCount < 3)
    {
        escape(1);
        State = 10;
        return;
    }
    const auto margin = std::max(0.f, road->LaneLengths[road->NumLanes*2] - RailSet->RSideDist - 1.5f);
    DistToSide = std::clamp(DistToSide, -margin, margin);
    const auto delta = matrix.m3 - perp.ICS.Matrix.m3;
    Dist2Perp = matrix.m3.Dist(perp.ICS.Matrix.m3);
    ForwardDist = delta ^ matrix.m2;
    SideDist = -(delta ^ matrix.m0);
    State = static_cast<i16>(PoliceForce->State(PoliceCar, target, Dist2Perp));

    auto length = road->CenterLength(1, road->VertexCount-2);
    if (CurMapCompType == 2 || RailSet->RoadDist > length - 20) State = 4;
    if (PerpMapCompType == 1 && PerpMapCompIdx >= 0 && PerpMapCompIdx < AIMAP.NumPaths)
    {
        auto* link = AIMAP.Path(PerpMapCompIdx);
        if (link && link->VertexCount >= 3) length = link->CenterLength(1, link->VertexCount-2);
    }
    if (PerpMapCompType == 2 || PerpRoadDist > length - 30) State = 4;
    car.BackLeft.FricMultiplier = car.BackRight.FricMultiplier = 1;
    if (!PlanRoute()) return;

    auto blocked = [&](f32 height) {
        auto start = matrix.m3;
        auto end = perp.ICS.Matrix.m3;
        start.y += height;
        end.y += height;
        mmIntersection segment;
        segment.InitSegment(start, end, nullptr, 2, 0);
        return PHYS.CollideLOS(&segment, 4, CurCullRoom, PerpCullRoom);
    };
    i32 collision = 0;
    if (!PerpMapCompType || !CurMapCompType)
    {
        if (blocked(3.5f))
        {
            escape(0);
            return;
        }
        CloseInOpenArea();
    }
    else if (DetectAmbientCollision(&collision)) AvoidAmbientCollision(collision);
    else if (perp.SpeedMPH < 25 && Dist2Perp < 75)
    {
        if (blocked(1)) Follow();
        else CloseInRoad();
    }
    else if (auto* cop = DetectCopCollision()) AvoidCopCollision(cop);
    else if (State == 4 || !AIMAP.PlayerCar || AIMAP.PlayerCar->Sim.Trans.GetCurrentGear() == -1 ||
             NumBehaviors <= 0 || NumBehaviors > 4) Follow();
    else
    {
        if (State != LastState || !ApprehendState)
        {
            const auto index = std::clamp(i32(frand()*NumBehaviors), 0, i32(NumBehaviors)-1);
            ApprehendState = BehaviourStates[index];
        }
        switch (ApprehendState)
        {
            case 1: case 2: Push(); break;
            case 3: case 4: Block(); break;
            case 5: case 6: Barricade(); break;
            default:
                *TargetPos = perp.ICS.Matrix.m3;
                Throttle = 1;
                Brake = 0;
                break;
        }
    }

    const auto aim = *TargetPos - matrix.m3;
    Angle = std::atan2(aim ^ matrix.m0, -(aim ^ matrix.m2));
    car.Steering = std::clamp(Angle, -1.0f, 1.0f);
    if (std::abs(Angle) < .05f) car.ICS.AngularMomentum *= CopSteerBoost1;
    car.Engine.Throttle = Throttle;
    car.Brakes = Brake;
    if (Throttle == 1 && car.Speed < 50) car.ICS.LinearMomentum *= CopSpeedBoost;
    if (!StartedChase && Throttle != 0)
    {
        StartedChase = true;
        PoliceCar->Model.CarFlags |= CAR_FLAG_SIREN_ON;
        if (car.PoliceCarAudio) car.PoliceCarAudio->StartSiren();
    }
    chaseLights(car.ICS.World);
    PrevMapCompIdx = CurMapCompIdx;
    PrevMapCompType = CurMapCompType;
    LastState = State;
}
'''


_DRIVE = r'''
// game.asm:113996-114059. flt_6A7BD0 is zero-initialized shared storage.
aiGoalRandomDrive::aiGoalRandomDrive(aiRailSet* rail, aiVehicleSpline* vehicle)
    : Rail(rail), Vehicle(vehicle)
{
    static f32 speedClass {};
    rail->ExheedLimit = 2.0f * speedClass;
    if (--speedClass < 0) speedClass = 4.0f;
    rail->VehicleAccelFactor = 5.0f + 3.0f * frand();
    rail->SeparationDist = 0.5f + 2.5f * frand();
    rail->IntersectionReactDist = 25.0f;
}

void aiGoalRandomDrive::Init()
{
    Rail->CurAccelFactor = Rail->TargetVelocity = 0;
    UpdateCount = 0;
}

// game.asm:115039-115151
void aiGoalRandomDrive::Update()
{
    SolveVelocity();
    auto* path = Rail->CurLink;
    const i32 start = Rail->CurLane * path->VertexCount + 1;
    const f32 length = path->SubSectionLength(start, start + path->VertexCount - 3);
    if (CalcLane && length * .25f < Rail->RoadDist)
    {
        SolveLane();
        ChangeLanes();
        CalcLane = 0;
    }
    if (Vehicle->CurSpeed > 0)
    {
        SolveRailType();
        Vehicle->SolvePositionAndOrientation();
        if (Vehicle->Matrix && AIMAP.PlayerCar)
        {
            const auto delta = Vehicle->Matrix->m3 - AIMAP.PlayerCar->Sim.ICS.Matrix.m3;
            if (delta.x * delta.x + delta.z * delta.z < 625.0f &&
                Vehicle->DetectPlayerZoneCollision() && !Vehicle->IsAmbientBlockingPlayer())
            {
                Vehicle->LastState = Vehicle->State;
                Vehicle->State = 8;
                UpdateCount = 0;
                return;
            }
        }
    }
    ++Vehicle->CurReactTicks;
    aiGoal::Update();
}

b32 aiGoalRandomDrive::Context() { return Vehicle->State == 2; }
b32 aiGoalRandomDrive::Priority() { return true; }

// game.asm:74340-74373 and 117810-117900
i32 aiPath::NumVehiclesAfterDist(i32 lane, f32 distance)
{
    if (lane < 0 || lane >= NumLanes || lane >= 4) return 0;
    auto* car = Splines[lane];
    i32 count = 0;
    while (count < NumVehicles[lane] && car && car->RailSet.RoadDist > distance)
    {
        car = car->Prev[lane];
        ++count;
    }
    return count;
}

void aiGoalRandomDrive::SolveLane()
{
    auto* road = Rail->CurLink;
    const i32 lane = Rail->CurLane;
    const i32 n = road->VertexCount;
    if (lane < 0 || lane >= road->NumLanes || lane >= 4 || road->CenterLength(1, n-2) <= 60.0f) return;
    const f32 quarter = road->SubSectionLength(lane*n+1, (lane+1)*n-2) * .25f;
    i32 count = road->NumVehiclesAfterDist(lane, quarter);
    if (lane > 0 && count > road->NumVehicles[lane-1])
    {
        Rail->TargetLane = static_cast<i16>(lane-1);
        count = road->NumVehiclesAfterDist(lane-1, quarter);
    }
    if (lane+1 < road->NumLanes && count > road->NumVehiclesAfterDist(lane+1, quarter))
        Rail->TargetLane = static_cast<i16>(lane+1);
}

void aiGoalRandomDrive::Dump()
{
    Displayf("CalcLane: %d", CalcLane);
    Displayf("Stopped: %d", Stopped);
}
'''


_RESET = r'''
// game.asm:72489-72581, 74087-74129, 74444-74470
f32 aiPath::SubSectionDist(f32 distance, i32 lane)
{
    if (lane < 0 || lane >= NumLanes + NumSidewalks || VertexCount < 2 || !SubSectionOffsets) return -1;
    const auto base = lane * VertexCount;
    const auto length = SubSectionLength(base+1, base+VertexCount-1);
    distance = distance <= 0 ? 0 : std::min(distance, length);
    auto* offsets = SubSectionOffsets + base;
    for (i32 i = 1; i < VertexCount; ++i)
        if (distance <= offsets[i] - offsets[1] + 1e-5f)
            return distance - (offsets[i-1] - offsets[1]);
    return -1;
}

void aiPath::SubSectionPt(Vector3& point, i32 lane, i32 vertex, f32 distance)
{
    if (lane < 0 || lane >= NumLanes + NumSidewalks || vertex < 1 || vertex >= VertexCount) return;
    const auto i = lane * VertexCount + vertex;
    const auto length = SubSectionLength(i-1, i);
    const auto t = length > 0 ? 1.0f - distance / length : 0.0f;
    point = LaneVertices[i-1] + (LaneVertices[i] - LaneVertices[i-1]) * t;
}

void aiPath::PushVehicle(aiVehicleSpline* car, i32 lane)
{
    if (!car || lane < 0 || lane >= NumLanes || lane >= 4 || NumVehicles[lane] == INT16_MAX) return;
    auto* tail = Vehicles[lane];
    if (tail == car) return;
    if (tail) tail->Prev[lane] = car;
    else Splines[lane] = car;
    Vehicles[lane] = car;
    car->Next[lane] = tail;
    car->Prev[lane] = nullptr;
    ++NumVehicles[lane];
}

namespace {
bool canDrive(const aiPath* path, i32 lane)
{
    return path && lane >= 0 && lane < path->NumLanes && lane < 4 && path->VertexCount >= 4;
}

f32 entryDistance(aiRailSet& rail)
{
    auto& path = *rail.CurLink;
    const i32 base = rail.TargetLane * path.VertexCount;
    return path.SubSectionLength(base+1, base+path.VertexCount-2) - rail.FrontBumperDist;
}

f32 turnEndpoints(aiRailSet& rail, Vector3& start, Vector3& end, bool bumper)
{
    auto& path = *rail.CurLink;
    auto& next = *rail.NextLink;
    const i32 last = path.VertexCount-2;
    if (bumper) path.IntersectionEntryPt(start, rail.TargetLane, rail.FrontBumperDist);
    else start = path.LaneVertices[rail.TargetLane * path.VertexCount + last];
    start += path.VertXDirs[last] * rail.LaneRandomness;
    end = next.LaneVertices[rail.NextLane * next.VertexCount+1] + next.VertXDirs[1] * rail.LaneRandomness;
    return std::abs(start.x - end.x) + std::abs(start.z - end.z);
}

void laneCurve(aiRailSet& rail, i32 segment, bool entry, bool exit = true, bool incoming = false)
{
    auto& path = *rail.CurLink;
    const i32 lane = rail.TargetLane;
    const i32 base = lane * path.VertexCount;
    rail.TurnDist = path.SubSectionLength(base+segment-1, base+segment);
    auto vertex = [&](i32 i) {
        return path.LaneVertices[base+i] + path.VertXDirs[i] * rail.LaneRandomness;
    };
    Vector3 a = vertex(segment-1), b, from, to;
    if (entry)
    {
        rail.TurnDist -= rail.FrontBumperDist;
        if (incoming) path.IntersectionEntryPt(b, lane, rail.FrontBumperDist);
        else path.SubSectionPt(b, lane, segment, rail.FrontBumperDist);
        b += path.VertXDirs[segment] * rail.LaneRandomness;
        path.SubSectionDir(from, segment-1, lane, rail.TurnDist);
        path.IntersectionEntryVector(to, rail.TurnDist);
    }
    else
    {
        b = vertex(segment);
        if (exit && segment == 2) path.IntersectionExitVector(from, rail.TurnDist);
        else path.SubSectionDir(from, segment-1, lane, rail.TurnDist);
        path.SubSectionDir(to, segment, lane, rail.TurnDist);
    }
    rail.ComputeXZCurve(a, b, from, to);
}

void turnCurve(aiRailSet& rail, Vector3& start, Vector3& end)
{
    Vector3 from, to;
    rail.CurLink->IntersectionEntryVector(from, rail.TurnDist);
    rail.NextLink->IntersectionExitVector(to, rail.TurnDist);
    rail.ComputeXZCurve(start, end, from, to);
}
}

// game.asm:114062-115036
void aiGoalRandomDrive::Reset()
{
    Stopped = 0;
    Rail->EnterInt = 0;
    if (!Vehicle->Inst || !Vehicle->Matrix || !canDrive(Rail->CurLink, Rail->TargetLane)) return;
    Vehicle->Inst->ClearFlags(INST_FLAG_80);
    auto limit = entryDistance(*Rail);
    CalcLane = Rail->RoadDist <= limit * .25f;
    Vector3 start, end;
    f32 turn = 0;
    if (canDrive(Rail->NextLink, Rail->NextLane))
    {
        turn = turnEndpoints(*Rail, start, end, false);
        if (Rail->RoadDist > limit + turn)
        {
            Rail->IntersectionReactDist = 25;
            Rail->RoadDist -= limit + turn;
            Rail->CurLink->PopVehicle(Vehicle, Rail->TargetLane);
            Rail->NextLink->PushVehicle(Vehicle, Rail->NextLane);
            Rail->CurLane = Rail->TargetLane = Rail->NextLane;
            Rail->CurLink = Rail->NextLink;
            if (!AIMAP.ChooseNextLaneLink(Rail)) Rail->NextLink = nullptr;
            limit = entryDistance(*Rail);
            turn = canDrive(Rail->NextLink, Rail->NextLane) ? turnEndpoints(*Rail, start, end, true) : 0;
        }
    }
    auto& path = *Rail->CurLink;
    if (Rail->RoadDist < limit || turn <= 0 || !path.Sink)
    {
        if (!canDrive(&path, Rail->CurLane)) return;
        const auto segment = path.Index(Rail->RoadDist, Rail->TargetLane);
        if (segment <= 0 || segment >= path.VertexCount) return;
        Rail->SSIdx = static_cast<i16>(segment);
        Rail->SubSectionDist = path.SubSectionDist(Rail->RoadDist, Rail->TargetLane);
        laneCurve(*Rail, segment, segment > path.VertexCount-3);
        Rail->RailType = 0;
        const i32 position = Rail->CurLane * path.VertexCount + segment;
        const auto& a = path.LaneVertices[position-1];
        const auto& b = path.LaneVertices[position];
        Vehicle->Matrix->m3 = a + (b-a) * (Rail->TurnDist > 0 ? Rail->SubSectionDist / Rail->TurnDist : 0.0f);
    }
    else
    {
        Rail->SubSectionDist = Rail->RoadDist - limit;
        Rail->TurnDist = turn;
        turnCurve(*Rail, start, end);
        Rail->RailType = 1;
        Vehicle->Matrix->m3 = path.Sink->Pos;
    }
    Rail->WaitCount = 9999;
    Vehicle->CurReactTicks = 0;
    Vehicle->OOTurnDist = Rail->TurnDist > 0 ? 1.0f / Rail->TurnDist : 0;
    Vehicle->SolvePositionAndOrientation();
    CullCity()->ReparentObject(Vehicle->Inst);
}

// game.asm:116473-117807. Consume one completed curve per simulation tick.
void aiGoalRandomDrive::SolveRailType()
{
    if (Rail->SubSectionDist <= Rail->TurnDist || !canDrive(Rail->CurLink, Rail->TargetLane)) return;
    const f32 carry = Rail->SubSectionDist - Rail->TurnDist;
    auto continueRoad = [&] {
        Rail->RailType = 0;
        if (Vehicle->Inst) Vehicle->Inst->Indicators = 0;
    };
    auto* path = Rail->CurLink;
    switch (Rail->RailType)
    {
        case 2: // finishing a lane change
        {
            Rail->RoadDist = Rail->ResumeDist + carry;
            const i32 segment = path->Index(Rail->RoadDist, Rail->TargetLane);
            if (segment <= 0 || segment >= path->VertexCount) return;
            Rail->SSIdx = static_cast<i16>(segment);
            Rail->SubSectionDist = path->SubSectionDist(Rail->RoadDist, Rail->TargetLane);
            laneCurve(*Rail, segment, segment > path->VertexCount-3, false);
            path->RemoveVehicle(Vehicle, Rail->CurLane);
            Rail->CurLane = Rail->TargetLane;
            if (!AIMAP.ChooseNextLaneLink(Rail)) Rail->NextLink = nullptr;
            continueRoad();
            break;
        }
        case 1: // leaving an intersection
        {
            Stopped = 0;
            Rail->WaitCount = 9999;
            Rail->EnterInt = 0;
            CalcLane = 1;
            Rail->IntersectionReactDist = 25.0f;
            path->PopVehicle(Vehicle, Rail->CurLane);
            Rail->CurLane = Rail->TargetLane = Rail->NextLane;
            if (canDrive(Rail->NextLink, Rail->NextLane) && AIMAP.FindAmbAppRoad(Rail->NextLink->Id))
                Rail->CurLink = Rail->NextLink;
            else if (path->OncomingPath != path && canDrive(path->OncomingPath, 0) &&
                     !path->OncomingPath->IsBlocked && !path->HasBridge)
            {
                Rail->CurLink = path->OncomingPath;
                Rail->CurLane = Rail->TargetLane =
                    static_cast<i16>(std::clamp<i32>(Rail->CurLane, 0, Rail->CurLink->NumLanes - 1));
            }
            else
            {
                if (auto* inst = Vehicle->Inst; inst && inst->ChainId >= 0)
                {
                    if (auto* entity = inst->GetEntity()) entity->DetachMe();
                    CullCity()->ObjectsChain.Unparent(inst);
                }
                AIMAP.AddAmbient(Vehicle);
                return;
            }
            Rail->CurLink->PushVehicle(Vehicle, Rail->CurLane);
            if (!AIMAP.ChooseNextLaneLink(Rail)) Rail->NextLink = nullptr;
            Rail->SSIdx = 2;
            Rail->SubSectionDist = Rail->RoadDist = carry;
            laneCurve(*Rail, 2, false);
            continueRoad();
            break;
        }
        case 0: // moving along the current road
        {
            const i32 segment = ++Rail->SSIdx;
            Rail->SubSectionDist = carry;
            const bool entry = segment > path->VertexCount - 3;
            const i32 index = Rail->TargetLane * path->VertexCount + segment;
            if (entry && (segment > path->VertexCount - 2 ||
                          path->SubSectionLength(index-1, index) <= Rail->FrontBumperDist))
            {
                if (!canDrive(Rail->NextLink, Rail->NextLane))
                {
                    Rail->SSIdx = static_cast<i16>(path->VertexCount - 2);
                    Rail->SubSectionDist = Rail->TurnDist;
                    Vehicle->CurSpeed = 0;
                    return;
                }
                Vector3 a, b;
                Rail->TurnDist = turnEndpoints(*Rail, a, b, true);
                turnCurve(*Rail, a, b);
                Rail->RailType = 1;
            }
            else laneCurve(*Rail, segment, entry, false, true);
            break;
        }
        default: Displayf("ERROR: Unknown aiVehicle::m_nRailType 1"); break;
    }
    Vehicle->OOTurnDist = Rail->TurnDist > 0 ? 1.0f / Rail->TurnDist : 0;
}

// game.asm:117903-118372
void aiGoalRandomDrive::ChangeLanes()
{
    const i32 current = Rail->CurLane, target = Rail->TargetLane;
    auto* path = Rail->CurLink;
    if (current == target || !canDrive(path, current) || !canDrive(path, target)) return;
    const i32 n = path->VertexCount, src = current*n, dst = target*n;
    const i32 index = path->Index(Rail->RoadDist, current);
    if (index <= 0 || index >= n) return;
    const f32 remaining = path->SubSectionLength(src+1, src+index) - Rail->RoadDist;
    const f32 position = path->SubSectionLength(dst+1, dst+index) - remaining;
    const f32 length = path->SubSectionLength(src+1, src+n-2) - Rail->FrontBumperDist;
    const f32 end = 30.0f + length * .25f;
    const i32 waypoint = path->Index(end, current);
    if (waypoint <= 0 || waypoint >= n) return;
    // Keep the original destination-lane origin for both arc comparisons.
    const f32 tail = path->SubSectionLength(dst+1, src+waypoint) - end;
    const f32 resume = path->SubSectionLength(dst+1, dst+waypoint) - tail;
    const i32 segment = path->Index(resume, target);
    if (segment <= 0 || segment >= n || !(resume > Rail->RoadDist))
    {
        Rail->TargetLane = Rail->CurLane;
        return;
    }

    Vector3 p, q, from, to;
    Rail->SolveXZCurve(p, from, Rail->SubSectionDist * Vehicle->OOTurnDist);
    f32 span = path->SubSectionLength(dst+segment-1, dst+segment);
    Vector3 a = path->LaneVertices[dst+segment-1], b, tangentA, tangentB;
    if (segment > n - 3)
    {
        span += Rail->BackBumperDist;
        path->SubSectionPt(b, target, segment, Rail->FrontBumperDist);
        path->SubSectionDir(tangentA, segment-1, target, span);
        path->IntersectionEntryVector(tangentB, span);
    }
    else
    {
        b = path->LaneVertices[dst+segment];
        path->SubSectionDir(tangentA, segment-1, target, span);
        path->SubSectionDir(tangentB, segment, target, span);
    }
    if (!(span > 0))
    {
        Rail->TargetLane = Rail->CurLane;
        return;
    }
    a += path->VertXDirs[segment-1] * Rail->LaneRandomness;
    b += path->VertXDirs[segment] * Rail->LaneRandomness;
    path->AddVehicle(Vehicle, target, position);
    Rail->ResumeDist = resume;
    Rail->ComputeXZCurve(a, b, tangentA, tangentB);
    Rail->SolveXZCurve(q, to, path->SubSectionDist(resume, target) / span);
    Rail->SubSectionDist = 0;
    Rail->TurnDist = resume - Rail->RoadDist;
    Vehicle->OOTurnDist = 1.0f / Rail->TurnDist;
    if (from.Mag2() > 0) from *= from.InvMag() * Rail->TurnDist;
    if (to.Mag2() > 0) to *= to.InvMag() * Rail->TurnDist;
    Rail->ComputeXZCurve(p, q, from, to);
    if (Vehicle->Inst) Vehicle->Inst->Indicators = target > current ? 2 : 1;
    Rail->RailType = 2;
}
'''


_DISTANCE = r'''
// game.asm:112875-113369
i32 aiVehicleSpline::IsAmbientBlockingPlayer()
{
    const i32 lane = RailSet.TargetLane;
    if (!AIMAP.PlayerCar || !Matrix || lane < 0 || lane >= 4 || !Next[lane] || !Next[lane]->Matrix)
        return 0;
    const auto toPlayer = Matrix->m3 - AIMAP.PlayerCar->Sim.ICS.Matrix.m3;
    const auto toFront = Matrix->m3 - Next[lane]->Matrix->m3;
    return (toFront ^ Matrix->m2) < (toPlayer ^ Matrix->m2);
}

f32 aiVehicleSpline::TotLength()
{
    return RailSet.SeparationDist + RailSet.BackBumperDist + RailSet.FrontBumperDist;
}

f32 aiVehicleSpline::DistanceToVehicle(aiVehicleSpline* other)
{
    if (!other) return 9999;
    const auto& self = RailSet;
    const auto& front = other->RailSet;
    auto* road = self.CurLink;
    if (!road || !front.CurLink) return 9999;
    const auto afterTurn = self.TurnDist - self.SubSectionDist + front.RoadDist;
    if (front.CurLink->Id != road->Id) return afterTurn;
    const auto lane = self.CurLane, ahead = front.CurLane;
    const i32 n = road->VertexCount;
    const i32 start = ahead*n+1;
    if (front.RailType == 3 && self.RailType >= 0 && self.RailType <= 2)
        return Matrix && other->Matrix ? Matrix->m3.Dist(other->Matrix->m3) : 9999;
    switch (self.RailType)
    {
        case 0:
            if (front.RailType == 0 || front.RailType == 1) return front.RoadDist - self.RoadDist;
            if (front.RailType == 2)
            {
                if (!canDrive(road, lane) || !canDrive(road, ahead)) return 9999;
                const auto length = road->SubSectionLength(start, (ahead+1)*n-2);
                auto position = front.SubSectionDist + (length-self.FrontBumperDist) * .25f;
                if (lane != ahead)
                {
                    if (length <= 0) return 9999;
                    position *= road->SubSectionLength(start, (lane+1)*n-2) / length;
                }
                return position - self.RoadDist;
            }
            break;
        case 1:
            if (front.RailType == 0) return afterTurn;
            if (front.RailType == 1)
                return road->Sink == front.CurLink->Sink ? front.SubSectionDist - self.SubSectionDist : 9999;
            if (front.RailType == 2) return 9999;
            break;
        case 2:
            if (front.RailType == 0 || front.RailType == 1)
                return afterTurn - self.ResumeDist;
            if (front.RailType == 2)
            {
                if (!canDrive(road, lane) || !canDrive(road, ahead)) return 9999;
                const auto index = road->Index(front.RoadDist, ahead);
                if (index < 0 || index >= n) return 9999;
                const auto tail = road->SubSectionLength(start, ahead*n+index) - front.RoadDist;
                return road->SubSectionLength(start, lane*n+index) - self.RoadDist - tail;
            }
            break;
    }
    Displayf("ERROR: DistanceToVehicle %d", self.RailType >= 0 && self.RailType <= 2 ? self.RailType+1 : 4);
    return 9999;
}

f32 aiVehicleSpline::DistanceToIntersection()
{
    if (RailSet.RailType == 1 || !canDrive(RailSet.CurLink, RailSet.TargetLane)) return 9999;
    if (RailSet.RailType == 0) return entryDistance(RailSet) - RailSet.RoadDist;
    if (RailSet.RailType == 2)
        return entryDistance(RailSet) + RailSet.TurnDist - RailSet.SubSectionDist - RailSet.ResumeDist;
    Displayf("ERROR: Unknown rail type. 1");
    return 9999;
}
'''


_VELOCITY = r'''
// game.asm:74664-74737
i32 aiPath::RoadCapacity(aiVehicleSpline* car, i32 lane)
{
    if (!car || lane < 0 || lane >= NumLanes || lane >= 4) return 0;
    auto* tail = Vehicles[lane];
    if (!tail) return 1;
    const auto& rail = car->RailSet;
    if (!canDrive(rail.CurLink, rail.TargetLane)) return 0;
    f32 required = tail->RailSet.BackBumperDist;
    auto* ahead = car->Next[rail.TargetLane];
    for (i32 guard = 0; ahead && guard < INT16_MAX; ++guard)
    {
        auto& other = ahead->RailSet;
        if (other.CurLink != rail.CurLink || rail.RoadDist >= other.RoadDist) break;
        if (other.NextLink == rail.NextLink) required += ahead->TotLength();
        if (!canDrive(other.CurLink, other.TargetLane)) break;
        ahead = ahead->Next[other.TargetLane];
    }
    return tail->RailSet.RoadDist > required + car->TotLength();
}

// game.asm:115788-116024
i32 aiGoalRandomDrive::OkayToEnterIntersection()
{
    auto* road = Rail->CurLink;
    if (road->AlwaysGo)
    {
        for (i32 i = 0; i < AIMAP.NumPaths; ++i) AIMAP.Path(i)->ResetVehicleReactTicks();
        return 1;
    }
    if (road->AlwaysStop) return 0;
    auto* junction = road->Sink;
    switch (road->IntersectionType)
    {
        case AI_INTERSECTION_STOP:
        {
            if (!junction || Vehicle->CurSpeed >= .5f || Vehicle->DistanceToIntersection() >= 1.5f) return 0;
            if (!Stopped)
            {
                Stopped = 1;
                Rail->WaitCount = AIMAP.UpdateCount;
            }
            i32 first = 99999;
            aiVehicleSpline* next = nullptr;
            for (i32 i = 0; i < junction->NumSourcePaths; ++i)
            {
                auto* source = junction->SourcePath(i);
                for (i32 lane = 0; lane < source->NumLanes && lane < 4; ++lane)
                {
                    auto* car = source->Splines[lane];
                    if (car && car->RailSet.WaitCount < first)
                    {
                        first = car->RailSet.WaitCount;
                        next = car;
                        break;
                    }
                }
            }
            if (!next) return 0;
            if (next == Vehicle) return 1;
            if (next->RailSet.CurLink != Vehicle->RailSet.CurLink) return 0;
            for (i32 lane = 0; lane < road->NumLanes && lane < 4; ++lane)
                if (road->Splines[lane] == Vehicle) return 1;
            return 0;
        }
        case AI_INTERSECTION_TRAFFIC_LIGHT:
        {
            auto* set = junction ? junction->TrafficLights : nullptr;
            const i32 index = road->StopLightIndex;
            return set && index >= 0 && index < set->Count && set->Lights[index]->State == 3;
        }
        case AI_INTERSECTION_YIELD:
            Displayf("ERROR: Yield - Unsuported destination intersection control type");
            return 0;
        case AI_INTERSECTION_CONTINUE:
            Vehicle->ResetReactTicks();
            return 1;
        default:
            Displayf("ERROR: Unknown intersection control type.");
            return 0;
    }
}

// game.asm:116027-116236
i32 aiGoalRandomDrive::AnyVehiclesComingThisWay()
{
    auto* road = Rail->CurLink;
    if (!Rail->NextLink || !road->Sink || !Vehicle->Matrix ||
        road->NumLanes == 4 || Rail->NextLink->NumLanes == 4) return 0;
    const auto& pose = *Vehicle->Matrix;
    for (i32 i = 0; i < road->Sink->NumSourcePaths; ++i)
    {
        auto* source = road->Sink->SourcePath(i);
        if (!source || source == road) continue;
        for (i32 lane = 0; lane < source->NumLanes && lane < 4; ++lane)
        {
            auto* car = source->Splines[lane];
            if (!car || !car->RailSet.EnterInt) continue;
            auto& other = car->RailSet;
            if (!canDrive(other.CurLink, other.CurLane) || !canDrive(other.NextLink, other.NextLane)) continue;
            const auto& a = other.CurLink->LaneVertices[(other.CurLane+1)*other.CurLink->VertexCount-2];
            const auto& b = other.NextLink->LaneVertices[other.NextLane*other.NextLink->VertexCount+1];
            if ((((a - pose.m3) ^ pose.m0) < 0) != (((b - pose.m3) ^ pose.m0) < 0)) return 1;
        }
    }
    return 0;
}

// game.asm:116239-116470
void aiGoalRandomDrive::AvoidCollision(aiVehicleSpline* other, f32 distance)
{
    const auto& front = other->RailSet;
    auto& speed = Vehicle->CurSpeed;
    const f32 length = Rail->FrontBumperDist + front.BackBumperDist;
    if (distance < length)
    {
        if (front.RailType == 2) Rail->CurAccelFactor = -speed * speed / 6.0f;
        else Rail->CurAccelFactor = speed = 0;
        Rail->TargetVelocity = 0;
        return;
    }
    const auto desired = length + Rail->SeparationDist;
    if (other->CurSpeed > speed)
        Rail->CurAccelFactor = Rail->VehicleAccelFactor;
    else if (distance < desired)
    {
        speed *= .75f;
        if (front.CurAccelFactor <= 0)
        {
            Rail->CurAccelFactor = Rail->TargetVelocity = 0;
            return;
        }
        Rail->CurAccelFactor = std::min(front.CurAccelFactor, Rail->VehicleAccelFactor);
    }
    else
    {
        const bool changing = Rail->RailType == front.RailType &&
                              (Rail->RailType == 1 || Rail->RailType == 2);
        const f32 gap = distance - desired - (changing ? 2.0f : 0.0f);
        if (gap > 0) Rail->CurAccelFactor = (other->CurSpeed * other->CurSpeed - speed*speed) / (2*gap);
        else
        {
            speed = other->CurSpeed;
            Rail->CurAccelFactor = 0;
        }
    }
    Rail->TargetVelocity = std::min(other->CurSpeed, Rail->CurLink->SpeedLimit + Rail->ExheedLimit);
}

// game.asm:115154-115785
void aiGoalRandomDrive::SolveVelocity()
{
    if (!canDrive(Rail->CurLink, Rail->TargetLane)) return;
    auto& rail = *Rail;
    auto& speed = Vehicle->CurSpeed;
    const f32 intersection = Vehicle->DistanceToIntersection();
    const f32 limit = rail.CurLink->SpeedLimit + rail.ExheedLimit;
    auto* ahead = Vehicle->Next[rail.TargetLane];
    f32 distance = 99999;
    auto ready = [&] { return Vehicle->CurReactTicks > Vehicle->TotReactTicks; };
    auto accelerate = [&] {
        rail.CurAccelFactor = rail.VehicleAccelFactor;
        rail.TargetVelocity = limit + .0001f;
    };
    auto follow = [&](aiVehicleSpline* front, bool positiveOnly) {
        if (front && (!positiveOnly || distance > 0) && distance < 20)
        {
            if (ready()) AvoidCollision(front, distance);
        }
        else if (rail.TargetVelocity < limit || rail.CurAccelFactor < rail.VehicleAccelFactor)
            accelerate();
    };

    if (intersection < rail.IntersectionReactDist && intersection > 0 && rail.RailType != 1)
    {
        if (!rail.EnterInt && OkayToEnterIntersection())
        {
            if (rail.NextLink && rail.NextLink->RoadCapacity(Vehicle, rail.NextLane))
            {
                if (!AnyVehiclesComingThisWay())
                {
                    rail.EnterInt = 1;
                    if (speed < .01f && intersection < .5f)
                        Vehicle->CurReactTicks = static_cast<i16>(Vehicle->TotReactTicks - 3);
                }
            }
            else AIMAP.ChooseNextLaneLink(&rail);
        }
        if (rail.EnterInt)
        {
            if (ahead)
            {
                distance = Vehicle->DistanceToVehicle(ahead);
                if (distance < 20)
                {
                    if (ahead->RailSet.TargetVelocity != rail.TargetVelocity && ready())
                        AvoidCollision(ahead, distance);
                }
                else if (ready())
                {
                    if (rail.TargetVelocity < limit) accelerate();
                    else if (rail.TargetVelocity > 0 && rail.CurAccelFactor == 0)
                        rail.CurAccelFactor = rail.VehicleAccelFactor;
                }
            }
            else if (ready() && rail.TargetVelocity < limit) accelerate();
        }
        else
        {
            auto* queued = ahead && ahead->State == 7 ? ahead->Next[rail.TargetLane] : ahead;
            if (queued && !queued->RailSet.EnterInt && queued->RailSet.CurLink == rail.CurLink)
            {
                distance = Vehicle->DistanceToVehicle(ahead);
                follow(ahead, false);
            }
            else if (ready() && speed <= 2 && intersection > 1)
            {
                speed = 2;
                rail.IntersectionReactDist = 5;
                accelerate();
            }
            else if (rail.TargetVelocity != 0)
            {
                const auto gap = intersection - .25f;
                if (gap > 0) rail.CurAccelFactor = -speed * speed / (2 * gap);
                else rail.CurAccelFactor = speed = 0;
                rail.TargetVelocity = 0;
            }
            else if (speed < .2f && intersection < .5f) speed = 0;
        }
        if (rail.NextLink && Vehicle->Inst)
        {
            const auto turn = rail.SolveTurnType(rail.CurLink, rail.NextLink);
            if (turn == 0 || turn == 1) Vehicle->Inst->Indicators = turn ? 1 : 2;
        }
    }
    else if (ahead)
    {
        distance = Vehicle->DistanceToVehicle(ahead);
        follow(ahead, false);
    }
    else if (rail.RailType == 1 && canDrive(rail.NextLink, rail.NextLane))
    {
        auto* closest = rail.NextLink->Vehicles[rail.NextLane];
        if (closest && closest != Vehicle) distance = Vehicle->DistanceToVehicle(closest);
        for (i32 i = 0; i < rail.CurLink->NumLanes; ++i)
        {
            auto* car = rail.CurLink->Splines[i];
            if (!car || car == Vehicle || car->RailSet.RailType != 1 ||
                car->RailSet.NextLink != rail.NextLink || car->RailSet.NextLane != rail.NextLane) continue;
            const auto gap = Vehicle->DistanceToVehicle(car);
            if (gap < distance)
            {
                distance = gap;
                closest = car;
            }
        }
        follow(closest, true);
    }
    else if (rail.TargetVelocity < limit) accelerate();

    const auto dt = Sim()->GetUpdateDelta() * AIMAP.SpeedRacerCheat;
    speed += dt * rail.CurAccelFactor;
    if ((speed < rail.TargetVelocity + .05f && rail.CurAccelFactor < 0) ||
        (speed > rail.TargetVelocity && rail.CurAccelFactor > 0))
    {
        speed = rail.TargetVelocity;
        rail.CurAccelFactor = 0;
    }
    if (ahead && ahead->CurSpeed < .01f && speed < .01f && distance < 20) Vehicle->CurReactTicks = 0;
    rail.SubSectionDist += speed * dt;
    rail.RoadDist += speed * dt;
}
'''
