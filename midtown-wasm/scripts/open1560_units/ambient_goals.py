"""Pinned Open1560 ambient collision, avoidance and rail recovery goals."""
from hashlib import sha256


def _layout(size, fields, vector=False):
    def patch(text):
        marker = f"    u8 gap8[{size}];"
        if text.count(marker) != 1:
            raise ValueError("Unexpected ambient goal layout")
        if vector:
            header = '#include "aiGoal.h"'
            if text.count(header) != 1:
                raise ValueError("Missing ambient goal header")
            text = text.replace(header, header + '\n#include "vector7/vector3.h"')
        return text.replace(marker, fields)
    return patch


PORTS = {
    "mmai/aiGoalCollision.h": (
        "c1b0efdcdee5715e30a44d55eb57f2b9cf027a461cea842b314a597edf020a6b",
        _layout("0x8", """    aiVehicleSpline* Vehicle;
    aiRailSet* Rail;""")),
    "mmai/aiGoalRegainRail.h": (
        "c9b18640bb1e79636eaeb80a243b59ea3372f4365b29d4aae2d263cceb019b2e",
        _layout("0x20", """    aiRailSet* Rail;
    aiVehicleSpline* Vehicle;
    Vector3 StartPos {};
    f32 RoadDist {};
    f32 RegainDist {30.0f};
    i16 OkToGo {};""", vector=True)),
    "mmai/aiGoalAvoidPlayer.h": (
        "d2bfff2e5b4c7ab682030a330d82ae8d7dcb8eb7e80061696f88e897b103f381",
        _layout("0x14", """    f32 Side {};
    f32 Heading {};
    f32 PlayerSideReactDist {};
    aiRailSet* Rail;
    aiVehicleAmbient* Vehicle;""")),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected ambient goals assembly")
    return _HEADERS + _COLLISION + _REGAIN + _AVOID + _SPLINE


_HEADERS = r'''
#include "agiworld/meshset.h"
#include "arts7/sim.h"
#include "data7/printer.h"
#include "mmai/aiGoalAvoidPlayer.h"
#include "mmai/aiGoalCollision.h"
#include "mmai/aiGoalRegainRail.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmai/aiVehicleMGR.h"
#include "mmcar/car.h"
#include "mmcity/cullcity.h"
#include "mmcity/portal.h"
#include "mmdyna/isect.h"
#include "mmdyna/poly.h"
#include "mmphysics/phys.h"
#include "vector7/const.h"
#include "vector7/randmath.h"
#include <algorithm>
#include <cmath>

static_assert(sizeof(aiGoalCollision) == 0x10 && offsetof(aiGoalCollision, Vehicle) == 8);
static_assert(sizeof(aiGoalRegainRail) == 0x28 && offsetof(aiGoalRegainRail, OkToGo) == 0x24);
static_assert(sizeof(aiGoalAvoidPlayer) == 0x1c && offsetof(aiVehicleInstance, Indicators) == 0x1e);
static_assert(offsetof(aiPath, HasBridge) == 0x22 && offsetof(aiPath, IsDivided) == 0x1c);
static_assert(offsetof(aiVehicleSpline, Tries) == 0xc0 && offsetof(aiRailSet, SubSectionDist) == 0x1c);
'''


_COLLISION = r'''
// game.asm 134368-134460.
aiGoalCollision::aiGoalCollision(aiRailSet* rail, aiVehicleSpline* vehicle)
    : Vehicle(vehicle), Rail(rail)
{}

void aiGoalCollision::Init() { UpdateCount = 0; }
void aiGoalCollision::Reset() { Vehicle->Inst->Indicators = 3; }
b32 aiGoalCollision::Context() { return Vehicle->State == 6; }
b32 aiGoalCollision::Priority() { return true; }

void aiGoalCollision::Update()
{
    ++UpdateCount;
    auto* instance = Vehicle->Inst;
    if (auto* active = static_cast<aiVehicleActive*>(instance->GetEntity()))
        *Vehicle->Matrix = active->ICS.Matrix;
    if (instance->TestFlags(INST_FLAG_40))
        PHYS.DeclareMover(instance, 1, 8);
}
'''


_REGAIN = r'''
// game.asm 133574-134365.
aiGoalRegainRail::aiGoalRegainRail(aiRailSet* rail, aiVehicleSpline* vehicle)
    : Rail(rail), Vehicle(vehicle)
{}

void aiGoalRegainRail::Init()
{
    UpdateCount = 0;
    Vehicle->Tries = 1;
    StartPos = {0, 0, 0};
}

void aiGoalRegainRail::Reset()
{
    auto& matrix = *Vehicle->Matrix;
    if (StartPos.Dist2(matrix.m3) > 1)
    {
        Vehicle->Tries = 1;
        StartPos = matrix.m3;
    }
    else ++Vehicle->Tries;

    auto* cell = CullCity()->RenderWeb.GetStartCell(matrix.m3, nullptr, nullptr);
    if (!cell)
    {
        Vehicle->State = 6;
        return;
    }

    auto* current = Rail->CurLink;
    auto stop = [&] {
        Vehicle->LastState = Vehicle->State;
        Vehicle->State = 10;
    };
    // Use the current road in an unmarked cell. Otherwise the first
    // intersection or road with a sidewalk determines how to rejoin.
    PtlPath* choice = nullptr;
    for (i32 i = 0; cell->PtlPaths && i < cell->NumPtlPaths; ++i)
    {
        auto* component = cell->PtlPaths[i];
        if (!component) continue;
        auto* road = component->Type == 1 && component->PathId >= 0 && component->PathId < AIMAP.NumPaths
            ? AIMAP.Path(component->PathId) : nullptr;
        if (component->Type == 2 || (road && road->NumSidewalks))
        {
            choice = component;
            break;
        }
    }

    if (!choice || choice->Type == 1)
    {
        i16 vertex {}, lane {};
        f32 side {};
        const i16 pathId = i16(AIMAP.DetermineRoadPosInfo(matrix, Rail, &vertex, &RoadDist, &lane,
            &side, choice ? choice->PathId : current->Id));
        for (i32 i = 0; i < 4; ++i)
            current->RemoveVehicle(Vehicle, i);

        if (choice && current->NumLanes == 4 && current->OncomingPath && current->OncomingPath->Id == pathId)
            stop();
        else
        {
            auto* road = pathId >= 0 && pathId < AIMAP.NumPaths ? AIMAP.Path(pathId) : nullptr;
            if (!road)
            {
                Warningf("CurLink has been set to NULL");
                Vehicle->State = 6;
                return;
            }
            Rail->CurLink = road;
            if (choice && (road->IsBlocked || road->HasBridge))
                stop();
            else
            {
                AIMAP.ChooseNextLaneLink(Rail);
                if (choice && lane >= road->NumLanes)
                {
                    Rail->TargetLane = Rail->CurLane = i16(road->NumLanes - 1);
                    road->RoadDistance(matrix.m3, &vertex, &RoadDist, Rail->CurLane, &side);
                }
                else Rail->TargetLane = Rail->CurLane = lane;
                RegainDist = 30.0f;
                // flt_61BD40 is negative thirty in the pinned source.
                road->AddVehicle(Vehicle, Rail->CurLane, RoadDist + 30.0f);
            }
        }
    }
    else
    {
        const bool freeway = current->NumLanes == 4 ||
            (current->NumLanes == 1 && Rail->NextLink && Rail->NextLink->NumLanes == 4);
        auto* next = freeway ? AIMAP.PredictAmbFreewayIntersectionPath(choice->PathId, matrix)
                             : AIMAP.PredictAmbIntersectionPath(choice->PathId, matrix);
        Rail->NextLink = next;
        if (!next)
        {
            Warningf("Next Link has been set to NULL, regainrail.c");
            Vehicle->State = 6;
            return;
        }
        if (next->VertexCount <= 1)
        {
            Warningf("Returning a NULL VertZDir vector.");
            Warningf("Bad Idx: %d, Path Id: %d", 1, i32(next->Id));
            Vehicle->State = 6;
            return;
        }
        const i32 first = Rail->CurLane * current->VertexCount + 1;
        const i32 last = first + current->VertexCount - 3;
        const auto& entry = next->LaneVertices[1];
        const auto& exit = current->LaneVertices[last];
        const f32 gap = std::abs(exit.x - entry.x) + std::abs(exit.z - entry.z);
        const f32 offset = next->VertZDirs[1] ^ (matrix.m3 - entry);
        RoadDist = current->SubSectionLength(first, last) + gap - offset;
        const f32 length = current->SubSectionLength(first, last) +
            next->SubSectionLength(1, next->VertexCount - 2) + gap;
        RegainDist = RoadDist + 30.0f > length ? length - RoadDist : 30.0f;
        if (current->NumLanes == 4 && current->OncomingPath && current->OncomingPath->Id == next->Id)
            stop();
    }

    Rail->SubSectionDist = 0;
    Vector3 end, direction;
    Rail->CalcRailPosOrient(end, direction, RoadDist + RegainDist);
    Vehicle->OOTurnDist = 1.0f / RegainDist;
    direction *= direction.InvMag();
    direction *= RegainDist;
    Vector3 start = matrix.m3, tangent = matrix.m2 * -RegainDist;
    Rail->ComputeXZCurve(start, end, tangent, direction);
    Rail->RailType = 3;
    Rail->EnterInt = 0;
    Rail->TargetVelocity = Rail->CurLink->SpeedLimit + Rail->ExheedLimit;
}

void aiGoalRegainRail::Update()
{
    if (Vehicle->DetectPlayerZoneCollision())
    {
        Vehicle->LastState = Vehicle->State;
        Vehicle->State = 8;
        UpdateCount = 0;
        return;
    }
    const double delta = double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat;
    if (Vehicle->CurSpeed > Rail->TargetVelocity)
        Vehicle->CurSpeed = Rail->TargetVelocity;
    else if (Vehicle->CurSpeed < Rail->TargetVelocity)
        Vehicle->CurSpeed = f32(Vehicle->CurSpeed + Rail->VehicleAccelFactor * delta);
    Rail->SubSectionDist = f32(Rail->SubSectionDist + Vehicle->CurSpeed * delta);
    Rail->RoadDist = RoadDist + Rail->SubSectionDist;
    Vehicle->SolvePositionAndOrientation();
    ++UpdateCount;
    if (Rail->SubSectionDist > RegainDist)
    {
        UpdateCount = 0;
        Vehicle->LastState = Vehicle->State;
        Vehicle->State = 2;
        Vehicle->Inst->Indicators = 0;
    }
    PHYS.DeclareMover(Vehicle->Inst, 1, 10);
}

b32 aiGoalRegainRail::Context() { return Vehicle->State == 7; }
b32 aiGoalRegainRail::Priority() { return true; }

void aiGoalRegainRail::Dump()
{
    Displayf("-RegainRail---------------------------------------------------");
    Displayf("StartPos - x: %f, y: %f, z: %f", StartPos.x, StartPos.y, StartPos.z);
    Displayf("RoadDist: %f", RoadDist);
    Displayf("RegainDist: %f", RegainDist);
    Displayf("OkToGo: %f", f32(OkToGo));
}
'''


_AVOID = r'''
// game.asm 132974-133571.
aiGoalAvoidPlayer::aiGoalAvoidPlayer(aiRailSet* rail, aiVehicleAmbient* vehicle)
    : Rail(rail), Vehicle(vehicle)
{}

void aiGoalAvoidPlayer::Init() { UpdateCount = 0; }

static void avoidPlayerAcceleration(aiRailSet& rail, aiVehicleAmbient& car, bool reset)
{
    if (double(rail.CurLink->SpeedLimit) + rail.ExheedLimit > car.CurSpeed)
    {
        auto& player = *AIMAP.PlayerCar;
        const f32 distance = car.Matrix->m3.Dist(player.Sim.ICS.Matrix.m3);
        const auto radius = player.Model.GetMeshSet(INST_LOD_HIGH, 0)->Radius;
        const double gap = distance - (double(radius) + rail.FrontBumperDist + rail.SeparationDist);
        rail.CurAccelFactor = f32(-(double(car.CurSpeed) * car.CurSpeed) / (2.0 * gap));
    }
    else if (reset)
        rail.CurAccelFactor = rail.VehicleAccelFactor;
}

void aiGoalAvoidPlayer::Reset()
{
    Vehicle->PlayHorn();
    avoidPlayerAcceleration(*Rail, *Vehicle, true);
    auto& player = *AIMAP.PlayerCar;
    auto& matrix = *Vehicle->Matrix;
    const f32 radius = player.Model.GetMeshSet(INST_LOD_HIGH, 0)->Radius;
    PlayerSideReactDist = radius + Rail->RSideDist + 2.5f;
    Heading = std::atan2(matrix.m2.x, matrix.m2.z);
    Side = matrix.m0 ^ -player.Sim.ICS.Matrix.m2;
    if (player.Sim.Trans.GetCurrentGear() == -1) Side = -Side;
}

void aiGoalAvoidPlayer::Update()
{
    ++UpdateCount;
    AvoidPlayer();
    avoidPlayerAcceleration(*Rail, *Vehicle, false);
    auto& matrix = *Vehicle->Matrix;
    if (auto* cell = CullCity()->RenderWeb.GetStartCell(matrix.m3, nullptr, nullptr))
    {
        i16 vertex {}, lane {};
        f32 side {};
        auto* current = Rail->CurLink;
        auto* component = cell->NumPtlPaths && cell->PtlPaths ? cell->PtlPaths[0] : nullptr;
        if (!component || component->Type == 1)
            AIMAP.DetermineRoadPosInfo(matrix, Rail, &vertex, &Rail->RoadDist, &lane, &side,
                component ? component->PathId : current->Id);
        else if (component->Type == 2)
        {
            const i32 first = Rail->CurLane * current->VertexCount + 1;
            Rail->RoadDist = current->SubSectionLength(first, first + current->VertexCount - 3) + 30.0f;
        }
        else Displayf("ERROR: Unknow AI Map component type, aiGoalRegainRail.c");
    }
    if (!Vehicle->DetectPlayerZoneCollision() && !Vehicle->IsThePlayerInFrontOfMe())
    {
        UpdateCount = 0;
        Vehicle->LastState = Vehicle->State;
        Vehicle->State = 7;
    }
    PHYS.DeclareMover(Vehicle->Inst, 1, 10);
}

void aiGoalAvoidPlayer::AvoidPlayer()
{
    auto& matrix = *Vehicle->Matrix;
    const auto delta = AIMAP.PlayerCar->Sim.ICS.Matrix.m3 - matrix.m3;
    const f32 right = matrix.m0 ^ delta;
    const f32 ahead = -matrix.m2 ^ delta;
    double turn;
    if (Rail->CurLink->IsDivided && !Rail->CurLane)
    {
        if (frand() < 0.5f)
        {
            Vehicle->CurSpeed -= 0.5f;
            turn = ahead;
        }
        else turn = std::atan2(double(right) + PlayerSideReactDist, double(ahead));
    }
    else turn = std::atan2(double(right) + (Side < 0 ? PlayerSideReactDist : -PlayerSideReactDist),
                           double(ahead));
    constexpr double maxTurn = 0.02f;
    const double limit = double(Rail->CurLink->SpeedLimit) + Rail->ExheedLimit;
    const f32 ratio = f32(Vehicle->CurSpeed / limit);
    Heading = f32(Heading - ratio * std::clamp(turn, -maxTurn, maxTurn));
    matrix.RotateAbs(YAXIS, Heading);
    const double step = double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat;
    Vehicle->CurSpeed = f32(Vehicle->CurSpeed + step * Rail->CurAccelFactor);
    if (Vehicle->CurSpeed < 0.25f) Vehicle->CurSpeed = 0;
    if (Vehicle->CurSpeed > limit) Vehicle->CurSpeed = f32(limit);
    const double distance = Vehicle->CurSpeed * step;
    Rail->RoadDist = f32(Rail->RoadDist + distance);
    matrix.m3.x = f32(matrix.m3.x - distance * matrix.m2.x);
    matrix.m3.y -= f32(distance * matrix.m2.y);
    matrix.m3.z -= f32(distance * matrix.m2.z);
    Vehicle->SolveYPositionAndOrientation();
}

b32 aiGoalAvoidPlayer::Context() { return Vehicle->State == 8; }
b32 aiGoalAvoidPlayer::Priority() { return true; }

void aiGoalAvoidPlayer::Dump()
{
    Displayf("Side: %f", Side);
    Displayf("Heading: %f", Heading);
    Displayf("PlayerSideReactDist: %f", PlayerSideReactDist);
}
'''


_SPLINE = r'''
// game.asm 111435-112567. Both paths sample the same three corners.
// The spline uses the last center height for each segment. When steering
// off the rail, the vertical probe starts relative to each corner instead.
static void ambientRoadSurface(Matrix34& matrix, const aiRailSet& rail, const Vector3& center,
    const Vector3& right, const Vector3& forward, bool perCorner)
{
    mmIntersection segment;
    auto ground = [&](Vector3 point) {
        const f32 y = perCorner ? point.y : matrix.m3.y;
        segment.InitSegment({point.x, y + 5.0f, point.z}, {point.x, y - 5.0f, point.z}, nullptr, 2, 0);
        PHYS.Collide(&segment, 1, 0, 0);
        if (segment.HitPoly)
            point.y = segment.HitPoly->GetPlaneY(point.x, point.z);
        return point;
    };
    const auto left = center - right * rail.LSideDist;
    const auto front = forward * rail.FrontBumperDist;
    const auto frontLeft = ground(left + front);
    const auto frontRight = ground(center + right * rail.RSideDist + front);
    const auto backLeft = ground(left - forward * rail.BackBumperDist);
    matrix.m0 = frontRight - frontLeft;
    matrix.m2 = backLeft - frontLeft;
    const f32 width = rail.LSideDist / (rail.LSideDist + rail.RSideDist);
    const f32 length = rail.FrontBumperDist / (rail.FrontBumperDist + rail.BackBumperDist);
    matrix.m3 = frontLeft + matrix.m0 * width + matrix.m2 * length;
    matrix.m0.Scale(matrix.m0, matrix.m0.InvMag());
    if (perCorner)
        matrix.m2.Scale(matrix.m2, matrix.m2.InvMag());
    else
        matrix.m2 *= matrix.m2.InvMag();
    matrix.m1 = matrix.m2 % matrix.m0;
}

void aiVehicleSpline::SolvePositionAndOrientation()
{
    Vector3 position, forward;
    RailSet.SolveXZCurve(position, forward, RailSet.SubSectionDist * OOTurnDist);
    forward *= forward.InvMag();
    const Vector3 right {-forward.z, 0, forward.x};
    auto* road = RailSet.CurLink;
    auto* next = RailSet.NextLink;
    if (road->IsFlat && (!next || (State == 2 && next->IsFlat)))
    {
        Matrix->m0 = right;
        Matrix->m2 = -forward;
        Matrix->m1 = YAXIS;
        Matrix->m3 = position;
        if (road->VertexCount > 0)
            Matrix->m3.y = road->CenterVerts[0].y;
        else
        {
            Warningf("Returning a NULL CenterVertice vector.");
            Warningf("Bad Idx: %d, Path Id: %d", 0, i32(road->Id));
        }
        return;
    }
    ambientRoadSurface(*Matrix, RailSet, position, right, forward, false);
}

void aiVehicleSpline::SolveYPositionAndOrientation()
{
    const auto center = Matrix->m3;
    const auto right = Matrix->m0;
    ambientRoadSurface(*Matrix, RailSet, center, right, -Matrix->m2, true);
}

// game.asm 112570-112872. The lateral bounds widen toward the sampled turn.
i32 aiVehicleSpline::DetectPlayerZoneCollision()
{
    if (!AIMAP.PlayerCar) return 0;
    Vector3 point;
    RailSet.CalcRailPosition(point, RailSet.RoadDist + 25.0f);
    const auto target = point - Matrix->m3;
    const f32 forward = target ^ -Matrix->m2;
    const f32 side = target ^ Matrix->m0;
    const auto delta = AIMAP.PlayerCar->Sim.ICS.Matrix.m3 - Matrix->m3;
    const f32 depth = delta ^ -Matrix->m2;
    const f32 lateral = delta ^ Matrix->m0;
    return depth < forward && depth > RailSet.FrontBumperDist &&
        lateral > std::min(-3.0f, side) && lateral < std::max(3.0f, side);
}

i32 aiVehicleSpline::IsThePlayerInFrontOfMe()
{
    if (!AIMAP.PlayerCar) return 0;
    const auto delta = Matrix->m3 - AIMAP.PlayerCar->Sim.ICS.Matrix.m3;
    return (delta ^ Matrix->m2) > RailSet.FrontBumperDist && delta.Mag2() < 625.0f;
}
'''
